"""Cliente WebSocket privado de Kraken (lectura en tiempo real + trading).

Kraken expone dos URLs (ver docs Kraken Developers / Spot WebSocket):
  - Datos de mercado públicos:  wss://ws.kraken.com        (sin auth)
  - Cuenta privada + trading:   wss://ws-auth.kraken.com   (token corto)

La autenticación NO usa la API key directamente sobre el socket: se obtiene un
token de 15 min vía REST `GetWebSocketsToken` (mismo firmado HMAC-SHA512) y se
incluye en cada mensaje de suscripción y de trading. El token no caduca mientras
la conexión privada se mantenga activa; se renueva proactivamente antes de expirar
y re-suscribe si Kraken responde "Token is expired".

Canales privados v1 consumidos:
  - `openOrders`: snapshot + updates de órdenes abiertas (status, vol_exec, ...).
  - `ownTrades`:  fills ejecutados por el usuario.

Trading v1 sobre la misma conexión:
  - `addOrder`     -> respuesta `addOrderStatus`  {status, descr, txid}
  - `cancelOrder`  -> respuesta `cancelOrderStatus`

El diseño sigue el patrón de `gateways/kraken_stream.py`: `websocket.WebSocket`
en un hilo daemon con loop de reconexión + backoff exponencial.
"""

import json
import logging
import threading
import time

import websocket

from services.kraken_execution.kraken_client import kraken_private_post
from services.kraken_execution.kraken_config import is_credentials_configured
from services.kraken_execution.kraken_errors import KrakenExecutionError

logger = logging.getLogger(__name__)

WS_AUTH_URL = "wss://ws-auth.kraken.com"

# Eventos de respuesta que resuelven una petición de trading en vuelo.
TRADING_RESPONSE_EVENTS = ("addOrderStatus", "cancelOrderStatus", "amendOrderStatus")

# Códigos de fallo de TRANSPORTE (reintentables vía REST) vs. rechazo definitivo.
WS_TRANSPORT_ERROR_CODES = frozenset({"WS_NOT_CONNECTED", "WS_TIMEOUT", "NETWORK"})


class KrakenWsTokenManager:
    """Obtiene y renueva el token WebSocket vía REST GetWebSocketsToken."""

    TOKEN_TTL_SECONDS = 900.0        # Kraken: válido 15 minutos
    REFRESH_AHEAD_SECONDS = 180.0    # renueva 3 min antes de expirar

    def __init__(self):
        self._token = None
        self._expires_at = 0.0
        self._lock = threading.Lock()

    def get_token(self) -> str:
        with self._lock:
            if self._token and time.time() < (self._expires_at - self.REFRESH_AHEAD_SECONDS):
                return self._token
            self._refresh()
            return self._token

    def _refresh(self):
        result = kraken_private_post("GetWebSocketsToken", {})
        token = result.get("token")
        if not token:
            raise KrakenExecutionError(
                "Kraken no devolvió WebSocket token (¿permiso 'Access WebSocket API' activo?).",
                code="WS_NO_TOKEN",
            )
        self._token = token
        self._expires_at = time.time() + self.TOKEN_TTL_SECONDS
        logger.info("[KrakenWS] Token WebSocket obtenido/renovado.")

    def invalidate(self):
        with self._lock:
            self._token = None
            self._expires_at = 0.0


class KrakenWsClient:
    """Conexión WebSocket privada persistente: feeds + trading con reconexión."""

    def __init__(self, url: str = WS_AUTH_URL, channels=("openOrders", "ownTrades")):
        self.url = url
        self.channels = tuple(channels)
        self._ws = None
        self._thread = None
        self._stop_event = threading.Event()
        self._connected = threading.Event()
        self._handlers = {}
        self._handlers_lock = threading.Lock()
        self.token_manager = KrakenWsTokenManager()
        # Correlación petición/respuesta de trading (serializada por lock).
        self._trading_lock = threading.Lock()
        self._response_event = threading.Event()
        self._expected_event = None
        self._last_response = None

    # ─────────────────────────── ciclo de vida ───────────────────────────

    @property
    def is_connected(self) -> bool:
        return self._connected.is_set() and self._ws is not None

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="KrakenWsClient", daemon=True)
        self._thread.start()
        logger.info("[KrakenWS] Cliente WebSocket iniciado.")

    def stop(self, timeout: float = 3.0):
        self._stop_event.set()
        self._connected.clear()
        ws, self._ws = self._ws, None
        try:
            if ws is not None:
                ws.close()
        except Exception:
            pass
        if self._thread is not None:
            self._thread.join(timeout=timeout)
        self._thread = None
        logger.info("[KrakenWS] Cliente WebSocket detenido.")

    # ─────────────────────────── suscriptores ────────────────────────────

    def register_handler(self, channel: str, fn):
        with self._handlers_lock:
            self._handlers.setdefault(channel, []).append(fn)

    def get_token(self) -> str:
        return self.token_manager.get_token()

    # ─────────────────────────── loop interno ────────────────────────────

    def _run_loop(self):
        backoff = 1.0
        while not self._stop_event.is_set():
            ws = None
            try:
                if not is_credentials_configured():
                    logger.info("[KrakenWS] Credenciales ausentes; no se conecta.")
                    return
                token = self.token_manager.get_token()
                ws = websocket.WebSocket()
                ws.connect(self.url, timeout=20)
                ws.settimeout(30)
                self._ws = ws
                self._connected.set()
                self._subscribe(ws, token)
                backoff = 1.0

                while not self._stop_event.is_set():
                    try:
                        raw = ws.recv()
                    except websocket.WebSocketTimeoutException:
                        continue  # keep-alive: sin traffic, la conexión sigue viva
                    except websocket.WebSocketConnectionClosedException:
                        break
                    if not raw:
                        continue
                    self._handle_message(raw)
            except KrakenExecutionError as exc:
                logger.warning(f"[KrakenWS] error de credenciales/token: {exc}")
            except Exception as exc:
                logger.warning(f"[KrakenWS] conexión cerrada/error: {exc}")
            finally:
                self._connected.clear()
                self._ws = None
                try:
                    if ws is not None:
                        ws.close()
                except Exception:
                    pass
            if self._stop_event.is_set():
                break
            self._stop_event.wait(backoff)
            backoff = min(backoff * 2, 30.0)

    def _subscribe(self, ws, token: str):
        for channel in self.channels:
            ws.send(json.dumps({
                "event": "subscribe",
                "subscription": {"name": channel, "token": token},
            }))
        logger.info(f"[KrakenWS] Suscrito a canales privados: {', '.join(self.channels)}.")

    def _handle_message(self, raw):
        try:
            msg = json.loads(raw)
        except Exception:
            return

        # ── Mensajes-dict: control + respuestas de trading ──
        if isinstance(msg, dict):
            event = msg.get("event")
            if event == "heartbeat":
                return
            if event == "subscriptionStatus":
                if msg.get("status") == "error":
                    logger.warning(f"[KrakenWS] subscription error: {msg.get('errorMessage')}")
                    self.token_manager.invalidate()
                    self._force_reconnect()
                return
            if event in TRADING_RESPONSE_EVENTS:
                if self._expected_event == event and not self._response_event.is_set():
                    self._last_response = msg
                    self._response_event.set()
                return
            if event == "error":
                logger.warning(f"[KrakenWS] evento error: {msg}")
            return

        # ── Mensajes-array: datos de canales privados ──
        # Formato v1: [payload, "openOrders"|"ownTrades", {sequence}]
        if isinstance(msg, list) and len(msg) >= 2:
            channel = msg[1]
            payload = msg[0]
            with self._handlers_lock:
                fns = list(self._handlers.get(channel, []))
            for fn in fns:
                try:
                    fn(payload, msg)
                except Exception as exc:
                    logger.warning(f"[KrakenWS] handler error en canal {channel}: {exc}")

    def _force_reconnect(self):
        ws = self._ws
        try:
            if ws is not None:
                ws.close()
        except Exception:
            pass

    # ─────────────────────────── trading ─────────────────────────────────

    def request_trading(self, message: dict, expected_event: str, timeout: float = 10.0) -> dict:
        """Envía una petición de trading y espera su respuesta (serializada)."""
        if not self.is_connected:
            raise KrakenExecutionError("Kraken WS no conectado.", code="WS_NOT_CONNECTED")
        with self._trading_lock:
            ws = self._ws
            if ws is None:
                raise KrakenExecutionError("Kraken WS no conectado.", code="WS_NOT_CONNECTED")
            self._response_event.clear()
            self._expected_event = expected_event
            self._last_response = None
            try:
                ws.send(json.dumps(message))
            except Exception as exc:
                raise KrakenExecutionError(
                    f"Falló el envío por Kraken WS: {exc}", code="NETWORK"
                ) from exc
            if not self._response_event.wait(timeout):
                raise KrakenExecutionError(
                    f"Timeout esperando {expected_event} de Kraken WS.", code="WS_TIMEOUT"
                )
            return self._last_response or {}


# ─────────────────────────── singleton del módulo ───────────────────────────

_default_client = None
_default_client_lock = threading.Lock()


def get_default_ws_client() -> KrakenWsClient:
    """Devuelve (creando bajo demanda) el cliente WebSocket compartido."""
    global _default_client
    with _default_client_lock:
        if _default_client is None:
            _default_client = KrakenWsClient()
        return _default_client
