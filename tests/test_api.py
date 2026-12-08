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
    token_expiry,
)
from custom_components.tank_utility.coordinator import history_statistic_id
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
    assert snapshot.name == "Sample Tank"
    assert snapshot.percent == 62.0
    assert snapshot.short_id == "FAKESN01"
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

    return parse_device(
        DEVICE_ID,
        device_payload(
            percent=20, capacity=100, rssi=None, average=None, include_battery_flags=False
        ),
    )


async def test_unsafe_device_ids_are_rejected_before_a_request(hass) -> None:
    with aioresponses() as mocked:
        mocked.get(
            "https://data.tankutility.com/api/getToken",
            payload={"token": "t"},
            repeat=True,
        )
        mocked.get(
            re.compile(r"https://data\.tankutility\.com/api/devices\?"),
            payload={"devices": [DEVICE_ID, "../x", "FAKESN01", "GG" * 12]},
            repeat=True,
        )
        client = _client(hass)
        assert await client.async_list_devices() == [DEVICE_ID]
        with pytest.raises(CannotConnect):
            await client.async_get_device("../x")
        with pytest.raises(CannotConnect):
            await client.async_get_history("not-a-real-device-id")
    with pytest.raises(ValueError):
        history_statistic_id("../x", "level")


async def test_device_http_400_does_not_refresh_the_token(hass) -> None:
    calls = {"token": 0}

    def token_callback(url, **kwargs):
        calls["token"] += 1
        return CallbackResult(status=200, payload={"token": "still-valid"})

    with aioresponses() as mocked:
        mocked.get(
            "https://data.tankutility.com/api/getToken",
            callback=token_callback,
            repeat=True,
        )
        mocked.get(
            re.compile(rf"https://data\.tankutility\.com/api/devices/{DEVICE_ID}\?"),
            status=400,
            payload={"statusCode": 400, "message": "Bad Request"},
            repeat=True,
        )
        with pytest.raises(CannotConnect):
            await _client(hass).async_get_device(DEVICE_ID)
    assert calls["token"] == 1


async def test_firebase_index_error_does_not_download_the_whole_node(hass) -> None:
    calls = {"readings": 0}

    def readings_callback(url, **kwargs):
        calls["readings"] += 1
        assert "limitToLast" in str(url)
        return CallbackResult(
            status=200, payload={"error": "Index not defined, add .indexOn"}
        )

    with aioresponses() as mocked:
        mocked.get(
            "https://data.tankutility.com/api/getToken",
            payload={"token": "t"},
            repeat=True,
        )
        mocked.post(
            re.compile(r"https://identitytoolkit\.googleapis\.com/"),
            payload={"idToken": "firebase-session"},
            repeat=True,
        )
        mocked.get(
            re.compile(r"https://tankutility\.firebaseio\.com/readings/"),
            callback=readings_callback,
            repeat=True,
        )
        with pytest.raises(HistoryUnavailable):
            await _client(hass).async_get_history(DEVICE_ID)
    assert calls["readings"] == 1


def test_token_expiry_rejects_an_overflowing_exp() -> None:
    import base64
    import json

    raw = (
        base64.urlsafe_b64encode(json.dumps({"exp": 10**20}).encode())
        .decode()
        .rstrip("=")
    )
    assert token_expiry(f"h.{raw}.s") is None
