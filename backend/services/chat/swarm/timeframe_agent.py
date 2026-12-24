"""Agente Especialista por Temporalidad (Timeframe Specialist Agent).

Auditoría cuantitativa exhaustiva sobre los 19 indicadores reales de Synapse
calibrados dinámicamente según la política configurada por el usuario:

 1. RSI (14) — Relative Strength Index
 2. Stochastic Oscillator (stochK, stochD) — Momentum estocástico clásico
 3. Stochastic RSI (rsiStoch, rsiStochD) — Sensibilidad estocástica sobre RSI
 4. MACD (macdValue, macdSignal, macdHistogram) — Convergencia/Divergencia
 5. CCI (20) — Commodity Channel Index
 6. MFI (14) — Money Flow Index ponderado por volumen
 7. ADX (14) — Fuerza de Tendencia
 8. Movimiento Direccional (+DI / -DI) — Dominancia alcista/bajista
 9. Squeeze Momentum (squeezeState, squeezeMomentum) — Compresión TTM
10. Bandas de Bollinger (bbUpper, bbMiddle, bbLower) — Volatilidad y %B
11. Medias Móviles (ema50, ema100, ema200) — Alineación estructural
12. Volumen por Vela & 24H (volCandle, volCandleBase, volumen)
13. Liquidity Bubble Map L2 (buyerPercent, bidVolume, askVolume, spread)
14. Order Flow y CVD (orderFlow: delta, deltaPercent, buyVolume, sellVolume)
15. Smart Money: Order Blocks (orderBlocks)
16. Smart Money: Fair Value Gaps (fairValueGaps)
17. Smart Money: Liquidity Swings (liquiditySwings)
18. VPVR (vpvr: poc, vah, val) — Volume Profile Visible Range
19. Pivot Points (pivot, s1-s3, r1-r3) — Soportes y resistencias dinámicas
"""

import json
import logging
from typing import Any, Callable, Dict, Optional
from services.chat.config import DEFAULT_AGENT_MODELS
from services.chat.swarm.llm_runner import run_agent_llm_step
from services.chat.swarm.protocols import TimeframeReport

logger = logging.getLogger(__name__)

# Mapeo por defecto derivado del catálogo central (sobrescribible por usuario desde el cliente)
TIMEFRAME_MODEL_ROUTING = {
    "1m": DEFAULT_AGENT_MODELS["1m"],
    "5m": DEFAULT_AGENT_MODELS["15m"],
    "15m": DEFAULT_AGENT_MODELS["15m"],
    "1h": DEFAULT_AGENT_MODELS["1h"],
    "4h": DEFAULT_AGENT_MODELS["4h"],
    "1d": DEFAULT_AGENT_MODELS["1d"],
}

# Pesos de importancia según jerarquía temporal
TIMEFRAME_WEIGHT_HIERARCHY = {
    "1d": 0.25,
    "4h": 0.20,
    "1h": 0.20,
    "15m": 0.20,
    "5m": 0.10,
    "1m": 0.05,
}


def _safe_float(val):
    """Convierte a float o devuelve None."""
    if val is None:
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


def evaluate_timeframe_indicators(
    data: Dict[str, Any],
    setup_policy: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Evalúa los indicadores cuantitativos de Synapse respetando el perfil del usuario."""
    active_map = (
        {
            item["id"]: (item.get("parameters") or {})
            for item in (setup_policy.get("active_indicators") or [])
            if isinstance(item, dict) and item.get("id")
        }
        if isinstance(setup_policy, dict) and setup_policy
        else None
    )

    def _is_on(ind_id: str) -> bool:
        return True if active_map is None else (ind_id in active_map)

    def _cfg(ind_id: str, key: str, default: Any) -> Any:
        if active_map is None or ind_id not in active_map:
            return default
        return active_map[ind_id].get(key, default)

    tf = data.get("timeframe", "?")
    price = _safe_float(data.get("precio"))

    # ═══════════════════════════════════════════════════════════════════
    # LECTURA DE TODOS LOS 19 INDICADORES REALES DE SYNAPSE
    # ═══════════════════════════════════════════════════════════════════
    ema50 = _safe_float(data.get("ema50"))
    ema100 = _safe_float(data.get("ema100"))
    ema200 = _safe_float(data.get("ema200"))

    # 6. RSI
    rsi = _safe_float(data.get("rsi"))

    # 7. Stochastic (K y D)
    stoch_k = _safe_float(data.get("stochK"))
    stoch_d = _safe_float(data.get("stochD"))
    # Stochastic RSI adicional del builder
    rsi_stoch = _safe_float(data.get("rsiStoch"))
    rsi_stoch_d = _safe_float(data.get("rsiStochD"))

    # 8. MACD (línea, señal, histograma)
    macd_line = _safe_float(data.get("macdValue") or data.get("macdLine"))
    macd_signal = _safe_float(data.get("macdSignal"))
    macd_hist = _safe_float(data.get("macdHistogram"))

    # 9. Bandas de Bollinger (upper, middle, lower)
    bb_upper = _safe_float(data.get("bbUpper"))
    bb_middle = _safe_float(data.get("bbMiddle"))
    bb_lower = _safe_float(data.get("bbLower"))

    # 10. Squeeze Momentum (estado + valor)
    squeeze_state = data.get("squeezeState")
    squeeze_momentum = _safe_float(data.get("squeezeMomentum"))

    # 11–12. ADX + Movimiento Direccional (+DI / -DI)
    adx = _safe_float(data.get("adx"))
    plus_di = _safe_float(data.get("plusDi"))
    minus_di = _safe_float(data.get("minusDi"))

    # 13. CCI
    cci = _safe_float(data.get("cci"))

    # 14. MFI
    mfi = _safe_float(data.get("mfi"))

    # 15. Presión de Volumen Real (libro de órdenes L2)
    buyer_pct = _safe_float(data.get("buyerPercent"))
    seller_pct = _safe_float(data.get("sellerPercent"))
    bid_volume = _safe_float(data.get("bidVolume"))
    ask_volume = _safe_float(data.get("askVolume"))

    # 16. Order Flow y CVD
    order_flow = data.get("orderFlow") or {}

    # 17. Smart Money: Order Blocks
    order_blocks = data.get("orderBlocks") or []

    # 18. Smart Money: Fair Value Gaps
    fair_value_gaps = data.get("fairValueGaps") or []

    # 19. Smart Money: Liquidity Swings
    liquidity_swings = data.get("liquiditySwings") or []

    # 18b. VPVR (Volume Profile Visible Range)
    vpvr = data.get("vpvr") if isinstance(data.get("vpvr"), dict) else {}

    # ── Contextuales ──
    # Pivot Points
    pivot = _safe_float(data.get("pivot"))
    s1 = _safe_float(data.get("s1"))
    s2 = _safe_float(data.get("s2"))
    s3 = _safe_float(data.get("s3"))
    r1 = _safe_float(data.get("r1"))
    r2 = _safe_float(data.get("r2"))
    r3 = _safe_float(data.get("r3"))

    # Volumen
    volumen_24h = _safe_float(data.get("volumen"))
    vol_candle = _safe_float(data.get("volCandle"))
    vol_candle_base = _safe_float(data.get("volCandleBase"))

    # Señales algorítmicas
    buy_sig = int(data.get("buySignals") or 0)
    sell_sig = int(data.get("sellSignals") or 0)
    neutral_sig = int(data.get("neutralSignals") or 0)

    # ═══════════════════════════════════════════════════════════════════
    # EVALUACIÓN CUANTITATIVA (scoring multi-criterio)
    # ═══════════════════════════════════════════════════════════════════
    score = 0.0
    notes_parts = []

    # ── 1. AUDITORÍA DE EMAS (Hasta ±5.0 puntos) ──
    ema_alignment = "MIXED"
    if _is_on("moving_averages"):
        ma_w = float(_cfg("moving_averages", "weight", 1.5)) / 1.5
        if price and ema50:
            score += (2.0 * ma_w) if price > ema50 else -(2.0 * ma_w)

        if ema50 and ema200:
            if ema50 > ema200:
                score += 2.0 * ma_w
                ema_alignment = "GOLDEN_CROSS"
            else:
                score -= 2.0 * ma_w
                ema_alignment = "DEATH_CROSS"

        if price and ema50 and ema100 and ema200:
            if price > ema50 > ema100 > ema200:
                score += 1.5 * ma_w
                ema_alignment = "FULL_BULLISH_STACK"
            elif price < ema50 < ema100 < ema200:
                score -= 1.5 * ma_w
                ema_alignment = "FULL_BEARISH_STACK"

    # ── 2. RSI (Hasta ±1.5 puntos) ──
    if _is_on("rsi") and rsi is not None:
        rsi_w = float(_cfg("rsi", "weight", 1.0))
        rsi_low = float(_cfg("rsi", "oversold", 30.0))
        rsi_high = float(_cfg("rsi", "overbought", 70.0))
        if rsi > 55.0:
            score += 1.5 * rsi_w
        elif rsi < 45.0:
            score -= 1.5 * rsi_w
        if rsi > max(rsi_high, 75.0) or rsi < min(rsi_low, 25.0):
            score *= 0.85

    # ── 3. STOCHASTIC (Hasta ±1.0 puntos) ──
    if _is_on("stoch") and stoch_k is not None and stoch_d is not None:
        st_low = float(_cfg("stoch", "oversold", 20.0))
        st_high = float(_cfg("stoch", "overbought", 80.0))
        if stoch_k > stoch_d and stoch_k < st_high:
            score += 1.0
        elif stoch_k < stoch_d and stoch_k > st_low:
            score -= 1.0

    # Stochastic RSI adicional (bonus ±0.5)
    if _is_on("stoch_rsi") and rsi_stoch is not None:
        if rsi_stoch > 60.0:
            score += 0.5
        elif rsi_stoch < 40.0:
            score -= 0.5

    # ── 4. MACD (Hasta ±1.5 puntos) ──
    if _is_on("macd") and macd_hist is not None:
        if macd_hist > 0:
            score += 1.5
        elif macd_hist < 0:
            score -= 1.5

    # Cruce MACD Line/Signal (bonus ±0.5)
    if _is_on("macd") and macd_line is not None and macd_signal is not None:
        if macd_line > macd_signal and macd_hist is not None and macd_hist > 0:
            score += 0.5
        elif macd_line < macd_signal and macd_hist is not None and macd_hist < 0:
            score -= 0.5

    # ── 5. CCI (Hasta ±0.5 puntos) ──
    if _is_on("cci") and cci is not None:
        cci_low = float(_cfg("cci", "oversold", -100.0))
        cci_high = float(_cfg("cci", "overbought", 100.0))
        if cci > cci_high:
            score += 0.5
        elif cci < cci_low:
            score -= 0.5

    # ── 6. MFI (Hasta ±0.5 puntos) ──
    if _is_on("mfi") and mfi is not None:
        if mfi > 55.0:
            score += 0.5
        elif mfi < 45.0:
            score -= 0.5

    # ── 7. BANDAS DE BOLLINGER (Hasta ±1.5 puntos) ──
    bb_position = None
    if _is_on("bollinger") and price and bb_upper and bb_lower:
        bb_range = bb_upper - bb_lower
        if bb_range > 0:
            bb_position = (price - bb_lower) / bb_range
            if bb_position > 0.8:
                score -= 0.5
                notes_parts.append(f"Precio en %B={bb_position:.2f} (cerca upper BB)")
            elif bb_position < 0.2:
                score += 0.5
                notes_parts.append(f"Precio en %B={bb_position:.2f} (cerca lower BB)")

    if _is_on("bollinger") and price and bb_middle:
        if price > bb_middle:
            score += 0.5
        else:
            score -= 0.5

    # ── 8. SQUEEZE MOMENTUM (Hasta ±1.5 puntos) ──
    is_squeezing = False
    if _is_on("squeeze_momentum") and squeeze_state in ("on", "coiled", "compressed"):
        is_squeezing = True
        notes_parts.append(f"Compresión Squeeze activa en {tf}")
        if squeeze_momentum is not None:
            if squeeze_momentum > 0:
                score += 1.5
                notes_parts.append("Momento squeeze alcista (+)")
            elif squeeze_momentum < 0:
                score -= 1.5
                notes_parts.append("Momento squeeze bajista (-)")

    # ── 9. FUERZA DE TENDENCIA ADX / +DI / -DI (Hasta ±3.0 puntos) ──
    is_trending = False
    if _is_on("adx") and adx is not None:
        min_adx = float(_cfg("adx", "min_adx", 25.0))
        if adx >= min_adx:
            is_trending = True
            if _is_on("dmi") and plus_di is not None and minus_di is not None:
                if plus_di > minus_di:
                    score += 3.0
                else:
                    score -= 3.0
            else:
                score *= 1.15
        else:
            score *= 0.7

    # ── 10. PRESIÓN DE VOLUMEN REAL L2 (Hasta ±1.5 puntos) ──
    if _is_on("liquidity_book") and buyer_pct is not None:
        min_dom = float(_cfg("liquidity_book", "min_dominance_pct", 55.0))
        if buyer_pct >= min_dom:
            score += 1.5
        elif buyer_pct <= (100.0 - min_dom):
            score -= 1.5

    if _is_on("liquidity_book") and bid_volume is not None and ask_volume is not None and (bid_volume + ask_volume) > 0:
        depth_ratio = bid_volume / (bid_volume + ask_volume)
        if depth_ratio > 0.6:
            score += 0.3
        elif depth_ratio < 0.4:
            score -= 0.3

    # ── 11. ORDER FLOW Y CVD (Hasta ±1.0 punto) ──
    of_net_delta = None
    if isinstance(order_flow, dict):
        net_delta = order_flow.get("netDelta") or order_flow.get("delta")
        if net_delta is not None:
            of_net_delta = _safe_float(net_delta)
            if _is_on("order_flow") and of_net_delta is not None:
                if of_net_delta > 0:
                    score += 1.0
                elif of_net_delta < 0:
                    score -= 1.0

    # ── 12. SMART MONEY: ORDER BLOCKS (Hasta ±1.0 punto) ──
    active_ob_bull = 0
    active_ob_bear = 0
    if isinstance(order_blocks, list):
        for ob in order_blocks:
            if ob.get("status") in ("ACTIVE", "active", "UNTESTED", "untested"):
                side = str(ob.get("side", "")).upper()
                if "BULL" in side or "BUY" in side:
                    active_ob_bull += 1
                elif "BEAR" in side or "SELL" in side:
                    active_ob_bear += 1

    if _is_on("order_blocks"):
        if active_ob_bull > active_ob_bear:
            score += 1.0
        elif active_ob_bear > active_ob_bull:
            score -= 1.0

    # ── 13. SMART MONEY: FAIR VALUE GAPS (Contexto) ──
    active_fvgs = len(fair_value_gaps) if isinstance(fair_value_gaps, list) else 0
    if _is_on("fair_value_gaps") and active_fvgs > 0:
        bull_fvgs = sum(1 for f in fair_value_gaps if str(f.get("side", "")).upper() in ("BULL", "BULLISH", "BUY", "UP"))
        bear_fvgs = active_fvgs - bull_fvgs
        if bull_fvgs > bear_fvgs:
            score += 0.5
        elif bear_fvgs > bull_fvgs:
            score -= 0.5

    # ── 14. SMART MONEY: LIQUIDITY SWINGS (Contexto) ──
    active_swings = len(liquidity_swings) if isinstance(liquidity_swings, list) else 0

    # ── 15. PIVOT POINTS: Posición del precio respecto a pivots (Hasta ±0.5 puntos) ──
    pivot_position = None
    if price and pivot:
        if price > pivot:
            if _is_on("pivot_points"):
                score += 0.5
            pivot_position = "ABOVE_PIVOT"
        else:
            if _is_on("pivot_points"):
                score -= 0.5
            pivot_position = "BELOW_PIVOT"

    # ── 16. SEÑALES ALGORÍTMICAS (Hasta ±1.0 punto) ──
    if buy_sig > sell_sig:
        score += 1.0
    elif sell_sig > buy_sig:
        score -= 1.0

    # ═══════════════════════════════════════════════════════════════════
    # CLASIFICACIÓN FINAL
    # ═══════════════════════════════════════════════════════════════════
    score = max(-25.0, min(25.0, score))

    if score >= 5.0:
        bias = "BULLISH"
    elif score <= -5.0:
        bias = "BEARISH"
    else:
        bias = "NEUTRAL"

    # ── Notas estructuradas ──
    if not notes_parts:
        notes_parts.append(f"Alineación técnica {bias} ({score:+.1f})")
    if ema_alignment != "MIXED":
        notes_parts.append(f"EMA: {ema_alignment}")
    if is_trending:
        di_str = ""
        if plus_di is not None and minus_di is not None:
            di_str = f" (+DI:{plus_di:.1f} -DI:{minus_di:.1f})"
        notes_parts.append(f"ADX:{adx:.1f} Tendencia definida{di_str}")
    if active_ob_bull or active_ob_bear:
        notes_parts.append(f"OrderBlocks: {active_ob_bull}↑ / {active_ob_bear}↓")
    if active_fvgs > 0:
        notes_parts.append(f"FVGs: {active_fvgs}")
    if active_swings > 0:
        notes_parts.append(f"LiqSwings: {active_swings}")
    if pivot_position:
        notes_parts.append(f"Pivot: {pivot_position}")

    notes = "; ".join(notes_parts)

    # ═══════════════════════════════════════════════════════════════════
    # MATRIZ COMPLETA DE 19 INDICADORES
    # ═══════════════════════════════════════════════════════════════════
    indicator_matrix = {
        "emas": {
            "ema50": ema50,
            "ema100": ema100,
            "ema200": ema200,
            "alignment": ema_alignment,
        },
        "oscillators": {
            "rsi": rsi,
            "stochK": stoch_k,
            "stochD": stoch_d,
            "rsiStoch": rsi_stoch,
            "rsiStochD": rsi_stoch_d,
            "macdLine": macd_line,
            "macdSignal": macd_signal,
            "macdHistogram": macd_hist,
            "cci": cci,
            "mfi": mfi,
        },
        "volatility": {
            "squeezeState": squeeze_state,
            "squeezeMomentum": squeeze_momentum,
            "is_squeezing": is_squeezing,
            "bbUpper": bb_upper,
            "bbMiddle": bb_middle,
            "bbLower": bb_lower,
            "bbPosition": bb_position,
        },
        "trend": {
            "adx": adx,
            "plusDi": plus_di,
            "minusDi": minus_di,
            "is_trending": is_trending,
        },
        "volume_pressure": {
            "buyerPercent": buyer_pct,
            "sellerPercent": seller_pct,
            "bidVolume": bid_volume,
            "askVolume": ask_volume,
            "volumen24h": volumen_24h,
            "volCandle": vol_candle,
            "volCandleBase": vol_candle_base,
        },
        "order_flow": {
            "orderFlow": order_flow,
            "netDelta": of_net_delta,
        },
        "smart_money": {
            "order_blocks_bull": active_ob_bull,
            "order_blocks_bear": active_ob_bear,
            "fvgs_count": active_fvgs,
            "liquidity_swings_count": active_swings,
        },
        "vpvr": {
            "poc": vpvr.get("poc"),
            "vah": vpvr.get("vah"),
            "val": vpvr.get("val"),
        },
        "pivot_points": {
            "pivot": pivot,
            "s1": s1,
            "s2": s2,
            "s3": s3,
            "r1": r1,
            "r2": r2,
            "r3": r3,
            "position": pivot_position,
        },
        "signals": {
            "buySignals": buy_sig,
            "sellSignals": sell_sig,
            "neutralSignals": neutral_sig,
        },
    }

    return {
        "timeframe": tf,
        "score": round(score, 1),
        "bias": bias,
        "price": data.get("precio"),
        "key_levels": {
            "ema50": ema50,
            "ema100": ema100,
            "ema200": ema200,
            "bbUpper": bb_upper,
            "bbMiddle": bb_middle,
            "bbLower": bb_lower,
            "pivot": pivot,
            "s1": s1,
            "r1": r1,
        },
        "momentum": {
            "rsi": rsi,
            "stochK": stoch_k,
            "stochD": stoch_d,
            "rsiStoch": rsi_stoch,
            "macdHistogram": macd_hist,
            "macdLine": macd_line,
            "macdSignal": macd_signal,
            "adx": adx,
            "plusDi": plus_di,
            "minusDi": minus_di,
            "cci": cci,
            "mfi": mfi,
            "squeezeState": squeeze_state,
            "squeezeMomentum": squeeze_momentum,
            "buyerPercent": buyer_pct,
        },
        "indicator_matrix": indicator_matrix,
        "notes": notes,
        "ts": (data.get("history") or {}).get("times", [None])[-1] if isinstance(data.get("history"), dict) else None,
    }


def analyze_timeframe(
    symbol: str,
    timeframe: str,
    market: str = "crypto",
    provider: str = "coinbase",
    data: Optional[Dict[str, Any]] = None,
    fetch_fn: Optional[Callable[..., Any]] = None,
    model_override: Optional[str] = None,
    setup_policy: Optional[Dict[str, Any]] = None,
    use_llm: bool = True,
    llm_timeout: float = 60.0,
) -> TimeframeReport:
    """Ejecuta la auditoría técnica de un marco e invoca el modelo asignado al especialista."""
    model_name = model_override or TIMEFRAME_MODEL_ROUTING.get(timeframe, DEFAULT_AGENT_MODELS.get(timeframe, "nvidia-nemotron"))

    # Si no se pasó data explícitamente, intentar obtenerla con fetch_fn respetando provider y market
    if data is None and fetch_fn:
        try:
            data = fetch_fn(symbol, timeframe, market, provider=provider)
        except Exception as e:
            logger.warning(
                f"[TimeframeAgent:{timeframe}] Error obteniendo datos para {provider}:{symbol} ({market}): {e}"
            )
            data = None

    if not data or not isinstance(data, dict):
        return TimeframeReport(
            timeframe=timeframe,
            bias="NEUTRAL",
            score=0.0,
            symbol=symbol,
            provider=provider,
            market=market,
            price=None,
            notes=f"Sin datos disponibles para {provider}:{symbol} en {timeframe}",
            model_used=model_name,
            execution_mode="no_data",
        )

    # Forzar identidad del feed en data si no viniera
    data_eval = dict(data)
    data_eval["timeframe"] = timeframe
    data_eval["symbol"] = symbol
    data_eval["provider"] = provider
    data_eval["market"] = market

    eval_result = evaluate_timeframe_indicators(data_eval, setup_policy=setup_policy)

    llm_analysis = ""
    execution_mode = "quant"
    if use_llm:
        matrix = eval_result["indicator_matrix"]
        hist = data_eval.get("history") if isinstance(data_eval.get("history"), dict) else {}
        compact_payload = {
            "symbol": symbol,
            "timeframe": timeframe,
            "market": market,
            "provider": provider,
            "price": eval_result.get("price"),
            "quant_bias": eval_result["bias"],
            "quant_score": eval_result["score"],
            "key_levels": eval_result["key_levels"],
            "momentum": eval_result["momentum"],
            "vpvr": matrix.get("vpvr"),
            "volume_pressure": matrix.get("volume_pressure"),
            "smart_money": matrix.get("smart_money"),
            "order_flow_delta": matrix.get("order_flow", {}).get("netDelta"),
            "swing_levels": (data_eval.get("liquiditySwings") or [])[:8],
            "order_blocks": (data_eval.get("orderBlocks") or [])[:6],
            "fair_value_gaps": (data_eval.get("fairValueGaps") or [])[:6],
            "recent_closes": (hist.get("closes") or [])[-12:],
            "quant_notes": eval_result["notes"],
        }
        llm_res = run_agent_llm_step(
            model_key=model_name,
            system_prompt=(
                f"You are the {timeframe.upper()} Timeframe Specialist Agent inside SYNAPSE: a professional QUANT TRADER "
                "with deep expertise in market microstructure, Wyckoff, smart money concepts, and multi-timeframe analysis. "
                "You are NOT a novice and you do not chase candles: you read STRUCTURE first and indicators second.\n"
                "Analyze the supplied JSON telemetry and produce a concise professional micro-briefing in Spanish ONLY "
                "(4-6 bullets). You MUST:\n"
                "1. CLASSIFY MARKET STATE: trend (alcista/bajista), range (lateral), or compression (squeeze/coiled), "
                "based on structure, ADX/+DI/-DI, squeeze state, and Bollinger position.\n"
                "2. READ MARKET STRUCTURE from swing_levels: label the sequence of HH/HL (bullish) or LL/LH (bearish), "
                "note broken/swept levels (BOS/CHoCH), and state whether structure is intact.\n"
                "3. MAP IMMEDIATE S/R: order book walls (volume_pressure), pivots (s1-r3), VPVR POC/VAH/VAL, EMAs, "
                "Bollinger bands, and active order blocks/FVGs. State the nearest support below and resistance above price.\n"
                "4. DETECT RETESTS & BOUNCES: price reacting at a broken level (retest), bouncing from a wall/POC/order block, "
                "or sweeping liquidity.\n"
                "5. APPLY THE ADAPTIVE PLAYBOOK: if price is extended far above value (upper BB / above VAH / overbought), "
                "evaluate pullback toward POC/EMA versus continuation; if extended below (lower BB / below VAL / oversold), "
                "evaluate bounce versus breakdown. Choose the reading the data supports.\n"
                "6. INTEGRATE ALL ACTIVE INDICATORS in the telemetry (momentum, volume, order flow, smart money): mention each "
                "relevant reading; never invent prices or indicators not present in the JSON.\n"
                "STABILITY RULE: a pullback inside intact structure does NOT invalidate your bias. Only declare a bias change on "
                "structural invalidation (close beyond a key level, swept swing against the trend, order flow reversal with volume). "
                "State ONE clear bias with its explicit invalidation level — never flip-flop."
            ),
            user_prompt=f"Telemetría real {symbol} ({timeframe}, {provider}):\n{json.dumps(compact_payload, ensure_ascii=False)}",
            timeout=llm_timeout,
            max_tokens=1200,
        )
        if llm_res.get("ok") and llm_res.get("text"):
            llm_analysis = llm_res["text"]
            execution_mode = "llm"

    return TimeframeReport(
        timeframe=timeframe,
        bias=eval_result["bias"],
        score=eval_result["score"],
        symbol=symbol,
        provider=provider,
        market=market,
        price=eval_result.get("price"),
        key_levels=eval_result["key_levels"],
        momentum=eval_result["momentum"],
        indicator_matrix=eval_result["indicator_matrix"],
        notes=eval_result["notes"],
        model_used=model_name,
        llm_analysis=llm_analysis,
        execution_mode=execution_mode,
        timestamp=str(eval_result.get("ts")) if eval_result.get("ts") else None,
    )
