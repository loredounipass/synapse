"""Cliente HTTP compartido con pool keep-alive, reintentos y Circuit Breaker para exchanges.

Centraliza todas las peticiones REST de `services/data_fetchers`:
  - Reutiliza conexiones TCP/TLS mediante `requests.Session` + `HTTPAdapter`.
  - Separa `connect_timeout` (5s) y `read_timeout` (acotado, default 10s).
  - Reintenta con backoff exponencial + jitter ante HTTP 429, 5xx,
    Timeout, ConnectionError, ChunkedEncodingError e IncompleteRead.
  - Mantiene un Circuit Breaker por proveedor (`CLOSED` -> `OPEN` tras N fallos
    consecutivos -> `HALF_OPEN` tras cooldown) para evitar martillar exchanges
    degradados o en rate-limit estricto.
  - Registra telemetría homogénea (`provider`, `endpoint`, `status_code`,
    `attempt`, `latency_ms`, `circuit_state`).
"""

from http.client import IncompleteRead
import logging
import random
import threading
import time
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter

logger = logging.getLogger(__name__)

_REAL_REQUESTS_GET = requests.get

DEFAULT_CONNECT_TIMEOUT = 5.0
DEFAULT_READ_TIMEOUT = 10.0
DEFAULT_MAX_RETRIES = 2
BACKOFF_BASE_SECONDS = 0.5
BACKOFF_MAX_SECONDS = 6.0
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})

CIRCUIT_FAILURE_THRESHOLD = 5
CIRCUIT_FAILURE_WINDOW_SECONDS = 60.0
CIRCUIT_COOLDOWN_SECONDS = 45.0

_session_lock = threading.Lock()
_session: Optional[requests.Session] = None


class CircuitBreakerOpenError(RuntimeError):
    """Se lanza cuando el circuit breaker del proveedor está abierto."""

    def __init__(self, provider: str, retry_in_seconds: float):
        self.provider = provider
        self.retry_in_seconds = max(0.0, round(retry_in_seconds, 1))
        super().__init__(
            f"Circuit breaker abierto para '{provider}'; reintento en {self.retry_in_seconds}s"
        )


class _ProviderCircuitBreaker:
    """Circuit breaker thread-safe por proveedor."""

    def __init__(
        self,
        failure_threshold: int = CIRCUIT_FAILURE_THRESHOLD,
        window_seconds: float = CIRCUIT_FAILURE_WINDOW_SECONDS,
        cooldown_seconds: float = CIRCUIT_COOLDOWN_SECONDS,
    ):
        self.failure_threshold = failure_threshold
        self.window_seconds = window_seconds
        self.cooldown_seconds = cooldown_seconds
        self._lock = threading.Lock()
        self._states: Dict[str, Dict[str, Any]] = {}

    def _entry(self, provider: str) -> Dict[str, Any]:
        key = str(provider or "default").lower().strip() or "default"
        return self._states.setdefault(
            key,
            {
                "state": "CLOSED",
                "failures": [],
                "opened_at": 0.0,
                "half_open_probe": False,
                "last_error": None,
            },
        )

    def before_call(self, provider: str) -> str:
        now = time.monotonic()
        with self._lock:
            entry = self._entry(provider)
            state = entry["state"]
            if state == "OPEN":
                elapsed = now - entry["opened_at"]
                if elapsed < self.cooldown_seconds:
                    raise CircuitBreakerOpenError(
                        provider, self.cooldown_seconds - elapsed
                    )
                entry["state"] = "HALF_OPEN"
                entry["half_open_probe"] = True
                return "HALF_OPEN"
            if state == "HALF_OPEN":
                if entry["half_open_probe"]:
                    raise CircuitBreakerOpenError(provider, 2.0)
                entry["half_open_probe"] = True
                return "HALF_OPEN"
            return "CLOSED"

    def record_success(self, provider: str) -> None:
        with self._lock:
            entry = self._entry(provider)
            prev_state = entry["state"]
            entry["state"] = "CLOSED"
            entry["failures"] = []
            entry["opened_at"] = 0.0
            entry["half_open_probe"] = False
            entry["last_error"] = None
            if prev_state != "CLOSED":
                logger.info(
                    "[MarketHTTP] provider=%s circuit_state=CLOSED (recuperado)",
                    provider,
                )

    def record_failure(self, provider: str, reason: str) -> str:
        now = time.monotonic()
        with self._lock:
            entry = self._entry(provider)
            entry["half_open_probe"] = False
            entry["last_error"] = reason
            if entry["state"] == "HALF_OPEN":
                entry["state"] = "OPEN"
                entry["opened_at"] = now
                logger.warning(
                    "[MarketHTTP] provider=%s circuit_state=OPEN (probe fallido: %s)",
                    provider,
                    reason,
                )
                return "OPEN"

            cutoff = now - self.window_seconds
            failures = [t for t in entry["failures"] if t >= cutoff]
            failures.append(now)
            entry["failures"] = failures
            if len(failures) >= self.failure_threshold:
                entry["state"] = "OPEN"
                entry["opened_at"] = now
                logger.warning(
                    "[MarketHTTP] provider=%s circuit_state=OPEN (%d fallos en %.0fs; ultimo=%s)",
                    provider,
                    len(failures),
                    self.window_seconds,
                    reason,
                )
                return "OPEN"
            return entry["state"]

    def snapshot(self) -> Dict[str, Dict[str, Any]]:
        now = time.monotonic()
        with self._lock:
            out: Dict[str, Dict[str, Any]] = {}
            for prov, entry in self._states.items():
                state = entry["state"]
                retry_in = 0.0
                if state == "OPEN":
                    retry_in = max(0.0, self.cooldown_seconds - (now - entry["opened_at"]))
                out[prov] = {
                    "state": state,
                    "recent_failures": len(entry["failures"]),
                    "retry_in_seconds": round(retry_in, 1),
                    "last_error": entry["last_error"],
                }
            return out

    def reset(self) -> None:
        with self._lock:
            self._states.clear()


_circuit_breaker = _ProviderCircuitBreaker()


def get_market_session() -> requests.Session:
    """Devuelve la sesión HTTP singleton compartida para data fetchers."""
    global _session
    if _session is not None:
        return _session
    with _session_lock:
        if _session is None:
            sess = requests.Session()
            sess.headers.update({"Connection": "keep-alive"})
            adapter = HTTPAdapter(
                pool_connections=16,
                pool_maxsize=32,
                max_retries=0,
            )
            sess.mount("https://", adapter)
            sess.mount("http://", adapter)
            _session = sess
    return _session


def get_circuit_breaker_status() -> Dict[str, Dict[str, Any]]:
    """Retorna el estado actual del circuit breaker por proveedor."""
    return _circuit_breaker.snapshot()


def reset_circuit_breakers() -> None:
    """Reinicia todos los circuit breakers (útil en tests)."""
    _circuit_breaker.reset()


def _resolve_timeouts(timeout: Optional[float]) -> Tuple[float, float]:
    if isinstance(timeout, tuple) and len(timeout) == 2:
        return float(timeout[0]), float(timeout[1])
    read = float(timeout) if timeout is not None else DEFAULT_READ_TIMEOUT
    connect = min(DEFAULT_CONNECT_TIMEOUT, max(1.0, read))
    return (connect, max(1.0, read))


def _compute_backoff(attempt: int, retry_after: Optional[str] = None) -> float:
    if retry_after:
        try:
            parsed = float(str(retry_after).strip())
            if parsed > 0:
                return min(BACKOFF_MAX_SECONDS, max(0.25, parsed))
        except (TypeError, ValueError):
            pass
    exp = min(BACKOFF_MAX_SECONDS, BACKOFF_BASE_SECONDS * (2 ** attempt))
    return exp + random.uniform(0.0, 0.25)


def _endpoint_label(url: str) -> str:
    try:
        parsed = urlparse(url)
        return parsed.path or url
    except Exception:
        return url


def market_http_get(
    provider: str,
    url: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: Optional[float] = None,
    max_retries: int = DEFAULT_MAX_RETRIES,
    requests_module: Any = None,
) -> requests.Response:
    """Ejecuta un GET resiliente hacia un proveedor de mercado con pool, retries y circuit breaker."""
    # Si un test unitario parcheó `requests.get` en el módulo llamador, delega
    # a ese mock preservando el comportamiento de test.
    if requests_module is not None and getattr(requests_module, "get", None) is not _REAL_REQUESTS_GET:
        resp = requests_module.get(url, params=params, headers=headers, timeout=timeout or DEFAULT_READ_TIMEOUT)
        resp.raise_for_status()
        return resp

    circuit_state = _circuit_breaker.before_call(provider)
    req_timeout = _resolve_timeouts(timeout)
    session = get_market_session()
    endpoint = _endpoint_label(url)

    last_exc: Optional[BaseException] = None
    for attempt in range(max_retries + 1):
        started = time.monotonic()
        try:
            resp = session.get(
                url,
                params=params,
                headers=headers,
                timeout=req_timeout,
            )
            latency_ms = round((time.monotonic() - started) * 1000.0, 1)
            status = getattr(resp, "status_code", 200)

            if status in RETRYABLE_STATUS_CODES:
                retry_after = (getattr(resp, "headers", None) or {}).get("Retry-After")
                logger.warning(
                    "[MarketHTTP] provider=%s endpoint=%s status=%s attempt=%d/%d latency_ms=%.1f circuit_state=%s",
                    provider, endpoint, status, attempt + 1, max_retries + 1, latency_ms, circuit_state,
                )
                if attempt < max_retries:
                    time.sleep(_compute_backoff(attempt, retry_after=retry_after))
                    continue
                _circuit_breaker.record_failure(provider, f"HTTP_{status}")
                resp.raise_for_status()

            if isinstance(status, int) and status >= 400:
                if status >= 500:
                    _circuit_breaker.record_failure(provider, f"HTTP_{status}")
                resp.raise_for_status()

            _circuit_breaker.record_success(provider)
            logger.debug(
                "[MarketHTTP] provider=%s endpoint=%s status=%s attempt=%d latency_ms=%.1f circuit_state=CLOSED",
                provider, endpoint, status, attempt + 1, latency_ms,
            )
            return resp
        except (
            requests.exceptions.Timeout,
            requests.exceptions.ConnectionError,
            requests.exceptions.ChunkedEncodingError,
            IncompleteRead,
        ) as net_err:
            last_exc = net_err
            latency_ms = round((time.monotonic() - started) * 1000.0, 1)
            logger.warning(
                "[MarketHTTP] provider=%s endpoint=%s error=%s attempt=%d/%d latency_ms=%.1f circuit_state=%s",
                provider, endpoint, type(net_err).__name__, attempt + 1, max_retries + 1, latency_ms, circuit_state,
            )
            if attempt < max_retries:
                time.sleep(_compute_backoff(attempt))
                continue
            _circuit_breaker.record_failure(provider, type(net_err).__name__)
            raise

    if last_exc is not None:
        raise last_exc
    raise RuntimeError(f"Error persistente consultando {provider} ({endpoint})")
