"""Data update coordinator for Tank Utility."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    DEVICE_ID_RE,
    CannotConnect,
    DeviceSnapshot,
    HistoryUnavailable,
    InvalidAuth,
    TankUtilityClient,
)
from .const import (
    CONF_PRICE,
    CONF_SCAN_INTERVAL,
    CONF_TANK_CAPACITY,
    DEFAULT_PRICE,
    DEFAULT_SCAN_INTERVAL_HOURS,
    DOMAIN,
    MAX_SCAN_INTERVAL_HOURS,
    MIN_SCAN_INTERVAL_HOURS,
)
from .usage import (
    DailyConsumption,
    DeviceHistory,
    LevelReading,
    apply_reading,
    build_history_statistics,
    cubic_meters_from_gallons,
    gallons_from_percent,
    memory_from_dict,
    memory_to_dict,
)

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
_HISTORY_RETRY = timedelta(hours=24)

# External statistic metadata. mean_type and unit_class are attached when
# this Home Assistant version provides them (required from 2025.10 onward).
_STAT_META = {
    "level": ("Propane level", "%", False, True, None),
    "remaining": ("Propane remaining", "gal", False, True, "volume"),
    "usage_today": ("Propane used today", "gal", False, True, "volume"),
    "usage_total": ("Propane used", "gal", True, False, "volume"),
    "usage_gas": ("Propane used (gas)", "m³", True, False, "volume"),
    "cost_total": ("Estimated propane cost", "USD", True, False, None),
    "temperature": ("Tank monitor temperature", "°F", False, True, "temperature"),
}


def scan_interval_hours(entry: ConfigEntry) -> int:
    """Return the configured poll interval in hours, clamped to a safe range."""

    raw = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_HOURS)
    try:
        hours = int(float(raw))
    except (TypeError, ValueError):
        hours = DEFAULT_SCAN_INTERVAL_HOURS
    return min(MAX_SCAN_INTERVAL_HOURS, max(MIN_SCAN_INTERVAL_HOURS, hours))


def capacity_override(entry: ConfigEntry) -> float | None:
    """Return a user capacity in gallons, or None to use the API value."""

    raw = entry.options.get(CONF_TANK_CAPACITY, 0)
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    return value


def price_per_gallon(entry: ConfigEntry) -> float:
    """Return the configured price, falling back to the current default."""

    raw = entry.options.get(CONF_PRICE, DEFAULT_PRICE)
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_PRICE
    return max(value, 0.0)


def history_statistic_id(device_id: str, key: str) -> str:
    """External statistic id for one device and series."""

    if DEVICE_ID_RE.fullmatch(device_id) is None:
        raise ValueError("Refusing to build a statistic id from this device id")
    return f"{DOMAIN}:{key}_{device_id}"


@dataclass(slots=True)
class TankState:
    """Everything the entity platforms need for one monitor."""

    snapshot: DeviceSnapshot
    capacity: float | None
    gallons_remaining: float | None
    gallons_used_today: float
    gallons_used_total: float
    cubic_meters_used_total: float
    cost_today: float
    cost_total: float
    price: float
    last_refill: datetime | None
    last_refill_gallons: float | None
    history_available: bool


class TankUtilityCoordinator(DataUpdateCoordinator[dict[str, TankState]]):
    """Poll Tank Utility and keep per-tank usage across restarts."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: TankUtilityClient,
    ) -> None:
        self.client = client
        self.entry = entry
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self._records: dict[str, Any] = {"devices": {}}
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(hours=scan_interval_hours(entry)),
        )

    async def async_load(self) -> None:
        """Load persisted usage and cached history."""

        stored = await self._store.async_load()
        if isinstance(stored, dict):
            stored.setdefault("devices", {})
            self._records = stored

    async def _async_update_data(self) -> dict[str, TankState]:
        try:
            device_ids = await self.client.async_list_devices()
        except InvalidAuth as err:
            raise ConfigEntryAuthFailed("Tank Utility rejected the login") from err
        except CannotConnect as err:
            raise UpdateFailed(str(err)) from err

        if not device_ids:
            raise UpdateFailed("Tank Utility returned no tank monitors")

        snapshots: list[DeviceSnapshot] = []
        for device_id in device_ids:
            try:
                snapshots.append(await self.client.async_get_device(device_id))
            except InvalidAuth as err:
                raise ConfigEntryAuthFailed(
                    "Tank Utility rejected the login"
                ) from err
            except CannotConnect as err:
                raise UpdateFailed(str(err)) from err

        now = dt_util.utcnow()
        tz = dt_util.get_default_time_zone()
        override = capacity_override(self.entry)
        price = price_per_gallon(self.entry)
        states: dict[str, TankState] = {}

        for snapshot in snapshots:
            record = self._device_record(snapshot.device_id)
            memory = memory_from_dict(record.get("memory"))
            capacity = override if override is not None else snapshot.capacity
            history = await self._async_history(snapshot, record, now)
            if (
                snapshot.percent is not None
                and snapshot.reading_time is not None
            ):
                memory = apply_reading(
                    memory,
                    snapshot.percent,
                    snapshot.reading_time,
                    capacity,
                    price,
                    tz,
                )
            record["memory"] = memory_to_dict(memory)
            await self._publish_history(
                snapshot, history, capacity, price, tz, now, record
            )

            gallons_remaining = None
            if capacity is not None and snapshot.percent is not None:
                gallons_remaining = gallons_from_percent(snapshot.percent, capacity)
            states[snapshot.device_id] = TankState(
                snapshot=snapshot,
                capacity=capacity,
                gallons_remaining=gallons_remaining,
                gallons_used_today=memory.daily_gallons,
                gallons_used_total=memory.cumulative_gallons,
                cubic_meters_used_total=cubic_meters_from_gallons(
                    memory.cumulative_gallons
                ),
                cost_today=memory.daily_cost,
                cost_total=memory.cumulative_cost,
                price=price,
                last_refill=memory.last_refill,
                last_refill_gallons=memory.last_refill_gallons,
                history_available=bool(record.get("history")),
            )

        self._store.async_delay_save(lambda: self._records, 1)
        return states

    def _device_record(self, device_id: str) -> dict[str, Any]:
        devices = self._records.setdefault("devices", {})
        record = devices.get(device_id)
        if not isinstance(record, dict):
            record = {}
            devices[device_id] = record
        return record

    async def _async_history(
        self,
        snapshot: DeviceSnapshot,
        record: dict[str, Any],
        now: datetime,
    ) -> DeviceHistory | None:
        cached = record.get("history")
        if isinstance(cached, dict):
            return _history_from_cache(cached)

        retry_after = _parse_dt(record.get("history_retry_after"))
        if retry_after is not None and now < retry_after:
            return None

        try:
            history = await self.client.async_get_history(snapshot.device_id)
        except HistoryUnavailable as err:
            _LOGGER.info("Propane history for %s is not available yet", snapshot.name)
            _LOGGER.debug("Propane history provider error: %s", err)
            record["history_retry_after"] = (now + _HISTORY_RETRY).isoformat()
            return None

        record["history"] = _history_to_cache(history)
        record.pop("history_retry_after", None)
        record["history_published"] = False
        if history.readings or history.consumption:
            _LOGGER.info(
                "Loaded %s level readings and %s daily consumption records for %s",
                len(history.readings),
                len(history.consumption),
                snapshot.name,
            )
        return history

    async def _publish_history(
        self,
        snapshot: DeviceSnapshot,
        history: DeviceHistory | None,
        capacity: float | None,
        price: float,
        tz: Any,
        now: datetime,
        record: dict[str, Any],
    ) -> None:
        if record.get("history_published"):
            return
        if history is None or not (history.readings or history.consumption):
            return
        if "recorder" not in self.hass.config.components:
            return
        stats = await self.hass.async_add_executor_job(
            build_history_statistics, history, capacity, price, tz, now
        )
        if not stats:
            return
        try:
            from homeassistant.components.recorder.statistics import (
                async_add_external_statistics,
            )
        except ImportError:
            _LOGGER.debug("Recorder statistics API is not available")
            return

        try:
            for key, rows in stats.items():
                async_add_external_statistics(
                    self.hass,
                    _statistic_metadata(snapshot, key),
                    rows,
                )
        except HomeAssistantError as err:
            _LOGGER.warning(
                "Could not store propane history for %s: %s", snapshot.name, err
            )
            return
        record["history_published"] = True


def _statistic_metadata(snapshot: DeviceSnapshot, key: str) -> dict[str, Any]:
    name, unit, has_sum, has_mean, unit_class = _STAT_META[key]
    meta: dict[str, Any] = {
        "has_mean": has_mean,
        "has_sum": has_sum,
        "name": f"{snapshot.name} {name}",
        "source": DOMAIN,
        "statistic_id": history_statistic_id(snapshot.device_id, key),
        "unit_of_measurement": unit,
    }
    try:
        from homeassistant.components.recorder.models import statistics as stat_models
    except ImportError:
        stat_models = None
    mean_type = getattr(stat_models, "StatisticMeanType", None) if stat_models else None
    if mean_type is not None:
        meta["mean_type"] = mean_type.ARITHMETIC if has_mean else mean_type.NONE
        meta["unit_class"] = unit_class
    return meta


def _history_to_cache(history: DeviceHistory) -> dict[str, Any]:
    return {
        "readings": [
            [item.when.isoformat(), item.percent] for item in history.readings
        ],
        "consumption": [
            [item.day.isoformat(), item.gallons, item.temperature_f]
            for item in history.consumption
        ],
    }


def _history_from_cache(cached: dict[str, Any]) -> DeviceHistory:
    readings = []
    for item in cached.get("readings") or []:
        if not isinstance(item, list) or len(item) < 2:
            continue
        when = _parse_dt(item[0])
        if when is None:
            continue
        try:
            percent = float(item[1])
        except (TypeError, ValueError):
            continue
        readings.append(LevelReading(when=when, percent=percent))

    consumption = []
    for item in cached.get("consumption") or []:
        if not isinstance(item, list) or len(item) < 2:
            continue
        try:
            day = datetime.fromisoformat(str(item[0])).date()
            gallons = float(item[1])
        except (TypeError, ValueError):
            continue
        temperature = None
        if len(item) > 2 and item[2] is not None:
            try:
                temperature = float(item[2])
            except (TypeError, ValueError):
                temperature = None
        consumption.append(
            DailyConsumption(day=day, gallons=gallons, temperature_f=temperature)
        )
    return DeviceHistory(readings=tuple(readings), consumption=tuple(consumption))


def _parse_dt(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt_util.UTC)
    return parsed
