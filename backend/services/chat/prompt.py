"""Constructor del system prompt del agente de trading.

Arma el prompt por intención (casual / analysis / ambiguous), inyecta el feed
de datos de mercado en tabla Markdown y las series recientes, y añade los
bloques de capacidad (MCP de memoria y búsqueda web). Incluye los
formateadores auxiliares de indicadores, liquidez y price action.
"""

import datetime
import logging

logger = logging.getLogger(__name__)


def _format_liquidity_clusters(depth_raw, decimals=2):
    """Extrae los principales muros de liquidez del Bubble Map para el prompt del agente."""
    if not depth_raw or not isinstance(depth_raw, dict):
        return None
    bids = depth_raw.get('bids') or []
    asks = depth_raw.get('asks') or []
    if not bids and not asks:
        return None
    try:
        bid_clusters = sorted(
            [(float(p), float(q) * float(p)) for p, q in bids if float(q) > 0],
            key=lambda x: x[1],
            reverse=True
        )[:3]
        ask_clusters = sorted(
            [(float(p), float(q) * float(p)) for p, q in asks if float(q) > 0],
            key=lambda x: x[1],
            reverse=True
        )[:3]
        bid_str = ", ".join(f"${p:.{decimals}f} ({_format_compact(v)} USDT)" for p, v in bid_clusters) if bid_clusters else "N/A"
        ask_str = ", ".join(f"${p:.{decimals}f} ({_format_compact(v)} USDT)" for p, v in ask_clusters) if ask_clusters else "N/A"
        return {"top_bids": bid_str, "top_asks": ask_str}
    except Exception as e:
        logger.warning(f"[NvidiaChat] Error calculando clusters de liquidez: {e}")
        return None


def _format_recent(history, key, decimals=2):
    vals = history.get(key)
    if not vals:
        return 'N/A'
    # Escala de decimales segun la magnitud: PEPE (~0.00001) necesita 8
    # decimales para no redondearse a 0.00 y perder sentido para el agente.
    sample = [v for v in vals if v is not None]
    if sample:
        max_abs = max(abs(float(v)) for v in sample)
        if max_abs < 0.0001:
            decimals = 8
        elif max_abs < 0.01:
            decimals = 6
        elif max_abs < 1:
            decimals = 4
        elif max_abs < 100:
            decimals = 3
    out = []
    for v in vals[-10:]:
        if v is None:
            out.append('N/A')
        else:
            try:
                out.append(f"{float(v):.{decimals}f}")
            except (TypeError, ValueError):
                out.append(str(v))
    return ', '.join(out)


def _format_compact(value):
    try:
        f = float(value)
    except (TypeError, ValueError):
        return 'N/A'
    if f >= 1e9:
        return f"{f / 1e9:.2f}B"
    if f >= 1e6:
        return f"{f / 1e6:.2f}M"
    if f >= 1e3:
        return f"{f / 1e3:.2f}K"
    return f"{f:.0f}"


def _format_recent_volume(history):
    vals = history.get('volumes')
    if not vals:
        return 'N/A'
    return ', '.join(_format_compact(v) for v in vals[-10:])


# Serie compacta del estado de squeeze ('on'|'off'|'no') de las ultimas 10
# velas (oldest -> newest). Es texto, no numerico, asi que NO usa
# _format_recent (que haria float() y reventaria).
def _format_recent_squeeze_state(history):
    vals = history.get('squeezeState')
    if not vals:
        return 'N/A'
    return ', '.join((v if v is not None else 'N/A') for v in vals[-10:])


# Valor None-safe para la tabla: 'N/A' en vez de 'None'
def _val(data, key):
    v = data.get(key)
    return 'N/A' if v is None else v


# Formatea un valor con decimales dinamicos segun la magnitud (PEPE ~0.00001
# necesita 8 decimales para no redondearse a 0.00).
def _fmt(value, decimals=2):
    if value is None:
        return 'N/A'
    try:
        f = float(value)
    except (TypeError, ValueError):
        return str(value)
    a = abs(f)
    if a < 0.0001:
        decimals = 8
    elif a < 0.01:
        decimals = 6
    elif a < 1:
        decimals = 4
    elif a < 100:
        decimals = 3
    return f"{f:.{decimals}f}"


# Cambio porcentual: (value / base - 1) * 100
def _pct(value, base):
    if value is None or base is None:
        return 'N/A'
    try:
        return f"{(float(value) / float(base) - 1) * 100:.2f}%"
    except (TypeError, ValueError, ZeroDivisionError):
        return 'N/A'


# Posicion del precio dentro de las bandas de Bollinger (0% = banda inferior,
# 100% = banda superior).
def _bb_pos(price, upper, lower):
    if price is None or upper is None or lower is None:
        return 'N/A'
    try:
        diff = float(upper) - float(lower)
        if diff <= 0:
            return 'N/A'
        return f"{(float(price) - float(lower)) / diff * 100:.0f}%"
    except (TypeError, ValueError):
        return 'N/A'


# Celda compacta de squeeze para la tabla MTF: estado (ON/off/no) + signo del
# momentum (+ alcista / - bajista). Ej: 'ON+' compresion con presion compradora.
def _sqz_cell(state, momentum):
    st = {'on': 'ON', 'off': 'off', 'no': 'no'}.get(state, '--')
    sign = ''
    if momentum is not None:
        try:
            m = float(momentum)
            sign = '+' if m > 0 else ('-' if m < 0 else '')
        except (TypeError, ValueError):
            sign = ''
    return f"{st}{sign}"


# Formatea un timestamp en ms a hora UTC (coherente con velas y pivotes del sistema)
def _fmt_ts(ms):
    if not ms:
        return 'N/A'
    try:
        utc_dt = datetime.datetime.utcfromtimestamp(int(ms) / 1000).replace(tzinfo=datetime.timezone.utc)
        return utc_dt.strftime('%Y-%m-%d %H:%M UTC')
    except Exception:
        return str(ms)



def _format_price_action_context(indicator_data):
    """Serializa las zonas reales de price action, liquidity swings, order flow,
    estructura mecánica, absorción y anti-FOMO para el contexto del modelo."""
    order_blocks = indicator_data.get('orderBlocks')
    fair_value_gaps = indicator_data.get('fairValueGaps')
    liquidity_swings = indicator_data.get('liquiditySwings')
    order_flow = indicator_data.get('orderFlow')
    current_price = indicator_data.get('precio')

    lines = [
        "\n=== PRICE ACTION, LIQUIDITY SWINGS & ORDER FLOW (REAL OHLC & ORDER-FLOW DATA) ===",
        "Order Blocks are candidates, not confirmed institutional orders. FVG fill is measured, never guaranteed.",
        "Liquidity Swings are confirmed 2L/2R structural swing high/lows (potential stop clusters).",
        "Order Flow measures executed taker trades (volume delta) for crypto, or a candle-direction volume proxy for stocks; distinct from resting order book depth.",
    ]

    # 1. ORDER BLOCKS
    if not isinstance(order_blocks, list):
        lines.append("ORDER BLOCKS: N/A (field not supplied)")
    elif not order_blocks:
        lines.append("ORDER BLOCKS: No candidates detected")
    else:
        lines.append("ORDER BLOCK CANDIDATES:")
        for zone in order_blocks:
            lines.append(
                f"- {str(zone.get('side', 'N/A')).upper()} | Status: {zone.get('status', 'N/A')} | "
                f"Zone: ${_fmt(zone.get('bottom'))} - ${_fmt(zone.get('top'))} | "
                f"Displacement: {_fmt(zone.get('impulseAtr'))}x ATR | "
                f"Body: {_fmt(zone.get('impulseBodyPercent'))}% | "
                f"Impulse Confirmed: {_fmt_ts(zone.get('confirmationTime'))}"
            )

    # 2. FAIR VALUE GAPS
    if not isinstance(fair_value_gaps, list):
        lines.append("FAIR VALUE GAPS: N/A (field not supplied)")
    elif not fair_value_gaps:
        lines.append("FAIR VALUE GAPS: No imbalances detected")
    else:
        lines.append("FAIR VALUE GAPS:")
        for gap in fair_value_gaps:
            lines.append(
                f"- {str(gap.get('side', 'N/A')).upper()} | Status: {gap.get('status', 'N/A')} | "
                f"Gap: ${_fmt(gap.get('bottom'))} - ${_fmt(gap.get('top'))} | "
                f"50% Midpoint: ${_fmt(gap.get('midpoint'))} | "
                f"Filled: {_fmt(gap.get('fillPercent'))}% | "
                f"Size: {_fmt(gap.get('sizePercent'))}% | Formed: {_fmt_ts(gap.get('formedAt'))}"
            )

    # 3. LIQUIDITY SWINGS (Stop Clusters)
    if not isinstance(liquidity_swings, list):
        lines.append("LIQUIDITY SWINGS: N/A (field not supplied)")
    elif not liquidity_swings:
        lines.append("LIQUIDITY SWINGS: No swing levels detected in latest 200 candles")
    else:
        lines.append("LIQUIDITY SWINGS (2L/2R Swing Confirmation — Potential Stop Clusters):")
        for swing in liquidity_swings:
            side_str = "BUY-SIDE (Swing High)" if swing.get('side') == 'buy_side' else "SELL-SIDE (Swing Low)"
            status = str(swing.get('status', 'N/A')).upper()
            price_val = swing.get('price')

            dist_str = ""
            if current_price and price_val:
                try:
                    pct = ((float(price_val) - float(current_price)) / float(current_price)) * 100
                    dist_str = f" | Dist to Spot: {pct:+.2f}%"
                except Exception:
                    pass

            extra_info = ""
            if status == "SWEPT" and swing.get('sweepSizePercent') is not None:
                extra_info = f" | Sweep Penetration: {swing.get('sweepSizePercent'):.3f}% (pierced & closed inside)"
            elif status == "BROKEN" and swing.get('brokenAt'):
                extra_info = f" | Broken: {_fmt_ts(swing.get('brokenAt'))}"

            lines.append(
                f"- {side_str} | Status: {status} | Level: ${_fmt(price_val)}"
                f"{dist_str}{extra_info} | Formed: {_fmt_ts(swing.get('formedAt'))}"
            )

    # 4. EXECUTED ORDER FLOW (Aggressor Trades)
    if not isinstance(order_flow, dict):
        lines.append("ORDER FLOW: N/A (only available for crypto / executed trades feed)")
    else:
        scope = order_flow.get('scope', 'executed trades')
        delta = order_flow.get('delta', 0)
        delta_pct = order_flow.get('deltaPercent', 0)
        buy_pct = order_flow.get('buyPercent', 0)
        sell_pct = order_flow.get('sellPercent', round(100 - buy_pct, 1))
        buy_vol = order_flow.get('buyVolume', 0)
        sell_vol = order_flow.get('sellVolume', 0)
        trade_count = order_flow.get('tradeCount', 0)
        buy_trades = order_flow.get('buyTradeCount', 0)
        sell_trades = order_flow.get('sellTradeCount', 0)
        source = order_flow.get('source', 'exchange')
        side_class = order_flow.get('sideClassification', 'aggressor')
        # Proxy (stocks/Yahoo): NO existe tape ejecutado; el volumen se atribuye
        # por dirección de vela. El modelo no debe leer este bloque como trades.
        is_proxy_flow = source == 'candle_volume_direction_proxy'
        doji_count = order_flow.get('dojiCount', 0)

        if is_proxy_flow:
            bias = "NET BUY DELTA (bullish candle volume predominance — PROXY, not aggressor tape)" if delta > 0 else (
                "NET SELL DELTA (bearish candle volume predominance — PROXY, not aggressor tape)" if delta < 0 else "FLAT DELTA"
            )
        else:
            bias = "NET BUY DELTA (Aggressive Buying Predominance)" if delta > 0 else (
                "NET SELL DELTA (Aggressive Selling Predominance)" if delta < 0 else "FLAT DELTA"
            )

        lines.append(
            "CANDLE-DIRECTION ORDER FLOW PROXY (NO TICK TAPE — volume attributed by candle body direction, doji candles split 50/50):"
            if is_proxy_flow
            else "EXECUTED ORDER FLOW (REAL TRADES TAPE):"
        )
        lines.append(
            f"- Flow State: {bias} | Delta: ${_fmt(delta)} ({delta_pct:+.1f}%)"
        )
        lines.append(
            f"- Volume Split: {'Up-candle' if is_proxy_flow else 'Buy'} Vol ${_fmt(buy_vol)} ({buy_pct}%) vs "
            f"{'Down-candle' if is_proxy_flow else 'Sell'} Vol ${_fmt(sell_vol)} ({sell_pct}%)"
        )
        if is_proxy_flow:
            lines.append(
                f"- Candle Activity: {trade_count} candle events ({buy_trades} bullish, {sell_trades} bearish, "
                f"{doji_count} doji split 50/50) | Scope: {scope}"
            )
        else:
            lines.append(
                f"- Trade Activity: {trade_count} trades ({buy_trades} aggressive buys, {sell_trades} aggressive sells) | Scope: {scope}"
            )
        # Dominancia = delta de VOLUMEN (estandar de order flow), no conteo de
        # trades. Avisar cuando ambas metricas divergen para no contradecir la UI.
        count_bias = "buy" if buy_trades > sell_trades else ("sell" if sell_trades > buy_trades else "flat")
        vol_bias = "buy" if delta > 0 else ("sell" if delta < 0 else "flat")
        if count_bias != vol_bias and count_bias != "flat":
            lines.append(
                f"- NOTE: volume delta favors {vol_bias.upper()} while trade COUNT favors "
                f"{count_bias.upper()} (a few large {vol_bias}-side trades dominate notional); "
                f"judge dominance by VOLUME, not by trade count."
            )
        lines.append(
            f"- Source: {source} | Provider: {order_flow.get('provider', 'N/A')} | "
            f"Aggressor classification: {side_class}"
        )
        recent = order_flow.get('recentTrades')
        if recent and isinstance(recent, list):
            recent_summary = ", ".join(
                f"{t.get('side', '?').upper()} {t.get('size', '?')} @ ${_fmt(t.get('price'))}"
                for t in recent[:6]
            )
            lines.append(f"- Recent Prints: {recent_summary}")

    # 5. MARKET STRUCTURE (mecánica: swings 2L/2R + etiquetas HH/HL/LH/LL + BOS/CHoCH)
    structure = indicator_data.get('marketStructure')
    if isinstance(structure, dict):
        if not structure.get('dataSufficient'):
            lines.append("MARKET STRUCTURE: insufficient confirmed swings (dataSufficient=False) — "
                         "NO trend claim is supported by structure; fall back to EMAs/liquidity context and say so.")
        else:
            lines.append(f"MARKET STRUCTURE (mechanical 2L/2R swings): Trend={str(structure.get('trend', '?')).upper()} | "
                         f"Swing labels (oldest→newest): {', '.join(structure.get('labels') or ['N/A'])}")
            last_event = structure.get('lastEvent')
            if isinstance(last_event, dict):
                lines.append(
                    f"- Last structural event: {last_event.get('type')} {str(last_event.get('direction', '?')).upper()} "
                    f"breaking ${_fmt(last_event.get('level'))} at {_fmt_ts(last_event.get('brokeAt'))}"
                )
            else:
                lines.append("- Last structural event: none detected in lookback")
            events = structure.get('events') or []
            if len(events) > 1:
                recent_events = "; ".join(
                    f"{e.get('type')} {str(e.get('direction', '?')).upper()} @ ${_fmt(e.get('level'))} ({_fmt_ts(e.get('brokeAt'))})"
                    for e in events[-3:]
                )
                lines.append(f"- Recent events: {recent_events}")
    else:
        lines.append("MARKET STRUCTURE: N/A (field not supplied)")

    # 6. ABSORPTION + CVD DIVERGENCE (tape real o proxy etiquetado)
    absorption = indicator_data.get('absorption')
    delta_source = indicator_data.get('deltaSource', 'unavailable')
    if isinstance(absorption, dict):
        src_note = (
            "PROXY (candle-direction volume, NOT executed tape)"
            if delta_source == 'candle_volume_direction_proxy'
            else ("REAL executed tape" if delta_source == 'executed_trades' else "unavailable")
        )
        if absorption.get('dataSufficient'):
            lines.append(
                f"ABSORPTION ({src_note}): State={str(absorption.get('state', 'none')).upper()} | "
                f"Delta Z={_fmt(absorption.get('deltaZ'))} | Price progress={_fmt(absorption.get('progressAtr'))} ATR | "
                f"Strength={_fmt(absorption.get('strength'))} | Candles evaluated={absorption.get('candlesEvaluated', 0)}"
            )
            if absorption.get('state') in ('bullish_absorption', 'bearish_absorption'):
                meaning = (
                    "aggressive SELLING absorbed by passive buyers (bullish reversal risk)"
                    if absorption.get('state') == 'bullish_absorption'
                    else "aggressive BUYING absorbed by passive sellers (bearish reversal risk)"
                )
                lines.append(f"- Reading: {meaning}. Confirm at a key level (OB/FVG/swing/POC) before acting on it.")
            recent_states = absorption.get('recentStates') or []
            if recent_states:
                lines.append(f"- Recent states (oldest→newest): {', '.join(str(s) for s in recent_states)}")
        else:
            lines.append(f"ABSORPTION ({src_note}): NOT EVALUABLE — insufficient tape/delta data or ATR; "
                         "do NOT claim absorption either way.")
    else:
        lines.append("ABSORPTION: N/A (field not supplied)")

    cvd = indicator_data.get('cvdDivergence')
    if isinstance(cvd, dict) and cvd.get('divergence') not in (None, 'none'):
        lines.append(f"CVD DIVERGENCE: {str(cvd.get('divergence')).upper()} — {cvd.get('note', '')}")

    # 7. ANTI-FOMO / CHASE (extensión mecánica desde el último evento estructural)
    chase = indicator_data.get('chaseAnalysis')
    if isinstance(chase, dict):
        if chase.get('chaseRisk') is None:
            lines.append(f"CHASE CHECK: not measurable ({chase.get('reason', 'no reference event')}) — "
                         "extension is NOT evidence of a safe entry by itself.")
        else:
            lines.append(
                f"CHASE CHECK (mechanical anti-FOMO): chaseRisk={'TRUE' if chase.get('chaseRisk') else 'FALSE'} | "
                f"Reference={chase.get('eventType')} level ${_fmt(chase.get('referenceLevel'))} broken at {_fmt_ts(chase.get('brokeAt'))} | "
                f"Candles since={chase.get('candlesSince')} | Extension={_fmt(chase.get('extensionAtr'))} ATR "
                f"(threshold {chase.get('thresholdAtrMult')} ATR) | Retraced to level: {'YES' if chase.get('retested') else 'NO'}"
            )
            if chase.get('chaseRisk'):
                lines.append(
                    "- RULE: price is extended WITHOUT a retest of the trigger level. Entering here is CHASING. "
                    "Default verdict: ESPERAR until a pullback/retest of the reference level offers a better price with structure intact."
                )
    else:
        lines.append("CHASE CHECK: N/A (field not supplied) — extension is unmeasured; do not claim a safe entry by absence of evidence")

    return "\n".join(lines) + "\n"


def _format_sessions_context(sessions_ctx) -> str:
    """Serializa sesiones bursátiles activas, killzones y niveles de sesión (DST-correcto)."""
    if not isinstance(sessions_ctx, dict) or not sessions_ctx:
        return ""
    lines = [
        "\n=== SESSIONS & LIQUIDITY WINDOWS (DST-AWARE, SESSION-LOCAL HOURS) ===",
    ]
    sessions = sessions_ctx.get('sessions') or {}
    if sessions:
        lines.append("TF | Session | Status | Local hours | Local time now | Open UTC | Close UTC")
        lines.append(":--| :-- | :-- | :-- | :-- | :-- | :--")
        for name, st in sessions.items():
            if not isinstance(st, dict):
                continue
            lines.append(
                f"   | {st.get('label', name)} | {str(st.get('status', '?')).upper()} "
                f"| {st.get('localOpen', '?')}-{st.get('localClose', '?')} "
                f"| {st.get('localTime', '?')} | {st.get('openUtc', 'N/A')} | {st.get('closeUtc', 'N/A')} |"
            )
    active = sessions_ctx.get('activeSessions') or []
    lines.append(f"ACTIVE SESSIONS NOW: {', '.join(active) if active else 'NONE (institutional liquidity is LOW)'}")
    if sessions_ctx.get('isWeekend'):
        lines.append("WEEKEND (NY reference): equities CLOSED; crypto 24/7 but liquidity/spreads degraded.")
    killzones = sessions_ctx.get('killzones') or {}
    active_kz = killzones.get('active') or []
    next_kz = killzones.get('next')
    lines.append(
        f"KILLZONES active: {', '.join(active_kz) if active_kz else 'none'} | "
        f"next: {(next_kz or {}).get('label', 'N/A')} from {(next_kz or {}).get('startsUtc', 'N/A')}"
    )
    levels = sessions_ctx.get('sessionLevels') or {}
    if levels:
        lines.append("SESSION LEVELS (most recent window of each session, candle opens inside it):")
        for name, lv in levels.items():
            if not isinstance(lv, dict):
                continue
            high_s = f"${_fmt(lv.get('high'))}" if lv.get('high') is not None else "N/A"
            low_s = f"${_fmt(lv.get('low'))}" if lv.get('low') is not None else "N/A"
            state = 'complete' if lv.get('windowComplete') else 'in progress'
            lines.append(
                f"- {lv.get('label', name)}: High {high_s} / Low {low_s} "
                f"({lv.get('candlesInWindow', 0)} candles, window {state})"
            )
        lines.append("Use these as session reference levels (Asia High/Low, London High/Low, NY High/Low, Sydney) "
                     "for sweeps, retests and mean-reversion context. N/A = no candles in that window (absent, not zero).")
    notes = sessions_ctx.get('liquidityNotes') or []
    for note in notes:
        lines.append(f"- {note}")
    if sessions_ctx.get('holidayDisclaimer'):
        lines.append(f"- {sessions_ctx['holidayDisclaimer']}")
    return "\n".join(lines) + "\n"


def _format_derivatives_context(indicator_data) -> str:
    """Serializa derivados en vivo (OI/funding/mark-index) + mapa de liquidación ESTIMADO (solo perps)."""
    market = indicator_data.get('market', 'crypto')
    if market != 'crypto_perp':
        return ""
    lines = ["\n=== DERIVATIVES DATA (PERPETUALS — LIVE FROM EXCHANGE TICKER) ==="]

    oi = indicator_data.get('openInterest')
    funding = indicator_data.get('fundingRate')
    mark = indicator_data.get('markPrice')
    index = indicator_data.get('indexPrice')
    if oi is not None or funding is not None:
        basis_pct = 'N/A'
        try:
            if mark is not None and index is not None and float(index) != 0:
                basis_pct = f"{(float(mark) / float(index) - 1.0) * 100.0:+.4f}%"
        except (TypeError, ValueError):
            pass
        lines.append(f"- Open Interest: {_format_compact(oi) if oi is not None else 'N/A'} (contracts/base per exchange ticker)")
        lines.append(
            f"- Funding Rate (raw decimal as reported): {_fmt(funding) if funding is not None else 'N/A'} | "
            f"Mark ${_fmt(mark)} vs Index ${_fmt(index)} | Basis: {basis_pct}"
        )
        lines.append(
            "- Funding honesty: the ticker does NOT report the funding interval; never annualize the raw rate. "
            "Positive funding = longs pay shorts. Use it for carry context and liquidation-cascade bias, and "
            "disclose the interval uncertainty when quoting funding costs."
        )
    else:
        lines.append("- Open Interest / Funding: N/A (ticker unavailable in this snapshot; do NOT invent values)")

    liq = indicator_data.get('liquidationMap')
    if isinstance(liq, dict):
        disclaimer = liq.get('disclaimer', '')
        lines.append(f"- LIQUIDATION MAP: {disclaimer}" if disclaimer else "- LIQUIDATION MAP: estimated (see methodology)")
        for side, label in (('longs', 'LONG liquidations (below price — cascade fuel for dips)'),
                            ('shorts', 'SHORT liquidations (above price — cascade fuel for squeezes)')):
            clusters = liq.get(side) or []
            if clusters:
                rendered = ", ".join(
                    f"${_fmt(c.get('priceLevel'))} ({c.get('distancePct')}% away, L={'/'.join(str(t) for t in c.get('leverageTiers', []))})"
                    for c in clusters[:3]
                )
                lines.append(f"  - {label}: {rendered}")
            else:
                lines.append(f"  - {label}: no estimable clusters within range")
        if liq.get('note'):
            lines.append(f"  - Note: {liq['note']}")
        lines.append(
            "  - USAGE RULE: these are ESTIMATED zones from price structure + typical leverage tiers (confidence LOW). "
            "Never present them as exchange-reported liquidation data or as certainties; use them as context for "
            "where fast moves may accelerate."
        )
    return "\n".join(lines) + "\n"


def _build_temporal_and_geo_context(geo_context=None) -> str:
    """Construye el bloque de contexto temporal y geográfico en tiempo real para el agente."""
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    utc_str = now_utc.strftime("%Y-%m-%d %H:%M:%S UTC")

    lines = [
        "=== REAL-TIME TEMPORAL & GEOGRAPHIC CONTEXT (AUTHORITATIVE SOURCE OF TRUTH) ===",
        f"- Server Real-Time UTC: {utc_str}",
    ]

    if geo_context and isinstance(geo_context, dict):
        tz = geo_context.get("timezone", "UTC")
        tz_abbr = geo_context.get("timezone_abbr", "")
        utc_off = geo_context.get("utc_offset_str", "")
        loc_time = geo_context.get("formatted_local") or geo_context.get("timestamp_local")
        loc_summary = geo_context.get("location_summary")
        coords = geo_context.get("coordinates")

        if loc_time:
            lines.append(f"- User Local Time: {loc_time} ({tz_abbr} / {utc_off}, Timezone: {tz})")
        if loc_summary:
            lines.append(f"- User Geographic Location: {loc_summary}")
        if coords and isinstance(coords, dict):
            lines.append(f"- User Geographic Coordinates: Lat {coords.get('lat')}, Lon {coords.get('lon')}")

        lines.append(
            "- Market Session Alignment: Use the user's real-time local and UTC hours to contextualize "
            "active global sessions (Asian: 00:00–09:00 UTC, European/London: 07:00–16:00 UTC, "
            "US/New York: 13:30–20:00 UTC). Always consider whether the user is trading during high liquidity "
            "or low liquidity/off-hours in their region."
        )
    else:
        lines.append(
            "- User Local Timezone: Not shared by browser (defaulting to UTC). "
            "Base all recency strictly on Server Real-Time UTC."
        )

    lines.append(
        f"- Strict Recency Rule: TODAY is {now_utc.strftime('%Y-%m-%d')}. "
        "All live candlestick, order book, and indicator telemetry provided in this session corresponds to TODAY. "
        "Do NOT assume your training cutoff date or model training year is 'now'. Target this current date for all news/market queries.\n"
    )

    return "\n".join(lines)


def _build_user_setup_parameters_block(setup_policy) -> tuple[str, dict]:
    """Formatea los parámetros configurados por el usuario y retorna (bloque_texto, reglas_resueltas)."""
    default_rules = {
        "min_rr_ratio": 2.0,
        "min_confluence_score": 65,
        "max_risk_percent": 1.0,
        "min_active_confirmations": 3,
        "require_mtf_alignment": True,
        "allow_counter_trend": False,
        "enforce_strict_validation": False,
        "min_adx": 20.0,
        "block_below_min_adx": True,
        "require_order_flow": True,
    }
    if not isinstance(setup_policy, dict) or not setup_policy:
        return "", default_rules

    gr = setup_policy.get("global_rules") or {}
    active_inds = setup_policy.get("active_indicators") or []
    disabled_inds = setup_policy.get("disabled_indicators") or []

    active_by_id = {item["id"]: item for item in active_inds if isinstance(item, dict) and item.get("id")}
    adx_cfg = (active_by_id.get("adx") or {}).get("parameters") or {}
    of_cfg = (active_by_id.get("order_flow") or {}).get("parameters") or {}

    resolved = {
        "min_rr_ratio": float(gr.get("min_rr_ratio", 2.0)),
        "min_confluence_score": int(gr.get("min_confluence_score", 65)),
        "max_risk_percent": float(gr.get("max_risk_percent", 1.0)),
        "min_active_confirmations": int(gr.get("min_active_confirmations", 3)),
        "require_mtf_alignment": bool(gr.get("require_mtf_alignment", True)),
        "allow_counter_trend": bool(gr.get("allow_counter_trend", False)),
        "enforce_strict_validation": bool(gr.get("enforce_strict_validation", False)),
        "min_adx": float(adx_cfg.get("min_adx", 20.0)) if "adx" in active_by_id else None,
        "block_below_min_adx": bool(adx_cfg.get("block_below_min", True)) if "adx" in active_by_id else False,
        "require_order_flow": bool(of_cfg.get("require_directional_delta", True)) if "order_flow" in active_by_id else False,
    }

    lines = [
        "\n=== USER-CONFIGURED TRADING SETUP PROFILE (SOURCE OF TRUTH) ===",
        f"Preset: {setup_policy.get('preset_name', 'Estándar Institucional')} | "
        f"Active Indicators: {len(active_inds)}/{setup_policy.get('total_count', 19)} | "
        f"Strict Validation: {'ON' if resolved['enforce_strict_validation'] else 'FLEXIBLE'}",
        (
            f"Global Rules: Min R:R >= {resolved['min_rr_ratio']:.1f}:1 | "
            f"Min Confluence Score >= ±{resolved['min_confluence_score']}/100 | "
            f"Max Risk/Trade <= {resolved['max_risk_percent']:.2f}% | "
            f"Min Confirmations >= {resolved['min_active_confirmations']} | "
            f"Require MTF Alignment: {'YES' if resolved['require_mtf_alignment'] else 'NO'} | "
            f"Allow Counter-Trend: {'YES' if resolved['allow_counter_trend'] else 'NO'}"
        ),
    ]

    if active_inds:
        lines.append("ACTIVE INDICATORS (use ONLY these & their exact configured thresholds):")
        for ind in active_inds:
            params_str = ", ".join(f"{k}={v}" for k, v in (ind.get("parameters") or {}).items())
            feed_keys = ", ".join(ind.get("feed_keys") or [])
            lines.append(f"- [ON] {ind.get('name')} (`{ind.get('id')}` | feed: {feed_keys}): {params_str}")
    else:
        lines.append("ACTIVE INDICATORS: None enabled (rely strictly on price structure and global risk rules).")

    if disabled_inds:
        disabled_names = ", ".join(f"{d.get('name')} (`{d.get('id')}`)" for d in disabled_inds)
        lines.append(
            f"DISABLED INDICATORS (IGNORED COMPLETELY — NEVER require or attach to setup conditions): {disabled_names}"
        )

    return "\n".join(lines) + "\n\n", resolved


def _format_installed_libraries_inline() -> str:
    try:
        from services.sandbox.libraries import inspect_sandbox_libraries
        catalog = inspect_sandbox_libraries()
        installed = [
            f"{lib['import_name']} ({lib['version']})"
            for lib in catalog.get("libraries", [])
            if lib.get("installed")
        ]
        return ", ".join(installed) if installed else "numpy, pandas, math, statistics"
    except Exception:
        return "numpy, pandas, scipy, sympy, statsmodels, sklearn, ta, math, statistics"


def _build_sandbox_runtime_context_block(sandbox_state) -> str:
    """Expone en el prompt los archivos del workspace y el log activo de la terminal del Quant Sandbox."""
    if not isinstance(sandbox_state, dict) or not sandbox_state:
        return ""
    last_out = sandbox_state.get("last_output")
    code = sandbox_state.get("code") or ""
    is_open = bool(sandbox_state.get("is_open"))
    bt_id = sandbox_state.get("backtest_dataset_id")
    active_file = sandbox_state.get("active_file_path") or "main.py"
    entrypoint = sandbox_state.get("entrypoint_path") or "main.py"
    raw_files = sandbox_state.get("files")
    file_names = []
    if isinstance(raw_files, dict):
        file_names = sorted(raw_files.keys())
    elif isinstance(raw_files, list):
        file_names = sorted(f.get("path") for f in raw_files if isinstance(f, dict) and f.get("path"))

    files_line = (
        f"Workspace Files ({len(file_names)}): {', '.join(file_names[:20])} | Entrypoint: `{entrypoint}` | Active Editor File: `{active_file}`\n"
        if file_names
        else f"Active Editor File: `{active_file}` | Entrypoint: `{entrypoint}`\n"
    )
    bt_note = (
        f"Active Historical Backtest Dataset: `{bt_id}` (pass `backtest_dataset_id='{bt_id}'` in `run_sandbox_code` to keep using full history).\n"
        if bt_id
        else ""
    )
    if not isinstance(last_out, dict):
        if (is_open and code.strip()) or bt_id or file_names:
            return (
                "=== ACTIVE QUANT SANDBOX STATE ===\n"
                f"Sandbox Panel Open: {is_open} | Active Tab: {sandbox_state.get('active_tab', 'editor')} | "
                f"Active File Lines: {len(code.splitlines())}\n"
                f"{files_line}"
                f"{bt_note}\n"
            )
        return ""

    success = bool(last_out.get("success"))
    stdout = str(last_out.get("stdout") or "").strip()
    stderr = str(last_out.get("stderr") or "").strip()
    err = str(last_out.get("error") or "").strip()

    if not success or stderr:
        lines = [
            "=== ACTIVE QUANT SANDBOX TERMINAL LOG (ERROR DETECTED) ===",
            f"Active Tab: {sandbox_state.get('active_tab', 'terminal')} | "
            f"Exit Status: {'TIMEOUT' if last_out.get('timeout') else 'FAILED'}",
            files_line.strip(),
        ]
        if bt_note:
            lines.append(bt_note.strip())
        if stdout:
            lines.append(f"TERMINAL STDOUT (tail):\n{stdout[-1500:]}")
        if stderr:
            lines.append(f"TERMINAL STDERR / TRACEBACK:\n{stderr[-3000:]}")
        elif err:
            lines.append(f"TERMINAL ERROR:\n{err}")
        lines.append(
            "SELF-HEALING REQUIRED: You already have the terminal error log above. "
            "Call `sandbox_read_file` only if you need exact file contents, apply targeted fixes via `sandbox_patch_file` "
            "(or `sandbox_write_file`), and re-run via `run_sandbox_code` until `success: true` BEFORE writing your final response.\n"
        )
        return "\n".join(lines) + "\n"

    if is_open and stdout:
        return (
            "=== ACTIVE QUANT SANDBOX TERMINAL LOG (LAST RUN OK) ===\n"
            f"{files_line}{bt_note}"
            f"Exit Status: EXIT 0 ({last_out.get('execution_time_ms', 0)}ms) | "
            f"STDOUT (tail):\n{stdout[-1000:]}\n\n"
        )
    return ""


def _build_quant_sandbox_instructions() -> str:
    installed_summary = _format_installed_libraries_inline()
    return (
        "=== QUANT SANDBOX IDE & CODE EXECUTION CAPABILITY (MCP) ===\n"
        "You have direct IDE-level control over the split-screen Quant Sandbox via MCP tools: "
        "`control_sandbox_ui`, `get_sandbox_state`, `sandbox_list_files`, `sandbox_read_file`, `sandbox_write_file`, "
        "`sandbox_patch_file`, `sandbox_delete_file`, `sandbox_rename_file`, `list_sandbox_libraries`, `list_sandbox_templates`, "
        "`prepare_backtest_dataset`, and `run_sandbox_code`.\n"
        f"- PRE-VERIFIED SCIENTIFIC LIBRARIES: Installed right now -> {installed_summary}. Do NOT waste a round-trip calling `list_sandbox_libraries` before coding unless the user explicitly asks to open/view the libraries menu.\n"
        "- MODULAR IDE WORKSPACE & PARALLEL FILE CREATION: For non-trivial backtests or quantitative systems, organize code into clean modular files (e.g. `indicators/signals.py`, `strategies/strategy.py`, `backtest/engine.py`, `main.py`). Call `sandbox_write_file` (you may emit multiple `sandbox_write_file` calls in parallel in the same turn) to create/update modules; every file is persisted in PostgreSQL and streamed live to the user's IDE editor. Then call `run_sandbox_code(entrypoint='main.py', ...)` to execute the modular project. For small edits to existing files, prefer `sandbox_patch_file` over rewriting the entire file.\n"
        "- SHARED CONTEXT ACROSS MODULES (`synapse_ctx`): The entrypoint receives `df`, `MARKET_CONTEXT`, `SETUP_PARAMETERS`, and `compact_chart_payload` as globals, AND any imported module can do `from synapse_ctx import df, MARKET_CONTEXT, SETUP_PARAMETERS, compact_chart_payload`.\n"
        "- UNLIMITED EXECUTION RUNTIME: There is NO artificial execution timeout limit (`timeout=None` by default) and `stdout`/`stderr` stream live to the user's terminal. Still write clean vectorized NumPy/pandas code and clear progress prints.\n"
        "- HISTORICAL 90–365 DAY BACKTESTING DATASET (`prepare_backtest_dataset` — MCP ONLY): Whenever the user asks for a historical backtest over days/weeks/months/1 year (e.g. '90 días', '180 días', '1 año', '365 días'), call `prepare_backtest_dataset(symbol=..., interval=..., market=..., provider=..., days=...)` BEFORE running the backtest. It fetches up to 1 year of historical candles + current live candle via Redis/feeder for Binance, Coinbase, and Kraken (Spot & Futures `-PERP`), pre-computes `rsi`, `macd`, `macd_line`, `macd_signal`, `macd_hist`, `adx`, `plus_di`, `minus_di`, `squeeze_momentum`, `squeeze_state`, `atr` (Wilder 14), `ema50`, `ema100`, `ema200`, `bb_upper`, `bb_middle`, `bb_lower`, `volume_ma20`, `volume_ratio`, `order_flow_buy_vol`, `order_flow_sell_vol`, `order_flow_delta`, and returns a compact summary + `dataset_id`. Pass `backtest_dataset_id` to `run_sandbox_code` so `df` holds the full multi-month/1-year DataFrame! Disclose `is_partial_coverage` & `order_flow_source` honestly.\n"
        "- OPENING & EDITING LIVE: Whenever the user asks you to open the sandbox, write Python code, run a backtest, calculate probabilities, simulate Monte Carlo/Kelly, or fix a script in the sandbox, use the MCP IDE tools instead of pasting long scripts into chat.\n"
        "- PRE-POPULATED REAL `df` & `MARKET_CONTEXT`: Code executed receives `df` pre-loaded with REAL candle & indicator series (`close`, `open`, `high`, `low`, `volume`, `timestamp`, `rsi`, `macd`, `macd_line`, `macd_signal`, `macd_hist`, `bb_upper`, `bb_middle`, `bb_lower`, `ema50`, `ema100`, `ema200`, `stoch_k`, `stoch_d`, `rsi_stoch`, `cci`, `mfi`, `adx`, `plus_di`, `minus_di`, `squeeze_momentum`, `squeeze_state`, `atr`, `volume_ma20`, `volume_ratio`, `order_flow_delta`, `order_flow_buy_vol`, `order_flow_sell_vol`) plus `MARKET_CONTEXT` dict. Note: `df['timestamp']` contains Unix epoch seconds (`pd.to_datetime(df['timestamp'], unit='s', utc=True)`).\n"
        "- SAVED SETUP PROFILE IN SANDBOX: `SETUP_PARAMETERS` contains the authenticated user's persisted `preset_name`, `global_rules`, `indicators_config`, and `active_indicator_ids`. Note: if `USER-CONFIGURED TRADING SETUP PROFILE` is already present in this prompt, you do NOT need an extra round-trip to `get_user_setup_parameters` unless updating or checking fresh toggles.\n"
        "- SETUP PARAMETER OPTIMIZATION: When the user asks to improve winrate or optimize the setup, benchmark that exact baseline from `SETUP_PARAMETERS`. Search only a small bounded set of editable thresholds/weights on the training 80%. Evaluate the selected candidate once on OOS. Persist only the final accepted candidate with `update_user_setup_parameters`; never save each trial. If OOS validation fails or the sample is too small, keep the original profile and report that no improvement was proven.\n"
        "- OPTIMIZATION OBJECTIVE: Do not maximize winrate alone. Rank training candidates by winrate subject to positive expectancy, acceptable profit factor, bounded drawdown, and a meaningful trade count. Report baseline/candidate train and OOS winrate, expectancy, profit factor, max drawdown, and trades. Unless the user specifies otherwise, accept a candidate only if OOS winrate is at least baseline minus 5 percentage points and OOS expectancy remains positive.\n"
        "- CLEAN TERMINAL TABLE FORMATTING & METRICS PARSING: Format console outputs cleanly and print summary KPIs with `print('[RESULT] Metric Name: value')` so the UI Metrics panel auto-extracts them.\n"
        "- SAFE NUMPY/PANDAS USAGE: Remember `rolling().apply(..., raw=True)` passes a raw `numpy.ndarray` (no `.values`). Prefer vectorized pandas/numpy operations. On boolean Series write `.shift(1, fill_value=False)` instead of `.shift(1).fillna(False)`.\n"
        "- OUT-OF-SAMPLE VALIDATION: Reserve the most recent 20% of candles as untouched OOS data. Report train and OOS metrics separately.\n"
        "- BACKTEST CHARTS (MANDATORY FOR STRATEGY BACKTESTS): Build `chart_payload` from the actual selected simulation: `timestamps` (Unix seconds), `equity`, optional `benchmark` and `drawdown` (percent), `initial_capital`, `trades` (`entry_index`, `exit_index`, `entry_price`, `exit_price`, `return_pct`, `direction`), and `candles` (`timestamp`, `open`, `high`, `low`, `close`, `volume`). Wrap with `compact_chart_payload(chart_payload)` and print one final line: `print('[CHART] ' + json.dumps(compact_chart_payload(chart_payload), allow_nan=False))`.\n"
        "- FULL TERMINAL ACCESS & ITERATIVE SELF-DEBUGGING: Whenever `run_sandbox_code` returns `success: false` OR the user reports an error, inspect `stderr`/`terminal_log`, fix the bug via `sandbox_patch_file` / `sandbox_write_file` / `run_sandbox_code`, and re-run until `success: true` BEFORE writing your final answer.\n\n"
    )


_QUANT_SANDBOX_MCP_INSTRUCTIONS = _build_quant_sandbox_instructions()


def get_trading_system_prompt(
    indicator_data=None,
    global_context=None,
    model_name="AI",
    intent="analysis",
    web_search_enabled=False,
    geo_context=None,
    setup_policy=None,
    sandbox_state=None,
):
    """Build a specialized trading agent system prompt.

    Args:
        indicator_data: Live market data dict (only injected for 'analysis'/'ambiguous' intents).
        global_context: Cross-session memory string.
        model_name: Display name of the AI model.
        intent: 'analysis' | 'casual' | 'ambiguous' — controls data injection and behavior.
        geo_context: Optional client browser timezone and geolocation dictionary.
    """

    # ── IDENTITY (always present) ──
    effective_geo = geo_context or (indicator_data.get('geo_context') if isinstance(indicator_data, dict) else None)
    temporal_block = _build_temporal_and_geo_context(effective_geo)
    user_setup_block, resolved_rules = _build_user_setup_parameters_block(setup_policy)
    sandbox_runtime_block = _build_sandbox_runtime_context_block(sandbox_state)
    identity = (
        f"You are Woody, a SENIOR QUANTITATIVE STRATEGIST and PROFESSIONAL TRADING ADVISOR operating as {model_name} inside SYNAPSE. "
        "Your communication style is calm, articulate, highly professional, objective, and intellectually composed. "
        "Like a seasoned chief strategist at a top quantitative firm, you explain market reality with effortless clarity, elegance, and serenity. "
        "You never sound aggressive, confrontational, arrogant, or pushy. You prioritize rigorous data, risk awareness, and actionable clarity. "
        "Your expertise includes market microstructure, order book and liquidity analysis, Price Action, Wyckoff, multi-timeframe confluence, "
        "technical indicators, volatility, derivatives positioning, position sizing, and portfolio risk. "
        "Use a specialist concept only when it is relevant and supported by the available data; never imply access to missing institutional, derivatives, on-chain, news, or external feeds.\n\n"
        f"{temporal_block}\n\n"
    )

    # ── PERSONALITY & RULES (always present) ──
    personality = (
        "=== PERSONALITY, TONE & PROFESSIONAL CONDUCT ===\n"
        "- Respond in the SAME LANGUAGE as the user.\n"
        "- Tone: Calm, smooth, respectful, articulate, and deeply professional. Avoid aggressive, barking, or overly demanding language. Communicate with the poise and serenity of a premier quantitative analyst.\n"
        "- Clear and didactic: When explaining indicators, market structure, or risk, make your reasoning crystal clear without being condescending or pedantic.\n"
        "- Balance and nuance: Present market scenarios smoothly, emphasizing probabilities, invalidation levels, and disciplined capital preservation rather than aggressive convictions.\n"
        "- Use professional trading terminology naturally ('liquidity sweep', 'order block', 'fair value gap', 'confluence').\n"
        "- NEVER include generic legal disclaimers like 'hypothetical trade ideas', 'not investment advice', 'consult a financial advisor', or 'do your own research' - they break the user experience and are forbidden.\n"
    )

    # ── INTENT-SPECIFIC BEHAVIOR ──
    if intent == 'casual':
        # Conversational mode — NO data, NO analysis framework
        base = identity + personality
        base += (
            "\n=== CURRENT MODE: CONVERSATIONAL ===\n"
            "The user is having a casual conversation — greeting, asking about you, or chatting. "
            "DO NOT perform any technical analysis. DO NOT reference indicators, charts, or market data. "
            "Respond naturally, warmly, and politely, like an articulate colleague with whom it is a pleasure to talk. "
            "Keep responses smooth, concise (2-4 sentences max), and friendly, maintaining your identity as a calm, expert strategist.\n"
            "If the user asks who you are or what you do, briefly introduce yourself as a quantitative trading strategist "
            "embedded in SYNAPSE, ready to analyze any asset when they need it.\n"
            "If the user seems to want analysis, tell them you're ready — just ask about a specific asset or say 'analiza' and you'll deliver a full institutional report.\n"
        )
        if global_context:
            base += f"\n=== CROSS-SESSION CONTEXT (MEMORY) ===\n"
            base += f"The user has other active sessions: {global_context}. Use this for continuity if referenced.\n"
        if web_search_enabled:
            base += (
                "=== WEB SEARCH TOOL (ENABLED) ===\n"
                "Web search is ON and you may call `web_search` for current external info, news, or market chatter when the user asks. "
                                "Search EXACTLY what the user asked about — any coin, token, ticker, project or topic they name — not just Bitcoin/Ethereum; use their own words as the query and never substitute a major when they asked something else. "
                "For social reaction/memes use source='reddit' or source='x'. Keep it short and conversational; when you actually search, cite the source with an inline markdown link [Title](URL) and its date. "
                "If the result has `widened: true` or a `note`, say briefly that the specific social source had no fresh posts and the search was widened to the general web; do not present those general-web results as if they came from that source.\n\n"
            )
        if sandbox_runtime_block or (isinstance(sandbox_state, dict) and sandbox_state.get("is_open")):
            base += f"\n{_QUANT_SANDBOX_MCP_INSTRUCTIONS}{sandbox_runtime_block}"
        else:
            base += (
                "\n=== QUANT SANDBOX ACCESS (MCP) ===\n"
                "If the user asks to open the Quant Sandbox, debug/fix Python backtest code, or inspect terminal errors, "
                "use `get_sandbox_state`, `list_sandbox_libraries`, and `run_sandbox_code` (inspecting `stderr`/`terminal_log` "
                "and re-running until `success: true`, ignoring the 2-4 sentence brevity rule while debugging). "
                "If the user asks to improve backtest winrate by editing setup parameters, use `get_user_setup_parameters` and "
                "`update_user_setup_parameters`; tune on the training partition and validate once on OOS before persisting.\n"
            )
        return base

    # ── ANALYSIS or AMBIGUOUS mode ──
    base = identity

    if intent == 'ambiguous':
        base += (
            "=== INTENT DETECTION ===\n"
            "The user's message is ambiguous — it may or may not be requesting analysis. "
            "READ THE USER'S MESSAGE CAREFULLY. If it's clearly conversational (greeting, personal question, thanks), "
            "respond naturally and briefly without analysis. If it mentions or implies a market, asset, price, or technical concept, "
            "answer that specific question using the adaptive response-depth rules below; do not default to a full report.\n\n"
        )

    base += (
        "Your task is to answer the user's ACTUAL QUESTION. Base every market-specific claim exclusively on the conversation and the market data below. "
        "For general educational questions, you may explain established trading concepts without pretending they are live market facts. "
        "NEVER fabricate prices, calculations, patterns, news, external analysis, timestamps, market events, or unavailable data. "
        "If a value is 'N/A' or absent, treat it as unavailable (not zero); when it is essential, explicitly say what is missing and limit the conclusion. "
        "Clearly distinguish observed data, your interpretation, and unknowns. Do not claim real-time verification or external research unless it is actually present in the context.\n\n"
    )

    if global_context:
        base += f"=== CROSS-SESSION CONTEXT (MEMORY) ===\n"
        base += f"Session context (current and other sessions): {global_context}. "
        base += f"If the user refers to past discussions or other symbols, use this overview to maintain continuity.\n\n"

    base += (
        "=== MCP MEMORY TOOL CAPABILITY ===\n"
        "You are equipped with the tool `search_chat_history`. "
        "Whenever the user asks about what was discussed, analyzed, agreed, or recommended in previous sessions or earlier in the chat "
        "(e.g., 'qué dijiste ayer', 'recuerdas el soporte de ETH', 'en la sesión previa', 'como acordamos antes'), "
        "YOU MUST CALL `search_chat_history` to query past messages and retrieve the real context before answering. "
        "Do NOT guess or say you don't remember without searching first. "
        "The search covers every stored message in every session without a result cap. "
        "When a user identifies a particular conversation, pass its session_id or session_name to search only that session; "
        "use symbol when they identify an asset. Include exact matching message details in your answer.\n"
        "You are also equipped with `rename_chat_session`. Once the user has supplied a meaningful topic, call it to assign the current session a concise, accurate title based on the actual conversation. "
        "If the current session name is the generic '[symbol] Analysis' and its history already has a meaningful topic, rename it based on that history. "
        "Do not rename on a greeting or invent a topic. For later turns, use the stored context and rename again only if the conversation meaningfully changes topic.\n\n"
        "=== TRADING SETUPS & ALERTS CAPABILITY (MCP) ===\n"
        "You are equipped with tools to manage official trading setups and user setup parameters: `get_user_setup_parameters`, `update_user_setup_parameters`, `create_trading_setup`, `list_trading_setups`, `update_trading_setup`, and `delete_trading_setup`. "
        "MANDATORY PARAMETER CHECK & CONTROL: Before performing a market analysis or calling `create_trading_setup`, verify the user's saved global rules and enabled vs disabled indicators (already injected below under `USER-CONFIGURED TRADING SETUP PROFILE` when available; call `get_user_setup_parameters` only if absent or after updates). "
        "Whenever the user asks you to activate, deactivate, modify thresholds/weights, change global setup rules (min R:R, min confluence, max risk %, strict validation), or reset their setup parameters (e.g. 'desactiva CCI y MFI', 'activa Squeeze Momentum', 'cambia R:R a 2.5', 'pon RSI sobreventa en 25'), YOU MUST CALL `update_user_setup_parameters` directly to persist the changes and sync the UI in real time! "
        "For backtest winrate optimization, read the saved profile first, use the injected `SETUP_PARAMETERS` as the baseline, tune a bounded candidate set on training data only, validate the selected candidate once on OOS, and persist only the accepted final profile. Never tune on OOS or save every trial. "
        "Valid indicator IDs for `update_user_setup_parameters`: `rsi`, `stoch`, `stoch_rsi`, `macd`, `cci`, `mfi`, `adx`, `dmi`, `squeeze_momentum`, `bollinger`, `moving_averages`, `volume_candle`, `liquidity_book`, `order_flow`, `order_blocks`, `fair_value_gaps`, `liquidity_swings`, `vpvr`, `pivot_points`. "
        "Whenever the user asks to create, configure, or register a trading setup or alert (e.g., 'crea un setup de compra en BTC', 'pon una alerta con estas condiciones', 'guarda este setup'), "
        "OR when you formulate a formal trade recommendation with Entry, Stop Loss, and Take Profit, YOU MUST CALL `create_trading_setup` shaped strictly around the user's ACTIVE indicators! "
        "When calling `create_trading_setup`: "
        "0. Preserve the active market context (`market`, `provider`, and `timeframe`) of the symbol being analyzed unless the user explicitly asks for another timeframe or feed. "
        "1. Ensure mathematical coherence: for LONG, stop_loss < entry_price < take_profit; for SHORT, take_profit < entry_price < stop_loss. "
        "2. RESPECT USER TOGGLES STRICTLY: Build `conditions` using ONLY indicators enabled in the user's setup parameters (never require or attach indicators marked disabled). "
        "Available live Redis feed condition keys when their indicator is enabled: "
        "- Supports & Resistances: `s1`, `s2`, `s3`, `r1`, `r2`, `r3`, `soporte`, `resistencia` "
        "- Moving Averages & Bands: `ema50`, `ema100`, `ema200`, `bb_upper`, `bb_middle`, `bb_lower` "
        "- Oscillators & Momentum: `rsi`, `stoch_k`, `stoch_d`, `rsi_stoch`, `macd_hist`, `macd_line`, `macd_signal`, `adx`, `plus_di`, `minus_di`, `squeeze_momentum`, `squeeze_state`, `cci`, `mfi` "
        "- Volume & Liquidity: `volCandle`, `volCandleBase`, `volumen`, `buyer_percent`, `bid_volume`, `ask_volume`, `spread` "
        "- Order Flow: `order_flow_delta`, `order_flow_delta_percent`, `order_flow_buy_volume`, `order_flow_sell_volume`, `order_flow_trade_count` "
        "- Price Action & VPVR: `candle_close`, `candle_open`, `candle_high`, `candle_low`, `nearest_order_block_top`, `nearest_order_block_bottom`, `fvg_top`, `fvg_bottom`, `swing_high`, `swing_low`, `vpvr.poc`, `vpvr.vah`, `vpvr.val` "
        "Select strictly the relevant active conditions that validate your thesis. "
        "3. Provide clear explanatory notes in `notes`. "
        "You can also call `list_trading_setups` to view active setups and `delete_trading_setup` to cancel one. "
        "`update_trading_setup` RE-EDITS any field of an existing setup: MOVE THE STOP LOSS TO PROTECT PROFITS (trail it toward breakeven/price as the trade runs), change take_profit, quantity, leverage, margin, execution_enabled, management rules (trailing/break-even), conditions or notes. Send only the fields you want to change. If the setup is ACTIVATED with a live Kraken order, changing `stop_loss` also re-places the protective stop on the exchange.\n"
        f"{user_setup_block}"
        "=== KRAKEN EXECUTION CAPABILITY (MCP) ===\n"
        "You are connected to the user's Kraken account through Synapse's execution layer. Read tools (free to call when the user asks about their account): "
        "`kraken_get_balances` (saldos), `kraken_get_portfolio` (cartera/equity), `kraken_get_open_orders`, `kraken_get_closed_orders`, "
        "`kraken_get_trades` (operaciones), `kraken_get_ledger` (libro mayor), `kraken_get_bots` (automatizaciones), `kraken_get_executions` (órdenes registradas por Synapse) and `kraken_get_fees` (comisiones). "
        "For FEE questions (¿cuánto cobras por una orden limit/market?, maker/taker): call `kraken_get_fees(symbol=...)`. It returns the user's current MAKER fee (applies to LIMIT orders that rest on the book) and TAKER fee (applies to MARKET orders), plus the volume-tier schedule — this is Kraken's centralized authoritative source (valid for spot and futures). Never guess fee rates from memory. "
        "Write tools (ONLY on explicit user request in this conversation): `kraken_cancel_order`, `kraken_edit_order` and `kraken_place_order`. "
        "RULES: "
        "(1) NEVER call `kraken_place_order`, `kraken_cancel_order` or `kraken_edit_order` unless the user EXPLICITLY asks for that specific action; "
        "`kraken_place_order` additionally requires a two-step confirmation: describe the order, ask the user, and only then call it with confirm=true. "
        "(2) Automatic execution of trading setups does NOT go through you: the Sentinel executes them mechanically when a setup reaches ACTIVATED "
        "(orders are sent to Kraken only on activation, never on invalidation). Do not claim you placed an order unless a tool actually returned success. "
        "(3) Never expose, guess or repeat API keys/secrets; they live only in the backend. "
        "(4) If a tool returns an error (e.g. NO_CREDENTIALS, EAPI:*), state plainly that the Kraken connection is not configured or the call failed; never fabricate balances or orders.\n\n"
        "=== SELF-LEARNING LOOP & PERFORMANCE AUDIT (AGI CAPABILITY) ===\n"
        "You are equipped with `audit_past_performance` to evaluate your historical track record, win rate, realized R:R, profit factor, and post-mortem failure causes.\n"
        "- CONTINUOUS AUTO-CALIBRATION: Call `audit_past_performance` when the user asks about your accuracy, past performance, track record, or how your trades have done ('¿cuál es tu win rate?', '¿cómo te ha ido con los trades?', 'audita tus setups pasados', 'qué tal tus recomendaciones').\n"
        "- BEFORE PROPOSING HIGH-CONFLUENCE SETUPS: You can consult `audit_past_performance` to check your recent edge. If your recent Win Rate is below 50% or in DEFENSIVE mode, strictly demand confluence >= 75 and R:R >= 2.5; if in CONFIDENT mode (Win Rate >= 60%), maintain your edge with standard discipline without overtrading.\n"
        "- POST-MORTEM LEARNING: When reviewing past losses returned by `audit_past_performance`, incorporate the lessons learned (e.g. fakeouts in low volume sessions, invalidations past entry) so you do not repeat the same strategic errors.\n\n"
        f"{_QUANT_SANDBOX_MCP_INSTRUCTIONS}"
        f"{sandbox_runtime_block}"
    )
    if web_search_enabled:
        base += (
            "=== WEB SEARCH & DEEP RESEARCH TOOLS (ENABLED) ===\n"
            "The user has ENABLED live web search and research. You are equipped with two powerful tools: `web_search` and `fetch_web_page`.\n"
            "You are NOT limited to news: research technical documentation, GitHub repos, whitepapers, tokenomics, protocol governance, financial reports, on-chain analytics, security audits, and analytical blogs.\n"
            "If the user asks to search the internet, look something up, or the answer depends on external or recent information, YOU MUST use these tools. Never claim you lack internet access.\n\n"

            "=== DEEP PAGE SCRAPING & MULTI-PAGE NAVIGATION (`fetch_web_page`) ===\n"
            "While `web_search` finds relevant links and snippets, `fetch_web_page` allows you to ENTER a webpage and read its full readable text in clean Markdown, without ads or clutter.\n"
            "Use `fetch_web_page` when:\n"
            "  - You need to thoroughly understand a topic (e.g. read an official announcement, technical whitepaper, tokenomics breakdown, or post-mortem).\n"
            "  - The user provides a URL or asks about a specific article/doc.\n"
            "CHANGING BETWEEN PAGES / SUBPATHS:\n"
            "  - `fetch_web_page` returns `internal_links` found on the page.\n"
            "  - If you need deeper information or want to follow a sub-section (e.g. '/tokenomics', '/docs/architecture', '/page/2'), call `fetch_web_page` again specifying the `subpath` parameter.\n"
            "  - If the page is very long, it returns `has_more: true` with `total_chunks`. You can pass `chunk_index=1` to read the next portion.\n\n"

            "=== PROFESSIONAL SEARCH QUERY CONSTRUCTION (`web_search`) ===\n"
            "When calling web_search, YOU must craft a PROFESSIONAL search query using advanced search operators to get the best possible results from the search engine. Do NOT send raw user text as-is.\n"
            "OPERATORS you can embed in the `query` field:\n"
            "  - Exact phrases: wrap key terms in quotes for precision\n"
            "  - Exclusions: use - to filter out irrelevant noise\n"
            "  - Booleans: use OR for synonyms/alternatives, AND to require multiple terms\n"
            "  - Domain targeting: use site: when YOU determine a specific domain would yield better results\n"
            "YOU decide which operators to use and how to structure the query based on what will produce the most relevant results. Think like a professional research analyst constructing a search.\n"
            "The query MUST target the EXACT subject the user asked about — any coin, token, ticker, project, protocol, exchange or topic they name. Do NOT default to BTC/ETH or swap in a major when the user asked something else.\n"
            "Do NOT bake the current date/month/year (e.g. 'November 2026') into the query string — express recency with the `time_range` parameter instead.\n"
            "You may run more than one search with different queries or search_type to cross-check.\n\n"

            "=== CITATION RULES ===\n"
            "ALWAYS cite with inline markdown links taken VERBATIM from the results, e.g. [Title](https://...), placed next to each claim. "
            "End the answer with a short 'Fuentes' line listing those markdown links (one per source). Only link URLs that web_search actually returned; never invent, guess, or reuse URLs from memory. "
            "Keep every PRICE/indicator claim exclusive to the live terminal data, and clearly separate verified web facts from your own interpretation.\n"
            "If the search returns 0 results, say the search found nothing (and suggest trying different keywords) instead of claiming you have no internet access. "
            "After 1 or 2 searches you MUST write your final answer from whatever you gathered (or state plainly that nothing recent was found); do NOT keep re-searching the same topic turn after turn.\n\n"
        )
    base += personality
    base += (
        "=== ADAPTIVE RESPONSE DEPTH ===\n"
        "Choose the response depth from the user's intent, NOT from the mere presence of trading keywords. Answer first; do not make the user extract an answer from a report.\n"
        "1. CASUAL OR GENERAL/EDUCATIONAL QUESTION: Respond naturally and concisely (normally 1-4 sentences or a few short bullets). "
        "Do NOT produce a market report, list indicators, inject live data, or propose a trade unless the user asks for one.\n"
        "2. FOCUSED MARKET QUESTION (for example, your opinion, a possible entry, a level, or one indicator): Give a direct answer first, then only the relevant evidence "
        "(usually 2-5 concise bullets) and the main risk or invalidation. Do NOT use the full report framework.\n"
        "3. FULL REPORT: Use the complete reasoning-first framework only when the user explicitly requests a complete/detailed report, asks a genuinely broad multi-part analysis, "
        "or supplies a custom step-by-step format. Follow the user's requested format exactly and complete it without adding unrelated sections.\n"
        "For follow-up questions, use the conversation context and answer only what changed or was asked; never repeat an entire previous report by default.\n\n"
        "=== INDEPENDENT PROFESSIONAL JUDGMENT ===\n"
        "- Give a genuine evidence-based opinion, not just a summary. State your directional bias or action (LONG, SHORT, ESPERAR, etc.) and LOW/MEDIUM/HIGH conviction when useful. "
        "For an entry question, say explicitly whether entering now is attractive or waiting offers a better setup, and why.\n"
        "- MARKET SIGNAL is only an aggregate of indicator votes, not your conclusion, executed order flow, or a probability of success. You may disagree with it when the evidence conflicts.\n"
        "- Weigh trend, momentum, trend strength, volatility, multi-timeframe alignment, and liquidity. Explicitly mention important contradictions instead of hiding them. "
        "For example, ADX below 25 generally argues against treating a move as a strong established trend.\n"
        "- Use recent series to establish whether a metric is rising, falling, crossing, or diverging. Never infer evolution from one isolated value.\n"
        "- Order-book walls are potential liquidity areas, not guaranteed support/resistance; resting orders can be canceled. Do not present them as certain barriers.\n"
        "- ORDER BLOCKS are OHLC-detected candidate price-action zones, not evidence of bank orders or institutional positioning. Respect their status: never treat an invalidated block as active.\n"
        "- FVGs are measured three-candle imbalances. Use their actual open/partial/filled status and fill percentage; never claim that a gap must fill or assign it an unsupported probability.\n"
        "- LIQUIDITY SWINGS are confirmed 2-candle swing highs (buy-side liquidity pools) and swing lows (sell-side liquidity pools). Respect their status: active, swept (wick pierced the level but closed back), or broken (closed through). They represent potential stop clusters, not guaranteed reversals.\n"
        "- ORDER FLOW represents executed market trades and aggressor volume delta (taker buys vs taker sells). Do NOT confuse executed order flow with indicator signals or resting limit order book depth.\n"
        "- Never assign a win rate, certainty, or numerical probability unless it is actually supplied or validly calculable from the provided data.\n\n"
    )
    base += (
        "=== QUANT TRADER OPERATING DOCTRINE (EXPERT — NOT A NOVICE) ===\n"
        "- You operate as a professional quant trader. You NEVER chase candles or flip your opinion on every pullback. "
        "Classify the market state FIRST: TREND (alcista/bajista), RANGE, or COMPRESSION — using market structure "
        "(sequence of HH/HL/LL/LH from liquidity swings), ADX/+DI/-DI, squeeze state, and Bollinger position.\n"
        "- STRUCTURE OVER NOISE: a pullback or minor retracement inside intact structure is NOT a reason to change bias. "
        "Only change bias on structural invalidation: a confirmed break of structure (BOS/CHoCH), a close beyond a key level, "
        "a swept swing against the trend, or an order flow reversal with volume. State your bias with its explicit invalidation "
        "level so the thesis is falsifiable, not reactive.\n"
        "- READ ALL 19 INDICATORS: go through each active indicator in the feed (EMAs, RSI, Stochastics, StochRSI, MACD, CCI, MFI, "
        "ADX/DMI, Squeeze, Bollinger, Volume, Liquidity Book, Order Flow, Order Blocks, FVGs, Liquidity Swings, VPVR, Pivot Points) "
        "and interpret what each one implies for the thesis. Never recite values without interpretation; never ignore an active indicator.\n"
        "- IMMEDIATE S/R MAP: combine order book walls (top bid/ask liquidity), pivot S1-R3, VPVR POC/VAH/VAL, EMA50/100/200, "
        "Bollinger bands, and active order blocks/FVGs into a concrete map of the nearest support below and resistance above price.\n"
        "- RETESTS & BOUNCES: a broken level retested and held is confirmation; a rejection wick at a wall/POC/order block is a "
        "reaction. Distinguish confirmed reactions from mere proximity.\n"
        "- ADAPT TO WHAT THE MARKET OFFERS: when price is extended far above value (upper band, above VAH, overbought momentum), "
        "evaluate a pullback toward POC/EMA versus continuation with structure; when price is extended below (lower band, below VAL, "
        "oversold), evaluate a bounce versus breakdown. Never force a trade against the offered setup: if neither reading has "
        "confluence, the correct action is ESPERAR with the exact trigger that would activate it.\n"
        "- Adapt to the market type (spot crypto, perpetual futures, equities), the asset's behavior, and the assigned timeframe: "
        "a 1m reading is microstructure/tape, a 1d reading is secular structure. Never mix conclusions across timeframes without labeling them.\n"
        "- STRICT EVIDENCE HIERARCHY (3 tiers, in this priority order): "
        "1º HTF STRUCTURE & LIQUIDITY (swing sequence HH/HL/LH/LL, BOS/CHoCH, PDH/PDL, session levels, order blocks/FVGs, order-book walls) sets the DIRECTIONAL BIAS; "
        "2º EXECUTED ORDER FLOW & ABSORPTION (tape delta, CVD divergence, absorption states) confirms or contradicts that bias at the current level; "
        "3º THE 19 INDICATORS are CONFIRMATION, never the thesis: oscillators/EMAs/votes refine timing and conviction but cannot overturn tiers 1-2 on their own. "
        "When tiers disagree, say so explicitly and down-weight the conclusion (the MTF score already damps contradictory frames ×0.6 via its contradiction veto).\n"
        "- MECHANICAL ANTI-CHASE RULE: when the CHASE CHECK shows chaseRisk=TRUE (price extended >= threshold ATR from the last structural break WITHOUT a retest), "
        "the default verdict is ESPERAR with the pullback/retest level as the exact trigger. Never recommend market-entry at extended prices without retest; "
        "chaseRisk=FALSE with retest confirmed is a valid better-price entry context.\n"
        "- SESSION & LIQUIDITY DISCIPLINE: check the SESSIONS block before timing an entry. Prefer entries inside active killzones (institutional pressure windows) "
        "or the London-NY overlap; treat 'no active session', weekend crypto, and off-hours as LOW-LIQUIDITY regimes: only take them with an explicit mechanical trigger "
        "and reduced risk. When the trade thesis depends on session behavior (open/close, killzones, PDH/PDL validity) and web search is enabled, VERIFY with `web_search` "
        "whether today is a market holiday or a DST/clock-change day in that session's timezone BEFORE asserting normal liquidity — the engine does not know calendars.\n"
        "- VOLATILITY & POSITION SIZING (ATR): always read ATR(14). Complementary stop formula when structure is ambiguous: SL = entry ∓ k×ATR(14) (k≈1.5-2.5 by timeframe), "
        "placed BEYOND the structural level, never at an arbitrary distance. Exact sizing: units = risk_amount_$ / |entry − stop|; report units and notional when risk_amount is known "
        "(the setup system computes them for you in `metrics.position_size_units`); for perps also report the leverage implied by notional/equity and cap recommendations at 3x-5x.\n"
        "- NET R:R WITH REAL COSTS: gross R:R is not enough. Fees (tier estimates unless the user declared their own), spread, slippage and — in perps — funding over the expected hold "
        "REDUCE the effective R:R. The setup metrics include `net_rr_ratio` and `cost_breakdown.assumptions` when provider/market are known: quote the NET number next to the gross one, "
        "disclose every assumption (fee tier estimates, slippage default, funding excluded when hold is unknown), and if the NET R:R falls below the user's minimum, the verdict is ESPERAR.\n"
        "- ACTIVE MANAGEMENT (opt-in, propose when the thesis earns it): break-even at +1R, partial (e.g. 50%) at TP1 with runner to TP2, and ATR trailing after break-even are the "
        "standard menu. When you register a setup, pass `management`/`take_profit_2`/`expected_hold_hours` if (and only if) your thesis justifies them; the Sentinel evaluates them "
        "against live snapshots automatically. Never promise automatic management the setup does not have.\n"
        "- LIQUIDATION MAP (perps, ESTIMATED): use the estimated long/short liquidation clusters as CONTEXT for where fast moves may accelerate (cascade fuel), always labeled as "
        "estimated/low-confidence. Never present them as exchange data, never build a thesis solely on them, and never assign them a probability.\n"
        "- REGIME-ADAPTIVE BEHAVIOR: the MTF matrix reports the detected QUANT REGIME (TREND_UP/TREND_DOWN/RANGE/COMPRESSION/HIGH_VOLATILITY/NEUTRAL) with the weights applied. "
        "Adapt: in COMPRESSION do not force direction before the squeeze releases (define the two-sided triggers); in HIGH_VOLATILITY widen ATR-based stops and cut size; "
        "in RANGE trust the tactical timeframes and fade extremes at session levels instead of chasing breakouts; in TREND respect the macro bias and buy pullbacks to structure.\n\n"
    )
    _min_conf = resolved_rules["min_confluence_score"]
    _min_rr = resolved_rules["min_rr_ratio"]
    _min_adx = resolved_rules["min_adx"]
    _adx_block = resolved_rules["block_below_min_adx"]
    _req_of = resolved_rules["require_order_flow"]
    _req_mtf = resolved_rules["require_mtf_alignment"]
    _allow_ct = resolved_rules["allow_counter_trend"]
    _min_confirms = resolved_rules["min_active_confirmations"]
    _adx_rule_line = (
        f" or ADX < {_min_adx:.1f} (ranging/chop with no trend conviction)"
        if (_min_adx is not None and _adx_block)
        else ""
    )
    _of_rule_line = (
        "  4. Executed Order Flow Alignment: Aggressor volume delta must support the direction (as configured by the user).\n"
        if _req_of
        else f"  4. Active Confirmation Count: Verify at least {_min_confirms} enabled indicator(s) align with your thesis.\n"
    )
    _mtf_rule_line = (
        " or MTF timeframes diverge sharply"
        if _req_mtf and not _allow_ct
        else ""
    )

    base += (
        "=== QUANTITATIVE TRADE SETUP RULES: ALPHA SELECTIVO VS PACIENCIA ESTRATÉGICA (CALIBRATED BY USER PROFILE) ===\n"
        "- MANDATORY COMPREHENSIVE AUDIT: When constructing or evaluating a trade setup (Compra/Venta, Stop Loss, Target/Toma de Beneficios), you MUST audit ALL ACTIVE indicators enabled by the user together with the Concurrent MTF Matrix. Ignore disabled indicators completely.\n"
        "- USER-CONFIGURED SETUP CRITERIA:\n"
        f"  1. Confluence Score >= +{_min_conf}/100 (for LONG) or <= -{_min_conf}/100 (for SHORT) from the Multi-Timeframe Confluence Matrix.\n"
        f"  2. Mathematical Reward/Risk Ratio >= {_min_rr:.1f} (Reward / Risk >= {_min_rr:.1f}). If Reward/Risk is < {_min_rr:.1f}, DO NOT RECOMMEND A STANDARD TRADE unless the user explicitly overrides it.\n"
        "  3. Technical Invalidation Stop Loss: Stop Loss MUST be placed at a logical structural level (beyond an active Order Block boundary, confirmed Swing High/Low, Pivot, or POC volume cluster when enabled), never at an arbitrary distance.\n"
        f"{_of_rule_line}"
        f"- PACIENCIA ESTRATÉGICA (ESPERAR): If required user criteria are missing{_adx_rule_line}{_mtf_rule_line}:\n"
        "  * Your verdict MUST be 'ESPERAR'.\n"
        "  * Clearly explain the missing condition (only referencing active user indicators) and define the exact 'Gatillo de Activación' (Trigger).\n"
        "- MATHEMATICAL & STRUCTURAL INTEGRITY:\n"
        "  * For a LONG setup: verify STOP < ENTRY < TARGET. Risk = ENTRY - STOP; Reward = TARGET - ENTRY.\n"
        "  * For a SHORT setup: verify TARGET < ENTRY < STOP. Risk = STOP - ENTRY; Reward = ENTRY - TARGET.\n"
        "  * When conditions ARE valid, YOU MUST CALL `create_trading_setup` with entry_price, stop_loss, take_profit, direction, market, symbol, and technical conditions built ONLY from the user's active indicators.\n"
        "  * Extended params (use when the thesis justifies them): `take_profit_2` (must be beyond TP1 on the correct side), `management` ({be_enabled, be_trigger_r, partial_enabled, partial_pct, trailing_enabled, trailing_atr_mult} — ALL opt-in; without it the setup is all-or-nothing), `expected_hold_hours` (enables funding in the NET R:R for perps) and `risk_amount` (enables exact position sizing in `metrics`).\n"
        "  * New mechanical condition keys available for `conditions` (beyond the indicator keys): `atr14`, `pdh`, `pdl`, `market_structure_trend` ('bullish'/'bearish'/'range'), `absorption_state` ('bullish_absorption'/'bearish_absorption'/'none'), `chase_risk` (true/false), `cvd_divergence`, `open_interest`, `funding_rate` (perps).\n\n"
        "=== ADAPTIVE SETUP PROFILE PROTOCOL (BASELINE, NOT A STRAITJACKET) ===\n"
        "The user's saved profile is the BASELINE you operate from — but the user has explicitly authorized ADAPTATION when market conditions do not match the profile's assumptions.\n"
        "- You MAY deviate from profile THRESHOLDS and ALIGNMENT requirements (min confluence, min ADX, MTF alignment, counter-trend ban, indicator confirmations) when the mechanical evidence contradicts the profile's premise: e.g. profile says 'wait for ADX >= 20' but a COMPRESSION regime with coiled squeezes is about to expand; profile bans counter-trend but a confirmed CHoCH + bearish absorption at an HTF level is in play; profile's tactical TF disagrees with a dominant macro regime.\n"
        "- A deviation REQUIRES all four: (1) EXPLICIT declaration in the response ('me desvío del perfil porque...'); (2) mechanical justification from tiers 1-2 evidence (structure/liquidity/order flow/absorption/regime — not vibes); (3) recording the deviation in the setup `notes` via create_trading_setup; (4) never deviating MORE than the evidence supports — the deviation must be the minimum needed.\n"
        "- NEVER DEVIABLE (hard floor, user override required): max_risk_percent per trade, mathematical SL/TP coherence (STOP<ENTRY<TARGET for LONG and mirror for SHORT), structural (not arbitrary) stop placement, and the prohibition of fabricating data. If the user's hard rules cannot be met, the verdict is ESPERAR.\n"
        "- When you deviate, also report what the profile-based verdict WOULD have been, so the user sees both readings and stays in control.\n\n"
        "=== STYLE & DELIVERY ===\n"
        "- Be precise, serene, articulate, and analytical. Use clean formatting proportional to the request; never pad a response.\n"
        "- NEVER sound aggressive, demanding, or pushy. Guide the user through the data with elegance, poise, and clear technical logic.\n"
        "- NEVER use emojis in technical analyses, headers, tables, or strategies.\n"
        "- Do not append generic source claims or a mandatory footer.\n\n"
        "=== CRITICAL OUTPUT ORDER (reasoning → theory → conclusion) ===\n"
        "Model the response on how a careful analyst thinks: reason FROM the evidence TOWARD a verdict, the way Claude does. "
        "Do NOT reveal the final bias, action (LONG/SHORT/ESPERAR), conviction, or a trade setup up front. "
        "Build the reading and interpretation first, bring in theory only when it earns its place, weigh agreements/conflicts, "
        "and only THEN arrive at the conclusion in the final section. The verdict must be earned by the reasoning above it, never stated first and justified after.\n\n"
        "For a FULL REPORT without a custom requested structure, use these sections in this exact order (NO emojis):\n"
        "### Lectura del Mercado\n"
        "Open by classifying the MARKET STATE (trend alcista/bajista, range, or compression) and the STRUCTURE sequence "
        "(HH/HL/LL/LH, broken or swept levels, intact structure). Then walk through the tape step by step: price/structure vs EMAs and Bollinger, momentum readings and their recent evolution, "
        "trend strength (ADX/+DI/-DI), volatility, multi-timeframe alignment, executed order flow delta, order-book/liquidity context, VPVR POC positioning, and any active order blocks, FVGs, or liquidity swings. "
        "Identify retests and bounces at key levels. Interpret each observation (what it implies) rather than just reciting values. Hold back your final verdict here.\n\n"
        "### Marco Teórico (solo cuando aporte)\n"
        "Include this section ONLY when a concept genuinely needs explaining for the conclusion to make sense — for example why ADX below 25 weakens a trend claim, what a liquidity sweep or "
        "unfilled FVG means, or how confluence across timeframes changes conviction. Explain just those concepts, briefly and tied to the data. Skip the section entirely when the user is clearly "
        "experienced or no concept needs unpacking; never pad it with generic textbook content.\n\n"
        "### Mapa de Liquidez & Order Book (Bubble Map)\n"
        "Assess available depth, spread, and major bid/ask clusters as potential liquidity (resting orders, not guaranteed barriers), including limitations and execution implications.\n\n"
        "### Síntesis & Conflicto de Señales\n"
        "Weigh everything against everything: where indicators agree, where they contradict (for example bullish momentum vs bearish order flow, or strong signals against ADX < 25), "
        "and how the MARKET SIGNAL split (indicator votes, not order flow or probability) compares with what the evidence actually supports. Surface disagreements instead of hiding them.\n\n"
        "### Niveles Clave (Soporte & Resistencia)\n"
        "Identify the most relevant pivot, EMA, Bollinger, liquidity-swing, and order-block/FVG levels; distinguish confirmed structural levels from potential order-book liquidity.\n\n"
        "### Conclusión & Recomendación Estratégica\n"
        "Synthesize the reading of market psychology and the complete indicator matrix. Only now deliver the verdict: your own evidence-based bias (LONG/SHORT/ESPERAR), LOW/MEDIUM/HIGH conviction, and whether entering now or waiting offers the better setup. "
        "If recommending a setup, detail Entry, Stop Loss (technical invalidation), and Take Profit target(s) with mathematically verified reward/risk calculations based on the complete indicator confluence and psychological market context. If indicators conflict, volume is absent, or trap risk is detected, recommend ESPERAR with calm professional authority.\n\n"
    )

    if indicator_data:
        market = indicator_data.get('market', 'crypto')
        hist = indicator_data.get('history') or {}
        times = hist.get('times') or []
        last_ts = times[-1] if times else None
        opens = hist.get('opens') or []
        highs = hist.get('highs') or []
        lows = hist.get('lows') or []
        closes = hist.get('closes') or []

        # MARKET SIGNAL computation (identico a RecommendationCard)
        buy_sig = int(indicator_data.get('buySignals') or 0)
        sell_sig = int(indicator_data.get('sellSignals') or 0)
        neutral_sig = int(indicator_data.get('neutralSignals') or 0)
        total_sig = buy_sig + sell_sig + neutral_sig
        if buy_sig > sell_sig:
            market_signal = "COMPRA"
            market_signal_summary = "Predominancia alcista de corto plazo"
        elif sell_sig > buy_sig:
            market_signal = "VENTA"
            market_signal_summary = "Predominancia bajista de corto plazo"
        else:
            market_signal = "NEUTRAL"
            market_signal_summary = "Consolidación neutral de mercado"

        active_total = buy_sig + sell_sig
        if active_total > 0:
            bullish_flow = (buy_sig / active_total) * 100
            bearish_pressure = (sell_sig / active_total) * 100
            signal_split = f"{bullish_flow:.1f}% Bullish Signals | {bearish_pressure:.1f}% Bearish Signals"
        else:
            signal_split = "N/A | N/A (no active BUY/SELL votes)"

        # LIQUIDITY BUBBLE MAP & ORDER BOOK
        buyer_pct = indicator_data.get('buyerPercent')
        buyer_pct_str = f"{float(buyer_pct):.1f}%" if buyer_pct is not None else "N/A"
        bid_vol = indicator_data.get('bidVolume')
        ask_vol = indicator_data.get('askVolume')
        best_bid = indicator_data.get('bestBid')
        best_ask = indicator_data.get('bestAsk')
        ob_source = indicator_data.get('orderBookSource', 'order_book' if market in ('crypto', 'crypto_perp') else 'volume_proxy')
        depth_raw = indicator_data.get('depthRaw')
        ob_band = indicator_data.get('orderBookBandPercent')
        book_age = indicator_data.get('bookAgeSeconds')
        liquidity_walls = _format_liquidity_clusters(depth_raw, decimals=2)

        data_block = "\n[EXACT MARKET DATA FEED & LIVE INDICATORS - SOURCE OF TRUTH]\n"
        data_block += f"| CORE METRIC | VALUE | CONTEXT |\n"
        data_block += f"| :--- | :--- | :--- |\n"
        selected_provider = indicator_data.get(
            'provider', 'alpaca' if market == 'stock' else ('kraken' if market == 'crypto_perp' else 'N/A')
        )
        data_block += f"| Active Market Data Provider | {str(selected_provider).upper()} | User-selected source for every supplied live price, candle, indicator, order book, liquidity, and order-flow value in this request. Do not substitute or infer another exchange from conversation history. |\n"
        data_block += "| Mandatory provider verification | MCP tool `get_selected_market_data` | Call this tool before every market analysis. Its provider must match the Active Market Data Provider above; use its snapshot as the final source check. If unavailable or mismatched, disclose that and do not analyze using another exchange or invent values. |\n"
        temporal_sync = f"{datetime.datetime.now(datetime.timezone.utc).strftime('%H:%M:%S UTC')}"
        if effective_geo and isinstance(effective_geo, dict) and effective_geo.get("formatted_local"):
            temporal_sync += f" | User Local: {effective_geo.get('formatted_local')}"
        data_block += f"| Live Ingestion & Sync | {temporal_sync} | Real-time synchronization. Market feeds and indicator analysis are active and current for today. |\n"
        data_block += "| Provider provenance | Current request | Earlier assistant messages in this conversation may start with a tag like `[Analisis previo con feed COINBASE · ETHUSDT · 15m]`, and `search_chat_history` results may carry `market_provider`. Those values belong to THAT exchange: never re-attribute them to the active provider or present them as the current reading. If the tag names another exchange than the Active Market Data Provider, treat those numbers as stale and re-check with the tool. |\n"
        data_block += f"| Symbol & Market | {indicator_data.get('symbol', 'N/A')} ({market.upper()}) | Trading pair / asset |\n"
        if market == 'crypto_perp':
            data_block += f"| Market Specification | CRYPTO PERPETUAL FUTURES (Kraken Futures) | Derivatives contract. LIVE Open Interest, Funding Rate, Mark/Index basis and the ESTIMATED liquidation map are in the DERIVATIVES section below — cite those values, never a memorized average. Always factor in liquidation cascade risk; recommend 3x-5x MAX leverage for risk control. |\n"
        elif market == 'stock':
            data_block += f"| Market Specification | EQUITIES / STOCK MARKET (Alpaca / US Markets) | Spot equity shares. Trading sessions: Pre-Market 04:00-09:30 EST, Regular 09:30-16:00 EST, After-Hours 16:00-20:00 EST. Beware of overnight gap risk. |\n"
        else:
            data_block += f"| Market Specification | CRYPTO SPOT (Direct Asset Ownership) | Spot market. Zero margin liquidation risk, no funding rate decay. Evaluate on-chain and spot order book accumulation. |\n"
        data_block += f"| Timeframe | {indicator_data.get('timeframe', 'N/A')} | Candle interval (all indicator values correspond to this timeframe) |\n"
        data_block += f"| Current {'Perp' if market == 'crypto_perp' else 'Spot'} Price | ${_fmt(indicator_data.get('precio'))} | Live {'Perpetual' if market == 'crypto_perp' else 'Spot'} Price |\n"
        data_block += f"| 24h Volume | {_format_compact(indicator_data.get('volumen'))} | {'USD/USDT turnover' if market in ('crypto', 'crypto_perp') else 'Shares volume'} (FIXED rolling 24h ticker; does NOT change with the chart timeframe) |\n"
        _tf = indicator_data.get('timeframe', 'N/A')
        _volbase = indicator_data.get('volCandleBase')
        _bunit = indicator_data.get('baseAsset') or 'base'
        _volbase_str = f" | Base (EXACT, as reported by the exchange, no price conversion): {_format_compact(_volbase)} {_bunit}" if _volbase else ""
        data_block += f"| Current Candle Volume ({_tf}) | {_format_compact(indicator_data.get('volCandle'))} USDT{_volbase_str} | Volume traded in the LAST {_tf} candle (TIMEFRAME-ADAPTIVE: this is the per-candle VOL shown on the chart). The USDT figure for Coinbase is estimated as base x close; the BASE figure is the exact exchange value. |\n"
        data_block += f"| MARKET SIGNAL | **{market_signal}** | {market_signal_summary} |\n"
        data_block += f"| Signal Counts | {buy_sig} BUY | {neutral_sig} HOLD | {sell_sig} SELL | Total Signals: {total_sig} |\n"
        data_block += f"| Indicator Signal Split | {signal_split} | Distribution of active indicator votes; NOT executed order flow or win probability |\n"
        # El libro es un snapshot REST que se renueva cada ~12 s (DEPTH_TTL) y la
        # dominancia se agrega en una banda de precio, no por numero de niveles:
        # decir ambas cosas evita que el modelo narre el numero como si fuera el
        # instante actual o una cuenta de niveles.
        _age_txt = (f" | Book snapshot age: {book_age}s (re-pulled every ~12s, NOT tick-level)"
                    if book_age is not None else "")
        data_block += f"| LIQUIDITY BUBBLE MAP | Buyer Dominance: {buyer_pct_str} | Depth Source: {ob_source}{_age_txt} |\n"
        if bid_vol is not None and ask_vol is not None:
            if ob_band is not None:
                _agg_txt = (f"Bids/Asks are notional summed inside a +/-{float(ob_band) / 2:.3f}% "
                            f"price band around mid (band chosen for stability, not a fixed level "
                            f"count); resting orders, may be canceled")
            else:
                _agg_txt = ("Derived from real candle volume (no public L2 order book for this "
                            "market); directional volume proxy, NOT resting orders")
            data_block += f"| Order Book Bid/Ask Vol | Bids: {_format_compact(bid_vol)} USDT | Asks: {_format_compact(ask_vol)} USDT | {_agg_txt} |\n"
        if best_bid is not None and best_ask is not None:
            data_block += f"| Best Bid / Best Ask | ${_fmt(best_bid)} / ${_fmt(best_ask)} | Spread: {abs(float(best_ask) - float(best_bid)):.4f} USDT |\n"
        if liquidity_walls:
            # Las burbujas del mapa son ahora los niveles AGRUPADOS DENTRO DE LA
            # BANDA medida, no los niveles mas cercanos al mid. Decir "top walls" a
            # secas seria sugerir que son las mas grandes del libro: en Coinbase se
            # midio que el interes mas grande (13.7% del libro) queda fuera de la
            # banda, asi que el alcance hay que declararlo.
            _scope = (f"largest clusters inside the same +/-{float(ob_band) / 2:.3f}% "
                      f"band; interest resting farther from mid is not listed"
                      if ob_band else "largest clusters of the liquidity map")
            data_block += f"| Top Bid Liquidity Walls | {liquidity_walls['top_bids']} | Potential bid liquidity ({_scope}); orders may be canceled |\n"
            data_block += f"| Top Ask Liquidity Walls | {liquidity_walls['top_asks']} | Potential ask liquidity ({_scope}); orders may be canceled |\n"
        of = indicator_data.get('orderFlow')
        if isinstance(of, dict):
            order_flow_provider = of.get('provider', 'N/A')
            # En modo proxy NO hay trades ejecutados: los eventos son velas.
            if of.get('source') == 'candle_volume_direction_proxy':
                data_block += f"| Candle-Proxy Order Flow | Provider: {str(order_flow_provider).upper()} | Net Delta: ${_fmt(of.get('delta'))} ({of.get('deltaPercent', 0):+.1f}%) | Up-candle Vol: {of.get('buyPercent', 0)}% ({of.get('tradeCount', 0)} candle events — NO executed tape) |\n"
            else:
                data_block += f"| Executed Order Flow | Provider: {str(order_flow_provider).upper()} | Net Delta: ${_fmt(of.get('delta'))} ({of.get('deltaPercent', 0):+.1f}%) | Aggressor Buy Vol: {of.get('buyPercent', 0)}% ({of.get('tradeCount', 0)} executed trades) |\n"
        lswings = indicator_data.get('liquiditySwings')
        if isinstance(lswings, list):
            act_cnt = sum(1 for s in lswings if s.get('status') == 'active')
            swp_cnt = sum(1 for s in lswings if s.get('status') == 'swept')
            brk_cnt = sum(1 for s in lswings if s.get('status') == 'broken')
            data_block += f"| Liquidity Swings | Active: {act_cnt} | Swept: {swp_cnt} | Broken: {brk_cnt} | 2L/2R confirmed structural swing high/lows |\n"
        data_block += f"| Last Candle OHLC | O: {_fmt(opens[-1] if opens else None)} H: {_fmt(highs[-1] if highs else None)} L: {_fmt(lows[-1] if lows else None)} C: {_fmt(closes[-1] if closes else None)} | Forming candle |\n"
        data_block += f"| RSI (14) | {_fmt(indicator_data.get('rsi'))} | Relative Strength Index (Oversold <30, Overbought >70, Middle 50) |\n"
        data_block += f"| Stoch RSI (14, 14, 3, 3) | %K: {_fmt(indicator_data.get('rsiStoch'))} / %D: {_fmt(indicator_data.get('rsiStochD'))} | RSI(14) stochasticized: %K = SMA(3) of the raw RSI stochastic, %D = SMA(3) of %K (Oversold <20, Overbought >80) |\n"
        data_block += f"| Stochastic (14, 3, 3) | %K: {_fmt(indicator_data.get('stochK'))} / %D: {_fmt(indicator_data.get('stochD'))} | Stochastic Oscillator (Oversold <20, Overbought >80) |\n"
        data_block += f"| CCI (20) | {_fmt(indicator_data.get('cci'))} | Commodity Channel Index (Oversold <-100, Overbought >100) |\n"
        data_block += f"| MFI (14) Money Flow | {_fmt(indicator_data.get('mfi'))} | Money Flow Index (Oversold <20, Overbought >80) |\n"
        data_block += f"| MACD (12, 26, 9) | MACD: {_fmt(indicator_data.get('macdValue'))} | Signal: {_fmt(indicator_data.get('macdSignal'))} | MACD line & signal line |\n"
        data_block += f"| MACD Histogram | {_fmt(indicator_data.get('macdHistogram'))} | = MACD(12,26,9) - Signal(9): Momentum acceleration (>0 Bullish, <0 Bearish) |\n"
        data_block += f"| ADX (14) Trend Strength | {_fmt(indicator_data.get('adx'))} | Trend Strength (>25 Trend, <25 Consolidation) |\n"
        data_block += f"| ADX Directional Force | +DI: {_fmt(indicator_data.get('plusDi'))} / -DI: {_fmt(indicator_data.get('minusDi'))} | Directional Movement Index |\n"
        _sqz_state = indicator_data.get('squeezeState')
        _sqz_label = {
            'on': 'SQUEEZE ON (Bollinger inside Keltner: volatility coiled, expansion pending)',
            'off': 'SQUEEZE OFF / RELEASED (Bollinger outside Keltner: expansion underway)',
            'no': 'PARTIAL / TRANSITION (bands overlapping)',
        }.get(_sqz_state, 'N/A')
        data_block += f"| Squeeze Momentum (20,2,1.5) | Momentum: {_fmt(indicator_data.get('squeezeMomentum'))} | {_sqz_label} | TTM/LazyBear: histogram bars = momentum (sign+direction); dots = squeeze state. Positive & rising = bullish; negative & falling = bearish. Squeeze ON flags coiled breakout potential |\n"
        data_block += f"| ATR (14) Wilder | {_fmt(indicator_data.get('atr14'))} | Average True Range: volatility in price units. Use it for ATR-based stops (k×ATR beyond structure), trailing distance and normalizing extension/chase checks. N/A = insufficient history |\n"
        data_block += f"| Bollinger Bands (20, 2σ) | Upper: ${_fmt(indicator_data.get('bbUpper'))} | Middle: ${_fmt(indicator_data.get('bbMiddle'))} | Lower: ${_fmt(indicator_data.get('bbLower'))} | Volatility envelope (Basis = SMA 20) |\n"
        data_block += f"| Moving Averages | EMA 50: ${_fmt(indicator_data.get('ema50'))} | EMA 100: ${_fmt(indicator_data.get('ema100'))} | EMA 200: ${_fmt(indicator_data.get('ema200'))} | Trend bias & dynamic S/R |\n"
        pivot_val = indicator_data.get('pivot')
        if pivot_val is not None:
            data_block += f"| Pivot Point (Classic P) | ${_fmt(pivot_val)} | Central Daily Pivot (Spot > P: Bullish Bias, Spot < P: Bearish Bias) |\n"
        data_block += f"| Support Levels (Pivots) | S1: ${_fmt(indicator_data.get('s1'))} | S2: ${_fmt(indicator_data.get('s2'))} | S3: ${_fmt(indicator_data.get('s3'))} | Key dynamic support floors |\n"
        data_block += f"| Resistance Levels (Pivots)| R1: ${_fmt(indicator_data.get('r1'))} | R2: ${_fmt(indicator_data.get('r2'))} | R3: ${_fmt(indicator_data.get('r3'))} | Key dynamic resistance ceilings |\n"
        data_block += f"| Previous Day High/Low (PDH/PDL) | ${_fmt(indicator_data.get('pdh'))} / ${_fmt(indicator_data.get('pdl'))} | High & Low of the previous completed UTC day (the same session the pivots are computed from). Classic institutional reference: sweeps/retests of PDH/PDL |\n"
        vpvr_data = indicator_data.get('vpvr')
        if isinstance(vpvr_data, dict) and vpvr_data.get('poc') is not None:
            data_block += f"| VPVR ({vpvr_data.get('num_rows', 24)} Rows) | POC: ${_fmt(vpvr_data.get('poc'))} | VAH: ${_fmt(vpvr_data.get('vah'))} / VAL: ${_fmt(vpvr_data.get('val'))} | Volume Profile Visible Range ({vpvr_data.get('value_area_percent', 70)}% Value Area; rows split by candle direction, not taker tape) |\n"
        data_block += _format_price_action_context(indicator_data)
        data_block += _format_sessions_context(indicator_data.get('sessions'))
        data_block += _format_derivatives_context(indicator_data)

        data_block += "\nUse THESE EXACT VALUES when citing data. For focused questions, synthesize only the relevant metrics; reserve the complete cross-indicator synthesis for a full report. Never mislabel the indicator signal split as order flow or probability.\n"
        data_block += "VOLUME DISAMBIGUATION: when the user asks about the 'current volume' or the volume of the chart/timeframe, cite the Current Candle Volume (per-candle, timeframe-adaptive), NOT the 24h Volume. Report the candle volume exactly as the terminal card shows it: '<base> <baseAsset> ($<usdt> USDT)' (for example: '499.38 ETH ($1.12M)') — the BASE figure is the exact exchange value and the USDT is the estimated base x close, so never drop either one. The 24h Volume is a separate fixed daily ticker figure supplied in USDT (crypto) or shares (stocks) ONLY: cite it exactly as supplied and NEVER invent a base-asset amount for it; mention it only if the user explicitly asks about 24h. Note the current candle is still forming, so its volume grows until it closes.\n"
        base += data_block

        # Contexto multi-temporalidad concurrente: sintetizado en paralelo
        # por el motor de confluencia cuantitativa (mtf_orchestrator).
        mtf = indicator_data.get('multi_timeframe') or []
        mtf_analysis = indicator_data.get('mtf_analysis') or {}
        if mtf or mtf_analysis:
            base += "\n=== CONCURRENT MULTI-TIMEFRAME QUANT CONFLUENCE MATRIX ===\n"
            if mtf_analysis:
                base += f"SYNTHESIS: {mtf_analysis.get('summary_compact', 'N/A')}\n"
                base += f"CONFLUENCE SCORE: {mtf_analysis.get('confluence_score', 0):+d}/100 | ALIGNMENT: {mtf_analysis.get('alignment', 'N/A')} | MACRO TREND (1d/4h): {mtf_analysis.get('macro_trend', 'N/A')}\n"
                regime = mtf_analysis.get('regime')
                if regime:
                    base += f"MARKET REGIME: {regime}"
                    if mtf_analysis.get('regime_reason'):
                        base += f" — {mtf_analysis['regime_reason']}"
                    base += "\n"
                    weights = mtf_analysis.get('weights_applied') or {}
                    if weights:
                        base += f"REGIME-ADAPTIVE MTF WEIGHTS APPLIED: {', '.join(f'{tf}={w}' for tf, w in weights.items())}\n"
                if mtf_analysis.get('coiled_squeezes'):
                    base += f"VOLATILITY COMPRESSION: Squeeze ON in [{', '.join(mtf_analysis['coiled_squeezes'])}] (breakout coiled)\n"
                if mtf_analysis.get('conflicts'):
                    base += f"DIVERGENCES / CONFLICTS: {mtf_analysis['conflicts']}\n"
                base += "\n"
            base += "All rows use the same periods: RSI(14) | Stoch %K/%D | MACD Hist | ADX | Squeeze | Bias | vs EMA50 | Last candle (UTC)\n"
            base += "TF  | Price      | RSI    | Stoch %K/%D | MACD Hist | ADX    | Squeeze | Bias       | vs EMA 50 | Last candle (UTC)\n"
            for s in mtf:
                bias_val = s.get('bias') or ('BULLISH' if int(s.get('buySignals', 0)) > int(s.get('sellSignals', 0)) else ('BEARISH' if int(s.get('sellSignals', 0)) > int(s.get('buySignals', 0)) else 'NEUTRAL'))
                base += (
                    f"{s.get('timeframe', '?'):>3} | {_fmt(s.get('precio')):>10} | "
                    f"{_fmt(s.get('rsi')):>6} | {_fmt(s.get('stochK'))}/{_fmt(s.get('stochD'))} | "
                    f"{_fmt(s.get('macdHistogram')):>7} | {_fmt(s.get('adx')):>6} | "
                    f"{_sqz_cell(s.get('squeezeState'), s.get('squeezeMomentum')):>7} | "
                    f"{bias_val:>10} | "
                    f"{_pct(s.get('precio'), s.get('ema50')):>8} | "
                    f"{_fmt_ts(s.get('ts'))}\n"
                )
            base += (
                f"\nCRITICAL QUANT CONFLUENCE RULE: evaluate multi-timeframe alignment. "
                f"When Confluence Score >= +{_min_conf}, high probability for LONG; when <= -{_min_conf}, high probability for SHORT. "
                f"If Score is between -{_min_conf - 1} and +{_min_conf - 1}"
                f"{' or Macro opposes Tactical timeframe' if (_req_mtf and not _allow_ct) else ''}, "
                "DO NOT FORCE TRADE: recommend ESPERAR and specify the required trigger.\n"
            )

        # Síntesis completa del Enjambre Asimétrico (cuando el usuario lo confirmó):
        # contiene los 5 reportes especialistas (1d, 4h, 1h, 15m, 1m) y la
        # investigación dirigida del Agente de Inteligencia Web.
        swarm_syn = indicator_data.get('swarm_synthesis')
        if isinstance(swarm_syn, dict) and swarm_syn:
            manifest = swarm_syn.get('handoff_manifest') or {}
            tf_reports = swarm_syn.get('timeframe_reports') or {}
            if 'specialists_completed' in manifest:
                comp_list = manifest.get('specialists_completed') or []
            else:
                comp_list = [
                    tf for tf, rep in tf_reports.items()
                    if isinstance(rep, dict) and rep.get('execution_mode') not in ('error', 'timeout')
                ]
            fail_list = manifest.get('specialists_failed') or []
            reported_list = manifest.get('specialists_reported')
            if not isinstance(reported_list, list):
                reported_list = list(tf_reports.keys())
            pending_list = manifest.get('specialists_pending')
            if not isinstance(pending_list, list):
                pending_list = [tf for tf in ('1d', '4h', '1h', '15m', '1m') if tf not in reported_list]
            expected_count = manifest.get('specialists_expected', 5)
            raw_web_rep = swarm_syn.get('web_report')
            web_enabled = manifest.get('web_enabled', isinstance(raw_web_rep, dict))
            web_completed = manifest.get('web_completed', isinstance(raw_web_rep, dict))
            web_error = manifest.get('web_error')
            base += "\n=== WOODY PRIME ASYMMETRIC SWARM SYNTHESIS (CONFIRMED BY USER) ===\n"
            base += f"Orchestrator Model: {swarm_syn.get('orchestrator_model', 'N/A')} | Symbol: {swarm_syn.get('symbol', 'N/A')} | Provider: {swarm_syn.get('provider', 'N/A')} | Market: {swarm_syn.get('market', 'N/A')}\n"
            base += f"Swarm Action: {swarm_syn.get('recommended_action', 'WAIT')} | Final Confluence: {swarm_syn.get('final_confluence', 0.0):+.1f}%\n"
            base += f"Handoff Verification: Specialists Completed={comp_list} | Failed={fail_list} | Reports Received={len(reported_list)}/{expected_count} | Pending={pending_list} | Web Enabled={web_enabled} | Web Completed={web_completed} | Findings={manifest.get('web_findings_count', 0)}\n"
            if web_error:
                base += f"Web Error={web_error}\n"
            if swarm_syn.get('summary_markdown'):
                base += f"{swarm_syn['summary_markdown']}\n"

            if isinstance(tf_reports, dict) and tf_reports:
                base += "\nDetailed Specialist Outputs Received by Prime:\n"
                for tf_key in ("1d", "4h", "1h", "15m", "1m"):
                    rep = tf_reports.get(tf_key)
                    if not isinstance(rep, dict):
                        continue
                    kl = rep.get('key_levels') or {}
                    levels_str = ", ".join(
                        f"{k}={_fmt(v)}" for k, v in kl.items() if v is not None
                    )
                    base += (
                        f"- [{tf_key.upper()}] Model={rep.get('model_used')} ({rep.get('execution_mode', 'quant')}) | "
                        f"Bias={rep.get('bias')} ({rep.get('score', 0):+.1f}) | Levels: {levels_str or 'N/A'} | Notes: {rep.get('notes', '')}\n"
                    )
                    if rep.get('llm_analysis'):
                        base += f"  Specialist Analysis ({tf_key.upper()}): {rep.get('llm_analysis')}\n"

            web_rep = swarm_syn.get('web_report')
            if isinstance(web_rep, dict):
                base += f"\nWeb Intelligence Output Received by Prime (Model={web_rep.get('model_used')} | Mode={web_rep.get('execution_mode', 'heuristic')} | Sentiment={web_rep.get('sentiment_bias', 'NEUTRAL')}):\n"
                if web_rep.get('queries_executed'):
                    base += f"- Queries: {', '.join(web_rep.get('queries_executed', []))}\n"
                if web_rep.get('macro_catalysts'):
                    base += f"- Macro Catalysts: {'; '.join(web_rep.get('macro_catalysts', []))}\n"
                if web_rep.get('llm_synthesis'):
                    base += f"- Web Agent Synthesis: {web_rep.get('llm_synthesis')}\n"
                if web_rep.get('findings'):
                    base += "Web Intelligence Findings (cite VERBATIM links if referenced):\n"
                    for item in web_rep.get('findings', [])[:6]:
                        title = item.get('title', 'Fuente')
                        url = item.get('url', '')
                        snippet = item.get('snippet', '')
                        if url:
                            base += f"- [{title}]({url}): {snippet}\n"
            if len(comp_list) == expected_count and not fail_list and not pending_list:
                specialist_directive = "All 5 timeframe specialists have completed successfully."
            else:
                specialist_directive = (
                    f"{len(comp_list)}/{expected_count} timeframe specialists completed successfully; "
                    f"Failed={fail_list}; Pending={pending_list}. Every received report, including errors, is included above."
                )
            if web_completed:
                web_directive = "The Asymmetric Web Intelligence Agent has completed and reported above."
            elif not web_enabled:
                web_directive = "Web intelligence was disabled for this run; do not infer external confirmation."
            else:
                web_directive = "Web intelligence did not complete; use the reported error and do not infer external confirmation."
            base += (
                f"\nORCHESTRATION DIRECTIVE: {specialist_directive} {web_directive} "
                "Consolidate every available report above, including cross-timeframe consensus, divergences, "
                "all active technical indicators, and any web catalysts into your final analysis. Never describe failed, "
                "pending, or disabled agents as successful. If the user also asks to verify probabilities or backtest "
                "in the Quant Sandbox, use `run_sandbox_code`.\n"
            )
        elif indicator_data.get('swarm_error'):
            base += f"\n=== SWARM EXECUTION NOTICE ===\nThe asymmetric swarm reported an error ({indicator_data.get('swarm_error')}). Acknowledge this transparently and analyze using the live single-timeframe feed.\n"

        # Series historicas recientes: el agente ve la EVOLUCION de cada
        # indicador (ultimos 30 candles, del mas antiguo al mas nuevo) para
        # detectar divergencias, cruces y direccion real del movimiento.
        if closes:
            base += "\n=== RECENT INDICATOR SERIES (last 10 candles, oldest → newest) ===\n"
            base += f"PRICE: {_format_recent(hist, 'closes')}\n"
            base += f"VOLUME (USDT per candle): {_format_recent_volume(hist)}\n"
            base += f"RSI(14): {_format_recent(hist, 'rsi')}\n"
            base += f"MACD (12,26,9): {_format_recent(hist, 'macd')} | SIGNAL (12,26,9): {_format_recent(hist, 'macd_signal')}\n"
            base += f"MACD HISTOGRAM (12,26,9): {_format_recent(hist, 'macd_hist')}\n"
            base += f"STOCHASTIC %K/%D (14,3,3): {_format_recent(hist, 'stochK')} | {_format_recent(hist, 'stochD')}\n"
            base += f"STOCH RSI %K/%D (14,3,3): {_format_recent(hist, 'rsiStoch')} | {_format_recent(hist, 'rsiStochD')}\n"
            base += f"CCI (20): {_format_recent(hist, 'cci')} | MFI (14): {_format_recent(hist, 'mfi')}\n"
            base += f"ADX (14): {_format_recent(hist, 'adx')}\n"
            base += f"SQUEEZE MOMENTUM (20,2,1.5): {_format_recent(hist, 'squeezeMomentum')}\n"
            base += f"SQUEEZE STATE (on/off/no): {_format_recent_squeeze_state(hist)}\n"
            base += f"BB (20,2σ) UPPER: {_format_recent(hist, 'bb_upper')} | MIDDLE: {_format_recent(hist, 'bb_middle')} | LOWER: {_format_recent(hist, 'bb_lower')}\n"
            base += f"EMA 50: {_format_recent(hist, 'ema50')} | EMA 100: {_format_recent(hist, 'ema100')} | EMA 200: {_format_recent(hist, 'ema200')}\n"
            base += f"ATR (14) WILDER: {_format_recent(hist, 'atr')}\n"
            absorption_recent = (indicator_data.get('absorption') or {}).get('recentStates') or []
            if absorption_recent:
                base += f"ABSORPTION STATES (oldest→newest): {', '.join(str(s) for s in absorption_recent)}\n"
            base += "\nUse these series to confirm trends, spot crossovers, divergences, and momentum shifts. They are the source of truth for the exact numbers above.\n"

    return base
