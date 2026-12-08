"""Connectivity sensor for a Tank Utility monitor."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN, STALE_AFTER
from .coordinator import TankUtilityCoordinator

_OFFLINE_STATUS = {"offline", "disconnected", "error", "lost"}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create a connectivity sensor for every tank."""

    coordinator: TankUtilityCoordinator = hass.data[DOMAIN][entry.entry_id]
    known: set[str] = set()

    def _add_new() -> None:
        added = []
        for device_id in coordinator.data:
            if device_id in known:
                continue
            known.add(device_id)
            added.append(TankUtilityConnectivity(coordinator, device_id))
        if added:
            async_add_entities(added)

    coordinator.async_add_listener(_add_new)
    _add_new()


class TankUtilityConnectivity(
    CoordinatorEntity[TankUtilityCoordinator], BinarySensorEntity
):
    """On when the latest reading is recent.

    The monitor reports about once a day. A reading older than 48 hours,
    or a status the API marks offline, means the link is down.
    """

    _attr_has_entity_name = True
    _attr_translation_key = "connectivity"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator: TankUtilityCoordinator, device_id: str) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self._attr_unique_id = f"{device_id}_connectivity"

    @property
    def available(self) -> bool:
        return super().available and self._device_id in self.coordinator.data

    @property
    def is_on(self) -> bool | None:
        state = self.coordinator.data.get(self._device_id)
        if state is None:
            return None
        status = (state.snapshot.status or "").strip().lower()
        if status in _OFFLINE_STATUS:
            return False
        reading_time = state.snapshot.reading_time
        if reading_time is None:
            return None
        return dt_util.utcnow() - reading_time <= STALE_AFTER

    @property
    def device_info(self) -> DeviceInfo:
        state = self.coordinator.data.get(self._device_id)
        name = state.snapshot.name if state else "Propane tank"
        return DeviceInfo(
            identifiers={(DOMAIN, self._device_id)},
            name=name,
            manufacturer="Tank Utility",
            configuration_url="https://app.tankutility.com/",
        )
