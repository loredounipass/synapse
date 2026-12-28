"""Configuración de la capa de ejecución privada de Kraken.

Synapse opera dos venues de Kraken con claves DISTINTAS:
  - SPOT  (api.kraken.com):            KRAKENAPI / KRAKENAPI_SECRET
  - PERPETUOS (Kraken Futures):        KRAKENAPIPFUTUROS / KRAKENAPIPFUTUROS_SECRET

Las credenciales NUNCA salen del backend: el frontend habla únicamente con
nuestros propios endpoints /api/portfolio.

Interruptor maestro:
  - KRAKEN_EXECUTION_ENABLED=true   ejecución real activa (normal por defecto)
  - KRAKEN_EXECUTION_ENABLED=false  pausa global de envíos (NO simula)
"""

import os

# SPOT
KRAKEN_API_BASE = "https://api.kraken.com/0/private"
KRAKEN_PUBLIC_BASE = "https://api.kraken.com/0/public"

# PERPETUOS (Kraken Futures / Derivatives). La URL incluye /derivatives pero la
# firma se calcula sobre la ruta SIN ese prefijo (ver kraken_futures_client).
KRAKEN_FUTURES_BASE = "https://futures.kraken.com/derivatives"
KRAKEN_FUTURES_API_PATH = "/api/v3"

_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})


# ─────────────────────────── SPOT ───────────────────────────

def get_api_key():
    """API key de Kraken Spot (KRAKENAPI) o None si no está configurada."""
    return (os.getenv("KRAKENAPI") or "").strip() or None


def get_api_secret():
    """Secret de firma de Kraken Spot (KRAKENAPI_SECRET) o None."""
    return (os.getenv("KRAKENAPI_SECRET") or "").strip() or None


def is_credentials_configured() -> bool:
    """True si existen API key y secret de SPOT (llamadas privadas spot)."""
    return bool(get_api_key()) and bool(get_api_secret())


# ─────────────────────────── PERPETUOS (FUTUROS) ───────────────────────────

def get_futures_api_key():
    """API key pública de Kraken Futures (KRAKENAPIPFUTUROS) o None."""
    return (os.getenv("KRAKENAPIPFUTUROS") or "").strip() or None


def get_futures_api_secret():
    """Secret privado de Kraken Futures (KRAKENAPIPFUTUROS_SECRET) o None."""
    return (os.getenv("KRAKENAPIPFUTUROS_SECRET") or "").strip() or None


def is_futures_configured() -> bool:
    """True si existen credenciales de Kraken Futures (necesarias para perpetuos)."""
    return bool(get_futures_api_key()) and bool(get_futures_api_secret())


def market_credentials_configured(market: str) -> bool:
    """True si las credenciales del venue correspondiente al mercado están listas."""
    if str(market or "").lower() == "crypto_perp":
        return is_futures_configured()
    return is_credentials_configured()


# ─────────────────────────── Interruptor maestro ───────────────────────────

def is_execution_enabled() -> bool:
    """Interruptor maestro de ejecución.

    true (default)  -> la ejecución real está activa.
    false           -> pausa global: no se envía NADA a Kraken (no es simulación;
                       se registra el motivo en execution_state).
    """
    flag = (os.getenv("KRAKEN_EXECUTION_ENABLED") or "true").strip().lower()
    return flag in _TRUE_VALUES


def reconcile_interval_seconds() -> float:
    """Intervalo del job de reconciliación de órdenes en el worker."""
    try:
        return max(5.0, float(os.getenv("KRAKEN_RECONCILE_INTERVAL_SECONDS", "15")))
    except (TypeError, ValueError):
        return 15.0


def order_timeout_seconds() -> float:
    """Ventana (segundos) tras la cual una orden limit NO llena se marca caducada."""
    try:
        return max(10.0, float(os.getenv("KRAKEN_ORDER_TIMEOUT_SECONDS", "30")))
    except (TypeError, ValueError):
        return 30.0
