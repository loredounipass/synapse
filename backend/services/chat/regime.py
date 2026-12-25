"""Régimen cuantitativo de mercado + pesos MTF adaptativos.

El régimen se clasifica de forma DETERMINISTA (reglas documentadas, sin
heurísticas opacas) a partir de los snapshots crudos ya fetchados por el
orquestador MTF (ADX/+DI/-DI, squeeze, ancho de Bollinger, EMA50 y precio):

1. COMPRESSION: squeeze ON en la MAYORÍA (>= 50%) de los timeframes
   disponibles. Volatilidad encolada: la dirección NO está decidida; los
   pesos se balancean y se espera la expansión (no se fuerza sesgo).
2. HIGH_VOLATILITY: el bb_width% del TF dominante >= 1.75× la mediana de los
   TFs disponibles (con squeeze OFF): expansión en curso. Pesos más rápido-
   reactivos (menor peso macro, más micro).
3. TREND_UP / TREND_DOWN: ADX del TF dominante >= 25 con dominancia de
   +DI/-DI y precio del lado correcto de la EMA50. Pesos macro-dominantes
   (la estructura mayor gobierna la dirección).
4. RANGE: ADX dominante < 20 (chop sin convicción tendencial). Pesos
   tácticos (15m/5m/1m mandan; el macro predice poco en rango).
5. NEUTRAL: cualquier otro caso (transición / datos insuficientes) → pesos
   por defecto históricos del orquestador.

TF dominante = el de mayor jerarquía CON datos (1d > 4h > 1h > 15m > 5m > 1m).

Los pesos por régimen son convención documentada y configurable (dict
module-level): no representan una "verdad", sino la prioridad analítica de
cada tipo de mercado. El agente recibe régimen + pesos aplicados en el prompt
y puede discrepar con evidencia (la doctrina lo exige).
"""

import statistics
from typing import Any, Dict, List, Optional

# Jerarquía de timeframes (mayor a menor).
TF_HIERARCHY = ("1d", "4h", "1h", "15m", "5m", "1m")

# Umbrales del clasificador (documentados, ajustables).
ADX_TREND_MIN = 25.0
ADX_RANGE_MAX = 20.0
HIGH_VOL_RATIO = 1.75

# Perfiles de pesos por régimen (suma ~1.0; el orquestador normaliza por el
# peso total efectivamente disponible).
REGIME_WEIGHT_PROFILES: Dict[str, Dict[str, float]] = {
    'TREND_UP': {'1d': 0.30, '4h': 0.25, '1h': 0.20, '15m': 0.15, '5m': 0.07, '1m': 0.03},
    'TREND_DOWN': {'1d': 0.30, '4h': 0.25, '1h': 0.20, '15m': 0.15, '5m': 0.07, '1m': 0.03},
    'RANGE': {'1d': 0.15, '4h': 0.15, '1h': 0.20, '15m': 0.25, '5m': 0.15, '1m': 0.10},
    'COMPRESSION': {'1d': 0.20, '4h': 0.20, '1h': 0.20, '15m': 0.20, '5m': 0.12, '1m': 0.08},
    'HIGH_VOLATILITY': {'1d': 0.15, '4h': 0.20, '1h': 0.20, '15m': 0.20, '5m': 0.15, '1m': 0.10},
    # NEUTRAL replica los pesos históricos del orquestador (default por defecto).
    'NEUTRAL': {'1d': 0.25, '4h': 0.20, '1h': 0.20, '15m': 0.20, '5m': 0.10, '1m': 0.05},
}


def _bb_width_pct(snapshot: Dict[str, Any]) -> Optional[float]:
    """Ancho de Bollinger en % del precio medio: (upper-lower)/middle×100."""
    try:
        upper = float(snapshot.get('bbUpper'))
        lower = float(snapshot.get('bbLower'))
        middle = float(snapshot.get('bbMiddle'))
    except (TypeError, ValueError):
        return None
    if middle <= 0:
        return None
    return (upper - lower) / middle * 100.0


def _dominant_timeframe(available: List[str]) -> Optional[str]:
    for tf in TF_HIERARCHY:
        if tf in available:
            return tf
    return None


def detect_market_regime(tf_snapshots: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Clasifica el régimen a partir de los snapshots crudos por timeframe.

    tf_snapshots: lista de dicts (payload crudo del feed, cada uno con
    'timeframe' y campos ADX/DI/squeeze/BB/EMA/precio).
    Devuelve {'regime', 'reason', 'dominantTimeframe', 'weights'}.
    """
    snapshots = [s for s in (tf_snapshots or []) if isinstance(s, dict) and s.get('timeframe')]
    available = [str(s['timeframe']) for s in snapshots]
    by_tf = {str(s['timeframe']): s for s in snapshots}
    dominant = _dominant_timeframe(available)

    def _result(regime: str, reason: str) -> Dict[str, Any]:
        return {
            'regime': regime,
            'reason': reason,
            'dominantTimeframe': dominant,
            'weights': dict(REGIME_WEIGHT_PROFILES.get(regime, REGIME_WEIGHT_PROFILES['NEUTRAL'])),
        }

    if not snapshots or dominant is None:
        return _result('NEUTRAL', 'sin snapshots suficientes para clasificar régimen')

    # 1. COMPRESSION: squeeze ON en la mayoría de los TFs disponibles.
    squeeze_on = [tf for tf in available if by_tf[tf].get('squeezeState') == 'on']
    if squeeze_on and len(squeeze_on) * 2 >= len(available):
        return _result(
            'COMPRESSION',
            f'squeeze ON en {len(squeeze_on)}/{len(available)} TFs ({", ".join(squeeze_on)}): '
            'volatilidad encolada, dirección sin decidir; esperar expansión',
        )

    dom = by_tf[dominant]
    dom_adx = dom.get('adx')
    dom_bb = _bb_width_pct(dom)

    # 2. HIGH_VOLATILITY: bb_width dominante muy por encima de la mediana.
    widths = [(tf, _bb_width_pct(by_tf[tf])) for tf in available]
    widths = [(tf, w) for tf, w in widths if w is not None]
    if dom_bb is not None and dom.get('squeezeState') != 'on' and len(widths) >= 3:
        median_w = statistics.median(w for _, w in widths)
        if median_w > 0 and dom_bb >= HIGH_VOL_RATIO * median_w:
            return _result(
                'HIGH_VOLATILITY',
                f'bb_width del {dominant} ({dom_bb:.2f}%) >= {HIGH_VOL_RATIO}× la mediana '
                f'({median_w:.2f}%): expansión de volatilidad en curso',
            )

    # 3/4. Tendencia o rango por ADX del TF dominante.
    try:
        adx_val = float(dom_adx) if dom_adx is not None else None
    except (TypeError, ValueError):
        adx_val = None

    if adx_val is not None and adx_val >= ADX_TREND_MIN:
        try:
            plus_di = float(dom.get('plusDi')) if dom.get('plusDi') is not None else None
            minus_di = float(dom.get('minusDi')) if dom.get('minusDi') is not None else None
            precio = float(dom.get('precio')) if dom.get('precio') is not None else None
            ema50 = float(dom.get('ema50')) if dom.get('ema50') is not None else None
        except (TypeError, ValueError):
            plus_di = minus_di = precio = ema50 = None
        if plus_di is not None and minus_di is not None and precio is not None and ema50 is not None:
            if plus_di > minus_di and precio > ema50:
                return _result(
                    'TREND_UP',
                    f'{dominant} ADX {adx_val:.1f} >= {ADX_TREND_MIN} con +DI > -DI y precio > EMA50',
                )
            if minus_di > plus_di and precio < ema50:
                return _result(
                    'TREND_DOWN',
                    f'{dominant} ADX {adx_val:.1f} >= {ADX_TREND_MIN} con -DI > +DI y precio < EMA50',
                )
        return _result(
            'NEUTRAL',
            f'{dominant} ADX {adx_val:.1f} fuerte pero DI/precio/EMA50 no confirman dirección',
        )

    if adx_val is not None and adx_val < ADX_RANGE_MAX:
        return _result(
            'RANGE',
            f'{dominant} ADX {adx_val:.1f} < {ADX_RANGE_MAX}: chop sin convicción tendencial',
        )

    return _result(
        'NEUTRAL',
        f'{dominant} en transición (ADX {dom_adx}): ni tendencia ni rango claro',
    )
