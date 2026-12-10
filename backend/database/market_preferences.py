"""Persistence for anonymous market-data preferences."""

import logging
from database.chat_store import get_connection, normalize_owner_id

logger = logging.getLogger(__name__)


def _heal_crypto_provider_constraint():
    """Actualiza la restricción CHECK en market_data_preferences si la base de datos era preexistente."""
    try:
        with get_connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                DO $$
                DECLARE
                    r RECORD;
                BEGIN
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
                EXCEPTION WHEN OTHERS THEN
                    NULL;
                END $$;
                """
            )
            connection.commit()
            logger.info("[Database] Migración automática de crypto_provider completada con éxito.")
    except Exception as exc:
        logger.warning("[Database] No se pudo migrar la restricción crypto_provider automáticamente: %s", exc)


def get_crypto_provider(owner_id):
    owner_id = normalize_owner_id(owner_id)
    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO market_data_preferences (owner_id)
            VALUES (%s)
            ON CONFLICT (owner_id) DO NOTHING
            """,
            (owner_id,),
        )
        cursor.execute(
            """
            SELECT crypto_provider
            FROM market_data_preferences
            WHERE owner_id = %s
            """,
            (owner_id,),
        )
        row = cursor.fetchone()
        return row["crypto_provider"]


def update_crypto_provider(owner_id, provider):
    owner_id = normalize_owner_id(owner_id)
    if provider not in ("binance", "coinbase", "kraken"):
        raise ValueError("crypto_provider must be binance, coinbase, or kraken.")

    def _execute():
        with get_connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO market_data_preferences (owner_id, crypto_provider)
                VALUES (%s, %s)
                ON CONFLICT (owner_id) DO UPDATE
                SET crypto_provider = EXCLUDED.crypto_provider,
                    updated_at = NOW()
                """,
                (owner_id, provider),
            )
            return provider

    try:
        return _execute()
    except Exception as error:
        err_msg = str(error).lower()
        if "check" in err_msg or "constraint" in err_msg or "crypto_provider" in err_msg:
            logger.info("[Database] Detectada restricción CHECK heredada en market_data_preferences; ejecutando migración...")
            _heal_crypto_provider_constraint()
            return _execute()
        raise
