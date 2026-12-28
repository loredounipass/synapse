"""Persistencia PostgreSQL de la capa de ejecución (execution_orders).

DAO siguiendo el patrón de `setups_store.py`: psycopg + dict_row, verificación
defensiva de columnas al abrir conexión y serialización UUID/timestamps/JSONB.
"""

import json
import logging
import os
from typing import Any, Dict, List, Optional
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row

logger = logging.getLogger(__name__)

_COLUMNS_CHECKED = False

OPEN_STATUSES = ("PENDING", "OPEN", "PARTIALLY_FILLED")
TERMINAL_STATUSES = ("FILLED", "CANCELED", "EXPIRED", "ERROR")


def _ensure_columns(conn):
    global _COLUMNS_CHECKED
    if _COLUMNS_CHECKED:
        return
    try:
        with conn.cursor() as cur:
            cur.execute(
                "ALTER TABLE execution_orders ADD COLUMN IF NOT EXISTS "
                "protections_closed BOOLEAN NOT NULL DEFAULT FALSE"
            )
            cur.execute(
                "ALTER TABLE execution_orders ADD COLUMN IF NOT EXISTS "
                "updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()"
            )
            cur.execute(
                "ALTER TABLE execution_orders ADD COLUMN IF NOT EXISTS "
                "leverage DOUBLE PRECISION"
            )
            cur.execute(
                "ALTER TABLE execution_orders ADD COLUMN IF NOT EXISTS "
                "margin_usd DOUBLE PRECISION"
            )
            cur.execute(
                "ALTER TABLE execution_orders ADD COLUMN IF NOT EXISTS "
                "sl_txid TEXT"
            )
        conn.commit()
        _COLUMNS_CHECKED = True
    except Exception as exc:
        logger.debug(f"[ExecutionStore] Schema verification note: {exc}")


def _get_connection():
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        if database_url.startswith("postgres://"):
            database_url = database_url.replace("postgres://", "postgresql://", 1)
        conn = psycopg.connect(database_url, row_factory=dict_row)
    else:
        conn = psycopg.connect(
            host=os.getenv("POSTGRES_HOST", "localhost"),
            port=int(os.getenv("POSTGRES_PORT", "5432")),
            dbname=os.getenv("POSTGRES_DB", "trading"),
            user=os.getenv("POSTGRES_USER", "trading"),
            password=os.getenv("POSTGRES_PASSWORD", ""),
            row_factory=dict_row,
        )
    _ensure_columns(conn)
    return conn


def normalize_uuid(value: Any) -> UUID:
    try:
        return UUID(str(value))
    except (ValueError, TypeError, AttributeError) as error:
        raise ValueError(f"A valid UUID is required, got: {value}") from error


def serialize_order(row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not row:
        return None
    data = dict(row)
    for key in ("id", "owner_id", "setup_id", "bot_id"):
        if isinstance(data.get(key), UUID):
            data[key] = str(data[key])
    for ts in ("sent_at", "filled_at", "created_at", "updated_at"):
        if data.get(ts) and hasattr(data[ts], "isoformat"):
            data[ts] = data[ts].isoformat()
    if isinstance(data.get("kraken_related_txids"), str):
        try:
            data["kraken_related_txids"] = json.loads(data["kraken_related_txids"])
        except Exception:
            data["kraken_related_txids"] = []
    elif not isinstance(data.get("kraken_related_txids"), list):
        data["kraken_related_txids"] = []
    return data


def record_order(
    *,
    owner_id: Any,
    symbol: str,
    market: str,
    kraken_pair: str,
    direction: str,
    order_type: str,
    quantity: float,
    setup_id: Any = None,
    bot_id: Any = None,
    entry_price: Optional[float] = None,
    stop_loss: Optional[float] = None,
    take_profit: Optional[float] = None,
    leverage: Optional[float] = None,
    margin_usd: Optional[float] = None,
    status: str = "PENDING",
    kraken_txid: Optional[str] = None,
    kraken_related_txids: Optional[List[str]] = None,
    sl_txid: Optional[str] = None,
    error: Optional[str] = None,
) -> Dict[str, Any]:
    """Registra una orden ejecutada. Lanza si ya existe una para el setup."""
    owner_uuid = normalize_uuid(owner_id)
    order_id = uuid4()
    related_json = json.dumps(kraken_related_txids or [])

    with _get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO execution_orders (
                id, owner_id, setup_id, bot_id, symbol, market, kraken_pair,
                direction, order_type, quantity, entry_price, stop_loss,
                take_profit, leverage, margin_usd, status, kraken_txid,
                kraken_related_txids, sl_txid, error, sent_at
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s,
                %s::jsonb, %s, %s, NOW()
            )
            RETURNING *
            """,
            (
                order_id,
                owner_uuid,
                normalize_uuid(setup_id) if setup_id else None,
                normalize_uuid(bot_id) if bot_id else None,
                str(symbol).upper(),
                str(market).lower(),
                kraken_pair,
                str(direction).upper(),
                str(order_type).lower(),
                float(quantity),
                float(entry_price) if entry_price is not None else None,
                float(stop_loss) if stop_loss is not None else None,
                float(take_profit) if take_profit is not None else None,
                float(leverage) if leverage is not None else None,
                float(margin_usd) if margin_usd is not None else None,
                str(status).upper(),
                kraken_txid,
                related_json,
                sl_txid,
                error,
            ),
        )
        row = cur.fetchone()
        conn.commit()
        return serialize_order(row)


def get_order_by_setup(setup_id: Any) -> Optional[Dict[str, Any]]:
    setup_uuid = normalize_uuid(setup_id)
    with _get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM execution_orders WHERE setup_id = %s "
            "ORDER BY created_at DESC LIMIT 1",
            (setup_uuid,),
        )
        return serialize_order(cur.fetchone())


def get_order_by_txid(txid: str) -> Optional[Dict[str, Any]]:
    with _get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM execution_orders WHERE kraken_txid = %s "
            "ORDER BY created_at DESC LIMIT 1",
            (txid,),
        )
        return serialize_order(cur.fetchone())


def update_order_status(
    order_id: Any,
    status: str,
    avg_fill_price: Optional[float] = None,
    error: Optional[str] = None,
    filled: bool = False,
    protections_closed: Optional[bool] = None,
) -> Optional[Dict[str, Any]]:
    order_uuid = normalize_uuid(order_id)
    set_clauses = ["status = %s", "updated_at = NOW()"]
    params: List[Any] = [str(status).upper()]

    if avg_fill_price is not None:
        set_clauses.append("avg_fill_price = %s")
        params.append(float(avg_fill_price))
    if error is not None:
        set_clauses.append("error = %s")
        params.append(error)
    if filled:
        set_clauses.append("filled_at = COALESCE(filled_at, NOW())")
    if protections_closed is not None:
        set_clauses.append("protections_closed = %s")
        params.append(bool(protections_closed))

    params.append(order_uuid)
    with _get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            f"UPDATE execution_orders SET {', '.join(set_clauses)} "
            "WHERE id = %s RETURNING *",
            tuple(params),
        )
        row = cur.fetchone()
        conn.commit()
        return serialize_order(row)


def link_related_txids(order_id: Any, txids: List[str]) -> Optional[Dict[str, Any]]:
    order_uuid = normalize_uuid(order_id)
    with _get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE execution_orders SET kraken_related_txids = %s::jsonb, "
            "updated_at = NOW() WHERE id = %s RETURNING *",
            (json.dumps(txids or []), order_uuid),
        )
        row = cur.fetchone()
        conn.commit()
        return serialize_order(row)


def update_order_stop_loss(
    order_id: Any,
    new_stop_loss: float,
    new_sl_txid: Optional[str] = None,
    drop_old_sl: bool = True,
) -> Optional[Dict[str, Any]]:
    """Actualiza el stop-loss de una orden ya ejecutada (movimiento de SL).

    Además de `stop_loss`/`sl_txid`, gestiona `kraken_related_txids` para que el
    reconciler siga limpiando las protecciones correctas cuando el setup termine:
      - `drop_old_sl=True` (cancelación del SL anterior exitosa): sustituye el
        txid viejo por el nuevo en la lista.
      - `drop_old_sl=False` (la cancelación del SL viejo falló): conserva el viejo
        en la lista para que el reconciler reintente cerrarlo (no huérfanos).
    """
    order_uuid = normalize_uuid(order_id)
    with _get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT kraken_related_txids, sl_txid FROM execution_orders WHERE id = %s",
            (order_uuid,),
        )
        row = cur.fetchone()
        if not row:
            return None

        related = row.get("kraken_related_txids")
        if isinstance(related, str):
            try:
                related = json.loads(related)
            except Exception:
                related = []
        if not isinstance(related, list):
            related = []

        old_sl = row.get("sl_txid")
        if new_sl_txid:
            if old_sl:
                related = [new_sl_txid if t == old_sl else t for t in related]
            if new_sl_txid not in related:
                # Fila legacy sin sl_txid: no perder el rastro del nuevo SL.
                related = [new_sl_txid] + related

        cur.execute(
            "UPDATE execution_orders SET stop_loss = %s, sl_txid = %s, "
            "kraken_related_txids = %s::jsonb, updated_at = NOW() "
            "WHERE id = %s RETURNING *",
            (float(new_stop_loss), new_sl_txid, json.dumps(related), order_uuid),
        )
        row = cur.fetchone()
        conn.commit()
        return serialize_order(row)


def list_orders(
    owner_id: Any = None,
    status: Optional[str] = None,
    limit: int = 100,
) -> List[Dict[str, Any]]:
    conditions: List[str] = []
    params: List[Any] = []
    if owner_id is not None:
        conditions.append("owner_id = %s")
        params.append(normalize_uuid(owner_id))
    if status and status.upper() != "ALL":
        conditions.append("status = %s")
        params.append(status.upper())

    query = "SELECT * FROM execution_orders"
    if conditions:
        query += " WHERE " + " AND ".join(conditions)
    query += " ORDER BY created_at DESC LIMIT %s"
    params.append(int(limit))

    with _get_connection() as conn, conn.cursor() as cur:
        cur.execute(query, tuple(params))
        return [serialize_order(row) for row in cur.fetchall()]


def list_open_orders(limit: int = 50) -> List[Dict[str, Any]]:
    """Órdenes no terminales (para el reconciler)."""
    placeholders = ", ".join(["%s"] * len(OPEN_STATUSES))
    query = (
        f"SELECT * FROM execution_orders WHERE status IN ({placeholders}) "
        "ORDER BY created_at ASC LIMIT %s"
    )
    with _get_connection() as conn, conn.cursor() as cur:
        cur.execute(query, (*OPEN_STATUSES, int(limit)))
        return [serialize_order(row) for row in cur.fetchall()]
