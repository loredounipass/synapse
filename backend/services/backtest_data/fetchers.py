"""Paginadores históricos de hasta 1 año (365 días) para backtesting.

Soporta todos los proveedores crypto y contratos perpetuos del sistema:
- Binance Spot (`data-api.binance.vision`): hasta 365 días con `taker_buy_base_asset_volume` real.
- Coinbase Exchange (`api.exchange.coinbase.com`): hasta 365 días con throttle seguro y resampleo.
- Kraken Futures (`futures.kraken.com`): hasta 365 días para todos los `-PERP`.
- Kraken Spot (`api.kraken.com/0/public/OHLC`): entrega el máximo nativo de 721 velas
  declarando explícitamente cobertura parcial cuando el rango excede el límite del API.
"""

from http.client import IncompleteRead
import logging
import time
from typing import Any, Dict, List, Optional

import requests

from services.data_fetchers.http_client import market_http_get

from services.data_fetchers.coinbase_client import (
    COINBASE_BASE,
    COINBASE_HEADERS,
    COINBASE_PAGE,
    coinbase_product_id,
)
from services.data_fetchers.coinbase_klines import _resample, _resolve_granularity
from services.data_fetchers.kraken import KRAKEN_BASE, KRAKEN_INTERVALS, kraken_pair
from services.data_fetchers.kraken_futures import (
    INTERVAL_MINUTES,
    KRAKEN_FUTURES_CHARTS_BASE,
    KRAKEN_FUTURES_INTERVALS,
    to_kraken_futures_symbol,
)
from services.data_fetchers.price_utils import interval_seconds

logger = logging.getLogger(__name__)

MAX_BACKTEST_DAYS = 365
DEFAULT_BACKTEST_DAYS = 90
BINANCE_KLINES_URL = "https://data-api.binance.vision/api/v3/klines"


def _request_with_retry(
    session: requests.Session,
    url: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 12.0,
    attempts: int = 3,
) -> requests.Response:
    connect_t = min(5.0, max(1.0, float(timeout)))
    req_timeout = (connect_t, float(timeout))
    last_exc: Optional[BaseException] = None
    for idx in range(attempts):
        try:
            resp = session.get(url, params=params, headers=headers, timeout=req_timeout)
        except (
            requests.exceptions.Timeout,
            requests.exceptions.ConnectionError,
            requests.exceptions.ChunkedEncodingError,
            IncompleteRead,
        ) as net_err:
            last_exc = net_err
            if idx < attempts - 1:
                time.sleep(0.5 * (idx + 1))
                continue
            raise
        if resp.status_code == 429 and idx < attempts - 1:
            retry_after = float(resp.headers.get("Retry-After") or (1.0 * (idx + 1)))
            time.sleep(min(5.0, retry_after))
            continue
        if resp.status_code >= 500 and idx < attempts - 1:
            time.sleep(0.5 * (idx + 1))
            continue
        resp.raise_for_status()
        return resp
    if last_exc is not None:
        raise last_exc
    raise RuntimeError(f"Error HTTP persistente consultando {url}")


def _binance_backtest_candles(
    symbol: str,
    interval: str,
    start_sec: int,
    end_sec: int,
    existing_candles: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    iv_sec = max(60, interval_seconds(interval))
    iv_ms = iv_sec * 1000
    cursor_ms = int(start_sec) * 1000
    end_ms = int(end_sec) * 1000

    by_ts: Dict[int, Dict[str, Any]] = {}
    for row in existing_candles or []:
        by_ts[int(row["timestamp"])] = row

    session = requests.Session()
    pages = 0
    max_pages = int((end_sec - start_sec) / (iv_sec * 950)) + 6
    try:
        while cursor_ms <= end_ms and pages < max(10, max_pages):
            pages += 1
            resp = _request_with_retry(
                session,
                BINANCE_KLINES_URL,
                params={
                    "symbol": symbol,
                    "interval": interval,
                    "startTime": cursor_ms,
                    "endTime": end_ms,
                    "limit": 1000,
                },
                timeout=12.0,
            )
            batch = resp.json()
            if not isinstance(batch, list) or not batch:
                break
            last_ms = None
            for k in batch:
                ts_ms = int(k[0])
                ts_sec = ts_ms // 1000
                vol_base = float(k[5])
                quote_vol = float(k[7])
                taker_buy_base = float(k[9]) if len(k) > 9 else 0.0
                taker_sell_base = max(0.0, vol_base - taker_buy_base)
                by_ts[ts_sec] = {
                    "timestamp": ts_sec,
                    "open": float(k[1]),
                    "high": float(k[2]),
                    "low": float(k[3]),
                    "close": float(k[4]),
                    "volume": vol_base,
                    "quote_volume": quote_vol,
                    "taker_buy_vol": taker_buy_base,
                    "taker_sell_vol": taker_sell_base,
                }
                last_ms = ts_ms
            if len(batch) < 1000 or last_ms is None or last_ms < cursor_ms:
                break
            next_cursor = last_ms + iv_ms
            if next_cursor <= cursor_ms:
                break
            cursor_ms = next_cursor
    finally:
        session.close()

    candles = [by_ts[t] for t in sorted(by_ts)]
    return {
        "candles": candles,
        "order_flow_mode": "exchange_taker_buy",
        "is_partial_coverage": False,
        "coverage_note": None,
        "pages_fetched": pages,
    }


def _coinbase_backtest_candles(
    symbol: str,
    interval: str,
    start_sec: int,
    end_sec: int,
    existing_candles: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    product = coinbase_product_id(symbol)
    base_gran, factor, _ = _resolve_granularity(interval)
    span_per_page = COINBASE_PAGE * base_gran

    by_ts_raw: Dict[int, List[Any]] = {}
    session = requests.Session()
    cursor_end = int(end_sec)
    pages = 0
    max_pages = int((end_sec - start_sec) / max(1, span_per_page)) + 6

    try:
        while cursor_end > start_sec and pages < max(10, max_pages):
            pages += 1
            page_start = max(int(start_sec), cursor_end - span_per_page)
            resp = _request_with_retry(
                session,
                f"{COINBASE_BASE}/products/{product}/candles",
                params={"granularity": base_gran, "start": page_start, "end": cursor_end},
                headers=COINBASE_HEADERS,
                timeout=15.0,
            )
            rows = resp.json()
            if not isinstance(rows, list) or not rows:
                break
            oldest = None
            for row in rows:
                ts_sec = int(row[0])
                by_ts_raw[ts_sec] = row
                if oldest is None or ts_sec < oldest:
                    oldest = ts_sec
            if oldest is None or oldest >= cursor_end:
                break
            cursor_end = oldest
            # Throttle suave para respetar límite público de Coinbase (~10 req/s)
            if pages % 8 == 0:
                time.sleep(0.15)
    finally:
        session.close()

    raw_sorted = [by_ts_raw[t] for t in sorted(by_ts_raw)]
    resampled = _resample(raw_sorted, base_gran, factor) if raw_sorted else []

    by_ts: Dict[int, Dict[str, Any]] = {}
    for row in existing_candles or []:
        by_ts[int(row["timestamp"])] = row

    for ts, low, high, open_, close, vol in resampled:
        ts_sec = int(ts)
        c_f = float(close)
        v_f = float(vol)
        by_ts[ts_sec] = {
            "timestamp": ts_sec,
            "open": float(open_),
            "high": float(high),
            "low": float(low),
            "close": c_f,
            "volume": v_f,
            "quote_volume": v_f * c_f,
        }

    candles = [by_ts[t] for t in sorted(by_ts)]
    return {
        "candles": candles,
        "order_flow_mode": "candle_proxy",
        "is_partial_coverage": False,
        "coverage_note": None,
        "pages_fetched": pages,
    }


def _kraken_futures_backtest_candles(
    symbol: str,
    interval: str,
    start_sec: int,
    end_sec: int,
    existing_candles: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    instrument_id = to_kraken_futures_symbol(symbol)
    res = KRAKEN_FUTURES_INTERVALS.get(interval, "15m")
    iv_sec = max(60, INTERVAL_MINUTES.get(interval, 15) * 60)

    by_ts: Dict[int, Dict[str, Any]] = {}
    for row in existing_candles or []:
        by_ts[int(row["timestamp"])] = row

    session = requests.Session()
    cursor_sec = int(start_sec)
    pages = 0
    max_pages = int((end_sec - start_sec) / (iv_sec * 1800)) + 6

    try:
        while cursor_sec <= end_sec and pages < max(10, max_pages):
            pages += 1
            resp = _request_with_retry(
                session,
                f"{KRAKEN_FUTURES_CHARTS_BASE}/{instrument_id}/{res}",
                params={"from": cursor_sec, "to": int(end_sec)},
                timeout=12.0,
            )
            data = resp.json()
            batch = data.get("candles") or []
            if not batch:
                break
            batch.sort(key=lambda c: int(c.get("time", 0)))
            last_sec = None
            for c in batch:
                ts_sec = int(c["time"]) // 1000
                cl_f = float(c.get("close", 0.0))
                vol_f = float(c.get("volume", 0.0))
                by_ts[ts_sec] = {
                    "timestamp": ts_sec,
                    "open": float(c.get("open", 0.0)),
                    "high": float(c.get("high", 0.0)),
                    "low": float(c.get("low", 0.0)),
                    "close": cl_f,
                    "volume": vol_f,
                    "quote_volume": vol_f * cl_f,
                }
                last_sec = ts_sec
            if not data.get("more_candles") or last_sec is None or last_sec <= cursor_sec:
                break
            cursor_sec = last_sec + iv_sec
    finally:
        session.close()

    candles = [by_ts[t] for t in sorted(by_ts)]
    return {
        "candles": candles,
        "order_flow_mode": "candle_proxy",
        "is_partial_coverage": False,
        "coverage_note": None,
        "pages_fetched": pages,
    }


def _kraken_spot_backtest_candles(
    symbol: str,
    interval: str,
    start_sec: int,
    end_sec: int,
    existing_candles: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Kraken Spot /OHLC devuelve hasta 721 velas recientes nativas del timeframe."""
    pair = kraken_pair(symbol)
    iv_mins = KRAKEN_INTERVALS.get(interval, 15)

    resp = market_http_get(
        "kraken",
        f"{KRAKEN_BASE}/OHLC",
        params={"pair": pair, "interval": iv_mins, "since": int(start_sec)},
        timeout=12.0,
        requests_module=requests,
    )
    data = resp.json()
    errors = data.get("error") or []
    if errors:
        raise ValueError(f"Kraken OHLC error para {symbol}: {errors}")

    result = data.get("result") or {}
    pair_keys = [k for k in result.keys() if k != "last"]
    raw_candles = result[pair_keys[0]] if pair_keys else []

    by_ts: Dict[int, Dict[str, Any]] = {}
    for row in existing_candles or []:
        by_ts[int(row["timestamp"])] = row

    for c in raw_candles:
        ts_sec = int(c[0])
        cl_f = float(c[4])
        vol_f = float(c[6])
        vwap_f = float(c[5]) if float(c[5] or 0) > 0 else cl_f
        by_ts[ts_sec] = {
            "timestamp": ts_sec,
            "open": float(c[1]),
            "high": float(c[2]),
            "low": float(c[3]),
            "close": cl_f,
            "volume": vol_f,
            "quote_volume": vol_f * vwap_f,
        }

    candles = [by_ts[t] for t in sorted(by_ts)]
    requested_days = max(1.0, (end_sec - start_sec) / 86400.0)
    actual_days = (
        round((candles[-1]["timestamp"] - candles[0]["timestamp"]) / 86400.0, 2)
        if len(candles) >= 2
        else 0.0
    )
    is_partial = bool(candles and candles[0]["timestamp"] > int(start_sec) + iv_mins * 60 * 10)
    note = None
    if is_partial:
        note = (
            f"Kraken Spot /0/public/OHLC entrega máximo 721 velas nativas en {interval} "
            f"(~{actual_days:.1f} días de {requested_days:.0f} días solicitados). "
            "Para 90-365 días en 15m usa Kraken Futures (-PERP), Binance o Coinbase."
        )

    return {
        "candles": candles,
        "order_flow_mode": "candle_proxy",
        "is_partial_coverage": is_partial,
        "coverage_note": note,
        "pages_fetched": 1,
    }


def fetch_historical_candles_range(
    symbol: str,
    interval: str,
    market: str,
    provider: str,
    *,
    days: int = DEFAULT_BACKTEST_DAYS,
    existing_candles: Optional[List[Dict[str, Any]]] = None,
    now_sec: Optional[int] = None,
) -> Dict[str, Any]:
    """Descarga velas históricas desde hace `days` (hasta 365) + vela actual."""
    days_clamped = min(MAX_BACKTEST_DAYS, max(1, int(days)))
    end_sec = int(now_sec if now_sec is not None else time.time())
    start_sec = end_sec - days_clamped * 86400

    # Si ya tenemos historial reciente en caché, descargar únicamente el delta faltante
    if existing_candles:
        last_ts = int(existing_candles[-1]["timestamp"])
        first_ts = int(existing_candles[0]["timestamp"])
        iv_sec = max(60, interval_seconds(interval))
        if first_ts <= start_sec + iv_sec * 4 and last_ts >= start_sec:
            start_sec = max(start_sec, last_ts - iv_sec * 2)

    if market == "crypto_perp" or provider == "kraken_futures":
        return _kraken_futures_backtest_candles(
            symbol, interval, start_sec, end_sec, existing_candles=existing_candles
        )
    if provider == "binance":
        return _binance_backtest_candles(
            symbol, interval, start_sec, end_sec, existing_candles=existing_candles
        )
    if provider == "coinbase":
        return _coinbase_backtest_candles(
            symbol, interval, start_sec, end_sec, existing_candles=existing_candles
        )
    if provider == "kraken":
        return _kraken_spot_backtest_candles(
            symbol, interval, start_sec, end_sec, existing_candles=existing_candles
        )
    raise ValueError(f"Proveedor no soportado para backtesting histórico: {provider}")
