"""Trading por WebSocket con fallback REST (escritura en tiempo real).

Kraken permite colocar/cancelar órdenes por el mismo socket privado
(`addOrder` / `cancelOrder`). Esta capa prefiere el WebSocket cuando la
conexión está activa y cae a REST únicamente ante fallos de TRANSPORTE
(no conectado / timeout / red). Un rechazo definitivo de Kraken (saldo
insuficiente, par inválido, etc.) NO hace fallback: se propaga como error.

Nota: la API WebSocket v1 de Kraken expone addOrder y cancelOrder, pero NO
la modificación de órdenes (EditOrder REST está deprecada → AmendOrder). Las
modificaciones siguen por REST `EditOrder` hasta migrar a la WebSocket v2
unificada (`amend_order`).
"""

import logging
from typing import Optional

from services.kraken_execution.kraken_errors import KrakenExecutionError
from services.kraken_execution.kraken_orders import (
    add_order,
    cancel_order,
    map_kraken_status,
)
from services.kraken_execution.kraken_pairs import resolve_kraken_pair, rest_pair_to_ws_pair
from services.kraken_execution.kraken_ws_client import (
    WS_TRANSPORT_ERROR_CODES,
    get_default_ws_client,
)

logger = logging.getLogger(__name__)

TRADING_TIMEOUT_SECONDS = 10.0


def ws_pair_from_symbol(symbol: str, market: str = "crypto") -> Optional[str]:
    """Símbolo canónico de Synapse → par WebSocket SPOT de Kraken ('BTCUSDT' → 'XBT/USDT').

    Exclusivo de spot: los perpetuos NO operan por la WebSocket spot (usan la
    API REST de Kraken Futures), por lo que devuelven None para otros mercados.
    """
    if str(market or "").strip().lower() != "crypto":
        return None
    rest_pair = resolve_kraken_pair(symbol, "crypto")
    return rest_pair_to_ws_pair(rest_pair) if rest_pair else None


def _ws_add_order(
    client,
    ws_pair: str,
    order_side: str,
    ordertype: str,
    volume,
    price=None,
    price2=None,
    oflags=None,
    expiretm=None,
) -> dict:
    message = {
        "event": "addOrder",
        "token": client.get_token(),
        "pair": ws_pair,
        "type": str(order_side).lower(),
        "ordertype": str(ordertype).lower(),
        "volume": str(volume),
    }
    if price is not None:
        message["price"] = str(price)
    if price2 is not None:
        message["price2"] = str(price2)
    if oflags:
        message["oflags"] = oflags
    if expiretm is not None:
        message["expiretm"] = str(expiretm)

    resp = client.request_trading(message, "addOrderStatus", timeout=TRADING_TIMEOUT_SECONDS)
    status = str(resp.get("status") or "").lower()
    if status in ("error", "rejected", "invalid"):
        raise KrakenExecutionError(
            f"Kraken WS rechazó la orden: {resp.get('descr') or resp}",
            code="WS_ORDER_REJECTED",
            result=resp,
        )

    txid = resp.get("txid")
    txids = txid if isinstance(txid, list) else ([txid] if txid else [])
    descr = resp.get("descr")
    return {
        "txid": txids[0] if txids else None,
        "txids": txids,
        "descr": descr if isinstance(descr, dict) else {"order": str(descr or "")},
        "status": map_kraken_status(status or "ok"),
        "transport": "websocket",
    }


def submit_order(
    pair: str,
    order_side: str,
    ordertype: str,
    volume,
    price=None,
    price2=None,
    oflags=None,
    expiretm=None,
) -> dict:
    """Coloca una orden por WebSocket si hay conexión; si no, por REST.

    `pair` es el par REST de Kraken (ej: 'XBTUSDT'); se convierte al par WS
    ('XBT/USDT') automáticamente. Devuelve la misma forma normalizada que
    `kraken_orders.add_order` ({txid, txids, descr, status}) + `transport`.
    """
    client = get_default_ws_client()
    if client is not None and client.is_connected:
        ws_pair = rest_pair_to_ws_pair(pair)
        if ws_pair:
            try:
                return _ws_add_order(
                    client, ws_pair, order_side, ordertype, volume,
                    price, price2, oflags, expiretm,
                )
            except KrakenExecutionError as exc:
                if exc.code not in WS_TRANSPORT_ERROR_CODES:
                    raise  # rechazo definitivo de Kraken: no reintentar por REST
                logger.warning(
                    f"[KrakenWS] addOrder por WS falló ({exc.code}); fallback REST: {exc}"
                )

    result = add_order(
        pair=pair, order_side=order_side, ordertype=ordertype, volume=volume,
        price=price, price2=price2, oflags=oflags, expiretm=expiretm,
    )
    result["transport"] = "rest"
    return result


def cancel_order_router(txid: str) -> dict:
    """Cancela una orden por WebSocket si hay conexión; si no, por REST."""
    client = get_default_ws_client()
    if client is not None and client.is_connected:
        try:
            resp = client.request_trading(
                {
                    "event": "cancelOrder",
                    "token": client.get_token(),
                    "txid": txid,
                },
                "cancelOrderStatus",
                timeout=TRADING_TIMEOUT_SECONDS,
            )
            status = str(resp.get("status") or "").lower()
            if status == "error":
                raise KrakenExecutionError(
                    f"Kraken WS no pudo cancelar {txid}: {resp}",
                    code="WS_CANCEL_REJECTED",
                    result=resp,
                )
            return {"count": resp.get("count", 1), "pending": resp.get("pending"), "transport": "websocket"}
        except KrakenExecutionError as exc:
            if exc.code not in WS_TRANSPORT_ERROR_CODES:
                raise
            logger.warning(
                f"[KrakenWS] cancelOrder por WS falló ({exc.code}); fallback REST: {exc}"
            )

    result = cancel_order(txid)
    result["transport"] = "rest"
    return result
