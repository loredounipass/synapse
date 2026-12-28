"""Whitelist de símbolos y mapeo canónico ↔ Kraken para la ejecución.

Synapse ejecuta en dos venues de Kraken, cada uno con su convención de símbolo:
  - SPOT  ('crypto'):      'BTCUSDT' -> par REST 'XBTUSDT'  (api.kraken.com)
  - PERPETUOS ('crypto_perp'): 'BTC-PERP' -> contrato 'PF_XBTUSD' (futures.kraken.com)

Solo se ejecutan activos que ya existen en la app (whitelists de
`common/cache.py`). Los mapeos reutilizan los adaptadores de datos ya probados
por el feeder (`services/data_fetchers/kraken.py` y `kraken_futures.py`).
"""

from common.cache import CRYPTO_SYMBOLS, CRYPTO_PERP_SYMBOLS
from services.data_fetchers.kraken import kraken_pair
from services.data_fetchers.kraken_futures import KRAKEN_PERP_INSTRUMENTS

# Activos de.quote que no representan "posición" a efectos del Portafolio.
STABLE_ASSETS = frozenset({
    "USDT", "USD", "USDC", "DAI", "TUSD", "USDE", "FDUSD", "USDS",
})

# Mercados ejecutables: spot (API privada spot) y perpetuos (Kraken Futures).
EXECUTABLE_MARKETS = frozenset({"crypto", "crypto_perp"})


def is_executable_market(market: str) -> bool:
    """True si el mercado tiene ejecución habilitada (spot o perpetuos)."""
    return str(market or "").strip().lower() in EXECUTABLE_MARKETS


def is_tradable(symbol: str, market: str = "crypto") -> bool:
    """True si el símbolo está en la whitelist de la app para ese mercado."""
    sym = str(symbol or "").strip().upper()
    market_norm = str(market or "").strip().lower()
    if market_norm == "crypto_perp":
        return sym in CRYPTO_PERP_SYMBOLS
    if market_norm == "crypto":
        return sym in CRYPTO_SYMBOLS
    return False


def resolve_kraken_pair(symbol: str, market: str = "crypto"):
    """Devuelve el identificador de instrumento en el venue correspondiente.

    - 'crypto'     -> par REST spot ('BTCUSDT' -> 'XBTUSDT').
    - 'crypto_perp'-> contrato de futuros ('BTC-PERP' -> 'PF_XBTUSD').
    Devuelve None si el símbolo no es operable en ese mercado.
    """
    sym = str(symbol or "").strip().upper()
    market_norm = str(market or "").strip().lower()
    if not is_tradable(sym, market_norm):
        return None
    if market_norm == "crypto_perp":
        return KRAKEN_PERP_INSTRUMENTS.get(sym)
    return kraken_pair(sym)


def resolve_futures_symbol(perp_symbol: str):
    """'BTC-PERP' -> 'PF_XBTUSD' (contrato Kraken Futures) o None."""
    sym = str(perp_symbol or "").strip().upper()
    if sym not in CRYPTO_PERP_SYMBOLS:
        return None
    return KRAKEN_PERP_INSTRUMENTS.get(sym)


def perp_to_spot_symbol(perp_symbol: str):
    """Mapeo informativo 'BTC-PERP' -> 'BTCUSDT' (mensajes del guard de ejecución)."""
    sym = str(perp_symbol or "").strip().upper()
    if not sym.endswith("-PERP"):
        return None
    candidate = f"{sym[:-len('-PERP')]}USDT"
    return candidate if candidate in CRYPTO_SYMBOLS else None


# Orden importa: 'USDT'/'USDC' antes que 'USD' (XBTUSDT termina en USDT, no en USD).
_WS_QUOTE_ASSETS = ("USDT", "USDC", "USD", "EUR", "BTC", "ETH", "JPY", "GBP", "CAD")


def rest_pair_to_ws_pair(rest_pair: str):
    """Convierte un par REST de Kraken ('XBTUSDT', 'PEPEUSD') a par WebSocket ('XBT/USDT', 'PEPE/USD').

    La WebSocket API de Kraken usa el separador '/' entre base y quote, a
    diferencia del REST que los concatena. Devuelve None si no detecta quote.
    """
    pair = str(rest_pair or "").strip().upper()
    if not pair:
        return None
    for quote in _WS_QUOTE_ASSETS:
        if pair.endswith(quote) and len(pair) > len(quote):
            return f"{pair[:-len(quote)]}/{quote}"
    return None
