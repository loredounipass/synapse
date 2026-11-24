"""Agente Especialista por Temporalidad (Timeframe Specialist Agent).

Cada instancia de este agente se especializa en un horizonte temporal específico,
empleando modelos y reglas técnicas balanceadas según la velocidad y profundidad requerida:
- 1m: Microestructura, absorción de órdenes y volatilidad rápida (Modelo rápido: Nemotron Nano / Bolt)
- 15m: Estructura táctica intradía, Fair Value Gaps y retrocesos (Modelo: Nemotron Nano)
- 1h: Rango intradía, niveles clave de soporte/resistencia y VWAP/POC (Modelo: Muse Glimmer)
- 4h: Tendencia institucional y alineación swing (Modelo: Muse Glimmer / Nemotron Ultra)
- 1d: Sesgo secular macro y niveles estructurales mayores (Modelo: Nemotron Ultra)
"""

import logging
from typing import Any, Callable, Dict, Optional
from services.chat.swarm.protocols import TimeframeReport

logger = logging.getLogger(__name__)

# Asignación de modelos optimizados por temporalidad para balancear carga
TIMEFRAME_MODEL_ROUTING = {
    "1m": "nvidia-nemotron-bolt",      # Ultrarrápido, no razonador para latencia mínima
    "5m": "nvidia-nemotron",           # Rápido con razonamiento ligero
    "15m": "nvidia-nemotron",          # Táctico, balance latencia/calidad
    "1h": "meta-muse",                 # Razonador intermedio para niveles de rango
    "4h": "meta-muse",                 # Swing institucional
    "1d": "nvidia-nemotron-ultra",     # Máxima capacidad para contexto secular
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


def evaluate_timeframe_indicators(data: Dict[str, Any]) -> Dict[str, Any]:
    """Evalúa indicadores cuantitativos para una temporalidad específica y calcula su score (-20 a +20)."""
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

    score = 0.0

    # 1. Medias Móviles y Posición de Precio (hasta 8 puntos)
    if price is not None and ema50 is not None:
        try:
            p_val = float(price)
            e50_val = float(ema50)
            if p_val > e50_val:
                score += 4.0
            elif p_val < e50_val:
                score -= 4.0

            if ema200 is not None:
                e200_val = float(ema200)
                if e50_val > e200_val:
                    score += 4.0
                elif e50_val < e200_val:
                    score -= 4.0
        except (ValueError, TypeError):
            pass

    # 2. Momentum y Osciladores (hasta 6 puntos)
    if rsi is not None:
        try:
            r_val = float(rsi)
            if r_val > 55.0:
                score += 2.0
            elif r_val < 45.0:
                score -= 2.0
            if r_val > 75.0 or r_val < 25.0:
                score *= 0.85  # Castigo por sobrecompra/sobreventa extrema
        except (ValueError, TypeError):
            pass

    if macd_hist is not None:
        try:
            m_val = float(macd_hist)
            if m_val > 0:
                score += 4.0
            elif m_val < 0:
                score -= 4.0
        except (ValueError, TypeError):
            pass

    # 3. Fuerza de Tendencia / Expansión (hasta 4 puntos)
    if adx is not None:
        try:
            adx_val = float(adx)
            if adx_val >= 25.0:
                if plus_di is not None and minus_di is not None:
                    if float(plus_di) > float(minus_di):
                        score += 4.0
                    else:
                        score -= 4.0
                else:
                    score *= 1.15
            else:
                score *= 0.7  # Rango / baja volatilidad
        except (ValueError, TypeError):
            pass

    # 4. Señales de Algoritmos (hasta 2 puntos)
    if buy_sig > sell_sig:
        score += 2.0
    elif sell_sig > buy_sig:
        score -= 2.0

    score = max(-20.0, min(20.0, score))

    if score >= 5.0:
        bias = "BULLISH"
    elif score <= -5.0:
        bias = "BEARISH"
    else:
        bias = "NEUTRAL"

    return {
        "timeframe": tf,
        "score": round(score, 1),
        "bias": bias,
        "price": price,
        "rsi": rsi,
        "macdHistogram": macd_hist,
        "adx": adx,
        "squeezeState": squeeze_state,
        "squeezeMomentum": squeeze_momentum,
        "ema50": ema50,
        "ema200": ema200,
        "bbUpper": data.get("bbUpper"),
        "bbLower": data.get("bbLower"),
        "buySignals": buy_sig,
        "sellSignals": sell_sig,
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
    """Ejecuta el análisis técnico de un marco de tiempo específico y devuelve un TimeframeReport."""
    model_name = model_override or TIMEFRAME_MODEL_ROUTING.get(timeframe, "nvidia-nemotron")
    
    # Si no se pasó data explícitamente, intentar obtenerla con fetch_fn
    if data is None and fetch_fn:
        try:
            data = fetch_fn(symbol, timeframe, market, provider=provider)
        except Exception as e:
            logger.warning(f"[TimeframeAgent:{timeframe}] Error obteniendo datos para {symbol}: {e}")
            data = None

    if not data or not isinstance(data, dict):
        return TimeframeReport(
            timeframe=timeframe,
            bias="NEUTRAL",
            score=0.0,
            price=None,
            notes=f"Sin datos disponibles para {timeframe}",
            model_used=model_name,
        )

    # Forzar el campo timeframe en data si no viniera
    data_eval = dict(data)
    data_eval["timeframe"] = timeframe

    eval_result = evaluate_timeframe_indicators(data_eval)

    # Construir notas estructuradas
    notes_parts = []
    if eval_result["squeezeState"] in ("coiled", "compressed"):
        notes_parts.append(f"Compresión de volatilidad detectada en {timeframe}")
    if eval_result.get("rsi"):
        notes_parts.append(f"RSI: {eval_result['rsi']}")
    if eval_result.get("macdHistogram"):
        notes_parts.append(f"MACD Hist: {eval_result['macdHistogram']}")

    notes = "; ".join(notes_parts) if notes_parts else f"Estructura técnica {eval_result['bias']}"

    return TimeframeReport(
        timeframe=timeframe,
        bias=eval_result["bias"],
        score=eval_result["score"],
        price=eval_result.get("price"),
        key_levels={
            "ema50": eval_result.get("ema50"),
            "ema200": eval_result.get("ema200"),
            "bbUpper": eval_result.get("bbUpper"),
            "bbLower": eval_result.get("bbLower"),
        },
        momentum={
            "rsi": eval_result.get("rsi"),
            "macdHistogram": eval_result.get("macdHistogram"),
            "adx": eval_result.get("adx"),
            "squeezeState": eval_result.get("squeezeState"),
        },
        notes=notes,
        model_used=model_name,
        timestamp=str(eval_result.get("ts")) if eval_result.get("ts") else None,
    )
