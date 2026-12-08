"""Async client for the Tank Utility cloud API.

Verified against the live service and the official web app (December 2026):

* ``GET https://data.tankutility.com/api/getToken`` with HTTP Basic auth.
  A bad login is HTTP 400 ``{"message": "EMAIL_NOT_FOUND"}`` (or 401 when
  the Authorization header is missing). A valid login returns ``{"token": "..."}``.
  The token lasts about 24 hours.
* ``GET /api/devices?token=`` returns ``{"devices": ["<24 char id>", ...]}``.
  A bad token is HTTP 401.
* ``GET /api/devices/<id>?token=`` returns ``{"device": {name, address,
  capacity, lastReading: {tank, temperature, time, time_iso}}}``. Community
  clients also read ``battery_warn``, ``battery_crit``, ``fuelType`` /
  ``fuel_type``, ``orientation``, ``status``, ``average_consumption``,
  ``shortDeviceId`` and ``telemetry[].rssi`` from the same object. Those
  extra fields are parsed when present.
* ``GET /api/devices/<id>/readings``, ``/history`` and ``/stats`` are HTTP 404.
  The public REST API does not expose history.
* The web app at app.tankutility.com reads history from Firebase Realtime
  Database (``readings/<id>`` and ``consumption/<id>``) after signing in
  with the same email and password. ``readings`` values have ``time``
  (epoch ms) and ``tank`` (percent). ``consumption`` keys are ``YYYYMMDD``
  and values have ``consumption`` (gallons) and ``temp`` (Fahrenheit).

Firebase security rules reject anonymous reads. History is requested with
the user's own login. If Firebase refuses the session, current readings
still update and history is skipped.
"""

from __future__ import annotations

import asyncio
import logging
import re
from base64 import urlsafe_b64decode
from datetime import datetime, timedelta, timezone
from json import JSONDecodeError, loads
from typing import Any

from aiohttp import BasicAuth, ClientError, ClientSession, ClientTimeout

from .const import (
    API_BASE,
    APP_ORIGIN,
    FIREBASE_AUTH_URL,
    FIREBASE_DB_URL,
    REQUEST_TIMEOUT_SECONDS,
)
from .usage import (
    DailyConsumption,
    DeviceHistory,
    LevelReading,
    as_float,
    parse_reading_time,
)

_LOGGER = logging.getLogger(__name__)

# Tank Utility device ids in the public API samples are 24 lowercase hex
# characters. Anything else is rejected before it is placed in a URL.
DEVICE_ID_RE = re.compile(r"^[a-f0-9]{24}$")

_TIMEOUT = ClientTimeout(total=REQUEST_TIMEOUT_SECONDS)
_TOKEN_SKEW = timedelta(minutes=5)
_HISTORY_LIMIT = 800


class TankUtilityError(Exception):
    """Base error for the Tank Utility API."""


class InvalidAuth(TankUtilityError):
    """The email or password was rejected, or the token can no longer be refreshed."""


class CannotConnect(TankUtilityError):
    """The API could not be reached or returned a server error."""


class HistoryUnavailable(TankUtilityError):
    """Historical readings could not be read. Current data can still update."""


class DeviceSnapshot:
    """Current data for one tank monitor."""

    def __init__(
        self,
        device_id: str,
        name: str,
        address: str | None,
        capacity: float | None,
        percent: float | None,
        temperature_f: float | None,
        reading_time: datetime | None,
        battery_status: str | None,
        battery_percent: float | None,
        rssi: float | None,
        status: str | None,
        fuel_type: str | None,
        orientation: str | None,
        short_id: str | None,
        average_consumption: float | None,
        software: str | None,
    ) -> None:
        self.device_id = device_id
        self.name = name
        self.address = address
        self.capacity = capacity
        self.percent = percent
        self.temperature_f = temperature_f
        self.reading_time = reading_time
        self.battery_status = battery_status
        self.battery_percent = battery_percent
        self.rssi = rssi
        self.status = status
        self.fuel_type = fuel_type
        self.orientation = orientation
        self.short_id = short_id
        self.average_consumption = average_consumption
        self.software = software


def _first(data: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in data and data[key] is not None:
            return data[key]
    return None


def _battery_status(device: dict[str, Any]) -> str | None:
    """Map battery flags. Missing flags stay unknown rather than "ok"."""

    crit = _first(device, "battery_crit", "batteryCrit")
    warn = _first(device, "battery_warn", "batteryWarn")
    if crit is True:
        return "critical"
    if warn is True:
        return "warning"
    if crit is False or warn is False:
        return "ok"
    return None


def _rssi(device: dict[str, Any], reading: dict[str, Any]) -> float | None:
    candidates: list[Any] = []
    telemetry = device.get("telemetry")
    if isinstance(telemetry, list):
        candidates.extend(telemetry)
    elif isinstance(telemetry, dict):
        candidates.append(telemetry)
    candidates.append(reading)
    candidates.append(device)
    for item in candidates:
        if isinstance(item, dict) and "rssi" in item:
            return as_float(item.get("rssi"))
    return None


def _short_id(device: dict[str, Any], device_id: str) -> str | None:
    for key in ("shortDeviceId", "short_device_id", "deviceId", "serial"):
        value = device.get(key)
        if isinstance(value, str):
            text = value.strip()
            if text and text != device_id:
                return text
    return None


def parse_device(device_id: str, payload: dict[str, Any]) -> DeviceSnapshot:
    """Parse a ``/api/devices/<id>`` response. Extra fields are optional."""

    device = payload.get("device") if isinstance(payload, dict) else None
    if not isinstance(device, dict):
        device = payload if isinstance(payload, dict) else {}
    reading = device.get("lastReading")
    if not isinstance(reading, dict):
        reading = {}

    name = device.get("name")
    if not isinstance(name, str) or not name.strip():
        name = "Propane tank"

    status = device.get("status")
    status_text = status.strip() if isinstance(status, str) and status.strip() else None
    fuel = _first(device, "fuelType", "fuel_type", "fuel")
    orientation = device.get("orientation")
    software = _first(device, "softwareRevision", "software", "sw_version")
    address = device.get("address")

    return DeviceSnapshot(
        device_id=device_id,
        name=name.strip(),
        address=address.strip() if isinstance(address, str) and address.strip() else None,
        capacity=as_float(_first(device, "capacity")),
        percent=as_float(_first(reading, "tank")),
        temperature_f=as_float(_first(reading, "temperature")),
        reading_time=parse_reading_time(reading),
        battery_status=_battery_status(device),
        battery_percent=as_float(_first(reading, "battery", "battery_level")),
        rssi=_rssi(device, reading),
        status=status_text,
        fuel_type=fuel.strip() if isinstance(fuel, str) and fuel.strip() else None,
        orientation=(
            orientation.strip()
            if isinstance(orientation, str) and orientation.strip()
            else None
        ),
        short_id=_short_id(device, device_id),
        average_consumption=as_float(
            _first(device, "average_consumption", "averageConsumption")
        ),
        software=software.strip() if isinstance(software, str) and software.strip() else None,
    )


def parse_history_payloads(
    readings_payload: Any, consumption_payload: Any
) -> DeviceHistory:
    """Parse Firebase ``readings`` and ``consumption`` nodes."""

    readings: list[LevelReading] = []
    if isinstance(readings_payload, dict):
        for value in readings_payload.values():
            if not isinstance(value, dict) or value.get("hide"):
                continue
            percent = as_float(value.get("tank"))
            when = parse_reading_time(value)
            if percent is None or when is None:
                continue
            readings.append(LevelReading(when=when, percent=percent))
    readings.sort(key=lambda item: item.when)

    consumption: list[DailyConsumption] = []
    if isinstance(consumption_payload, dict):
        for key, value in consumption_payload.items():
            if not isinstance(key, str) or len(key) != 8 or not key.isdigit():
                continue
            if not isinstance(value, dict) or value.get("hide"):
                continue
            gallons = as_float(_first(value, "consumption", "consumption2"))
            if gallons is None:
                continue
            try:
                day = datetime.strptime(key, "%Y%m%d").date()
            except ValueError:
                continue
            consumption.append(
                DailyConsumption(
                    day=day,
                    gallons=gallons,
                    temperature_f=as_float(value.get("temp")),
                )
            )
    consumption.sort(key=lambda item: item.day)
    return DeviceHistory(readings=tuple(readings), consumption=tuple(consumption))


def token_expiry(token: str) -> datetime | None:
    """Read the JWT ``exp`` claim without verifying the signature.

    The documented sample uses a millisecond exp; current tokens use seconds.
    Both are accepted. A token that is not a JWT simply has no known expiry
    and is refreshed on a 24 hour schedule instead.
    """

    try:
        payload = token.split(".")[1]
    except IndexError:
        return None
    padding = "=" * (-len(payload) % 4)
    try:
        data = loads(urlsafe_b64decode(payload + padding))
    except (JSONDecodeError, ValueError):
        return None
    exp = data.get("exp") if isinstance(data, dict) else None
    if not isinstance(exp, (int, float)) or isinstance(exp, bool):
        return None
    if exp > 10**12:
        exp = exp / 1000.0
    try:
        return datetime.fromtimestamp(exp, tz=timezone.utc)
    except (OverflowError, ValueError, OSError):
        # CPython documents OverflowError and ValueError. Some libc builds
        # raise OSError (ERANGE) for the same out-of-range timestamp.
        return None


class TankUtilityClient:
    """HTTP client. One instance is bound to one config entry."""

    def __init__(self, session: ClientSession, email: str, password: str) -> None:
        self._session = session
        self._email = email
        self._password = password
        self._token: str | None = None
        self._token_expiry: datetime | None = None
        self._token_fetched: datetime | None = None
        self._lock = asyncio.Lock()

    async def async_validate(self) -> list[str]:
        """Confirm the login and return the device ids on the account."""

        await self._async_get_token(force=True)
        return await self.async_list_devices()

    async def async_list_devices(self) -> list[str]:
        """Return device ids for the authenticated account."""

        payload = await self._async_api_get("devices")
        devices = payload.get("devices") if isinstance(payload, dict) else None
        if not isinstance(devices, list):
            raise CannotConnect("Tank Utility device list was not understood")
        accepted: list[str] = []
        for device_id in devices:
            if isinstance(device_id, str) and DEVICE_ID_RE.fullmatch(device_id):
                accepted.append(device_id)
            else:
                _LOGGER.warning(
                    "Ignoring a Tank Utility device id that is not 24 lowercase hex characters"
                )
        return accepted

    async def async_get_device(self, device_id: str) -> DeviceSnapshot:
        """Return the latest reading for one device."""

        _require_device_id(device_id)
        payload = await self._async_api_get(f"devices/{device_id}")
        if not isinstance(payload, dict):
            raise CannotConnect(f"Tank Utility device {device_id} returned no data")
        return parse_device(device_id, payload)

    async def async_get_history(self, device_id: str) -> DeviceHistory:
        """Read historical levels and daily consumption for one device.

        Raises HistoryUnavailable when Firebase rejects the login or the
        nodes cannot be read. Callers keep updating the latest reading.
        """

        _require_device_id(device_id)
        try:
            id_token = await self._async_firebase_token()
            readings = await self._async_firebase_get(f"readings/{device_id}", id_token)
            consumption = await self._async_firebase_get(
                f"consumption/{device_id}", id_token
            )
        except HistoryUnavailable:
            raise
        except (ClientError, TimeoutError, asyncio.TimeoutError) as err:
            raise HistoryUnavailable("Could not reach Tank Utility history") from err
        return parse_history_payloads(readings, consumption)

    async def _async_get_token(self, force: bool = False) -> str:
        async with self._lock:
            if not force and self._token and not self._token_is_stale():
                return self._token
            try:
                async with self._session.get(
                    f"{API_BASE}/getToken",
                    auth=BasicAuth(self._email, self._password),
                    timeout=_TIMEOUT,
                    allow_redirects=False,
                ) as response:
                    body = await self._read_json(response)
                    if response.status in (400, 401):
                        raise InvalidAuth("Tank Utility rejected the email or password")
                    if response.status != 200:
                        raise CannotConnect(
                            f"Tank Utility login failed with HTTP {response.status}"
                        )
            except (ClientError, TimeoutError, asyncio.TimeoutError) as err:
                raise CannotConnect("Could not reach Tank Utility") from err
            token = body.get("token") if isinstance(body, dict) else None
            if not isinstance(token, str) or not token:
                raise CannotConnect("Tank Utility login did not return a token")
            self._token = token
            self._token_expiry = token_expiry(token)
            self._token_fetched = datetime.now(timezone.utc)
            return token

    def _token_is_stale(self) -> bool:
        now = datetime.now(timezone.utc)
        if self._token_expiry is not None:
            return now >= self._token_expiry - _TOKEN_SKEW
        if self._token_fetched is None:
            return True
        return now - self._token_fetched >= timedelta(hours=23)

    async def _async_api_get(self, path: str) -> Any:
        token = await self._async_get_token()
        body, status = await self._async_api_get_once(path, token)
        # 400 on a device call is a bad request, not an expired token.
        # Only getToken treats HTTP 400 as a rejected login.
        if status == 401:
            _LOGGER.debug("Tank Utility token rejected; refreshing")
            token = await self._async_get_token(force=True)
            body, status = await self._async_api_get_once(path, token)
            if status == 401:
                raise InvalidAuth("Tank Utility rejected the refreshed token")
        if status == 429:
            raise CannotConnect("Tank Utility rate limit reached")
        if status >= 500:
            raise CannotConnect(f"Tank Utility returned HTTP {status}")
        if status == 404:
            raise CannotConnect(f"Tank Utility has no device at {path}")
        if status != 200:
            raise CannotConnect(f"Tank Utility returned HTTP {status} for {path}")
        return body

    async def _async_api_get_once(self, path: str, token: str) -> tuple[Any, int]:
        try:
            async with self._session.get(
                f"{API_BASE}/{path}",
                params={"token": token},
                timeout=_TIMEOUT,
                allow_redirects=False,
            ) as response:
                return await self._read_json(response), response.status
        except (ClientError, TimeoutError, asyncio.TimeoutError) as err:
            raise CannotConnect("Could not reach Tank Utility") from err

    async def _async_firebase_token(self) -> str:
        try:
            async with self._session.post(
                FIREBASE_AUTH_URL,
                json={
                    "email": self._email,
                    "password": self._password,
                    "returnSecureToken": True,
                },
                headers={
                    "Referer": f"{APP_ORIGIN}/",
                    "Origin": APP_ORIGIN,
                },
                timeout=_TIMEOUT,
                allow_redirects=False,
            ) as response:
                body = await self._read_json(response)
                if response.status != 200:
                    message = _firebase_message(body) or f"HTTP {response.status}"
                    raise HistoryUnavailable(
                        f"Tank Utility history login was not accepted ({message})"
                    )
        except HistoryUnavailable:
            raise
        except (ClientError, TimeoutError, asyncio.TimeoutError) as err:
            raise HistoryUnavailable("Could not reach Tank Utility history") from err
        token = body.get("idToken") if isinstance(body, dict) else None
        if not isinstance(token, str) or not token:
            raise HistoryUnavailable("Tank Utility history login returned no session")
        return token

    async def _async_firebase_get(self, path: str, id_token: str) -> Any:
        """Read one history node, capped at the newest ``_HISTORY_LIMIT`` keys.

        An indexed-query failure is not followed by an unbounded download.
        """

        return await self._async_firebase_get_once(
            path,
            {
                "auth": id_token,
                "orderBy": '"$key"',
                "limitToLast": str(_HISTORY_LIMIT),
            },
        )

    async def _async_firebase_get_once(self, path: str, params: dict[str, str]) -> Any:
        url = f"{FIREBASE_DB_URL}/{path}.json"
        try:
            async with self._session.get(
                url, params=params, timeout=_TIMEOUT, allow_redirects=False
            ) as response:
                body = await self._read_json(response)
                if response.status in (401, 403):
                    raise HistoryUnavailable(
                        "Tank Utility history denied this login"
                    )
                if response.status != 200:
                    raise HistoryUnavailable(
                        f"Tank Utility history returned HTTP {response.status}"
                    )
        except HistoryUnavailable:
            raise
        except (ClientError, TimeoutError, asyncio.TimeoutError) as err:
            raise HistoryUnavailable("Could not reach Tank Utility history") from err
        if isinstance(body, dict) and isinstance(body.get("error"), str):
            raise HistoryUnavailable(body["error"])
        return body

    @staticmethod
    async def _read_json(response: Any) -> Any:
        try:
            return await response.json(content_type=None)
        except (JSONDecodeError, ClientError, ValueError):
            return {}


def _firebase_message(body: Any) -> str | None:
    if not isinstance(body, dict):
        return None
    error = body.get("error")
    if isinstance(error, dict):
        message = error.get("message")
        if isinstance(message, str):
            return message
    if isinstance(error, str):
        return error
    return None


def _require_device_id(device_id: str) -> None:
    """Reject ids before they are interpolated into a URL."""

    if not isinstance(device_id, str) or DEVICE_ID_RE.fullmatch(device_id) is None:
        raise CannotConnect("Tank Utility device id was rejected")
