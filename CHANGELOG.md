# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2026-12-08

### Added

- Home Assistant custom integration for Tank Utility propane monitors (`custom_components/tank_utility`).
- Config flow for the Tank Utility email and password, with automatic discovery of every monitor on the account.
- Sensors for tank level, gallons remaining, gallons used today, cumulative usage, Energy dashboard gas volume, estimated cost, temperature, last reading, battery status, and detected refills.
- Options for polling interval, tank capacity override, and price per gallon.
- External statistics import when Tank Utility exposes historical readings, so level and usage graphs can start before the install date.
- MIT license, an energy category, and a brand icon for HACS.

[1.0.0]: https://github.com/artkrzy/propane-monitoring-plugin/releases/tag/v1.0.0
