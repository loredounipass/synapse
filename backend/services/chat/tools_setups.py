"""Herramientas MCP de gestión de Trading Setups para el agente Woody.

Permite al LLM crear, listar, modificar y eliminar setups de trading
con validación de niveles y reglas condicionales multi-indicador.
"""

import logging
from typing import Any, Dict, Optional, Tuple

from services.setups.setup_service import (
    create_trading_setup,
    get_user_setups,
    get_single_setup,
    modify_trading_setup,
    remove_trading_setup,
    get_performance_summary,
    calculate_setup_metrics,
    resolve_setup_market_context,
)
from services.setups.parameters_catalog import INDICATORS_BY_ID
from services.setups.parameters_service import (
    build_active_setup_policy,
    reset_user_parameters_profile,
    update_user_parameters_profile,
    validate_setup_against_user_policy,
)

logger = logging.getLogger(__name__)


def handle_get_user_setup_parameters(
    args: Dict[str, Any], owner_id: Any
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Ejecuta la tool MCP get_user_setup_parameters para leer el perfil configurado del usuario."""
    try:
        policy = build_active_setup_policy(owner_id)
        meta = {
            "tool": "get_user_setup_parameters",
            "preset_name": policy.get("preset_name"),
            "active_count": policy.get("active_count", 0),
            "total_count": policy.get("total_count", 19),
            "user_configured": policy.get("user_configured", False),
            "success": True,
        }
        result = {
            "success": True,
            "preset_name": policy.get("preset_name"),
            "user_configured": policy.get("user_configured", False),
            "global_rules": policy.get("global_rules", {}),
            "active_count": policy.get("active_count", 0),
            "total_count": policy.get("total_count", 19),
            "active_indicators": policy.get("active_indicators", []),
            "disabled_indicators": [
                item["id"] for item in policy.get("disabled_indicators", [])
            ],
            "directive": (
                "Usa EXCLUSIVAMENTE `active_indicators` y sus umbrales junto con `global_rules` "
                "para analizar el mercado y formular setups. NO exijas ni incluyas en `conditions` "
                "ninguno de los `disabled_indicators`."
            ),
        }
        return result, meta
    except Exception as exc:
        logger.warning(f"[ToolsSetups] Error leyendo parámetros de usuario: {exc}")
        return (
            {"success": False, "error": str(exc)},
            {"tool": "get_user_setup_parameters", "success": False, "error": str(exc)},
        )


def handle_update_user_setup_parameters(
    args: Dict[str, Any], owner_id: Any
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Ejecuta la tool MCP update_user_setup_parameters para activar, desactivar o editar parámetros."""
    if not owner_id:
        return (
            {"success": False, "error": "Se requiere usuario autenticado (owner_id) para modificar parámetros."},
            {"tool": "update_user_setup_parameters", "success": False},
        )

    args = args if isinstance(args, dict) else {}
    reset_flag = bool(args.get("reset_to_defaults", False))
    enable_list = args.get("enable_indicators") or []
    disable_list = args.get("disable_indicators") or []
    raw_ind_cfg = args.get("indicators_config")
    raw_global = args.get("global_rules")
    preset_name = args.get("preset_name")

    merged_ind_cfg: Dict[str, Dict[str, Any]] = {}
    if isinstance(raw_ind_cfg, dict):
        for k, v in raw_ind_cfg.items():
            norm_k = str(k).strip().lower()
            if norm_k not in INDICATORS_BY_ID:
                return (
                    {
                        "success": False,
                        "error": f"Indicador desconocido: '{k}'. Válidos: {', '.join(INDICATORS_BY_ID.keys())}",
                    },
                    {"tool": "update_user_setup_parameters", "success": False},
                )
            if isinstance(v, dict):
                merged_ind_cfg[norm_k] = dict(v)

    for ind_id in enable_list if isinstance(enable_list, list) else []:
        norm_k = str(ind_id).strip().lower()
        if norm_k not in INDICATORS_BY_ID:
            return (
                {
                    "success": False,
                    "error": f"Indicador desconocido en enable_indicators: '{ind_id}'. Válidos: {', '.join(INDICATORS_BY_ID.keys())}",
                },
                {"tool": "update_user_setup_parameters", "success": False},
            )
        merged_ind_cfg.setdefault(norm_k, {})["enabled"] = True

    for ind_id in disable_list if isinstance(disable_list, list) else []:
        norm_k = str(ind_id).strip().lower()
        if norm_k not in INDICATORS_BY_ID:
            return (
                {
                    "success": False,
                    "error": f"Indicador desconocido en disable_indicators: '{ind_id}'. Válidos: {', '.join(INDICATORS_BY_ID.keys())}",
                },
                {"tool": "update_user_setup_parameters", "success": False},
            )
        merged_ind_cfg.setdefault(norm_k, {})["enabled"] = False

    try:
        if reset_flag:
            reset_user_parameters_profile(owner_id)

        patch_payload: Dict[str, Any] = {}
        if isinstance(preset_name, str) and preset_name.strip():
            patch_payload["preset_name"] = preset_name.strip()
        if isinstance(raw_global, dict) and raw_global:
            patch_payload["global_rules"] = raw_global
        if merged_ind_cfg:
            patch_payload["indicators_config"] = merged_ind_cfg

        if patch_payload:
            updated_profile = update_user_parameters_profile(owner_id, patch_payload)
        else:
            updated_profile = reset_user_parameters_profile(owner_id) if reset_flag else update_user_parameters_profile(owner_id, {})

        policy = build_active_setup_policy(owner_id, profile=updated_profile)
        meta = {
            "tool": "update_user_setup_parameters",
            "preset_name": policy.get("preset_name"),
            "active_count": policy.get("active_count", 0),
            "total_count": policy.get("total_count", 19),
            "setup_params_updated": True,
            "profile": updated_profile,
            "success": True,
        }
        result = {
            "success": True,
            "message": f"Parámetros de setup actualizados ({policy.get('active_count')}/{policy.get('total_count')} indicadores activos).",
            "preset_name": policy.get("preset_name"),
            "global_rules": policy.get("global_rules", {}),
            "active_count": policy.get("active_count", 0),
            "total_count": policy.get("total_count", 19),
            "active_indicators": policy.get("active_indicators", []),
            "disabled_indicators": [item["id"] for item in policy.get("disabled_indicators", [])],
        }
        return result, meta
    except Exception as exc:
        logger.warning(f"[ToolsSetups] Error actualizando parámetros de usuario: {exc}")
        return (
            {"success": False, "error": str(exc)},
            {"tool": "update_user_setup_parameters", "success": False, "error": str(exc)},
        )


def handle_create_trading_setup(
    args: Dict[str, Any],
    owner_id: Any,
    fetch_fn=None,
    context_data: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Ejecuta la tool create_trading_setup invocada por el modelo."""
    ctx = context_data if isinstance(context_data, dict) else {}
    ctx_symbol = str(ctx.get("symbol") or "").strip().upper()
    raw_symbol = args.get("symbol") or ctx.get("symbol")
    symbol = str(raw_symbol).strip().upper() if raw_symbol else None
    same_symbol = bool(symbol and ctx_symbol and symbol == ctx_symbol)

    direction = (args.get("direction") or "LONG").upper()
    entry_price = args.get("entry_price")
    stop_loss = args.get("stop_loss")
    take_profit = args.get("take_profit")
    take_profit_2 = args.get("take_profit_2")
    management = args.get("management")
    expected_hold_hours = args.get("expected_hold_hours")
    funding_rate = args.get("funding_rate")
    raw_market = args.get("market") or (ctx.get("market") if same_symbol else None)
    raw_provider = args.get("provider") or (ctx.get("provider") if same_symbol else None)
    raw_timeframe = args.get("timeframe") or ctx.get("timeframe") or ctx.get("interval") or "15m"
    market, provider, timeframe = resolve_setup_market_context(
        symbol=symbol or "",
        market=raw_market,
        provider=raw_provider,
        timeframe=raw_timeframe,
    )
    conditions = args.get("conditions") or []
    notes = args.get("notes") or "Setup formulado por Woody AI Agent"
    risk_amount = args.get("risk_amount", 0.0)
    risk_percent = args.get("risk_percent", 0.0)

    if not symbol or entry_price is None or stop_loss is None or take_profit is None:
        return (
            {
                "success": False,
                "error": "symbol, direction, entry_price, stop_loss y take_profit son obligatorios.",
            },
            {"tool": "create_trading_setup", "success": False},
        )

    # Funding en vivo para perps cuando el modelo no lo declaró: se lee del
    # feed del contrato (el payload ya incluye fundingRate del ticker).
    funding_source = "caller" if funding_rate is not None else None
    if funding_rate is None and market == "crypto_perp" and fetch_fn is not None:
        try:
            feed_payload = fetch_fn(str(symbol).strip().upper(), timeframe, market, provider=provider)
            if isinstance(feed_payload, dict) and feed_payload.get("fundingRate") is not None:
                funding_rate = feed_payload.get("fundingRate")
                funding_source = "live_feed"
        except Exception as e_feed:
            logger.debug(f"[ToolsSetups] Funding en vivo no disponible: {e_feed}")

    try:
        preview_metrics = calculate_setup_metrics(
            direction=direction,
            entry_price=float(entry_price),
            stop_loss=float(stop_loss),
            take_profit=float(take_profit),
            risk_amount=float(risk_amount or 0.0),
            risk_percent=float(risk_percent or 0.0),
            provider=provider,
            market=market,
            funding_rate=(float(funding_rate) if funding_rate is not None else None),
            expected_hold_hours=(float(expected_hold_hours) if expected_hold_hours is not None else None),
        )
        policy_ok, policy_err, policy_warnings = validate_setup_against_user_policy(
            owner_id=owner_id,
            rr_ratio=preview_metrics["rr_ratio"],
            conditions=conditions,
        )
        if not policy_ok:
            return (
                {"success": False, "error": policy_err, "policy_violation": True},
                {"tool": "create_trading_setup", "success": False, "error": policy_err},
            )

        setup = create_trading_setup(
            owner_id=owner_id,
            symbol=str(symbol).strip().upper(),
            direction=direction,
            entry_price=float(entry_price),
            stop_loss=float(stop_loss),
            take_profit=float(take_profit),
            market=market,
            provider=provider,
            timeframe=timeframe,
            risk_amount=float(risk_amount or 0.0),
            risk_percent=float(risk_percent or 0.0),
            conditions=conditions,
            notes=notes,
            auto_evaluate=True,
            fetch_fn=fetch_fn,
            take_profit_2=(float(take_profit_2) if take_profit_2 is not None else None),
            management_rules=(management if isinstance(management, dict) else None),
            funding_rate=(float(funding_rate) if funding_rate is not None else None),
            expected_hold_hours=(float(expected_hold_hours) if expected_hold_hours is not None else None),
        )

        metrics = (setup or {}).get("metrics") or {}
        meta = {
            "tool": "create_trading_setup",
            "setup_id": setup.get("id"),
            "symbol": setup.get("symbol"),
            "market": setup.get("market"),
            "provider": setup.get("provider"),
            "timeframe": setup.get("timeframe"),
            "direction": setup.get("direction"),
            "status": setup.get("status"),
            "net_rr_ratio": metrics.get("net_rr_ratio"),
            "position_size_units": metrics.get("position_size_units"),
            "success": True,
        }

        result = {
            "success": True,
            "message": (
                f"Setup {setup.get('direction')} creado para {setup.get('symbol')} "
                f"({setup.get('market')}/{setup.get('provider')} {setup.get('timeframe')}) "
                f"en {setup.get('entry_price')}."
            ),
            "setup": setup,
        }
        if funding_source:
            result["funding_source"] = (
                "funding_rate declarado por el caller" if funding_source == "caller"
                else "funding_rate leído del feed vivo del contrato (tasa cruda; el intervalo de funding NO lo reporta el endpoint: divulgar)"
            )
        if policy_warnings:
            result["policy_warnings"] = policy_warnings
        return result, meta
    except Exception as exc:
        logger.warning(f"[ToolsSetups] Error al crear setup: {exc}")
        return (
            {"success": False, "error": str(exc)},
            {"tool": "create_trading_setup", "success": False, "error": str(exc)},
        )


def handle_list_trading_setups(
    args: Dict[str, Any], owner_id: Any
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Ejecuta la tool list_trading_setups invocada por el modelo."""
    status = args.get("status")
    symbol = args.get("symbol")

    try:
        setups = get_user_setups(owner_id=owner_id, status=status, symbol=symbol)
        meta = {
            "tool": "list_trading_setups",
            "found_count": len(setups),
            "status_filter": status,
        }
        return {"success": True, "count": len(setups), "setups": setups}, meta
    except Exception as exc:
        logger.warning(f"[ToolsSetups] Error listando setups: {exc}")
        return (
            {"success": False, "error": str(exc)},
            {"tool": "list_trading_setups", "success": False, "error": str(exc)},
        )


def handle_update_trading_setup(
    args: Dict[str, Any], owner_id: Any, fetch_fn=None
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Ejecuta la tool update_trading_setup invocada por el modelo."""
    setup_id = args.get("setup_id")
    if not setup_id:
        return (
            {"success": False, "error": "setup_id es obligatorio."},
            {"tool": "update_trading_setup", "success": False},
        )

    updates = {k: v for k, v in args.items() if k != "setup_id" and v is not None}

    try:
        updated = modify_trading_setup(
            setup_id=setup_id,
            owner_id=owner_id,
            updates=updates,
            fetch_fn=fetch_fn,
        )
        if not updated:
            return (
                {"success": False, "error": "Setup no encontrado o no pertenece al usuario."},
                {"tool": "update_trading_setup", "success": False},
            )

        meta = {
            "tool": "update_trading_setup",
            "setup_id": setup_id,
            "success": True,
        }
        return {
            "success": True,
            "message": f"Setup {setup_id} actualizado exitosamente.",
            "setup": updated,
        }, meta
    except Exception as exc:
        logger.warning(f"[ToolsSetups] Error actualizando setup {setup_id}: {exc}")
        return (
            {"success": False, "error": str(exc)},
            {"tool": "update_trading_setup", "success": False, "error": str(exc)},
        )


def handle_delete_trading_setup(
    args: Dict[str, Any], owner_id: Any
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Ejecuta la tool delete_trading_setup invocada por el modelo."""
    setup_id = args.get("setup_id")
    if not setup_id:
        return (
            {"success": False, "error": "setup_id es obligatorio."},
            {"tool": "delete_trading_setup", "success": False},
        )

    try:
        deleted = remove_trading_setup(setup_id=setup_id, owner_id=owner_id)
        if not deleted:
            return (
                {"success": False, "error": "Setup no encontrado."},
                {"tool": "delete_trading_setup", "success": False},
            )

        meta = {
            "tool": "delete_trading_setup",
            "setup_id": setup_id,
            "deleted": True,
        }
        return {"success": True, "message": f"Setup {setup_id} eliminado."}, meta
    except Exception as exc:
        logger.warning(f"[ToolsSetups] Error eliminando setup {setup_id}: {exc}")
        return (
            {"success": False, "error": str(exc)},
            {"tool": "delete_trading_setup", "success": False, "error": str(exc)},
        )


def handle_audit_past_performance(
    args: Dict[str, Any], owner_id: Any
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Ejecuta la tool audit_past_performance invocada por el modelo (Self-Learning Loop)."""
    lookback_days = args.get("lookback_days")
    symbol = args.get("symbol")

    try:
        summary = get_performance_summary(
            owner_id=owner_id,
            lookback_days=int(lookback_days) if lookback_days is not None else None,
            symbol=str(symbol).strip().upper() if symbol else None,
        )
        meta = {
            "tool": "audit_past_performance",
            "total_setups": summary.get("total_setups", 0),
            "win_rate": summary.get("win_rate_percent", 0.0),
            "profit_factor": summary.get("profit_factor", 0.0),
            "recommendation_mode": summary.get("recommendation_mode", "STANDARD"),
        }
        return {
            "success": True,
            "performance_summary": summary,
        }, meta
    except Exception as exc:
        logger.warning(f"[ToolsSetups] Error auditando performance: {exc}")
        return (
            {"success": False, "error": str(exc)},
            {"tool": "audit_past_performance", "success": False, "error": str(exc)},
        )

