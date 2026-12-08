# Security

Please report a vulnerability in this integration privately.

Use [GitHub private vulnerability reporting](https://github.com/artkrzy/propane-monitoring-plugin/security/advisories/new) for this repository. If that is unavailable, open a [GitHub issue](https://github.com/artkrzy/propane-monitoring-plugin/issues) and mention @artkrzy. Do not include a Tank Utility password, a tank street address, or an API token in the report.

The Firebase web API key in `custom_components/tank_utility/const.py` is Tank Utility's public client key from their web app. It is not a user secret. Access to a tank still requires that account's email and password.
