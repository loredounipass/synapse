"""Blueprint de rutas del Portafolio: /api/portfolio (datos reales de Kraken).

Sigue el patrón de `routes_setups.py`: blueprint + init_portfolio_routes para
inyectar la función de lectura de Redis (evita imports circulares) y guard JWT
global (todas las rutas bajo /api/* quedan protegidas automáticamente).

Las llamadas a Kraken se envuelven en try/except: un fallo del exchange
respond 502 con el mensaje normalizado, nunca un 500 opaco.
"""

import logging
from typing import Any, Callable, Dict, Optional, Tuple

from flask import Blueprint, jsonify, request, g

from database import bots_store, execution_store
from services.kraken_execution import (
    KrakenExecutionError,
    STABLE_ASSETS,
    edit_order,
    get_balances,
    get_closed_orders,
    get_ledger_entries,
    get_open_orders,
    get_portfolio_summary,
    get_trades_history,
    is_credentials_configured,
    is_execution_enabled,
)
from services.kraken_execution.kraken_ws_trading import cancel_order_router

logger = logging.getLogger(__name__)

portfolio_bp = Blueprint("portfolio", __name__, url_prefix="/api/portfolio")

_get_cached_fn: Optional[Callable] = None


def init_portfolio_routes(get_trading_cached_fn: Callable) -> None:
    """Inyecta la función de lectura de Redis para precios en vivo."""
    global _get_cached_fn
    _get_cached_fn = get_trading_cached_fn


def _current_user_id() -> Optional[str]:
    user = getattr(g, "current_user", None)
    if not user or not user.get("id"):
        return None
    return str(user["id"])


def _guard() -> Tuple[Optional[str], Optional[Tuple]]:
    owner_id = _current_user_id()
    if not owner_id:
        return None, (jsonify({"error": "Unauthorized"}), 401)
    return owner_id, None


def _kraken_error(exc: KrakenExecutionError) -> Tuple:
    return jsonify({"error": str(exc), "error_code": getattr(exc, "code", None)}), 502


def _live_price(symbol: str) -> Optional[float]:
    """Precio en vivo best-effort desde el feed Redis (kraken spot)."""
    if _get_cached_fn is None:
        return None
    try:
        payload = _get_cached_fn(symbol, "15m", "crypto", provider="kraken")
        price = (payload or {}).get("precio")
        return float(price) if price is not None else None
    except Exception:
        return None


# ────────────────────────────── Saldos / Cartera ──────────────────────────────

@portfolio_bp.get("/balances")
def get_balances_route():
    owner_id, err = _guard()
    if err:
        return err
    try:
        balances = get_balances()
        return jsonify({
            "balances": balances,
            "configured": is_credentials_configured(),
            "execution_enabled": is_execution_enabled(),
        }), 200
    except KrakenExecutionError as exc:
        return _kraken_error(exc)


@portfolio_bp.get("/summary")
def get_summary_route():
    owner_id, err = _guard()
    if err:
        return err
    try:
        summary = get_portfolio_summary()
    except KrakenExecutionError as exc:
        return _kraken_error(exc)

    open_orders_count = 0
    try:
        open_orders_count = get_open_orders().get("count", 0)
    except KrakenExecutionError:
        pass

    executions = []
    try:
        executions = execution_store.list_orders(owner_id=owner_id, limit=20)
    except Exception as exc:
        logger.debug(f"[Portfolio] No se pudo leer execution_orders: {exc}")

    return jsonify({
        "summary": summary,
        "open_orders_count": open_orders_count,
        "executions": executions,
        "configured": is_credentials_configured(),
        "execution_enabled": is_execution_enabled(),
    }), 200


@portfolio_bp.get("/positions")
def get_positions_route():
    """Posiciones: saldos no-stables con precio en vivo + entrada/P&L de ejecuciones."""
    owner_id, err = _guard()
    if err:
        return err
    try:
        balances = get_balances()
    except KrakenExecutionError as exc:
        return _kraken_error(exc)

    # Última ejecución FILLED por activo (entrada + cantidad + dirección).
    executions_by_asset: Dict[str, Dict[str, Any]] = {}
    try:
        for order in execution_store.list_orders(owner_id=owner_id, limit=200):
            if order.get("status") != "FILLED":
                continue
            asset = str(order.get("symbol") or "").replace("USDT", "").strip()
            if asset and asset not in executions_by_asset:
                executions_by_asset[asset] = order
    except Exception as exc:
        logger.debug(f"[Portfolio] Sin ejecuciones para posiciones: {exc}")

    positions = []
    for asset, balance_str in balances.items():
        try:
            balance = float(balance_str)
        except (TypeError, ValueError):
            continue
        if balance <= 0.00000001 or asset in STABLE_ASSETS:
            continue

        symbol = f"{asset}USDT"
        current_price = _live_price(symbol)
        execution = executions_by_asset.get(asset)
        entry_price = None
        quantity = balance
        pnl = None
        pnl_pct = None
        if execution:
            entry_price = execution.get("entry_price") or execution.get("avg_fill_price")
            quantity = execution.get("quantity") or balance
            if entry_price and current_price:
                direction_sign = 1.0 if execution.get("direction") == "LONG" else -1.0
                pnl = round(direction_sign * (current_price - float(entry_price)) * float(quantity), 2)
                if entry_price:
                    pnl_pct = round(direction_sign * (current_price - float(entry_price)) / float(entry_price) * 100, 2)

        positions.append({
            "asset": asset,
            "symbol": symbol,
            "balance": balance,
            "entry_price": entry_price,
            "current_price": current_price,
            "quantity": quantity,
            "pnl": pnl,
            "pnl_percent": pnl_pct,
            "has_execution": bool(execution),
        })

    return jsonify({"positions": positions, "count": len(positions)}), 200


# ────────────────────────────── Órdenes ──────────────────────────────

@portfolio_bp.get("/orders/open")
def get_open_orders_route():
    owner_id, err = _guard()
    if err:
        return err
    try:
        result = get_open_orders()
        return jsonify({"orders": result.get("open") or [], "count": result.get("count", 0)}), 200
    except KrakenExecutionError as exc:
        return _kraken_error(exc)


@portfolio_bp.get("/orders/closed")
def get_closed_orders_route():
    owner_id, err = _guard()
    if err:
        return err
    try:
        result = get_closed_orders()
        return jsonify({"orders": result.get("closed") or [], "count": result.get("count", 0)}), 200
    except KrakenExecutionError as exc:
        return _kraken_error(exc)


@portfolio_bp.patch("/orders/<txid>")
def edit_order_route(txid):
    owner_id, err = _guard()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    pair = str(data.get("pair") or "").strip().upper()
    if not pair:
        # Si la orden es de Synapse, resolver el par desde execution_orders.
        try:
            order = execution_store.get_order_by_txid(txid)
            pair = (order or {}).get("kraken_pair") or ""
        except Exception:
            pair = ""
    if not pair:
        return jsonify({"error": "El campo 'pair' es obligatorio para modificar la orden."}), 400

    try:
        result = edit_order(
            txid, pair,
            price=data.get("price"),
            price2=data.get("price2"),
        )
        return jsonify({"success": True, "status": result.get("status"), "descr": result.get("descr")}), 200
    except KrakenExecutionError as exc:
        return _kraken_error(exc)


@portfolio_bp.delete("/orders/<txid>")
def cancel_order_route(txid):
    owner_id, err = _guard()
    if err:
        return err
    try:
        # WebSocket si hay conexión; fallback REST transparente.
        result = cancel_order_router(txid)
        return jsonify({"success": True, "count": result.get("count"), "transport": result.get("transport")}), 200
    except KrakenExecutionError as exc:
        return _kraken_error(exc)


# ────────────────────── Operaciones / Ledger / Ejecuciones ──────────────────────

@portfolio_bp.get("/trades")
def get_trades_route():
    owner_id, err = _guard()
    if err:
        return err
    try:
        result = get_trades_history()
        return jsonify({"trades": result.get("trades") or [], "count": result.get("count", 0)}), 200
    except KrakenExecutionError as exc:
        return _kraken_error(exc)


@portfolio_bp.get("/ledger")
def get_ledger_route():
    owner_id, err = _guard()
    if err:
        return err
    asset = request.args.get("asset")
    try:
        result = get_ledger_entries(asset=asset)
        return jsonify({"ledger": result.get("ledger") or [], "count": result.get("count", 0)}), 200
    except KrakenExecutionError as exc:
        return _kraken_error(exc)


@portfolio_bp.get("/executions")
def get_executions_route():
    owner_id, err = _guard()
    if err:
        return err
    status = request.args.get("status")
    try:
        orders = execution_store.list_orders(owner_id=owner_id, status=status, limit=100)
        return jsonify({"executions": orders, "count": len(orders)}), 200
    except Exception as exc:
        logger.exception("[Portfolio] Error leyendo execution_orders")
        return jsonify({"error": "No se pudo leer el historial de ejecuciones."}), 500


# ────────────────────────────── Bots ──────────────────────────────

@portfolio_bp.get("/bots")
def list_bots_route():
    owner_id, err = _guard()
    if err:
        return err
    try:
        bots = bots_store.list_bots(owner_id)
        return jsonify({"bots": bots, "count": len(bots)}), 200
    except Exception as exc:
        logger.exception("[Portfolio] Error listando bots")
        return jsonify({"error": "No se pudo listar los bots."}), 500


@portfolio_bp.patch("/bots/<bot_id>")
def update_bot_route(bot_id):
    owner_id, err = _guard()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    status = data.get("status")
    if not status:
        return jsonify({"error": "El campo 'status' es obligatorio (ACTIVE/PAUSED/STOPPED)."}), 400
    try:
        bot = bots_store.update_bot_status(bot_id, owner_id, status)
        if not bot:
            return jsonify({"error": "Bot no encontrado."}), 404
        return jsonify({"bot": bot}), 200
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        logger.exception("[Portfolio] Error actualizando bot")
        return jsonify({"error": "No se pudo actualizar el bot."}), 500
