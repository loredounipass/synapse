"""Persistencia en PostgreSQL para Trading Setups."""

import json
import logging
import os
from typing import Any, Dict, List, Optional
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row

logger = logging.getLogger(__name__)


_columns_checked = False


def _ensure_setup_columns(conn):
    global _columns_checked
    if _columns_checked:
        return
    try:
        with conn.cursor() as cur:
            cur.execute("ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS outcome TEXT NOT NULL DEFAULT 'PENDING'")
            cur.execute("ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS actual_exit_price DOUBLE PRECISION")
            cur.execute("ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS realized_rr DOUBLE PRECISION")
            cur.execute("ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS pnl_percent DOUBLE PRECISION")
            cur.execute("ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS closed_at TIMESTAMPTZ")
            cur.execute("ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS post_mortem JSONB NOT NULL DEFAULT '{}'::jsonb")
            cur.execute("ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS take_profit_2 DOUBLE PRECISION")
            cur.execute("ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS management_rules JSONB NOT NULL DEFAULT '{}'::jsonb")
            cur.execute("ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS management_state JSONB NOT NULL DEFAULT '{}'::jsonb")
            cur.execute("ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS order_type TEXT NOT NULL DEFAULT 'limit'")
            cur.execute("ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS quantity DOUBLE PRECISION")
            cur.execute("ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS execution_enabled BOOLEAN NOT NULL DEFAULT FALSE")
            cur.execute("ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS execution_state JSONB NOT NULL DEFAULT '{}'::jsonb")
            cur.execute("ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS leverage DOUBLE PRECISION")
            cur.execute("ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS margin_usd DOUBLE PRECISION")
        conn.commit()
        _columns_checked = True
    except Exception as exc:
        logger.debug(f"[SetupsStore] Schema verification note: {exc}")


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
    _ensure_setup_columns(conn)
    return conn


def normalize_uuid(value: Any) -> UUID:
    try:
        return UUID(str(value))
    except (ValueError, TypeError, AttributeError) as error:
        raise ValueError(f"A valid UUID is required, got: {value}") from error


def serialize_setup(row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not row:
        return None
    data = dict(row)
    if isinstance(data.get("id"), UUID):
        data["id"] = str(data["id"])
    if isinstance(data.get("owner_id"), UUID):
        data["owner_id"] = str(data["owner_id"])
    if data.get("created_at") and hasattr(data["created_at"], "isoformat"):
        data["created_at"] = data["created_at"].isoformat()
    if data.get("updated_at") and hasattr(data["updated_at"], "isoformat"):
        data["updated_at"] = data["updated_at"].isoformat()
    if data.get("closed_at") and hasattr(data["closed_at"], "isoformat"):
        data["closed_at"] = data["closed_at"].isoformat()

    # Asegurar que conditions, evaluation_details y post_mortem sean estructuras JSON válidas
    if isinstance(data.get("conditions"), str):
        try:
            data["conditions"] = json.loads(data["conditions"])
        except Exception:
            data["conditions"] = []
    elif not isinstance(data.get("conditions"), list):
        data["conditions"] = []

    if isinstance(data.get("evaluation_details"), str):
        try:
            data["evaluation_details"] = json.loads(data["evaluation_details"])
        except Exception:
            data["evaluation_details"] = {}
    elif not isinstance(data.get("evaluation_details"), dict):
        data["evaluation_details"] = {}

    if isinstance(data.get("post_mortem"), str):
        try:
            data["post_mortem"] = json.loads(data["post_mortem"])
        except Exception:
            data["post_mortem"] = {}
    elif not isinstance(data.get("post_mortem"), dict):
        data["post_mortem"] = {}

    for json_field in ("management_rules", "management_state", "execution_state"):
        if isinstance(data.get(json_field), str):
            try:
                data[json_field] = json.loads(data[json_field])
            except Exception:
                data[json_field] = {}
        elif not isinstance(data.get(json_field), dict):
            data[json_field] = {}

    return data


def create_setup(
    *,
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
    reward_amount: float = 0.0,
    rr_ratio: float = 0.0,
    conditions: Optional[List[Dict[str, Any]]] = None,
    notes: Optional[str] = None,
    take_profit_2: Optional[float] = None,
    management_rules: Optional[Dict[str, Any]] = None,
    order_type: str = "limit",
    quantity: Optional[float] = None,
    execution_enabled: bool = False,
    leverage: Optional[float] = None,
    margin_usd: Optional[float] = None,
) -> Dict[str, Any]:
    owner_uuid = normalize_uuid(owner_id)
    setup_id = uuid4()
    conditions_json = json.dumps(conditions or [])
    management_json = json.dumps(management_rules or {})
    direction_normalized = direction.upper()
    order_type_normalized = str(order_type or "limit").strip().lower()
    if order_type_normalized not in ("limit", "market"):
        order_type_normalized = "limit"

    with _get_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO trading_setups (
                id, owner_id, symbol, market, provider, timeframe, direction,
                entry_price, stop_loss, take_profit,
                risk_amount, risk_percent, reward_amount, rr_ratio,
                conditions, status, outcome, notes,
                take_profit_2, management_rules,
                order_type, quantity, execution_enabled,
                leverage, margin_usd
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s, %s,
                %s::jsonb, 'PENDING', 'PENDING', %s,
                %s, %s::jsonb,
                %s, %s, %s,
                %s, %s
            )
            RETURNING *
            """,
            (
                setup_id,
                owner_uuid,
                symbol.upper(),
                market.lower(),
                provider.lower(),
                timeframe,
                direction_normalized,
                float(entry_price),
                float(stop_loss),
                float(take_profit),
                float(risk_amount or 0.0),
                float(risk_percent or 0.0),
                float(reward_amount or 0.0),
                float(rr_ratio or 0.0),
                conditions_json,
                notes,
                float(take_profit_2) if take_profit_2 is not None else None,
                management_json,
                order_type_normalized,
                float(quantity) if quantity is not None else None,
                bool(execution_enabled),
                float(leverage) if leverage is not None else None,
                float(margin_usd) if margin_usd is not None else None,
            ),
        )
        row = cursor.fetchone()
        connection.commit()
        return serialize_setup(row)


def get_setups_by_owner(
    owner_id: Any,
    status: Optional[str] = None,
    symbol: Optional[str] = None,
) -> List[Dict[str, Any]]:
    owner_uuid = normalize_uuid(owner_id)
    query = "SELECT * FROM trading_setups WHERE owner_id = %s"
    params: List[Any] = [owner_uuid]

    if status and status.upper() != "ALL":
        query += " AND status = %s"
        params.append(status.upper())

    if symbol:
        query += " AND symbol = %s"
        params.append(symbol.upper())

    query += " ORDER BY created_at DESC"

    with _get_connection() as connection, connection.cursor() as cursor:
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
        return [serialize_setup(row) for row in rows]


def get_all_active_setups() -> List[Dict[str, Any]]:
    """Devuelve todos los setups en estado PENDING o ACTIVATED para supervisión del Sentinel Daemon."""
    query = """
        SELECT * FROM trading_setups
        WHERE status IN ('PENDING', 'ACTIVATED')
        ORDER BY created_at ASC
    """
    with _get_connection() as connection, connection.cursor() as cursor:
        cursor.execute(query)
        rows = cursor.fetchall()
        return [serialize_setup(row) for row in rows]


def get_setup_by_id(setup_id: Any, owner_id: Optional[Any] = None) -> Optional[Dict[str, Any]]:
    setup_uuid = normalize_uuid(setup_id)
    query = "SELECT * FROM trading_setups WHERE id = %s"
    params: List[Any] = [setup_uuid]

    if owner_id:
        query += " AND owner_id = %s"
        params.append(normalize_uuid(owner_id))

    with _get_connection() as connection, connection.cursor() as cursor:
        cursor.execute(query, tuple(params))
        row = cursor.fetchone()
        return serialize_setup(row)


def update_setup(
    setup_id: Any,
    owner_id: Any,
    updates: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    setup_uuid = normalize_uuid(setup_id)
    owner_uuid = normalize_uuid(owner_id)

    allowed_fields = {
        "symbol",
        "market",
        "provider",
        "timeframe",
        "direction",
        "entry_price",
        "stop_loss",
        "take_profit",
        "take_profit_2",
        "risk_amount",
        "risk_percent",
        "reward_amount",
        "rr_ratio",
        "conditions",
        "status",
        "outcome",
        "actual_exit_price",
        "realized_rr",
        "pnl_percent",
        "closed_at",
        "post_mortem",
        "invalidation_reason",
        "evaluation_details",
        "notes",
        "management_rules",
        "management_state",
        "order_type",
        "quantity",
        "execution_enabled",
        "execution_state",
        "leverage",
        "margin_usd",
    }

    jsonb_fields = (
        "conditions", "evaluation_details", "post_mortem",
        "management_rules", "management_state", "execution_state",
    )
    set_clauses = []
    params: List[Any] = []

    for key, value in updates.items():
        if key not in allowed_fields:
            continue
        if key == "order_type":
            normalized = str(value or "limit").strip().lower()
            value = normalized if normalized in ("limit", "market") else "limit"
        if key == "execution_enabled":
            value = bool(value)
        if key in jsonb_fields:
            set_clauses.append(f"{key} = %s::jsonb")
            if value is not None:
                serialized = value
            elif key in ("evaluation_details", "post_mortem", "management_rules", "management_state", "execution_state"):
                serialized = {}
            else:
                serialized = []
            params.append(json.dumps(serialized))
        else:
            set_clauses.append(f"{key} = %s")
            params.append(value)

    if not set_clauses:
        return get_setup_by_id(setup_uuid, owner_uuid)

    set_clauses.append("updated_at = NOW()")
    params.extend([setup_uuid, owner_uuid])

    query = f"""
        UPDATE trading_setups
        SET {', '.join(set_clauses)}
        WHERE id = %s AND owner_id = %s
        RETURNING *
    """

    with _get_connection() as connection, connection.cursor() as cursor:
        cursor.execute(query, tuple(params))
        row = cursor.fetchone()
        connection.commit()
        return serialize_setup(row)


def update_setup_status(
    setup_id: Any,
    status: str,
    invalidation_reason: Optional[str] = None,
    evaluation_details: Optional[Dict[str, Any]] = None,
    outcome: Optional[str] = None,
    actual_exit_price: Optional[float] = None,
    realized_rr: Optional[float] = None,
    pnl_percent: Optional[float] = None,
    closed_at: Optional[Any] = None,
    post_mortem: Optional[Dict[str, Any]] = None,
    management_state: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    setup_uuid = normalize_uuid(setup_id)
    status_normalized = status.upper()

    eval_json = json.dumps(evaluation_details or {})

    set_clauses = [
        "status = %s",
        "invalidation_reason = %s",
        "evaluation_details = %s::jsonb",
        "updated_at = NOW()",
    ]
    params: List[Any] = [status_normalized, invalidation_reason, eval_json]

    if outcome is not None:
        set_clauses.append("outcome = %s")
        params.append(outcome.upper())
    if actual_exit_price is not None:
        set_clauses.append("actual_exit_price = %s")
        params.append(float(actual_exit_price))
    if realized_rr is not None:
        set_clauses.append("realized_rr = %s")
        params.append(float(realized_rr))
    if pnl_percent is not None:
        set_clauses.append("pnl_percent = %s")
        params.append(float(pnl_percent))
    if closed_at is not None:
        set_clauses.append("closed_at = %s")
        params.append(closed_at)
    elif status_normalized in ("CLOSED", "INVALIDATED"):
        set_clauses.append("closed_at = COALESCE(closed_at, NOW())")
    if post_mortem is not None:
        set_clauses.append("post_mortem = %s::jsonb")
        params.append(json.dumps(post_mortem))
    if management_state is not None:
        set_clauses.append("management_state = %s::jsonb")
        params.append(json.dumps(management_state))

    params.append(setup_uuid)
    query = f"""
        UPDATE trading_setups
        SET {', '.join(set_clauses)}
        WHERE id = %s
        RETURNING *
    """

    with _get_connection() as connection, connection.cursor() as cursor:
        cursor.execute(query, tuple(params))
        row = cursor.fetchone()
        connection.commit()
        return serialize_setup(row)


def get_setups_performance_summary(
    owner_id: Any,
    lookback_days: Optional[int] = None,
    symbol: Optional[str] = None,
) -> Dict[str, Any]:
    """Calcula métricas consolidadas de efectividad y auto-auditoría
    de los setups formulados por Woody (Self-Learning Loop)."""
    owner_uuid = normalize_uuid(owner_id)
    query = "SELECT * FROM trading_setups WHERE owner_id = %s"
    params: List[Any] = [owner_uuid]

    if symbol:
        query += " AND symbol = %s"
        params.append(symbol.upper())

    if lookback_days and int(lookback_days) > 0:
        query += " AND created_at >= NOW() - (%s || ' days')::INTERVAL"
        params.append(str(int(lookback_days)))

    query += " ORDER BY created_at DESC"

    with _get_connection() as connection, connection.cursor() as cursor:
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
        setups = [serialize_setup(row) for row in rows]

    total_count = len(setups)
    pending_count = sum(1 for s in setups if s.get("status") == "PENDING")
    activated_count = sum(1 for s in setups if s.get("status") == "ACTIVATED")

    wins: List[Dict[str, Any]] = []
    losses: List[Dict[str, Any]] = []
    invalidated_before_entry: List[Dict[str, Any]] = []

    for s in setups:
        status = (s.get("status") or "").upper()
        outcome = (s.get("outcome") or "").upper()
        realized_rr = s.get("realized_rr")

        if outcome in ("WIN_T1", "WIN_T2") or (status == "CLOSED" and realized_rr is not None and realized_rr > 0):
            wins.append(s)
        elif outcome == "STOPPED_OUT" or (status in ("CLOSED", "INVALIDATED") and realized_rr is not None and realized_rr < 0):
            losses.append(s)
        elif status == "INVALIDATED" or outcome == "INVALIDATED":
            invalidated_before_entry.append(s)

    closed_trades_count = len(wins) + len(losses)
    win_count = len(wins)
    loss_count = len(losses)
    invalidated_count = len(invalidated_before_entry)

    win_rate = round((win_count / closed_trades_count) * 100.0, 1) if closed_trades_count > 0 else 0.0

    realized_rrs = [float(w.get("realized_rr") or 0.0) for w in wins] + [
        float(l.get("realized_rr") or -1.0) for l in losses
    ]
    avg_realized_rr = round(sum(realized_rrs) / len(realized_rrs), 2) if realized_rrs else 0.0

    planned_rrs = [float(s.get("rr_ratio") or 0.0) for s in setups if s.get("rr_ratio")]
    avg_planned_rr = round(sum(planned_rrs) / len(planned_rrs), 2) if planned_rrs else 0.0

    sum_win_rr = sum(float(w.get("realized_rr") or 0.0) for w in wins)
    sum_loss_rr = abs(sum(float(l.get("realized_rr") or -1.0) for l in losses))
    profit_factor = round(sum_win_rr / sum_loss_rr, 2) if sum_loss_rr > 0 else (99.0 if sum_win_rr > 0 else 0.0)

    # Razones comunes de invalidación/fallo
    reasons_map: Dict[str, int] = {}
    for item in losses + invalidated_before_entry:
        r = item.get("invalidation_reason") or (item.get("post_mortem") or {}).get("reason")
        if r:
            short_r = str(r)[:80]
            reasons_map[short_r] = reasons_map.get(short_r, 0) + 1
    top_failure_reasons = sorted(reasons_map.items(), key=lambda x: x[1], reverse=True)[:5]

    if closed_trades_count == 0:
        calibration = (
            "CALIBRACIÓN BASE (Sin historial cerrado): No hay suficientes operaciones concluidas en el periodo. "
            "Operar con parámetros estándar: Confluencia >= 65, R:R >= 2.0 y riesgo conservador (0.5% - 1.0%)."
        )
        recommendation_mode = "STANDARD"
    elif win_rate >= 60.0:
        calibration = (
            f"ALTA CONFIANZA ({win_rate}% Win Rate en {closed_trades_count} trades cerrados, R:R prom {avg_realized_rr}, Profit Factor {profit_factor}): "
            "El modelo cuantitativo muestra consistencia estadística positiva. Mantener disciplina en niveles."
        )
        recommendation_mode = "CONFIDENT"
    elif 45.0 <= win_rate < 60.0:
        calibration = (
            f"CONFIANZA MODERADA ({win_rate}% Win Rate en {closed_trades_count} trades, R:R prom {avg_realized_rr}): "
            "Rendimiento neutral. Exigir confluencia estricta >= 70 y confirmación obligatoria de Order Flow agresivo."
        )
        recommendation_mode = "SELECTIVE"
    else:
        calibration = (
            f"ADVERTENCIA DE VOLATILIDAD / PÉRDIDA ({win_rate}% Win Rate en {closed_trades_count} trades, R:R prom {avg_realized_rr}): "
            "Régimen adverso detectado. Endurecer filtros de entrada: exigir Confluencia >= 75, R:R >= 2.5 y esperar confirmación en 1h/4h."
        )
        recommendation_mode = "DEFENSIVE"

    recent_outcomes = []
    for s in setups[:10]:
        recent_outcomes.append({
            "id": s.get("id"),
            "symbol": s.get("symbol"),
            "direction": s.get("direction"),
            "timeframe": s.get("timeframe"),
            "status": s.get("status"),
            "outcome": s.get("outcome"),
            "entry_price": s.get("entry_price"),
            "actual_exit_price": s.get("actual_exit_price"),
            "planned_rr": s.get("rr_ratio"),
            "realized_rr": s.get("realized_rr"),
            "pnl_percent": s.get("pnl_percent"),
            "created_at": s.get("created_at"),
            "closed_at": s.get("closed_at"),
            "post_mortem": s.get("post_mortem") or {},
            "invalidation_reason": s.get("invalidation_reason"),
        })

    return {
        "total_setups": total_count,
        "pending_count": pending_count,
        "activated_count": activated_count,
        "closed_trades_count": closed_trades_count,
        "wins": win_count,
        "losses": loss_count,
        "invalidated_count": invalidated_count,
        "win_rate_percent": win_rate,
        "avg_realized_rr": avg_realized_rr,
        "avg_planned_rr": avg_planned_rr,
        "profit_factor": profit_factor,
        "calibration_assessment": calibration,
        "recommendation_mode": recommendation_mode,
        "top_failure_reasons": [{"reason": r[0], "count": r[1]} for r in top_failure_reasons],
        "recent_outcomes": recent_outcomes,
    }


def update_setup_execution_state(
    setup_id: Any,
    state: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    """Actualiza exclusivamente el JSONB execution_state de un setup (capa de ejecución)."""
    setup_uuid = normalize_uuid(setup_id)
    with _get_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            UPDATE trading_setups
            SET execution_state = %s::jsonb, updated_at = NOW()
            WHERE id = %s
            RETURNING *
            """,
            (json.dumps(state or {}), setup_uuid),
        )
        row = cursor.fetchone()
        connection.commit()
        return serialize_setup(row)


def delete_setup(setup_id: Any, owner_id: Any) -> bool:
    setup_uuid = normalize_uuid(setup_id)
    owner_uuid = normalize_uuid(owner_id)

    with _get_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            "DELETE FROM trading_setups WHERE id = %s AND owner_id = %s",
            (setup_uuid, owner_uuid),
        )
        deleted = cursor.rowcount > 0
        connection.commit()
        return deleted

