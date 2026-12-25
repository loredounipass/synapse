"""Mapa ESTIMADO de clusters de liquidación (perpetuos).

HONESTIDAD ANTÉGRADA — leer antes de usar:
  Los exchanges NO publican el mapa de liquidaciones en vivo. Este módulo
  estima zonas potenciales de cascada con un modelo transparente:

    1. Las entradas apalancadas se aglomeran alrededor de niveles de precio
       relevantes (swings de liquidez 2L/2R ya confirmados por el sistema:
       son los niveles donde el trader retail/institucional típicamente entra).
    2. Para cada nivel de entrada y cada tier de apalancamiento L ∈ {10, 25,
       50, 100} con margen de mantenimiento MMR (default 0.5%, valor típico
       en perpetuals mayores):
         liquidación LONG  ≈ entry × (1 − 1/L + MMR)
         liquidación SHORT ≈ entry × (1 + 1/L − MMR)
    3. Los clusters se fusionan si caen a < 0.25% entre sí y se descartan si
       quedan a > 15% del precio actual (ruido para operativa de corto plazo).

  El resultado es una ESTIMACIÓN de baja confianza: contexto de dónde podrían
  acelerarse las liquidaciones, NUNCA un dato ejecutado ni una certeza. El
  consumer (prompt/agente) debe divulgar SIEMPRE la naturaleza estimada junto
  con el mapa (ver constante DISCLAIMER).
"""

from typing import Any, Dict, List, Optional

# Tiers de apalancamiento más comunes en perps retail/institucional.
LEVERAGE_TIERS = (10, 25, 50, 100)
# Margen de mantenimiento típico (0.5%) en perpetuals de mayores.
MAINTENANCE_MARGIN_RATE = 0.005
# Fusión de clusters cercanos y recorte de distancia (ruido).
CLUSTER_MERGE_PCT = 0.25
MAX_DISTANCE_PCT = 15.0

DISCLAIMER = (
    "ESTIMADO a partir de la estructura de precios (swings 2L/2R) y tiers de "
    "apalancamiento típicos; NO es dato de liquidaciones del exchange. Úsalo "
    "como contexto de zonas potenciales de cascada, nunca como certeza."
)

METHODOLOGY = (
    "liq_long ≈ entry×(1−1/L+MMR), liq_short ≈ entry×(1+1/L−MMR), "
    "MMR=0.5%, L∈{10,25,50,100}, clusters fundidos a <0.25% y recortados a "
    "<=15% de distancia del precio"
)


def _liquidation_price(entry_level: float, leverage: int, side: str,
                       mmr: float = MAINTENANCE_MARGIN_RATE) -> float:
    """Precio estimado de liquidación para una entrada en `entry_level`."""
    if side == 'long':
        return entry_level * (1.0 - 1.0 / leverage + mmr)
    return entry_level * (1.0 + 1.0 / leverage - mmr)


def estimate_liquidation_map(
    price: Optional[float],
    swing_highs: Optional[List[float]] = None,
    swing_lows: Optional[List[float]] = None,
    open_interest: Optional[float] = None,
    funding_rate: Optional[float] = None,
    max_clusters: int = 3,
    leverage_tiers=LEVERAGE_TIERS,
    mmr: float = MAINTENANCE_MARGIN_RATE,
) -> Dict[str, Any]:
    """Estima clusters de liquidación above/below el precio actual.

    swing_highs/swing_lows: niveles de entrada proxy (swings de liquidez
    confirmados). Solo se consideran niveles del lado correcto (longs se
    liquidan POR DEBAJO del precio, shorts POR ENCIMA).
    """
    base: Dict[str, Any] = {
        'longs': [], 'shorts': [],
        'source': 'estimated_from_price_structure_and_oi',
        'confidence': 'low',
        'disclaimer': DISCLAIMER,
        'methodology': METHODOLOGY,
        'openInterest': open_interest,
        'fundingRate': funding_rate,
        'maintenanceMarginRate': mmr,
        'leverageTiers': list(leverage_tiers),
        'note': None,
    }
    if price is None or price <= 0:
        base['note'] = 'precio actual no disponible: mapa no estimable'
        return base
    if not swing_highs and not swing_lows:
        base['note'] = 'sin swings de liquidez confirmados: mapa no estimable'
        return base

    price = float(price)

    def _build(side: str, levels: List[float]) -> List[Dict[str, Any]]:
        raw: List[Dict[str, Any]] = []
        for entry in levels:
            entry = float(entry)
            if entry <= 0:
                continue
            for lev in leverage_tiers:
                liq_price = _liquidation_price(entry, lev, side, mmr)
                distance_pct = abs(liq_price - price) / price * 100.0
                if distance_pct > MAX_DISTANCE_PCT:
                    continue
                if side == 'long' and liq_price >= price:
                    continue  # longs se liquidan por debajo del precio
                if side == 'short' and liq_price <= price:
                    continue  # shorts se liquidan por encima del precio
                raw.append({'price': liq_price, 'tier': lev, 'entryProxy': entry,
                            'distancePct': distance_pct})
        # Más cercanos al precio primero (es lo que el tape alcanza a ver).
        raw.sort(key=lambda r: r['distancePct'])
        clusters: List[Dict[str, Any]] = []
        for item in raw:
            merged = False
            for cluster in clusters:
                if abs(item['price'] - cluster['priceLevel']) / price * 100.0 < CLUSTER_MERGE_PCT:
                    cluster['leverageTiers'].append(item['tier'])
                    cluster['entryProxies'].add(item['entryProxy'])
                    merged = True
                    break
            if not merged:
                clusters.append({
                    'priceLevel': item['price'],
                    'distancePct': round(item['distancePct'], 2),
                    'leverageTiers': [item['tier']],
                    'entryProxies': {item['entryProxy']},
                })
            if len(clusters) >= max_clusters:
                break
        out = []
        for cluster in clusters:
            out.append({
                'priceLevel': round(cluster['priceLevel'], 8),
                'distancePct': cluster['distancePct'],
                'leverageTiers': sorted(set(cluster['leverageTiers'])),
                'entryProxies': sorted(cluster['entryProxies']),
            })
        return out

    longs = _build('long', swing_lows or [])
    shorts = _build('short', swing_highs or [])

    base['longs'] = longs
    base['shorts'] = shorts
    if not longs and not shorts:
        base['note'] = (
            f'sin clusters estimables dentro de {MAX_DISTANCE_PCT}% del precio '
            f'({price}): los swings confirmados están demasiado lejos'
        )
    return base
