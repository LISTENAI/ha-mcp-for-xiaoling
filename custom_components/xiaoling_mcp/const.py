"""Constants for the Xiaoling MCP integration."""

import json
from pathlib import Path

DOMAIN = "xiaoling_mcp"
INTEGRATION_VERSION: str = json.loads(
    Path(__file__).with_name("manifest.json").read_text(encoding="utf-8")
)["version"]

CONFIG_VERSION = 3
CONF_NEEDS_PAIRING = "needs_pairing"
CONF_DEVICES = "devices"
CONF_PAIRING_CODE = "pairing_code"
CONF_DEVICE_ID = "device_id"
CONF_DEVICE_NAME = "device_name"
CONF_API_TOKEN = "api_token"
CONF_BINDING_ID = "binding_id"
CONF_CONNECTOR_ID = "connector_id"
CONF_CONNECTOR_INSTANCE_ID = "connector_instance_id"
CONF_PRODUCT_ID = "product_id"
CONF_MANIFEST_VERSION = "manifest_version"
CONF_NAME_VERSION = "name_version"

XIAOLING_API_BASE = "https://api.listenai.com"
EXCHANGE_PATH = "/external/mcp/auth/exchange"
REVOKE_PATH = "/external/mcp/auth/revoke"
CONNECTORS_PATH = "/external/mcp/connectors"
CONNECTOR_WS_PATH = "/v1/mcp/connector"

PROTOCOL_VERSION = 1
CONNECTOR_TYPE = "home_assistant"
USER_AGENT = f"Xiaoling-HA/{INTEGRATION_VERSION} (Home Assistant)"
SERVER_NAME = "Home Assistant"
MAX_RECONNECT_DELAY = 30
HELLO_TIMEOUT = 15
DEFAULT_HEARTBEAT_SECONDS = 30
DEFAULT_HEARTBEAT_ACK_TIMEOUT_SECONDS = 10
DEFAULT_MAX_FRAME_SIZE = 655360
DEFAULT_CALL_TIMEOUT = 30

MANUFACTURER = "Xiaoling"
MODEL = "MCP device"
