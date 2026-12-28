"""Kraken: klines crudas, ticker, volumen 24h, depth y trades (REST).

Endpoint público de market data sin autenticación ni bloqueos regionales.
"""

import time
import logging
import threading
import requests

from services.data_fetchers.http_client import market_http_get

logger = logging.getLogger(__name__)

KRAKEN_BASE = "https://api.kraken.com/0/public"

KRAKEN_INTERVALS = {
    '1m': 1,
    '5m': 5,
    '15m': 15,
    '30m': 30,
    '1h': 60,
    '4h': 240,
    '6h': 240,
    '1d': 1440,
    '1w': 10080,
}

KRAKEN_WS_PAIRS = {
    'BTCUSDT': 'XBT/USDT',
    'ETHUSDT': 'ETH/USDT',
    'SOLUSDT': 'SOL/USDT',
    'ADAUSDT': 'ADA/USDT',
    'DOGEUSDT': 'XDG/USDT',
    'XRPUSDT': 'XRP/USDT',
    'SHIBUSDT': 'SHIB/USDT',
    'BNBUSDT': 'BNB/USDT',
    'PEPEUSDT': 'PEPE/USD',
}

WS_PAIR_TO_SYMBOL = {v: k for k, v in KRAKEN_WS_PAIRS.items()}


def kraken_pair(symbol: str) -> str:
    """Convierte el símbolo al par esperado por la API REST de Kraken.

    Kraken utiliza 'XBT' para Bitcoin, 'XDG' para Dogecoin y cotiza PEPE en USD.
    """
    s = symbol.upper()
    if s == "PEPEUSDT":
        return "PEPEUSD"
    if s.startswith("BTC"):
        return "XBT" + s[3:]
    if s.startswith("DOGE"):
        return "XDG" + s[4:]
    return s


def kraken_ws_pair(symbol: str) -> str:
    """Convierte el símbolo al par con barra usado por el WebSocket v1 de Kraken."""
    s = symbol.upper()
    if s in KRAKEN_WS_PAIRS:
        return KRAKEN_WS_PAIRS[s]
    base = kraken_pair(s)
    if base.endswith("USDT"):
        return f"{base[:-4]}/USDT"
    if base.endswith("USD"):
        return f"{base[:-3]}/USD"
    return s


def kraken_symbol_from_ws(pair: str) -> str:
    """Convierte el par WebSocket de Kraken (ej: 'XBT/USDT') a símbolo canónico (ej: 'BTCUSDT')."""
    if pair in WS_PAIR_TO_SYMBOL:
        return WS_PAIR_TO_SYMBOL[pair]
    clean = pair.replace("/", "")
    if clean.startswith("XBT"):
        return "BTC" + clean[3:]
    if clean.startswith("XDG"):
        return "DOGE" + clean[3:]
    if clean == "PEPEUSD":
        return "PEPEUSDT"
    return clean


def fetch_kraken_klines(symbol: str, interval_str: str = '15m') -> list:
    """Obtiene velas OHLCV de Kraken normalizadas al formato kline de Binance:

    [ts_ms, open, high, low, close, vol_base, close_time_ms, quote_vol, 0, '0', '0', '0']
    """
    pair = kraken_pair(symbol)
    interval = KRAKEN_INTERVALS.get(interval_str, 15)
    gran_ms = interval * 60 * 1000

    resp = market_http_get(
        'kraken',
        f"{KRAKEN_BASE}/OHLC",
        params={'pair': pair, 'interval': interval},
        timeout=10,
        requests_module=requests,
    )
    data = resp.json()
    errors = data.get('error') or []
    if errors:
        raise ValueError(f"Kraken OHLC error para {symbol}: {errors}")

    result = data.get('result', {})
    pair_key = [k for k in result.keys() if k != 'last']
    if not pair_key:
        raise ValueError(f"Kraken no devolvió velas para {symbol}")

    raw_candles = result[pair_key[0]]
    raw_candles.sort(key=lambda c: int(c[0]))

    klines = []
    for c in raw_candles:
        # Kraken candle: [time_sec, open, high, low, close, vwap, volume, count]
        ts_sec = int(c[0])
        ts_ms = ts_sec * 1000
        open_ = str(c[1])
        high_ = str(c[2])
        low_ = str(c[3])
        close_ = str(c[4])
        base_vol = float(c[6])
        vwap = float(c[5]) if float(c[5] or 0) > 0 else float(close_)
        quote_vol = base_vol * vwap

        klines.append([
            ts_ms,
            open_,
            high_,
            low_,
            close_,
            str(base_vol),
            ts_ms + gran_ms,
            str(quote_vol),
            0,
            '0',
            '0',
            '0',
        ])

    return klines


def fetch_kraken_ticker_price(symbol: str) -> float:
    """Obtiene el último precio operado desde el ticker de Kraken."""
    pair = kraken_pair(symbol)
    resp = market_http_get(
        'kraken',
        f"{KRAKEN_BASE}/Ticker",
        params={'pair': pair},
        timeout=8,
        requests_module=requests,
    )
    data = resp.json()
    errors = data.get('error') or []
    if errors:
        raise ValueError(f"Kraken Ticker error para {symbol}: {errors}")

    result = data.get('result', {})
    if not result:
        raise ValueError(f"Kraken no devolvió ticker para {symbol}")

    first_key = list(result.keys())[0]
    ticker = result[first_key]
    return float(ticker['c'][0])


def fetch_kraken_order_book(symbol: str, limit: int = 100) -> dict:
    """Obtiene el libro de órdenes (depth) de Kraken:

    {'bids': [[price, qty], ...], 'asks': [[price, qty], ...]}.
    """
    pair = kraken_pair(symbol)
    resp = market_http_get(
        'kraken',
        f"{KRAKEN_BASE}/Depth",
        params={'pair': pair, 'count': limit},
        timeout=8,
        requests_module=requests,
    )
    data = resp.json()
    errors = data.get('error') or []
    if errors:
        raise ValueError(f"Kraken Depth error para {symbol}: {errors}")

    result = data.get('result', {})
    if not result:
        raise ValueError(f"Kraken no devolvió libro de órdenes para {symbol}")

    first_key = list(result.keys())[0]
    book = result[first_key]

    bids = sorted(book.get('bids', []), key=lambda x: float(x[0]), reverse=True)
    asks = sorted(book.get('asks', []), key=lambda x: float(x[0]))

    return {
        'bids': [[str(b[0]), str(b[1])] for b in bids],
        'asks': [[str(a[0]), str(a[1])] for a in asks],
    }


def fetch_kraken_trades(symbol: str, limit: int = 200) -> list:
    """Obtiene los últimos trades ejecutados de Kraken normalizados."""
    pair = kraken_pair(symbol)
    resp = market_http_get(
        'kraken',
        f"{KRAKEN_BASE}/Trades",
        params={'pair': pair, 'count': limit},
        timeout=8,
        requests_module=requests,
    )
    data = resp.json()
    errors = data.get('error') or []
    if errors:
        raise ValueError(f"Kraken Trades error para {symbol}: {errors}")

    result = data.get('result', {})
    pair_key = [k for k in result.keys() if k != 'last']
    if not pair_key:
        return []

    raw_trades = result[pair_key[0]]
    normalized = []
    for t in raw_trades:
        # [price, volume, time_sec, side ('b'/'s'), ordertype ('m'/'l'), misc]
        try:
            price = float(t[0])
            size = float(t[1])
            time_ms = int(float(t[2]) * 1000)
            side = 'buy' if str(t[3]).lower() == 'b' else 'sell'
            trade_id = str(t[6]) if len(t) > 6 else f"{time_ms}-{price}-{size}"
            normalized.append({
                'id': trade_id,
                'time': time_ms,
                'side': side,
                'price': price,
                'size': size,
            })
        except Exception:
            continue

    return normalized
