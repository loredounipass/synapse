"""Estructura mecánica de mercado (HH/HL/LH/LL, BOS, CHoCH) + análisis anti-FOMO.

CONVENCIONES (deterministas y documentadas — nada de heurísticas opacas):

1. Swings: fractal de 2 velas a cada lado, la MISMA convención que
   `compute_liquidity_swings` (price_action_zones), para que estructura y
   liquidez hablen el mismo idioma y no se contradigan.

2. Etiquetas de swing: cada swing high se compara con el ANTERIOR swing high
   confirmado (HH si es más alto, LH si es más bajo); ídem con los swing lows
   (HL / LL). Sin par anterior → etiqueta None (no se inventa la primera).

3. Tendencia:
   - 'bullish': el último swing high es HH Y el último swing low es HL.
   - 'bearish': el último swing low es LL Y el último swing high es LH.
   - 'range': cualquier otra combinación, o evidencia insuficiente
     (faltan swings de algún tipo). Range es el estado por defecto honesto:
     sin estructura confirmada NO se afirma tendencia.

4. BOS (Break of Structure): CIERRE más allá del último swing high (ruptura
   alcista) o swing low (ruptura bajista) EN CONFLICTO con la tendencia
   vigente... es decir: continuación. Un cierre que rompe el último swing low
   estando la tendencia alcista es CHoCH, y viceversa. El primer breakout sin
   tendencia previa ESTABLECE la dirección y se etiqueta BOS (establishing).

5. Tras un breakout, el nivel roto se descarta como referencia (queda como
   soporte/resistivo pero ya no vuelve a disparar el mismo evento): el
   siguiente BOS/CHoCH requiere un swing NUEVO. Esto evita eventos duplicados
   sobre el mismo nivel.

6. Anti-FOMO (chase): desde el último evento estructural, si el precio se
   alejó >= `extension_atr_mult` × ATR del nivel de referencia SIN que ninguna
   vela posterior lo haya retesteado, y pasaron >= `min_candles_since` velas,
   se marca `chaseRisk=True`: entrar ahí es perseguir el movimiento, no
   operarlo. El retesteo se mide con la mecha (low/high), no solo el cierre.
"""

from bisect import bisect_right
from typing import Any, Dict, List, Optional


def _detect_swings(highs, lows, left: int = 2, right: int = 2, lookback: int = 300) -> List[Dict[str, Any]]:
    """Swings confirmados 2L/2R en orden cronológico.

    Cada swing: {'kind': 'swing_high'|'swing_low', 'index', 'price', 'time',
    'confirmIndex'}. Se limitada a los últimos `lookback` índices para acotar
    el coste en series largas.
    """
    n = len(highs)
    if n < left + right + 1 or len(lows) != n:
        return []
    swings: List[Dict[str, Any]] = []
    start = max(left, n - lookback)
    for i in range(start, n - right):
        neighbors = [k for k in range(i - left, i + right + 1) if k != i]
        is_high = all(highs[i] > highs[k] for k in neighbors)
        is_low = all(lows[i] < lows[k] for k in neighbors)
        if is_high:
            swings.append({
                'kind': 'swing_high', 'index': i, 'price': float(highs[i]),
                'time': None, 'confirmIndex': i + right,
            })
        if is_low:
            swings.append({
                'kind': 'swing_low', 'index': i, 'price': float(lows[i]),
                'time': None, 'confirmIndex': i + right,
            })
    swings.sort(key=lambda s: s['index'])
    return swings


def compute_market_structure(
    highs,
    lows,
    closes,
    times=None,
    lookback: int = 300,
    max_events: int = 10,
    max_labels: int = 8,
) -> Dict[str, Any]:
    """Estructura mecánica de mercado sobre swings 2L/2R confirmados.

    Devuelve:
      {'trend', 'labels', 'events', 'lastEvent', 'swingCount', 'dataSufficient'}
    - trend: 'bullish' | 'bearish' | 'range'
    - labels: últimos `max_labels` etiquetas de swing (HH/HL/LH/LL), cronológico
    - events: últimos `max_events` BOS/CHoCH (cronológico), cada uno con
      {'type', 'direction', 'level', 'brokeIndex', 'brokeAt'}
    - dataSufficient: False si hay menos de 3 swings confirmados (la tendencia
      'range' en ese caso es "sin evidencia", no "rango detectado").
    """
    n = len(closes)
    times = list(times) if times else [None] * n
    if n == 0 or len(highs) != n or len(lows) != n:
        return {
            'trend': 'range', 'labels': [], 'events': [], 'lastEvent': None,
            'swingCount': 0, 'dataSufficient': False,
        }

    swings = _detect_swings(highs, lows, lookback=lookback)
    for s in swings:
        s['time'] = times[s['index']] if s['index'] < len(times) else None

    # --- Etiquetas HH/HL/LH/LL comparando con el swing anterior del mismo tipo
    last_high: Optional[Dict[str, Any]] = None
    last_low: Optional[Dict[str, Any]] = None
    labels: List[str] = []
    for s in swings:
        if s['kind'] == 'swing_high':
            if last_high is not None:
                label = 'HH' if s['price'] > last_high['price'] else 'LH'
                labels.append(label)
                s['label'] = label
            last_high = s
        else:
            if last_low is not None:
                label = 'HL' if s['price'] > last_low['price'] else 'LL'
                labels.append(label)
                s['label'] = label
            last_low = s

    # --- Tendencia actual según el último par de swings con etiqueta
    trend = 'range'
    if last_high is not None and last_low is not None:
        high_label = last_high.get('label')
        low_label = last_low.get('label')
        if high_label == 'HH' and low_label == 'HL':
            trend = 'bullish'
        elif low_label == 'LL' and high_label == 'LH':
            trend = 'bearish'

    # --- Eventos BOS/CHoCH: recorrido secuencial de velas tras la confirmación
    # de cada swing. `ref_high`/`ref_low` son los últimos swings NO rotos.
    events: List[Dict[str, Any]] = []
    pending = list(swings)
    ref_high: Optional[Dict[str, Any]] = None
    ref_low: Optional[Dict[str, Any]] = None
    current_trend: Optional[str] = None  # None = sin establecer

    swing_by_confirm: Dict[int, List[Dict[str, Any]]] = {}
    for s in pending:
        swing_by_confirm.setdefault(s['confirmIndex'], []).append(s)

    for i in range(n):
        for s in swing_by_confirm.get(i, []):
            if s['kind'] == 'swing_high':
                ref_high = s
            else:
                ref_low = s
        close_i = float(closes[i])

        if ref_high is not None and close_i > ref_high['price']:
            if current_trend == 'bearish':
                event_type = 'CHoCH'
            else:
                event_type = 'BOS'
            events.append({
                'type': event_type, 'direction': 'bullish',
                'level': ref_high['price'], 'levelTime': ref_high['time'],
                'brokeIndex': i, 'brokeAt': times[i] if i < len(times) else None,
            })
            current_trend = 'bullish'
            ref_high = None  # el nivel roto no vuelve a disparar (ver docstring)

        if ref_low is not None and close_i < ref_low['price']:
            if current_trend == 'bullish':
                event_type = 'CHoCH'
            else:
                event_type = 'BOS'
            events.append({
                'type': event_type, 'direction': 'bearish',
                'level': ref_low['price'], 'levelTime': ref_low['time'],
                'brokeIndex': i, 'brokeAt': times[i] if i < len(times) else None,
            })
            current_trend = 'bearish'
            ref_low = None

    return {
        'trend': trend,
        'labels': labels[-max_labels:],
        'events': events[-max_events:],
        'lastEvent': events[-1] if events else None,
        'swingCount': len(swings),
        'dataSufficient': len(swings) >= 3,
    }


def compute_chase_analysis(
    closes,
    highs,
    lows,
    atr_series,
    structure: Dict[str, Any],
    times=None,
    extension_atr_mult: float = 1.5,
    min_candles_since: int = 2,
) -> Dict[str, Any]:
    """Análisis anti-FOMO mecánico sobre el último evento estructural (BOS/CHoCH).

    Devuelve {'chaseRisk': bool|None, 'referenceLevel', 'eventType', 'brokeAt',
    'candlesSince', 'extensionAtr', 'retested', 'retestAt', 'thresholdAtrMult',
    'reason'}. chaseRisk=None cuando no hay evento reciente del que medir
    (no se inventa riesgo sin referencia).
    """
    n = len(closes)
    last_event = (structure or {}).get('lastEvent')
    if not last_event or n == 0:
        return {
            'chaseRisk': None, 'referenceLevel': None, 'eventType': None,
            'brokeAt': None, 'candlesSince': None, 'extensionAtr': None,
            'retested': None, 'retestAt': None,
            'thresholdAtrMult': extension_atr_mult,
            'reason': 'no_recent_structure_event',
        }

    broke_index = int(last_event.get('brokeIndex', n - 1))
    level = last_event.get('level')
    direction = last_event.get('direction')

    atr_last = None
    for value in reversed(atr_series or []):
        if value is not None and value > 0:
            atr_last = float(value)
            break

    if level is None or atr_last is None:
        return {
            'chaseRisk': None, 'referenceLevel': level,
            'eventType': last_event.get('type'), 'brokeAt': last_event.get('brokeAt'),
            'candlesSince': max(0, (n - 1) - broke_index), 'extensionAtr': None,
            'retested': None, 'retestAt': None,
            'thresholdAtrMult': extension_atr_mult,
            'reason': 'missing_level_or_atr',
        }

    candles_since = max(0, (n - 1) - broke_index)
    extension_atr = abs(float(closes[-1]) - float(level)) / atr_last

    # Retesteo: alguna vela POSTERIOR al break tocó el nivel con mecha.
    retested = False
    retest_at = None
    times_list = list(times) if times else [None] * n
    for j in range(broke_index + 1, n):
        touched = (
            float(lows[j]) <= float(level) if direction == 'bullish'
            else float(highs[j]) >= float(level)
        )
        if touched:
            retested = True
            retest_at = times_list[j] if j < len(times_list) else None
            break

    chase_risk = bool(
        extension_atr >= extension_atr_mult
        and not retested
        and candles_since >= min_candles_since
    )

    return {
        'chaseRisk': chase_risk,
        'referenceLevel': level,
        'referenceTime': last_event.get('levelTime'),
        'eventType': last_event.get('type'),
        'eventDirection': direction,
        'brokeAt': last_event.get('brokeAt'),
        'candlesSince': candles_since,
        'extensionAtr': round(extension_atr, 2),
        'retested': retested,
        'retestAt': retest_at,
        'thresholdAtrMult': extension_atr_mult,
        'reason': (
            f"extension {extension_atr:.2f} ATR vs threshold {extension_atr_mult} ATR, "
            f"retested={retested}, candlesSince={candles_since}"
        ),
    }
