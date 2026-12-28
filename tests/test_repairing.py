"""Regression tests for offline revocation and pairing the same device again."""

import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from aiohttp import WSServerHandshakeError

from custom_components.xiaoling_mcp.api import AlreadyPaired, PairingResult, XiaolingMcpApi
from custom_components.xiaoling_mcp.config_flow import XiaolingMcpConfigFlow
from custom_components.xiaoling_mcp.connector import ConnectorManager, XiaolingConnector
from custom_components.xiaoling_mcp.const import (
    CONF_API_TOKEN,
    CONF_BINDING_ID,
    CONF_CONNECTOR_ID,
    CONF_CONNECTOR_INSTANCE_ID,
    CONF_DEVICE_ID,
    CONF_DEVICES,
    CONF_PAIRING_CODE,
    CONF_NEEDS_PAIRING,
)

FLOW = "custom_components.xiaoling_mcp.config_flow"


def old_device():
    return {
        CONF_DEVICE_ID: "device",
        CONF_API_TOKEN: "old-token",
        CONF_BINDING_ID: "old-binding",
        CONF_CONNECTOR_ID: "old-connector",
    }


class RepairingTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_revoked_handshake_stops_retrying(self):
        for status, code, remove in (
            (401, None, False), (403, None, False), (503, None, False),
            (410, None, False), (410, "OTHER", False),
            (401, "MCP_BINDING_REVOKED", False),
            (410, "MCP_BINDING_REVOKED", True),
        ):
            with self.subTest(status=status, code=code):
                revoked = AsyncMock()
                connector = XiaolingConnector(MagicMock(), old_device(), on_revoked=revoked)
                connector._async_connect = AsyncMock(
                    side_effect=WSServerHandshakeError(
                        MagicMock(), (), status=status,
                        headers={"X-MCP-Error-Code": code} if code else None,
                    )
                )
                with patch.object(asyncio, "sleep", side_effect=lambda _: connector._stop.set()) as sleep:
                    await connector._async_run()
                if remove:
                    revoked.assert_awaited_once_with("device")
                    sleep.assert_not_awaited()
                else:
                    revoked.assert_not_awaited()
                    sleep.assert_awaited_once_with(1)

    async def test_late_revoke_does_not_remove_replacement(self):
        revoked = AsyncMock()
        manager = ConnectorManager(MagicMock(), "entry", revoked)
        with patch.object(XiaolingConnector, "start"):
            old = manager.start_device(old_device())
            await manager.async_stop_device("device")
            new = manager.start_device({**old_device(), CONF_CONNECTOR_ID: "new"})
            await old._async_handle_revoke("binding_revoked")
            self.assertIs(manager._connectors["device"], new)
            revoked.assert_not_awaited()
            await new._async_handle_revoke("binding_revoked")
            revoked.assert_awaited_once_with("device")

    async def test_duplicate_is_not_a_capacity_error(self):
        session = MagicMock()
        response = session.request.return_value.__aenter__.return_value
        response.status = 409
        response.json = AsyncMock(return_value={"code": "MCP_CONNECTOR_ALREADY_PAIRED"})
        with self.assertRaises(AlreadyPaired):
            await XiaolingMcpApi(session).async_exchange("code", "instance")

    async def test_successful_exchange_replaces_only_stale_device(self):
        for disabled in (True, False):
            with self.subTest(disabled=disabled):
                manager = MagicMock(spec=ConnectorManager)
                other = {CONF_DEVICE_ID: "other", CONF_CONNECTOR_ID: "another"}
                entry = SimpleNamespace(
                    data={CONF_CONNECTOR_INSTANCE_ID: "instance", CONF_DEVICES: [{**old_device(), CONF_NEEDS_PAIRING: True}, other]},
                    runtime_data=manager,
                )
                flow = MagicMock()
                flow._config_entry = entry
                exchange = AsyncMock(return_value=PairingResult(
                    "device", "speaker", "new-token", "new-binding", "new-connector", "product"
                ))
                with (
                    patch(f"{FLOW}.llm.async_get_apis", return_value=[SimpleNamespace(id="api", name="API")]),
                    patch(f"{FLOW}.async_get_clientsession"),
                    patch.object(XiaolingMcpApi, "async_exchange", exchange),
                    patch(f"{FLOW}.register_device"),
                    patch(f"{FLOW}.dr.async_get"),
                    patch(f"{FLOW}._device_disabled", return_value=disabled),
                ):
                    await XiaolingMcpConfigFlow.async_step_add_device(flow, {CONF_PAIRING_CODE: "code"})
                manager.async_stop_device.assert_awaited_once_with("device")
                update = flow.hass.config_entries.async_update_entry
                devices = update.call_args.kwargs["data"][CONF_DEVICES]
                self.assertEqual(len(devices), 2)
                self.assertEqual(devices[0], other)
                self.assertNotIn(CONF_NEEDS_PAIRING, devices[1])
                self.assertEqual(devices[1][CONF_API_TOKEN], "new-token")
                self.assertEqual(devices[1][CONF_BINDING_ID], "new-binding")
                if disabled:
                    manager.start_device.assert_not_called()
                else:
                    manager.start_device.assert_called_once_with(devices[1])
