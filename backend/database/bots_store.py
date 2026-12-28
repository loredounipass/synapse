"""Persistencia del registro de bots de ejecución automática (execution_bots).

Un "bot" es una automatización interna: cada setup creado con
`execution_enabled=true` genera un bot gestionado por el Sentinel 24/7.
(Kraken no expone API pública de bots; este registro es la fuente de verdad
de Synapse y lo que consume la pestaña Bots del Portafolio y la tool MCP.)
"""

import json
import logging
import os
from typing import Any, Dict, List, Optional
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row

logger = logging.getLogger(__name__)

BOT_STATUSES = ("ACTIVE", "PAUSED", "STOPPED", "ERROR")


def _get_connection():
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        if database_url.startswith("postgres://"):
            database_url = database_url.replace("postgres://", "postgresql://", 1)
        return psycopg.connect(database_url, row_factory=dict_row)
    return psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "trading"),
        user=os.getenv("POSTGRES_USER", "trading"),
        password=os.getenv("POSTGRES_PASSWORD", ""),
        row_factory=dict_row,
    )


def normalize_uuid(value: Any) -> UUID:
    try:
        return UUID(str(value))
    except (ValueError, TypeError, AttributeError) as error:
        raise ValueError(f"A valid UUID is required, got: {value}") from error


def serialize_bot(row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not row:
        return None
    data = dict(row)
    for key in ("id", "owner_id", "setup_id"):
        if isinstance(data.get(key), UUID):
            data[key] = str(data[key])
    for ts in ("created_at", "updated_at"):
        if data.get(ts) and hasattr(data[ts], "isoformat"):
            data[ts] = data[ts].isoformat()
    if isinstance(data.get("config"), str):
        try:
            data["config"] = json.loads(data["config"])
        except Exception:
            data["config"] = {}
    elif not isinstance(data.get("config"), dict):
        data["config"] = {}
    return data


def create_bot(
    *,
    owner_id: Any,
    name: str,
    symbol: str,
    market: str,
    setup_id: Any = None,
    strategy: str = "setup_auto_execution",
    config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    owner_uuid = normalize_uuid(owner_id)
    bot_id = uuid4()
    config_json = json.dumps(config or {})

    with _get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO execution_bots (
                id, owner_id, setup_id, name, symbol, market, strategy,
                status, config
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, 'ACTIVE', %s::jsonb)
            RETURNING *
            """,
            (
                bot_id,
                owner_uuid,
                normalize_uuid(setup_id) if setup_id else None,
                name,
                str(symbol).upper(),
                str(market).lower(),
                strategy,
                config_json,
            ),
        )
        row = cur.fetchone()
        conn.commit()
        return serialize_bot(row)


def get_bot_by_setup(setup_id: Any) -> Optional[Dict[str, Any]]:
    setup_uuid = normalize_uuid(setup_id)
    with _get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM execution_bots WHERE setup_id = %s "
            "ORDER BY created_at DESC LIMIT 1",
            (setup_uuid,),
        )
        return serialize_bot(cur.fetchone())


def list_bots(
    owner_id: Any, status: Optional[str] = None
) -> List[Dict[str, Any]]:
    query = "SELECT * FROM execution_bots WHERE owner_id = %s"
    params: List[Any] = [normalize_uuid(owner_id)]
    if status and status.upper() != "ALL":
        query += " AND status = %s"
        params.append(status.upper())
    query += " ORDER BY created_at DESC"

    with _get_connection() as conn, conn.cursor() as cur:
        cur.execute(query, tuple(params))
        return [serialize_bot(row) for row in cur.fetchall()]


def update_bot_status(
    bot_id: Any, owner_id: Any, status: str
) -> Optional[Dict[str, Any]]:
    status_upper = str(status).upper()
    if status_upper not in BOT_STATUSES:
        raise ValueError(f"Status de bot inválido: {status}")
    with _get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE execution_bots SET status = %s, updated_at = NOW() "
            "WHERE id = %s AND owner_id = %s RETURNING *",
            (
                status_upper,
                normalize_uuid(bot_id),
                normalize_uuid(owner_id),
            ),
        )
        row = cur.fetchone()
        conn.commit()
        return serialize_bot(row)


def update_bot_status_by_setup(
    setup_id: Any, status: str
) -> Optional[Dict[str, Any]]:
    """Usado por el reconciler al cerrar/invalidar un setup enlazado."""
    status_upper = str(status).upper()
    if status_upper not in BOT_STATUSES:
        raise ValueError(f"Status de bot inválido: {status}")
    with _get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE execution_bots SET status = %s, updated_at = NOW() "
            "WHERE setup_id = %s RETURNING *",
            (status_upper, normalize_uuid(setup_id)),
        )
        row = cur.fetchone()
        conn.commit()
        return serialize_bot(row)
