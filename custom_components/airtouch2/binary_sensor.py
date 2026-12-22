"""AirTouch 2 spill sensors.

The AirTouch 2 opens its spill zones by itself when the open dampers cannot
take all the air. Its status message has a spill flag for each AC and for each
zone; the damper percentage does not show it.
"""
from __future__ import annotations

from typing import final

from airtouch2.at2 import At2Aircon, At2Client, At2Group

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the AirTouch 2 spill sensors."""
    client: At2Client = hass.data[DOMAIN][config_entry.entry_id]
    entities: list[BinarySensorEntity] = [
        Airtouch2SpillSensor(ac, f"at2_ac_{ac.info.number}", f"AC {ac.info.name}")
        for ac in client.aircons_by_id.values()
    ]
    entities += [
        Airtouch2SpillSensor(
            group, f"airtouch2_group_{group.info.number}", group.info.name
        )
        for group in client.groups_by_id.values()
    ]

    if entities:
        async_add_entities(entities)


@final
class Airtouch2SpillSensor(BinarySensorEntity):
    """On while the AirTouch 2 reports that this AC or zone is spilling."""

    _attr_should_poll: bool = False
    _attr_icon: str = "mdi:valve-open"

    def __init__(
        self, source: At2Aircon | At2Group, device_id: str, device_name: str
    ) -> None:
        """Initialize the sensor on the existing AC or zone device."""
        self._source = source
        self._attr_unique_id = f"{device_id}_spill"
        self._attr_name = f"{device_name} Spill"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=device_name,
            manufacturer="Polyaire",
            model="Airtouch 2",
        )

    async def async_added_to_hass(self) -> None:
        """Update whenever the AC or zone receives new data."""
        self.async_on_remove(self._source.add_callback(self.async_write_ha_state))

    @property
    def is_on(self) -> bool:
        """Return if the AC or zone is spilling."""
        return self._source.info.spill
