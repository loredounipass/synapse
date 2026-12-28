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
    # Estado de gestión activa (solo lo modifica la rama ACTIVATED)
    mgmt_state: Optional[Dict[str, Any]] = None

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
        # ── Monitoreo post-activación con GESTIÓN ACTIVA opt-in ──
        # Con `management_rules` vacío (default) el comportamiento es 100%
        # legacy: TP -> WIN_T1 cierre completo, SL -> STOPPED_OUT. Ninguna
        # regla se aplica automáticamente: el modelo/usuario deben pedirla.
        #
        # Reglas (deterministas y documentadas):
        #  1. Parcial en TP1 (`partial_enabled` + `partial_pct`%): se banca
        #     R parcial y el resto continúa hacia TP2/SL. Solo se toma UNA vez.
        #  2. Break-Even (`be_enabled` + `be_trigger_r`): al alcanzar +R
        #     trigger, el stop efectivo pasa a la entrada (ratchet).
        #  3. Trailing (`trailing_enabled` + `trailing_atr_mult`): solo con
        #     beneficio abierto, el stop efectivo sigue al precio a k×ATR(14)
        #     del payload vivo (`atr14`), nunca en contra (ratchet).
        #  4. Salidas: stop efectivo primero (conservador: si el snapshot toca
        #     stop y target a la vez, cuenta el stop) -> WIN_T1 solo si la R
        #     total (bankeada + resto) es positiva, si no STOPPED_OUT;
        #     TP2 -> WIN_T2.
        mgmt_rules = setup.get("management_rules") or {}
        mgmt_state = dict(setup.get("management_state") or {})

        def _mgmt_float(key, default):
            try:
                return float(mgmt_rules.get(key, default))
            except (TypeError, ValueError):
                return float(default)

        be_enabled = bool(mgmt_rules.get("be_enabled", False))
        be_trigger_r = _mgmt_float("be_trigger_r", 1.0)
        partial_enabled = bool(mgmt_rules.get("partial_enabled", False))
        partial_pct = min(max(_mgmt_float("partial_pct", 50.0), 0.0), 100.0) / 100.0
        trailing_enabled = bool(mgmt_rules.get("trailing_enabled", False))
        trailing_atr_mult = max(0.0, _mgmt_float("trailing_atr_mult", 2.0))

        try:
            tp2 = float(setup.get("take_profit_2")) if setup.get("take_profit_2") is not None else None
        except (TypeError, ValueError):
            tp2 = None

        direction_sign = 1.0 if direction == "LONG" else -1.0
        risk_dist = max(0.000001, (entry_price - stop_loss) if direction == "LONG" else (stop_loss - entry_price))
        realized_r = direction_sign * (current_price - entry_price) / risk_dist

        try:
            effective_stop = float(mgmt_state.get("effective_stop")) if mgmt_state.get("effective_stop") is not None else stop_loss
        except (TypeError, ValueError):
            effective_stop = stop_loss
        partials = mgmt_state.get("partials_taken") if isinstance(mgmt_state.get("partials_taken"), list) else []
        banked_r = 0.0
        partial_frac_taken = 0.0
        partial_pnl_pct = 0.0
        for p in partials:
            if not isinstance(p, dict):
                continue
            try:
                pct = float(p.get("pct", 0.0)) / 100.0
                banked_r += pct * float(p.get("r", 0.0))
                partial_frac_taken += pct
                if entry_price > 0:
                    partial_pnl_pct += pct * direction_sign * (float(p.get("price", 0.0)) - entry_price) / entry_price * 100.0
            except (TypeError, ValueError, ZeroDivisionError):
                continue
        partial_frac_taken = min(partial_frac_taken, 1.0)

        management_events: List[str] = []
        evaluated_at = (payload.get("history") or {}).get("times", [None])[-1] if isinstance(payload.get("history"), dict) else None

        # 1) Parcial en TP1 (una sola vez)
        tp1_reached = (current_price >= take_profit) if direction == "LONG" else (current_price <= take_profit)
        if partial_enabled and tp1_reached and not partials:
            r_tp1 = direction_sign * (take_profit - entry_price) / risk_dist
            partials.append({
                "pct": round(partial_pct * 100.0, 2),
                "price": current_price,
                "r": round(r_tp1, 2),
                "at": evaluated_at,
            })
            banked_r += partial_pct * r_tp1
            partial_frac_taken = min(partial_frac_taken + partial_pct, 1.0)
            if entry_price > 0:
                partial_pnl_pct += partial_pct * direction_sign * (current_price - entry_price) / entry_price * 100.0
            management_events.append(
                f"PARCIAL {round(partial_pct * 100.0)}% cerrado en TP1 {current_price} (bankea +{r_tp1:.2f}R)"
            )

        # 2) Break-Even al alcanzar el trigger de R
        if be_enabled and not mgmt_state.get("be_moved") and realized_r >= be_trigger_r:
            effective_stop = entry_price
            mgmt_state["be_moved"] = True
            management_events.append(
                f"BREAK-EVEN: stop efectivo -> entrada {entry_price} (alcanzó +{realized_r:.2f}R >= +{be_trigger_r:.2f}R)"
            )

        # 3) Trailing por ATR (solo con beneficio abierto; ratchet a favor)
        atr_now = payload.get("atr14")
        if trailing_enabled and atr_now is not None and realized_r > 0:
            try:
                atr_val = float(atr_now)
                if atr_val > 0:
                    trail = current_price - direction_sign * trailing_atr_mult * atr_val
                    if direction == "LONG" and trail > effective_stop:
                        effective_stop = trail
                        management_events.append(
                            f"TRAILING: stop sigue a {trail:.2f} (-{trailing_atr_mult:g}xATR14)"
                        )
                    elif direction == "SHORT" and trail < effective_stop:
                        effective_stop = trail
                        management_events.append(
                            f"TRAILING: stop sigue a {trail:.2f} (+{trailing_atr_mult:g}xATR14)"
                        )
            except (TypeError, ValueError):
                pass

        mgmt_state["effective_stop"] = effective_stop
        mgmt_state["partials_taken"] = partials
        mgmt_state["banked_r"] = round(banked_r, 2)
        mgmt_state["last_realized_r"] = round(realized_r, 2)
        if management_events:
            mgmt_state["events"] = list(mgmt_state.get("events") or []) + management_events

        # 4) Salidas: stop efectivo primero (conservador), luego TP2, luego legacy TP1.
        stopped = (current_price <= effective_stop) if direction == "LONG" else (current_price >= effective_stop)
        hit_tp2 = tp2 is not None and ((current_price >= tp2) if direction == "LONG" else (current_price <= tp2))

        def _weighted_totals(exit_price):
            exit_r = direction_sign * (exit_price - entry_price) / risk_dist
            exit_pnl = direction_sign * (exit_price - entry_price) / entry_price * 100.0 if entry_price > 0 else 0.0
            total_r = banked_r + (1.0 - partial_frac_taken) * exit_r
            total_pnl = partial_pnl_pct + (1.0 - partial_frac_taken) * exit_pnl
            return round(total_r, 2), round(total_pnl, 2)

        if stopped:
            # Convención legacy conservada: el precio de salida registrado es
            # el snapshot OBSERVADO (no el nivel idealizado del stop); el
            # nivel efectivo queda documentado en el post-mortem.
            new_status = "CLOSED"
            realized_rr, pnl_percent = _weighted_totals(current_price)
            new_outcome = "WIN_T1" if realized_rr > 0 else "STOPPED_OUT"
            actual_exit_price = current_price
            if realized_rr > 0:
                invalidation_reason = (
                    f"Stop efectivo ({effective_stop}) alcanzado con beneficio bankeado "
                    f"por gestión activa: R total {realized_rr:+.2f}"
                )
            else:
                invalidation_reason = f"Stop Loss perforado en {current_price}"
            post_mortem = {
                "result": "WIN" if realized_rr > 0 else "LOSS",
                "target_reached": "effective_stop",
                "actual_exit_price": current_price,
                "effective_stop": effective_stop,
                "realized_rr": realized_rr,
                "pnl_percent": pnl_percent,
                "banked_r": round(banked_r, 2),
                "partials_taken": partials,
                "management_events": management_events,
                "lesson": (
                    "Gestión activa cerró la posición con resultado neto positivo."
                    if realized_rr > 0
                    else "Stop Loss ejecutado. Riesgo contenido de acuerdo al plan."
                ),
            }
        elif hit_tp2:
            new_status = "CLOSED"
            new_outcome = "WIN_T2"
            actual_exit_price = tp2
            realized_rr, pnl_percent = _weighted_totals(tp2)
            invalidation_reason = f"Take Profit 2 completado en {tp2}"
            post_mortem = {
                "result": "WIN",
                "target_reached": "take_profit_2",
                "actual_exit_price": tp2,
                "realized_rr": realized_rr,
                "pnl_percent": pnl_percent,
                "banked_r": round(banked_r, 2),
                "partials_taken": partials,
                "management_events": management_events,
                "lesson": "Objetivo extendido (TP2) completado con parcial bankeado.",
            }
        elif tp2 is None and not partial_enabled and tp1_reached:
            # Legacy exacto: cierre completo en TP1 a precio del snapshot.
            new_status = "CLOSED"
            new_outcome = "WIN_T1"
            actual_exit_price = current_price
            realized_rr = round(direction_sign * (current_price - entry_price) / risk_dist, 2)
            pnl_percent = round(direction_sign * (current_price - entry_price) / entry_price * 100.0, 2) if entry_price > 0 else 0.0
            invalidation_reason = f"Take Profit completado en {current_price}"
            lesson = (
                "Objetivo técnico completado con éxito."
                if direction == "LONG"
                else "Objetivo técnico en venta completado con éxito."
            )
            post_mortem = {
                "result": "WIN",
                "target_reached": "take_profit",
                "actual_exit_price": current_price,
                "realized_rr": realized_rr,
                "pnl_percent": pnl_percent,
                "lesson": lesson,
            }
        # Si no hay cierre: el setup permanece ACTIVATED (parcial bankeado,
        # resto corriendo con stop efectivo / BE / trailing actualizados).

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
    if mgmt_state is not None:
        evaluation_details["management"] = {
            "effective_stop": mgmt_state.get("effective_stop"),
            "be_moved": bool(mgmt_state.get("be_moved", False)),
            "banked_r": mgmt_state.get("banked_r"),
            "last_realized_r": mgmt_state.get("last_realized_r"),
            "partials_taken": mgmt_state.get("partials_taken") or [],
            "events": mgmt_state.get("events") or [],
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
        management_state=mgmt_state,
    )

    # 5. Hook de ejecución automática (Capa 3): SOLO en transición de estado.
    #    ACTIVATED -> envía la orden a Kraken (o la simula) si execution_enabled.
    #    INVALIDATED/CANCELLED -> NO se envía nada; solo se registra el motivo.
    #    El import es perezoso para evitar dependencias circulares y para que
    #    el motor siga siendo testeable sin la capa de ejecución.
    execution_result = None
    if state_changed:
        final_setup = updated_setup or setup
        try:
            if new_status == "ACTIVATED":
                from services.execution.execution_service import on_setup_activated
                execution_result = on_setup_activated(final_setup)
            elif new_status in ("INVALIDATED", "CANCELLED"):
                from services.execution.execution_service import on_setup_not_executed
                on_setup_not_executed(final_setup, new_status)
        except Exception as exc:
            logger.error(
                f"[SetupEngine] Error en el hook de ejecución del setup {setup_id}: {exc}"
            )

    result = {
        "setup": updated_setup or setup,
        "state_changed": state_changed,
        "alert_triggered": alert_triggered,
        "evaluation": evaluation_details,
    }
    if execution_result is not None:
        result["execution"] = execution_result
    return result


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

