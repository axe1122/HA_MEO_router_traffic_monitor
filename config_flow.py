# custom_components/HA_MEO_router_traffic_monitor/config_flow.py

import asyncio
import logging

import aiohttp
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
    CONF_USERNAME,
)
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api_client import RouterApiClient, RouterSessionError
from .const import DEFAULT_SCAN_INTERVAL_SECONDS, DOMAIN

_LOGGER = logging.getLogger(__name__)


def _scan_interval_selector() -> selector.NumberSelector:
    """Slider do intervalo de atualização (5 s a 1 h)."""
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=5,
            max=3600,
            step=1,
            mode=selector.NumberSelectorMode.SLIDER,
            unit_of_measurement="s",
        )
    )


DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
        ),
        vol.Optional(
            CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL_SECONDS
        ): _scan_interval_selector(),
    }
)


class RouterTrafficSensorConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Config flow for the router traffic monitor."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        """Handle the initial step."""
        errors = {}

        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            username = user_input[CONF_USERNAME]
            password = user_input[CONF_PASSWORD]
            scan_interval = int(
                user_input.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_SECONDS)
            )

            # Evita adicionar o mesmo router duas vezes
            await self.async_set_unique_id(host.lower())
            self._abort_if_unique_id_configured()

            try:
                session = async_get_clientsession(self.hass)
                api_client = RouterApiClient(host, username, password, session)
                # Faz login e uma leitura: valida credenciais e acessibilidade
                await api_client.async_get_stats()
            except aiohttp.ClientResponseError as err:
                _LOGGER.debug("HTTP error from router at %s: %s", host, err)
                errors["base"] = (
                    "invalid_auth" if err.status in (401, 403) else "cannot_connect"
                )
            except (aiohttp.ClientError, asyncio.TimeoutError) as err:
                _LOGGER.debug("Cannot connect to router at %s: %s", host, err)
                errors["base"] = "cannot_connect"
            except (RouterSessionError, ValueError) as err:
                # Sem cookie SESSIONID ou sessão recusada mesmo após novo login
                _LOGGER.debug("Authentication problem with router at %s: %s", host, err)
                errors["base"] = "invalid_auth"
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected error connecting to router at %s", host)
                errors["base"] = "unknown"
            else:
                return self.async_create_entry(
                    title=f"Router ({host})",
                    data={
                        CONF_HOST: host,
                        CONF_USERNAME: username,
                        CONF_PASSWORD: password,
                        CONF_SCAN_INTERVAL: scan_interval,
                    },
                )

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(DATA_SCHEMA, user_input),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: config_entries.ConfigEntry):
        """Get the options flow for this handler."""
        return RouterTrafficSensorOptionsFlowHandler()


class RouterTrafficSensorOptionsFlowHandler(config_entries.OptionsFlow):
    """Handle the options flow (o config_entry é fornecido pelo próprio HA)."""

    async def async_step_init(self, user_input=None):
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL])},
            )

        current = self.config_entry.options.get(
            CONF_SCAN_INTERVAL,
            self.config_entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_SECONDS),
        )

        options_schema = vol.Schema(
            {
                vol.Optional(
                    CONF_SCAN_INTERVAL, default=int(current)
                ): _scan_interval_selector(),
            }
        )

        return self.async_show_form(step_id="init", data_schema=options_schema)