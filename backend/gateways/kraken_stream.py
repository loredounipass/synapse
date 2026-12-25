"""Stream en tiempo real de Kraken (WebSocket público v1, sin autenticación).

Sigue el patrón de coinbase_stream y binance_stream:
- Siembra las velas iniciales con fetch_klines_vol.
- Los trades en tiempo real del canal `trade` alimentan la vela viva y el tape de order flow.
- El canal `ticker` mantiene el volumen cotizado de 24 horas y el vwap.
- Recalcula los payloads para las salas con suscriptores (`crypto:kraken:<symbol>:<interval>`).
"""

import threading
import logging
import time
import json

import websocket

from services.data_fetchers.kraken import kraken_ws_pair, kraken_symbol_from_ws

logger = logging.getLogger(__name__)

# Gap entre recálculos por sala: fuente única en gateways/stream_config.py
# (configurable vía STREAM_MIN_RECOMPUTE_GAP en .env; default 1.0 s).
from gateways.stream_config import MIN_RECOMPUTE_GAP

MAX_BARS = 2000
BASE_RECONNECT = 2
MAX_RECONNECT = 60
PING_KEEPALIVE = 20

STREAM_URL = 'wss://ws.kraken.com'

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


class KrakenStreamThread:
    def __init__(self, socketio, hooks, symbols, intervals):
        self.socketio = socketio
        self.hooks = hooks
        self.symbols = symbols
        self.intervals = intervals
        self.ws_pairs = [kraken_ws_pair(s) for s in symbols]
        self.pair_to_symbol = {kraken_ws_pair(s): s for s in symbols}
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
            klines, vol_24h = self.hooks['fetch_klines_vol'](symbol, interval, 'crypto')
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
            logger.warning(f"[Stream] seed fallo para Kraken {symbol} {interval}: {e}")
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

    def handle_ticker(self, pair, data):
        symbol = self.pair_to_symbol.get(pair) or kraken_symbol_from_ws(pair)
        if not symbol or not isinstance(data, dict):
            return
        try:
            price = float(data.get('c', [0])[0])
            vol_24h = float(data.get('v', [0, 0])[1])
            vwap_24h = float(data.get('p', [0, 0])[1])
            if vol_24h > 0:
                quote_vol = vol_24h * (vwap_24h if vwap_24h > 0 else price)
                self.hooks['update_ticker'](symbol, quote_vol)
        except Exception as e:
            logger.warning(f"[Stream] ticker update fallo para Kraken {symbol}: {e}")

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

    def handle_trade(self, pair, trades):
        symbol = self.pair_to_symbol.get(pair) or kraken_symbol_from_ws(pair)
        if not symbol or not isinstance(trades, list):
            return

        for t in trades:
            try:
                price = float(t[0])
                size = float(t[1])
                ts = float(t[2])
            except (IndexError, ValueError, TypeError):
                continue

            self.hooks['record_trade'](symbol, t)

            for interval in self.intervals:
                room = f'crypto:kraken:{symbol}:{interval}'
                if not self.hooks['has_subscribers'](room):
                    continue

                bars = self.ensure_seeded(symbol, interval)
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
                    vol_24h = self.hooks['get_vol_24h'](symbol)
                except Exception:
                    vol_24h = None

                try:
                    payload = self.hooks['build_payload'](
                        symbol, interval, 'crypto', list(bars), vol_24h, 'kraken'
                    )
                except Exception as e:
                    logger.warning(f"[Stream] build_payload fallo para Kraken {room}: {e}")
                    continue

                self.hooks['store_payload'](
                    f'crypto:kraken:{symbol}_{interval}', payload
                )

                sig = json.dumps(payload, sort_keys=True, default=str)
                if self.last_emitted.get(room) == sig:
                    continue
                self.last_emitted[room] = sig
                try:
                    self.socketio.emit('trading_data_update', payload, room=room)
                except Exception as e:
                    logger.warning(f"[Stream] emit fallo para Kraken {room}: {e}")

    def run(self):
        logger.info("[Stream] Hilo de streaming de Kraken iniciado.")
        backoff = BASE_RECONNECT
        while self.running:
            ws = None
            try:
                ws = websocket.WebSocket()
                ws.connect(STREAM_URL, timeout=20)
                ws.settimeout(PING_KEEPALIVE + 10)

                ws.send(json.dumps({
                    'event': 'subscribe',
                    'pair': self.ws_pairs,
                    'subscription': {'name': 'ticker'},
                }))
                ws.send(json.dumps({
                    'event': 'subscribe',
                    'pair': self.ws_pairs,
                    'subscription': {'name': 'trade'},
                }))
                logger.info(f"[Stream] Conectado a Kraken WS ({len(self.ws_pairs)} pares, ticker+trade).")
                backoff = BASE_RECONNECT

                while self.running:
                    raw = ws.recv()
                    if not raw:
                        continue
                    try:
                        msg = json.loads(raw)
                    except Exception:
                        continue

                    if isinstance(msg, dict):
                        event = msg.get('event')
                        if event == 'heartbeat':
                            continue
                        elif event == 'subscriptionStatus':
                            if msg.get('status') == 'error':
                                logger.warning(f"[Stream] Kraken WS subscription error: {msg.get('errorMessage')} ({msg.get('pair')})")
                        elif event == 'error':
                            logger.warning(f"[Stream] error de Kraken WS: {msg}")
                    elif isinstance(msg, list) and len(msg) >= 4:
                        channel_name = msg[-2]
                        pair = msg[-1]
                        if channel_name == 'ticker':
                            combined = {}
                            for item in msg[1:-2]:
                                if isinstance(item, dict):
                                    combined.update(item)
                            self.handle_ticker(pair, combined)
                        elif channel_name == 'trade':
                            self.handle_trade(pair, msg[1])
            except Exception as e:
                logger.warning(f"[Stream] desconexion/error en Kraken WS: {e}")
            finally:
                try:
                    if ws:
                        ws.close()
                except Exception:
                    pass
            time.sleep(backoff)
            backoff = min(backoff * 2, MAX_RECONNECT)


def init_kraken_stream(socketio, hooks, symbols, intervals):
    thread = KrakenStreamThread(socketio, hooks, symbols, intervals)
    t = threading.Thread(target=thread.run, daemon=True)
    t.start()
    return thread
