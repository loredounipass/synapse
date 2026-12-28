"""Cliente HTTP privado de Kraken: sesión, rate limit y reintentos.

Sigue el patrón de `services/data_fetchers/http_client.py` adaptado a las
llamadas POST firmadas de la API privada:
  - Reutiliza conexiones TCP/TLS mediante `requests.Session`.
  - Rate limiting propio (token bucket simple, ~10 req/s) para no quemar el
    límite de Kraken (15 calls/s por key).
  - Reintentos con backoff lineal solo ante 429/5xx y fallos de red.
  - Timeout corto (10s) porque la ejecución es sensible a la latencia.
"""

import logging
import threading
import time

import requests

from services.kraken_execution.kraken_config import (
    KRAKEN_API_BASE,
    get_api_key,
    get_api_secret,
    is_credentials_configured,
)
from services.kraken_execution.kraken_errors import (
    KrakenExecutionError,
    normalize_kraken_response,
)
from services.kraken_execution.kraken_signer import build_signed_headers

logger = logging.getLogger(__name__)

RATE_LIMIT_PER_SECOND = 10.0
MAX_RETRIES = 2
RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
TIMEOUT_SECONDS = 10.0
BACKOFF_BASE_SECONDS = 0.5

_session = requests.Session()
_rate_lock = threading.Lock()
_last_call_ts = 0.0


def _throttle():
    """Token bucket simple: garantiza >= 1/10s entre llamadas salientes."""
    global _last_call_ts
    with _rate_lock:
        wait = (1.0 / RATE_LIMIT_PER_SECOND) - (time.time() - _last_call_ts)
        if wait > 0:
            time.sleep(wait)
        _last_call_ts = time.time()


def kraken_private_post(endpoint: str, form_fields: dict) -> dict:
    """Ejecuta POST /0/private/<endpoint> firmado y devuelve el campo `result`.

    Lanza KrakenExecutionError ante credenciales ausentes, fallos de red,
    HTTP no-200 o códigos de error EAPI:* de Kraken.
    """
    if not is_credentials_configured():
        raise KrakenExecutionError(
            "Credenciales de Kraken no configuradas (KRAKENAPI / KRAKENAPI_SECRET en .env).",
            code="NO_CREDENTIALS",
        )

    path = f"/0/private/{endpoint}"
    url = f"{KRAKEN_API_BASE}/{endpoint}"
    last_error = None

    for attempt in range(MAX_RETRIES + 1):
        _throttle()
        # El nonce/firma se regeneran en CADA intento: Kraken rechaza nonces
        # reutilizados y el postdata debe coincidir exactamente con lo firmado.
        headers, postdata = build_signed_headers(
            get_api_key(), get_api_secret(), path, form_fields
        )
        try:
            resp = _session.post(
                url, data=postdata, headers=headers, timeout=TIMEOUT_SECONDS
            )
        except (requests.ConnectionError, requests.Timeout) as exc:
            last_error = exc
            if attempt < MAX_RETRIES:
                time.sleep(BACKOFF_BASE_SECONDS * (attempt + 1))
                continue
            raise KrakenExecutionError(
                f"Kraken inaccesible: {exc}", code="NETWORK"
            ) from exc

        if resp.status_code in RETRYABLE_STATUS and attempt < MAX_RETRIES:
            time.sleep(BACKOFF_BASE_SECONDS * (attempt + 1))
            continue
        if resp.status_code != 200:
            raise KrakenExecutionError(
                f"Kraken respondió HTTP {resp.status_code}: {resp.text[:200]}",
                code=f"HTTP_{resp.status_code}",
            )
        try:
            payload = resp.json()
        except ValueError as exc:
            raise KrakenExecutionError(
                "Respuesta JSON inválida de Kraken.", code="BAD_JSON"
            ) from exc
        return normalize_kraken_response(payload)

    raise KrakenExecutionError(
        f"Kraken inaccesible tras {MAX_RETRIES} reintentos: {last_error}",
        code="NETWORK",
    )


def normalize_keyed_dict(raw, key: str, id_field: str = "txid") -> list:
    """Aplansa la forma `{id: obj}` (o `[obj]`) que Kraken usa en sus respuestas.

    Kraken devuelve `trades`, `ledger`, `closed` y `open` como DICT indexado por
    txid/refid (NO como lista). Esto los convierte en LISTA inyectando `id_field`
    desde la clave del dict, para que el frontend y las tools MCP puedan iterarlos
    con `.map()` sin crashear. Si el nodo ya es una lista, se devuelve tal cual;
    si falta o no es ni dict ni lista, devuelve [].
    """
    node = (raw or {}).get(key)
    if isinstance(node, dict):
        out = []
        for obj_id, obj in node.items():
            if isinstance(obj, dict):
                out.append({**obj, id_field: obj.get(id_field) or obj_id})
        return out
    return node if isinstance(node, list) else []
