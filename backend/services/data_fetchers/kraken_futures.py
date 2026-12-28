"""Kraken Futures (Perpetuos Cripto): klines crudas, ticker, volumen 24h, depth y trades (REST).

Endpoint público de derivados de Kraken Futures sin autenticación.
Soporta contratos perpetuos lineales cotizados en USD (PF_XBTUSD, PF_ETHUSD, etc.).
"""

import time
import threading
import logging
from typing import Any, Dict, List, Optional
import requests

from services.data_fetchers.http_client import market_http_get

logger = logging.getLogger(__name__)

KRAKEN_FUTURES_CHARTS_BASE = "https://futures.kraken.com/api/charts/v1/trade"
KRAKEN_FUTURES_DERIVATIVES_BASE = "https://futures.kraken.com/derivatives/api/v3"

# Mapeo canónico de los 8 activos principales a sus contratos perpetuos en Kraken
KRAKEN_PERP_INSTRUMENTS = {
    'BTC-PERP': 'PF_XBTUSD',
    'ETH-PERP': 'PF_ETHUSD',
    'SOL-PERP': 'PF_SOLUSD',
    'BNB-PERP': 'PF_BNBUSD',
    'DOGE-PERP': 'PF_DOGEUSD',
    'XRP-PERP': 'PF_XRPUSD',
    'SHIB-PERP': 'PF_SHIBUSD',
    'PEPE-PERP': 'PF_PEPEUSD',
}

# Nombres canónicos de presentación en la interfaz
KRAKEN_PERP_DISPLAY_NAMES = {
    'BTC-PERP': 'BTC Perp',
    'ETH-PERP': 'ETH Perp',
    'SOL-PERP': 'SOL Perp',
    'BNB-PERP': 'BNB Perp',
    'DOGE-PERP': 'DOGE Perp',
    'XRP-PERP': 'XRP Perp',
    'SHIB-PERP': 'SHIB Perp',
    'PEPE-PERP': 'PEPE Perp',
}

# Inverso: de Instrument ID de Kraken al símbolo canónico de Synapse
INSTRUMENT_TO_CANONICAL = {v: k for k, v in KRAKEN_PERP_INSTRUMENTS.items()}

# Resoluciones soportadas por la API de velas de Kraken Futures
KRAKEN_FUTURES_INTERVALS = {
    '1m': '1m',
    '5m': '5m',
    '15m': '15m',
    '30m': '30m',
    '1h': '1h',
    '4h': '4h',
    '1d': '1d',
}

INTERVAL_MINUTES = {
    '1m': 1,
    '5m': 5,
    '15m': 15,
    '30m': 30,
    '1h': 60,
    '4h': 240,
    '1d': 1440,
}


def to_kraken_futures_symbol(symbol: str) -> str:
    """Normaliza cualquier variante de símbolo al Instrument ID oficial de Kraken Futures (ej: 'PF_ETHUSD').

    Acepta: 'ETH-PERP', 'ETHUSDT', 'ETH', 'PF_ETHUSD'.
    """
    s = symbol.upper().strip()
    if s in KRAKEN_PERP_INSTRUMENTS:
        return KRAKEN_PERP_INSTRUMENTS[s]
    if s in INSTRUMENT_TO_CANONICAL:
        return s

    # Si viene con sufijo USDT o USD
    clean = s
    if clean.endswith('USDT'):
        clean = clean[:-4]
    elif clean.endswith('USD'):
        clean = clean[:-3]
    elif clean.endswith('-PERP'):
        clean = clean[:-5]

    # Reemplazar BTC por XBT según convención de futuros
    if clean == 'BTC':
        clean = 'XBT'

    target_key = f"{'BTC' if clean == 'XBT' else clean}-PERP"
    if target_key in KRAKEN_PERP_INSTRUMENTS:
        return KRAKEN_PERP_INSTRUMENTS[target_key]

    return f"PF_{clean}USD"


def to_canonical_perp_symbol(instrument_id: str) -> str:
    """Convierte el Instrument ID de Kraken (ej: 'PF_ETHUSD') al símbolo canónico de Synapse (ej: 'ETH-PERP')."""
    s = instrument_id.upper().strip()
    if s in INSTRUMENT_TO_CANONICAL:
        return INSTRUMENT_TO_CANONICAL[s]
    if s.startswith('PF_') and s.endswith('USD'):
        base = s[3:-3]
        if base == 'XBT':
            base = 'BTC'
        return f"{base}-PERP"
    return s


def is_kraken_futures_symbol(symbol: str) -> bool:
    """Detecta si un símbolo corresponde a un contrato de futuros perpetuos de Kraken."""
    s = str(symbol).upper().strip()
    return (
        s in KRAKEN_PERP_INSTRUMENTS
        or s in INSTRUMENT_TO_CANONICAL
        or s.endswith('-PERP')
        or s.startswith('PF_')
    )


def fetch_kraken_futures_klines(symbol: str, interval_str: str = '15m') -> list:
    """Obtiene velas históricas de Kraken Futures y las normaliza al formato canónico:

    [ts_ms, open_str, high_str, low_str, close_str, vol_base_str, close_time_ms, quote_vol_str, 0, '0', '0', '0']
    """
    instrument_id = to_kraken_futures_symbol(symbol)
    res = KRAKEN_FUTURES_INTERVALS.get(interval_str, '15m')
    mins = INTERVAL_MINUTES.get(interval_str, 15)
    gran_ms = mins * 60 * 1000

    url = f"{KRAKEN_FUTURES_CHARTS_BASE}/{instrument_id}/{res}"
    resp = market_http_get(
        'kraken',
        url,
        timeout=10,
        requests_module=requests,
    )
    data = resp.json()

    raw_candles = data.get('candles', [])
    if not raw_candles:
        raise ValueError(f"Kraken Futures no devolvió velas para {symbol} ({instrument_id})")

    # Ordenar cronológicamente (más antiguo al más reciente)
    raw_candles.sort(key=lambda c: int(c.get('time', 0)))

    klines = []
    for c in raw_candles:
        # Estructura: {"time": 1795309200000, "open": "1681.2", "high": "1682.0", "low": "1679.8", "close": "1681.2", "volume": "19.02900000"}
        ts_ms = int(c['time'])
        o = str(c.get('open', '0'))
        h = str(c.get('high', '0'))
        l = str(c.get('low', '0'))
        cl = str(c.get('close', '0'))
        vol_base = str(c.get('volume', '0'))
        close_time_ms = ts_ms + gran_ms - 1

        try:
            quote_vol = f"{float(vol_base) * float(cl):.4f}"
        except (ValueError, TypeError):
            quote_vol = "0.0"

        klines.append([
            ts_ms,
            o,
            h,
            l,
            cl,
            vol_base,
            close_time_ms,
            quote_vol,
            0,
            '0',
            '0',
            '0',
        ])

    return klines


def fetch_kraken_futures_ticker(symbol: str) -> Dict[str, Any]:
    """Obtiene datos de ticker, precio actual (mark / last / index), funding rate y volumen 24h."""
    instrument_id = to_kraken_futures_symbol(symbol)
    url = f"{KRAKEN_FUTURES_DERIVATIVES_BASE}/tickers"
    resp = market_http_get(
        'kraken',
        url,
        timeout=10,
        requests_module=requests,
    )
    data = resp.json()

    tickers = data.get('tickers', [])
    for t in tickers:
        if t.get('symbol') == instrument_id:
            last_px = float(t.get('last') or t.get('markPrice') or 0.0)
            vol_base = float(t.get('vol24h') or 0.0)
            vol_quote = float(t.get('volumeQuote') or (vol_base * last_px))
            return {
                'symbol': to_canonical_perp_symbol(instrument_id),
                'instrument_id': instrument_id,
                'price': last_px,
                'mark_price': float(t.get('markPrice') or last_px),
                'index_price': float(t.get('indexPrice') or last_px),
                'bid': float(t.get('bid') or last_px),
                'ask': float(t.get('ask') or last_px),
                'vol_24h_base': vol_base,
                'vol_24h_quote': vol_quote,
                'funding_rate': float(t.get('fundingRate') or 0.0),
                'open_interest': float(t.get('openInterest') or 0.0),
                'change_24h': float(t.get('change24h') or 0.0),
            }

    raise ValueError(f"No se encontró ticker de Kraken Futures para {symbol} ({instrument_id})")


def fetch_kraken_futures_last_price(symbol: str) -> float:
    """Obtiene el último precio spot/mark del contrato perpetuo."""
    ticker = fetch_kraken_futures_ticker(symbol)
    return ticker['price']


# ─────────────────────────────────────────────────────────────────────────────
# Derivados en vivo (Open Interest, Funding, Mark/Index) con caché corta.
# El ticker de Kraken Futures YA reporta estos campos; antes se descartaban
# (solo se usaba el volumen 24h). Se cachean 30 s para no martillar el API
# en cada recálculo de payload.
# ─────────────────────────────────────────────────────────────────────────────
DERIVATIVES_CACHE_TTL_SECONDS = 30.0
_derivatives_cache: Dict[str, Dict[str, Any]] = {}
_derivatives_lock = threading.Lock()


def fetch_perp_derivatives(symbol: str) -> Dict[str, Any]:
    """OI + funding + mark/index del contrato perpetuo (dato crudo del ticker).

    Honestidad de unidades: `fundingRate` es el decimal TAL CUAL lo reporta el
    ticker del exchange. La API NO informa el intervalo de funding de este
    endpoint, por lo que NO se anualiza ni se convierte: quien lo consuma
    para costos debe conocer el intervalo real del contrato y declararlo.
    """
    instrument_id = to_kraken_futures_symbol(symbol)
    now = time.time()
    with _derivatives_lock:
        cached = _derivatives_cache.get(instrument_id)
        if cached and (now - float(cached.get('_fetchedAt', 0))) <= DERIVATIVES_CACHE_TTL_SECONDS:
            return {k: v for k, v in cached.items() if not k.startswith('_')}

    ticker = fetch_kraken_futures_ticker(symbol)
    payload = {
        'openInterest': ticker.get('open_interest'),
        'fundingRate': ticker.get('funding_rate'),
        'markPrice': ticker.get('mark_price'),
        'indexPrice': ticker.get('index_price'),
        'source': 'kraken_futures_ticker',
        'fundingNote': (
            'Tasa decimal CRUDA tal cual la reporta el ticker del exchange; el '
            'endpoint no informa el intervalo de funding (comúnmente 8h): no '
            'anualizar ni convertir sin verificar el intervalo del contrato.'
        ),
        'fetchedAt': now,
    }
    with _derivatives_lock:
        _derivatives_cache[instrument_id] = {**payload, '_fetchedAt': now}
    return payload


def fetch_kraken_futures_order_book(symbol: str, limit: int = 100) -> Dict[str, Any]:
    """Obtiene el libro de órdenes (depth) de Kraken Futures normalizado a {bids: [...], asks: [...]}."""
    instrument_id = to_kraken_futures_symbol(symbol)
    url = f"{KRAKEN_FUTURES_DERIVATIVES_BASE}/orderbook"
    resp = market_http_get(
        'kraken',
        url,
        params={'symbol': instrument_id},
        timeout=10,
        requests_module=requests,
    )
    data = resp.json()

    book = data.get('orderBook', {})
    bids_raw = book.get('bids', [])
    asks_raw = book.get('asks', [])

    # Formato de Kraken Futures: [price, size]
    # Kraken Futures envía bids en orden ascendente (desde precios bajos hasta el mejor bid).
    # Por tanto, se parsean todos y se ordenan ANTES de truncar con limit.
    bids = [[float(b[0]), float(b[1])] for b in bids_raw if len(b) >= 2]
    asks = [[float(a[0]), float(a[1])] for a in asks_raw if len(a) >= 2]

    # Ordenar bids descendente (mayor a menor: mejor bid primero)
    bids.sort(key=lambda x: x[0], reverse=True)
    # Ordenar asks ascendente (menor a mayor: mejor ask primero)
    asks.sort(key=lambda x: x[0])

    if limit and limit > 0:
        bids = bids[:limit]
        asks = asks[:limit]

    return {
        'bids': bids,
        'asks': asks,
        'timestamp': int(time.time() * 1000),
    }


def fetch_kraken_futures_trades(symbol: str, limit: int = 100) -> List[Dict[str, Any]]:
    """Obtiene los últimos trades ejecutados (order flow) normalizados:

    [{'id': str, 'price': float, 'size': float, 'side': 'buy'|'sell', 'time': int_ms, 'makerSide': 'sell'|'buy'}]
    """
    instrument_id = to_kraken_futures_symbol(symbol)
    url = f"{KRAKEN_FUTURES_DERIVATIVES_BASE}/history"
    resp = market_http_get(
        'kraken',
        url,
        params={'symbol': instrument_id},
        timeout=10,
        requests_module=requests,
    )
    data = resp.json()

    history = data.get('history', [])
    trades = []
    for item in history[:limit]:
        # Formato de Kraken Futures:
        # {'time': '2026-11-22T01:05:00.000Z', 'trade_id': 12345, 'price': 1681.2, 'size': 2.5, 'side': 'buy', 'type': 'fill'}
        try:
            px = float(item.get('price', 0))
            sz = float(item.get('size', 0))
            raw_side = str(item.get('side', '')).lower()
            side = 'buy' if 'buy' in raw_side else 'sell'
            maker_side = 'sell' if side == 'buy' else 'buy'

            # Parsear time ISO a timestamp ms si viene como string
            t_str = item.get('time', '')
            t_ms = int(time.time() * 1000)
            if isinstance(t_str, (int, float)):
                t_ms = int(t_str)
            elif t_str:
                try:
                    import datetime
                    # Parse ISO 8601
                    clean_ts = t_str.replace('Z', '+00:00')
                    dt = datetime.datetime.fromisoformat(clean_ts)
                    t_ms = int(dt.timestamp() * 1000)
                except Exception:
                    pass

            trades.append({
                'id': str(item.get('trade_id') or item.get('uid') or f"fut-{t_ms}-{px}"),
                'price': px,
                'size': sz,
                'side': side,
                'makerSide': maker_side,
                'time': t_ms,
            })
        except Exception as e:
            logger.debug(f"[KrakenFutures] Error normalizando trade: {e}")
            continue

    return trades
