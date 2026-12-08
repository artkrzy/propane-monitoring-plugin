"""Unit tests for usage math and API payload parsing."""

from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from custom_components.tank_utility.api import parse_device, parse_history_payloads, token_expiry
from custom_components.tank_utility.usage import (
    DailyConsumption,
    DeviceHistory,
    LevelReading,
    UsageMemory,
    apply_reading,
    build_history_statistics,
    cubic_meters_from_gallons,
    gallons_from_percent,
    parse_reading_time,
)

UTC = timezone.utc
NY = ZoneInfo("America/New_York")


def _at(day: str, hour: int = 16) -> datetime:
    return datetime.fromisoformat(f"{day}T{hour:02d}:00:00+00:00")


def test_documented_device_payload_parses_level_and_gallons() -> None:
    """The sample in the public API docs is percent, Fahrenheit, and epoch ms."""

    payload = {
        "device": {
            "name": "Sample Device",
            "address": "6 Dane St., Somerville, MA 02143, USA",
            "capacity": 100,
            "lastReading": {
                "tank": 20,
                "temperature": 72.12,
                "time": 1444338760345,
                "time_iso": "2015-10-08T21:12:40.345Z",
            },
        }
    }
    snapshot = parse_device("54df6a066667531535371367", payload)
    assert snapshot.name == "Sample Device"
    assert snapshot.percent == 20
    assert snapshot.capacity == 100
    assert snapshot.temperature_f == 72.12
    assert snapshot.reading_time == datetime(
        2015, 10, 8, 21, 12, 40, 345000, tzinfo=UTC
    )
    assert gallons_from_percent(snapshot.percent, snapshot.capacity) == 20
    assert snapshot.battery_status is None


def test_extended_device_fields_from_community_clients() -> None:
    """Battery flags, RSSI, and the short serial are optional extras."""

    snapshot = parse_device(
        "54df6a066667531535371367",
        {
            "device": {
                "name": "Great Valley",
                "capacity": "500",
                "fuel_type": "propane",
                "battery_warn": False,
                "battery_crit": True,
                "average_consumption": 1.8,
                "shortDeviceId": "6MTKPXNC",
                "telemetry": [{"rssi": -68}],
                "lastReading": {
                    "tank": "40.5",
                    "temperature": 30,
                    "time": 1_700_000_000,
                    "battery": 15,
                },
            }
        },
    )
    assert snapshot.capacity == 500
    assert snapshot.percent == 40.5
    assert snapshot.battery_status == "critical"
    assert snapshot.battery_percent == 15
    assert snapshot.rssi == -68
    assert snapshot.short_id == "6MTKPXNC"
    assert snapshot.fuel_type == "propane"
    assert snapshot.average_consumption == 1.8
    assert snapshot.reading_time == datetime.fromtimestamp(1_700_000_000, tz=UTC)


def test_battery_warning_without_critical_flag() -> None:
    snapshot = parse_device(
        "abc",
        {"device": {"name": "Tank", "battery_warn": True, "lastReading": {"tank": 10}}},
    )
    assert snapshot.battery_status == "warning"


def test_drop_counts_as_gallons_and_a_refill_does_not() -> None:
    memory = UsageMemory()
    memory = apply_reading(memory, 80, _at("2024-12-01"), 500, 2.61, UTC)
    assert memory.cumulative_gallons == 0
    assert memory.daily_gallons == 0

    memory = apply_reading(memory, 76, _at("2024-12-02"), 500, 2.61, UTC)
    assert memory.cumulative_gallons == 20
    assert memory.daily_gallons == 20
    assert memory.cumulative_cost == 20 * 2.61
    assert memory.last_refill is None

    memory = apply_reading(memory, 95, _at("2024-12-03"), 500, 2.61, UTC)
    assert memory.cumulative_gallons == 20
    assert memory.daily_gallons == 0
    assert memory.last_refill == _at("2024-12-03")
    assert memory.last_refill_gallons == gallons_from_percent(19, 500)

    memory = apply_reading(memory, 90, _at("2024-12-04"), 500, 2.61, UTC)
    assert memory.cumulative_gallons == 45
    assert memory.daily_gallons == 25


def test_same_timestamp_and_small_rise_are_not_usage() -> None:
    memory = apply_reading(UsageMemory(), 50, _at("2024-12-01"), 500, 2.61, UTC)
    again = apply_reading(memory, 40, _at("2024-12-01"), 500, 2.61, UTC)
    assert again.cumulative_gallons == 0
    assert again.last_percent == 50

    noise = apply_reading(memory, 51, _at("2024-12-02"), 500, 2.61, UTC)
    assert noise.cumulative_gallons == 0
    assert noise.last_refill is None
    assert noise.last_percent == 51


def test_daily_usage_resets_on_the_local_day() -> None:
    # 15:00 and 22:00 UTC are both December 1 in New York (UTC-5).
    memory = apply_reading(UsageMemory(), 80, _at("2024-12-01", 15), 500, 2.0, NY)
    memory = apply_reading(memory, 78, _at("2024-12-01", 22), 500, 2.0, NY)
    assert memory.daily_date == date(2024, 12, 1)
    assert memory.daily_gallons == 10

    memory = apply_reading(memory, 76, _at("2024-12-02", 15), 500, 2.0, NY)
    assert memory.daily_date == date(2024, 12, 2)
    assert memory.daily_gallons == 10
    assert memory.cumulative_gallons == 20


def test_history_prefers_consumption_and_ignores_the_same_day_level_drop() -> None:
    history = DeviceHistory(
        readings=(
            LevelReading(_at("2024-12-01"), 80),
            LevelReading(_at("2024-12-02"), 70),
            LevelReading(_at("2024-12-03"), 90),
        ),
        consumption=(
            DailyConsumption(date(2024, 12, 1), 0, 40),
            DailyConsumption(date(2024, 12, 2), 12.5, 28),
        ),
    )
    now = _at("2024-12-04")
    stats = build_history_statistics(history, 500, 2.61, UTC, now)

    usage = {row["start"]: row["sum"] for row in stats["usage_total"]}
    assert usage[datetime(2024, 12, 1, tzinfo=UTC)] == 0
    assert usage[datetime(2024, 12, 2, tzinfo=UTC)] == 12.5
    # The Dec 3 reading is after the last consumption day and is a refill.
    assert usage[datetime(2024, 12, 3, 16, tzinfo=UTC)] == 12.5
    assert stats["usage_gas"][-1]["sum"] == cubic_meters_from_gallons(12.5)
    assert stats["level"][-1]["state"] == 90
    assert stats["temperature"][1]["mean"] == 28
    assert all(row["start"].minute == 0 for row in stats["usage_total"])


def test_level_only_history_counts_a_drop_and_skips_a_refill() -> None:
    history = DeviceHistory(
        readings=(
            LevelReading(_at("2024-11-01"), 60),
            LevelReading(_at("2024-11-02"), 50),
            LevelReading(_at("2024-11-03"), 80),
        )
    )
    stats = build_history_statistics(history, 100, 2.61, UTC, _at("2024-11-04"))
    totals = [row["sum"] for row in stats["usage_total"]]
    assert totals == [0, 10, 10]


def test_firebase_history_shape() -> None:
    history = parse_history_payloads(
        {
            "push1": {"time": 1_733_328_000_000, "tank": 80, "hide": False},
            "push2": {"time": 1_733_414_400_000, "tank": 10, "hide": True},
        },
        {
            "20241201": {"consumption": 4.5, "temp": 33.2},
            "20241202": {"consumption": -1, "hide": True},
            "not-a-day": {"consumption": 9},
        },
    )
    assert len(history.readings) == 1
    assert history.readings[0].percent == 80
    assert history.consumption == (
        DailyConsumption(date(2024, 12, 1), 4.5, 33.2),
    )


def test_token_expiry_accepts_seconds_and_milliseconds() -> None:
    # {"exp": 1438224081} -> header.eyJleHAiOjE0MzgyMjQwODF9.sig
    seconds = token_expiry("aaa.eyJleHAiOjE0MzgyMjQwODF9.sig")
    millis = token_expiry("aaa.eyJleHAiOjE0MzgyMjQwODEwMDB9.sig")
    assert seconds == datetime.fromtimestamp(1438224081, tz=UTC)
    assert millis == datetime.fromtimestamp(1438224081, tz=UTC)
    assert token_expiry("not-a-jwt") is None


def test_reading_time_falls_back_to_epoch_seconds() -> None:
    parsed = parse_reading_time({"time": 1_444_338_760})
    assert parsed == datetime.fromtimestamp(1_444_338_760, tz=UTC)
