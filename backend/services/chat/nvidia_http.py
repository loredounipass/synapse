"""Cliente HTTP compartido para la API de NVIDIA con keep-alive, retries y timeouts por chunk.

Centraliza la capa de transporte de `stream.py`, `completion.py` y
`swarm/llm_runner.py` sobre un `requests.Session` reutilizable:
  - Connection pooling / HTTP keep-alive (evita handshakes TLS en cada ronda).
  - Timeout separado de conexión (15s) y de lectura/inactividad por chunk (55s
    en streaming para primer token e inter-chunk, en lugar de 180-240s bloqueados).
  - Reintentos con backoff exponencial (+ jitter) ante 429, 5xx, Timeout,
    ConnectionError, ChunkedEncodingError e IncompleteRead.
"""

from http.client import IncompleteRead
import json
import logging
import random
import threading
import time
from typing import Any, Dict, Iterator, Optional, Tuple

import requests
from requests.adapters import HTTPAdapter

logger = logging.getLogger(__name__)

CONNECT_TIMEOUT_SECONDS = 15.0
STREAM_CHUNK_IDLE_TIMEOUT_SECONDS = 55.0
SYNC_READ_TIMEOUT_SECONDS = 90.0

MAX_RETRIES = 3
BACKOFF_BASE_SECONDS = 1.0
BACKOFF_MAX_SECONDS = 12.0
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})

_session_lock = threading.Lock()
_session: Optional[requests.Session] = None


class NvidiaHttpError(Exception):
    """Error HTTP o de transporte devuelto por la API de NVIDIA."""

    def __init__(
        self,
        message: str,
        *,
        status_code: Optional[int] = None,
        body: str = "",
        retryable: bool = False,
        cause: Optional[BaseException] = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.body = body
        self.retryable = retryable
        self.cause = cause


class NvidiaStreamInterruptedError(Exception):
    """El stream SSE se cortó después de haber emitido al menos un chunk."""

    def __init__(self, message: str, *, cause: Optional[BaseException] = None):
        super().__init__(message)
        self.cause = cause


def get_nvidia_session() -> requests.Session:
    """Devuelve el `requests.Session` compartido con pool HTTP keep-alive."""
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


def resolve_http_timeouts(
    timeout: Optional[float],
    *,
    streaming: bool,
) -> Tuple[float, float]:
    """Calcula `(connect_timeout, read_timeout)` acotado para evitar cuelgues largos."""
    raw = float(timeout) if timeout is not None else (
        STREAM_CHUNK_IDLE_TIMEOUT_SECONDS if streaming else SYNC_READ_TIMEOUT_SECONDS
    )
    connect = min(CONNECT_TIMEOUT_SECONDS, max(1.0, raw))
    if streaming:
        read = min(raw, STREAM_CHUNK_IDLE_TIMEOUT_SECONDS)
    else:
        read = min(raw, SYNC_READ_TIMEOUT_SECONDS)
    return (connect, max(1.0, read))


def _compute_backoff_delay(attempt: int, retry_after: Optional[str] = None) -> float:
    """Calcula espera exponencial con jitter respetando `Retry-After` numérico."""
    if retry_after:
        try:
            parsed = float(str(retry_after).strip())
            if parsed > 0:
                return min(BACKOFF_MAX_SECONDS, max(0.5, parsed))
        except (TypeError, ValueError):
            pass
    exp = min(BACKOFF_MAX_SECONDS, BACKOFF_BASE_SECONDS * (2 ** attempt))
    return exp + random.uniform(0.0, 0.35)


def _sleep_backoff(attempt: int, retry_after: Optional[str] = None) -> float:
    delay = _compute_backoff_delay(attempt, retry_after=retry_after)
    time.sleep(delay)
    return delay


def _non_stream_payload_to_chunks(data: Dict[str, Any]) -> Iterator[Dict[str, Any]]:
    for choice in data.get("choices", []):
        message = choice.get("message", {})
        delta: Dict[str, Any] = {
            key: message[key]
            for key in ("content", "reasoning_content")
            if message.get(key) is not None
        }
        if message.get("tool_calls"):
            delta["tool_calls"] = [
                {**tool_call, "index": index}
                for index, tool_call in enumerate(message["tool_calls"])
            ]
        yield {
            "choices": [{
                "finish_reason": choice.get("finish_reason"),
                "delta": delta,
            }],
        }


def post_chat_json(
    url: str,
    payload: Dict[str, Any],
    headers: Dict[str, str],
    *,
    timeout: Optional[float] = None,
    max_retries: int = MAX_RETRIES,
) -> Dict[str, Any]:
    """Ejecuta un POST JSON síncrono a NVIDIA con keep-alive y retry/backoff."""
    session = get_nvidia_session()
    req_timeout = resolve_http_timeouts(timeout, streaming=False)
    body_bytes = json.dumps(payload).encode("utf-8")

    last_error: Optional[NvidiaHttpError] = None
    for attempt in range(max_retries + 1):
        started = time.monotonic()
        try:
            with session.post(
                url,
                data=body_bytes,
                headers=headers,
                timeout=req_timeout,
                stream=False,
            ) as resp:
                status = resp.status_code
                latency_ms = round((time.monotonic() - started) * 1000.0, 1)
                if status in RETRYABLE_STATUS_CODES:
                    err_body = resp.text or ""
                    retry_after = resp.headers.get("Retry-After")
                    last_error = NvidiaHttpError(
                        f"NVIDIA API HTTP {status}",
                        status_code=status,
                        body=err_body,
                        retryable=True,
                    )
                    if attempt < max_retries:
                        delay = _sleep_backoff(attempt, retry_after=retry_after)
                        logger.warning(
                            "[NvidiaHTTP] mode=sync model=%s status=%s attempt=%d/%d latency_ms=%.1f retry_in=%.2fs",
                            payload.get("model"), status, attempt + 1, max_retries + 1, latency_ms, delay,
                        )
                        continue
                    raise last_error

                if status >= 400:
                    err_body = resp.text or ""
                    logger.warning(
                        "[NvidiaHTTP] mode=sync model=%s status=%s attempt=%d/%d latency_ms=%.1f",
                        payload.get("model"), status, attempt + 1, max_retries + 1, latency_ms,
                    )
                    raise NvidiaHttpError(
                        f"NVIDIA API HTTP {status}",
                        status_code=status,
                        body=err_body,
                        retryable=False,
                    )

                logger.debug(
                    "[NvidiaHTTP] mode=sync model=%s status=%s attempt=%d/%d latency_ms=%.1f",
                    payload.get("model"), status, attempt + 1, max_retries + 1, latency_ms,
                )
                try:
                    return resp.json()
                except ValueError as json_err:
                    raise NvidiaHttpError(
                        f"Respuesta JSON inválida de NVIDIA: {json_err}",
                        status_code=status,
                        body=(resp.text or "")[:300],
                        retryable=False,
                        cause=json_err,
                    ) from json_err

        except NvidiaHttpError as http_err:
            if not http_err.retryable or attempt >= max_retries:
                raise
            last_error = http_err
        except (
            requests.exceptions.Timeout,
            requests.exceptions.ConnectionError,
            requests.exceptions.ChunkedEncodingError,
            IncompleteRead,
        ) as net_err:
            last_error = NvidiaHttpError(
                f"Error de red hacia NVIDIA: {net_err}",
                retryable=True,
                cause=net_err,
            )
            if attempt < max_retries:
                delay = _sleep_backoff(attempt)
                logger.warning(
                    "[NvidiaHTTP] %s en attempt %d/%d; reintentando en %.2fs",
                    type(net_err).__name__, attempt + 1, max_retries + 1, delay,
                )
                continue
            raise last_error from net_err

    if last_error is not None:
        raise last_error
    raise NvidiaHttpError("No se pudo completar la petición a NVIDIA.")


def iter_nvidia_sse_chunks(
    url: str,
    payload: Dict[str, Any],
    headers: Dict[str, str],
    *,
    timeout: Optional[float] = None,
    streaming: bool = True,
    max_retries: int = MAX_RETRIES,
) -> Iterator[Dict[str, Any]]:
    """Itera chunks JSON de NVIDIA SSE con keep-alive, retry inicial y timeout por chunk."""
    if not streaming:
        data = post_chat_json(
            url, payload, headers, timeout=timeout, max_retries=max_retries
        )
        yield from _non_stream_payload_to_chunks(data)
        return

    session = get_nvidia_session()
    req_timeout = resolve_http_timeouts(timeout, streaming=True)
    body_bytes = json.dumps(payload).encode("utf-8")

    for attempt in range(max_retries + 1):
        received_any_chunk = False
        started = time.monotonic()
        try:
            with session.post(
                url,
                data=body_bytes,
                headers=headers,
                timeout=req_timeout,
                stream=True,
            ) as resp:
                status = resp.status_code
                latency_ms = round((time.monotonic() - started) * 1000.0, 1)
                if status in RETRYABLE_STATUS_CODES:
                    err_body = (resp.text or "")[:500]
                    retry_after = resp.headers.get("Retry-After")
                    if attempt < max_retries:
                        delay = _sleep_backoff(attempt, retry_after=retry_after)
                        logger.warning(
                            "[NvidiaHTTP] mode=stream model=%s status=%s attempt=%d/%d latency_ms=%.1f retry_in=%.2fs",
                            payload.get("model"), status, attempt + 1, max_retries + 1, latency_ms, delay,
                        )
                        continue
                    raise NvidiaHttpError(
                        f"NVIDIA API HTTP {status}: {err_body}",
                        status_code=status,
                        body=err_body,
                        retryable=True,
                    )

                if status >= 400:
                    err_body = (resp.text or "")[:500]
                    raise NvidiaHttpError(
                        f"NVIDIA API HTTP {status}: {err_body}",
                        status_code=status,
                        body=err_body,
                        retryable=False,
                    )

                for raw_line in resp.iter_lines(decode_unicode=False):
                    if not raw_line:
                        continue
                    line = (
                        raw_line.decode("utf-8", errors="replace").strip()
                        if isinstance(raw_line, (bytes, bytearray))
                        else str(raw_line).strip()
                    )
                    if not line or line == "data: [DONE]":
                        continue
                    if not line.startswith("data: "):
                        continue
                    try:
                        parsed = json.loads(line[6:])
                    except ValueError:
                        continue
                    received_any_chunk = True
                    yield parsed
                return

        except NvidiaHttpError:
            raise
        except (
            requests.exceptions.Timeout,
            requests.exceptions.ConnectionError,
            requests.exceptions.ChunkedEncodingError,
            IncompleteRead,
        ) as net_err:
            if received_any_chunk:
                raise NvidiaStreamInterruptedError(
                    f"Stream SSE interrumpido tras recibir datos: {net_err}",
                    cause=net_err,
                ) from net_err
            if attempt < max_retries:
                delay = _sleep_backoff(attempt)
                logger.warning(
                    "[NvidiaHTTP] %s antes del primer token (%d/%d); reintentando en %.2fs",
                    type(net_err).__name__, attempt + 1, max_retries + 1, delay,
                )
                continue
            raise NvidiaHttpError(
                f"No se pudo establecer stream con NVIDIA: {net_err}",
                retryable=True,
                cause=net_err,
            ) from net_err
