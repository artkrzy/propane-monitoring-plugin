"""Fixtures for the Tank Utility integration tests."""

from __future__ import annotations

import re
from typing import Any

import pytest
from aioresponses import aioresponses

from custom_components.tank_utility.const import FIREBASE_API_KEY

pytest_plugins = "pytest_homeassistant_custom_component"

# Tank Utility's public sample device id from their API documentation.
DEVICE_ID = "54df6a066667531535371367"
EMAIL = "owner@example.com"
PASSWORD = "correct-horse"
TOKEN = "header.payload.signature"


def device_payload(
    percent: float = 62.0,
    *,
    when_ms: int = 1_733_587_200_000,
    time_iso: str | None = None,
    capacity: float = 500,
    temperature: float = 38.5,
    battery_warn: bool = False,
    battery_crit: bool = False,
    include_battery_flags: bool = True,
    rssi: float | None = -72,
    average: float | None = 1.8,
    short_id: str = "FAKESN01",
) -> dict[str, Any]:
    """A device document shaped like the live API, plus fields community clients read.

    ``when_ms`` 1733587200000 is 2024-12-07T16:00:00Z.
    """

    if time_iso is None:
        from datetime import datetime, timezone

        time_iso = (
            datetime.fromtimestamp(when_ms / 1000, tz=timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )
    device: dict[str, Any] = {
        "name": "Sample Tank",
        "address": "1 Tank Lane",
        "capacity": capacity,
        "status": "online",
        "orientation": "horizontal",
        "fuelType": "propane",
        "shortDeviceId": short_id,
        "lastReading": {
            "tank": percent,
            "temperature": temperature,
            "time": when_ms,
            "time_iso": time_iso,
        },
    }
    if include_battery_flags:
        device["battery_warn"] = battery_warn
        device["battery_crit"] = battery_crit
    if rssi is not None:
        device["telemetry"] = [{"rssi": rssi}]
    if average is not None:
        device["average_consumption"] = average
    return {"device": device}


@pytest.fixture(scope="session", autouse=True)
def _pycares_shutdown_thread():
    """Start aiodns' shutdown thread before tests snapshot running threads.

    The first aiohttp request makes pycares spawn a daemon thread. The Home
    Assistant test plugin treats any new thread as a leak, so start it once
    up front.
    """

    from pycares import _shutdown_manager

    _shutdown_manager.start()


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Load custom_components/tank_utility in the test Home Assistant."""

    yield


@pytest.fixture
def mock_tank_api():
    """Mock the Tank Utility REST API and the Firebase history store."""

    def _apply(
        mocked: aioresponses,
        *,
        token: str = TOKEN,
        token_status: int = 200,
        token_body: dict[str, Any] | None = None,
        devices: list[str] | None = None,
        devices_status: int = 200,
        device_body: dict[str, Any] | None = None,
        device_status: int = 200,
        history_readings: dict[str, Any] | None = None,
        history_consumption: dict[str, Any] | None = None,
        history_status: int = 200,
        firebase_status: int = 200,
        token_exception: Exception | None = None,
        device_callback=None,
    ) -> None:
        if token_exception is not None:
            mocked.get(
                "https://data.tankutility.com/api/getToken",
                exception=token_exception,
                repeat=True,
            )
        else:
            mocked.get(
                "https://data.tankutility.com/api/getToken",
                status=token_status,
                payload=token_body if token_body is not None else {"token": token},
                repeat=True,
            )
        mocked.get(
            re.compile(r"https://data\.tankutility\.com/api/devices\?"),
            status=devices_status,
            payload={"devices": devices if devices is not None else [DEVICE_ID]},
            repeat=True,
        )
        device_match = re.compile(
            rf"https://data\.tankutility\.com/api/devices/{DEVICE_ID}\?"
        )
        if device_callback is not None:
            mocked.get(device_match, callback=device_callback, repeat=True)
        else:
            mocked.get(
                device_match,
                status=device_status,
                payload=device_body if device_body is not None else device_payload(),
                repeat=True,
            )
        mocked.post(
            re.compile(
                rf"https://identitytoolkit\.googleapis\.com/v1/accounts:signInWithPassword\?key={re.escape(FIREBASE_API_KEY)}"
            ),
            status=firebase_status,
            payload={"idToken": "firebase-session"}
            if firebase_status == 200
            else {"error": {"message": "INVALID_PASSWORD"}},
            repeat=True,
        )
        mocked.get(
            re.compile(r"https://tankutility\.firebaseio\.com/readings/.*"),
            status=history_status,
            payload=history_readings if history_readings is not None else {},
            repeat=True,
        )
        mocked.get(
            re.compile(r"https://tankutility\.firebaseio\.com/consumption/.*"),
            status=history_status,
            payload=history_consumption if history_consumption is not None else {},
            repeat=True,
        )

    return _apply
