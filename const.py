# custom_components/HA_MEO_router_traffic_monitor/const.py

from homeassistant.const import (
    CONF_HOST,
    CONF_USERNAME,
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
)

# Tem de ser igual ao nome da pasta em custom_components/ e ao "domain" do manifest.json
DOMAIN = "HA_MEO_router_traffic_monitor"

# Intervalo de atualização por defeito, em segundos.
# Os contadores de bytes do router são de 32 bits (dão a volta a 4,29 GB): a 1 Gbps isso
# acontece em ~34 s, por isso não convém passar de ~30 s. 10 s é um bom compromisso.
DEFAULT_SCAN_INTERVAL_SECONDS = 10

# Índices das colunas na tabela HTML (a seguir ao nome da interface)
# Colunas 0-7: RX | Colunas 8-15: TX
API_RX_BYTES_IDX = 0
API_RX_PACKETS_IDX = 1   # usado para distinguir "volta do contador" de "reinício do router"
API_TX_BYTES_IDX = 8
API_TX_PACKETS_IDX = 9
API_INTERFACE_NAME_IDX = 0

# Interfaces ligadas à internet (WAN). Nelas o download é o RX; nas restantes (LAN/Wi-Fi) é o TX.
# O "Global" passa a ser o tráfego da WAN. Se não quiseres este comportamento, deixa vazio: ()
WAN_INTERFACES = ("eth0",)