"""Tank Utility sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfTemperature,
    UnitOfVolume,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    ATTR_CAPACITY,
    ATTR_FUEL_TYPE,
    ATTR_HISTORY_GAS,
    ATTR_HISTORY_LEVEL,
    ATTR_HISTORY_USAGE,
    ATTR_ORIENTATION,
    ATTR_STATUS,
    DOMAIN,
)
from .coordinator import TankState, TankUtilityCoordinator, history_statistic_id

_BATTERY_OPTIONS = ["ok", "warning", "critical"]


def _round(value: float | None, places: int) -> float | None:
    if value is None:
        return None
    return round(value, places)


@dataclass(frozen=True, slots=True)
class TankUtilitySensorDescription(SensorEntityDescription):
    """A sensor tied to one field of a tank."""

    value_fn: Callable[[TankState], datetime | float | str | None] = lambda state: None
    extra_fn: Callable[[TankState], dict] | None = None


def _level_attrs(state: TankState) -> dict:
    snapshot = state.snapshot
    attrs = {
        ATTR_CAPACITY: state.capacity,
        ATTR_FUEL_TYPE: snapshot.fuel_type,
        ATTR_ORIENTATION: snapshot.orientation,
        ATTR_STATUS: snapshot.status,
        ATTR_HISTORY_LEVEL: history_statistic_id(snapshot.device_id, "level"),
        ATTR_HISTORY_USAGE: history_statistic_id(snapshot.device_id, "usage_total"),
        ATTR_HISTORY_GAS: history_statistic_id(snapshot.device_id, "usage_gas"),
    }
    return {key: value for key, value in attrs.items() if value is not None}


SENSORS: tuple[TankUtilitySensorDescription, ...] = (
    TankUtilitySensorDescription(
        key="level",
        translation_key="level",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        icon="mdi:propane-tank",
        value_fn=lambda state: _round(state.snapshot.percent, 1),
        extra_fn=_level_attrs,
    ),
    TankUtilitySensorDescription(
        key="remaining",
        translation_key="remaining",
        device_class=SensorDeviceClass.VOLUME_STORAGE,
        native_unit_of_measurement=UnitOfVolume.GALLONS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda state: _round(state.gallons_remaining, 2),
    ),
    TankUtilitySensorDescription(
        key="usage_today",
        translation_key="usage_today",
        native_unit_of_measurement=UnitOfVolume.GALLONS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        icon="mdi:fire",
        value_fn=lambda state: _round(state.gallons_used_today, 2),
    ),
    TankUtilitySensorDescription(
        key="usage_total",
        translation_key="usage_total",
        device_class=SensorDeviceClass.VOLUME,
        native_unit_of_measurement=UnitOfVolume.GALLONS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=2,
        icon="mdi:fire",
        value_fn=lambda state: _round(state.gallons_used_total, 3),
    ),
    TankUtilitySensorDescription(
        key="usage_gas",
        translation_key="usage_gas",
        device_class=SensorDeviceClass.GAS,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=4,
        icon="mdi:meter-gas",
        value_fn=lambda state: _round(state.cubic_meters_used_total, 6),
    ),
    TankUtilitySensorDescription(
        key="cost_today",
        translation_key="cost_today",
        native_unit_of_measurement="USD",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        icon="mdi:currency-usd",
        value_fn=lambda state: _round(state.cost_today, 2),
    ),
    TankUtilitySensorDescription(
        key="cost_total",
        translation_key="cost_total",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement="USD",
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        icon="mdi:currency-usd",
        value_fn=lambda state: _round(state.cost_total, 2),
    ),
    TankUtilitySensorDescription(
        key="temperature",
        translation_key="temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.FAHRENHEIT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda state: _round(state.snapshot.temperature_f, 1),
    ),
    TankUtilitySensorDescription(
        key="last_reading",
        translation_key="last_reading",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:clock-outline",
        value_fn=lambda state: state.snapshot.reading_time,
    ),
    TankUtilitySensorDescription(
        key="battery",
        translation_key="battery",
        device_class=SensorDeviceClass.ENUM,
        options=_BATTERY_OPTIONS,
        icon="mdi:battery",
        value_fn=lambda state: state.snapshot.battery_status,
    ),
    TankUtilitySensorDescription(
        key="battery_level",
        translation_key="battery_level",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda state: _round(state.snapshot.battery_percent, 0),
    ),
    TankUtilitySensorDescription(
        key="signal_strength",
        translation_key="signal_strength",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement="dBm",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda state: _round(state.snapshot.rssi, 0),
    ),
    TankUtilitySensorDescription(
        key="average_usage",
        translation_key="average_usage",
        native_unit_of_measurement="gal/d",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:chart-line",
        value_fn=lambda state: _round(state.snapshot.average_consumption, 2),
    ),
    TankUtilitySensorDescription(
        key="last_refill",
        translation_key="last_refill",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:tanker-truck",
        value_fn=lambda state: state.last_refill,
    ),
    TankUtilitySensorDescription(
        key="address",
        translation_key="address",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        icon="mdi:map-marker",
        value_fn=lambda state: state.snapshot.address,
    ),
    TankUtilitySensorDescription(
        key="last_refill_volume",
        translation_key="last_refill_volume",
        native_unit_of_measurement=UnitOfVolume.GALLONS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:tanker-truck",
        value_fn=lambda state: _round(state.last_refill_gallons, 1),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create a sensor set for every tank on the account."""

    coordinator: TankUtilityCoordinator = hass.data[DOMAIN][entry.entry_id]
    known: set[str] = set()

    def _add_new() -> None:
        added: list[TankUtilitySensor] = []
        for device_id in coordinator.data:
            if device_id in known:
                continue
            known.add(device_id)
            added.extend(
                TankUtilitySensor(coordinator, device_id, description)
                for description in SENSORS
            )
        if added:
            async_add_entities(added)

    coordinator.async_add_listener(_add_new)
    _add_new()


class TankUtilitySensor(CoordinatorEntity[TankUtilityCoordinator], SensorEntity):
    """One Tank Utility measurement."""

    _attr_has_entity_name = True
    entity_description: TankUtilitySensorDescription

    def __init__(
        self,
        coordinator: TankUtilityCoordinator,
        device_id: str,
        description: TankUtilitySensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self.entity_description = description
        self._attr_unique_id = f"{device_id}_{description.key}"

    @property
    def _state(self) -> TankState | None:
        return self.coordinator.data.get(self._device_id)

    @property
    def available(self) -> bool:
        return super().available and self._state is not None

    @property
    def native_value(self) -> datetime | float | str | None:
        state = self._state
        if state is None:
            return None
        return self.entity_description.value_fn(state)

    @property
    def extra_state_attributes(self) -> dict | None:
        state = self._state
        extra = self.entity_description.extra_fn
        if state is None or extra is None:
            return None
        return extra(state)

    @property
    def device_info(self) -> DeviceInfo:
        state = self._state
        snapshot = state.snapshot if state else None
        name = snapshot.name if snapshot else "Propane tank"
        fuel = (snapshot.fuel_type or "propane") if snapshot else "propane"
        model = "Propane monitor" if fuel.lower() == "propane" else f"{fuel} monitor"
        serial = None
        software = None
        if snapshot:
            serial = snapshot.short_id or snapshot.device_id
            software = snapshot.software
        return DeviceInfo(
            identifiers={(DOMAIN, self._device_id)},
            name=name,
            manufacturer="Tank Utility",
            model=model,
            serial_number=serial,
            sw_version=software,
            configuration_url="https://app.tankutility.com/",
        )
