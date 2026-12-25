"""Absorción de compras/ventas + CVD (delta acumulado) y divergencias.

DEFINICIÓN DETERMINISTA (documentada — nada inventado):

ABSORCIÓN = agresión fuerte del tape SIN progreso de precio. Se mide con:
  1. Delta por vela: compra agresiva (quote volume) - venta agresiva (quote
     volume). En crypto proviene del TAPE REAL (trades ejecutados con side de
     agresor) agrupado por vela. En mercados sin tape (stocks/índices) se usa
     el PROXY por dirección de vela, etiquetado como tal.
  2. Delta z-score: la vela se compara contra la media/desviación estándar de
     los últimos `delta_z_window` deltas CON DATOS. |z| >= threshold = agresión
     anómala.
  3. Progreso de precio: |close - open| / ATR (en unidades de ATR).
     progreso <= max_progress_atr = el precio NO progresó pese a la agresión.

  - bearish_absorption: z >= +threshold AND progreso <= max_progress AND
    close <= open. (Compran agresivo y el precio no sube / cierra en contra:
    la oferta pasiva absorbe la compra → riesgo de reversal bajista.)
  - bullish_absorption: z <= -threshold AND progreso <= max_progress AND
    close >= open. (Venden agresivo y el precio no baja: la demanda pasiva
    absorbe la venta → riesgo de reversal alcista.)

HONESTIDAD DE LOS DATOS:
  - Una vela SIN trades (delta None) o con menos de `min_trades_per_candle`
    NO puntúa: no se inventa delta. Si ninguna vela del lookback tiene datos
    suficientes → dataSufficient=False y state='none'.
  - Sin ATR disponible no se puede medir progreso → no se evalúa (None-safe).
  - El proxy de velas es direccional, NO tape: se etiqueta `source` y la
    fuerza se reportada igual pero con esa advertencia.

CVD (Cumulative Volume Delta): suma acumulada de deltas por vela.
DIVERGENCIA (definición de ventanas comparativas, determinista):
  - bearish: el precio hace un máximo MÁS ALTO en la ventana reciente
    (max close de las últimas `pivot_window` velas > max close de la ventana
    previa) pero el CVD hace un máximo MÁS BAJO (max acumulado reciente <
    previo) → la subida no tiene respaldo de agresión compradora.
  - bullish: mínimo de precio MÁS BAJO con CVD haciendo mínimo MÁS ALTO.
"""

import math
from bisect import bisect_right
from typing import Any, Dict, List, Optional


def _normalize_times_to_ms(times: List[int]) -> List[int]:
    """Defensa por proveedor: si los timestamps parecen segundos (< 1e12), los
    convierte a ms. Todos los feeders de Synapse normalizan a ms, pero el tape
    y las velas podrían venir de fuentes heterogéneas en futuras integraciones."""
    if not times:
        return []
    if max(times) < 1_0000_0000_000:  # < 1e11 -> segundos
        return [int(t) * 1000 for t in times]
    return [int(t) for t in times]


def bucket_trades_into_candles(
    trades: List[Dict[str, Any]],
    candle_times_ms: List[int],
    interval_ms: int,
) -> List[Optional[Dict[str, float]]]:
    """Agrupa trades reales en velas por timestamp de apertura.

    trades: [{'time': ms, 'side': 'buy'|'sell', 'price': float, 'size': float}]
    candle_times_ms: aperturas de vela en ms (orden cronológico).
    interval_ms: duración de vela en ms.

    Devuelve una lista ALINEADA a las velas con:
      {'delta', 'buyVol', 'sellVol', 'tradeCount'}  (volúmenes en quote)
    o None cuando la vela NO tiene trades (dato ausente, no cero inventado).
    Los trades fuera del rango de velas se ignoran (no se fabrican velas).
    """
    n = len(candle_times_ms)
    result: List[Optional[Dict[str, float]]] = [None] * n
    if n == 0 or interval_ms <= 0 or not trades:
        return result

    raw_times = list(candle_times_ms)
    times_ms = _normalize_times_to_ms(raw_times)
    # Si las velas venían en segundos, el intervalo y los trades del tape se
    # escalan con el MISMO factor (asumimos la misma familia de unidades entre
    # velas y trades; mezclar ms con s es una integración patológica).
    unit_scale = 1000 if (raw_times and max(raw_times) < 1_0000_0000_000) else 1
    interval_norm = int(interval_ms) * unit_scale
    buckets: Dict[int, Dict[str, float]] = {}
    for trade in trades:
        try:
            t_ms = int(trade.get('time', 0))
            side = str(trade.get('side', '')).lower()
            price = float(trade.get('price', 0.0))
            size = float(trade.get('size', 0.0))
        except (TypeError, ValueError):
            continue
        if side not in ('buy', 'sell') or price <= 0 or size <= 0:
            continue
        t_ms_norm = t_ms if t_ms >= 1_0000_0000_000 else t_ms * unit_scale
        idx = bisect_right(times_ms, t_ms_norm) - 1
        if idx < 0 or idx >= n:
            continue
        # La vela idx cubre [times[idx], times[idx] + interval). Si el trade
        # cae más de un intervalo después de la apertura, no pertenece a esta vela.
        if t_ms_norm >= times_ms[idx] + interval_norm:
            continue
        quote = price * size
        bucket = buckets.setdefault(idx, {'delta': 0.0, 'buyVol': 0.0, 'sellVol': 0.0, 'tradeCount': 0.0})
        if side == 'buy':
            bucket['buyVol'] += quote
            bucket['delta'] += quote
        else:
            bucket['sellVol'] += quote
            bucket['delta'] -= quote
        bucket['tradeCount'] += 1

    for idx, bucket in buckets.items():
        result[idx] = {
            'delta': round(bucket['delta'], 6),
            'buyVol': round(bucket['buyVol'], 6),
            'sellVol': round(bucket['sellVol'], 6),
            'tradeCount': int(bucket['tradeCount']),
        }
    return result


def compute_candle_deltas_proxy(opens, closes, quote_volumes) -> List[Optional[Dict[str, float]]]:
    """PROXY direccional por vela para mercados SIN tape (stocks/índices).

    delta = +quote_vol si close > open; -quote_vol si close < open; 0 en doji
    (con tradeCount=1 evento de vela). Es una aproximación direccional, NO
    agresión ejecutada: quien la consuma debe etiquetarla como proxy.
    """
    n = len(closes)
    result: List[Optional[Dict[str, float]]] = []
    for i in range(n):
        try:
            o = float(opens[i])
            c = float(closes[i])
            v = float(quote_volumes[i]) if i < len(quote_volumes) else 0.0
        except (TypeError, ValueError, IndexError):
            result.append(None)
            continue
        if v <= 0:
            result.append(None)
            continue
        if c > o:
            result.append({'delta': v, 'buyVol': v, 'sellVol': 0.0, 'tradeCount': 1})
        elif c < o:
            result.append({'delta': -v, 'buyVol': 0.0, 'sellVol': v, 'tradeCount': 1})
        else:
            result.append({'delta': 0.0, 'buyVol': v * 0.5, 'sellVol': v * 0.5, 'tradeCount': 1})
    return result


def _rolling_zscores(values: List[Optional[float]], window: int) -> List[Optional[float]]:
    """Z-score de cada valor contra la media/std de los últimos `window` valores
    CON DATOS anteriores (la propia vela incluida en la ventana). None si la
    ventana tiene < 3 datos o desviación 0."""
    n = len(values)
    out: List[Optional[float]] = [None] * n
    clean: List[float] = []
    clean_idx: List[int] = []
    for i, v in enumerate(values):
        if v is None:
            continue
        clean.append(float(v))
        clean_idx.append(i)
        if len(clean) > window:
            clean.pop(0)
            clean_idx.pop(0)
        if len(clean) < 3:
            continue
        mean = sum(clean) / len(clean)
        variance = sum((x - mean) ** 2 for x in clean) / len(clean)
        std = math.sqrt(variance)
        if std <= 0:
            continue
        out[clean_idx[-1]] = (clean[-1] - mean) / std
    return out


def compute_absorption(
    candle_deltas: List[Optional[Dict[str, float]]],
    opens,
    closes,
    atr_series: List[Optional[float]],
    times_ms=None,
    delta_z_window: int = 20,
    delta_z_threshold: float = 2.0,
    max_progress_atr: float = 0.30,
    min_trades_per_candle: int = 5,
    lookback: int = 60,
    source: str = 'executed_trades',
) -> Dict[str, Any]:
    """Estado de absorción de la última vela evaluable + serie reciente.

    `min_trades_per_candle` aplica solo a tape real (en proxy el "tradeCount"
    son eventos de vela = 1, y el proxy se evalúa con su propia nota).
    Devuelve:
      {'state', 'strength', 'deltaZ', 'progressAtr', 'evaluatedAt',
       'dataSufficient', 'candlesEvaluated', 'source', 'recentStates'}
    """
    n = len(candle_deltas)
    base = {
        'state': 'none', 'strength': 0.0, 'deltaZ': None, 'progressAtr': None,
        'evaluatedAt': None, 'dataSufficient': False, 'candlesEvaluated': 0,
        'source': source, 'recentStates': [],
    }
    if n == 0 or len(opens) != n or len(closes) != n:
        return base

    is_proxy = source == 'candle_volume_direction_proxy'
    start = max(0, n - lookback)
    deltas = [candle_deltas[i].get('delta') if candle_deltas[i] else None for i in range(n)]
    zscores = _rolling_zscores(deltas, delta_z_window)

    states: List[str] = []
    evaluated = 0
    last: Optional[Dict[str, Any]] = None
    times_list = _normalize_times_to_ms(list(times_ms)) if times_ms else [None] * n

    for i in range(start, n):
        d = candle_deltas[i]
        if not d or d.get('delta') is None:
            continue
        trade_count = d.get('tradeCount', 0)
        if not is_proxy and trade_count < min_trades_per_candle:
            continue  # vela sin tape suficiente: no se evalúa (honestidad)
        z = zscores[i]
        atr = atr_series[i] if i < len(atr_series) else None
        if z is None or atr is None or atr <= 0:
            states.append('none')
            continue
        try:
            o = float(opens[i])
            c = float(closes[i])
        except (TypeError, ValueError):
            states.append('none')
            continue
        progress = abs(c - o) / float(atr)
        evaluated += 1
        state = 'none'
        if z >= delta_z_threshold and progress <= max_progress_atr and c <= o:
            state = 'bearish_absorption'
        elif z <= -delta_z_threshold and progress <= max_progress_atr and c >= o:
            state = 'bullish_absorption'
        states.append(state)
        # `last` refleja SIEMPRE la última vela evaluable (aunque su estado sea
        # 'none'): reportar una absorción de hace varias velas como estado actual
        # sería mentir sobre el presente del tape.
        last = {
            'state': state,
            'strength': round(min(1.0, abs(z) / (delta_z_threshold * 2)), 2) if state != 'none' else 0.0,
            'deltaZ': round(z, 2),
            'progressAtr': round(progress, 2),
            'evaluatedAt': times_list[i] if i < len(times_list) else None,
            'tradeCount': trade_count,
        }

    if last is None:
        # Sin absorción activa: reportamos la última vela EVALUABLE (si existe)
        # para que el modelo sepa que hubo lectura y fue 'none'.
        for i in range(n - 1, start - 1, -1):
            d = candle_deltas[i]
            if d and d.get('delta') is not None and zscores[i] is not None:
                atr = atr_series[i] if i < len(atr_series) else None
                try:
                    o = float(opens[i])
                    c = float(closes[i])
                    progress = abs(c - o) / float(atr) if atr and atr > 0 else None
                except (TypeError, ValueError):
                    progress = None
                last = {
                    'state': 'none', 'strength': 0.0,
                    'deltaZ': round(zscores[i], 2),
                    'progressAtr': round(progress, 2) if progress is not None else None,
                    'evaluatedAt': times_list[i] if i < len(times_list) else None,
                    'tradeCount': d.get('tradeCount', 0),
                }
                break

    if last is not None:
        return {
            **last,
            'dataSufficient': True,
            'candlesEvaluated': evaluated,
            'source': source,
            'recentStates': states[-10:],
        }
    return {**base, 'candlesEvaluated': evaluated, 'recentStates': states[-10:]}


def compute_cvd_divergence(
    closes,
    candle_deltas: List[Optional[Dict[str, float]]],
    lookback: int = 60,
    pivot_window: int = 20,
) -> Dict[str, Any]:
    """Divergencia precio vs CVD por comparación de ventanas (ver docstring).

    Devuelve {'divergence': 'bearish'|'bullish'|'none', 'priceRecentHigh',
    'pricePrevHigh', 'cvdRecentHigh', 'cvdPrevHigh', 'note'}.
    Requiere al menos 2 × pivot_window velas con datos de delta.
    """
    n = len(closes)
    base = {
        'divergence': 'none', 'priceRecentHigh': None, 'pricePrevHigh': None,
        'cvdRecentHigh': None, 'cvdPrevHigh': None,
        'note': 'datos insuficientes de delta/precio para medir divergencia CVD',
    }
    if n < 2 * pivot_window:
        return base

    start = max(0, n - lookback)
    # Deltas acumulados locales (relativos): el CVD comparativo se mide dentro
    # de la ventana analizada, no como acumulado histórico absoluto.
    cvd: List[float] = []
    price: List[float] = []
    for i in range(start, n):
        d = candle_deltas[i]
        if not d or d.get('delta') is None:
            continue
        try:
            cvd.append(float(d['delta']))
            price.append(float(closes[i]))
        except (TypeError, ValueError, IndexError):
            continue

    if len(cvd) < 2 * pivot_window:
        return base

    recent_cvd = cvd[-pivot_window:]
    prev_cvd = cvd[-2 * pivot_window:-pivot_window]
    recent_price = price[-pivot_window:]
    prev_price = price[-2 * pivot_window:-pivot_window]

    price_recent_high = max(recent_price)
    price_prev_high = max(prev_price)
    price_recent_low = min(recent_price)
    price_prev_low = min(prev_price)

    # CVD acumulado dentro de cada ventana (la pendiente direccional neta).
    cvd_recent_sum = sum(recent_cvd)
    cvd_prev_sum = sum(prev_cvd)

    divergence = 'none'
    note = 'sin divergencia: precio y CVD alineados o datos insuficientes'
    if price_recent_high > price_prev_high and cvd_recent_sum < cvd_prev_sum:
        divergence = 'bearish'
        note = (
            'precio hizo máximo MÁS ALTO pero el delta neto de la ventana es MÁS '
            'BAJO: la subida carece de respaldo de agresión compradora (absorción/aggotamiento)'
        )
    elif price_recent_low < price_prev_low and cvd_recent_sum > cvd_prev_sum:
        divergence = 'bullish'
        note = (
            'precio hizo mínimo MÁS BAJO pero el delta neto de la ventana es MÁS '
            'ALTO: la caída carece de respaldo de agresión vendedora (absorción/aggotamiento)'
        )

    return {
        'divergence': divergence,
        'priceRecentHigh': price_recent_high,
        'pricePrevHigh': price_prev_high,
        'cvdRecentHigh': cvd_recent_sum,
        'cvdPrevHigh': cvd_prev_sum,
        'candlesWithDelta': len(cvd),
        'pivotWindow': pivot_window,
        'note': note,
    }
