"""Construcción de payloads de órdenes Kraken desde un Trading Setup.

Consciente del VENUE (mercado):
  - SPOT ('crypto'):      AddOrder spot (limit/market + stop-loss/take-profit).
  - PERPETUOS ('crypto_perp'): Kraken Futures sendorder (lmt/mkt + stp/take_profit
    con reduceOnly) + leveragepreferences para el apalancamiento.

Regla de producto (Capa 3):
  - Límite (lo normal): orden principal en entry_price con la cantidad, más
    protecciones SL/TP.
  - Mercado: orden principal inmediata, más protecciones SL/TP.

Sizing:
  - Spot:    `quantity` explícita, o riesgo (risk_amount / |entry − SL|).
  - Futuros: `margin_usd × leverage` = nocional; size = nocional / entry_price
    (unidades base, asumiendo contractSize 1:1 en perpetuos multi-collateral PF_).
    Fallback a `quantity` o riesgo si no hay margen/apalancamiento.
"""

import time
from typing import Any, Dict, List, Optional, Tuple

from services.kraken_execution.kraken_pairs import resolve_kraken_pair

# Ventana de expiración de las protecciones SL/TP spot: evita que queden vivas
# indefinidamente si la orden principal nunca se ejecuta.
PROTECTION_EXPIRE_HOURS = 24


def protection_expiretm(hours: int = PROTECTION_EXPIRE_HOURS) -> str:
    """expiretm para AddOrder spot (unix timestamp en string)."""
    return str(int(time.time()) + hours * 3600)


def _safe_float(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


# ─────────────────────────── SPOT ───────────────────────────

def compute_quantity(setup: Dict[str, Any]) -> float:
    """Cantidad spot en unidades del activo base; 0.0 si no se puede determinar."""
    raw_qty = setup.get("quantity")
    if raw_qty is not None:
        qty = _safe_float(raw_qty, 0.0)
        if qty > 0:
            return round(qty, 8)

    entry = _safe_float(setup.get("entry_price"))
    stop = _safe_float(setup.get("stop_loss"))
    risk = _safe_float(setup.get("risk_amount"))
    if entry > 0 and stop > 0 and risk > 0:
        distance = abs(entry - stop)
        if distance > 0:
            return round(risk / distance, 8)
    return 0.0


def build_entry_order(setup: Dict[str, Any]) -> Dict[str, Any]:
    """Payload spot para la orden principal (AddOrder). Lanza ValueError si es inviable."""
    direction = str(setup.get("direction") or "LONG").upper()
    order_type = str(setup.get("order_type") or "limit").strip().lower()
    if order_type not in ("limit", "market"):
        order_type = "limit"

    pair = resolve_kraken_pair(setup.get("symbol"), "crypto")
    quantity = compute_quantity(setup)
    if not pair:
        raise ValueError(
            f"No se pudo resolver el par Kraken spot para {setup.get('symbol')}."
        )
    if quantity <= 0:
        raise ValueError(
            "Cantidad inválida: define 'quantity' o 'risk_amount' en el setup."
        )

    order: Dict[str, Any] = {
        "pair": pair,
        "order_side": "buy" if direction == "LONG" else "sell",
        "ordertype": order_type,
        "volume": quantity,
    }
    if order_type == "limit":
        entry = _safe_float(setup.get("entry_price"))
        if entry <= 0:
            raise ValueError("Orden límite sin entry_price válido.")
        order["price"] = entry
    return order


def build_protection_orders(
    setup: Dict[str, Any],
    expiretm: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Payloads spot de las protecciones SL/TP (órdenes condicionales de Kraken)."""
    direction = str(setup.get("direction") or "LONG").upper()
    pair = resolve_kraken_pair(setup.get("symbol"), "crypto")
    quantity = compute_quantity(setup)
    if not pair or quantity <= 0:
        return []

    exit_side = "sell" if direction == "LONG" else "buy"
    expire = expiretm or protection_expiretm()
    protections: List[Dict[str, Any]] = []

    stop_loss = setup.get("stop_loss")
    if stop_loss is not None:
        protections.append({
            "pair": pair,
            "order_side": exit_side,
            "ordertype": "stop-loss",
            "volume": quantity,
            "price": _safe_float(stop_loss),
            "expiretm": expire,
        })

    take_profit = setup.get("take_profit")
    if take_profit is not None:
        protections.append({
            "pair": pair,
            "order_side": exit_side,
            "ordertype": "take-profit",
            "volume": quantity,
            "price": _safe_float(take_profit),
            "expiretm": expire,
        })

    return protections


# ─────────────────────────── PERPETUOS (Kraken Futures) ───────────────────────────

def compute_futures_size(setup: Dict[str, Any]) -> Tuple[float, Dict[str, Any]]:
    """Tamaño (contratos/unidades base) para un perpetuo + info de sizing.

    Prioridad:
      1. `margin_usd × leverage` → nocional USD → size = nocional / entry_price.
      2. `quantity` explícita (unidades base).
      3. Sizing por riesgo (risk_amount / |entry − SL|).
    Devuelve (size, sizing_info) donde sizing_info documenta el método y el
    nocional para auditoría en execution_orders.
    """
    margin = _safe_float(setup.get("margin_usd"))
    leverage = _safe_float(setup.get("leverage"))
    entry = _safe_float(setup.get("entry_price"))

    if margin > 0 and leverage > 0 and entry > 0:
        notional = margin * leverage
        size = round(notional / entry, 8)
        if size > 0:
            return size, {
                "method": "margin_leverage",
                "margin_usd": round(margin, 2),
                "leverage": leverage,
                "notional_usd": round(notional, 2),
            }

    raw_qty = setup.get("quantity")
    if raw_qty is not None:
        qty = _safe_float(raw_qty, 0.0)
        if qty > 0:
            return round(qty, 8), {"method": "quantity"}

    stop = _safe_float(setup.get("stop_loss"))
    risk = _safe_float(setup.get("risk_amount"))
    if entry > 0 and stop > 0 and risk > 0:
        distance = abs(entry - stop)
        if distance > 0:
            size = round(risk / distance, 8)
            if size > 0:
                return size, {"method": "risk_amount"}

    return 0.0, {"method": "none"}


def build_futures_entry_order(setup: Dict[str, Any]) -> Dict[str, Any]:
    """Payload Kraken Futures para la orden principal (sendorder)."""
    direction = str(setup.get("direction") or "LONG").upper()
    order_type = str(setup.get("order_type") or "limit").strip().lower()
    futures_order_type = "lmt" if order_type == "limit" else "mkt"

    symbol = resolve_kraken_pair(setup.get("symbol"), "crypto_perp")
    size, _ = compute_futures_size(setup)
    if not symbol:
        raise ValueError(
            f"No se pudo resolver el contrato de futuros para {setup.get('symbol')} "
            f"({setup.get('market')})."
        )
    if size <= 0:
        raise ValueError(
            "Tamaño inválido: define 'margin_usd' + 'leverage', 'quantity' o 'risk_amount'."
        )

    order: Dict[str, Any] = {
        "symbol": symbol,
        "side": "buy" if direction == "LONG" else "sell",
        "size": size,
        "order_type": futures_order_type,
    }
    if futures_order_type == "lmt":
        entry = _safe_float(setup.get("entry_price"))
        if entry <= 0:
            raise ValueError("Orden límite sin entry_price válido.")
        order["limit_price"] = entry
    return order


def build_futures_protection_orders(setup: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Payloads Kraken Futures de SL/TP (stp / take_profit con reduceOnly)."""
    direction = str(setup.get("direction") or "LONG").upper()
    symbol = resolve_kraken_pair(setup.get("symbol"), "crypto_perp")
    size, _ = compute_futures_size(setup)
    if not symbol or size <= 0:
        return []

    exit_side = "sell" if direction == "LONG" else "buy"
    protections: List[Dict[str, Any]] = []

    stop_loss = setup.get("stop_loss")
    if stop_loss is not None:
        protections.append({
            "symbol": symbol,
            "side": exit_side,
            "size": size,
            "order_type": "stp",
            "stop_price": _safe_float(stop_loss),
            "reduce_only": True,
        })

    take_profit = setup.get("take_profit")
    if take_profit is not None:
        protections.append({
            "symbol": symbol,
            "side": exit_side,
            "size": size,
            "order_type": "take_profit",
            "stop_price": _safe_float(take_profit),
            "reduce_only": True,
        })

    return protections


def build_futures_leverage(setup: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Config de apalancamiento (leveragepreferences) o None si no aplica."""
    symbol = resolve_kraken_pair(setup.get("symbol"), "crypto_perp")
    leverage = setup.get("leverage")
    if not symbol or leverage is None:
        return None
    lev = _safe_float(leverage, 0.0)
    if lev <= 0:
        return None
    return {"symbol": symbol, "max_leverage": lev, "margin_mode": "isolated"}
