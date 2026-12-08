"""Integration tests against a mocked Tank Utility account."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from aioresponses import CallbackResult, aioresponses
from homeassistant.helpers import entity_registry as er
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.tank_utility.const import (
    CONF_PRICE,
    CONF_SCAN_INTERVAL,
    CONF_TANK_CAPACITY,
    DOMAIN,
)
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from tests.conftest import DEVICE_ID, EMAIL, PASSWORD, device_payload

UTC = timezone.utc


def _use_gallons(hass) -> None:
    """The test Home Assistant defaults to metric, which converts gallons to liters."""

    hass.config.units = US_CUSTOMARY_SYSTEM


def _entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        unique_id=EMAIL,
        data={CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD},
        options={CONF_SCAN_INTERVAL: 4, CONF_TANK_CAPACITY: 0, CONF_PRICE: 2.61},
    )


def _entity_id(hass, domain: str, suffix: str) -> str:
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(domain, DOMAIN, f"{DEVICE_ID}_{suffix}")
    assert entity_id, suffix
    return entity_id


def _state(hass, domain: str, suffix: str):
    return hass.states.get(_entity_id(hass, domain, suffix))


def _native(hass, suffix: str):
    entity_id = _entity_id(hass, "sensor", suffix)
    return hass.data["entity_components"]["sensor"].get_entity(entity_id)


async def test_setup_creates_tank_entities(hass, mock_tank_api) -> None:
    _use_gallons(hass)
    fresh = datetime.now(UTC) - timedelta(hours=2)
    body = device_payload(80, when_ms=int(fresh.timestamp() * 1000))
    entry = _entry()
    entry.add_to_hass(hass)
    with aioresponses() as mocked:
        mock_tank_api(mocked, device_body=body)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    level = _state(hass, "sensor", "level")
    assert float(level.state) == pytest.approx(80)
    assert "short_id" not in level.attributes
    assert "address" not in level.attributes
    assert level.attributes["capacity"] == 500
    address = er.async_get(hass).async_get(
        _entity_id(hass, "sensor", "address")
    )
    assert address is not None
    assert address.disabled_by == er.RegistryEntryDisabler.INTEGRATION
    assert level.attributes["history_statistic_level"] == f"{DOMAIN}:level_{DEVICE_ID}"

    remaining = _state(hass, "sensor", "remaining")
    assert float(remaining.state) == pytest.approx(400)
    assert remaining.attributes["device_class"] == "volume_storage"
    assert remaining.attributes["state_class"] == "measurement"

    used = _state(hass, "sensor", "usage_total")
    assert float(used.state) == pytest.approx(0)
    assert used.attributes["device_class"] == "volume"
    assert used.attributes["state_class"] == "total_increasing"
    assert used.attributes["unit_of_measurement"] == "gal"

    gas = _state(hass, "sensor", "usage_gas")
    gas_entity = _native(hass, "usage_gas")
    assert float(gas.state) == pytest.approx(0)
    assert gas.attributes["device_class"] == "gas"
    assert gas.attributes["state_class"] == "total_increasing"
    assert gas_entity.native_unit_of_measurement == "m³"
    assert gas_entity.native_value == pytest.approx(0)

    today = _state(hass, "sensor", "usage_today")
    assert float(today.state) == pytest.approx(0)
    assert today.attributes["unit_of_measurement"] == "gal"

    assert float(_state(hass, "sensor", "temperature").state) == pytest.approx(38.5)
    assert _state(hass, "sensor", "temperature").attributes["unit_of_measurement"] == "°F"
    assert _state(hass, "sensor", "battery").state == "ok"
    assert float(_state(hass, "sensor", "average_usage").state) == pytest.approx(1.8)
    assert _state(hass, "binary_sensor", "connectivity").state == "on"
    assert _state(hass, "sensor", "last_reading").state != "unknown"

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_usage_drop_cost_and_refill(hass, mock_tank_api) -> None:
    """A level drop becomes gallons and cost. A later delivery does not go negative."""

    _use_gallons(hass)
    second = datetime.now(UTC) - timedelta(hours=1)
    first = second - timedelta(days=1)
    third = second + timedelta(minutes=30)
    payloads = [
        device_payload(80, when_ms=int(first.timestamp() * 1000)),
        device_payload(76, when_ms=int(second.timestamp() * 1000)),
        device_payload(95, when_ms=int(third.timestamp() * 1000)),
    ]
    cursor = {"n": 0}

    def device_callback(url, **kwargs):
        body = payloads[min(cursor["n"], len(payloads) - 1)]
        cursor["n"] += 1
        return CallbackResult(status=200, payload=body)

    entry = _entry()
    entry.add_to_hass(hass)
    with aioresponses() as mocked:
        mock_tank_api(mocked, device_callback=device_callback)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert float(_state(hass, "sensor", "usage_total").state) == pytest.approx(0)

        coordinator = hass.data[DOMAIN][entry.entry_id]
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        assert float(_state(hass, "sensor", "level").state) == pytest.approx(76)
        assert float(_state(hass, "sensor", "remaining").state) == pytest.approx(380)
        assert float(_state(hass, "sensor", "usage_total").state) == pytest.approx(20)
        assert float(_state(hass, "sensor", "usage_today").state) == pytest.approx(20)
        gas_entity = _native(hass, "usage_gas")
        assert gas_entity.native_unit_of_measurement == "m³"
        assert gas_entity.native_value == pytest.approx(20 * 0.003785411784, abs=1e-6)
        assert float(_state(hass, "sensor", "cost_today").state) == pytest.approx(52.2)
        assert float(_state(hass, "sensor", "cost_total").state) == pytest.approx(52.2)
        assert _state(hass, "sensor", "cost_total").attributes["device_class"] == "monetary"
        assert _state(hass, "sensor", "cost_total").attributes["state_class"] == "total"

        await coordinator.async_refresh()
        await hass.async_block_till_done()

    assert float(_state(hass, "sensor", "level").state) == pytest.approx(95)
    assert float(_state(hass, "sensor", "usage_total").state) == pytest.approx(20)
    # The delivery is the same local day as the drop, so today's use stays
    # and the delivery is not subtracted.
    assert float(_state(hass, "sensor", "usage_today").state) == pytest.approx(20)
    assert float(_state(hass, "sensor", "last_refill_volume").state) == pytest.approx(95)
    assert _state(hass, "sensor", "last_refill").state != "unknown"


async def test_history_is_imported_as_external_statistics(hass, mock_tank_api) -> None:
    readings = {
        "old": {"time": 1_730_000_000_000, "tank": 70},
        "newer": {"time": 1_730_086_400_000, "tank": 60},
    }
    consumption = {"20241027": {"consumption": 8, "temp": 40}}
    entry = _entry()
    entry.add_to_hass(hass)
    hass.config.components.add("recorder")
    with (
        aioresponses() as mocked,
        patch(
            "homeassistant.components.recorder.statistics.async_add_external_statistics"
        ) as add_stats,
    ):
        mock_tank_api(
            mocked,
            history_readings=readings,
            history_consumption=consumption,
        )
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        imported = add_stats.call_count
        assert imported > 0
        await hass.data[DOMAIN][entry.entry_id].async_refresh()
        await hass.async_block_till_done()
        assert add_stats.call_count == imported

    statistic_ids = {call.args[1]["statistic_id"] for call in add_stats.call_args_list}
    assert f"{DOMAIN}:level_{DEVICE_ID}" in statistic_ids
    assert f"{DOMAIN}:usage_total_{DEVICE_ID}" in statistic_ids
    assert f"{DOMAIN}:usage_gas_{DEVICE_ID}" in statistic_ids
    gas_call = next(
        call
        for call in add_stats.call_args_list
        if call.args[1]["statistic_id"] == f"{DOMAIN}:usage_gas_{DEVICE_ID}"
    )
    assert gas_call.args[1]["has_sum"] is True
    assert gas_call.args[1]["unit_of_measurement"] == "m³"
    assert gas_call.args[1]["source"] == DOMAIN
    assert gas_call.args[2]
    # Live usage still starts at the first reading this install has seen.
    assert float(_state(hass, "sensor", "usage_total").state) == pytest.approx(0)


async def test_history_failure_still_sets_up(hass, mock_tank_api) -> None:
    entry = _entry()
    entry.add_to_hass(hass)
    with aioresponses() as mocked:
        mock_tank_api(mocked, history_status=401)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert float(_state(hass, "sensor", "level").state) == pytest.approx(62)


async def test_rejected_login_starts_reauth(hass, mock_tank_api) -> None:
    entry = _entry()
    entry.add_to_hass(hass)
    with aioresponses() as mocked:
        mock_tank_api(mocked, token_status=401, token_body={"message": "Unauthorized"})
        assert not await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress()
    assert any(flow["context"]["source"] == "reauth" for flow in flows)


async def test_capacity_override_replaces_api_capacity(hass, mock_tank_api) -> None:
    _use_gallons(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=EMAIL,
        data={CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD},
        options={CONF_SCAN_INTERVAL: 4, CONF_TANK_CAPACITY: 1000, CONF_PRICE: 2.0},
    )
    entry.add_to_hass(hass)
    with aioresponses() as mocked:
        mock_tank_api(mocked, device_body=device_payload(50))
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert float(_state(hass, "sensor", "remaining").state) == pytest.approx(500)
    assert _state(hass, "sensor", "level").attributes["capacity"] == 1000
