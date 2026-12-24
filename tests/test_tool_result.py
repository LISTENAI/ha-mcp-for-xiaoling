"""Tests for converting Home Assistant tool results into Connector frames."""

from __future__ import annotations

import json
import unittest
from dataclasses import dataclass
from typing import Any
from unittest.mock import AsyncMock, patch

from custom_components.xiaoling_mcp.connector import (
    XiaolingConnector,
    _as_mcp_result,
)


@dataclass(slots=True)
class FakeToolResult:
    """Match llm.ToolResult, which older Home Assistant versions do not have."""

    data: Any
    error: bool = False


DATA = {"response_type": "action_done", "data": {"success": [{"name": "客厅主灯"}]}}
WRAPPED = {"content": [{"type": "text", "text": json.dumps(DATA, ensure_ascii=False)}]}


class ToolResultTests(unittest.IsolatedAsyncioTestCase):
    def test_plain_dict_is_unchanged(self) -> None:
        self.assertEqual(_as_mcp_result(DATA), WRAPPED)

    def test_tool_result_is_unwrapped(self) -> None:
        self.assertEqual(_as_mcp_result(FakeToolResult(DATA)), WRAPPED)

    def test_tool_result_error_is_marked(self) -> None:
        self.assertEqual(
            _as_mcp_result(FakeToolResult(DATA, error=True)),
            {**WRAPPED, "isError": True},
        )

    async def test_call_with_tool_result_reports_success(self) -> None:
        connector = object.__new__(XiaolingConnector)
        connector._hass = object()
        connector._llm_api_ids = ["assist"]
        connector._async_send = AsyncMock()

        with patch(
            "custom_components.xiaoling_mcp.connector.async_call_tool",
            AsyncMock(return_value=FakeToolResult(DATA)),
        ):
            await connector._async_handle_call(
                {
                    "call_id": "call-1",
                    "name": "Home Assistant",
                    "tool_name": "intent__HassTurnOn",
                    "arguments": {"name": "客厅主灯"},
                }
            )

        connector._async_send.assert_awaited_once_with(
            "call_result",
            {
                "call_id": "call-1",
                "name": "Home Assistant",
                "tool_name": "intent__HassTurnOn",
                "status": "SUCCESS",
                "result": WRAPPED,
            },
        )


if __name__ == "__main__":
    unittest.main()
