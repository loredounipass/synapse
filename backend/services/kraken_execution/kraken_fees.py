"""Consulta de comisiones de Kraken (TradeVolume): maker/taker por par + niveles.

Kraken centralizó el cálculo de comisiones (junio 2026): el endpoint spot
`TradeVolume` es ahora la fuente autoritativa tanto para spot como para futuros
(los antiguos endpoints de Futures `/feeschedules` quedaron DEPRECATED y ya no
reflejan las comisiones cobradas). Por eso esta capa usa la clave spot del
usuario (permiso "Query Funds", la misma de Balance/TradeBalance).

Correspondencia con el tipo de orden (lo que pregunta el modelo):
  - comisión MAKER -> órdenes LIMIT que descansan en el libro (añaden liquidez).
  - comisión TAKER -> órdenes MARKET (retiran liquidez) y límites agresivos.

Los valores devueltos por Kraken son porcentajes sobre el nocional de la orden
(ej: "0.1000" = 0.10%).
"""

import logging
from typing import Any, Dict, List, Optional

from services.kraken_execution.kraken_client import kraken_private_post
from services.kraken_execution.kraken_errors import KrakenExecutionError
from services.kraken_execution.kraken_pairs import perp_to_spot_symbol, resolve_kraken_pair

logger = logging.getLogger(__name__)


def get_trade_volume(
    pairs: Optional[List[str]] = None,
    fee_schedule: bool = True,
) -> Dict[str, Any]:
    """Llama el endpoint privado `TradeVolume`. Devuelve el campo `result`.

    `pairs`: lista de pares Kraken (ej: ["XBTUSDT"]). Si se omite, Kraken
    devuelve el volumen pero NO las comisiones por par.
    `fee_schedule`: añade la tabla completa de niveles (`schedules`).
    """
    fields: Dict[str, Any] = {}
    if pairs:
        fields["pair"] = ",".join(pairs)
    if fee_schedule:
        fields["fee_schedule"] = "true"
    return kraken_private_post("TradeVolume", fields) or {}


def _pick_fee_entry(fees: Any, pair: Optional[str]) -> Optional[Dict[str, Any]]:
    """Extrae la entrada de comisiones del par consultado desde {par: {...}}.

    La clave que usa Kraken puede ser el par consultado o su nombre canónico
    (ej: 'XXBTZUSD'); al consultar un solo par se tolera tomar la primera.
    """
    if not isinstance(fees, dict) or not fees:
        return None
    if pair and isinstance(fees.get(pair), dict):
        return fees[pair]
    first = next(iter(fees.values()), None)
    return first if isinstance(first, dict) else None


def _fee_pct(entry: Optional[Dict[str, Any]]) -> Optional[float]:
    """Tasa 'fee' de una entrada como porcentaje (float), o None."""
    if not isinstance(entry, dict) or entry.get("fee") is None:
        return None
    try:
        return round(float(entry["fee"]), 4)
    except (TypeError, ValueError):
        return None


def _resolve_query_pair(symbol: str, market: str) -> Optional[str]:
    """Par Kraken spot a consultar para un símbolo (los perpetuos usan su subyacente)."""
    query_symbol = symbol
    if str(market or "").strip().lower() == "crypto_perp":
        query_symbol = perp_to_spot_symbol(symbol) or symbol
    return resolve_kraken_pair(query_symbol, "crypto")


def get_fees(
    symbol: Optional[str] = None,
    market: str = "crypto",
    fee_schedule: bool = True,
) -> Dict[str, Any]:
    """Devuelve comisiones maker (limit) / taker (market) + volumen 30 días.

    Si `symbol` se indica, resuelve el par Kraken y consulta sus comisiones.
    Para perpetuos ('crypto_perp') se consulta el par spot subyacente: el
    servicio centralizado determina el mismo nivel por volumen de 30 días.

    Lanza KrakenExecutionError si faltan credenciales, el par no existe o la
    API falla (lo traduce el caller).
    """
    pair = None
    fields: Dict[str, Any] = {}
    if symbol:
        pair = _resolve_query_pair(symbol, market)
        if not pair:
            raise KrakenExecutionError(
                f"No se pudo resolver el par Kraken spot para {symbol}.",
                code="NO_PAIR",
            )
        fields["pair"] = pair
    if fee_schedule:
        fields["fee_schedule"] = "true"

    result = kraken_private_post("TradeVolume", fields) or {}

    taker = _pick_fee_entry(result.get("fees"), pair)
    maker = _pick_fee_entry(result.get("fees_maker"), pair)

    data: Dict[str, Any] = {
        "symbol": symbol,
        "market": market,
        "pair": pair,
        "volume_30d": result.get("volume"),
        "fee_currency": result.get("currency"),
        "maker_fee_pct": _fee_pct(maker),  # órdenes LIMIT (añaden liquidez)
        "taker_fee_pct": _fee_pct(taker),  # órdenes MARKET (retiran liquidez)
        "maker": maker,
        "taker": taker,
        "notes": (
            "maker_fee_pct aplica a órdenes limit que descansan en el libro "
            "(maker); taker_fee_pct aplica a órdenes market (taker). Valores en "
            "% sobre el nocional. Fuente: servicio centralizado de comisiones de "
            "Kraken (TradeVolume), válido para spot y futuros."
        ),
    }
    if fee_schedule:
        data["schedule"] = result.get("schedules") or []
    return data