"""The airtouch2 integration."""

from __future__ import annotations

from datetime import datetime, timedelta

from airtouch2.at2 import At2Client
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.event import async_track_time_interval

from .connection_guard import ConnectionGuard, close_writer
from .const import DOMAIN

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.CLIMATE, Platform.FAN]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up airtouch2 from a config entry."""

    hass.data.setdefault(DOMAIN, {})
    client = At2Client(entry.data[CONF_HOST])
    guard = ConnectionGuard(client)
    if not await client.connect():
        await client.stop()
        raise ConfigEntryNotReady(
            f"Airtouch2 client failed to connect to {entry.data[CONF_HOST]}"
        )
    client.run()
    await client.wait_for_ac()
    if not client.aircons_by_id:
        await client.stop()
        raise ConfigEntryNotReady("No AC units were found")
    hass.data[DOMAIN][entry.entry_id] = client
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    @callback
    def check_silence(_now: datetime) -> None:
        guard.check_silence()

    entry.async_on_unload(
        async_track_time_interval(hass, check_silence, timedelta(minutes=1))
    )

    # Reload entry when its updated.
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        client: At2Client = hass.data[DOMAIN][entry.entry_id]
        try:
            await client.stop()
        except OSError:
            # The listener had already failed; do not block the reload.
            await close_writer(client._client._writer)
        hass.data[DOMAIN].pop(entry.entry_id)

    return unload_ok


async def async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the config entry when it changed."""
    await hass.config_entries.async_reload(entry.entry_id)
