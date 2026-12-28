"""Orquesta la ejecución automática: setup ACTIVATED → guard → Kraken → registro.

Punto único de entrada desde el motor de setups (`setup_engine`) y desde el
Sentinel (worker o daemon in-app). Reglas de oro:
  - Solo se ejecuta cuando el setup pasa a ACTIVATED (con o sin condiciones).
  - Si el setup se invalida/cancela, NO se envía nada a Kraken (solo se
    registra el motivo en execution_state).
  - Idempotencia: un setup nunca envía dos veces (lock in-process + índice
    único en PostgreSQL).

Consciente del VENUE:
  - 'crypto'      → Kraken Spot: submit_order (WebSocket si hay conexión, si no
                    REST) + protecciones stop-loss/take-profit.
  - 'crypto_perp' → Kraken Futures: fija apalancamiento (leveragepreferences),
                    envía la orden (sendorder lmt/mkt) y las protecciones
                    (stp/take_profit con reduceOnly).

KRAKEN_EXECUTION_ENABLED=false es una PAUSA GLOBAL (no simulación): no se envía
nada y se registra el motivo.
"""

import logging
import threading
from typing import Any, Callable, Dict, Optional

from database import execution_store, setups_store
from services.execution import bot_registry, execution_guard, order_planner
from services.kraken_execution import KrakenExecutionError, kraken_futures_client
from services.kraken_execution.kraken_ws_trading import cancel_order_router, submit_order

logger = logging.getLogger(__name__)

# Emisor opcional de eventos Socket.IO (lo inyecta app.py / sentinel_job).
_emitter: Optional[Callable[[str, Dict[str, Any]], None]] = None

# Locks por setup para serializar envíos concurrentes (Sentinel + daemon).
_setup_locks: Dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def set_execution_emitter(fn: Optional[Callable[[str, Dict[str, Any]], None]]):
    """Inyecta el emisor de eventos (app.py: socketio.emit)."""
    global _emitter
    _emitter = fn


def _emit(event: str, data: Dict[str, Any]):
    if _emitter is None:
        return
    try:
        _emitter(event, data)
    except Exception as exc:
        logger.warning(f"[Execution] Error emitiendo {event}: {exc}")


def _setup_lock(setup_id: str) -> threading.Lock:
    with _locks_guard:
        lock = _setup_locks.get(setup_id)
        if lock is None:
            lock = threading.Lock()
            _setup_locks[setup_id] = lock
        return lock


def _update_setup_state(setup_id: Any, state: Dict[str, Any]):
    try:
        setups_store.update_setup_execution_state(setup_id, state)
    except Exception as exc:
        logger.warning(f"[Execution] No se pudo actualizar execution_state: {exc}")


def _base_order_fields(setup: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "owner_id": setup.get("owner_id"),
        "setup_id": setup.get("id"),
        "symbol": str(setup.get("symbol") or "").upper(),
        "market": str(setup.get("market") or "crypto").lower(),
    }


def _normalized_order_type(setup: Dict[str, Any]) -> str:
    ot = str(setup.get("order_type") or "limit").strip().lower()
    return "market" if ot == "market" else "limit"


def on_setup_not_executed(setup: Dict[str, Any], new_status: str):
    """Registra que el setup NO se ejecutó (INVALIDATED/CANCELLED): no se envía nada."""
    setup_id = setup.get("id")
    if not setup_id:
        return
    _update_setup_state(setup_id, {
        "status": f"skipped_{str(new_status or '').lower()}",
        "reason": "El setup no se activó; no se envió ninguna orden a Kraken.",
        "executed": False,
    })


# ─────────────────────────── Ejecución por venue ───────────────────────────

def _execute_spot(setup: Dict[str, Any], bot_id: Any) -> Dict[str, Any]:
    """Envía la orden spot (WS/REST) + protecciones. Lanza ValueError si el plan es inviable."""
    entry = order_planner.build_entry_order(setup)
    protections = order_planner.build_protection_orders(
        setup, expiretm=order_planner.protection_expiretm()
    )
    common = {
        **_base_order_fields(setup),
        "bot_id": bot_id,
        "kraken_pair": entry["pair"],
        "direction": str(setup.get("direction") or "LONG").upper(),
        "order_type": _normalized_order_type(setup),
        "quantity": entry["volume"],
        "entry_price": setup.get("entry_price"),
        "stop_loss": setup.get("stop_loss"),
        "take_profit": setup.get("take_profit"),
        "leverage": None,
        "margin_usd": None,
    }

    try:
        entry_result = submit_order(**entry)
    except KrakenExecutionError as exc:
        order = execution_store.record_order(**common, status="ERROR", error=str(exc))
        return {"order": order, "status": "ERROR", "related_txids": [], "warnings": [], "error": str(exc), "executed": False}

    related_txids = []
    warnings = []
    sl_txid = None
    for protection in protections:
        try:
            res = submit_order(**protection)
            if res.get("txid"):
                related_txids.append(res["txid"])
                if protection.get("ordertype") == "stop-loss":
                    sl_txid = res.get("txid")
        except KrakenExecutionError as exc:
            warnings.append(f"No se pudo colocar la protección {protection['ordertype']}: {exc}")
            logger.warning(f"[Execution] Protección spot {protection['ordertype']} falló: {exc}")

    status = entry_result.get("status") or "PENDING"
    order = execution_store.record_order(
        **common, status=status,
        kraken_txid=entry_result.get("txid"), kraken_related_txids=related_txids,
        sl_txid=sl_txid,
    )
    return {"order": order, "status": status, "related_txids": related_txids, "sl_txid": sl_txid, "warnings": warnings, "error": None, "executed": True}


def _execute_futures(setup: Dict[str, Any], bot_id: Any) -> Dict[str, Any]:
    """Envía la orden de futuros (Kraken Futures) + leverage + protecciones."""
    entry = order_planner.build_futures_entry_order(setup)
    protections = order_planner.build_futures_protection_orders(setup)
    leverage_cfg = order_planner.build_futures_leverage(setup)
    size, _sizing = order_planner.compute_futures_size(setup)

    common = {
        **_base_order_fields(setup),
        "bot_id": bot_id,
        "kraken_pair": entry["symbol"],
        "direction": str(setup.get("direction") or "LONG").upper(),
        "order_type": _normalized_order_type(setup),
        "quantity": size,
        "entry_price": setup.get("entry_price"),
        "stop_loss": setup.get("stop_loss"),
        "take_profit": setup.get("take_profit"),
        "leverage": setup.get("leverage"),
        "margin_usd": setup.get("margin_usd"),
    }

    # Apalancamiento (best-effort): si falla, la orden usa el leverage actual de la cuenta.
    if leverage_cfg:
        try:
            kraken_futures_client.set_leverage(**leverage_cfg)
        except KrakenExecutionError as exc:
            logger.warning(
                f"[Execution] No se pudo fijar apalancamiento {leverage_cfg.get('max_leverage')}x "
                f"para {leverage_cfg.get('symbol')}: {exc}"
            )

    try:
        entry_result = kraken_futures_client.send_order(
            symbol=entry["symbol"], side=entry["side"], size=entry["size"],
            order_type=entry["order_type"], limit_price=entry.get("limit_price"),
        )
    except KrakenExecutionError as exc:
        order = execution_store.record_order(**common, status="ERROR", error=str(exc))
        return {"order": order, "status": "ERROR", "related_txids": [], "warnings": [], "error": str(exc), "executed": False}

    related_txids = []
    warnings = []
    sl_txid = None
    for protection in protections:
        try:
            res = kraken_futures_client.send_order(
                symbol=protection["symbol"], side=protection["side"], size=protection["size"],
                order_type=protection["order_type"], stop_price=protection.get("stop_price"),
                reduce_only=protection.get("reduce_only", False),
            )
            if res.get("txid"):
                related_txids.append(res["txid"])
                if protection.get("order_type") == "stp":
                    sl_txid = res.get("txid")
        except KrakenExecutionError as exc:
            warnings.append(f"No se pudo colocar la protección {protection['order_type']}: {exc}")
            logger.warning(f"[Execution] Protección futuros {protection['order_type']} falló: {exc}")

    status = entry_result.get("status") or "PENDING"
    order = execution_store.record_order(
        **common, status=status,
        kraken_txid=entry_result.get("txid"), kraken_related_txids=related_txids,
        sl_txid=sl_txid,
    )
    return {"order": order, "status": status, "related_txids": related_txids, "sl_txid": sl_txid, "warnings": warnings, "error": None, "executed": True}


def _finalize(setup_id: str, setup: Dict[str, Any], outcome: Dict[str, Any], guard_warnings) -> Dict[str, Any]:
    """Actualiza execution_state, emite el evento y construye el resultado."""
    order = outcome.get("order") or {}
    status = outcome.get("status")
    related = outcome.get("related_txids", [])
    warnings = list(guard_warnings or []) + list(outcome.get("warnings") or [])
    error = outcome.get("error")
    executed = bool(outcome.get("executed"))

    if executed:
        _update_setup_state(setup_id, {
            "status": "sent",
            "order_id": order.get("id"),
            "kraken_txid": order.get("kraken_txid"),
            "related_txids": related,
            "warnings": warnings,
            "executed": True,
        })
    else:
        _update_setup_state(setup_id, {
            "status": "error",
            "order_id": order.get("id"),
            "error": error,
            "executed": False,
        })

    _emit("kr_order_created", {
        "setup_id": setup_id,
        "symbol": setup.get("symbol"),
        "market": setup.get("market"),
        "direction": setup.get("direction"),
        "order_type": setup.get("order_type"),
        "quantity": order.get("quantity"),
        "status": status,
        "kraken_txid": order.get("kraken_txid"),
        "related_txids": related,
        "leverage": order.get("leverage"),
        "margin_usd": order.get("margin_usd"),
    })

    if executed:
        logger.info(
            f"[Execution] 🚀 Orden {status} enviada ({setup.get('market')}) setup {setup_id} "
            f"txid={order.get('kraken_txid')} protecciones={related}"
        )
    else:
        logger.error(f"[Execution] ❌ Orden falló setup {setup_id}: {error}")

    result: Dict[str, Any] = {"executed": executed, "order": order, "warnings": warnings}
    if error:
        result["error"] = error
    return result


def on_setup_activated(setup: Dict[str, Any]) -> Dict[str, Any]:
    """Ejecuta el trade de un setup recién ACTIVATED en su venue (spot/futuros).

    Devuelve {executed, order?, warnings, reason?/error?}.
    """
    setup_id = str(setup.get("id") or "")
    if not setup_id:
        return {"executed": False, "reason": "Setup sin id."}

    with _setup_lock(setup_id):
        existing = None
        try:
            existing = execution_store.get_order_by_setup(setup_id)
        except Exception as exc:
            logger.warning(f"[Execution] No se pudo consultar idempotencia: {exc}")

        verdict = execution_guard.evaluate_setup_execution(
            setup, already_executed=bool(existing)
        )
        if not verdict.allowed:
            _update_setup_state(setup_id, {
                "status": "skipped",
                "reason": verdict.reason,
                "executed": False,
            })
            return {"executed": False, "reason": verdict.reason}

        market = str(setup.get("market") or "").lower()
        bot = bot_registry.ensure_bot_for_setup(setup)
        bot_id = (bot or {}).get("id")

        try:
            if market == "crypto_perp":
                outcome = _execute_futures(setup, bot_id)
            else:
                outcome = _execute_spot(setup, bot_id)
        except ValueError as exc:
            # Plan inválido (cantidad/margen/par): no se envió nada.
            _update_setup_state(setup_id, {
                "status": "skipped",
                "reason": str(exc),
                "executed": False,
            })
            return {"executed": False, "reason": str(exc)}

        return _finalize(setup_id, setup, outcome, verdict.warnings)


# ─────────────────────────── Mover stop-loss (proteger ganancia) ───────────────────────────

_LIVE_ORDER_STATUSES = ("PENDING", "OPEN", "PARTIALLY_FILLED")


def _exit_side(direction: Any) -> str:
    """Lado de la orden de salida (cierra la posición): LONG→sell, SHORT→buy."""
    return "sell" if str(direction or "LONG").upper() == "LONG" else "buy"


def _is_live_order(order: Optional[Dict[str, Any]]) -> bool:
    """True si la orden tiene txid de entrada y aún no está en estado terminal."""
    if not order or not order.get("kraken_txid"):
        return False
    return str(order.get("status") or "").upper() in _LIVE_ORDER_STATUSES


def _merge_setup_state(setup: Dict[str, Any], extra: Dict[str, Any]):
    """Fusiona `extra` en el execution_state actual del setup (nunca lo pisa).

    `update_setup_execution_state` reemplaza el JSONB completo, así que aquí se
    hace lectura-escritura sobre el estado vigente. Si no hay estado confiable,
    se omite (mejor perder visibilidad que borrar el historial de ejecución).
    """
    setup_id = setup.get("id")
    if not setup_id:
        return
    current = setup.get("execution_state")
    if not isinstance(current, dict):
        logger.debug("[Execution] execution_state no disponible; se omite merge de SL.")
        return
    merged = dict(current)
    merged.update(extra)
    _update_setup_state(setup_id, merged)


def sync_stop_loss(setup: Dict[str, Any], new_stop_loss: Any) -> Dict[str, Any]:
    """Mueve el stop-loss de un setup YA ejecutado (orden viva en Kraken).

    Caso de uso: trailing / break-even — "mover el SL para proteger la ganancia"
    cuando el precio va a favor. Orden segura: primero se coloca el NUEVO SL y
    sólo después se cancela el anterior, para no dejar la posición desprotegida
    en ningún instante. Best-effort: si colocar el nuevo SL falla, se conserva la
    protección anterior y se reporta el motivo.

    Sólo actúa si hay una orden viva (PENDING/OPEN/PARTIALLY_FILLED) con txid de
    Kraken; en cualquier otro caso no toca el exchange.
    """
    setup_id = setup.get("id")
    if not setup_id:
        return {"synced": False, "reason": "Setup sin id."}

    try:
        new_sl = float(new_stop_loss)
    except (TypeError, ValueError):
        return {"synced": False, "reason": f"Stop loss inválido: {new_stop_loss!r}."}
    if new_sl <= 0:
        return {"synced": False, "reason": "El stop loss debe ser mayor que 0."}

    try:
        order = execution_store.get_order_by_setup(setup_id)
    except Exception as exc:
        return {"synced": False, "reason": f"No se pudo leer la orden ejecutada: {exc}"}

    if not order:
        return {"synced": False, "reason": "El setup no tiene orden ejecutada; no hay SL que mover."}
    if not _is_live_order(order):
        return {"synced": False, "reason": "La orden ya no está viva; no se mueve el SL."}

    quantity = order.get("quantity")
    if not quantity or float(quantity) <= 0:
        return {"synced": False, "reason": "La orden no tiene cantidad válida."}

    market = str(order.get("market") or "crypto").lower()
    direction = order.get("direction") or setup.get("direction") or "LONG"
    kraken_pair = order.get("kraken_pair")
    if not kraken_pair:
        return {"synced": False, "reason": "La orden no tiene par de Kraken."}

    old_sl_txid = order.get("sl_txid")
    exit_side = _exit_side(direction)

    with _setup_lock(str(setup_id)):
        # 1) Colocar el NUEVO SL primero (la posición nunca queda desprotegida).
        try:
            if market == "crypto_perp":
                res = kraken_futures_client.send_order(
                    symbol=kraken_pair, side=exit_side, size=quantity,
                    order_type="stp", stop_price=new_sl, reduce_only=True,
                )
            else:
                res = submit_order(
                    pair=kraken_pair, order_side=exit_side,
                    ordertype="stop-loss", volume=quantity, price=new_sl,
                    expiretm=order_planner.protection_expiretm(),
                )
        except KrakenExecutionError as exc:
            return {
                "synced": False,
                "reason": f"No se pudo colocar el nuevo SL en Kraken: {exc}",
                "kept_old": bool(old_sl_txid),
            }

        new_sl_txid = res.get("txid")
        if not new_sl_txid:
            return {
                "synced": False,
                "reason": "Kraken no devolvió txid para el nuevo SL.",
                "kept_old": bool(old_sl_txid),
            }

        # 2) Cancelar el SL anterior (si existía). Best-effort + log.
        cancel_error: Optional[str] = None
        if old_sl_txid:
            try:
                if market == "crypto_perp":
                    kraken_futures_client.cancel_order(old_sl_txid)
                else:
                    cancel_order_router(old_sl_txid)
            except KrakenExecutionError as exc:
                cancel_error = str(exc)
                logger.warning(
                    f"[Execution] No se pudo cancelar el SL anterior {old_sl_txid}: {exc}"
                )

        # 3) Persistir el nuevo SL (execution_orders es la fuente de verdad).
        try:
            execution_store.update_order_stop_loss(order["id"], new_sl, new_sl_txid)
        except Exception as exc:
            logger.warning(f"[Execution] No se pudo persistir el nuevo SL: {exc}")

        _merge_setup_state(setup, {
            "stop_loss": new_sl,
            "sl_txid": new_sl_txid,
            "sl_moved": True,
            "sl_cancel_warning": cancel_error,
        })
        _emit("kr_stop_loss_moved", {
            "setup_id": str(setup_id),
            "symbol": order.get("symbol"),
            "market": market,
            "old_sl_txid": old_sl_txid,
            "new_sl_txid": new_sl_txid,
            "new_stop_loss": new_sl,
            "cancel_warning": cancel_error,
        })

        logger.info(
            f"[Execution] 🛡️ SL movido setup {setup_id} ({market}): "
            f"{old_sl_txid} → {new_sl_txid} @ {new_sl}"
        )
        result: Dict[str, Any] = {
            "synced": True,
            "old_sl_txid": old_sl_txid,
            "new_sl_txid": new_sl_txid,
            "new_stop_loss": new_sl,
        }
        if cancel_error:
            result["cancel_warning"] = cancel_error
        return result
