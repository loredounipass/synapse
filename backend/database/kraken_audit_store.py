"""Auditoría best-effort de llamadas a la API privada de Kraken.

Cada tool MCP y cada ruta REST que toca la cuenta Kraken registra aquí su
invocación (quién, qué endpoint, éxito/error). Nunca debe romper el flujo
principal: todos los helpers lanzan y se capturan en el caller.
"""

import logging
import os
from typing import Any, Dict, List, Optional

import psycopg
from psycopg.rows import dict_row

logger = logging.getLogger(__name__)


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


def _normalize_uuid(value: Any):
    if value is None:
        return None
    try:
        from uuid import UUID
        return UUID(str(value))
    except (ValueError, TypeError):
        return None


def log_kraken_call(
    *,
    owner_id: Any = None,
    tool: str,
    endpoint: str,
    symbol: Optional[str] = None,
    success: bool = True,
    error: Optional[str] = None,
) -> None:
    """Registra una llamada (best-effort: nunca lanza hacia el caller crítico)."""
    try:
        with _get_connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO kraken_audit_log (owner_id, tool, endpoint, symbol, success, error)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    _normalize_uuid(owner_id),
                    str(tool),
                    str(endpoint),
                    str(symbol).upper() if symbol else None,
                    bool(success),
                    str(error)[:500] if error else None,
                ),
            )
            conn.commit()
    except Exception as exc:
        logger.debug(f"[KrakenAudit] No se pudo registrar llamada {tool}/{endpoint}: {exc}")


def list_recent_calls(
    owner_id: Any = None, limit: int = 50
) -> List[Dict[str, Any]]:
    query = "SELECT * FROM kraken_audit_log"
    params: List[Any] = []
    if owner_id is not None:
        uuid = _normalize_uuid(owner_id)
        if uuid is not None:
            query += " WHERE owner_id = %s"
            params.append(uuid)
    query += " ORDER BY created_at DESC LIMIT %s"
    params.append(int(limit))

    with _get_connection() as conn, conn.cursor() as cur:
        cur.execute(query, tuple(params))
        rows = cur.fetchall()

    result = []
    for row in rows:
        data = dict(row)
        if data.get("owner_id"):
            data["owner_id"] = str(data["owner_id"])
        if data.get("id") is not None:
            data["id"] = int(data["id"])
        if data.get("created_at") and hasattr(data["created_at"], "isoformat"):
            data["created_at"] = data["created_at"].isoformat()
        result.append(data)
    return result
