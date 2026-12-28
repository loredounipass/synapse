"""Cliente privado de Kraken Futures (Derivatives) para PERPETUOS.

Kraken Futures es una API DISTINTA del spot:
  - Base REST:  https://futures.kraken.com/derivatives/api/v3
  - Auth:       headers `APIKey` (pública) + `Authent` (firma) + `Nonce` (opcional).
  - Firma:      Authent = base64( HMAC_SHA512( b64decode(secret),
                  SHA256( postData + nonce + endpointPath ).digest() ) )
                donde `endpointPath` es la ruta SIN el prefijo `/derivatives`
                (ej: `/api/v3/sendorder`) y `postData` es el body urlencoded
                EXACTAMENTE como se envía.

Esto difiere del spot (que usa API-Key + API-Sign y firma path + SHA256(nonce+body)).
La firma está verificada contra el golden vector del SDK python-kraken-sdk
(ver tests/test_kraken_futures_client.py).

Endpoints usados:
  - POST /api/v3/sendorder            -> {result, sendStatus:{status, order_id, ...}}
  - POST /api/v3/cancelorder          -> {result, cancelStatus:{...}}
  - PUT  /api/v3/leveragepreferences  -> fija apalancamiento/margen por símbolo
  - GET  /api/v3/account              -> saldos/estado de la cuenta de futuros
  - GET  /api/v3/openorders           -> órdenes abiertas de futuros
"""

import base64
import hashlib
import hmac
import logging
import threading
import time
from typing import Any, Dict, Optional
from urllib.parse import urlencode

import requests

from services.kraken_execution.kraken_config import (
    KRAKEN_FUTURES_API_PATH,
    KRAKEN_FUTURES_BASE,
    get_futures_api_key,
    get_futures_api_secret,
    is_futures_configured,
)
from services.kraken_execution.kraken_errors import KrakenExecutionError

logger = logging.getLogger(__name__)

RATE_LIMIT_PER_SECOND = 8.0
MAX_RETRIES = 2
RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
TIMEOUT_SECONDS = 15.0
BACKOFF_BASE_SECONDS = 0.5

# status de sendStatus/cancelStatus que cuentan como éxito de colocación.
_PLACED_STATUSES = frozenset({
    "placed", "filled", "partiallyFilled", "edited", "triggered",
})
# Mapeo de status de Kraken Futures a status canónico de Synapse.
_FUTURES_STATUS_MAP = {
    "placed": "OPEN",
    "filled": "FILLED",
    "partiallyFilled": "PARTIALLY_FILLED",
    "cancelled": "CANCELED",
    "canceled": "CANCELED",
    "edited": "OPEN",
    "expired": "EXPIRED",
    "marketSuspended": "ERROR",
    "marketInactive": "ERROR",
    "invalidPrice": "ERROR",
    "invalidSize": "ERROR",
    "insufficientAvailableFunds": "ERROR",
    "wouldCauseLiquidation": "ERROR",
    "maxPositionViolation": "ERROR",
    "fixedLeverageTooHigh": "ERROR",
    "clientOrderIdAlreadyExist": "ERROR",
}

_session = requests.Session()
_rate_lock = threading.Lock()
_last_call_ts = 0.0


def build_authent(post_data: str, nonce: str, endpoint_path: str, api_secret: str) -> str:
    """Calcula el header `Authent` de Kraken Futures.

    recipe = base64( HMAC_SHA512( b64decode(secret), SHA256(postData + nonce + path) ) )
    `endpoint_path` debe llegar SIN el prefijo `/derivatives` (se normaliza aquí).
    """
    path = endpoint_path
    if path.startswith("/derivatives"):
        path = path[len("/derivatives"):]
    if not path.startswith(KRAKEN_FUTURES_API_PATH):
        # Acepta también 'sendorder' a secas y lo normaliza a '/api/v3/sendorder'.
        path = f"{KRAKEN_FUTURES_API_PATH}/{path.lstrip('/')}"

    message = f"{post_data}{nonce}{path}".encode("utf-8")
    sha_digest = hashlib.sha256(message).digest()  # bytes crudos (NO hexdigest)
    key = base64.b64decode(api_secret)
    sign = hmac.new(key, sha_digest, hashlib.sha512).digest()
    return base64.b64encode(sign).decode("utf-8")


def build_nonce() -> str:
    """Nonce incremental (ms de época) como string, según la doc de Futures."""
    return str(int(time.time() * 1000))


def _throttle():
    global _last_call_ts
    with _rate_lock:
        wait = (1.0 / RATE_LIMIT_PER_SECOND) - (time.time() - _last_call_ts)
        if wait > 0:
            time.sleep(wait)
        _last_call_ts = time.time()


def map_futures_status(raw_status: str) -> str:
    """Normaliza un status de sendStatus/cancelStatus de Kraken Futures."""
    return _FUTURES_STATUS_MAP.get(str(raw_status or ""), "PENDING")


def is_futures_error_status(raw_status: str) -> bool:
    return map_futures_status(raw_status) == "ERROR"


def kraken_futures_request(
    endpoint: str,
    params: Optional[Dict[str, Any]] = None,
    method: str = "POST",
) -> Dict[str, Any]:
    """Ejecuta una petición privada firmada contra Kraken Futures y devuelve el JSON.

    Lanza KrakenExecutionError ante credenciales ausentes, fallos de red/HTTP o
    `result: "error"` de Kraken.
    """
    if not is_futures_configured():
        raise KrakenExecutionError(
            "Credenciales de Kraken Futures no configuradas "
            "(KRAKENAPIPFUTUROS / KRAKENAPIPFUTUROS_SECRET). Los perpetuos requieren "
            "una clave de Derivatives aparte de la spot.",
            code="NO_FUTURES_CREDENTIALS",
        )

    # Normaliza la ruta de firma y la URL.
    path = endpoint
    if path.startswith("/derivatives"):
        path = path[len("/derivatives"):]
    if not path.startswith(KRAKEN_FUTURES_API_PATH):
        path = f"{KRAKEN_FUTURES_API_PATH}/{path.lstrip('/')}"
    url = f"{KRAKEN_FUTURES_BASE}{path}"

    post_data = urlencode(params or {})
    last_error = None

    for attempt in range(MAX_RETRIES + 1):
        _throttle()
        nonce = build_nonce()
        authent = build_authent(post_data, nonce, path, get_futures_api_secret())
        headers = {
            "APIKey": get_futures_api_key(),
            "Authent": authent,
            "Nonce": nonce,
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            "User-Agent": "Synapse-Execution/1.0",
        }
        try:
            if method.upper() == "GET":
                resp = _session.get(url, params=params or {}, headers=headers, timeout=TIMEOUT_SECONDS)
            else:
                resp = _session.request(
                    method.upper(), url, data=post_data, headers=headers, timeout=TIMEOUT_SECONDS
                )
        except (requests.ConnectionError, requests.Timeout) as exc:
            last_error = exc
            if attempt < MAX_RETRIES:
                time.sleep(BACKOFF_BASE_SECONDS * (attempt + 1))
                continue
            raise KrakenExecutionError(f"Kraken Futures inaccesible: {exc}", code="NETWORK") from exc

        if resp.status_code in RETRYABLE_STATUS and attempt < MAX_RETRIES:
            time.sleep(BACKOFF_BASE_SECONDS * (attempt + 1))
            continue
        if resp.status_code != 200:
            raise KrakenExecutionError(
                f"Kraken Futures respondió HTTP {resp.status_code}: {resp.text[:200]}",
                code=f"HTTP_{resp.status_code}",
            )
        try:
            payload = resp.json()
        except ValueError as exc:
            raise KrakenExecutionError("JSON inválido de Kraken Futures.", code="BAD_JSON") from exc

        if isinstance(payload, dict) and payload.get("result") == "error":
            err = payload.get("error") or payload.get("errors") or payload
            raise KrakenExecutionError(
                f"Kraken Futures error: {err}", code="FUTURES_ERROR", result=payload
            )
        return payload if isinstance(payload, dict) else {}

    raise KrakenExecutionError(
        f"Kraken Futures inaccesible tras reintentos: {last_error}", code="NETWORK"
    )


# ─────────────────────────── Trading ───────────────────────────

def send_order(
    symbol: str,
    side: str,
    size,
    order_type: str = "lmt",
    limit_price=None,
    stop_price=None,
    reduce_only: bool = False,
    cli_ord_id: Optional[str] = None,
    trigger_signal: str = "last",
) -> Dict[str, Any]:
    """Coloca una orden de futuros (POST /sendorder). Devuelve forma normalizada.

    `order_type`: 'lmt' (límite), 'mkt' (mercado), 'stp' (stop), 'take_profit'.
    Para 'stp'/'take_profit' se usa `stop_price` (disparador) y opcionalmente
    `limit_price` (peor precio de ejecución; si se omite dispara a mercado).
    """
    params: Dict[str, Any] = {
        "symbol": symbol,
        "side": str(side).lower(),
        "size": size,
        "orderType": order_type,
    }
    if limit_price is not None:
        params["limitPrice"] = limit_price
    if stop_price is not None:
        params["stopPrice"] = stop_price
    if reduce_only:
        params["reduceOnly"] = "true"
    if cli_ord_id:
        params["cliOrdId"] = cli_ord_id
    if order_type in ("stp", "take_profit", "trailing_stop"):
        params["triggerSignal"] = trigger_signal

    payload = kraken_futures_request("/api/v3/sendorder", params, method="POST")
    send_status = payload.get("sendStatus") or {}
    raw_status = str(send_status.get("status") or "")
    order_id = send_status.get("order_id")
    return {
        "order_id": order_id,
        "txid": order_id,  # alias para consistencia con el cliente spot
        "status": map_futures_status(raw_status),
        "raw_status": raw_status,
        "send_status": send_status,
        "transport": "futures_rest",
    }


def cancel_order(order_id: str) -> Dict[str, Any]:
    """Cancela una orden de futuros abierta (POST /cancelorder)."""
    payload = kraken_futures_request(
        "/api/v3/cancelorder", {"order_id": order_id}, method="POST"
    )
    cancel_status = payload.get("cancelStatus") or {}
    raw_status = str(cancel_status.get("status") or "")
    return {
        "order_id": order_id,
        "status": map_futures_status(raw_status) if raw_status else "CANCELED",
        "raw_status": raw_status,
        "cancel_status": cancel_status,
        "transport": "futures_rest",
    }


def set_leverage(symbol: str, max_leverage, margin_mode: str = "isolated") -> Dict[str, Any]:
    """Fija el apalancamiento/margen de un símbolo (PUT /leveragepreferences).

    Best-effort: si Kraken lo rechaza (p.ej. leverage no disponible para la
    cuenta), se propaga el error para que el caller decida.
    """
    params: Dict[str, Any] = {"symbol": symbol, "marginMode": margin_mode}
    if max_leverage is not None:
        params["maxLeverage"] = max_leverage
    payload = kraken_futures_request("/api/v3/leveragepreferences", params, method="PUT")
    return {"symbol": symbol, "result": payload.get("result"), "raw": payload}


# ─────────────────────────── Lectura de cuenta ───────────────────────────

def get_account() -> Dict[str, Any]:
    """Estado de la cuenta de futuros (saldos, margen). GET /account."""
    return kraken_futures_request("/api/v3/account", method="GET")


def get_open_orders(symbol: Optional[str] = None) -> Dict[str, Any]:
    """Órdenes abiertas de futuros. GET /openorders."""
    params = {"symbol": symbol} if symbol else {}
    return kraken_futures_request("/api/v3/openorders", params, method="GET")


def get_positions() -> Dict[str, Any]:
    """Posiciones abiertas de futuros. GET /positions."""
    return kraken_futures_request("/api/v3/positions", method="GET")
