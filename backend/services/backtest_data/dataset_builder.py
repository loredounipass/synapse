"""Constructor vectorizado de datasets históricos (hasta 1 año) para backtesting.

Combina velas históricas paginadas con la vela actual en vivo (cuando está
disponible en el snapshot) y calcula las series técnicas estándar de Synapse
(RSI, MACD, ADX/+DI/-DI, Squeeze Momentum, ATR Wilder 14, EMAs 9/20/50/100/200,
Bollinger, Volume MA20 y Order Flow Delta real o proxy transparente).
"""

from datetime import datetime, timezone
import logging
from typing import Any, Dict, List, Optional

from services.indicators import (
    compute_adx_series,
    compute_atr_series,
    compute_bollinger_series,
    compute_cci_series,
    compute_ema_series,
    compute_macd_series,
    compute_mfi_series,
    compute_rsi_series,
    compute_sma,
    compute_squeeze_momentum_series,
    compute_stoch_series,
    compute_stoch_rsi_series,
)

logger = logging.getLogger(__name__)


def _merge_live_candle(
    candles: List[Dict[str, Any]],
    live_snapshot: Optional[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Fusiona o añade la vela más reciente del snapshot en vivo al final de la serie."""
    if not isinstance(live_snapshot, dict):
        return candles
    hist = live_snapshot.get("history")
    if not isinstance(hist, dict):
        return candles
    times = hist.get("times") or []
    closes = hist.get("closes") or []
    opens = hist.get("opens") or []
    highs = hist.get("highs") or []
    lows = hist.get("lows") or []
    vols_base = hist.get("volumesBase") or []
    vols_quote = hist.get("volumes") or []
    n = len(closes)
    if not times or len(times) != n:
        return candles

    by_ts = {int(c["timestamp"]): dict(c) for c in candles}
    # Tomar hasta las últimas 3 velas vivas para cubrir la vela en formación
    start_idx = max(0, n - 3)
    for idx in range(start_idx, n):
        ts_val = int(times[idx])
        if ts_val > 1e12:
            ts_val //= 1000
        close_f = float(closes[idx])
        open_f = float(opens[idx]) if idx < len(opens) else close_f
        high_f = float(highs[idx]) if idx < len(highs) else max(open_f, close_f)
        low_f = float(lows[idx]) if idx < len(lows) else min(open_f, close_f)
        vol_base_f = float(vols_base[idx]) if idx < len(vols_base) else (
            float(vols_quote[idx]) / close_f if idx < len(vols_quote) and close_f > 0 else 0.0
        )
        vol_quote_f = float(vols_quote[idx]) if idx < len(vols_quote) else vol_base_f * close_f
        existing = by_ts.get(ts_val) or {}
        by_ts[ts_val] = {
            **existing,
            "timestamp": ts_val,
            "open": open_f,
            "high": high_f,
            "low": low_f,
            "close": close_f,
            "volume": vol_base_f,
            "quote_volume": vol_quote_f,
        }
    return [by_ts[t] for t in sorted(by_ts)]


def _compute_historical_order_flow(
    candles: List[Dict[str, Any]],
    order_flow_mode: str,
) -> tuple[List[float], List[float], List[float]]:
    """Calcula delta, buy_vol y sell_vol por vela (taker real o proxy direccional)."""
    buy_vols: List[float] = []
    sell_vols: List[float] = []
    deltas: List[float] = []

    if order_flow_mode == "exchange_taker_buy":
        for c in candles:
            vol = float(c.get("volume", 0.0))
            if "taker_buy_vol" in c and c["taker_buy_vol"] is not None:
                tb = float(c["taker_buy_vol"])
                ts = max(0.0, vol - tb)
            else:
                # Respaldo puntual si una vela viva fusionada no trajo taker_buy_vol
                o = float(c.get("open", 0.0))
                h = float(c.get("high", o))
                l = float(c.get("low", o))
                cl = float(c.get("close", o))
                span = h - l
                ratio = max(-1.0, min(1.0, (cl - o) / span)) if span > 0 else (1.0 if cl >= o else -1.0)
                tb = vol * (0.5 + 0.5 * ratio)
                ts = max(0.0, vol - tb)
            buy_vols.append(round(tb, 6))
            sell_vols.append(round(ts, 6))
            deltas.append(round(tb - ts, 6))
        return buy_vols, sell_vols, deltas

    for c in candles:
        vol = float(c.get("volume", 0.0))
        o = float(c.get("open", 0.0))
        h = float(c.get("high", o))
        l = float(c.get("low", o))
        cl = float(c.get("close", o))
        span = h - l
        if span > 0:
            ratio = max(-1.0, min(1.0, (cl - o) / span))
        elif cl > o:
            ratio = 1.0
        elif cl < o:
            ratio = -1.0
        else:
            ratio = 0.0
        tb = vol * (0.5 + 0.5 * ratio)
        ts = max(0.0, vol - tb)
        buy_vols.append(round(tb, 6))
        sell_vols.append(round(ts, 6))
        deltas.append(round(tb - ts, 6))

    return buy_vols, sell_vols, deltas


def build_backtest_dataset(
    *,
    dataset_id: str,
    symbol: str,
    interval: str,
    market: str,
    provider: str,
    days_requested: int,
    raw_fetch_result: Dict[str, Any],
    live_snapshot: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Enriquece velas crudas + vela viva con todos los indicadores de backtesting."""
    raw_candles = raw_fetch_result.get("candles") or []
    candles = _merge_live_candle(raw_candles, live_snapshot)
    if not candles:
        raise ValueError(f"Sin velas históricas disponibles para {provider}:{symbol} {interval}")

    timestamps = [int(c["timestamp"]) for c in candles]
    opens = [float(c["open"]) for c in candles]
    highs = [float(c["high"]) for c in candles]
    lows = [float(c["low"]) for c in candles]
    closes = [float(c["close"]) for c in candles]
    volumes = [float(c["volume"]) for c in candles]
    quote_volumes = [float(c.get("quote_volume", v * cl)) for c, v, cl in zip(candles, volumes, closes)]

    rsi = compute_rsi_series(closes, period=14)
    stoch_k, stoch_d = compute_stoch_series(highs, lows, closes)
    rsi_stoch, rsi_stoch_d = compute_stoch_rsi_series(rsi)
    cci = compute_cci_series(highs, lows, closes)
    mfi = compute_mfi_series(highs, lows, closes, volumes)
    macd_line, macd_signal = compute_macd_series(closes, fast=12, slow=26, signal=9)
    macd_hist = [
        (a - b) if (a is not None and b is not None) else None
        for a, b in zip(macd_line, macd_signal)
    ]
    adx, plus_di, minus_di = compute_adx_series(highs, lows, closes)
    squeeze_momentum, squeeze_state = compute_squeeze_momentum_series(highs, lows, closes)
    atr = compute_atr_series(highs, lows, closes, 14)
    ema9 = compute_ema_series(closes, 9)
    ema20 = compute_ema_series(closes, 20)
    ema50 = compute_ema_series(closes, 50)
    ema100 = compute_ema_series(closes, 100)
    ema200 = compute_ema_series(closes, 200)
    bb_upper, bb_middle, bb_lower = compute_bollinger_series(closes, period=20)
    volume_ma20 = compute_sma(volumes, 20)
    volume_ratio = [
        round(v / ma, 4) if (ma is not None and ma > 0) else None
        for v, ma in zip(volumes, volume_ma20)
    ]

    of_mode = raw_fetch_result.get("order_flow_mode") or "candle_proxy"
    of_buy, of_sell, of_delta = _compute_historical_order_flow(candles, of_mode)

    series = {
        "timestamp": timestamps,
        "open": opens,
        "high": highs,
        "low": lows,
        "close": closes,
        "volume": volumes,
        "quote_volume": quote_volumes,
        "rsi": rsi,
        "stoch_k": stoch_k,
        "stoch_d": stoch_d,
        "rsi_stoch": rsi_stoch,
        "rsi_stoch_d": rsi_stoch_d,
        "cci": cci,
        "mfi": mfi,
        "macd": macd_line,
        "macd_signal": macd_signal,
        "macd_hist": macd_hist,
        "adx": adx,
        "plus_di": plus_di,
        "minus_di": minus_di,
        "squeeze_momentum": squeeze_momentum,
        "squeeze_state": squeeze_state,
        "atr": atr,
        "ema9": ema9,
        "ema20": ema20,
        "ema50": ema50,
        "ema100": ema100,
        "ema200": ema200,
        "bb_upper": bb_upper,
        "bb_middle": bb_middle,
        "bb_lower": bb_lower,
        "volume_ma20": volume_ma20,
        "volume_ratio": volume_ratio,
        "order_flow_buy_vol": of_buy,
        "order_flow_sell_vol": of_sell,
        "order_flow_delta": of_delta,
    }

    start_sec = timestamps[0]
    end_sec = timestamps[-1]
    days_covered = round((end_sec - start_sec) / 86400.0, 2) if len(timestamps) >= 2 else 0.0

    # Conservar la fila cruda base de los últimos timestamps por si toca refresco delta incremental
    raw_tail = candles[-4:] if len(candles) >= 4 else candles

    meta = {
        "dataset_id": dataset_id,
        "symbol": symbol,
        "interval": interval,
        "market": market,
        "provider": provider,
        "days_requested": int(days_requested),
        "days_covered": days_covered,
        "candles_count": len(timestamps),
        "start_utc": datetime.fromtimestamp(start_sec, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "end_utc": datetime.fromtimestamp(end_sec, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "last_price": closes[-1],
        "order_flow_source": of_mode,
        "is_partial_coverage": bool(raw_fetch_result.get("is_partial_coverage", False)),
        "coverage_note": raw_fetch_result.get("coverage_note"),
        "columns": list(series.keys()),
        "live_snapshot_merged": bool(isinstance(live_snapshot, dict) and live_snapshot.get("precio") is not None),
    }

    return {
        "meta": meta,
        "series": series,
        "raw_candles_tail": raw_tail,
    }


def summarize_backtest_dataset(dataset: Dict[str, Any]) -> Dict[str, Any]:
    """Devuelve resumen compacto apto para el contexto LLM (sin las miles de velas)."""
    meta = dict(dataset.get("meta") or {})
    series = dataset.get("series") or {}
    n = len(series.get("close") or [])
    sample_tail = []
    for idx in range(max(0, n - 3), n):
        sample_tail.append({
            "timestamp": series["timestamp"][idx],
            "open": series["open"][idx],
            "high": series["high"][idx],
            "low": series["low"][idx],
            "close": series["close"][idx],
            "volume": series["volume"][idx],
            "rsi": series["rsi"][idx],
            "adx": series["adx"][idx],
            "macd_hist": series["macd_hist"][idx],
            "squeeze_state": series["squeeze_state"][idx],
            "order_flow_delta": series["order_flow_delta"][idx],
        })
    return {
        "success": True,
        **meta,
        "latest_candles_sample": sample_tail,
    }
