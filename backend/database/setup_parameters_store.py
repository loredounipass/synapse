"""Persistencia en PostgreSQL para parámetros de Trading Setup por usuario."""

import json
import logging
from typing import Any, Dict, Optional
from uuid import UUID

from database.chat_store import get_connection, normalize_owner_id
from services.setups.parameters_catalog import (
    SCHEMA_VERSION,
    get_default_setup_parameters,
    validate_and_normalize_parameters,
)

logger = logging.getLogger(__name__)

_table_checked = False


def _ensure_table(connection) -> None:
    global _table_checked
    if _table_checked:
        return
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS user_setup_parameters (
                    owner_id UUID PRIMARY KEY,
                    preset_name TEXT NOT NULL DEFAULT 'Estándar Institucional',
                    schema_version INTEGER NOT NULL DEFAULT 1,
                    global_rules JSONB NOT NULL DEFAULT '{}'::jsonb,
                    indicators_config JSONB NOT NULL DEFAULT '{}'::jsonb,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS user_setup_parameters_updated_idx
                    ON user_setup_parameters (updated_at DESC)
                """
            )
        connection.commit()
        _table_checked = True
    except Exception as exc:
        logger.debug("[SetupParamsStore] No se pudo verificar tabla user_setup_parameters: %s", exc)


def _serialize_row(row: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not row:
        defaults = get_default_setup_parameters()
        return {
            **defaults,
            "user_configured": False,
            "created_at": None,
            "updated_at": None,
        }

    raw_global = row.get("global_rules")
    if isinstance(raw_global, str):
        try:
            raw_global = json.loads(raw_global)
        except Exception:
            raw_global = {}

    raw_inds = row.get("indicators_config")
    if isinstance(raw_inds, str):
        try:
            raw_inds = json.loads(raw_inds)
        except Exception:
            raw_inds = {}

    preset_name, global_rules, indicators_config = validate_and_normalize_parameters(
        {
            "preset_name": row.get("preset_name"),
            "global_rules": raw_global,
            "indicators_config": raw_inds,
        }
    )

    owner_val = row.get("owner_id")
    if isinstance(owner_val, UUID):
        owner_val = str(owner_val)

    created_at = row.get("created_at")
    updated_at = row.get("updated_at")
    return {
        "owner_id": owner_val,
        "preset_name": preset_name,
        "schema_version": int(row.get("schema_version") or SCHEMA_VERSION),
        "global_rules": global_rules,
        "indicators_config": indicators_config,
        "user_configured": True,
        "created_at": created_at.isoformat() if hasattr(created_at, "isoformat") else created_at,
        "updated_at": updated_at.isoformat() if hasattr(updated_at, "isoformat") else updated_at,
    }


def get_setup_parameters(owner_id: Any) -> Dict[str, Any]:
    """Obtiene los parámetros guardados del usuario o los crea con defaults si no existen."""
    norm_owner = normalize_owner_id(owner_id)
    defaults = get_default_setup_parameters()

    with get_connection() as connection:
        _ensure_table(connection)
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO user_setup_parameters (
                    owner_id, preset_name, schema_version, global_rules, indicators_config
                )
                VALUES (%s, %s, %s, %s::jsonb, %s::jsonb)
                ON CONFLICT (owner_id) DO NOTHING
                """,
                (
                    norm_owner,
                    defaults["preset_name"],
                    SCHEMA_VERSION,
                    json.dumps(defaults["global_rules"]),
                    json.dumps(defaults["indicators_config"]),
                ),
            )
            cursor.execute(
                """
                SELECT owner_id, preset_name, schema_version, global_rules,
                       indicators_config, created_at, updated_at
                FROM user_setup_parameters
                WHERE owner_id = %s
                """,
                (norm_owner,),
            )
            row = cursor.fetchone()
        connection.commit()
        return _serialize_row(row)


def save_setup_parameters(owner_id: Any, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Actualiza (merge parcial o reemplazo) y persiste parámetros de setup del usuario."""
    norm_owner = normalize_owner_id(owner_id)
    current = get_setup_parameters(norm_owner)
    preset_name, global_rules, indicators_config = validate_and_normalize_parameters(
        payload, base_payload=current
    )

    with get_connection() as connection:
        _ensure_table(connection)
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO user_setup_parameters (
                    owner_id, preset_name, schema_version, global_rules, indicators_config
                )
                VALUES (%s, %s, %s, %s::jsonb, %s::jsonb)
                ON CONFLICT (owner_id) DO UPDATE SET
                    preset_name = EXCLUDED.preset_name,
                    schema_version = EXCLUDED.schema_version,
                    global_rules = EXCLUDED.global_rules,
                    indicators_config = EXCLUDED.indicators_config,
                    updated_at = NOW()
                RETURNING owner_id, preset_name, schema_version, global_rules,
                          indicators_config, created_at, updated_at
                """,
                (
                    norm_owner,
                    preset_name,
                    SCHEMA_VERSION,
                    json.dumps(global_rules),
                    json.dumps(indicators_config),
                ),
            )
            row = cursor.fetchone()
        connection.commit()
        return _serialize_row(row)


def reset_setup_parameters(owner_id: Any) -> Dict[str, Any]:
    """Restaura los parámetros del usuario a los valores por defecto del catálogo."""
    norm_owner = normalize_owner_id(owner_id)
    defaults = get_default_setup_parameters()
    return save_setup_parameters(norm_owner, defaults)
