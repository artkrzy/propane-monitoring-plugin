"""HTTP client tests against mocked Tank Utility responses."""

from __future__ import annotations

import re

import pytest
from aiohttp import ClientConnectionError
from aioresponses import CallbackResult, aioresponses
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from custom_components.tank_utility.api import (
    CannotConnect,
    HistoryUnavailable,
    InvalidAuth,
    TankUtilityClient,
)
from tests.conftest import DEVICE_ID, EMAIL, PASSWORD, device_payload


def _client(hass) -> TankUtilityClient:
    return TankUtilityClient(async_get_clientsession(hass), EMAIL, PASSWORD)


async def test_validate_lists_devices(hass, mock_tank_api) -> None:
    with aioresponses() as mocked:
        mock_tank_api(mocked)
        devices = await _client(hass).async_validate()
    assert devices == [DEVICE_ID]


async def test_bad_login_is_invalid_auth(hass, mock_tank_api) -> None:
    """The live API returns HTTP 400 EMAIL_NOT_FOUND for an unknown account."""

    with aioresponses() as mocked:
        mock_tank_api(
            mocked,
            token_status=400,
            token_body={"statusCode": 400, "message": "EMAIL_NOT_FOUND"},
        )
        with pytest.raises(InvalidAuth):
            await _client(hass).async_validate()


async def test_connection_error(hass, mock_tank_api) -> None:
    with aioresponses() as mocked:
        mock_tank_api(mocked, token_exception=ClientConnectionError())
        with pytest.raises(CannotConnect):
            await _client(hass).async_validate()


async def test_expired_token_is_refreshed_once(hass) -> None:
    calls = {"devices": 0}

    def devices_callback(url, **kwargs):
        calls["devices"] += 1
        if calls["devices"] == 1:
            return CallbackResult(
                status=401,
                payload={"statusCode": 401, "message": "Unauthorized"},
            )
        return CallbackResult(status=200, payload={"devices": [DEVICE_ID]})

    with aioresponses() as mocked:
        mocked.get(
            "https://data.tankutility.com/api/getToken",
            payload={"token": "fresh-token"},
            repeat=True,
        )
        mocked.get(
            re.compile(r"https://data\.tankutility\.com/api/devices\?"),
            callback=devices_callback,
            repeat=True,
        )
        devices = await _client(hass).async_list_devices()
    assert devices == [DEVICE_ID]
    assert calls["devices"] == 2


async def test_device_payload_and_history(hass, mock_tank_api) -> None:
    readings = {
        "a": {"time": 1_733_328_000_000, "tank": 70},
    }
    consumption = {"20241204": {"consumption": 3.25, "temp": 21}}
    with aioresponses() as mocked:
        mock_tank_api(
            mocked,
            history_readings=readings,
            history_consumption=consumption,
        )
        client = _client(hass)
        snapshot = await client.async_get_device(DEVICE_ID)
        history = await client.async_get_history(DEVICE_ID)
    assert snapshot.name == "Great Valley"
    assert snapshot.percent == 62.0
    assert snapshot.short_id == "6MTKPXNC"
    assert snapshot.battery_status == "ok"
    assert history.readings[0].percent == 70
    assert history.consumption[0].gallons == 3.25


async def test_history_denial_is_not_a_hard_failure(hass, mock_tank_api) -> None:
    with aioresponses() as mocked:
        mock_tank_api(mocked, history_status=401)
        with pytest.raises(HistoryUnavailable):
            await _client(hass).async_get_history(DEVICE_ID)


def test_minimal_payload_still_builds_a_snapshot() -> None:
    snapshot = parse_minimal()
    assert snapshot.percent == 20


def parse_minimal():
    from custom_components.tank_utility.api import parse_device

    return parse_device("dev", device_payload(percent=20, capacity=100, rssi=None, average=None, include_battery_flags=False))
