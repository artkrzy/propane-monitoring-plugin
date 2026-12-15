# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.2] - 2026-12-15

### Changed

- Replace the Tank Utility brand icon with a blue, red, and yellow propane flame.

## [1.0.1] - 2026-12-08

### Security

- Stop recording the tank street address on the level sensor. It is available on a disabled-by-default diagnostic sensor. The short serial stays on the device record only.
- Title the config entry "Tank Utility" instead of the account email.
- Do not follow redirects on requests that carry the API token, and do not treat HTTP 400 on a device call as an expired token.
- Accept only 24-character lowercase hex device ids before building a URL or statistic id.
- Cap Firebase history reads at the newest 800 keys, and do not fall back to an unlimited download.
- Log history failures without the provider's error text at INFO.

### Changed

- Document that the password is stored in `.storage/core.config_entries` and is also sent to Google Identity Toolkit for history import.

## [1.0.0] - 2026-12-08

### Added

- Home Assistant custom integration for Tank Utility propane monitors (`custom_components/tank_utility`).
- Config flow for the Tank Utility email and password, with automatic discovery of every monitor on the account.
- Sensors for tank level, gallons remaining, gallons used today, cumulative usage, Energy dashboard gas volume, estimated cost, temperature, last reading, battery status, and detected refills.
- Options for polling interval, tank capacity override, and price per gallon.
- External statistics import when Tank Utility exposes historical readings, so level and usage graphs can start before the install date.
- MIT license, an energy category, and a brand icon for HACS.

[1.0.2]: https://github.com/artkrzy/propane-monitoring-plugin/releases/tag/v1.0.2
[1.0.1]: https://github.com/artkrzy/propane-monitoring-plugin/releases/tag/v1.0.1
[1.0.0]: https://github.com/artkrzy/propane-monitoring-plugin/releases/tag/v1.0.0
