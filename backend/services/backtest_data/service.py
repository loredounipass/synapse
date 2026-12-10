"""Servicio orquestador de datos históricos de backtesting (1 día hasta 365 días).

Integra la misma arquitectura Redis/Feeder que el resto del sistema sin alterar
ninguna lógica ni clave del feed en tiempo real:
  - Normaliza símbolo, mercado (`crypto` / `crypto_perp`) y proveedor (`binance` / `coinbase` / `kraken`).
  - Lee primero de Redis (`ta:bt:*`).
  - Si Redis está activo y falta el dataset, publica `backtest_seed` al `feeder`.
  - Si ningún feeder reclama el job en el margen de espera configurado (o en modo `memory`),
    descarga directamente con deduplicación in-flight y caché local acotada.
"""

import logging
import os
import threading
import time
from typing import Any, Callable, Dict, Optional, Tuple

from common.backtest_store import (
    make_backtest_dataset_id,
    publish_backtest_seed,
    read_backtest_dataset,
    read_backtest_job_status,
    write_backtest_dataset,
    write_backtest_job_status,
)
from common.cache import CRYPTO_PERP_SYMBOLS, CRYPTO_SYMBOLS
from common.market_store import is_feeder_role, read_payload, redis_active
from services.backtest_data.dataset_builder import (
    build_backtest_dataset,
    summarize_backtest_dataset,
)
from services.backtest_data.fetchers import (
    DEFAULT_BACKTEST_DAYS,
    MAX_BACKTEST_DAYS,
    fetch_historical_candles_range,
)
from services.data_fetchers.price_utils import interval_seconds

logger = logging.getLogger(__name__)

SUPPORTED_BACKTEST_INTERVALS = ("1m", "5m", "15m", "30m", "1h", "4h", "6h", "1d")
BACKTEST_SEED_WAIT_SECONDS = float(os.getenv("BACKTEST_SEED_WAIT_SECONDS", "60"))
BACKTEST_FEEDER_CLAIM_GRACE_SECONDS = float(os.getenv("BACKTEST_FEEDER_CLAIM_GRACE_SECONDS", "2.5"))
MAX_MEMORY_DATASETS = 16

_mem_lock = threading.Lock()
_mem_datasets: Dict[str, Dict[str, Any]] = {}
_in_flight_lock = threading.Lock()
_in_flight: Dict[str, Tuple[threading.Event, Dict[str, Any]]] = {}


def normalize_backtest_request(
    symbol: str,
    interval: str = "15m",
    market: str = "crypto",
    provider: str = "coinbase",
    days: int = DEFAULT_BACKTEST_DAYS,
) -> Tuple[str, str, str, str, int]:
    """Valida y normaliza (symbol, interval, market, provider, days) para backtesting crypto."""
    raw_sym = str(symbol or "").upper().strip().replace(" ", "")
    if "/" in raw_sym:
        raw_sym = raw_sym.replace("/", "")

    m = str(market or "crypto").lower().strip()
    if raw_sym.endswith("-PERP") or raw_sym.startswith("PF_") or m == "crypto_perp":
        m = "crypto_perp"
        if raw_sym.startswith("PF_") and raw_sym.endswith("USD"):
            base = raw_sym[3:-3]
            raw_sym = f"{'BTC' if base == 'XBT' else base}-PERP"
        elif not raw_sym.endswith("-PERP"):
            base = raw_sym[:-4] if raw_sym.endswith("USDT") else (raw_sym[:-3] if raw_sym.endswith("USD") else raw_sym)
            raw_sym = f"{base}-PERP"
        prov = "kraken"
        allowed = CRYPTO_PERP_SYMBOLS
    elif m == "crypto":
        if raw_sym.endswith("USD") and not raw_sym.endswith("USDT"):
            raw_sym = raw_sym[:-3] + "USDT"
        elif not raw_sym.endswith("USDT") and f"{raw_sym}USDT" in CRYPTO_SYMBOLS:
            raw_sym = f"{raw_sym}USDT"
        prov = str(provider or "coinbase").lower().strip()
        if prov not in ("binance", "coinbase", "kraken"):
            raise ValueError(f"Proveedor no soportado para backtesting crypto: {provider}")
        allowed = CRYPTO_SYMBOLS
    else:
        raise ValueError(
            "El endpoint de backtesting histórico soporta mercados 'crypto' (Spot) y 'crypto_perp' (Kraken Futures)."
        )

    if raw_sym not in allowed:
        raise ValueError(f"Símbolo no soportado para mercado {m}: {raw_sym}")

    iv = str(interval or "15m").strip()
    if iv not in SUPPORTED_BACKTEST_INTERVALS:
        raise ValueError(f"Timeframe no soportado: {interval}. Usa: {', '.join(SUPPORTED_BACKTEST_INTERVALS)}")

    try:
        days_int = int(days)
    except (TypeError, ValueError):
        days_int = DEFAULT_BACKTEST_DAYS
    days_int = min(MAX_BACKTEST_DAYS, max(1, days_int))

    return raw_sym, iv, m, prov, days_int


def _store_memory_dataset(dataset_id: str, dataset: Dict[str, Any]) -> None:
    with _mem_lock:
        _mem_datasets.pop(dataset_id, None)
        _mem_datasets[dataset_id] = {"data": dataset, "ts": time.time()}
        while len(_mem_datasets) > MAX_MEMORY_DATASETS:
            oldest_key = next(iter(_mem_datasets))
            _mem_datasets.pop(oldest_key, None)


def _read_memory_dataset(dataset_id: str) -> Optional[Dict[str, Any]]:
    with _mem_lock:
        entry = _mem_datasets.get(dataset_id)
        return entry.get("data") if isinstance(entry, dict) else None


def _is_dataset_fresh(dataset: Dict[str, Any], interval: str) -> bool:
    series = dataset.get("series") or {}
    times = series.get("timestamp") or []
    if not times:
        return False
    iv_sec = max(60, interval_seconds(interval))
    age = time.time() - int(times[-1])
    # Fresco si la última vela está dentro de 2 intervalos desde ahora
    return age <= iv_sec * 2


def _extract_existing_candles(dataset: Optional[Dict[str, Any]]) -> Optional[list]:
    if not isinstance(dataset, dict):
        return None
    series = dataset.get("series") or {}
    times = series.get("timestamp") or []
    opens = series.get("open") or []
    highs = series.get("high") or []
    lows = series.get("low") or []
    closes = series.get("close") or []
    vols = series.get("volume") or []
    qvols = series.get("quote_volume") or []
    buys = series.get("order_flow_buy_vol") or []
    sells = series.get("order_flow_sell_vol") or []
    of_src = (dataset.get("meta") or {}).get("order_flow_source")
    n = len(times)
    if not n or len(closes) != n:
        return None
    out = []
    for i in range(n):
        row = {
            "timestamp": int(times[i]),
            "open": float(opens[i]),
            "high": float(highs[i]),
            "low": float(lows[i]),
            "close": float(closes[i]),
            "volume": float(vols[i]),
            "quote_volume": float(qvols[i]) if i < len(qvols) else float(vols[i]) * float(closes[i]),
        }
        if of_src == "exchange_taker_buy" and i < len(buys) and i < len(sells):
            row["taker_buy_vol"] = float(buys[i])
            row["taker_sell_vol"] = float(sells[i])
        out.append(row)
    return out


def compute_and_store_backtest_dataset(
    *,
    symbol: str,
    interval: str,
    market: str,
    provider: str,
    days: int,
    dataset_id: str,
    live_fetch_fn: Optional[Callable] = None,
    existing_dataset: Optional[Dict[str, Any]] = None,
    write_redis: bool = False,
) -> Dict[str, Any]:
    """Ejecuta descarga paginada + indicadores + fusión viva y almacena el dataset."""
    existing_candles = _extract_existing_candles(existing_dataset)
    raw_res = fetch_historical_candles_range(
        symbol=symbol,
        interval=interval,
        market=market,
        provider=provider,
        days=days,
        existing_candles=existing_candles,
    )

    live_snapshot = None
    if redis_active():
        live_snapshot = read_payload(provider, symbol, interval, include_history=True)
    if live_snapshot is None and live_fetch_fn is not None:
        try:
            live_snapshot = live_fetch_fn(symbol, interval, market, provider=provider)
        except Exception as e:
            logger.debug(f"[BacktestService] Snapshot vivo no disponible para {symbol}: {e}")

    dataset = build_backtest_dataset(
        dataset_id=dataset_id,
        symbol=symbol,
        interval=interval,
        market=market,
        provider=provider,
        days_requested=days,
        raw_fetch_result=raw_res,
        live_snapshot=live_snapshot,
    )
    _store_memory_dataset(dataset_id, dataset)
    if write_redis and redis_active():
        write_backtest_dataset(dataset_id, dataset)
    return dataset


def get_backtest_dataset_by_id(dataset_id: str) -> Optional[Dict[str, Any]]:
    """Recupera un dataset ya construido por ID (memoria -> Redis)."""
    if not dataset_id or not isinstance(dataset_id, str):
        return None
    mem = _read_memory_dataset(dataset_id)
    if mem is not None:
        return mem
    if redis_active():
        stored = read_backtest_dataset(dataset_id)
        if stored is not None:
            _store_memory_dataset(dataset_id, stored)
            return stored
    return None


def get_or_fetch_backtest_dataset(
    symbol: str,
    interval: str = "15m",
    market: str = "crypto",
    provider: str = "coinbase",
    days: int = DEFAULT_BACKTEST_DAYS,
    *,
    force: bool = False,
    live_fetch_fn: Optional[Callable] = None,
) -> Dict[str, Any]:
    """Punto de entrada principal para obtener/construir un dataset de hasta 1 año."""
    sym, iv, mkt, prov, days_int = normalize_backtest_request(
        symbol, interval, market, provider, days
    )
    dataset_id = make_backtest_dataset_id(prov, sym, iv, days_int)

    # 1) Lectura rápida si está en Redis o memoria y sigue fresco
    existing = get_backtest_dataset_by_id(dataset_id)
    if existing is not None and not force and _is_dataset_fresh(existing, iv):
        return existing

    # 2) Ruta Redis + Feeder Worker (si no somos el propio feeder)
    use_redis = redis_active()
    if use_redis and not is_feeder_role():
        # Revisar primero si hay otro job del feeder ya corriendo
        published = publish_backtest_seed(prov, sym, iv, mkt, days_int, dataset_id, force=force)
        if published:
            started = time.time()
            feeder_claimed = False
            deadline = started + BACKTEST_SEED_WAIT_SECONDS
            while time.time() < deadline:
                job = read_backtest_job_status(dataset_id)
                if job:
                    st = job.get("status")
                    if st == "running":
                        feeder_claimed = True
                    elif st == "ready":
                        ready_ds = read_backtest_dataset(dataset_id)
                        if ready_ds is not None:
                            _store_memory_dataset(dataset_id, ready_ds)
                            return ready_ds
                    elif st == "error":
                        raise RuntimeError(job.get("error") or "Error construyendo dataset en feeder.")
                if not feeder_claimed and (time.time() - started) >= BACKTEST_FEEDER_CLAIM_GRACE_SECONDS:
                    # Ningún proceso feeder externo reclamó el comando; continuar con fallback directo deduplicado
                    break
                time.sleep(0.25)
            if feeder_claimed:
                raise RuntimeError(
                    f"El feeder está procesando el historial de {prov}:{sym} ({days_int}d) y excedió {BACKTEST_SEED_WAIT_SECONDS:.0f}s."
                )

    # 3) Deduplicación en vuelo dentro del proceso (feeder o fallback directo)
    with _in_flight_lock:
        if dataset_id in _in_flight:
            evt, box = _in_flight[dataset_id]
            wait_only = True
        else:
            evt = threading.Event()
            box = {}
            _in_flight[dataset_id] = (evt, box)
            wait_only = False

    if wait_only:
        evt.wait(timeout=BACKTEST_SEED_WAIT_SECONDS)
        if box.get("error"):
            raise RuntimeError(box["error"])
        if box.get("data") is not None:
            return box["data"]
        raise RuntimeError(f"Timeout esperando descarga en curso de {dataset_id}")

    try:
        if use_redis and is_feeder_role():
            write_backtest_job_status(dataset_id, "running")
        ds = compute_and_store_backtest_dataset(
            symbol=sym,
            interval=iv,
            market=mkt,
            provider=prov,
            days=days_int,
            dataset_id=dataset_id,
            live_fetch_fn=live_fetch_fn,
            existing_dataset=existing,
            write_redis=use_redis,
        )
        if use_redis and is_feeder_role():
            write_backtest_job_status(dataset_id, "ready")
        box["data"] = ds
        return ds
    except Exception as exc:
        if use_redis and is_feeder_role():
            write_backtest_job_status(dataset_id, "error", error=str(exc))
        box["error"] = str(exc)
        raise
    finally:
        with _in_flight_lock:
            _in_flight.pop(dataset_id, None)
        evt.set()


__all__ = [
    "SUPPORTED_BACKTEST_INTERVALS",
    "normalize_backtest_request",
    "compute_and_store_backtest_dataset",
    "get_backtest_dataset_by_id",
    "get_or_fetch_backtest_dataset",
    "summarize_backtest_dataset",
]
