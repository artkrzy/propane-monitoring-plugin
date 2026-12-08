# Tank Utility for Home Assistant

Custom integration that reads a [Tank Utility](https://www.tankutility.com/) propane monitor from the Tank Utility cloud (`app.tankutility.com`, API `data.tankutility.com`) and creates sensors for tank level, gallons remaining, daily and total usage, and an estimated cost.

It is a config-flow integration. You enter the email and password for your Tank Utility account in the Home Assistant UI. Nothing in this repository contains an account password, and no customer account number is sent to the API. The monitor's short serial (for example `FAKESN01`) is not required during setup: the integration asks the API for every device on the account.

## What you get

For each tank on the account, Home Assistant creates one device and these entities. Names follow the tank name from Tank Utility. A tank named "Sample Tank" looks like this:

| Entity | What it is |
| --- | --- |
| `sensor.sample_tank_propane_level` | Percent full. Long-term statistics keep a mean, min, and max. |
| `sensor.sample_tank_propane_remaining` | Gallons still in the tank (`volume_storage`). Uses the API capacity, or your override. |
| `sensor.sample_tank_propane_used_today` | Gallons used on the current local day. |
| `sensor.sample_tank_propane_used` | Gallons used since this integration started tracking the tank (`volume`, `total_increasing`). This is the series Home Assistant turns into daily, weekly, and monthly statistics. |
| `sensor.sample_tank_propane_used_gas` | The same usage in cubic meters (`gas`, `total_increasing`). This is the entity to add on the Energy dashboard. |
| `sensor.sample_tank_estimated_cost_today` | Gallons used today times your price per gallon. |
| `sensor.sample_tank_estimated_cost` | Running cost since tracking started (`monetary`). |
| `sensor.sample_tank_temperature` | Monitor temperature. The API reports Fahrenheit. |
| `sensor.sample_tank_last_reading` | Timestamp of the last reading. |
| `sensor.sample_tank_battery` | `ok`, `warning`, or `critical` when the API sends battery flags. |
| `sensor.sample_tank_average_daily_usage` | Average daily gallons, when the API sends it. |
| `sensor.sample_tank_last_refill` | When the level last jumped up (a delivery). |
| `sensor.sample_tank_last_refill_volume` | Gallons added in that jump. |
| `binary_sensor.sample_tank_cloud_reading` | On when a reading has arrived in the last 48 hours. |

Battery level (%) and signal strength (dBm) are created too, but disabled until you enable them on the device page. The public API example does not include them; they appear only when the account's device payload has `lastReading.battery` or `telemetry[].rssi`.

Home Assistant converts `volume`, `volume_storage`, and `gas` sensors into your unit system. On a US system, gallons stay gallons and the gas sensor is shown in cubic feet. On a metric system, remaining volume is shown in liters. "Propane used today" is always gallons, because that sensor has no device class and is meant to stay in the unit propane is sold in.

## Install

Home Assistant 2025.1 or newer.

### HACS

This repository is a Home Assistant **integration**, not an add-on. The Add-on Store will not accept it.

1. Open **HACS**.
2. Open the three-dot menu and choose **Custom repositories**.
3. Add `https://github.com/artkrzy/propane-monitoring-plugin` and set the type to **Integration**.
4. Download **Tank Utility** and restart Home Assistant.

HACS shows the GitHub release (`v1.0.0` and later) as the version. Until the first release exists, it shows a commit hash.

### Manual

Copy `custom_components/tank_utility` into your config directory so the files live at:

```text
<config>/custom_components/tank_utility/
```

The folder must contain `manifest.json`. Restart Home Assistant.

## Versioning and releases

`custom_components/tank_utility/manifest.json` is the only place the version is written. It is SemVer. The first release is `1.0.0`. `const.py` reads that value into `VERSION`, and the tests fail if the two disagree.

To publish a new version:

1. In a pull request, bump `version` in `manifest.json` and add a matching `## [x.y.z]` section to `CHANGELOG.md`.
2. Merge the pull request into `main`.
3. The Release workflow runs on that push. It reads the manifest version and, when the tag `v<version>` does not already exist, creates the tag and a GitHub release whose notes are that changelog section.

Later pushes that do not change the version leave the existing release alone. Raising the manifest version in a later pull request publishes the next release the same way.

## Setup

1. Go to **Settings → Devices & services → Add integration** and choose **Tank Utility**.
2. Enter the email and password you use at [app.tankutility.com](https://app.tankutility.com/).
3. Home Assistant stores the email and password in `.storage/core.config_entries`. That file is not encrypted, and it is included in Home Assistant backups. Use a password that is only for Tank Utility, not one you reuse elsewhere.
4. The same password is sent to Google Identity Toolkit when the integration imports tank history. Current readings use Tank Utility's own API and do not go through that sign-in.
5. Home Assistant discovers every monitor on the account. The integration card is titled **Tank Utility**. The email is kept as the account identifier and is not used as the title.

The monitor reports about once a day. The default poll is every 4 hours, which is often enough to catch the new reading without hammering the API. Open the integration's **Configure** dialog to change:

- **Polling interval**, from 1 to 24 hours.
- **Tank capacity override**, in gallons. Leave this at `0` to use the capacity the API returns. Set it when the API capacity is missing or wrong. One override applies to every tank on the account.
- **Price per gallon**. The default is `2.61` (USD). This is only used for the cost sensors.

If Tank Utility starts rejecting the password, Home Assistant opens a reauthentication prompt. Update the password there. You do not edit YAML.

## How usage is calculated

The API's latest reading is a percent full (`lastReading.tank`) plus a tank capacity in gallons. Gallons remaining are `percent / 100 × capacity`.

Usage is the drop between two readings:

- The first reading only sets a baseline. It is not counted as usage, because there is no earlier level to compare.
- A later reading that is lower adds `(previous percent − new percent) / 100 × capacity` gallons to **Propane used**, **Propane used today**, and the cost sensors.
- A reading at the same timestamp as the one already counted is ignored, so polling every few hours cannot double-count one daily report.
- An increase of **5 percentage points or more** is treated as a delivery. The integration records the time and the gallons added, and it does **not** subtract that jump from usage. Gauge noise smaller than 5 points adds no usage either.
- "Used today" is the usage attributed to readings whose timestamp falls on the current day in your Home Assistant time zone. A delivery does not erase usage already counted earlier that day.
- Changing the capacity override or the price changes future deltas. It does not rewrite usage already recorded.

**Propane used** uses `state_class: total_increasing` and `device_class: volume`, so the recorder builds long-term statistics. The statistics graph's **change** for that entity is gallons per day, week, or month. The same total, converted with `1 US gallon = 0.003785411784 m³`, is published as **Propane used (gas)** with `device_class: gas`. Home Assistant's gas device class does not accept gallons (it accepts m³, ft³, and CCF), which is why the Energy dashboard entity is cubic meters.

### Energy dashboard

**Settings → Dashboards → Energy → Gas consumption → Add gas source**, and choose **Propane used (gas)**.

Add that entity only. The external history statistic below is a second copy of the same gallons and would double-count if you add both.

## History before the install date

Two histories are kept:

1. **From the day you install.** Level, remaining gallons, usage, cost, and temperature are normal recorder entities. History graphs and long-term statistics start when the first state is stored.
2. **Older than the install.** The public REST API does not have a history endpoint (`/api/devices/<id>/readings`, `/history`, and `/stats` all return HTTP 404). The Tank Utility web app stores history in its Firebase database instead: `readings/<device id>` (percent and time) and `consumption/<device id>` (daily gallons, keyed by `YYYYMMDD`). After you log in, this integration reads those nodes with the same email and password and imports them as **external statistics**.

Daily `consumption` values are Tank Utility's own gallon totals, so they are preferred over a level-to-level estimate. A level jump after the last consumption day is still treated as a refill and is not counted as negative usage. If Firebase has no consumption records, usage is estimated from the level series and the tank capacity.

The external statistic ids are attributes on the propane level sensor:

- `history_statistic_level` — percent full (mean)
- `history_statistic_usage` — cumulative gallons (sum)
- `history_statistic_gas` — cumulative cubic meters (sum)

They look like `tank_utility:level_<24 character device id>`. The 24-character id is the one the API returns, not the 8-character serial printed on the monitor. You can also find them under **Developer tools → Statistics**.

If the log says `Propane history for <tank> is not available yet`, Firebase refused the session or the history nodes were empty. Current level and usage still update. History is retried about once a day. This path could not be confirmed against a live account, because that requires the account password. What was confirmed is listed at the bottom of this page.

## Lovelace

Replace the entity ids with the ones from your tank's device page.

Gauge for the current level:

```yaml
type: gauge
entity: sensor.sample_tank_propane_level
name: Propane
min: 0
max: 100
needle: true
severity:
  green: 40
  yellow: 20
  red: 0
```

State history since the integration was installed:

```yaml
type: history-graph
title: Propane this week
hours_to_show: 168
entities:
  - entity: sensor.sample_tank_propane_level
    name: Level
  - entity: sensor.sample_tank_propane_remaining
    name: Gallons remaining
  - entity: sensor.sample_tank_propane_used_today
    name: Used today
```

Long-term statistics for daily use and level. **Change** on the total-usage entity is gallons per day:

```yaml
type: statistics-graph
title: Propane used per day
chart_type: bar
period: day
days_to_show: 30
stat_types:
  - change
entities:
  - sensor.sample_tank_propane_used
```

```yaml
type: statistics-graph
title: Tank level
chart_type: line
period: day
days_to_show: 30
stat_types:
  - mean
  - min
  - max
entities:
  - sensor.sample_tank_propane_level
```

Backfilled history (only after a history import succeeds). Use the statistic id from the level sensor's `history_statistic_level` and `history_statistic_usage` attributes:

```yaml
type: statistics-graph
title: Propane history from Tank Utility
chart_type: line
period: day
days_to_show: 90
stat_types:
  - mean
  - change
entities:
  - tank_utility:level_54df6a066667531535371367
  - tank_utility:usage_total_54df6a066667531535371367
```

`54df6a066667531535371367` is Tank Utility's public sample device id from their API documentation, not a monitor on a customer account.

A markdown card for the cost:

```yaml
type: entities
title: Propane
entities:
  - sensor.sample_tank_propane_level
  - sensor.sample_tank_propane_remaining
  - sensor.sample_tank_propane_used_today
  - sensor.sample_tank_estimated_cost_today
  - sensor.sample_tank_last_reading
  - binary_sensor.sample_tank_cloud_reading
```

## Development

```bash
python3 -m pip install -r requirements-test.txt
python3 -m pytest
```

The tests run inside the Home Assistant fixture from `pytest-homeassistant-custom-component` and mock every Tank Utility and Firebase response. They cover login failure (HTTP 400), token refresh after HTTP 401, entity values, refill handling, the capacity override, and the external statistics import.

## API notes and what was not confirmed

Checked against the live hosts, the official web app (`app.tankutility.com/scripts`), the public API docs, Home Assistant core's legacy `tank_utility` integration, and the `tank-utility` Python package:

| Call | Result |
| --- | --- |
| `GET https://data.tankutility.com/api/getToken` with HTTP Basic auth | Returns `{"token": "..."}`. A missing password is HTTP 401. An unknown email is HTTP **400** `{"message": "EMAIL_NOT_FOUND"}`, not 401. The token is documented to last 24 hours. When it is a JWT, the `exp` claim is honored (seconds or milliseconds). |
| `GET /api/devices?token=` | `{"devices": ["<24 character id>", ...]}`. A bad token is HTTP 401. |
| `GET /api/devices/<id>?token=` | `{"device": {name, address, capacity, lastReading: {tank, temperature, time, time_iso}}}`. `tank` is percent full, `temperature` is Fahrenheit, `time` is epoch milliseconds. |
| `GET /api/devices/<id>/readings`, `/history`, `/stats` | HTTP 404. The REST API has no history method. |
| Web app | History is Firebase Realtime Database at `tankutility.firebaseio.com`: `readings/<id>` (`time`, `tank`) and `consumption/<id>` (`YYYYMMDD` → `consumption` gallons, `temp` °F). Sign-in is Firebase email/password with the public web API key. That key only works with `Referer: https://app.tankutility.com/`. An unknown email then returns `EMAIL_NOT_FOUND`. An anonymous database read returns `Permission denied`. |

These fields are read when present, from the legacy Home Assistant integration and other community clients, but they are **not** in the published sample response, so a given account might omit them: `battery_warn`, `battery_crit`, `fuelType` / `fuel_type`, `orientation`, `status`, `average_consumption`, `shortDeviceId`, `telemetry[].rssi`, `lastReading.battery`.

Not confirmed, because doing so needs a real account password and this repository does not contain one:

- A successful authenticated device payload, including whether this account's response includes battery, RSSI, or average consumption.
- A successful Firebase history download. Security rules might allow the official web app and still reject this REST session. Current readings do not depend on that call.
- The exact meaning of `average_consumption` (treated as gallons per day because that is how the supplier portal describes average usage).
- Whether Tank Utility's daily `consumption` already removes deliveries. Negative values are ignored, and any level jump of 5 points or more that we calculate ourselves is not counted as usage.
