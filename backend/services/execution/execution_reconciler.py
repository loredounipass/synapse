"""Reconciliación: sincroniza el estado de las órdenes enviadas con Kraken.

Corre periódicamente en el worker (`workers/reconcile_job.py`):
  1. Órdenes SPOT PENDING/OPEN/PARTIALLY_FILLED → OpenOrders + OrdersInfo
     detectan fills, cancelaciones o expiraciones.
  2. Órdenes de FUTUROS (crypto_perp) → se consultan vía Kraken Futures
     openorders. (Reconocimiento best-effort: si la orden ya no está abierta se
     marca FILLED; verificar posiciones grandes en la cuenta de Derivatives.)
  3. Setups en estado terminal (CLOSED/INVALIDATED/CANCELLED) → se cancelan las
     protecciones SL/TP huérfanas (spot o futuros según el venue) y se detiene
     su bot.
"""

import logging
from typing import Any, Callable, Dict, List, Optional

from database import execution_store, setups_store
from services.execution import bot_registry
from services.kraken_execution import (
    KrakenExecutionError,
    get_closed_orders,
    get_open_orders,
    kraken_futures_client,
)
from services.kraken_execution.kraken_ws_trading import cancel_order_router

logger = logging.getLogger(__name__)

TERMINAL_SETUP_STATUSES = ("CLOSED", "INVALIDATED", "CANCELLED")


def _emit(emitter: Optional[Callable], event: str, data: Dict[str, Any]):
    if emitter is None:
        return
    try:
        emitter(event, data)
    except Exception as exc:
        logger.warning(f"[Reconciler] Error emitiendo {event}: {exc}")


def _is_futures(row: Dict[str, Any]) -> bool:
    return str(row.get("market") or "").lower() == "crypto_perp"


def _map_kraken_order_status(raw_status) -> str:
    """Mapea el status de una orden cerrada/abierta de Kraken spot a canónico."""
    status = str(raw_status or "").strip().lower()
    if status in ("ok", "open"):
        return "OPEN"
    if status in ("canceled", "cancelled"):
        return "CANCELED"
    if status == "expired":
        return "EXPIRED"
    if status in ("filled", "closed", "done"):
        return "FILLED"
    if status == "error":
        return "ERROR"
    if status in ("pending", "placed"):
        return "PENDING"
    if status == "partially_filled":
        return "PARTIALLY_FILLED"
    return "PENDING"


def _extract_avg_price(order_info: dict) -> Optional[float]:
    executed = order_info.get("executed") or {}
    avg = executed.get("avg_price")
    if avg is None:
        return None
    try:
        return float(avg)
    except (TypeError, ValueError):
        return None


def _reconcile_spot(row: Dict[str, Any], stats: Dict[str, Any], emitter):
    txid = row.get("kraken_txid")
    if not txid:
        return

    open_orders = get_open_orders(txid=txid)
    still_open = any(o.get("txid") == txid for o in open_orders.get("open", []))
    if still_open:
        return

    closed = get_closed_orders(txid=txid)
    match = next(
        (o for o in closed.get("closed", []) if o.get("txid") == txid), None
    )
    if match:
        status = _map_kraken_order_status(match.get("status"))
        avg = _extract_avg_price(match)
        execution_store.update_order_status(
            row["id"], status, avg_fill_price=avg, filled=(status == "FILLED")
        )
        stats["updated"] += 1
        _emit(emitter, "kr_order_update", {
            "order_id": row.get("id"),
            "setup_id": row.get("setup_id"),
            "symbol": row.get("symbol"),
            "market": row.get("market"),
            "status": status,
            "avg_fill_price": avg,
        })
    else:
        execution_store.update_order_status(
            row["id"],
            "ERROR",
            error="Orden no encontrada en Kraken (OpenOrders/OrdersInfo).",
        )
        stats["updated"] += 1
        logger.warning(f"[Reconciler] Orden spot {txid} desaparecida de Kraken; marcada ERROR.")


def _reconcile_futures(row: Dict[str, Any], stats: Dict[str, Any], emitter):
    """Best-effort para futuros: si la orden ya no está abierta, se marca FILLED."""
    order_id = row.get("kraken_txid")
    if not order_id:
        return

    payload = kraken_futures_client.get_open_orders()
    open_orders = payload.get("openOrders") or payload.get("orders") or []
    open_ids = set()
    for o in open_orders:
        if isinstance(o, dict):
            oid = o.get("orderId") or o.get("order_id")
            if oid:
                open_ids.add(str(oid))

    if order_id in open_ids:
        return  # todavía abierta

    execution_store.update_order_status(
        row["id"], "FILLED", avg_fill_price=row.get("entry_price"), filled=True
    )
    stats["updated"] += 1
    _emit(emitter, "kr_order_update", {
        "order_id": row.get("id"),
        "setup_id": row.get("setup_id"),
        "symbol": row.get("symbol"),
        "market": row.get("market"),
        "status": "FILLED",
        "avg_fill_price": row.get("entry_price"),
    })
    logger.info(
        f"[Reconciler] Orden futuros {order_id} ya no está abierta; marcada FILLED "
        f"(best-effort — verificar en la cuenta de Derivatives)."
    )


def reconcile_once(emitter: Optional[Callable] = None) -> Dict[str, Any]:
    """Sincroniza una ronda de órdenes abiertas contra su venue (spot/futuros)."""
    stats: Dict[str, Any] = {"checked": 0, "updated": 0, "errors": 0}
    try:
        open_rows = execution_store.list_open_orders(limit=50)
    except Exception as exc:
        logger.warning(f"[Reconciler] No se pudo leer execution_orders: {exc}")
        return stats

    for row in open_rows:
        stats["checked"] += 1
        try:
            if _is_futures(row):
                _reconcile_futures(row, stats, emitter)
            else:
                _reconcile_spot(row, stats, emitter)
        except KrakenExecutionError as exc:
            stats["errors"] += 1
            logger.warning(
                f"[Reconciler] Error Kraken txid={row.get('kraken_txid')}: {exc}"
            )
        except Exception as exc:
            stats["errors"] += 1
            logger.warning(f"[Reconciler] Error inesperado reconciliando orden: {exc}")

    return stats


def cleanup_orphan_protections(emitter: Optional[Callable] = None) -> Dict[str, Any]:
    """Cierra protecciones SL/TP de setups ya terminados y detiene sus bots."""
    stats: Dict[str, Any] = {"checked": 0, "canceled": 0, "errors": 0}
    try:
        rows = execution_store.list_orders(limit=200)
    except Exception as exc:
        logger.warning(f"[Reconciler] No se pudo leer execution_orders: {exc}")
        return stats

    for row in rows:
        if row.get("protections_closed"):
            continue
        related: List[str] = row.get("kraken_related_txids") or []
        setup_id = row.get("setup_id")
        if not related or not setup_id:
            continue
        if row.get("status") in ("CANCELED", "EXPIRED", "ERROR"):
            pass  # orden principal ya no existe: cerrar protecciones directamente
        else:
            try:
                setup = setups_store.get_setup_by_id(setup_id)
            except Exception:
                setup = None
            if not setup or str(setup.get("status") or "").upper() not in TERMINAL_SETUP_STATUSES:
                continue

        stats["checked"] += 1
        futures = _is_futures(row)
        for txid in related:
            try:
                if futures:
                    kraken_futures_client.cancel_order(txid)
                else:
                    cancel_order_router(txid)
                stats["canceled"] += 1
            except KrakenExecutionError as exc:
                logger.debug(f"[Reconciler] Protección {txid} ya no cancelable: {exc}")
            except Exception as exc:
                stats["errors"] += 1
                logger.warning(f"[Reconciler] Error cancelando protección {txid}: {exc}")

        try:
            execution_store.update_order_status(
                row["id"], row.get("status") or "PENDING", protections_closed=True
            )
        except Exception as exc:
            logger.warning(f"[Reconciler] No se pudo marcar protections_closed: {exc}")
        bot_registry.stop_bot_for_setup(setup_id, "STOPPED")
        _emit(emitter, "kr_protections_closed", {
            "order_id": row.get("id"),
            "setup_id": setup_id,
            "symbol": row.get("symbol"),
        })

    return stats
