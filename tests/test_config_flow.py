"""Config flow tests."""

from __future__ import annotations

from aiohttp import ClientConnectionError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.tank_utility.const import (
    CONF_PRICE,
    CONF_SCAN_INTERVAL,
    CONF_TANK_CAPACITY,
    DOMAIN,
)
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from tests.conftest import DEVICE_ID, EMAIL, PASSWORD

from aioresponses import aioresponses


async def test_user_flow_creates_entry(hass, mock_tank_api) -> None:
    with aioresponses() as mocked:
        mock_tank_api(mocked)
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": "user"}
        )
        assert result["type"] == "form"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD},
        )
    assert result["type"] == "create_entry"
    assert result["title"] == "Tank Utility"
    assert result["data"] == {CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD}
    assert hass.config_entries.async_entries(DOMAIN)[0].unique_id == EMAIL.lower()
    assert result["options"][CONF_PRICE] == 2.61


async def test_invalid_auth(hass, mock_tank_api) -> None:
    with aioresponses() as mocked:
        mock_tank_api(
            mocked,
            token_status=400,
            token_body={"statusCode": 400, "message": "EMAIL_NOT_FOUND"},
        )
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": "user"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_EMAIL: EMAIL, CONF_PASSWORD: "nope"},
        )
    assert result["type"] == "form"
    assert result["errors"]["base"] == "invalid_auth"


async def test_cannot_connect(hass, mock_tank_api) -> None:
    with aioresponses() as mocked:
        mock_tank_api(mocked, token_exception=ClientConnectionError())
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": "user"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD},
        )
    assert result["errors"]["base"] == "cannot_connect"


async def test_no_devices(hass, mock_tank_api) -> None:
    with aioresponses() as mocked:
        mock_tank_api(mocked, devices=[])
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": "user"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD},
        )
    assert result["errors"]["base"] == "no_devices"


async def test_already_configured(hass, mock_tank_api) -> None:
    MockConfigEntry(
        domain=DOMAIN, unique_id=EMAIL.lower(), data={CONF_EMAIL: EMAIL}
    ).add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD},
    )
    assert result["type"] == "abort"
    assert result["reason"] == "already_configured"


async def test_reauth_updates_password(hass, mock_tank_api) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=EMAIL,
        data={CONF_EMAIL: EMAIL, CONF_PASSWORD: "old"},
    )
    entry.add_to_hass(hass)
    with aioresponses() as mocked:
        mock_tank_api(mocked)
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={
                "source": "reauth",
                "entry_id": entry.entry_id,
                "unique_id": EMAIL,
            },
            data=entry.data,
        )
        assert result["type"] == "form"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_PASSWORD: "new-password"},
        )
        await hass.async_block_till_done()
    assert result["type"] == "abort"
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_PASSWORD] == "new-password"


async def test_options_flow(hass) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD},
        options={CONF_SCAN_INTERVAL: 4, CONF_TANK_CAPACITY: 0, CONF_PRICE: 2.61},
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == "form"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_SCAN_INTERVAL: 6,
            CONF_TANK_CAPACITY: 500,
            CONF_PRICE: 2.75,
        },
    )
    assert result["type"] == "create_entry"
    assert entry.options == {
        CONF_SCAN_INTERVAL: 6,
        CONF_TANK_CAPACITY: 500.0,
        CONF_PRICE: 2.75,
    }


def test_device_id_constant_is_the_long_form() -> None:
    """The short serial is not a REST device id. The sample id is 24 hex characters."""

    assert len(DEVICE_ID) == 24
