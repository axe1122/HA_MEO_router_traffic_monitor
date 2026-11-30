# custom_components/HA_MEO_router_traffic_monitor/const.py

from homeassistant.const import (
    CONF_HOST,
    CONF_USERNAME,
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
)

DOMAIN = "HA_MEO_router_traffic_monitor"

DEFAULT_SCAN_INTERVAL_SECONDS = 10

# Índices das colunas na tabela HTML (a seguir ao nome da interface)
# Colunas 0-7: RX | Colunas 8-15: TX
API_RX_BYTES_IDX = 0
API_RX_PACKETS_IDX = 1
API_TX_BYTES_IDX = 8
API_TX_PACKETS_IDX = 9
API_INTERFACE_NAME_IDX = 0

# Deixa vazio se não houver interface WAN dedicada na tabela ou se todas as eth* forem LAN
WAN_INTERFACES = ()