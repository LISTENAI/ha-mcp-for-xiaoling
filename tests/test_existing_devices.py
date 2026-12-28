"""Checks for loading devices saved by the previous pairing flow."""

import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components import xiaoling_mcp as integration
from custom_components.xiaoling_mcp.const import (
    CONFIG_VERSION,
    CONF_NEEDS_PAIRING,
    DOMAIN,
    INTEGRATION_VERSION,
    XIAOLING_API_BASE,
)


class ExistingDeviceTests(unittest.IsolatedAsyncioTestCase):
    def test_manifest_matches_connector_version(self):
        manifest = Path(integration.__file__).with_name("manifest.json")
        self.assertEqual(json.loads(manifest.read_text())["version"], INTEGRATION_VERSION)

    def test_production_endpoint(self):
        self.assertEqual(XIAOLING_API_BASE, "https://api.listenai.com")

    async def test_upgrade_isolates_test_credentials_until_new_pairing(self):
        hass = MagicMock()
        entry = SimpleNamespace(
            entry_id="entry", version=2, async_on_unload=MagicMock(),
            data={"connector_instance_id": "instance", "devices": [{
                "device_id": "old", "device_name": "Speaker", "api_token": "test",
                "connector_id": "connector", "binding_id": "binding",
            }]},
        )

        def update(target, **changes):
            vars(target).update(changes)

        hass.config_entries.async_update_entry.side_effect = update
        self.assertTrue(await integration.async_migrate_entry(hass, entry))
        self.assertEqual(entry.version, CONFIG_VERSION)
        self.assertEqual(entry.data["connector_instance_id"], "instance")
        self.assertTrue(entry.data["devices"][0][CONF_NEEDS_PAIRING])
        await integration.async_migrate_entry(hass, entry)
        hass.config_entries.async_update_entry.assert_called_once()
        registry = MagicMock()
        item = SimpleNamespace(
            identifiers={(DOMAIN, "old")}, config_entries={"entry"},
            disabled=False, name_by_user="Renamed",
        )
        registry.async_get.return_value = item
        with (
            patch.object(integration.dr, "async_get", return_value=registry),
            patch.object(integration.ConnectorManager, "start_device") as start,
            patch.object(integration, "async_get_clientsession"),
            patch.object(integration.XiaolingMcpApi, "async_revoke", new_callable=AsyncMock) as revoke,
        ):
            await integration.async_setup_entry(hass, entry)
            registry.async_get_or_create.assert_called_once()
            integration._device_registry_updated(hass, entry)(SimpleNamespace(data={
                "action": "update", "device_id": "registry-id",
                "changes": {"name_by_user": "Old", "disabled_by": "user"},
            }))
            start.assert_not_called()
            hass.async_create_task.assert_not_called()
            await integration.async_remove_entry(hass, entry)
            await integration.async_remove_config_entry_device(hass, entry, item)
            revoke.assert_not_awaited()

    async def test_upgrade_restores_registered_devices_before_connecting(self):
        hass = MagicMock()
        devices = [
            {"device_id": key, "device_name": key, "api_token": "test",
             "connector_id": "connector-" + key, "binding_id": "binding-" + key}
            for key in ("enabled", "disabled")
        ]
        entry = SimpleNamespace(
            entry_id="entry", version=CONFIG_VERSION, data={"devices": devices},
            async_on_unload=MagicMock(),
        )
        registry = MagicMock()
        registry.async_get_device.side_effect = [
            SimpleNamespace(disabled=False), SimpleNamespace(disabled=True),
        ]
        with (
            patch.object(integration.dr, "async_get", return_value=registry),
            patch.object(integration.ConnectorManager, "start_device") as start,
        ):
            await integration.async_migrate_entry(hass, entry)
            await integration.async_setup_entry(hass, entry)
        self.assertEqual(registry.async_get_or_create.call_count, 2)
        start.assert_called_once_with(devices[0])
        hass.config_entries.async_update_entry.assert_not_called()
        registry.async_remove_device.assert_not_called()
