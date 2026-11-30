# custom_components/HA_MEO_router_traffic_monitor/api_client.py

import base64
import logging
import re
import time
from typing import Any, Dict, List, Optional

import aiohttp
from bs4 import BeautifulSoup

from .const import (
    API_RX_BYTES_IDX,
    API_RX_PACKETS_IDX,
    API_TX_BYTES_IDX,
    API_TX_PACKETS_IDX,
    WAN_INTERFACES,
)

_LOGGER = logging.getLogger(__name__)

# Endpoint único: devolve interfaces Ethernet (eth*) e Wi-Fi (wl*)
STATS_PATH = "/ss-json/fgw.lanstatistics.json"

# Novo login de 30 em 30 minutos
SESSION_MAX_AGE = 30 * 60  # segundos

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=10)

COUNTER_MODULO = 2**32  # os contadores do router são de 32 bits
BYTES_PER_MB = 1_000_000  # o HA define MB como 10^6 bytes

CATEGORIES = ("ethernet", "wifi", "wan")


class RouterSessionError(Exception):
    """Raised when the router session is invalid or expired."""


class RouterApiClient:
    """Client for router API."""

    def __init__(self, host: str, username: str, password: str, session: aiohttp.ClientSession):
        """Initialize the client."""
        self._host = host
        self._username = username
        self._password = password
        self._session = session

        self._session_id: Optional[str] = None
        self._session_started: Optional[float] = None  # time.monotonic() do último login

        # Leitura anterior (para calcular diferenças) e instante em que foi feita
        self._previous: Dict[str, Dict[str, Optional[int]]] = {}
        self._last_monotonic: Optional[float] = None

        # Totais acumulados (bytes) desde que o cliente arrancou, já corrigidos das voltas de 32 bits
        self._acc_iface: Dict[str, Dict[str, int]] = {}
        self._acc_cat: Dict[str, Dict[str, int]] = {c: {"rx": 0, "tx": 0} for c in CATEGORIES}

    # ------------------------------------------------------------------
    # Sessão / autenticação
    # ------------------------------------------------------------------
    def _session_expired(self) -> bool:
        """Return True if there is no session or it is older than SESSION_MAX_AGE."""
        if not self._session_id or self._session_started is None:
            return True
        return (time.monotonic() - self._session_started) >= SESSION_MAX_AGE

    def _invalidate_session(self) -> None:
        """Forget the current session so a new login is forced."""
        self._session_id = None
        self._session_started = None

    async def _ensure_session(self) -> None:
        """Log in again if there is no session or it is older than 30 minutes."""
        if self._session_expired():
            if self._session_id:
                _LOGGER.info(
                    "Router session older than %s minutes, performing a new login",
                    SESSION_MAX_AGE // 60,
                )
            await self._authenticate()

    async def _authenticate(self) -> None:
        """Perform authentication and get SESSIONID."""
        auth_string = f"{self._username}:{self._password}"
        encoded_auth = base64.b64encode(auth_string.encode()).decode("ascii")
        headers = {"Authorization": f"Basic {encoded_auth}"}

        auth_url = f"http://{self._host}/index.html"
        _LOGGER.debug("Attempting to authenticate to %s", auth_url)

        self._invalidate_session()

        async with self._session.get(
            auth_url, headers=headers, allow_redirects=False, timeout=REQUEST_TIMEOUT
        ) as response:
            if response.status == 200:
                _LOGGER.debug("Authentication returned 200 OK without redirect.")
            elif response.status == 302:
                _LOGGER.debug("Authentication redirect detected.")
            else:
                response.raise_for_status()

            set_cookie_header = response.headers.getall("Set-Cookie", [])
            session_cookie = next((c for c in set_cookie_header if "SESSIONID=" in c), None)

            if not session_cookie:
                raise ValueError("SESSIONID cookie not found in response headers.")

            match = re.search(r"SESSIONID=([^;]+)", session_cookie)
            if not match:
                raise ValueError("Failed to extract SESSIONID from cookie string.")

            self._session_id = match.group(0)
            self._session_started = time.monotonic()
            _LOGGER.debug("Successfully obtained a new SESSIONID")

    # ------------------------------------------------------------------
    # Pedidos
    # ------------------------------------------------------------------
    async def _request_json(self) -> Dict[str, Any]:
        """Do a single GET to the stats endpoint and return the validated JSON."""
        url = f"http://{self._host}{STATS_PATH}"
        headers = {"Cookie": self._session_id}
        _LOGGER.debug("Fetching stats from %s", url)

        async with self._session.get(url, headers=headers, timeout=REQUEST_TIMEOUT) as response:
            if response.status in (401, 403):
                raise RouterSessionError(f"HTTP {response.status} from {url}")
            response.raise_for_status()

            try:
                # content_type=None: não falha se o router devolver um mimetype estranho
                data = await response.json(content_type=None)
            except (ValueError, aiohttp.ContentTypeError) as err:
                # Normalmente é a página de login em HTML quando a sessão expirou
                raise RouterSessionError(f"Response from {url} is not valid JSON") from err

        if not isinstance(data, dict) or not isinstance(data.get("stats"), str):
            raise RouterSessionError(
                "Unexpected API response format: 'stats' field missing or not a string"
            )

        return data

    async def _get_raw_stats(self) -> Dict[str, Any]:
        """Fetch raw stats, renewing the session proactively (30 min) and on failure."""
        await self._ensure_session()
        try:
            return await self._request_json()
        except RouterSessionError as err:
            _LOGGER.warning("Router session invalid (%s). Logging in again and retrying.", err)
            await self._authenticate()
            return await self._request_json()

    # ------------------------------------------------------------------
    # Parsing
    # ------------------------------------------------------------------
    def _parse_html_table(self, html_content: str) -> List[Dict[str, Any]]:
        """Parse the HTML table from the 'stats' field."""
        soup = BeautifulSoup(f"<table>{html_content}</table>", "html.parser")
        result = []

        for row_tag in soup.find_all("tr"):
            tds = row_tag.find_all("td")
            if not tds:
                continue

            interface_name = tds[0].get_text(strip=True)
            data_values = []
            for i in range(1, len(tds)):
                try:
                    data_values.append(int(tds[i].get_text(strip=True)))
                except ValueError:
                    data_values.append(0)

            result.append({
                "interface": interface_name,
                "data": data_values,
            })

        _LOGGER.debug("Parsed HTML table: %s", result)
        return result

    # ------------------------------------------------------------------
    # Cálculos
    # ------------------------------------------------------------------
    @staticmethod
    def _col(data: List[int], idx: int) -> Optional[int]:
        """Return column `idx` or None if the row is too short."""
        return data[idx] if idx < len(data) else None

    @staticmethod
    def _category_of(interface: str) -> str:
        """Classify an interface as 'wan', 'wifi' or 'ethernet' (LAN)."""
        if interface in WAN_INTERFACES:
            return "wan"
        if interface.startswith("wl"):  # ex.: "wl0[Wi-Fi 2.4GHz]"
            return "wifi"
        return "ethernet"

    @staticmethod
    def _counter_delta(
        prev_bytes: Optional[int],
        curr_bytes: Optional[int],
        prev_pkts: Optional[int],
        curr_pkts: Optional[int],
    ) -> int:
        """
        Bytes transferred between two readings of a 32-bit counter.

        - Counter went up: normal case.
        - Bytes went down but packets did not: 32-bit wrap-around.
        - Bytes and packets both went down: the router rebooted (counters restarted at 0).
        """
        if prev_bytes is None or curr_bytes is None:
            return 0
        if curr_bytes >= prev_bytes:
            return curr_bytes - prev_bytes
        if prev_pkts is not None and curr_pkts is not None and curr_pkts < prev_pkts:
            return curr_bytes  # reinício do router
        return curr_bytes + COUNTER_MODULO - prev_bytes  # volta do contador

    @staticmethod
    def _node(is_wan: bool, rx_speed, tx_speed, rx_total: int, tx_total: int) -> Dict[str, Any]:
        """
        Build a result node with download/upload from the router's RX/TX.

        WAN:      download = RX, upload = TX
        LAN/WiFi: download = TX, upload = RX  (o TX do router é o que os clientes descarregam)
        Speeds are in MB/s (None when not yet available), totals in bytes.
        """
        if is_wan:
            dl_speed, ul_speed, dl_total, ul_total = rx_speed, tx_speed, rx_total, tx_total
        else:
            dl_speed, ul_speed, dl_total, ul_total = tx_speed, rx_speed, tx_total, rx_total

        return {
            "download": None if dl_speed is None else dl_speed / BYTES_PER_MB,
            "upload": None if ul_speed is None else ul_speed / BYTES_PER_MB,
            "total_download": dl_total,
            "total_upload": ul_total,
        }

    def _process(self, rows: List[Dict[str, Any]], elapsed: Optional[float]) -> Dict[str, Any]:
        """Compute speeds and accumulated totals per interface and per category."""
        have_speed = elapsed is not None and elapsed > 0
        cat_speed = {c: {"rx": 0.0, "tx": 0.0} for c in CATEGORIES} if have_speed else None

        interfaces: Dict[str, Any] = {}
        current: Dict[str, Dict[str, Optional[int]]] = {}

        for row in rows:
            name = row["interface"]
            data = row["data"]
            category = self._category_of(name)

            cur = {
                "rx": self._col(data, API_RX_BYTES_IDX) or 0,
                "tx": self._col(data, API_TX_BYTES_IDX) or 0,
                "rx_pkts": self._col(data, API_RX_PACKETS_IDX),
                "tx_pkts": self._col(data, API_TX_PACKETS_IDX),
            }
            current[name] = cur

            prev = self._previous.get(name)
            acc = self._acc_iface.setdefault(name, {"rx": 0, "tx": 0})

            rx_speed = tx_speed = None
            if prev is not None:
                rx_delta = self._counter_delta(prev["rx"], cur["rx"], prev["rx_pkts"], cur["rx_pkts"])
                tx_delta = self._counter_delta(prev["tx"], cur["tx"], prev["tx_pkts"], cur["tx_pkts"])

                acc["rx"] += rx_delta
                acc["tx"] += tx_delta
                self._acc_cat[category]["rx"] += rx_delta
                self._acc_cat[category]["tx"] += tx_delta

                if have_speed:
                    rx_speed = rx_delta / elapsed  # bytes/s
                    tx_speed = tx_delta / elapsed
                    cat_speed[category]["rx"] += rx_speed
                    cat_speed[category]["tx"] += tx_speed

            node = self._node(category == "wan", rx_speed, tx_speed, acc["rx"], acc["tx"])
            node["raw"] = data
            interfaces[name] = node

        # --- Totais por categoria ---
        def speeds(cat: str):
            if cat_speed is None:
                return None, None
            return cat_speed[cat]["rx"], cat_speed[cat]["tx"]

        totals: Dict[str, Any] = {}
        for cat in ("ethernet", "wifi"):
            rx_s, tx_s = speeds(cat)
            totals[cat] = self._node(False, rx_s, tx_s, self._acc_cat[cat]["rx"], self._acc_cat[cat]["tx"])

        if WAN_INTERFACES:
            # Global = tráfego real da internet (WAN)
            rx_s, tx_s = speeds("wan")
            totals["global"] = self._node(True, rx_s, tx_s, self._acc_cat["wan"]["rx"], self._acc_cat["wan"]["tx"])
        else:
            # Sem WAN definida: Global = Ethernet + Wi-Fi (perspetiva dos clientes)
            eth_rx, eth_tx = speeds("ethernet")
            wifi_rx, wifi_tx = speeds("wifi")
            rx_s = None if eth_rx is None else eth_rx + wifi_rx
            tx_s = None if eth_tx is None else eth_tx + wifi_tx
            totals["global"] = self._node(
                False,
                rx_s,
                tx_s,
                self._acc_cat["ethernet"]["rx"] + self._acc_cat["wifi"]["rx"],
                self._acc_cat["ethernet"]["tx"] + self._acc_cat["wifi"]["tx"],
            )

        self._previous = current
        return {"interfaces": interfaces, "totals": totals}

    # ------------------------------------------------------------------
    # API pública
    # ------------------------------------------------------------------
    async def async_get_stats(self) -> Dict[str, Any]:
        """Fetch and process router statistics."""
        try:
            raw_data = await self._get_raw_stats()
        except Exception as err:
            _LOGGER.error("Failed to get router stats: %s", err)
            raise

        rows = self._parse_html_table(raw_data["stats"])

        now = time.monotonic()
        elapsed = None if self._last_monotonic is None else now - self._last_monotonic

        result = self._process(rows, elapsed)
        self._last_monotonic = now
        return result