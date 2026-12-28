"""PostgreSQL persistence for anonymous chat sessions."""

import json
import logging
import os
import time
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row

logger = logging.getLogger(__name__)

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def normalize_owner_id(value):
    try:
        return UUID(str(value))
    except (ValueError, TypeError, AttributeError) as error:
        raise ValueError("A valid owner UUID is required.") from error


def get_connection():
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


def _migrate_legacy_constraints(connection):
    """Actualiza restricciones CHECK en bases de datos que ya existían antes de añadir Kraken."""
    try:
        connection.execute(
            """
            DO $$
            DECLARE
                r RECORD;
            BEGIN
                -- 1. market_data_preferences (crypto_provider)
                FOR r IN (
                    SELECT conname
                    FROM pg_constraint c
                    JOIN pg_class t ON c.conrelid = t.oid
                    JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = ANY(c.conkey)
                    WHERE t.relname = 'market_data_preferences'
                      AND a.attname = 'crypto_provider'
                      AND c.contype = 'c'
                ) LOOP
                    EXECUTE 'ALTER TABLE market_data_preferences DROP CONSTRAINT ' || quote_ident(r.conname);
                END LOOP;
                EXECUTE 'ALTER TABLE market_data_preferences ADD CONSTRAINT market_data_preferences_crypto_provider_check CHECK (crypto_provider IN (''binance'', ''coinbase'', ''kraken''))';

                -- 2. trading_setups (provider)
                FOR r IN (
                    SELECT conname
                    FROM pg_constraint c
                    JOIN pg_class t ON c.conrelid = t.oid
                    JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = ANY(c.conkey)
                    WHERE t.relname = 'trading_setups'
                      AND a.attname = 'provider'
                      AND c.contype = 'c'
                ) LOOP
                    EXECUTE 'ALTER TABLE trading_setups DROP CONSTRAINT ' || quote_ident(r.conname);
                END LOOP;
                EXECUTE 'ALTER TABLE trading_setups ADD CONSTRAINT trading_setups_provider_check CHECK (provider IN (''binance'', ''coinbase'', ''alpaca'', ''yahoo'', ''kraken''))';

                -- 3. trading_setups (market)
                FOR r IN (
                    SELECT conname
                    FROM pg_constraint c
                    JOIN pg_class t ON c.conrelid = t.oid
                    JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = ANY(c.conkey)
                    WHERE t.relname = 'trading_setups'
                      AND a.attname = 'market'
                      AND c.contype = 'c'
                ) LOOP
                    EXECUTE 'ALTER TABLE trading_setups DROP CONSTRAINT ' || quote_ident(r.conname);
                END LOOP;
                EXECUTE 'ALTER TABLE trading_setups ADD CONSTRAINT trading_setups_market_check CHECK (market IN (''crypto'', ''crypto_perp'', ''stock''))';

                -- 4. trading_setups (outcome y post_mortem)
                EXECUTE 'ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS outcome TEXT NOT NULL DEFAULT ''PENDING''';
                EXECUTE 'ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS actual_exit_price DOUBLE PRECISION';
                EXECUTE 'ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS realized_rr DOUBLE PRECISION';
                EXECUTE 'ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS pnl_percent DOUBLE PRECISION';
                EXECUTE 'ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS closed_at TIMESTAMPTZ';
                EXECUTE 'ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS post_mortem JSONB NOT NULL DEFAULT ''{}''::jsonb';
            EXCEPTION WHEN OTHERS THEN
                NULL;
            END $$;
            """
        )
    except Exception as exc:
        logger.debug("[Database] Constraint migration skipped: %s", exc)


def _migrate_setup_columns(connection):
    """Garantiza que las columnas de outcome/post-mortem y tabla user_setup_parameters existan."""
    statements = [
        "ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS outcome TEXT NOT NULL DEFAULT 'PENDING'",
        "ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS actual_exit_price DOUBLE PRECISION",
        "ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS realized_rr DOUBLE PRECISION",
        "ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS pnl_percent DOUBLE PRECISION",
        "ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS closed_at TIMESTAMPTZ",
        "ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS post_mortem JSONB NOT NULL DEFAULT '{}'::jsonb",
        "ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS take_profit_2 DOUBLE PRECISION",
        "ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS management_rules JSONB NOT NULL DEFAULT '{}'::jsonb",
        "ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS management_state JSONB NOT NULL DEFAULT '{}'::jsonb",
        "ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS order_type TEXT NOT NULL DEFAULT 'limit'",
        "ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS quantity DOUBLE PRECISION",
        "ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS execution_enabled BOOLEAN NOT NULL DEFAULT FALSE",
        "ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS execution_state JSONB NOT NULL DEFAULT '{}'::jsonb",
        "ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS leverage DOUBLE PRECISION",
        "ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS margin_usd DOUBLE PRECISION",
        """CREATE TABLE IF NOT EXISTS user_setup_parameters (
            owner_id UUID PRIMARY KEY,
            preset_name TEXT NOT NULL DEFAULT 'Estándar Institucional',
            schema_version INTEGER NOT NULL DEFAULT 1,
            global_rules JSONB NOT NULL DEFAULT '{}'::jsonb,
            indicators_config JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )""",
        "ALTER TABLE chat_preferences ADD COLUMN IF NOT EXISTS agent_models JSONB NOT NULL DEFAULT '{}'::jsonb",
        "ALTER TABLE chat_preferences ADD COLUMN IF NOT EXISTS swarm_enabled BOOLEAN NOT NULL DEFAULT FALSE",
        "ALTER TABLE chat_sessions ADD COLUMN IF NOT EXISTS draft_text TEXT NOT NULL DEFAULT ''",
        """CREATE TABLE IF NOT EXISTS sandbox_workspaces (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            owner_id UUID NOT NULL UNIQUE,
            name TEXT NOT NULL DEFAULT 'Quant Workspace',
            entrypoint_path TEXT NOT NULL DEFAULT 'main.py',
            active_file_path TEXT NOT NULL DEFAULT 'main.py',
            open_tabs JSONB NOT NULL DEFAULT '["main.py"]'::jsonb,
            active_tab TEXT NOT NULL DEFAULT 'terminal' CHECK (active_tab IN ('terminal', 'editor', 'metrics')),
            is_open BOOLEAN NOT NULL DEFAULT FALSE,
            backtest_dataset_id TEXT,
            last_output JSONB,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )""",
        """CREATE TABLE IF NOT EXISTS sandbox_files (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            workspace_id UUID NOT NULL REFERENCES sandbox_workspaces(id) ON DELETE CASCADE,
            owner_id UUID NOT NULL,
            path TEXT NOT NULL,
            content TEXT NOT NULL DEFAULT '',
            language TEXT NOT NULL DEFAULT 'python',
            last_modified_by TEXT NOT NULL DEFAULT 'user',
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (workspace_id, path)
        )""",
        "CREATE INDEX IF NOT EXISTS sandbox_files_workspace_path_idx ON sandbox_files (workspace_id, path)",
        "CREATE INDEX IF NOT EXISTS sandbox_files_owner_idx ON sandbox_files (owner_id)",
    ]
    for stmt in statements:
        try:
            connection.execute(stmt)
        except Exception as err:
            logger.debug("[Database] Column migration statement skipped: %s", err)


def initialize_database():
    try:
        with get_connection() as connection:
            schema = SCHEMA_PATH.read_text(encoding="utf-8")
            connection.execute(schema)
            _migrate_legacy_constraints(connection)
            _migrate_setup_columns(connection)
    except Exception as exc:
        logger.warning(
            "[Database] Could not initialize database schema on startup: %s. "
            "Ensure PostgreSQL is accessible via DATABASE_URL or POSTGRES_* env vars.",
            exc,
        )
        try:
            with get_connection() as connection:
                _migrate_setup_columns(connection)
        except Exception:
            pass


def _ensure_preferences(cursor, owner_id):
    cursor.execute(
        """
        INSERT INTO chat_preferences (owner_id)
        VALUES (%s)
        ON CONFLICT (owner_id) DO NOTHING
        """,
        (owner_id,),
    )


def get_state(owner_id):
    with get_connection() as connection, connection.cursor() as cursor:
        _ensure_preferences(cursor, owner_id)
        cursor.execute(
            """
            SELECT selected_model, web_search_enabled, swarm_enabled, agent_models
            FROM chat_preferences
            WHERE owner_id = %s
            """,
            (owner_id,),
        )
        preferences = cursor.fetchone()
        cursor.execute(
            """
            SELECT id, title, symbol, market, interval, draft_text, created_at, updated_at
            FROM chat_sessions
            WHERE owner_id = %s
            ORDER BY updated_at DESC, created_at DESC
            """,
            (owner_id,),
        )
        sessions = cursor.fetchall()
        if sessions:
            cursor.execute(
                """
                SELECT m.session_id, m.role, m.content, m.timestamp, m.metadata
                FROM chat_messages AS m
                JOIN chat_sessions AS s ON s.id = m.session_id
                WHERE s.owner_id = %s
                ORDER BY m.timestamp, m.id
                """,
                (owner_id,),
            )
            messages_by_session = {str(session["id"]): [] for session in sessions}
            for row in cursor.fetchall():
                message = {
                    "role": row["role"],
                    "content": row["content"],
                    "timestamp": row["timestamp"],
                    **row["metadata"],
                }
                messages_by_session[str(row["session_id"])].append(message)

            for session in sessions:
                session["id"] = str(session["id"])
                session["timestamp"] = int(session["created_at"].timestamp() * 1000)
                session["messages"] = messages_by_session[session["id"]]
                del session["created_at"]
                del session["updated_at"]

        raw_agent_models = preferences.get("agent_models")
        if isinstance(raw_agent_models, str):
            try:
                raw_agent_models = json.loads(raw_agent_models)
            except Exception:
                raw_agent_models = {}
        return {
            "selected_model": preferences["selected_model"],
            "web_search_enabled": preferences["web_search_enabled"],
            "swarm_enabled": bool(preferences.get("swarm_enabled", False)),
            "agent_models": raw_agent_models if isinstance(raw_agent_models, dict) else {},
            "sessions": sessions,
        }


def get_memory_sessions(owner_id):
    """Fetch this browser owner's chat history directly from PostgreSQL."""
    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT s.id, s.title, s.symbol, m.id AS message_id,
                   m.role, m.content, m.timestamp, m.metadata
            FROM chat_sessions AS s
            JOIN chat_messages AS m ON m.session_id = s.id
            WHERE s.owner_id = %s
            ORDER BY s.updated_at DESC, m.timestamp, m.id
            """,
            (owner_id,),
        )
        sessions = {}
        for row in cursor.fetchall():
            session_id = str(row["id"])
            session = sessions.setdefault(
                session_id,
                {
                    "id": session_id,
                    "title": row["title"],
                    "symbol": row["symbol"],
                    "messages": [],
                },
            )
            session["messages"].append({
                "message_id": row["message_id"],
                "role": row["role"],
                "content": row["content"],
                "timestamp": row["timestamp"],
                **row["metadata"],
            })
        return list(sessions.values())


def update_session_title(owner_id, session_id, title):
    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            UPDATE chat_sessions
            SET title = %s, updated_at = NOW()
            WHERE id = %s AND owner_id = %s
            """,
            (title, session_id, owner_id),
        )
        return cursor.rowcount > 0


def update_session_draft(owner_id, session_id, draft_text):
    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            UPDATE chat_sessions
            SET draft_text = %s
            WHERE id = %s AND owner_id = %s
            """,
            (draft_text, session_id, owner_id),
        )
        return cursor.rowcount > 0


def update_preferences(owner_id, selected_model=None, web_search_enabled=None, swarm_enabled=None, agent_models=None):
    with get_connection() as connection, connection.cursor() as cursor:
        _ensure_preferences(cursor, owner_id)
        if selected_model is not None:
            cursor.execute(
                """
                UPDATE chat_preferences
                SET selected_model = %s, updated_at = NOW()
                WHERE owner_id = %s
                """,
                (selected_model, owner_id),
            )
        if web_search_enabled is not None:
            cursor.execute(
                """
                UPDATE chat_preferences
                SET web_search_enabled = %s, updated_at = NOW()
                WHERE owner_id = %s
                """,
                (web_search_enabled, owner_id),
            )
        if swarm_enabled is not None:
            cursor.execute(
                """
                UPDATE chat_preferences
                SET swarm_enabled = %s, updated_at = NOW()
                WHERE owner_id = %s
                """,
                (swarm_enabled, owner_id),
            )
        if isinstance(agent_models, dict):
            cursor.execute(
                """
                UPDATE chat_preferences
                SET agent_models = %s::jsonb, updated_at = NOW()
                WHERE owner_id = %s
                """,
                (json.dumps(agent_models), owner_id),
            )


def _insert_message(cursor, session_id, message):
    role = message.get("role")
    content = message.get("content")
    if role not in ("user", "assistant") or not isinstance(content, str):
        return
    metadata = {
        key: value
        for key, value in message.items()
        if key not in ("role", "content", "timestamp")
    }
    timestamp = message.get("timestamp")
    if not isinstance(timestamp, int):
        timestamp = time.time_ns() // 1_000_000
    cursor.execute(
        """
        INSERT INTO chat_messages (session_id, role, content, timestamp, metadata)
        VALUES (%s, %s, %s, %s, %s::jsonb)
        """,
        (session_id, role, content, timestamp, json.dumps(metadata)),
    )


def create_session(
    owner_id,
    *,
    title,
    symbol,
    market,
    interval,
    initial_message=None,
    only_if_empty=False,
):
    with get_connection() as connection, connection.cursor() as cursor:
        if only_if_empty:
            _ensure_preferences(cursor, owner_id)
            cursor.execute(
                "SELECT owner_id FROM chat_preferences WHERE owner_id = %s FOR UPDATE",
                (owner_id,),
            )
            cursor.execute(
                """
                SELECT id FROM chat_sessions
                WHERE owner_id = %s
                ORDER BY updated_at DESC, created_at DESC
                LIMIT 1
                """,
                (owner_id,),
            )
            existing_session = cursor.fetchone()
            if existing_session:
                return str(existing_session["id"])

        session_id = uuid4()
        cursor.execute(
            """
            INSERT INTO chat_sessions (id, owner_id, title, symbol, market, interval)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (session_id, owner_id, title, symbol, market, interval),
        )
        if isinstance(initial_message, dict):
            _insert_message(cursor, session_id, initial_message)
    return str(session_id)


def add_message(owner_id, session_id, message):
    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT id FROM chat_sessions
            WHERE id = %s AND owner_id = %s
            FOR UPDATE
            """,
            (session_id, owner_id),
        )
        if cursor.fetchone() is None:
            return False
        _insert_message(cursor, session_id, message)
        cursor.execute(
            "UPDATE chat_sessions SET updated_at = NOW() WHERE id = %s",
            (session_id,),
        )
        return True


def delete_session(owner_id, session_id):
    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            "DELETE FROM chat_sessions WHERE id = %s AND owner_id = %s",
            (session_id, owner_id),
        )
        return cursor.rowcount > 0


def update_welcome_message(owner_id, session_id, message):
    metadata = {
        key: value
        for key, value in message.items()
        if key not in ("role", "content", "timestamp")
    }
    timestamp = message.get("timestamp")
    if not isinstance(timestamp, int):
        timestamp = time.time_ns() // 1_000_000
    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            UPDATE chat_messages
            SET content = %s, timestamp = %s, metadata = %s::jsonb
            WHERE id = (
                SELECT m.id
                FROM chat_messages AS m
                JOIN chat_sessions AS s ON s.id = m.session_id
                WHERE s.id = %s AND s.owner_id = %s
                  AND m.role = 'assistant'
                  AND left(m.content, 6) = '¡Hola!'
                ORDER BY m.timestamp, m.id
                LIMIT 1
            )
            """,
            (
                message.get("content", ""),
                timestamp,
                json.dumps(metadata),
                session_id,
                owner_id,
            ),
        )
        return cursor.rowcount > 0


def import_legacy_state(owner_id, *, sessions, selected_model, web_search_enabled, model_keys):
    with get_connection() as connection, connection.cursor() as cursor:
        _ensure_preferences(cursor, owner_id)
        cursor.execute(
            "SELECT legacy_imported FROM chat_preferences WHERE owner_id = %s FOR UPDATE",
            (owner_id,),
        )
        if cursor.fetchone()["legacy_imported"]:
            return False

        cursor.execute(
            "SELECT EXISTS(SELECT 1 FROM chat_sessions WHERE owner_id = %s) AS has_sessions",
            (owner_id,),
        )
        if not cursor.fetchone()["has_sessions"] and isinstance(sessions, list):
            for legacy_session in sessions[:100]:
                if not isinstance(legacy_session, dict):
                    continue
                session_id = uuid4()
                title = str(legacy_session.get("title") or "Análisis")[:120]
                symbol = str(legacy_session.get("symbol") or "BTCUSDT")[:32]
                market = legacy_session.get("market")
                if market not in ("crypto", "crypto_perp", "stock"):
                    market = "crypto"
                interval = legacy_session.get("interval")
                if not isinstance(interval, str) or not interval or len(interval) > 8:
                    interval = "15m"
                cursor.execute(
                    """
                    INSERT INTO chat_sessions (id, owner_id, title, symbol, market, interval)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (session_id, owner_id, title, symbol, market, interval),
                )
                messages = legacy_session.get("messages")
                if isinstance(messages, list):
                    for message in messages[:500]:
                        if isinstance(message, dict):
                            _insert_message(cursor, session_id, message)

        if isinstance(selected_model, str) and selected_model in model_keys:
            cursor.execute(
                "UPDATE chat_preferences SET selected_model = %s WHERE owner_id = %s",
                (selected_model, owner_id),
            )
        if isinstance(web_search_enabled, bool):
            cursor.execute(
                "UPDATE chat_preferences SET web_search_enabled = %s WHERE owner_id = %s",
                (web_search_enabled, owner_id),
            )
        cursor.execute(
            "UPDATE chat_preferences SET legacy_imported = TRUE WHERE owner_id = %s",
            (owner_id,),
        )
        return True
