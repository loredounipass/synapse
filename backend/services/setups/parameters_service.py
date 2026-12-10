"""Servicio de negocio para parámetros de Trading Setup configurables por usuario.

Provee:
- Lectura/actualización/reset del perfil completo del usuario con catálogo UI.
- Generación de política activa (`build_active_setup_policy`) separando estrictamente
  indicadores habilitados (`enabled=True`) de indicadores ignorados (`enabled=False`).
- Validación de setups contra el perfil del usuario cuando `enforce_strict_validation`
  está activado.
"""

import logging
from typing import Any, Dict, List, Optional, Tuple

from database import setup_parameters_store
from services.setups.parameters_catalog import (
    FEED_KEY_TO_INDICATOR_ID,
    INDICATORS_BY_ID,
    INDICATORS_CATALOG,
    get_catalog_metadata,
    get_default_setup_parameters,
)

logger = logging.getLogger(__name__)


def _enrich_profile(stored: Dict[str, Any]) -> Dict[str, Any]:
    indicators_cfg = stored.get("indicators_config") or {}
    active_ids = [
        ind["id"]
        for ind in INDICATORS_CATALOG
        if indicators_cfg.get(ind["id"], {}).get("enabled", False)
    ]
    return {
        "preset_name": stored.get("preset_name"),
        "schema_version": stored.get("schema_version", 1),
        "global_rules": stored.get("global_rules") or {},
        "indicators_config": indicators_cfg,
        "active_indicator_ids": active_ids,
        "active_count": len(active_ids),
        "total_count": len(INDICATORS_CATALOG),
        "user_configured": bool(stored.get("user_configured", False)),
        "updated_at": stored.get("updated_at"),
        "catalog": get_catalog_metadata(),
    }


def get_user_parameters_profile(owner_id: Any) -> Dict[str, Any]:
    """Obtiene el perfil de parámetros del usuario junto con el catálogo de metadatos."""
    if not owner_id:
        defaults = get_default_setup_parameters()
        defaults["user_configured"] = False
        return _enrich_profile(defaults)
    stored = setup_parameters_store.get_setup_parameters(owner_id)
    return _enrich_profile(stored)


def get_user_parameters_profile_safe(owner_id: Any) -> Dict[str, Any]:
    """Versión resiliente para prompts/chat: si Postgres no está disponible, usa defaults."""
    try:
        return get_user_parameters_profile(owner_id)
    except Exception as exc:
        logger.warning("[SetupParamsService] Fallback a defaults por error en BD: %s", exc)
        defaults = get_default_setup_parameters()
        defaults["user_configured"] = False
        return _enrich_profile(defaults)


def get_sandbox_setup_parameters(owner_id: Any) -> Dict[str, Any]:
    """Returns the compact persisted setup profile injected into Python sandboxes."""
    if not owner_id:
        return {}
    profile = get_user_parameters_profile_safe(owner_id)
    return {
        key: profile.get(key)
        for key in (
            "preset_name",
            "global_rules",
            "indicators_config",
            "active_indicator_ids",
            "user_configured",
        )
    }


def update_user_parameters_profile(owner_id: Any, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Valida y guarda cambios en el perfil de parámetros de setup del usuario."""
    saved = setup_parameters_store.save_setup_parameters(owner_id, payload)
    return _enrich_profile(saved)


def reset_user_parameters_profile(owner_id: Any) -> Dict[str, Any]:
    """Restaura los parámetros del usuario a valores predeterminados."""
    reset = setup_parameters_store.reset_setup_parameters(owner_id)
    return _enrich_profile(reset)


def build_active_setup_policy(owner_id: Any = None, profile: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Construye la política cuantitativa activa para el LLM, MCP y Enjambre.

    Garantiza que todo indicador con `enabled=False` quede excluido de
    `active_indicators` y listado en `disabled_indicators` para que el agente
    no lo tome en cuenta al construir un setup.
    """
    prof = profile if isinstance(profile, dict) else get_user_parameters_profile_safe(owner_id)
    global_rules = prof.get("global_rules") or {}
    inds_cfg = prof.get("indicators_config") or {}

    active_indicators: List[Dict[str, Any]] = []
    disabled_indicators: List[Dict[str, Any]] = []

    for meta in INDICATORS_CATALOG:
        ind_id = meta["id"]
        cfg = inds_cfg.get(ind_id) or {}
        if cfg.get("enabled", False):
            params = {k: v for k, v in cfg.items() if k != "enabled"}
            active_indicators.append({
                "id": ind_id,
                "name": meta["name"],
                "category": meta["category"],
                "feed_keys": list(meta["feed_keys"]),
                "parameters": params,
            })
        else:
            disabled_indicators.append({
                "id": ind_id,
                "name": meta["name"],
                "feed_keys": list(meta["feed_keys"]),
            })

    return {
        "preset_name": prof.get("preset_name", "Estándar Institucional"),
        "user_configured": bool(prof.get("user_configured", False)),
        "global_rules": global_rules,
        "active_count": len(active_indicators),
        "total_count": len(INDICATORS_CATALOG),
        "active_indicators": active_indicators,
        "disabled_indicators": disabled_indicators,
    }


def validate_setup_against_user_policy(
    *,
    owner_id: Any,
    rr_ratio: float,
    conditions: Optional[List[Dict[str, Any]]] = None,
    policy: Optional[Dict[str, Any]] = None,
) -> Tuple[bool, Optional[str], List[str]]:
    """Valida si un setup respeta los parámetros del usuario.

    Retorna `(is_valid, blocking_error, warnings)`:
    - Cuando `enforce_strict_validation` es False (default flexible), nunca
      bloquea (`is_valid=True`), pero devuelve advertencias informativas.
    - Cuando `enforce_strict_validation` es True, bloquea si `rr_ratio` es
      menor que `min_rr_ratio` o si usa condiciones de indicadores desactivados.
    """
    if policy is None:
        if not owner_id:
            return True, None, []
        policy = build_active_setup_policy(owner_id)

    rules = policy.get("global_rules") or {}
    strict = bool(rules.get("enforce_strict_validation", False))
    min_rr = float(rules.get("min_rr_ratio", 2.0))
    warnings: List[str] = []
    errors: List[str] = []

    if rr_ratio < min_rr:
        msg = f"El R:R calculado ({rr_ratio:.2f}) es inferior al mínimo configurado por el usuario ({min_rr:.2f})."
        if strict:
            errors.append(msg)
        else:
            warnings.append(msg)

    disabled_ids = {item["id"] for item in policy.get("disabled_indicators", [])}
    if conditions and disabled_ids:
        for cond in conditions:
            if not isinstance(cond, dict):
                continue
            ind_key = str(cond.get("indicator") or "").strip().lower()
            mapped_id = FEED_KEY_TO_INDICATOR_ID.get(ind_key)
            if mapped_id and mapped_id in disabled_ids:
                ind_name = INDICATORS_BY_ID.get(mapped_id, {}).get("name", mapped_id)
                cmsg = (
                    f"La condición '{cond.get('indicator')}' pertenece a '{ind_name}', "
                    "que está DESACTIVADO en los parámetros del usuario."
                )
                if strict:
                    errors.append(cmsg)
                else:
                    warnings.append(cmsg)

    if errors:
        return False, " ".join(errors), warnings
    return True, None, warnings
