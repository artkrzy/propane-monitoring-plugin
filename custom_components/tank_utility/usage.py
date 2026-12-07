"""Pure tank-level, usage, and history calculations.

These functions do not talk to Home Assistant or the network so they can be
tested directly. Refills (a level jump up) add no usage. A repeated timestamp
is ignored so polling the same reading cannot double-count.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime, time, timezone
from typing import Any
from zoneinfo import ZoneInfo

from .const import GALLONS_TO_CUBIC_METERS, REFILL_JUMP_PERCENT

UTC = timezone.utc


@dataclass(frozen=True, slots=True)
class LevelReading:
    """One tank level sample."""

    when: datetime
    percent: float


@dataclass(frozen=True, slots=True)
class DailyConsumption:
    """Gallons Tank Utility already computed for one calendar day."""

    day: date
    gallons: float
    temperature_f: float | None = None


@dataclass(frozen=True, slots=True)
class DeviceHistory:
    """Historical samples for one monitor."""

    readings: tuple[LevelReading, ...] = ()
    consumption: tuple[DailyConsumption, ...] = ()


@dataclass(slots=True)
class UsageMemory:
    """Usage accumulated from readings this integration has applied."""

    last_percent: float | None = None
    last_reading: datetime | None = None
    cumulative_gallons: float = 0.0
    cumulative_cost: float = 0.0
    daily_date: date | None = None
    daily_gallons: float = 0.0
    daily_cost: float = 0.0
    last_refill: datetime | None = None
    last_refill_gallons: float | None = None


def parse_epoch(value: int | float) -> datetime:
    """Parse a Tank Utility epoch that may be seconds or milliseconds."""

    stamp = float(value)
    if stamp > 10**11:
        stamp = stamp / 1000.0
    return datetime.fromtimestamp(stamp, tz=UTC)


def parse_reading_time(reading: dict[str, Any]) -> datetime | None:
    """Return the reading time from ``time_iso`` or the numeric ``time``."""

    iso = reading.get("time_iso")
    if isinstance(iso, str) and iso:
        text = iso.replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            parsed = None
        else:
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=UTC)
            return parsed
    raw = reading.get("time")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return parse_epoch(raw)
    return None


def as_float(value: Any) -> float | None:
    """Coerce an API number, ignoring booleans and blank values."""

    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def gallons_from_percent(percent: float, capacity: float) -> float:
    """Convert a percent-full reading to gallons."""

    return percent / 100.0 * capacity


def cubic_meters_from_gallons(gallons: float) -> float:
    """Convert gallons to cubic meters for the gas device class."""

    return gallons * GALLONS_TO_CUBIC_METERS


def hour_start(when: datetime) -> datetime:
    """UTC hour containing ``when``.

    Statistic timestamps have to sit on an hour boundary. Flooring in UTC
    keeps that true for every time zone, including those offset by 30 minutes.
    US local midnights already fall on a UTC hour, so a day's consumption
    stays on that local day.
    """

    utc = when.astimezone(UTC)
    return utc.replace(minute=0, second=0, microsecond=0)


def apply_reading(
    memory: UsageMemory,
    percent: float,
    when: datetime,
    capacity: float | None,
    price: float,
    tz: ZoneInfo,
    *,
    refill_jump: float = REFILL_JUMP_PERCENT,
) -> UsageMemory:
    """Apply one new reading.

    The same or an older timestamp is ignored. An upward jump of at least
    ``refill_jump`` percentage points is a delivery: it is recorded and is
    not subtracted from usage. Smaller rises are gauge noise and also add
    no usage. A drop becomes gallons only when the tank capacity is known.
    """

    if memory.last_reading is not None and when <= memory.last_reading:
        return memory

    updated = replace(memory)
    local_day = when.astimezone(tz).date()
    if updated.daily_date != local_day:
        updated.daily_date = local_day
        updated.daily_gallons = 0.0
        updated.daily_cost = 0.0

    if updated.last_percent is not None:
        rise = percent - updated.last_percent
        drop = updated.last_percent - percent
        if rise >= refill_jump:
            updated.last_refill = when
            updated.last_refill_gallons = (
                gallons_from_percent(rise, capacity) if capacity else None
            )
        elif drop > 0 and capacity:
            used = gallons_from_percent(drop, capacity)
            cost = used * max(price, 0.0)
            updated.cumulative_gallons += used
            updated.cumulative_cost += cost
            updated.daily_gallons += used
            updated.daily_cost += cost

    updated.last_percent = percent
    updated.last_reading = when
    return updated


def _mean_rows(
    points: list[tuple[datetime, float]], now: datetime
) -> list[dict[str, Any]]:
    """Hourly mean/min/max rows, excluding the still-open current hour."""

    current = hour_start(now)
    buckets: dict[datetime, list[float]] = {}
    for when, value in points:
        start = hour_start(when)
        if start >= current:
            continue
        buckets.setdefault(start, []).append(value)
    rows: list[dict[str, Any]] = []
    for start in sorted(buckets):
        values = buckets[start]
        rows.append(
            {
                "start": start,
                "mean": sum(values) / len(values),
                "min": min(values),
                "max": max(values),
                "state": values[-1],
            }
        )
    return rows


def _sum_rows(
    events: list[tuple[datetime, float]], now: datetime
) -> list[dict[str, Any]]:
    """Hourly cumulative-sum rows. The last total in each hour wins."""

    current = hour_start(now)
    by_hour: dict[datetime, float] = {}
    for when, total in events:
        start = hour_start(when)
        if start >= current:
            continue
        by_hour[start] = total
    return [
        {"start": start, "sum": total, "state": total}
        for start, total in sorted(by_hour.items())
    ]


def _local_midnight(day: date, tz: ZoneInfo) -> datetime:
    return datetime.combine(day, time.min, tzinfo=tz)


def build_history_statistics(
    history: DeviceHistory,
    capacity: float | None,
    price: float,
    tz: ZoneInfo,
    now: datetime,
) -> dict[str, list[dict[str, Any]]]:
    """Build external long-term statistic rows from Tank Utility history.

    Daily ``consumption`` records are Tank Utility's own gallon totals, so
    they are preferred over a level delta (they already exclude deliveries).
    Level history always comes from the reading series. Readings newer than
    the last consumption day extend the usage total, and a delivery in that
    gap is not counted as negative usage.
    """

    readings = tuple(sorted(history.readings, key=lambda item: item.when))
    consumption = tuple(sorted(history.consumption, key=lambda item: item.day))

    level_rows = _mean_rows([(item.when, item.percent) for item in readings], now)
    remaining_rows: list[dict[str, Any]] = []
    if capacity:
        remaining_rows = _mean_rows(
            [
                (item.when, gallons_from_percent(item.percent, capacity))
                for item in readings
            ],
            now,
        )

    usage_events: list[tuple[datetime, float]] = []
    cost_events: list[tuple[datetime, float]] = []
    daily_events: list[tuple[datetime, float]] = []
    temp_points: list[tuple[datetime, float]] = []

    if consumption:
        cumulative = 0.0
        cumulative_cost = 0.0
        for point in consumption:
            used = max(point.gallons, 0.0)
            cumulative += used
            cumulative_cost += used * max(price, 0.0)
            when = _local_midnight(point.day, tz)
            usage_events.append((when, cumulative))
            cost_events.append((when, cumulative_cost))
            daily_events.append((when, used))
            if point.temperature_f is not None:
                temp_points.append((when, point.temperature_f))

        cutoff = datetime.combine(consumption[-1].day, time.max, tzinfo=tz)
        prior = [item for item in readings if item.when <= cutoff]
        after = [item for item in readings if item.when > cutoff]
        baseline = UsageMemory(
            cumulative_gallons=cumulative,
            cumulative_cost=cumulative_cost,
            daily_date=consumption[-1].day,
            daily_gallons=max(consumption[-1].gallons, 0.0),
            daily_cost=max(consumption[-1].gallons, 0.0) * max(price, 0.0),
        )
        if prior:
            baseline.last_percent = prior[-1].percent
            baseline.last_reading = prior[-1].when
        for item in after:
            baseline = apply_reading(
                baseline, item.percent, item.when, capacity, price, tz
            )
            usage_events.append((item.when, baseline.cumulative_gallons))
            cost_events.append((item.when, baseline.cumulative_cost))
            daily_events.append((item.when, baseline.daily_gallons))
    else:
        memory = UsageMemory()
        for item in readings:
            memory = apply_reading(
                memory, item.percent, item.when, capacity, price, tz
            )
            usage_events.append((item.when, memory.cumulative_gallons))
            cost_events.append((item.when, memory.cumulative_cost))
            daily_events.append((item.when, memory.daily_gallons))

    stats = {
        "level": level_rows,
        "remaining": remaining_rows,
        "usage_today": _mean_rows(daily_events, now),
        "usage_total": _sum_rows(usage_events, now),
        "usage_gas": _sum_rows(
            [(when, cubic_meters_from_gallons(total)) for when, total in usage_events],
            now,
        ),
        "cost_total": _sum_rows(cost_events, now),
        "temperature": _mean_rows(temp_points, now),
    }
    return {key: rows for key, rows in stats.items() if rows}


def memory_to_dict(memory: UsageMemory) -> dict[str, Any]:
    """Serialize usage memory for Home Assistant storage."""

    return {
        "last_percent": memory.last_percent,
        "last_reading": memory.last_reading.isoformat() if memory.last_reading else None,
        "cumulative_gallons": memory.cumulative_gallons,
        "cumulative_cost": memory.cumulative_cost,
        "daily_date": memory.daily_date.isoformat() if memory.daily_date else None,
        "daily_gallons": memory.daily_gallons,
        "daily_cost": memory.daily_cost,
        "last_refill": memory.last_refill.isoformat() if memory.last_refill else None,
        "last_refill_gallons": memory.last_refill_gallons,
    }


def memory_from_dict(data: dict[str, Any] | None) -> UsageMemory:
    """Restore usage memory. Missing data starts a new baseline."""

    if not data:
        return UsageMemory()

    def _dt(value: Any) -> datetime | None:
        if not isinstance(value, str) or not value:
            return None
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed

    def _date(value: Any) -> date | None:
        if not isinstance(value, str) or not value:
            return None
        return date.fromisoformat(value)

    return UsageMemory(
        last_percent=as_float(data.get("last_percent")),
        last_reading=_dt(data.get("last_reading")),
        cumulative_gallons=as_float(data.get("cumulative_gallons")) or 0.0,
        cumulative_cost=as_float(data.get("cumulative_cost")) or 0.0,
        daily_date=_date(data.get("daily_date")),
        daily_gallons=as_float(data.get("daily_gallons")) or 0.0,
        daily_cost=as_float(data.get("daily_cost")) or 0.0,
        last_refill=_dt(data.get("last_refill")),
        last_refill_gallons=as_float(data.get("last_refill_gallons")),
    )
