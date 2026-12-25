"""Orquestador Concurrente Multi-Timeframe (MTF) para el Agente Woody.

Ejecuta el análisis cuantitativo de múltiples temporalidades en paralelo mediante
ThreadPoolExecutor, sintetizando una Matriz de Confluencia (-100 a +100),
alineación de tendencia macro vs micro-timing y detección de compresión de volatilidad.

Scoring por timeframe con JERARQUÍA DE 3 CAPAS (pesos totales -20..+20):
  T1 Estructura y liquidez HTF (±8):  posición vs EMA50 y EMA50 vs EMA200.
  T2 Order Flow + absorción (±5):     delta % del tape (umbral y peso del
     usuario) + estado de absorción (bullish/bearish) del precio.
  T3 Indicadores como confirmación (±7): RSI, MACD hist, ADX/DMI y votación.
VETO POR CONTRADICCIÓN: si T1 y T2 apuntan en direcciones opuestas con
|componente| >= 2.5, el score total se amortigua ×0.6 y se marca
`contradiction` (la jerarquía manda: estructura y flujo antes que indicadores).

Los pesos de temporalidad se adaptan al RÉGIMEN cuantitativo detectado
(services/chat/regime.py): tendencia → macro-dominante; rango → táctico;
compresión → balanceado; alta volatilidad → rápido-reactivo.
"""

import concurrent.futures
import logging
from typing import Any, Callable, Dict, List, Optional, Tuple

from services.chat.regime import REGIME_WEIGHT_PROFILES, detect_market_regime

logger = logging.getLogger(__name__)

# Temporalidades estándar para el análisis cuantitativo multitemporal
ALL_MTF_TIMEFRAMES = ("1d", "4h", "1h", "15m", "5m", "1m")

# Ponderaciones por jerarquía temporal en la matriz de confluencia.
# Conservado por compatibilidad: el peso EFECTIVO lo fija el régimen
# (REGIME_WEIGHT_PROFILES['NEUTRAL'] replica estos valores como default).
TIMEFRAME_WEIGHTS = {
    "1d": 0.25,   # Macro secular
    "4h": 0.20,   # Estructura institucional
    "1h": 0.20,   # Filtro direccional intermedio
    "15m": 0.20,  # Marco operativo táctico
    "5m": 0.10,   # Micro liquidez y absorción
    "1m": 0.05,   # Micro tape / gatillo inmediato
}

# Umbrales del scoring de 3 capas (documentados).
TIER1_MAX = 8.0
TIER2_MAX = 5.0
TIER3_MAX = 7.0
CONTRADICTION_MIN_COMPONENT = 2.5
CONTRADICTION_DAMPING = 0.6


def _policy_lookup(setup_policy: Optional[Dict[str, Any]]) -> Tuple[Optional[Dict[str, Dict[str, Any]]], Dict[str, Any]]:
    if not isinstance(setup_policy, dict) or not setup_policy:
        return None, {}
    active = {
        item["id"]: (item.get("parameters") or {})
        for item in (setup_policy.get("active_indicators") or [])
        if isinstance(item, dict) and item.get("id")
    }
    return active, (setup_policy.get("global_rules") or {})


def _evaluate_timeframe_quant(
    data: Dict[str, Any],
    setup_policy: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Evalúa cuantitativamente un snapshot con la jerarquía de 3 capas.

    T1 (±8) Estructura/liquidez HTF -> T2 (±5) Order Flow + absorción ->
    T3 (±7) Indicadores como confirmación. Veto por contradicción T1×T2.
    Cada capa respeta los toggles/pesos del perfil del usuario; si un dato
    no existe, su capa puntúa 0 (no se inventa señal).
    """
    active_map, _ = _policy_lookup(setup_policy)

    def _is_on(ind_id: str) -> bool:
        return True if active_map is None else (ind_id in active_map)

    def _cfg(ind_id: str, key: str, default: Any) -> Any:
        if active_map is None or ind_id not in active_map:
            return default
        return active_map[ind_id].get(key, default)

    tf = data.get("timeframe", "?")
    price = data.get("precio")
    rsi = data.get("rsi")
    macd_hist = data.get("macdHistogram")
    adx = data.get("adx")
    plus_di = data.get("plusDi")
    minus_di = data.get("minusDi")
    ema50 = data.get("ema50")
    ema200 = data.get("ema200")
    squeeze_state = data.get("squeezeState")
    squeeze_momentum = data.get("squeezeMomentum")
    buy_sig = int(data.get("buySignals") or 0)
    sell_sig = int(data.get("sellSignals") or 0)

    # ── CAPA 1: Estructura y liquidez HTF (±8) — posición vs EMA50/EMA200 ──
    tier1 = 0.0
    if _is_on("moving_averages") and price is not None and ema50 is not None:
        try:
            ma_w = float(_cfg("moving_averages", "weight", 1.5)) / 1.5
            p_val = float(price)
            e50_val = float(ema50)
            if p_val > e50_val:
                tier1 += 4.0 * ma_w
            elif p_val < e50_val:
                tier1 -= 4.0 * ma_w

            if ema200 is not None:
                e200_val = float(ema200)
                if e50_val > e200_val:
                    tier1 += 4.0 * ma_w
                elif e50_val < e200_val:
                    tier1 -= 4.0 * ma_w
        except (ValueError, TypeError):
            pass
    tier1 = max(-TIER1_MAX, min(TIER1_MAX, tier1))

    # ── CAPA 2: Order Flow ejecutado + absorción (±5) ──
    # Respeta el toggle `order_flow` del usuario y su `min_abs_delta_pct`/`weight`.
    tier2 = 0.0
    if _is_on("order_flow"):
        of_w = float(_cfg("order_flow", "weight", 1.5)) / 1.5
        min_abs_delta = float(_cfg("order_flow", "min_abs_delta_pct", 5.0))
        order_flow = data.get("orderFlow")
        if isinstance(order_flow, dict) and order_flow.get("deltaPercent") is not None:
            try:
                delta_pct = float(order_flow["deltaPercent"])
                if delta_pct > min_abs_delta:
                    tier2 += 3.0 * of_w
                elif delta_pct < -min_abs_delta:
                    tier2 -= 3.0 * of_w
            except (ValueError, TypeError):
                pass
        absorption = data.get("absorption")
        if isinstance(absorption, dict):
            abs_state = absorption.get("state")
            if abs_state == "bullish_absorption":
                tier2 += 2.0
            elif abs_state == "bearish_absorption":
                tier2 -= 2.0
        tier2 = max(-TIER2_MAX, min(TIER2_MAX, tier2))

    # ── CAPA 3: Indicadores como confirmación (±7) ──
    tier3 = 0.0
    if _is_on("rsi") and rsi is not None:
        try:
            r_val = float(rsi)
            rsi_low = float(_cfg("rsi", "oversold", 30.0))
            rsi_high = float(_cfg("rsi", "overbought", 70.0))
            rsi_w = float(_cfg("rsi", "weight", 1.0))
            if r_val > 55.0:
                tier3 += 1.5 * rsi_w
            elif r_val < 45.0:
                tier3 -= 1.5 * rsi_w
            # Amortiguación por extremo: sobrecompra/sobreventa extrema NO
            # suma más conviction (frequentemente es agotamiento).
            if r_val > max(rsi_high, 75.0) or r_val < min(rsi_low, 25.0):
                tier3 *= 0.85
        except (ValueError, TypeError):
            pass

    if _is_on("macd") and macd_hist is not None:
        try:
            m_val = float(macd_hist)
            macd_w = float(_cfg("macd", "weight", 1.2)) / 1.2
            if m_val > 0:
                tier3 += 2.5 * macd_w
            elif m_val < 0:
                tier3 -= 2.5 * macd_w
        except (ValueError, TypeError):
            pass

    if _is_on("adx") and adx is not None:
        try:
            adx_val = float(adx)
            min_adx = float(_cfg("adx", "min_adx", 25.0))
            if adx_val >= min_adx:
                if _is_on("dmi") and plus_di is not None and minus_di is not None:
                    if float(plus_di) > float(minus_di):
                        tier3 += 2.0
                    else:
                        tier3 -= 2.0
                else:
                    tier3 *= 1.15
            else:
                tier3 *= 0.7  # chop: la convicción indicativa se comprime
        except (ValueError, TypeError):
            pass

    if buy_sig > sell_sig:
        tier3 += 1.0
    elif sell_sig > buy_sig:
        tier3 -= 1.0
    tier3 = max(-TIER3_MAX, min(TIER3_MAX, tier3))

    # ── Veto por contradicción: T1 y T2 en direcciones opuestas fuertes ──
    score = tier1 + tier2 + tier3
    contradiction = False
    if (
        tier1 * tier2 < 0
        and abs(tier1) >= CONTRADICTION_MIN_COMPONENT
        and abs(tier2) >= CONTRADICTION_MIN_COMPONENT
    ):
        score *= CONTRADICTION_DAMPING
        contradiction = True

    score = max(-20.0, min(20.0, score))

    if score >= 6.0:
        bias = "BULLISH"
    elif score <= -6.0:
        bias = "BEARISH"
    else:
        bias = "NEUTRAL"

    return {
        "timeframe": tf,
        "score": round(score, 1),
        "bias": bias,
        "tier1": round(tier1, 2),
        "tier2": round(tier2, 2),
        "tier3": round(tier3, 2),
        "contradiction": contradiction,
        "price": price,
        "rsi": rsi,
        "macdHistogram": macd_hist,
        "adx": adx,
        "squeezeState": squeeze_state,
        "squeezeMomentum": squeeze_momentum,
        "ema50": ema50,
        "ema200": ema200,
        "buySignals": buy_sig,
        "sellSignals": sell_sig,
        "neutralSignals": int(data.get("neutralSignals") or 0),
        "ts": (data.get("history") or {}).get("times", [None])[-1] if isinstance(data.get("history"), dict) else None,
    }


def analyze_multi_timeframe_concurrently(
    fetch_fn: Callable[..., Any],
    symbol: str,
    current_interval: str,
    market: str,
    provider: str = "coinbase",
    timeout: float = 3.5,
    setup_policy: Optional[Dict[str, Any]] = None,
    regime_override: Optional[str] = None,
) -> Dict[str, Any]:
    """Orquesta en paralelo las solicitudes de todas las temporalidades y sintetiza la confluencia.

    Devuelve un dict con:
      - confluence_score: -100 a +100
      - alignment: e.g. "4/5 BULLISH"
      - macro_trend: "BULLISH" | "BEARISH" | "NEUTRAL"
      - coiled_squeezes: list de TFs con compresión de volatilidad
      - conflicts: string describiendo contradicciones entre marcos
      - regime / regime_reason / weights_applied: régimen cuantitativo detectado
        (o forzado vía `regime_override`) y pesos MTF que se le aplicaron
      - summary_compact: resumen en una línea para prompt denso
      - snapshots: lista compatible con el formato anterior
    """
    if not fetch_fn:
        return {
            "confluence_score": 0,
            "alignment": "N/A",
            "macro_trend": "N/A",
            "coiled_squeezes": [],
            "conflicts": "Sin función de datos disponible",
            "regime": "NEUTRAL",
            "regime_reason": "Sin función de datos disponible",
            "regime_dominant_tf": None,
            "weights_applied": dict(TIMEFRAME_WEIGHTS),
            "summary_compact": "MTF: N/A",
            "snapshots": [],
        }

    target_tfs = [tf for tf in ALL_MTF_TIMEFRAMES if tf != current_interval]
    fetched_results: Dict[str, Any] = {}

    def _worker(tf: str) -> Tuple[str, Optional[Dict[str, Any]]]:
        try:
            d = fetch_fn(symbol, tf, market, provider=provider)
            return tf, d if (isinstance(d, dict) and d.get("precio") is not None) else None
        except Exception as e:
            logger.warning(f"[MTF-Worker] Error {symbol} {tf} ({market}): {e}")
            return tf, None

    # Ejecución paralela real con ThreadPoolExecutor
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(target_tfs)) as executor:
        future_map = {executor.submit(_worker, tf): tf for tf in target_tfs}
        done, _ = concurrent.futures.wait(future_map.keys(), timeout=timeout)
        for fut in done:
            try:
                tf, res = fut.result()
                if res:
                    fetched_results[tf] = res
            except Exception as e:
                logger.debug(f"[MTF-Worker] Exception en future: {e}")

    # ── Régimen cuantitativo + pesos adaptativos ──
    # Se detecta sobre los snapshots CRUDOS ya fetchados (ADX/DI/squeeze/BB/EMA
    # viajan en el payload del feed; no se pide nada extra al exchange).
    raw_snapshots = [
        {**fetched_results[tf], "timeframe": tf}
        for tf in ALL_MTF_TIMEFRAMES if tf in fetched_results
    ]
    if regime_override:
        regime_name = str(regime_override).strip().upper()
        regime_res = {
            "regime": regime_name,
            "reason": "régimen forzado vía regime_override",
            "dominantTimeframe": None,
            "weights": dict(REGIME_WEIGHT_PROFILES.get(regime_name, REGIME_WEIGHT_PROFILES["NEUTRAL"])),
        }
    else:
        regime_res = detect_market_regime(raw_snapshots)
    regime_weights = regime_res["weights"]

    tf_evaluations: List[Dict[str, Any]] = []
    snapshots: List[Dict[str, Any]] = []
    weighted_score = 0.0
    total_weight = 0.0

    bullish_count = 0
    bearish_count = 0
    neutral_count = 0
    coiled_squeezes = []

    for tf in ALL_MTF_TIMEFRAMES:
        raw = fetched_results.get(tf)
        if not raw:
            continue
        # Inyectar timeframe en raw si no viene
        raw["timeframe"] = tf
        eval_item = _evaluate_timeframe_quant(raw, setup_policy=setup_policy)
        tf_evaluations.append(eval_item)

        w = regime_weights.get(tf, 0.15)
        # Normalizar score (-20..+20) a (-100..+100)
        norm_score = (eval_item["score"] / 20.0) * 100.0
        weighted_score += norm_score * w
        total_weight += w

        if eval_item["bias"] == "BULLISH":
            bullish_count += 1
        elif eval_item["bias"] == "BEARISH":
            bearish_count += 1
        else:
            neutral_count += 1

        if eval_item.get("squeezeState") == "on":
            coiled_squeezes.append(tf)

        # Snapshot para compatibilidad retroactiva
        snapshots.append({
            "timeframe": tf,
            "precio": eval_item["price"],
            "rsi": eval_item["rsi"],
            "macdHistogram": eval_item["macdHistogram"],
            "adx": eval_item["adx"],
            "squeezeState": eval_item["squeezeState"],
            "squeezeMomentum": eval_item["squeezeMomentum"],
            "ema50": eval_item["ema50"],
            "buySignals": eval_item["buySignals"],
            "sellSignals": eval_item["sellSignals"],
            "neutralSignals": eval_item["neutralSignals"],
            "bias": eval_item["bias"],
            "score": eval_item["score"],
            "ts": eval_item["ts"],
        })

    final_confluence = round(weighted_score / total_weight) if total_weight > 0 else 0
    final_confluence = max(-100, min(100, final_confluence))

    total_frames = len(tf_evaluations)
    alignment_str = f"{bullish_count}/{total_frames} Alcistas | {bearish_count}/{total_frames} Bajistas" if total_frames > 0 else "N/A"

    # Macro trend synthesis (1d / 4h)
    macro_items = [item for item in tf_evaluations if item["timeframe"] in ("1d", "4h")]
    if macro_items:
        macro_scores = [item["score"] for item in macro_items]
        avg_macro = sum(macro_scores) / len(macro_scores)
        macro_trend = "BULLISH" if avg_macro >= 4.0 else ("BEARISH" if avg_macro <= -4.0 else "RANGING/NEUTRAL")
    else:
        macro_trend = "NEUTRAL"

    # Detección de conflictos
    conflicts_list = []
    if macro_trend == "BEARISH" and bullish_count >= 2:
        conflicts_list.append("Rebote menor contra tendencia Macro bajista (1d/4h)")
    elif macro_trend == "BULLISH" and bearish_count >= 2:
        conflicts_list.append("Retroceso correctivo intradía contra tendencia Macro alcista")

    conflicts_str = " | ".join(conflicts_list) if conflicts_list else "Sin divergencias graves"

    # Resumen denso institucional para el prompt
    sqz_str = f"SQUEEZE_ON [{', '.join(coiled_squeezes)}]" if coiled_squeezes else "EXPANSION (No Squeeze)"
    summary_compact = (
        f"MTF_CONFLUENCE_SCORE: {final_confluence:+d}/100 | "
        f"ALIGNMENT: {alignment_str} | "
        f"MACRO_STRUCTURE: {macro_trend} | "
        f"REGIME: {regime_res['regime']} | "
        f"VOLATILITY_COIL: {sqz_str} | "
        f"CONFLICTS: {conflicts_str}"
    )

    logger.info(
        f"[MTF-Orchestrator] {symbol} ({market}) -> Score: {final_confluence:+d} "
        f"({alignment_str}) en {len(snapshots)} TFs | Régimen: {regime_res['regime']}"
    )

    return {
        "confluence_score": final_confluence,
        "alignment": alignment_str,
        "macro_trend": macro_trend,
        "coiled_squeezes": coiled_squeezes,
        "conflicts": conflicts_str,
        "regime": regime_res["regime"],
        "regime_reason": regime_res["reason"],
        "regime_dominant_tf": regime_res.get("dominantTimeframe"),
        "weights_applied": dict(regime_weights),
        "summary_compact": summary_compact,
        "evaluations": tf_evaluations,
        "snapshots": snapshots,
    }
