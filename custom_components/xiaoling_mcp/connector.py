"""Xiaoling MCP Connector WebSocket client."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime
import json
import logging
from typing import Any
from urllib.parse import urlencode

import aiohttp

from homeassistant.const import CONF_LLM_HASS_API
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, llm
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_API_TOKEN,
    CONF_BINDING_ID,
    CONF_CONNECTOR_ID,
    CONF_DEVICE_ID,
    CONF_DEVICES,
    CONF_MANIFEST_VERSION,
    CONF_NAME_VERSION,
    CONNECTOR_WS_PATH,
    DEFAULT_CALL_TIMEOUT,
    DEFAULT_HEARTBEAT_ACK_TIMEOUT_SECONDS,
    DEFAULT_HEARTBEAT_SECONDS,
    DEFAULT_MAX_FRAME_SIZE,
    DOMAIN,
    HELLO_TIMEOUT,
    INTEGRATION_VERSION,
    MAX_RECONNECT_DELAY,
    PROTOCOL_VERSION,
    USER_AGENT,
    XIAOLING_API_BASE,
)
from .ha_mcp import async_build_server, async_call_tool

_LOGGER = logging.getLogger(__name__)

_CLOSE_RETRY = frozenset({
    aiohttp.WSMsgType.CLOSE,
    aiohttp.WSMsgType.CLOSING,
    aiohttp.WSMsgType.CLOSED,
})


class XiaolingConnector:
    """Maintain one cloud Connector WebSocket for a paired device."""

    def __init__(
        self,
        hass: HomeAssistant,
        device: Mapping[str, Any],
        on_manifest_version: Callable[[int], None] | None = None,
        on_revoked: Callable[[str], Awaitable[None]] | None = None,
        on_name: Callable[[str, int], bool] | None = None,
    ) -> None:
        self._hass = hass
        self._device_id = str(device[CONF_DEVICE_ID])
        self._api_token = str(device[CONF_API_TOKEN])
        self._binding_id = str(device[CONF_BINDING_ID])
        self._connector_id = str(device[CONF_CONNECTOR_ID])
        selected_api_ids = device.get(
            CONF_LLM_HASS_API,
            [llm.LLM_API_ASSIST],
        )
        self._llm_api_ids = (
            selected_api_ids
            if isinstance(selected_api_ids, list) and selected_api_ids
            else [llm.LLM_API_ASSIST]
        )
        self._manifest_version = int(device.get(CONF_MANIFEST_VERSION) or 0)
        self._on_manifest_version = on_manifest_version
        self._on_revoked = on_revoked
        self._on_name = on_name
        stored_name_version = device.get(CONF_NAME_VERSION)
        self._name_version: int | None = (
            stored_name_version
            if type(stored_name_version) is int and stored_name_version >= 0
            else None
        )
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._session_id: str | None = None
        self._connection_epoch: int | None = None
        self._heartbeat_seconds = DEFAULT_HEARTBEAT_SECONDS
        self._heartbeat_ack_event = asyncio.Event()
        self._heartbeat_waiting_for_ack = False
        self._revoked = False
        self._max_frame_size = DEFAULT_MAX_FRAME_SIZE
        self._frame_id = 0
        self._synced = False

    @property
    def device_id(self) -> str:
        """Return the paired Xiaoling device id."""
        return self._device_id

    @property
    def connector_id(self) -> str:
        """Return the cloud Connector id."""
        return self._connector_id

    @property
    def manifest_version(self) -> int:
        """Return the last persisted server_sync version."""
        return self._manifest_version

    def start(self) -> None:
        """Start the reconnect loop."""
        if self._task is None or self._task.done():
            self._stop.clear()
            self._task = self._hass.async_create_background_task(
                self._async_run(),
                name=f"xiaoling_mcp_connector_{self._device_id}",
            )

    async def async_stop(self) -> None:
        """Stop the reconnect loop and close the socket."""
        self._stop.set()
        await self._async_close_ws()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _async_run(self) -> None:
        """Reconnect with backoff until the connector is stopped."""
        delay = 1
        while not self._stop.is_set():
            try:
                await self._async_connect()
                delay = 1
            except asyncio.CancelledError:
                raise
            except aiohttp.WSServerHandshakeError as err:
                # A reverse proxy may also return Gone. Only the gateway can
                # confirm revocation, and aiohttp hides the handshake body.
                code = (err.headers or {}).get("X-MCP-Error-Code")
                if err.status == 410 and code == "MCP_BINDING_REVOKED":
                    await self._async_handle_revoke(code)
                    return
                _LOGGER.warning(
                    "Xiaoling Connector %s handshake failed (HTTP %s)",
                    self._connector_id,
                    err.status,
                )
            except Exception:  # noqa: BLE001
                _LOGGER.exception(
                    "Xiaoling Connector %s disconnected",
                    self._connector_id,
                )
            if self._stop.is_set():
                return
            await asyncio.sleep(delay)
            delay = min(delay * 2, MAX_RECONNECT_DELAY)

    async def _async_connect(self) -> None:
        """Open one WebSocket session and process messages."""
        session = async_get_clientsession(self._hass)
        query = urlencode(
            {
                "connector_id": self._connector_id,
                "protocol_version": PROTOCOL_VERSION,
            }
        )
        url = f"{_ws_base(XIAOLING_API_BASE)}{CONNECTOR_WS_PATH}?{query}"
        self._session_id = None
        self._connection_epoch = None
        self._synced = False
        self._frame_id = 0

        _LOGGER.debug("Connecting Xiaoling Connector %s", self._connector_id)
        async with session.ws_connect(
            url,
            headers={
                "Authorization": f"Bearer {self._api_token}",
                "User-Agent": USER_AGENT,
            },
            max_msg_size=self._max_frame_size,
        ) as ws:
            self._ws = ws
            try:
                await self._async_send(
                    "hello",
                    {
                        "connector_version": INTEGRATION_VERSION,
                        "protocol_version": PROTOCOL_VERSION,
                    },
                    include_session=False,
                )
                await self._async_listen(ws)
            finally:
                self._ws = None

    async def _async_listen(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        """Read messages until the socket closes."""
        heartbeat_task: asyncio.Task[None] | None = None
        hello_watchdog = asyncio.create_task(self._async_hello_watchdog())
        try:
            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    await self._async_handle_message(msg.data)
                    if (
                        heartbeat_task is None
                        and self._session_id
                        and not self._stop.is_set()
                    ):
                        heartbeat_task = self._hass.async_create_background_task(
                            self._async_heartbeat(),
                            name=f"xiaoling_mcp_heartbeat_{self._device_id}",
                        )
                    continue
                if msg.type == aiohttp.WSMsgType.ERROR:
                    raise ConnectionError(f"WebSocket error: {ws.exception()}")
                if msg.type in _CLOSE_RETRY:
                    extra = str(msg.extra or "")
                    if extra.upper() in {"BINDING_REVOKED", "MCP_BINDING_REVOKED"}:
                        await self._async_handle_revoke(extra)
                    return
        finally:
            hello_watchdog.cancel()
            if heartbeat_task is not None:
                heartbeat_task.cancel()
            for task in (hello_watchdog, heartbeat_task):
                if task is None:
                    continue
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    async def _async_hello_watchdog(self) -> None:
        """Close the socket if hello ack never arrives."""
        await asyncio.sleep(HELLO_TIMEOUT)
        if self._session_id is None and not self._stop.is_set():
            _LOGGER.warning(
                "Xiaoling Connector %s did not receive hello ack",
                self._connector_id,
            )
            await self._async_close_ws()

    async def _async_heartbeat(self) -> None:
        """Send an immediate heartbeat, then keep the session alive."""
        first_heartbeat = True
        while not self._stop.is_set():
            if not first_heartbeat:
                await asyncio.sleep(self._heartbeat_seconds)
            first_heartbeat = False
            if self._stop.is_set():
                return
            self._heartbeat_ack_event.clear()
            self._heartbeat_waiting_for_ack = True
            try:
                await self._async_send("heartbeat", {})
                await asyncio.wait_for(
                    self._heartbeat_ack_event.wait(),
                    timeout=DEFAULT_HEARTBEAT_ACK_TIMEOUT_SECONDS,
                )
            except TimeoutError:
                _LOGGER.warning(
                    "Xiaoling Connector %s heartbeat ack timed out after %s "
                    "seconds; reconnecting",
                    self._connector_id,
                    DEFAULT_HEARTBEAT_ACK_TIMEOUT_SECONDS,
                )
                await self._async_close_ws()
                return
            except (ConnectionError, aiohttp.ClientError) as err:
                if not self._stop.is_set():
                    _LOGGER.warning(
                        "Xiaoling Connector %s heartbeat failed; reconnecting: %s",
                        self._connector_id,
                        err,
                    )
                    await self._async_close_ws()
                return
            finally:
                self._heartbeat_waiting_for_ack = False

    async def _async_handle_message(self, raw: str) -> None:
        """Dispatch one inbound JSON frame."""
        if len(raw.encode()) > self._max_frame_size:
            _LOGGER.warning("Ignoring oversized Xiaoling Connector frame")
            return
        try:
            message = json.loads(raw)
        except json.JSONDecodeError:
            _LOGGER.warning("Ignoring invalid Xiaoling Connector JSON")
            return
        if not isinstance(message, dict):
            return

        msg_type = message.get("type")
        payload = message.get("payload")
        if not isinstance(payload, dict):
            payload = {}

        if msg_type == "ack":
            await self._async_handle_ack(message, payload)
            return
        if msg_type == "heartbeat":
            await self._async_send("heartbeat_ack", {})
            return
        if msg_type == "heartbeat_ack":
            if self._heartbeat_waiting_for_ack:
                self._heartbeat_ack_event.set()
            return
        if msg_type == "connector_update":
            self._apply_config(payload.get("connector"))
            return
        if msg_type == "server_refresh":
            await self._async_sync_servers()
            return
        if msg_type == "call":
            await self._async_handle_call(payload)
            return
        if msg_type == "revoke":
            await self._async_handle_revoke(payload.get("reason"))
            return
        if msg_type == "error":
            _LOGGER.error(
                "Xiaoling Connector error %s: %s",
                payload.get("code"),
                payload.get("message"),
            )
            return
        _LOGGER.debug("Ignoring Xiaoling Connector message type %s", msg_type)

    async def _async_handle_revoke(self, reason: Any) -> None:
        """Stop the connector and notify the integration to remove the device."""
        if self._revoked:
            return
        self._revoked = True
        self._stop.set()
        _LOGGER.warning(
            "Xiaoling Connector %s was revoked: %s",
            self._connector_id,
            reason,
        )
        try:
            await self._async_close_ws()
        finally:
            if self._on_revoked is not None:
                await self._on_revoked(self._device_id)

    def _apply_config(self, config: Any) -> None:
        """Apply a cloud name whose revision is newer than the stored one."""
        if not isinstance(config, dict) or self._on_name is None:
            return
        name = config.get("name")
        version = config.get("version", 0)
        if not isinstance(name, str) or not name.strip() or len(name) > 24:
            return
        if type(version) is not int or version < 0:
            return
        # A rename that never reached the cloud must not be reverted by the next
        # hello: only a newer cloud revision may overwrite the local name.
        if self._name_version is not None and version <= self._name_version:
            return
        if not self._on_name(name.strip(), version):
            return
        self._name_version = version

    async def _async_handle_ack(
        self,
        message: dict[str, Any],
        payload: dict[str, Any],
    ) -> None:
        """Handle hello and server_sync acknowledgements."""
        ack_type = payload.get("ack_type")
        if ack_type == "hello":
            self._apply_config(payload.get("connector"))
            session_id = message.get("session_id")
            connection_epoch = message.get("connection_epoch")
            if isinstance(session_id, str) and session_id:
                self._session_id = session_id
            if isinstance(connection_epoch, int):
                self._connection_epoch = connection_epoch
            heartbeat = payload.get("heartbeat_seconds")
            if isinstance(heartbeat, int) and heartbeat > 0:
                self._heartbeat_seconds = heartbeat
            max_frame_size = payload.get("max_frame_size")
            if isinstance(max_frame_size, int) and max_frame_size > 0:
                self._max_frame_size = max_frame_size
            if self._session_id and self._connection_epoch is not None and not self._synced:
                await self._async_sync_servers()
            return
        if ack_type == "server_sync":
            _LOGGER.debug(
                "Xiaoling Connector %s synced %s tools",
                self._connector_id,
                payload.get("tool_count"),
            )

    async def _async_sync_servers(self) -> None:
        """Send the current Home Assistant MCP Server list."""
        server = await async_build_server(self._hass, self._llm_api_ids)
        self._manifest_version += 1
        if self._on_manifest_version is not None:
            self._on_manifest_version(self._manifest_version)
        await self._async_send(
            "server_sync",
            {
                "manifest_version": self._manifest_version,
                "servers": [server],
            },
        )
        self._synced = True

    async def _async_handle_call(self, payload: dict[str, Any]) -> None:
        """Execute a tool call and return the result."""
        call_id = payload.get("call_id")
        name = payload.get("name") or "Home Assistant"
        tool_name = payload.get("tool_name")
        arguments = payload.get("arguments")
        if not isinstance(arguments, dict):
            arguments = {}
        if not isinstance(call_id, str) or not isinstance(tool_name, str):
            return

        timeout = _deadline_timeout(payload.get("deadline_at"))
        result_payload: dict[str, Any] = {
            "call_id": call_id,
            "name": name,
            "tool_name": tool_name,
        }
        try:
            result = await asyncio.wait_for(
                async_call_tool(
                    self._hass,
                    self._llm_api_ids,
                    tool_name,
                    arguments,
                ),
                timeout=timeout,
            )
            mcp_result = _as_mcp_result(result)
            result_payload["result"] = mcp_result
            if mcp_result.get("isError"):
                result_payload["status"] = "ERROR"
                result_payload["error_code"] = "TOOL_ERROR"
            else:
                result_payload["status"] = "SUCCESS"
        except TimeoutError:
            result_payload["status"] = "ERROR"
            result_payload["error_code"] = "TIMEOUT"
            result_payload["result"] = {
                "content": [{"type": "text", "text": "Tool call timed out"}]
            }
        except HomeAssistantError as err:
            result_payload["status"] = "ERROR"
            result_payload["error_code"] = "TOOL_ERROR"
            result_payload["result"] = {
                "content": [{"type": "text", "text": str(err)}]
            }
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Xiaoling tool call %s failed", tool_name)
            result_payload["status"] = "ERROR"
            result_payload["error_code"] = "INTERNAL_ERROR"
            result_payload["result"] = {
                "content": [{"type": "text", "text": "Tool call failed"}]
            }

        await self._async_send("call_result", result_payload)

    async def _async_send(
        self,
        msg_type: str,
        payload: dict[str, Any],
        *,
        include_session: bool = True,
    ) -> None:
        """Send one outbound Connector frame."""
        ws = self._ws
        if ws is None or ws.closed:
            raise ConnectionError("Xiaoling Connector WebSocket is not connected")

        self._frame_id += 1
        message: dict[str, Any] = {
            "protocol_version": PROTOCOL_VERSION,
            "type": msg_type,
            "connector_id": self._connector_id,
            "binding_id": self._binding_id,
            "frame_id": self._frame_id,
            "payload": payload,
        }
        if include_session:
            if not self._session_id or self._connection_epoch is None:
                raise ConnectionError("Xiaoling Connector session is not ready")
            message["session_id"] = self._session_id
            message["connection_epoch"] = self._connection_epoch

        encoded = json.dumps(message, ensure_ascii=False, separators=(",", ":"))
        if len(encoded.encode()) > self._max_frame_size:
            raise ConnectionError("Xiaoling Connector frame exceeds max_frame_size")
        await ws.send_str(encoded)

    async def _async_close_ws(self) -> None:
        """Close the current WebSocket if it is open."""
        ws = self._ws
        if ws is not None and not ws.closed:
            await ws.close()


class ConnectorManager:
    """Start and stop one Connector per paired device."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        on_revoked: Callable[[str], Awaitable[None]],
    ) -> None:
        self._hass = hass
        self._entry_id = entry_id
        self._on_revoked = on_revoked
        self._connectors: dict[str, XiaolingConnector] = {}
        self._cloud_names: dict[str, str] = {}

    def is_cloud_name(self, device_id: str, name: str | None) -> bool:
        """Queued registry events may all read the most recently applied name."""
        if name is not None and self._cloud_names.get(device_id) == name:
            return True
        self._cloud_names.pop(device_id, None)
        return False

    def start_device(self, device: Mapping[str, Any]) -> XiaolingConnector:
        """Start a Connector for a paired device if it is not already running."""
        device_id = str(device[CONF_DEVICE_ID])
        existing = self._connectors.get(device_id)
        if existing is not None:
            return existing

        def _store_manifest(version: int) -> None:
            self._store_device_value(device_id, CONF_MANIFEST_VERSION, version)

        async def _on_revoked(revoked_id: str) -> None:
            # A previous connection can finish closing after re-pairing.
            if self._connectors.get(revoked_id) is connector:
                await self._async_handle_revoked(revoked_id)

        def _on_name(name: str, version: int) -> bool:
            """Apply a cloud name and record the revision it was applied from."""
            if self._connectors.get(device_id) is not connector:
                return False
            registry = dr.async_get(self._hass)
            item = registry.async_get_device(identifiers={(DOMAIN, device_id)})
            if item is None or self._entry_id not in item.config_entries:
                return False
            if (item.name_by_user or item.name) != name:
                self._cloud_names[device_id] = name
                try:
                    registry.async_update_device(item.id, name_by_user=name)
                except (HomeAssistantError, ValueError):
                    self._cloud_names.pop(device_id, None)
                    _LOGGER.exception(
                        "Cannot update Xiaoling device name for %s", device_id
                    )
                    return False
            self._store_device_value(device_id, CONF_NAME_VERSION, version)
            return True

        connector = XiaolingConnector(
            self._hass,
            device,
            on_manifest_version=_store_manifest,
            on_revoked=_on_revoked,
            on_name=_on_name,
        )
        self._connectors[device_id] = connector
        connector.start()
        return connector

    async def _async_handle_revoked(self, device_id: str) -> None:
        """Forget a revoked connector and remove its local device data."""
        self._connectors.pop(device_id, None)
        self._cloud_names.pop(device_id, None)
        try:
            await self._on_revoked(device_id)
        except Exception:  # noqa: BLE001
            _LOGGER.exception(
                "Failed to remove revoked Xiaoling device %s locally",
                device_id,
            )

    async def async_stop_device(self, device_id: str) -> None:
        """Stop the Connector for one device."""
        connector = self._connectors.pop(device_id, None)
        if connector is not None:
            await connector.async_stop()

    async def async_stop_all(self) -> None:
        """Stop every Connector."""
        connectors = list(self._connectors.values())
        self._connectors.clear()
        for connector in connectors:
            await connector.async_stop()

    def _store_device_value(self, device_id: str, key: str, value: int) -> None:
        """Persist one per-device value in the config entry."""
        entry = self._hass.config_entries.async_get_entry(self._entry_id)
        if entry is None:
            return
        devices = []
        for item in entry.data.get(CONF_DEVICES, []):
            if item.get(CONF_DEVICE_ID) == device_id:
                devices.append({**item, key: value})
            else:
                devices.append(item)
        self._hass.config_entries.async_update_entry(
            entry,
            data={**entry.data, CONF_DEVICES: devices},
        )


def _ws_base(http_base: str) -> str:
    """Convert an HTTPS API host to a WebSocket URL."""
    if http_base.startswith("https://"):
        return f"wss://{http_base[8:]}"
    if http_base.startswith("http://"):
        return f"ws://{http_base[7:]}"
    return http_base


def _deadline_timeout(deadline_at: Any) -> float:
    """Convert an ISO deadline into a remaining timeout."""
    if isinstance(deadline_at, str) and deadline_at:
        try:
            deadline = datetime.fromisoformat(deadline_at.replace("Z", "+00:00"))
            remaining = (deadline - datetime.now(UTC)).total_seconds()
            if remaining > 0:
                return min(remaining, DEFAULT_CALL_TIMEOUT)
        except ValueError:
            pass
    return DEFAULT_CALL_TIMEOUT


def _as_mcp_result(result: Any) -> dict[str, Any]:
    """Wrap a Home Assistant tool response as Connector call_result content."""
    # Older HA versions return the tool data directly and lack llm.ToolResult.
    is_error = False
    if isinstance(result, getattr(llm, "ToolResult", ())):
        is_error = result.error
        result = result.data

    if isinstance(result, dict) and "content" in result:
        payload = result.copy()
    else:
        text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
        payload = {"content": [{"type": "text", "text": text}]}
    if is_error:
        payload["isError"] = True
    return payload
