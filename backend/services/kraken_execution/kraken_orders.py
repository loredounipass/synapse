"""Órdenes Kraken: abiertas, cerradas, crear, modificar y cancelar.

Permisos de API usados: Query Open Orders, Query Closed Orders,
Create & Modify Orders, Cancel & Close Orders.

`add_order` es la única función que envía dinero real y solo la invocan:
  - el planner de ejecución automática (setup ACTIVATED), y
  - la tool MCP kraken_place_order bajo confirmación explícita del usuario.
"""

from services.kraken_execution.kraken_client import (
    kraken_private_post,
    normalize_keyed_dict,
)

# Estados canónicos internos -> valor Kraken de descr.status
STATUS_MAP = {
    "pending": "PENDING",
    "placed": "PENDING",
    "ok": "OPEN",
    "open": "OPEN",
    "partially_filled": "PARTIALLY_FILLED",
    "filled": "FILLED",
    "closed": "FILLED",
    "canceled": "CANCELED",
    "cancelled": "CANCELED",
    "expired": "EXPIRED",
    "error": "ERROR",
    "replaced": "REPLACED",
    "triggered": "TRIGGERED",
}


def map_kraken_status(raw_status) -> str:
    """Normaliza el status de Kraken ('ok', 'canceled', ...) a canónico."""
    return STATUS_MAP.get(str(raw_status or "").strip().lower(), "PENDING")


def get_open_orders(txid=None) -> dict:
    """Órdenes abiertas (endpoint OpenOrders).

    Kraken devuelve `open` como DICT indexado por txid; se aplana a LISTA
    (inyectando txid) para que el frontend pueda iterarlo con `.map()`.
    """
    fields = {"txid": txid} if txid else {}
    result = kraken_private_post("OpenOrders", fields) or {}
    open_orders = normalize_keyed_dict(result, "open", "txid")
    return {"open": open_orders, "count": len(open_orders)}


def get_closed_orders(txid=None, trade_token=None) -> dict:
    """Órdenes cerradas/históricas (endpoint ClosedOrders).

    Kraken devuelve `closed` como DICT indexado por txid; se aplana a LISTA
    (inyectando txid). `ClosedOrders` es el endpoint de historial y no filtra
    por txid en el API, así que el filtro por `txid` se aplica en Python.
    """
    fields = {}
    if trade_token:
        fields["trade_token"] = trade_token
    result = kraken_private_post("ClosedOrders", fields) or {}
    closed = normalize_keyed_dict(result, "closed", "txid")
    if txid:
        wanted = txid if isinstance(txid, list) else [txid]
        closed = [o for o in closed if o.get("txid") in wanted]
    return {"closed": closed, "count": len(closed)}


def add_order(
    pair: str,
    order_side: str,
    ordertype: str,
    volume,
    price=None,
    price2=None,
    oflags=None,
    starttm=None,
    expiretm=None,
    validate: bool = True,
) -> dict:
    """Crea una orden (endpoint AddOrder). Devuelve {txid, txids, descr, status}.

    `ordertype`: 'limit' | 'market' | 'stop-loss' | 'take-profit'.
    Para limit, `price` es obligatorio; para stop-loss/take-profit, `price`
    es el precio disparador.
    """
    fields = {
        "pair": pair,
        "type": str(order_side).lower(),
        "ordertype": str(ordertype).lower(),
        "volume": str(volume),
    }
    if price is not None:
        fields["price"] = str(price)
    if price2 is not None:
        fields["price2"] = str(price2)
    if oflags:
        fields["oflags"] = oflags
    if starttm is not None:
        fields["starttm"] = str(starttm)
    if expiretm is not None:
        fields["expiretm"] = str(expiretm)
    if not validate:
        fields["validate"] = "false"

    result = kraken_private_post("AddOrder", fields) or {}
    descr = result.get("descr") or {}
    txids = result.get("txid") or []
    return {
        "txid": txids[0] if txids else None,
        "txids": txids,
        "descr": descr,
        "status": map_kraken_status(descr.get("status")),
    }


def edit_order(txid: str, pair: str, price=None, price2=None) -> dict:
    """Modifica precio (y price2) de una orden abierta (endpoint EditOrder)."""
    fields = {"txid": txid, "pair": pair}
    if price is not None:
        fields["price"] = str(price)
    if price2 is not None:
        fields["price2"] = str(price2)
    result = kraken_private_post("EditOrder", fields) or {}
    descr = result.get("descr") or {}
    return {"descr": descr, "status": map_kraken_status(descr.get("status"))}


def cancel_order(txid: str) -> dict:
    """Cancela una orden abierta (endpoint CancelOrder)."""
    result = kraken_private_post("CancelOrder", {"txid": txid}) or {}
    return {"count": result.get("count"), "pending": result.get("pending")}


def cancel_all_orders() -> dict:
    """Cancela todas las órdenes abiertas (endpoint CancelAll)."""
    result = kraken_private_post("CancelAll", {}) or {}
    return {"count": result.get("count")}
