"""Stream en tiempo real de Kraken Futures (WebSocket público v1, sin autenticación).

Sigue el patrón de kraken_stream (Spot):
- Siembra las velas iniciales con fetch_klines_vol.
- Los trades en tiempo real del canal `trade` alimentan la vela viva y el tape de order flow.
- El canal `ticker` mantiene el volumen cotizado de 24 horas.
- Recalcula los payloads para las salas con suscriptores (`crypto_perp:kraken:<symbol>:<interval>`).

Endpoint: wss://futures.kraken.com/ws/v1
Formato de mensajes distinto a Spot: dicts planos con 'feed' en vez de arrays.
"""

import threading
import logging
import time
import json

import websocket

from services.data_fetchers.kraken_futures import (
    KRAKEN_PERP_INSTRUMENTS,
    INSTRUMENT_TO_CANONICAL,
    to_canonical_perp_symbol,
)

logger = logging.getLogger(__name__)

# Gap entre recálculos por sala: fuente única en gateways/stream_config.py
# (configurable vía STREAM_MIN_RECOMPUTE_GAP en .env; default 1.0 s).
from gateways.stream_config import MIN_RECOMPUTE_GAP

MAX_BARS = 2000
BASE_RECONNECT = 2
MAX_RECONNECT = 60
PING_KEEPALIVE = 20

STREAM_URL = 'wss://futures.kraken.com/ws/v1'

INTERVAL_SECONDS = {
    '1m': 60,
    '5m': 300,
    '15m': 900,
    '30m': 1800,
    '1h': 3600,
    '4h': 14400,
    '6h': 21600,
    '1d': 86400,
}


class KrakenFuturesStreamThread:
    def __init__(self, socketio, hooks, symbols, intervals):
        self.socketio = socketio
        self.hooks = hooks
        self.symbols = symbols          # ['BTC-PERP', 'ETH-PERP', ...]
        self.intervals = intervals
        # Instrument IDs para suscripcion WS: ['PF_XBTUSD', 'PF_ETHUSD', ...]
        self.product_ids = [KRAKEN_PERP_INSTRUMENTS[s] for s in symbols if s in KRAKEN_PERP_INSTRUMENTS]
        self.store = {}
        self.store_lock = threading.Lock()
        self.seeding = set()
        self.seeding_lock = threading.Lock()
        self.last_recompute = {}
        self.last_emitted = {}
        self.running = True

    def _get_bars(self, symbol, interval):
        with self.store_lock:
            return self.store.get(symbol, {}).get(interval)

    def _seed_background(self, symbol, interval):
        try:
            klines, vol_24h = self.hooks['fetch_klines_vol'](symbol, interval, 'crypto_perp')
            if klines and len(klines) > 0:
                bars = [
                    [int(k[0]), float(k[1]), float(k[2]), float(k[3]),
                     float(k[4]), float(k[5]), int(k[0]), float(k[7])]
                    for k in klines
                ]
                with self.store_lock:
                    self.store.setdefault(symbol, {})[interval] = bars
                if vol_24h is not None:
                    self.hooks['update_ticker'](symbol, vol_24h)
        except Exception as e:
            logger.warning(f"[FuturesStream] seed fallo para Kraken Futures {symbol} {interval}: {e}")
        finally:
            with self.seeding_lock:
                self.seeding.discard((symbol, interval))

    def ensure_seeded(self, symbol, interval):
        bars = self._get_bars(symbol, interval)
        if bars and len(bars) > 0:
            return bars

        with self.seeding_lock:
            if (symbol, interval) not in self.seeding:
                self.seeding.add((symbol, interval))
                threading.Thread(target=self._seed_background, args=(symbol, interval), daemon=True).start()

        return None

    def handle_ticker(self, msg):
        """Formato Futures ticker: dict plano con product_id, last, bid, ask, volume, volumeQuote, etc."""
        product_id = msg.get('product_id', '')
        canonical = to_canonical_perp_symbol(product_id)
        if canonical not in self.symbols:
            return
        try:
            last_px = float(msg.get('last') or msg.get('markPrice') or 0)
            vol_quote = float(msg.get('volumeQuote') or 0)
            vol_base = float(msg.get('volume') or 0)
            if vol_quote <= 0 and vol_base > 0 and last_px > 0:
                vol_quote = vol_base * last_px
            if vol_quote > 0:
                self.hooks['update_ticker'](canonical, vol_quote)
        except Exception as e:
            logger.warning(f"[FuturesStream] ticker update fallo para {canonical}: {e}")

    def apply_trade(self, bars, bucket_ms, price, size):
        """Aplica un trade a la vela viva (mismo bucket) o abre una nueva."""
        if bars and bars[-1][0] == bucket_ms:
            last = bars[-1]
            last[2] = max(last[2], price)
            last[3] = min(last[3], price)
            last[4] = price
            last[5] += size
            last[7] += size * price
        elif bars and bucket_ms > bars[-1][0]:
            bars.append([bucket_ms, price, price, price, price, size, bucket_ms, size * price])
            if len(bars) > MAX_BARS:
                del bars[0]

    def handle_trade(self, msg):
        """Formato Futures trade: {feed:'trade', product_id, side, price, qty, time, uid}."""
        product_id = msg.get('product_id', '')
        canonical = to_canonical_perp_symbol(product_id)
        if canonical not in self.symbols:
            return

        try:
            price = float(msg.get('price', 0))
            size = float(msg.get('qty', 0))
            ts_raw = msg.get('time', 0)
            # time puede ser ms (int) o segundos (float)
            if isinstance(ts_raw, (int, float)):
                ts = float(ts_raw)
                if ts > 1e12:
                    ts = ts / 1000.0  # ms -> s
            else:
                ts = time.time()
        except (ValueError, TypeError):
            return

        # Registrar trade en el tape de order flow
        trade_record = {
            'id': str(msg.get('uid', '')),
            'time': int(ts * 1000),
            'side': str(msg.get('side', 'buy')).lower(),
            'price': price,
            'size': size,
        }
        try:
            self.hooks['record_trade'](canonical, trade_record)
        except Exception:
            pass

        for interval in self.intervals:
            room = f'crypto_perp:kraken:{canonical}:{interval}'
            if not self.hooks['has_subscribers'](room):
                continue

            bars = self.ensure_seeded(canonical, interval)
            if not bars:
                continue

            iv_sec = INTERVAL_SECONDS.get(interval, 900)
            bucket_ms = int(ts // iv_sec) * iv_sec * 1000
            with self.store_lock:
                self.apply_trade(bars, bucket_ms, price, size)

            now = time.time()
            last = self.last_recompute.get(room, 0)
            if now - last < MIN_RECOMPUTE_GAP:
                continue
            self.last_recompute[room] = now

            try:
                vol_24h = self.hooks['get_vol_24h'](canonical)
            except Exception:
                vol_24h = None

            try:
                payload = self.hooks['build_payload'](
                    canonical, interval, 'crypto_perp', list(bars), vol_24h, 'kraken'
                )
            except Exception as e:
                logger.warning(f"[FuturesStream] build_payload fallo para {room}: {e}")
                continue

            self.hooks['store_payload'](
                f'crypto_perp:kraken:{canonical}_{interval}', payload
            )

            sig = json.dumps(payload, sort_keys=True, default=str)
            if self.last_emitted.get(room) == sig:
                continue
            self.last_emitted[room] = sig
            try:
                self.socketio.emit('trading_data_update', payload, room=room)
            except Exception as e:
                logger.warning(f"[FuturesStream] emit fallo para {room}: {e}")

    def handle_trades_snapshot(self, msg):
        """Formato Futures trade_snapshot: {feed:'trade_snapshot', product_id, trades:[...]}."""
        trades = msg.get('trades', [])
        product_id = msg.get('product_id', '')
        for t in trades:
            # Re-armar como trade individual
            trade_msg = {
                'feed': 'trade',
                'product_id': product_id,
                'side': t.get('side', 'buy'),
                'price': t.get('price', 0),
                'qty': t.get('qty', 0),
                'time': t.get('time', 0),
                'uid': t.get('uid', ''),
            }
            self.handle_trade(trade_msg)

    def run(self):
        logger.info("[FuturesStream] Hilo de streaming de Kraken Futures iniciado.")
        backoff = BASE_RECONNECT
        while self.running:
            ws = None
            try:
                ws = websocket.WebSocket()
                ws.connect(STREAM_URL, timeout=20)
                ws.settimeout(PING_KEEPALIVE + 10)

                # Suscribir a ticker
                ws.send(json.dumps({
                    'event': 'subscribe',
                    'feed': 'ticker',
                    'product_ids': self.product_ids,
                }))
                # Suscribir a trades
                ws.send(json.dumps({
                    'event': 'subscribe',
                    'feed': 'trade',
                    'product_ids': self.product_ids,
                }))
                logger.info(f"[FuturesStream] Conectado a Kraken Futures WS ({len(self.product_ids)} contratos, ticker+trade).")
                backoff = BASE_RECONNECT

                while self.running:
                    raw = ws.recv()
                    if not raw:
                        continue
                    try:
                        msg = json.loads(raw)
                    except Exception:
                        continue

                    if not isinstance(msg, dict):
                        continue

                    feed = msg.get('feed', '')
                    event = msg.get('event', '')

                    # Mensajes de control
                    if event == 'info' or event == 'subscribed':
                        logger.debug(f"[FuturesStream] {event}: {msg}")
                        continue
                    if event == 'error':
                        logger.warning(f"[FuturesStream] error de Kraken Futures WS: {msg}")
                        continue

                    # Heartbeat (Futures usa 'feed': 'heartbeat')
                    if feed == 'heartbeat':
                        continue

                    # Ticker snapshot y updates
                    if feed == 'ticker' or feed == 'ticker_snapshot':
                        self.handle_ticker(msg)
                    elif feed == 'trade':
                        self.handle_trade(msg)
                    elif feed == 'trade_snapshot':
                        self.handle_trades_snapshot(msg)

            except Exception as e:
                logger.warning(f"[FuturesStream] desconexion/error en Kraken Futures WS: {e}")
            finally:
                try:
                    if ws:
                        ws.close()
                except Exception:
                    pass
            time.sleep(backoff)
            backoff = min(backoff * 2, MAX_RECONNECT)


def init_kraken_futures_stream(socketio, hooks, symbols, intervals):
    thread = KrakenFuturesStreamThread(socketio, hooks, symbols, intervals)
    t = threading.Thread(target=thread.run, daemon=True)
    t.start()
    return thread
