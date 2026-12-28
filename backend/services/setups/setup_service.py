"""Capa de servicio y lógica de negocio para Trading Setups.

Calcula métricas de riesgo cuantitativo (R:R, riesgo en $, riesgo en %),
valida coherencia matemática y coordina operaciones CRUD y de evaluación.
"""

import logging
from typing import Any, Callable, Dict, List, Optional, Tuple

from common.cache import (
    CRYPTO_PERP_SYMBOLS,
    CRYPTO_SYMBOLS,
    STOCK_SYMBOLS,
    get_stock_provider,
)
from database import setups_store
from services.setups.setup_engine import evaluate_setup_lifecycle

logger = logging.getLogger(__name__)

VALID_MARKETS = ("crypto", "crypto_perp", "stock")
VALID_CRYPTO_PROVIDERS = ("coinbase", "binance", "kraken")


def resolve_setup_market_context(
    symbol: str,
    market: Optional[str] = None,
    provider: Optional[str] = None,
    timeframe: Optional[str] = None,
) -> Tuple[str, str, str]:
    """Resuelve (market, provider, timeframe) coherentes para el activo.

    Evita que activos de acciones/índices o perpetuos queden registrados con
    `market='crypto'` o `provider='coinbase'` por defecto.
    """
    norm_symbol = str(symbol or "").strip().upper()
    norm_tf = str(timeframe or "15m").strip() or "15m"
    norm_market = str(market or "").strip().lower()
    norm_provider = str(provider or "").strip().lower()

    if norm_symbol in STOCK_SYMBOLS:
        norm_market = "stock"
    elif norm_symbol in CRYPTO_PERP_SYMBOLS:
        norm_market = "crypto_perp"
    elif norm_symbol in CRYPTO_SYMBOLS:
        norm_market = "crypto"
    elif norm_market not in VALID_MARKETS:
        norm_market = "crypto"

    if norm_market == "stock":
        norm_provider = get_stock_provider(norm_symbol)
    elif norm_market == "crypto_perp":
        norm_provider = "kraken"
    else:
        if norm_provider not in VALID_CRYPTO_PROVIDERS:
            norm_provider = "coinbase"

    return norm_market, norm_provider, norm_tf


def calculate_setup_metrics(
    direction: str,
    entry_price: float,
    stop_loss: float,
    take_profit: float,
    risk_amount: float = 0.0,
    risk_percent: float = 0.0,
    provider: Optional[str] = None,
    market: Optional[str] = None,
    funding_rate: Optional[float] = None,
    expected_hold_hours: Optional[float] = None,
    slippage_bps: Optional[float] = None,
    taker_fee_pct: Optional[float] = None,
    maker_fee_pct: Optional[float] = None,
) -> Dict[str, Any]:
    """Calcula R:R, riesgo, tamaño de posición y costo neto opcional.

    Clásicos (backward-compatible): risk_amount, risk_percent, reward_amount,
    rr_ratio (BRUTO). Nuevos:
      - position_size_units / position_notional: sizing exacto cuando el
        riesgo está dado en dinero (`unidades = riesgo_$ / |entrada - stop|`).
        Sin capital conocido quedan en None (no se inventa el tamaño).
      - net_rr_ratio / cost_breakdown: R:R NETO de fees+slippage(+funding en
        perps) vía services.trading_costs, solo cuando se pasa
        provider+market. Las fees por defecto son estimaciones del tier base
        del proveedor (ver trading_costs.py: override por env/parámetros).
    """
    direction = (direction or "LONG").upper()
    entry = float(entry_price)
    sl = float(stop_loss)
    tp = float(take_profit)

    if entry <= 0:
        return {
            "risk_amount": 0.0,
            "risk_percent": 0.0,
            "reward_amount": 0.0,
            "rr_ratio": 0.0,
            "position_size_units": None,
            "position_notional": None,
            "net_rr_ratio": None,
            "cost_breakdown": None,
        }

    if direction == "LONG":
        risk_per_unit = max(0.0, entry - sl)
        reward_per_unit = max(0.0, tp - entry)
        calc_risk_percent = (risk_per_unit / entry) * 100.0 if entry > 0 else 0.0
    else:  # SHORT
        risk_per_unit = max(0.0, sl - entry)
        reward_per_unit = max(0.0, entry - tp)
        calc_risk_percent = (risk_per_unit / entry) * 100.0 if entry > 0 else 0.0

    rr_ratio = (
        round(reward_per_unit / risk_per_unit, 2)
        if risk_per_unit > 0
        else 0.0
    )

    final_risk_percent = float(risk_percent) if risk_percent and risk_percent > 0 else round(calc_risk_percent, 2)
    final_risk_amount = float(risk_amount) if risk_amount and risk_amount > 0 else 0.0
    reward_amount = (
        round(final_risk_amount * rr_ratio, 2)
        if final_risk_amount > 0 and rr_ratio > 0
        else 0.0
    )

    # ── Position sizing exacto (unidades + nocional) ──
    position_size_units = None
    position_notional = None
    if final_risk_amount > 0 and risk_per_unit > 0:
        position_size_units = round(final_risk_amount / risk_per_unit, 8)
        position_notional = round(position_size_units * entry, 2)

    # ── Costos reales -> R:R neto (opt-in: requiere provider+market) ──
    net_rr_ratio = None
    cost_breakdown = None
    if provider and market:
        try:
            from services.trading_costs import estimate_trade_costs
            cost_breakdown = estimate_trade_costs(
                direction=direction,
                entry=entry,
                stop=sl,
                take_profit=tp,
                provider=str(provider),
                market=str(market),
                funding_rate=funding_rate,
                expected_hold_hours=expected_hold_hours,
                slippage_bps=slippage_bps,
                taker_fee_pct=taker_fee_pct,
                maker_fee_pct=maker_fee_pct,
            )
            net_rr_ratio = cost_breakdown.get("net_rr_ratio")
        except Exception as exc:  # nunca romper la creación por el costo
            logger.warning(f"[SetupService] Costos netos no calculables: {exc}")

    return {
        "risk_amount": final_risk_amount,
        "risk_percent": final_risk_percent,
        "reward_amount": reward_amount,
        "rr_ratio": rr_ratio,
        "position_size_units": position_size_units,
        "position_notional": position_notional,
        "net_rr_ratio": net_rr_ratio,
        "cost_breakdown": cost_breakdown,
    }


# Claves conocidas de gestión activa (el resto se descarta: sin sorpresas).
MANAGEMENT_RULE_KEYS = {
    "be_enabled": bool,
    "be_trigger_r": float,
    "partial_enabled": bool,
    "partial_pct": float,
    "trailing_enabled": bool,
    "trailing_atr_mult": float,
}


def normalize_management_rules(rules: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Normaliza y acota las reglas de gestión activa (tipos + rangos).

    Defaults conservadores cuando el valor es inválido: BE trigger +1.0R,
    parcial 50%, trailing 2.0xATR. No se aceptan claves desconocidas.
    """
    if not isinstance(rules, dict):
        return {}
    out: Dict[str, Any] = {}
    for key, caster in MANAGEMENT_RULE_KEYS.items():
        if key not in rules or rules[key] is None:
            continue
        try:
            value = caster(rules[key])
        except (TypeError, ValueError):
            logger.warning(f"[SetupService] Regla de gestión {key}={rules[key]!r} inválida; se ignora")
            continue
        if key == "be_trigger_r":
            value = max(0.1, min(10.0, value))
        elif key == "partial_pct":
            value = max(1.0, min(100.0, value))
        elif key == "trailing_atr_mult":
            value = max(0.1, min(20.0, value))
        out[key] = value
    return out


def validate_take_profit_2(direction: str, take_profit: float, take_profit_2: Optional[float]) -> Tuple[bool, Optional[str]]:
    """TP2 debe estar DEL LADO CORRECTO más allá de TP1 (extensión del trade)."""
    if take_profit_2 is None:
        return True, None
    try:
        tp1 = float(take_profit)
        tp2 = float(take_profit_2)
    except (TypeError, ValueError):
        return False, "take_profit_2 debe ser numérico."
    if tp2 <= 0:
        return False, "take_profit_2 debe ser positivo."
    direction = (direction or "LONG").upper()
    if direction == "LONG" and tp2 <= tp1:
        return False, "En LONG, take_profit_2 debe ser MAYOR que take_profit (TP1)."
    if direction == "SHORT" and tp2 >= tp1:
        return False, "En SHORT, take_profit_2 debe ser MENOR que take_profit (TP1)."
    return True, None


def validate_setup_levels(
    direction: str,
    entry_price: float,
    stop_loss: float,
    take_profit: float,
) -> Tuple[bool, Optional[str]]:
    """Valida que los niveles de precio sean matemáticamente lógicos para la dirección elegida."""
    dir_upper = (direction or "LONG").upper()
    if dir_upper not in ("LONG", "SHORT"):
        return False, f"Dirección desconocida: {direction}"

    if entry_price <= 0 or stop_loss <= 0 or take_profit <= 0:
        return False, "Los precios deben ser valores numéricos positivos."

    if dir_upper == "LONG":
        if stop_loss >= entry_price:
            return False, "En una compra (LONG), el Stop Loss debe ser menor al precio de entrada."
        if take_profit <= entry_price:
            return False, "En una compra (LONG), el Take Profit debe ser mayor al precio de entrada."
    elif dir_upper == "SHORT":
        if stop_loss <= entry_price:
            return False, "En una venta (SHORT), el Stop Loss debe ser mayor al precio de entrada."
        if take_profit >= entry_price:
            return False, "En una venta (SHORT), el Take Profit debe ser menor al precio de entrada."

    return True, None


def create_trading_setup(
    owner_id: Any,
    symbol: str,
    direction: str,
    entry_price: float,
    stop_loss: float,
    take_profit: float,
    market: str = "crypto",
    provider: str = "coinbase",
    timeframe: str = "15m",
    risk_amount: float = 0.0,
    risk_percent: float = 0.0,
    conditions: Optional[List[Dict[str, Any]]] = None,
    notes: Optional[str] = None,
    auto_evaluate: bool = True,
    fetch_fn: Optional[Callable] = None,
    take_profit_2: Optional[float] = None,
    management_rules: Optional[Dict[str, Any]] = None,
    funding_rate: Optional[float] = None,
    expected_hold_hours: Optional[float] = None,
    slippage_bps: Optional[float] = None,
    taker_fee_pct: Optional[float] = None,
    maker_fee_pct: Optional[float] = None,
    order_type: str = "limit",
    quantity: Optional[float] = None,
    execution_enabled: bool = False,
    leverage: Optional[float] = None,
    margin_usd: Optional[float] = None,
) -> Dict[str, Any]:
    """Crea un nuevo setup, calcula métricas y ejecuta evaluación inmediata opcional.

    Extendido con TP2 (`take_profit_2`, debe estar más allá de TP1 del lado
    correcto) y reglas de gestión activa opt-in (`management_rules`:
    be_enabled/be_trigger_r, partial_enabled/partial_pct,
    trailing_enabled/trailing_atr_mult). Los parámetros de costo
    (funding_rate/expected_hold_hours/slippage/fees) alimentan el R:R NETO
    devuelto en las métricas; sin ellos el neto se calcula con los defaults
    documentados del proveedor (fees estimadas del tier base).
    """
    valid, error_msg = validate_setup_levels(direction, entry_price, stop_loss, take_profit)
    if not valid:
        raise ValueError(error_msg)

    tp2_valid, tp2_error = validate_take_profit_2(direction, take_profit, take_profit_2)
    if not tp2_valid:
        raise ValueError(tp2_error)

    market, provider, timeframe = resolve_setup_market_context(
        symbol=symbol,
        market=market,
        provider=provider,
        timeframe=timeframe,
    )

    metrics = calculate_setup_metrics(
        direction=direction,
        entry_price=entry_price,
        stop_loss=stop_loss,
        take_profit=take_profit,
        risk_amount=risk_amount,
        risk_percent=risk_percent,
        provider=provider,
        market=market,
        funding_rate=funding_rate,
        expected_hold_hours=expected_hold_hours,
        slippage_bps=slippage_bps,
        taker_fee_pct=taker_fee_pct,
        maker_fee_pct=maker_fee_pct,
    )

    setup = setups_store.create_setup(
        owner_id=owner_id,
        symbol=symbol,
        direction=direction,
        entry_price=entry_price,
        stop_loss=stop_loss,
        take_profit=take_profit,
        market=market,
        provider=provider,
        timeframe=timeframe,
        risk_amount=metrics["risk_amount"],
        risk_percent=metrics["risk_percent"],
        reward_amount=metrics["reward_amount"],
        rr_ratio=metrics["rr_ratio"],
        conditions=conditions,
        notes=notes,
        take_profit_2=take_profit_2,
        management_rules=normalize_management_rules(management_rules),
        order_type=order_type,
        quantity=quantity,
        execution_enabled=execution_enabled,
        leverage=leverage,
        margin_usd=margin_usd,
    )
    # Las métricas enriquecidas (sizing + costo neto) viajan al caller sin
    # pisar las columnas persistidas del store.
    setup = {**(setup or {}), "metrics": metrics}

    if auto_evaluate:
        try:
            eval_result = evaluate_setup_lifecycle(setup, fetch_fn=fetch_fn)
            final_setup = eval_result.get("setup") or setup
            return {**final_setup, "metrics": metrics}
        except Exception as exc:
            logger.warning(f"[SetupService] Auto-evaluación inicial falló: {exc}")

    return setup


def get_user_setups(
    owner_id: Any,
    status: Optional[str] = None,
    symbol: Optional[str] = None,
) -> List[Dict[str, Any]]:
    return setups_store.get_setups_by_owner(owner_id, status=status, symbol=symbol)


def get_single_setup(setup_id: Any, owner_id: Optional[Any] = None) -> Optional[Dict[str, Any]]:
    return setups_store.get_setup_by_id(setup_id, owner_id=owner_id)


def modify_trading_setup(
    setup_id: Any,
    owner_id: Any,
    updates: Dict[str, Any],
    fetch_fn: Optional[Callable] = None,
) -> Optional[Dict[str, Any]]:
    """Modifica un setup existente y recalcula métricas si cambiaron los precios."""
    current = setups_store.get_setup_by_id(setup_id, owner_id)
    if not current:
        return None

    direction = updates.get("direction", current.get("direction"))
    entry_price = float(updates.get("entry_price", current.get("entry_price")))
    stop_loss = float(updates.get("stop_loss", current.get("stop_loss")))
    take_profit = float(updates.get("take_profit", current.get("take_profit")))
    take_profit_2 = updates.get("take_profit_2", current.get("take_profit_2"))

    valid, error_msg = validate_setup_levels(direction, entry_price, stop_loss, take_profit)
    if not valid:
        raise ValueError(error_msg)

    tp2_valid, tp2_error = validate_take_profit_2(direction, take_profit, take_profit_2)
    if not tp2_valid:
        raise ValueError(tp2_error)

    risk_amt = updates.get("risk_amount", current.get("risk_amount"))
    risk_pct = updates.get("risk_percent", current.get("risk_percent"))

    next_symbol = str(updates.get("symbol", current.get("symbol")) or "").strip().upper()
    market, provider, timeframe = resolve_setup_market_context(
        symbol=next_symbol,
        market=updates.get("market", current.get("market", "crypto")),
        provider=updates.get("provider", current.get("provider", "coinbase")),
        timeframe=updates.get("timeframe", current.get("timeframe", "15m")),
    )
    metrics = calculate_setup_metrics(
        direction=direction,
        entry_price=entry_price,
        stop_loss=stop_loss,
        take_profit=take_profit,
        risk_amount=risk_amt,
        risk_percent=risk_pct,
        provider=provider,
        market=market,
    )

    merged_updates = dict(updates)
    merged_updates["symbol"] = next_symbol
    merged_updates["market"] = market
    merged_updates["provider"] = provider
    merged_updates["timeframe"] = timeframe
    # Las métricas persistibles (las no-persistibles como cost_breakdown las
    # filtra el store por allowed_fields).
    merged_updates.update({
        k: v for k, v in metrics.items()
        if k in ("risk_amount", "risk_percent", "reward_amount", "rr_ratio")
    })
    # El modelo envía 'management'; el store lo persiste como 'management_rules'.
    if "management" in merged_updates:
        _mgmt = merged_updates.pop("management")
        if _mgmt is not None and "management_rules" not in merged_updates:
            merged_updates["management_rules"] = _mgmt
    if "management_rules" in merged_updates:
        merged_updates["management_rules"] = normalize_management_rules(merged_updates["management_rules"])

    updated = setups_store.update_setup(setup_id, owner_id, merged_updates)

    # Si el setup está ACTIVATED con orden viva en Kraken y cambió el stop_loss,
    # sincronizar el SL en el exchange (moverlo para proteger la ganancia).
    # Best-effort: un fallo de sincronización no revierte la edición del setup.
    if (
        updated
        and str(updated.get("status") or "").upper() == "ACTIVATED"
        and "stop_loss" in updates
    ):
        _old_stop = current.get("stop_loss")
        try:
            _sl_changed = _old_stop is None or abs(float(_old_stop) - stop_loss) > 1e-9
        except (TypeError, ValueError):
            _sl_changed = True
        if _sl_changed:
            try:
                from services.execution import sync_stop_loss
                sync_res = sync_stop_loss(updated, stop_loss)
                if not sync_res.get("synced"):
                    logger.info(
                        f"[SetupService] SL no sincronizado en Kraken: {sync_res.get('reason')}"
                    )
                updated = {**(updated or {}), "stop_loss_sync": sync_res}
            except Exception as exc:
                logger.warning(f"[SetupService] sync_stop_loss falló: {exc}")

    if updated and updated.get("status") == "PENDING":
        try:
            eval_res = evaluate_setup_lifecycle(updated, fetch_fn=fetch_fn)
            return eval_res.get("setup") or updated
        except Exception as exc:
            logger.warning(f"[SetupService] Re-evaluación post-update falló: {exc}")

    return updated


def remove_trading_setup(setup_id: Any, owner_id: Any) -> bool:
    return setups_store.delete_setup(setup_id, owner_id)


def evaluate_user_setup(
    setup_id: Any,
    owner_id: Any,
    fetch_fn: Optional[Callable] = None,
) -> Dict[str, Any]:
    setup = setups_store.get_setup_by_id(setup_id, owner_id)
    if not setup:
        raise ValueError("Trading setup no encontrado o no pertenece al usuario.")
    return evaluate_setup_lifecycle(setup, fetch_fn=fetch_fn)


def get_performance_summary(
    owner_id: Any,
    lookback_days: Optional[int] = None,
    symbol: Optional[str] = None,
) -> Dict[str, Any]:
    """Obtiene el resumen consolidado de efectividad y calibración (Self-Learning Loop)."""
    return setups_store.get_setups_performance_summary(
        owner_id=owner_id,
        lookback_days=lookback_days,
        symbol=symbol,
    )

