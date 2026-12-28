"""Check the call_result frames sent by the Connector for HA tool responses."""

import json
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.helpers import llm

from custom_components.xiaoling_mcp.connector import XiaolingConnector
from custom_components.xiaoling_mcp.const import (
    CONF_API_TOKEN,
    CONF_BINDING_ID,
    CONF_CONNECTOR_ID,
    CONF_DEVICE_ID,
)


class ToolResultTests(unittest.IsolatedAsyncioTestCase):
    async def call(self, response):
        connector = XiaolingConnector(MagicMock(), {
            CONF_DEVICE_ID: "device",
            CONF_CONNECTOR_ID: "connector",
            CONF_BINDING_ID: "binding",
            CONF_API_TOKEN: "test",
        })
        connector._session_id = "session"
        connector._connection_epoch = 1
        socket = connector._ws = MagicMock(closed=False)
        socket.send_str = AsyncMock()
        with patch(
            "custom_components.xiaoling_mcp.connector.async_call_tool",
            new_callable=AsyncMock,
            return_value=response,
        ) as invoke:
            await connector._async_handle_call({
                "call_id": "call-1",
                "tool_name": "intent__HassTurnOn",
                "arguments": {"name": "客厅主灯"},
            })
        invoke.assert_awaited_once()
        socket.send_str.assert_awaited_once()
        frame = json.loads(socket.send_str.await_args.args[0])
        self.assertEqual(frame["type"], "call_result")
        self.assertEqual(frame["payload"]["call_id"], "call-1")
        return frame["payload"]

    async def test_ha_result_serializes_only_the_tool_data(self):
        data = {"response_type": "action_done", "data": {"success": [{"name": "客厅主灯"}]}}
        payload = await self.call(llm.ToolResult(data=data))
        self.assertEqual(payload["status"], "SUCCESS")
        self.assertNotIn("error_code", payload)
        self.assertEqual(json.loads(payload["result"]["content"][0]["text"]), data)

    async def test_ha_failure_reaches_both_mcp_and_cloud(self):
        data = {"reason": "device unavailable"}
        payload = await self.call(llm.ToolResult(data=data, error=True))
        self.assertEqual(payload["status"], "ERROR")
        self.assertEqual(payload["error_code"], "TOOL_ERROR")
        self.assertTrue(payload["result"]["isError"])
        self.assertEqual(json.loads(payload["result"]["content"][0]["text"]), data)

    async def test_existing_content_is_preserved_and_input_is_not_mutated(self):
        data = {"content": [{"type": "text", "text": "unavailable"}]}
        payload = await self.call(llm.ToolResult(data=data, error=True))
        self.assertEqual(payload["result"], {**data, "isError": True})
        self.assertNotIn("isError", data)

    async def test_mcp_error_also_sets_cloud_error_status(self):
        data = {"content": [{"type": "text", "text": "failed"}], "isError": True}
        payload = await self.call(data)
        self.assertEqual(payload["status"], "ERROR")
        self.assertEqual(payload["error_code"], "TOOL_ERROR")
        self.assertEqual(payload["result"], data)

    async def test_legacy_responses_without_tool_result_class(self):
        with patch.object(llm, "ToolResult", (), create=True):
            for response, text in [("ok", "ok"), ({"data": 1}, '{"data": 1}')]:
                payload = await self.call(response)
                self.assertEqual(payload["status"], "SUCCESS")
                self.assertEqual(payload["result"]["content"][0]["text"], text)
