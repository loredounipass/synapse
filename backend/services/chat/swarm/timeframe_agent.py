"""Agente Especialista por Temporalidad (Timeframe Specialist Agent).

Auditoría cuantitativa exhaustiva sobre TODOS los 19 indicadores y conceptos técnicos del sistema:

 1. EMA 9  — Media Móvil Exponencial rápida (scalping/microestructura)
 2. EMA 21 — Media Móvil Exponencial de corto plazo
 3. EMA 50 — Media Móvil Exponencial de medio plazo
 4. EMA 100 — Media Móvil Exponencial institucional intermedia
 5. EMA 200 — Media Móvil Exponencial de largo plazo (macro)
 6. RSI (14) — Relative Strength Index
 7. Stochastic RSI (stochK, stochD) — Cruces de momentum estocástico
 8. MACD (macdValue/Line, macdSignal, macdHistogram) — Convergencia/Divergencia
 9. Bandas de Bollinger (bbUpper, bbMiddle, bbLower) — Volatilidad y posición %B
10. Squeeze Momentum (squeezeState, squeezeMomentum) — Compresión TTM
11. ADX — Fuerza de Tendencia
12. +DI / -DI — Movimiento Direccional (plusDi, minusDi)
13. CCI — Commodity Channel Index (impulsos y sobrecompra/sobreventa)
14. MFI — Money Flow Index (volumen ponderado)
15. Presión de Volumen Real (buyerPercent, sellerPercent, bidVolume, askVolume)
16. Order Flow y CVD (orderFlow: netDelta, delta, buy_volume, sell_volume)
17. Smart Money: Order Blocks (orderBlocks — bloques alcistas y bajistas activos)
18. Smart Money: Fair Value Gaps (fairValueGaps — desbalances y llenado)
19. Smart Money: Liquidity Swings (liquiditySwings — piscinas buy-side/sell-side)

Indicadores contextuales adicionales leídos:
- Pivot Points (pivot, s1, s2, s3, r1, r2, r3)
- Volumen 24h y por vela (volumen, volCandle, volCandleBase)
- Señales algorítmicas (buySignals, sellSignals, neutralSignals)
- rsiStoch / rsiStochD (Stochastic RSI adicional del builder)
"""

import logging
from typing import Any, Callable, Dict, Optional
from services.chat.swarm.protocols import TimeframeReport

logger = logging.getLogger(__name__)

# Asignación de modelos optimizados por temporalidad para balancear carga
TIMEFRAME_MODEL_ROUTING = {
    "1m": "nvidia-nemotron-bolt",       # Ultrarrápido, no razonador para microestructura
    "5m": "nvidia-nemotron",            # Rápido con razonamiento ligero (30B)
    "15m": "nvidia-nemotron",           # Táctico intradía (30B)
    "1h": "nvidia-nemotron-super-vl",   # Razonador intermedio 120B para niveles de rango
    "4h": "nvidia-nemotron-super-vl",   # Swing institucional 120B
    "1d": "nvidia-nemotron-ultra",      # Máxima capacidad 550B para contexto secular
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


def evaluate_timeframe_indicators(data: Dict[str, Any]) -> Dict[str, Any]:
    """Evalúa exhaustivamente los 19 indicadores cuantitativos y emite matriz estructurada."""
    tf = data.get("timeframe", "?")
    price = _safe_float(data.get("precio"))

    # ═══════════════════════════════════════════════════════════════════
    # LECTURA DE TODOS LOS 19 INDICADORES + CONTEXTUALES
    # ═══════════════════════════════════════════════════════════════════

    # 1–5. EMAs (5 medias móviles exponenciales)
    ema9 = _safe_float(data.get("ema9"))
    ema21 = _safe_float(data.get("ema21"))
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
    if price and ema50:
        if price > ema50:
            score += 2.0
        else:
            score -= 2.0

    if ema50 and ema200:
        if ema50 > ema200:
            score += 2.0
            ema_alignment = "GOLDEN_CROSS"
        else:
            score -= 2.0
            ema_alignment = "DEATH_CROSS"

    # Stack completo de 5 EMAs
    if price and ema9 and ema21 and ema50 and ema100 and ema200:
        if price > ema9 > ema21 > ema50 > ema100 > ema200:
            score += 1.5
            ema_alignment = "FULL_BULLISH_STACK"
        elif price < ema9 < ema21 < ema50 < ema100 < ema200:
            score -= 1.5
            ema_alignment = "FULL_BEARISH_STACK"
    elif price and ema9 and ema21 and ema50 and ema200:
        if price > ema9 > ema21 > ema50 > ema200:
            score += 1.0
            ema_alignment = "BULLISH_STACK_4"
        elif price < ema9 < ema21 < ema50 < ema200:
            score -= 1.0
            ema_alignment = "BEARISH_STACK_4"

    # ── 2. RSI (Hasta ±1.5 puntos) ──
    if rsi is not None:
        if rsi > 55.0:
            score += 1.5
        elif rsi < 45.0:
            score -= 1.5
        # Penalización por extremos (sobreventa/sobrecompra → posible reversal)
        if rsi > 75.0 or rsi < 25.0:
            score *= 0.85

    # ── 3. STOCHASTIC (Hasta ±1.0 puntos) ──
    if stoch_k is not None and stoch_d is not None:
        if stoch_k > stoch_d and stoch_k < 80.0:
            score += 1.0
        elif stoch_k < stoch_d and stoch_k > 20.0:
            score -= 1.0

    # Stochastic RSI adicional (bonus ±0.5)
    if rsi_stoch is not None:
        if rsi_stoch > 60.0:
            score += 0.5
        elif rsi_stoch < 40.0:
            score -= 0.5

    # ── 4. MACD (Hasta ±1.5 puntos) ──
    if macd_hist is not None:
        if macd_hist > 0:
            score += 1.5
        elif macd_hist < 0:
            score -= 1.5

    # Cruce MACD Line/Signal (bonus ±0.5)
    if macd_line is not None and macd_signal is not None:
        if macd_line > macd_signal and macd_hist is not None and macd_hist > 0:
            score += 0.5
        elif macd_line < macd_signal and macd_hist is not None and macd_hist < 0:
            score -= 0.5

    # ── 5. CCI (Hasta ±0.5 puntos) ──
    if cci is not None:
        if cci > 100.0:
            score += 0.5
        elif cci < -100.0:
            score -= 0.5

    # ── 6. MFI (Hasta ±0.5 puntos) ──
    if mfi is not None:
        if mfi > 55.0:
            score += 0.5
        elif mfi < 45.0:
            score -= 0.5

    # ── 7. BANDAS DE BOLLINGER (Hasta ±1.5 puntos) ──
    bb_position = None
    if price and bb_upper and bb_lower:
        bb_range = bb_upper - bb_lower
        if bb_range > 0:
            bb_position = (price - bb_lower) / bb_range  # 0.0 = lower, 1.0 = upper
            if bb_position > 0.8:
                score -= 0.5  # Cerca del upper → sobreextendido
                notes_parts.append(f"Precio en %B={bb_position:.2f} (cerca upper BB)")
            elif bb_position < 0.2:
                score += 0.5  # Cerca del lower → potencial rebote
                notes_parts.append(f"Precio en %B={bb_position:.2f} (cerca lower BB)")

    if price and bb_middle:
        if price > bb_middle:
            score += 0.5
        else:
            score -= 0.5

    # ── 8. SQUEEZE MOMENTUM (Hasta ±1.5 puntos) ──
    is_squeezing = False
    if squeeze_state in ("on", "coiled", "compressed"):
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
    if adx is not None:
        if adx >= 25.0:
            is_trending = True
            if plus_di is not None and minus_di is not None:
                if plus_di > minus_di:
                    score += 3.0
                else:
                    score -= 3.0
            else:
                score *= 1.15
        else:
            score *= 0.7  # Rango / chop → reduce confianza

    # ── 10. PRESIÓN DE VOLUMEN REAL L2 (Hasta ±1.5 puntos) ──
    if buyer_pct is not None:
        if buyer_pct >= 55.0:
            score += 1.5
        elif buyer_pct <= 45.0:
            score -= 1.5

    # Profundidad bid/ask como confirmación
    if bid_volume is not None and ask_volume is not None and (bid_volume + ask_volume) > 0:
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
            if of_net_delta is not None:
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

    if active_ob_bull > active_ob_bear:
        score += 1.0
    elif active_ob_bear > active_ob_bull:
        score -= 1.0

    # ── 13. SMART MONEY: FAIR VALUE GAPS (Contexto) ──
    active_fvgs = len(fair_value_gaps) if isinstance(fair_value_gaps, list) else 0
    if active_fvgs > 0:
        # Evaluar dirección de FVGs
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
            score += 0.5
            pivot_position = "ABOVE_PIVOT"
        else:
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
            "ema9": ema9,
            "ema21": ema21,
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
) -> TimeframeReport:
    """Ejecuta la auditoría técnica exhaustiva de un marco de tiempo preservando symbol, provider y market."""
    model_name = model_override or TIMEFRAME_MODEL_ROUTING.get(timeframe, "nvidia-nemotron")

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
        )

    # Forzar identidad del feed en data si no viniera
    data_eval = dict(data)
    data_eval["timeframe"] = timeframe
    data_eval["symbol"] = symbol
    data_eval["provider"] = provider
    data_eval["market"] = market

    eval_result = evaluate_timeframe_indicators(data_eval)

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
        timestamp=str(eval_result.get("ts")) if eval_result.get("ts") else None,
    )
