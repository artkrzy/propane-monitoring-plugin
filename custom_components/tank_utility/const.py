"""Constants for the Tank Utility integration."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

DOMAIN = "tank_utility"


def _manifest_version() -> str:
    """Return the integration version from manifest.json.

    The manifest is the only place a release version is written. Callers
    use ``VERSION`` so a bump cannot drift from the file HACS and the
    release workflow read.
    """

    manifest_path = Path(__file__).with_name("manifest.json")
    version = json.loads(manifest_path.read_text(encoding="utf-8"))["version"]
    if not isinstance(version, str) or not version:
        raise RuntimeError("manifest.json version must be a non-empty string")
    return version


VERSION = _manifest_version()

API_BASE = "https://data.tankutility.com/api"
API_HOST = "data.tankutility.com"

# Public web client key from https://app.tankutility.com/scripts/app.js.
# Google restricts it to that site's HTTP referrer; it is not a user secret.
# The user's own email and password are still required to read any data.
FIREBASE_API_KEY = "AIzaSyBdYVoAflRuy_81Q5dsfE1mvxX_CBu4nVY"
FIREBASE_AUTH_URL = (
    "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword"
    f"?key={FIREBASE_API_KEY}"
)
FIREBASE_DB_URL = "https://tankutility.firebaseio.com"
APP_ORIGIN = "https://app.tankutility.com"

CONF_SCAN_INTERVAL = "scan_interval"
CONF_TANK_CAPACITY = "tank_capacity"
CONF_PRICE = "price_per_gallon"

DEFAULT_SCAN_INTERVAL_HOURS = 4
MIN_SCAN_INTERVAL_HOURS = 1
MAX_SCAN_INTERVAL_HOURS = 24
DEFAULT_PRICE = 2.61

# The monitor transmits about once a day. Treat a silent monitor as offline
# after two missed daily reports.
STALE_AFTER = timedelta(hours=48)

# A level increase of this many percentage points is a delivery, not usage.
REFILL_JUMP_PERCENT = 5.0

# US liquid gallon to cubic meters. Home Assistant's gas device class accepts
# m³ (and ft³ / CCF). Gallons are not a gas unit, so the Energy dashboard
# sensor is published in cubic meters.
GALLONS_TO_CUBIC_METERS = 0.003785411784

REQUEST_TIMEOUT_SECONDS = 30

ATTR_ADDRESS = "address"
ATTR_CAPACITY = "capacity"
ATTR_FUEL_TYPE = "fuel_type"
ATTR_ORIENTATION = "orientation"
ATTR_SHORT_ID = "short_id"
ATTR_STATUS = "status"
ATTR_HISTORY_LEVEL = "history_statistic_level"
ATTR_HISTORY_USAGE = "history_statistic_usage"
ATTR_HISTORY_GAS = "history_statistic_gas"
