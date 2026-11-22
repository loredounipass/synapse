"""Unit tests for Kraken Futures (Perpetuals) data fetcher adapter."""

import os
import sys
import unittest
from unittest.mock import patch, MagicMock

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services.data_fetchers.kraken_futures import (
    to_kraken_futures_symbol,
    to_canonical_perp_symbol,
    fetch_kraken_futures_klines,
    fetch_kraken_futures_ticker,
    fetch_kraken_futures_order_book,
    fetch_kraken_futures_trades,
    KRAKEN_PERP_INSTRUMENTS,
    KRAKEN_PERP_DISPLAY_NAMES,
)
from services.payload_builder import build_payload


class TestKrakenFuturesAdapter(unittest.TestCase):
    def test_all_eight_assets_mapped(self):
        expected_instruments = {
            'BTC-PERP': 'PF_XBTUSD',
            'ETH-PERP': 'PF_ETHUSD',
            'SOL-PERP': 'PF_SOLUSD',
            'BNB-PERP': 'PF_BNBUSD',
            'DOGE-PERP': 'PF_DOGEUSD',
            'XRP-PERP': 'PF_XRPUSD',
            'SHIB-PERP': 'PF_SHIBUSD',
            'PEPE-PERP': 'PF_PEPEUSD',
        }
        for syn_sym, krak_id in expected_instruments.items():
            with self.subTest(symbol=syn_sym):
                self.assertEqual(to_kraken_futures_symbol(syn_sym), krak_id)
                self.assertEqual(to_canonical_perp_symbol(krak_id), syn_sym)

    def test_flexible_symbol_normalization(self):
        # Users or internal callers might pass BTCUSDT, ETH, or PF_ETHUSD
        self.assertEqual(to_kraken_futures_symbol('BTCUSDT'), 'PF_XBTUSD')
        self.assertEqual(to_kraken_futures_symbol('ETHUSDT'), 'PF_ETHUSD')
        self.assertEqual(to_kraken_futures_symbol('SOL'), 'PF_SOLUSD')
        self.assertEqual(to_kraken_futures_symbol('PF_ETHUSD'), 'PF_ETHUSD')

    @patch('services.data_fetchers.kraken_futures.requests.get')
    def test_fetch_kraken_futures_klines(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            'candles': [
                {
                    'time': 1700000000000,
                    'open': '1680.0',
                    'high': '1685.0',
                    'low': '1678.0',
                    'close': '1682.5',
                    'volume': '25.5',
                },
                {
                    'time': 1700000900000,
                    'open': '1682.5',
                    'high': '1690.0',
                    'low': '1681.0',
                    'close': '1688.0',
                    'volume': '30.2',
                },
            ]
        }
        mock_get.return_value = mock_resp

        klines = fetch_kraken_futures_klines('ETH-PERP', '15m')
        self.assertEqual(len(klines), 2)

        # Canonical kline format check:
        # [ts_ms, open, high, low, close, vol_base, close_time_ms, quote_vol, ...]
        self.assertEqual(klines[0][0], 1700000000000)
        self.assertEqual(klines[0][1], '1680.0')
        self.assertEqual(klines[0][2], '1685.0')
        self.assertEqual(klines[0][3], '1678.0')
        self.assertEqual(klines[0][4], '1682.5')
        self.assertEqual(klines[0][5], '25.5')
        # Quote volume = 25.5 * 1682.5 = 42903.75
        self.assertAlmostEqual(float(klines[0][7]), 25.5 * 1682.5, places=2)

    @patch('services.data_fetchers.kraken_futures.requests.get')
    def test_fetch_kraken_futures_ticker(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            'tickers': [
                {
                    'symbol': 'PF_ETHUSD',
                    'last': 1681.5,
                    'markPrice': 1681.3,
                    'indexPrice': 1681.2,
                    'bid': 1681.4,
                    'ask': 1681.6,
                    'vol24h': 145000.0,
                    'fundingRate': 0.0001,
                    'openInterest': 33000.0,
                    'change24h': 2.5,
                }
            ]
        }
        mock_get.return_value = mock_resp

        t = fetch_kraken_futures_ticker('ETH-PERP')
        self.assertEqual(t['symbol'], 'ETH-PERP')
        self.assertEqual(t['instrument_id'], 'PF_ETHUSD')
        self.assertEqual(t['price'], 1681.5)
        self.assertEqual(t['mark_price'], 1681.3)
        self.assertEqual(t['funding_rate'], 0.0001)

    @patch('services.data_fetchers.kraken_futures.requests.get')
    def test_fetch_kraken_futures_order_book(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            'orderBook': {
                'bids': [[1680.0, 5.0], [1679.5, 10.0], [1680.5, 2.0]],
                'asks': [[1681.0, 3.0], [1682.0, 8.0], [1681.5, 4.0]],
            }
        }
        mock_get.return_value = mock_resp

        ob = fetch_kraken_futures_order_book('ETH-PERP')
        # Bids must be sorted descending: 1680.5, 1680.0, 1679.5
        self.assertEqual(ob['bids'][0][0], 1680.5)
        self.assertEqual(ob['bids'][1][0], 1680.0)
        self.assertEqual(ob['bids'][2][0], 1679.5)

        # Asks must be sorted ascending: 1681.0, 1681.5, 1682.0
        self.assertEqual(ob['asks'][0][0], 1681.0)
        self.assertEqual(ob['asks'][1][0], 1681.5)
        self.assertEqual(ob['asks'][2][0], 1682.0)

    @patch('services.data_fetchers.kraken_futures.requests.get')
    def test_fetch_kraken_futures_trades(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            'history': [
                {
                    'uid': 'tr-1',
                    'price': 1681.5,
                    'size': 2.0,
                    'side': 'buy',
                    'time': '2026-11-22T01:00:00.000Z',
                },
                {
                    'uid': 'tr-2',
                    'price': 1681.0,
                    'size': 1.5,
                    'side': 'sell',
                    'time': '2026-11-22T01:01:00.000Z',
                },
            ]
        }
        mock_get.return_value = mock_resp

        trades = fetch_kraken_futures_trades('ETH-PERP')
        self.assertEqual(len(trades), 2)
        self.assertEqual(trades[0]['id'], 'tr-1')
        self.assertEqual(trades[0]['price'], 1681.5)
        self.assertEqual(trades[0]['side'], 'buy')
        self.assertEqual(trades[0]['makerSide'], 'sell')
        self.assertEqual(trades[1]['side'], 'sell')
        self.assertEqual(trades[1]['makerSide'], 'buy')

    def test_payload_builder_with_kraken_futures_candles(self):
        # Generate 40 synthetic candles to verify build_payload compatibility
        base_time = 1700000000000
        interval_ms = 15 * 60 * 1000
        klines = []
        for i in range(40):
            t = base_time + i * interval_ms
            p = 1680.0 + i * 0.5
            klines.append([
                t,
                str(p),
                str(p + 1.0),
                str(p - 1.0),
                str(p + 0.2),
                '10.0',
                t + interval_ms - 1,
                str(10.0 * p),
                0, '0', '0', '0',
            ])

        payload = build_payload(
            symbol='ETH-PERP',
            interval_str='15m',
            market='crypto_perp',
            klines=klines,
            vol_24h=500000.0,
            provider='kraken',
        )

        self.assertEqual(payload['symbol'], 'ETH-PERP')
        self.assertEqual(payload['market'], 'crypto_perp')
        self.assertEqual(payload['provider'], 'kraken')
        self.assertIsNotNone(payload['rsi'])
        self.assertIsNotNone(payload['macdValue'])
        self.assertIsNotNone(payload['vpvr'])
        self.assertEqual(payload['vpvr']['num_rows'], 24)
        self.assertIsNotNone(payload['pivot'])


if __name__ == '__main__':
    unittest.main()
