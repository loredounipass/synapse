"""Herramientas MCP de la capa de ejecución Kraken para el agente Woody.

Permite al modelo consultar saldos, cartera, órdenes (abiertas/cerradas),
operaciones, ledger y bots, y —bajo confirmación explícita del usuario—
cancelar, modificar o colocar órdenes. Sigue el patrón de `tools_setups.py`:
cada handler devuelve (resultado_para_el_modelo, meta_de_telemetria).

REGLA DE ORO: la ejecución automática de setups NO pasa por el modelo (la hace
el Sentinel). Estas tools son para consultas y para acciones que el usuario
pida explícitamente en la conversación.
"""

import logging
from typing import Any, Dict, Tuple

from common.cache import CRYPTO_SYMBOLS
from database import bots_store, execution_store, kraken_audit_store
from services.kraken_execution import (
    KrakenExecutionError,
    add_order,
    cancel_order,
    edit_order,
    get_balances,
    get_closed_orders,
    get_fees,
    get_ledger_entries,
    get_open_orders,
    get_portfolio_summary,
    get_trades_history,
    resolve_kraken_pair,
)

logger = logging.getLogger(__name__)

# Símbolos cripto spot ejecutables (mismo criterio que execution_guard).
_EXECUTABLE_SYMBOLS = CRYPTO_SYMBOLS


def _audit(owner_id, tool, endpoint, symbol=None, success=True, error=None):
    try:
        kraken_audit_store.log_kraken_call(
            owner_id=owner_id, tool=tool, endpoint=endpoint,
            symbol=symbol, success=success, error=error,
        )
    except Exception:
        pass


def _fail(tool: str, exc: Exception) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    message = str(exc)
    code = getattr(exc, "code", None)
    _audit(None, tool, tool, success=False, error=message)
    return (
        {"success": False, "error": message, "error_code": code},
        {"tool": tool, "success": False, "error": message},
    )


def _ok(tool: str, payload: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    return {"success": True, **payload}, {"tool": tool, "success": True}


# ─────────────────────────── Lectura (libre) ───────────────────────────

def handle_kraken_get_balances(args, owner_id):
    try:
        balances = get_balances()
        _audit(owner_id, "kraken_get_balances", "Balance")
        return _ok("kraken_get_balances", {"balances": balances, "count": len(balances)})
    except KrakenExecutionError as exc:
        return _fail("kraken_get_balances", exc)


def handle_kraken_get_portfolio(args, owner_id):
    try:
        summary = get_portfolio_summary()
        balances = get_balances()
        _audit(owner_id, "kraken_get_portfolio", "TradeBalance+Balance")
        return _ok("kraken_get_portfolio", {"summary": summary, "balances": balances})
    except KrakenExecutionError as exc:
        return _fail("kraken_get_portfolio", exc)


def handle_kraken_get_open_orders(args, owner_id):
    symbol = str(args.get("symbol") or "").strip().upper() or None
    try:
        result = get_open_orders()
        orders = result.get("open") or []
        if symbol:
            orders = [o for o in orders if str(o.get("descr", {}).get("pair", "")).startswith(symbol[:3])]
        _audit(owner_id, "kraken_get_open_orders", "OpenOrders", symbol=symbol)
        return _ok("kraken_get_open_orders", {"orders": orders, "count": len(orders)})
    except KrakenExecutionError as exc:
        return _fail("kraken_get_open_orders", exc)


def handle_kraken_get_closed_orders(args, owner_id):
    try:
        result = get_closed_orders()
        _audit(owner_id, "kraken_get_closed_orders", "OrdersInfo")
        return _ok("kraken_get_closed_orders", {"orders": result.get("closed") or [], "count": result.get("count", 0)})
    except KrakenExecutionError as exc:
        return _fail("kraken_get_closed_orders", exc)


def handle_kraken_get_trades(args, owner_id):
    symbol = str(args.get("symbol") or "").strip().upper() or None
    try:
        result = get_trades_history()
        trades = result.get("trades") or []
        if symbol:
            trades = [t for t in trades if str(t.get("pair", "")) == symbol or symbol in str(t.get("pair", ""))]
        _audit(owner_id, "kraken_get_trades", "TradeHistory", symbol=symbol)
        return _ok("kraken_get_trades", {"trades": trades[:50], "count": result.get("count", len(trades))})
    except KrakenExecutionError as exc:
        return _fail("kraken_get_trades", exc)


def handle_kraken_get_ledger(args, owner_id):
    asset = str(args.get("asset") or "").strip().upper() or None
    try:
        result = get_ledger_entries(asset=asset)
        _audit(owner_id, "kraken_get_ledger", "Ledgers", symbol=asset)
        return _ok("kraken_get_ledger", {"ledger": result.get("ledger") or [], "count": result.get("count", 0)})
    except KrakenExecutionError as exc:
        return _fail("kraken_get_ledger", exc)


def handle_kraken_get_bots(args, owner_id):
    try:
        if not owner_id:
            return _fail("kraken_get_bots", ValueError("Se requiere usuario autenticado."))
        bots = bots_store.list_bots(owner_id)
        return _ok("kraken_get_bots", {"bots": bots, "count": len(bots)})
    except Exception as exc:
        return _fail("kraken_get_bots", exc)


def handle_kraken_get_executions(args, owner_id):
    """Órdenes registradas por Synapse (ejecutadas o simuladas) del usuario."""
    try:
        if not owner_id:
            return _fail("kraken_get_executions", ValueError("Se requiere usuario autenticado."))
        status = args.get("status")
        orders = execution_store.list_orders(owner_id=owner_id, status=status, limit=50)
        return _ok("kraken_get_executions", {"executions": orders, "count": len(orders)})
    except Exception as exc:
        return _fail("kraken_get_executions", exc)


def handle_kraken_get_fees(args, owner_id):
    """Comisiones maker (limit) / taker (market) de Kraken vía TradeVolume.

    Kraken centralizó las comisiones: este endpoint (clave spot, permiso Query
    Funds) es la fuente autoritativa para spot y futuros. Devuelve la tasa
    actual del usuario según su volumen de 30 días y la tabla de niveles.
    """
    symbol = str(args.get("symbol") or "").strip().upper() or None
    include_schedule = args.get("include_schedule", True)
    market = "crypto_perp" if (symbol and symbol.endswith("-PERP")) else "crypto"
    try:
        data = get_fees(symbol=symbol, market=market, fee_schedule=bool(include_schedule))
        _audit(owner_id, "kraken_get_fees", "TradeVolume", symbol=symbol)
        return _ok("kraken_get_fees", data)
    except KrakenExecutionError as exc:
        return _fail("kraken_get_fees", exc)


# ─────────────────────── Escritura (confirmada) ────────────────────────

def handle_kraken_cancel_order(args, owner_id):
    txid = str(args.get("txid") or "").strip()
    if not txid:
        return _fail("kraken_cancel_order", ValueError("txid es obligatorio."))
    try:
        result = cancel_order(txid)
        _audit(owner_id, "kraken_cancel_order", "CancelOrder", success=True)
        return _ok("kraken_cancel_order", {
            "message": f"Orden {txid} cancelada en Kraken.",
            "count": result.get("count"),
        })
    except KrakenExecutionError as exc:
        _audit(owner_id, "kraken_cancel_order", "CancelOrder", success=False, error=str(exc))
        return _fail("kraken_cancel_order", exc)


def handle_kraken_edit_order(args, owner_id):
    txid = str(args.get("txid") or "").strip()
    pair = str(args.get("pair") or "").strip().upper()
    if not txid or not pair:
        return _fail("kraken_edit_order", ValueError("txid y pair son obligatorios."))
    try:
        result = edit_order(
            txid, pair,
            price=args.get("price"),
            price2=args.get("price2"),
        )
        _audit(owner_id, "kraken_edit_order", "EditOrder")
        return _ok("kraken_edit_order", {
            "message": f"Orden {txid} modificada en Kraken.",
            "status": result.get("status"),
        })
    except KrakenExecutionError as exc:
        _audit(owner_id, "kraken_edit_order", "EditOrder", success=False, error=str(exc))
        return _fail("kraken_edit_order", exc)


def handle_kraken_place_order(args, owner_id):
    """Coloca una orden manual. REQUIERE confirm=true (segundo paso tras pedirla)."""
    if not args.get("confirm"):
        return (
            {
                "success": False,
                "error": (
                    "Colocar órdenes requiere confirmación explícita del usuario. "
                    "Pídesela primero y vuelve a llamar con confirm=true."
                ),
                "needs_confirmation": True,
            },
            {"tool": "kraken_place_order", "success": False, "needs_confirmation": True},
        )

    symbol = str(args.get("symbol") or "").strip().upper()
    direction = str(args.get("direction") or "").upper()
    order_type = str(args.get("order_type") or "limit").lower()
    quantity = args.get("quantity")
    price = args.get("price")

    if symbol not in _EXECUTABLE_SYMBOLS:
        return _fail("kraken_place_order", ValueError(f"Símbolo {symbol} fuera de la whitelist de la app."))
    if direction not in ("LONG", "SHORT"):
        return _fail("kraken_place_order", ValueError("direction debe ser LONG o SHORT."))
    if order_type not in ("limit", "market"):
        return _fail("kraken_place_order", ValueError("order_type debe ser 'limit' o 'market'."))
    try:
        quantity = float(quantity)
        if quantity <= 0:
            raise ValueError("quantity debe ser positiva.")
    except (TypeError, ValueError) as exc:
        return _fail("kraken_place_order", ValueError(f"quantity inválida: {exc}"))
    if order_type == "limit":
        try:
            price = float(price)
            if price <= 0:
                raise ValueError("price debe ser positiva en órdenes límite.")
        except (TypeError, ValueError) as exc:
            return _fail("kraken_place_order", ValueError(f"price inválida: {exc}"))

    pair = resolve_kraken_pair(symbol, "crypto")
    if not pair:
        return _fail("kraken_place_order", ValueError(f"Par Kraken no disponible para {symbol}."))

    order_fields = {
        "pair": pair,
        "order_side": "buy" if direction == "LONG" else "sell",
        "ordertype": order_type,
        "volume": quantity,
    }
    if order_type == "limit":
        order_fields["price"] = price

    try:
        result = add_order(**order_fields)
        _audit(owner_id, "kraken_place_order", "AddOrder", symbol=symbol)
        return _ok("kraken_place_order", {
            "message": f"Orden {direction} {order_type} colocada en Kraken.",
            "txid": result.get("txid"),
            "status": result.get("status"),
            "pair": pair,
        })
    except KrakenExecutionError as exc:
        _audit(owner_id, "kraken_place_order", "AddOrder", symbol=symbol, success=False, error=str(exc))
        return _fail("kraken_place_order", exc)


# Tabla de dispatch: la consume `services.chat.tools.run_tool_call`.
KRAKEN_TOOL_HANDLERS = {
    "kraken_get_balances": handle_kraken_get_balances,
    "kraken_get_portfolio": handle_kraken_get_portfolio,
    "kraken_get_open_orders": handle_kraken_get_open_orders,
    "kraken_get_closed_orders": handle_kraken_get_closed_orders,
    "kraken_get_trades": handle_kraken_get_trades,
    "kraken_get_ledger": handle_kraken_get_ledger,
    "kraken_get_bots": handle_kraken_get_bots,
    "kraken_get_executions": handle_kraken_get_executions,
    "kraken_get_fees": handle_kraken_get_fees,
    "kraken_cancel_order": handle_kraken_cancel_order,
    "kraken_edit_order": handle_kraken_edit_order,
    "kraken_place_order": handle_kraken_place_order,
}
