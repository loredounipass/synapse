"""Motor de evaluación del ciclo de vida de Trading Setups contra el pool de Redis.

Evalúa los setups activos comparando el precio en vivo y los indicadores
calculados en Redis, gestionando las transiciones:
  PENDING -> ACTIVATED | INVALIDATED | CANCELLED
"""

import logging
from typing import Any, Callable, Dict, List, Optional

from common.cache import get_trading_cached
from database import setups_store
from services.setups.condition_evaluator import evaluate_conditions

logger = logging.getLogger(__name__)


def _is_price_at_entry(
    current_price: float,
    entry_price: float,
    direction: str,
    stop_loss: float,
    tolerance_pct: float = 0.003,  # 0.3% de tolerancia para tocar la zona
) -> bool:
    """Determina si el precio actual ha alcanzado la zona de entrada."""
    direction = (direction or "LONG").upper()
    tol = entry_price * tolerance_pct

    if direction == "LONG":
        # En compras, el precio llega a la zona desde arriba o cruza la entrada sin haber roto el SL
        if current_price <= (entry_price + tol) and current_price > stop_loss:
            return True
    elif direction == "SHORT":
        # En ventas, el precio llega a la zona desde abajo o cruza la entrada sin haber roto el SL
        if current_price >= (entry_price - tol) and current_price < stop_loss:
            return True

    return False


def _is_price_past_invalidation(
    current_price: float,
    entry_price: float,
    stop_loss: float,
    direction: str,
) -> bool:
    """Verifica si el precio ya cruzó la entrada en contra y se adentró en zona de pérdida."""
    direction = (direction or "LONG").upper()
    if direction == "LONG":
        # En LONG: stop_loss < entry_price. Si el precio cae por debajo de la entrada más del 35% hacia SL
        distance = entry_price - stop_loss
        threshold = entry_price - (distance * 0.35)
        return current_price <= threshold
    else:
        # En SHORT: stop_loss > entry_price. Si el precio sube por encima de la entrada más del 35% hacia SL
        distance = stop_loss - entry_price
        threshold = entry_price + (distance * 0.35)
        return current_price >= threshold


def evaluate_setup_lifecycle(
    setup: Dict[str, Any],
    market_payload: Optional[Dict[str, Any]] = None,
    fetch_fn: Optional[Callable] = None,
) -> Dict[str, Any]:
    """Evalúa un setup contra el snapshot de mercado y actualiza su estado.
    
    Devuelve un diccionario con el setup actualizado y los metadatos de evaluación.
    """
    setup_id = setup.get("id")
    current_status = setup.get("status", "PENDING").upper()
    symbol = setup.get("symbol", "").upper()
    market = setup.get("market", "crypto").lower()
    provider = setup.get("provider", "coinbase").lower()
    timeframe = setup.get("timeframe", "15m")
    direction = setup.get("direction", "LONG").upper()
    entry_price = float(setup.get("entry_price") or 0.0)
    stop_loss = float(setup.get("stop_loss") or 0.0)
    take_profit = float(setup.get("take_profit") or 0.0)
    conditions = setup.get("conditions") or []

    # 1. Obtener payload de mercado de Redis si no fue provisto
    payload = market_payload
    if payload is None:
        try:
            payload = get_trading_cached(
                symbol=symbol,
                interval_str=timeframe,
                market=market,
                provider=provider,
                fetch_fn=fetch_fn,
            )
        except Exception as exc:
            logger.warning(
                f"[SetupEngine] No se pudo leer snapshot de Redis para {provider}:{symbol} {timeframe}: {exc}"
            )
            return {
                "setup": setup,
                "error": f"No se pudo consultar el feed de mercado para {symbol}",
                "state_changed": False,
            }

    if not isinstance(payload, dict) or payload.get("precio") is None:
        return {
            "setup": setup,
            "error": f"Datos incompletos en el feed de {symbol}",
            "state_changed": False,
        }

    current_price = float(payload["precio"])

    # 2. Evaluar todas las condiciones técnicas sobre el snapshot
    cond_eval = evaluate_conditions(conditions, payload)

    new_status = current_status
    new_outcome = setup.get("outcome") or "PENDING"
    actual_exit_price = setup.get("actual_exit_price")
    realized_rr = setup.get("realized_rr")
    pnl_percent = setup.get("pnl_percent")
    post_mortem = setup.get("post_mortem") or {}
    invalidation_reason = setup.get("invalidation_reason")
    alert_triggered = False

    # 3. Lógica de máquina de estados según el estado actual
    if current_status == "PENDING":
        # Verificación de Stop Loss inmediato (Invalidación por precio antes de entrar)
        if (direction == "LONG" and current_price <= stop_loss) or (
            direction == "SHORT" and current_price >= stop_loss
        ):
            new_status = "INVALIDATED"
            new_outcome = "INVALIDATED"
            invalidation_reason = (
                f"Stop Loss alcanzado en {current_price} antes de activación (SL: {stop_loss})"
            )
            post_mortem = {
                "result": "INVALIDATED",
                "reason": "pre_entry_sl_hit",
                "detail": invalidation_reason,
            }
        else:
            # Verificar si el precio llegó a la zona de entrada
            reached_entry = _is_price_at_entry(
                current_price, entry_price, direction, stop_loss
            )

            if reached_entry:
                if cond_eval["passed"]:
                    # ACTIVADO: Precio en zona y TODAS las condiciones satisfechas
                    new_status = "ACTIVATED"
                    new_outcome = "ACTIVATED"
                    alert_triggered = True
                    invalidation_reason = None
                    post_mortem = {
                        "activated_at_price": current_price,
                        "conditions_passed": cond_eval["passed_count"],
                    }
                    logger.info(
                        f"[SetupEngine] 🎉 SETUP ACTIVADO: {symbol} {direction} @ {current_price}"
                    )
                else:
                    # Precio en zona de entrada pero las condiciones aún no se cumplen.
                    # Se invalida si el precio quebró la entrada hacia la zona de pérdida (SL)
                    if _is_price_past_invalidation(current_price, entry_price, stop_loss, direction):
                        failed_reasons_str = "; ".join(cond_eval["failed_reasons"])
                        new_status = "INVALIDATED"
                        new_outcome = "INVALIDATED"
                        invalidation_reason = (
                            f"Precio quebró la entrada hacia Stop Loss ({current_price}) sin confirmar condiciones: {failed_reasons_str}"
                        )
                        post_mortem = {
                            "result": "INVALIDATED",
                            "reason": "failed_conditions_at_entry",
                            "failed_reasons": cond_eval["failed_reasons"],
                        }
                        logger.info(
                            f"[SetupEngine] ❌ SETUP INVALIDADO: {symbol} {direction} - {invalidation_reason}"
                        )
                    else:
                        # Permanece en PENDING monitoreando hasta que se cumplan las confirmaciones
                        invalidation_reason = None

    elif current_status == "ACTIVATED":
        # Monitoreo de cierre o invalidación post-activación
        if direction == "LONG":
            risk_dist = max(0.000001, entry_price - stop_loss)
            if current_price >= take_profit:
                new_status = "CLOSED"
                new_outcome = "WIN_T1"
                actual_exit_price = current_price
                realized_rr = round((current_price - entry_price) / risk_dist, 2)
                pnl_percent = round(((current_price - entry_price) / entry_price) * 100.0, 2) if entry_price > 0 else 0.0
                invalidation_reason = f"Take Profit completado en {current_price}"
                post_mortem = {
                    "result": "WIN",
                    "target_reached": "take_profit",
                    "actual_exit_price": current_price,
                    "realized_rr": realized_rr,
                    "pnl_percent": pnl_percent,
                    "lesson": "Objetivo técnico completado con éxito.",
                }
            elif current_price <= stop_loss:
                new_status = "CLOSED"
                new_outcome = "STOPPED_OUT"
                actual_exit_price = current_price
                realized_rr = round((current_price - entry_price) / risk_dist, 2)
                pnl_percent = round(((current_price - entry_price) / entry_price) * 100.0, 2) if entry_price > 0 else 0.0
                invalidation_reason = f"Stop Loss perforado en {current_price}"
                post_mortem = {
                    "result": "LOSS",
                    "actual_exit_price": current_price,
                    "realized_rr": realized_rr,
                    "pnl_percent": pnl_percent,
                    "lesson": "Stop Loss ejecutado. Riesgo contenido de acuerdo al plan.",
                }
        elif direction == "SHORT":
            risk_dist = max(0.000001, stop_loss - entry_price)
            if current_price <= take_profit:
                new_status = "CLOSED"
                new_outcome = "WIN_T1"
                actual_exit_price = current_price
                realized_rr = round((entry_price - current_price) / risk_dist, 2)
                pnl_percent = round(((entry_price - current_price) / entry_price) * 100.0, 2) if entry_price > 0 else 0.0
                invalidation_reason = f"Take Profit completado en {current_price}"
                post_mortem = {
                    "result": "WIN",
                    "target_reached": "take_profit",
                    "actual_exit_price": current_price,
                    "realized_rr": realized_rr,
                    "pnl_percent": pnl_percent,
                    "lesson": "Objetivo técnico en venta completado con éxito.",
                }
            elif current_price >= stop_loss:
                new_status = "CLOSED"
                new_outcome = "STOPPED_OUT"
                actual_exit_price = current_price
                realized_rr = round((entry_price - current_price) / risk_dist, 2)
                pnl_percent = round(((entry_price - current_price) / entry_price) * 100.0, 2) if entry_price > 0 else 0.0
                invalidation_reason = f"Stop Loss perforado en {current_price}"
                post_mortem = {
                    "result": "LOSS",
                    "actual_exit_price": current_price,
                    "realized_rr": realized_rr,
                    "pnl_percent": pnl_percent,
                    "lesson": "Stop Loss ejecutado en venta. Riesgo acotado.",
                }

    state_changed = new_status != current_status

    evaluation_details = {
        "current_price": current_price,
        "entry_price": entry_price,
        "stop_loss": stop_loss,
        "take_profit": take_profit,
        "direction": direction,
        "conditions_passed": cond_eval["passed"],
        "conditions_passed_count": cond_eval["passed_count"],
        "conditions_total_count": cond_eval["total_count"],
        "conditions": cond_eval["details"],
        "failed_reasons": cond_eval["failed_reasons"],
        "alert_triggered": alert_triggered,
        "evaluated_at": payload.get("history", {}).get("times", [None])[-1] or None,
    }

    # 4. Actualizar base de datos con los resultados y estado
    updated_setup = setups_store.update_setup_status(
        setup_id=setup_id,
        status=new_status,
        invalidation_reason=invalidation_reason,
        evaluation_details=evaluation_details,
        outcome=new_outcome,
        actual_exit_price=actual_exit_price,
        realized_rr=realized_rr,
        pnl_percent=pnl_percent,
        post_mortem=post_mortem,
    )

    return {
        "setup": updated_setup or setup,
        "state_changed": state_changed,
        "alert_triggered": alert_triggered,
        "evaluation": evaluation_details,
    }


def evaluate_all_setups(
    owner_id: Any,
    status: str = "PENDING",
    fetch_fn: Optional[Callable] = None,
) -> List[Dict[str, Any]]:
    """Evalúa todos los setups activos de un usuario contra el pool de Redis."""
    active_setups = setups_store.get_setups_by_owner(owner_id, status=status)
    results = []

    for setup in active_setups:
        try:
            res = evaluate_setup_lifecycle(setup, fetch_fn=fetch_fn)
            results.append(res)
        except Exception as exc:
            logger.error(
                f"[SetupEngine] Error evaluando setup {setup.get('id')}: {exc}"
            )

    return results

