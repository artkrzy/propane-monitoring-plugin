"""Config and options flow for Tank Utility."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from aiohttp import ClientError

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import CannotConnect, InvalidAuth, TankUtilityClient
from .const import (
    CONF_PRICE,
    CONF_SCAN_INTERVAL,
    CONF_TANK_CAPACITY,
    DEFAULT_PRICE,
    DEFAULT_SCAN_INTERVAL_HOURS,
    DOMAIN,
    MAX_SCAN_INTERVAL_HOURS,
    MIN_SCAN_INTERVAL_HOURS,
)

_LOGGER = logging.getLogger(__name__)

_USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_EMAIL): TextSelector(
            TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="email")
        ),
        vol.Required(CONF_PASSWORD): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="current-password")
        ),
    }
)


def _options_schema(entry: ConfigEntry) -> vol.Schema:
    options = entry.options
    return vol.Schema(
        {
            vol.Required(
                CONF_SCAN_INTERVAL,
                default=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_HOURS),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=MIN_SCAN_INTERVAL_HOURS,
                    max=MAX_SCAN_INTERVAL_HOURS,
                    step=1,
                    mode=NumberSelectorMode.BOX,
                    unit_of_measurement="h",
                )
            ),
            vol.Required(
                CONF_TANK_CAPACITY,
                default=options.get(CONF_TANK_CAPACITY, 0),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=0,
                    max=20000,
                    step=1,
                    mode=NumberSelectorMode.BOX,
                    unit_of_measurement="gal",
                )
            ),
            vol.Required(
                CONF_PRICE,
                default=options.get(CONF_PRICE, DEFAULT_PRICE),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=0,
                    max=100,
                    step=0.01,
                    mode=NumberSelectorMode.BOX,
                )
            ),
        }
    )


class TankUtilityConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a Tank Utility config flow."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the Tank Utility email and password."""

        errors: dict[str, str] = {}
        if user_input is not None:
            email = user_input[CONF_EMAIL].strip()
            password = user_input[CONF_PASSWORD]
            await self.async_set_unique_id(email.lower())
            self._abort_if_unique_id_configured()
            errors = await self._async_validate(email, password)
            if not errors:
                return self.async_create_entry(
                    title="Tank Utility",
                    data={CONF_EMAIL: email, CONF_PASSWORD: password},
                    options={
                        CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL_HOURS,
                        CONF_TANK_CAPACITY: 0,
                        CONF_PRICE: DEFAULT_PRICE,
                    },
                )

        return self.async_show_form(
            step_id="user", data_schema=_USER_SCHEMA, errors=errors
        )

    async def async_step_reauth(
        self, entry_data: dict[str, Any]
    ) -> ConfigFlowResult:
        """Start a reauthentication after a rejected login."""

        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new password and keep the same email."""

        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            email = entry.data[CONF_EMAIL]
            password = user_input[CONF_PASSWORD]
            errors = await self._async_validate(email, password)
            if not errors:
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={CONF_PASSWORD: password},
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PASSWORD): TextSelector(
                        TextSelectorConfig(
                            type=TextSelectorType.PASSWORD,
                            autocomplete="current-password",
                        )
                    )
                }
            ),
            errors=errors,
            description_placeholders={"email": entry.data.get(CONF_EMAIL, "")},
        )

    async def _async_validate(self, email: str, password: str) -> dict[str, str]:
        client = TankUtilityClient(async_get_clientsession(self.hass), email, password)
        try:
            devices = await client.async_validate()
        except InvalidAuth:
            return {"base": "invalid_auth"}
        except CannotConnect:
            return {"base": "cannot_connect"}
        except (ClientError, TimeoutError) as err:
            _LOGGER.debug("Unexpected Tank Utility connection error: %s", err)
            return {"base": "cannot_connect"}
        except Exception:
            _LOGGER.exception("Unexpected Tank Utility setup error")
            return {"base": "unknown"}
        if not devices:
            return {"base": "no_devices"}
        return {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> TankUtilityOptionsFlow:
        """Return the options flow."""

        return TankUtilityOptionsFlow()


class TankUtilityOptionsFlow(OptionsFlow):
    """Change the poll interval, capacity override, and price per gallon."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""

        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={
                    CONF_SCAN_INTERVAL: int(float(user_input[CONF_SCAN_INTERVAL])),
                    CONF_TANK_CAPACITY: float(user_input[CONF_TANK_CAPACITY]),
                    CONF_PRICE: float(user_input[CONF_PRICE]),
                },
            )

        return self.async_show_form(
            step_id="init",
            data_schema=_options_schema(self.config_entry),
        )
