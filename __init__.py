# custom_components/HA_MEO_router_traffic_monitor/__init__.py

import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
    CONF_USERNAME,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api_client import RouterApiClient
from .const import DEFAULT_SCAN_INTERVAL_SECONDS, DOMAIN

_LOGGER = logging.getLogger(__name__)

# Plataformas que a integração oferece
PLATFORMS = ["sensor"]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Configura a integração a partir de uma entrada de configuração."""
    _LOGGER.debug("A configurar a entrada de configuração para %s", entry.entry_id)

    host = entry.data[CONF_HOST]
    username = entry.data[CONF_USERNAME]
    password = entry.data[CONF_PASSWORD]

    # Intervalo: opções (menu "Configurar") > dados do config flow > valor por defeito
    scan_interval = int(
        entry.options.get(
            CONF_SCAN_INTERVAL,
            entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_SECONDS),
        )
    )

    session = async_get_clientsession(hass)
    api_client = RouterApiClient(host, username, password, session)

    coordinator = RouterTrafficSensorCoordinator(hass, entry, api_client, scan_interval)

    # Primeira leitura: valida a ligação e carrega os dados iniciais.
    # Se falhar, levanta ConfigEntryNotReady e o HA volta a tentar mais tarde.
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Recarrega a integração quando as opções mudam (e remove o listener ao descarregar)
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))

    _LOGGER.info("Integração do tráfego do router configurada com sucesso para %s", host)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Descarrega uma entrada de configuração."""
    _LOGGER.debug("A descarregar a entrada de configuração para %s", entry.entry_id)
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
        if not hass.data[DOMAIN]:
            hass.data.pop(DOMAIN)
        _LOGGER.info("Integração do tráfego do router descarregada para %s", entry.data[CONF_HOST])
    return unload_ok


async def async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Recarrega a entrada de configuração quando as opções são alteradas."""
    _LOGGER.debug("A recarregar a entrada de configuração para %s", entry.entry_id)
    await hass.config_entries.async_reload(entry.entry_id)


class RouterTrafficSensorCoordinator(DataUpdateCoordinator):
    """Coordenador de atualização de dados do tráfego do router."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        api_client: RouterApiClient,
        update_interval_seconds: int,
    ) -> None:
        """Inicializa o coordenador."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=update_interval_seconds),
        )
        self.api_client = api_client
        _LOGGER.debug(
            "Coordenador inicializado com intervalo de atualização: %s segundos",
            update_interval_seconds,
        )

    async def _async_update_data(self):
        """Vai buscar os dados ao router (chamado pelo coordenador)."""
        try:
            data = await self.api_client.async_get_stats()
        except Exception as err:
            raise UpdateFailed(f"Erro na comunicação com o router: {err}") from err

        _LOGGER.debug(
            "Dados obtidos com sucesso. Interfaces: %s", list(data.get("interfaces", {}))
        )
        return data