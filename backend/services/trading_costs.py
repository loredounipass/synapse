"""Costos reales de operación: fees, slippage y funding -> R:R NETO.

HONESTIDAD DE LAS TARIFAS (nada inventado):
  Las comisiones por defecto son ESTIMACIONES del tier público base de cada
  proveedor (etiquetadas `verify: True` en el schedule). El tier real del
  usuario depende de su volumen/divisas y NO se conoce desde el backend:
    - Override por variables de entorno:
        SYNAPSE_FEES_<PROVIDER>_TAKER_PCT / SYNAPSE_FEES_<PROVIDER>_MAKER_PCT
        SYNAPSE_SLIPPAGE_BPS
    - Override por parámetro en cada llamada (el agente puede pasar el tier
      real si el usuario lo declara).
  Toda salida incluye `assumptions` con el origen de cada número: el modelo
  DEBE divulgar que las fees son estimaciones del tier base salvo que el
  usuario declare las suyas.

MODELO DE COSTOS (documentado, en % del nocional):
  - fees_pct  = fee_entrada + fee_salida  (salida siempre taker: stops y
    targets se ejecutan a mercado; entrada maker solo si se indica).
  - slippage_pct = 2 × slippage_bps / 10000  (adverso en las dos piernas).
  - funding_pct (SOLO crypto_perp): la tasa se recibe como DECIMAL por
    intervalo de funding (p. ej. 0.0001 = 0.01% cada 8h). Convención de
    mercado: funding POSITIVO = los LONG pagan a los SHORT.
      long:  costo += rate × (hold_hours / interval_hours) × 100
      short: costo -= rate × (hold_hours / interval_hours) × 100
    Sin `expected_hold_hours` o sin rate → funding NO se estima (None + nota):
    no se inventa la tenencia.
  - R:R neto = (reward_pct − total_cost_pct) / (risk_pct + total_cost_pct)
    (los costos mermen la recompensa Y agrandan el riesgo efectivo).
"""

import logging
import os
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

# Estimaciones del tier público base (verificar con el exchange; override por env).
# 'alpaca' es 0 porque las acciones US son commission-free (dato, no estimación).
PROVIDER_FEE_SCHEDULE: Dict[str, Optional[Dict[str, Any]]] = {
    'binance': {
        'taker_pct': 0.10, 'maker_pct': 0.10,
        'source': 'public_base_tier_estimate', 'verify': True,
    },
    'coinbase': {
        'taker_pct': 0.60, 'maker_pct': 0.30,
        'source': 'public_base_tier_estimate (Advanced Trade)', 'verify': True,
    },
    'kraken': {
        'taker_pct': 0.25, 'maker_pct': 0.15,
        'source': 'public_base_tier_estimate (spot)', 'verify': True,
    },
    'kraken_futures': {
        'taker_pct': 0.05, 'maker_pct': 0.02,
        'source': 'public_base_tier_estimate (perpetuals)', 'verify': True,
    },
    'alpaca': {
        'taker_pct': 0.0, 'maker_pct': 0.0,
        'source': 'us_equities_commission_free', 'verify': False,
    },
    'yahoo': None,  # no es venue de ejecución
}

DEFAULT_SLIPPAGE_BPS = 5.0  # estimación conservadora para crypto líquido
DEFAULT_FUNDING_INTERVAL_HOURS = 8.0


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or str(raw).strip() == '':
        return default
    try:
        return float(raw)
    except (TypeError, ValueError):
        logger.warning(f"[TradingCosts] {name} inválido ({raw!r}); usando default {default}")
        return default


def get_fee_schedule(provider: str, market: str = 'crypto') -> Optional[Dict[str, Any]]:
    """Schedule de fees del proveedor con overrides de entorno aplicados.

    Para 'crypto_perp' en Kraken se usa el schedule de futuros
    (kraken_futures); el resto de mercados usa el del proveedor.
    """
    key = str(provider or '').lower().strip()
    if market == 'crypto_perp' and key == 'kraken':
        key = 'kraken_futures'
    schedule = PROVIDER_FEE_SCHEDULE.get(key)
    if schedule is None:
        return None
    out = dict(schedule)
    env_key = key.upper()
    if os.getenv(f'SYNAPSE_FEES_{env_key}_TAKER_PCT') is not None:
        out['taker_pct'] = _env_float(f'SYNAPSE_FEES_{env_key}_TAKER_PCT', out['taker_pct'])
        out['source'] = 'environment_override'
        out['verify'] = False
    if os.getenv(f'SYNAPSE_FEES_{env_key}_MAKER_PCT') is not None:
        out['maker_pct'] = _env_float(f'SYNAPSE_FEES_{env_key}_MAKER_PCT', out['maker_pct'])
        out['source'] = 'environment_override'
        out['verify'] = False
    return out


def estimate_trade_costs(
    direction: str,
    entry: float,
    stop: float,
    take_profit: float,
    provider: str = 'binance',
    market: str = 'crypto',
    funding_rate: Optional[float] = None,
    funding_interval_hours: float = DEFAULT_FUNDING_INTERVAL_HOURS,
    expected_hold_hours: Optional[float] = None,
    slippage_bps: Optional[float] = None,
    taker_fee_pct: Optional[float] = None,
    maker_fee_pct: Optional[float] = None,
    maker_entry: bool = False,
) -> Dict[str, Any]:
    """Calcula el desglose de costos y el R:R NETO de un trade planeado.

    direction: 'LONG' | 'SHORT'. Precios en la moneda del par. `funding_rate`
    es el decimal POR intervalo (lo que reporta el ticker del exchange).
    Devuelve None-safe: cualquier dato ausente se reporta como None con su
    nota; nunca se rellena con cero inventado.
    """
    direction = str(direction or '').upper()
    assumptions = []

    result: Dict[str, Any] = {
        'direction': direction,
        'gross_rr_ratio': None,
        'net_rr_ratio': None,
        'risk_pct': None,
        'reward_pct': None,
        'fees_pct': None,
        'slippage_pct': None,
        'funding_pct': None,
        'total_cost_pct': None,
        'fee_source': None,
        'assumptions': assumptions,
    }

    try:
        entry_f = float(entry)
        stop_f = float(stop)
        tp_f = float(take_profit)
    except (TypeError, ValueError):
        assumptions.append('precios de entrada/stop/target no numéricos: costos no calculables')
        return result
    if entry_f <= 0 or direction not in ('LONG', 'SHORT'):
        assumptions.append('entrada no positiva o dirección desconocida')
        return result

    if direction == 'LONG':
        risk_pct = (entry_f - stop_f) / entry_f * 100.0
        reward_pct = (tp_f - entry_f) / entry_f * 100.0
    else:
        risk_pct = (stop_f - entry_f) / entry_f * 100.0
        reward_pct = (entry_f - tp_f) / entry_f * 100.0

    if risk_pct <= 0:
        assumptions.append('riesgo estructural <= 0 (stop en entrada o del lado incorrecto): R:R no calculable')
        return result
    if reward_pct <= 0:
        assumptions.append('recompensa estructural <= 0 (target del lado incorrecto): revisar niveles')

    result['risk_pct'] = round(risk_pct, 4)
    result['reward_pct'] = round(reward_pct, 4)
    result['gross_rr_ratio'] = round(reward_pct / risk_pct, 2) if reward_pct > 0 else None

    # --- Fees
    schedule = get_fee_schedule(provider, market)
    fees_pct = None
    taker_pct: Optional[float] = None
    maker_pct: Optional[float] = None
    if taker_fee_pct is not None and maker_fee_pct is not None:
        taker_pct, maker_pct = float(taker_fee_pct), float(maker_fee_pct)
        result['fee_source'] = 'caller_override'
        assumptions.append('fees proporcionadas por el caller (override explícito)')
    elif schedule is not None:
        taker_pct, maker_pct = float(schedule['taker_pct']), float(schedule['maker_pct'])
        result['fee_source'] = schedule.get('source', 'unknown')
        if schedule.get('verify'):
            assumptions.append(
                f"fees = estimación del tier público base ({result['fee_source']}): "
                "divulgar que el tier real del usuario puede diferir; override vía "
                "SYNAPSE_FEES_<PROVIDER>_{TAKER,MAKER}_PCT o parámetros"
            )
    else:
        assumptions.append(
            f"sin schedule de fees conocido para provider={provider!r}: fees NO estimadas "
            "(no se inventan); pasar taker_fee_pct/maker_fee_pct explícitos"
        )

    if taker_pct is not None:
        entry_fee = maker_pct if (maker_entry and maker_pct is not None) else taker_pct
        exit_fee = taker_pct  # salidas (SL/TP) ejecutan a mercado = taker
        fees_pct = float(entry_fee) + float(exit_fee)
        result['fees_pct'] = round(fees_pct, 4)
        assumptions.append(
            f"entrada {'MAKER' if maker_entry else 'TAKER'} {entry_fee}% + salida TAKER {exit_fee}%"
        )

    # --- Slippage
    slip_bps = _env_float('SYNAPSE_SLIPPAGE_BPS', DEFAULT_SLIPPAGE_BPS) if slippage_bps is None else float(slippage_bps)
    slippage_pct = 2.0 * slip_bps / 10000.0 * 100.0
    result['slippage_pct'] = round(slippage_pct, 4)
    assumptions.append(f"slippage estimado {slip_bps:g} bps por pierna (adverso en entrada y salida)")

    # --- Funding (solo perps, solo con datos)
    funding_pct = None
    if market == 'crypto_perp':
        if funding_rate is None:
            assumptions.append('funding: tasa no disponible en el feed -> NO estimada')
        elif expected_hold_hours is None or float(expected_hold_hours) <= 0:
            assumptions.append(
                'funding: sin `expected_hold_hours` -> NO estimado (no se inventa la tenencia)'
            )
        else:
            periods = float(expected_hold_hours) / float(funding_interval_hours or DEFAULT_FUNDING_INTERVAL_HOURS)
            rate_pct_per_period = float(funding_rate) * 100.0
            # Funding positivo = longs pagan a shorts (convención de mercado).
            signed = rate_pct_per_period * periods
            funding_pct = signed if direction == 'LONG' else -signed
            result['funding_pct'] = round(funding_pct, 6)
            who = 'PAGA' if funding_pct > 0 else ('COBRA' if funding_pct < 0 else 'NEUTRO')
            assumptions.append(
                f"funding {rate_pct_per_period:.4f}%/intervalo × {periods:.2f} intervalos "
                f"({expected_hold_hours:g}h): la posición {who} {abs(funding_pct):.4f}% del nocional"
            )
    else:
        assumptions.append('mercado spot/acciones: sin funding (no aplica)')

    # --- Total y R:R neto
    cost_components = [c for c in (fees_pct, slippage_pct, funding_pct) if c is not None]
    if cost_components:
        total_cost_pct = sum(cost_components)
        result['total_cost_pct'] = round(total_cost_pct, 4)
        if reward_pct > 0:
            denominator = risk_pct + total_cost_pct
            if denominator > 0:
                result['net_rr_ratio'] = round((reward_pct - total_cost_pct) / denominator, 2)
            else:
                assumptions.append('denominador neto <= 0: R:R neto no calculable')
        if funding_pct is None and market == 'crypto_perp':
            assumptions.append(
                'el R:R neto EXCLUYE funding (dato ausente): revelarlo como cota superior optimista'
            )
    else:
        assumptions.append('sin componentes de costo calculables: net_rr_ratio = gross_rr_ratio')
        result['net_rr_ratio'] = result['gross_rr_ratio']

    return result
