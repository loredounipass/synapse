"""Unit tests for Kraken market data adapter, fetchers, and order flow."""

import os
import sys
import unittest
from unittest.mock import patch, MagicMock

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services.data_fetchers.kraken import (
    kraken_pair,
    kraken_ws_pair,
    kraken_symbol_from_ws,
    fetch_kraken_klines,
    fetch_kraken_ticker_price,
    fetch_kraken_order_book,
    fetch_kraken_trades,
)
from services.data_fetchers.price_utils import (
    fetch_klines_and_volume,
    fetch_last_price,
)
from services.data_fetchers.coinbase_order_flow import (
    _normalize_kraken_trade,
    record_order_flow_trade,
    get_order_flow_trades,
)
from services.data_fetchers.coinbase_order_book import fetch_order_book_depth
from services.payload_builder import build_payload
from common.cache import get_trading_cached


class TestKrakenAdapter(unittest.TestCase):
    def test_pair_mapping(self):
        self.assertEqual(kraken_pair("BTCUSDT"), "XBTUSDT")
        self.assertEqual(kraken_pair("DOGEUSDT"), "XDGUSDT")
        self.assertEqual(kraken_pair("PEPEUSDT"), "PEPEUSD")
        self.assertEqual(kraken_pair("ETHUSDT"), "ETHUSDT")

    def test_ws_pair_mapping(self):
        self.assertEqual(kraken_ws_pair("BTCUSDT"), "XBT/USDT")
        self.assertEqual(kraken_ws_pair("ETHUSDT"), "ETH/USDT")
        self.assertEqual(kraken_ws_pair("DOGEUSDT"), "XDG/USDT")
        self.assertEqual(kraken_ws_pair("PEPEUSDT"), "PEPE/USD")

        self.assertEqual(kraken_symbol_from_ws("XBT/USDT"), "BTCUSDT")
        self.assertEqual(kraken_symbol_from_ws("ETH/USDT"), "ETHUSDT")
        self.assertEqual(kraken_symbol_from_ws("XDG/USDT"), "DOGEUSDT")
        self.assertEqual(kraken_symbol_from_ws("PEPE/USD"), "PEPEUSDT")

    def test_normalize_kraken_trade_tuple(self):
        # [price_str, vol_str, time_epoch_sec, side ('b'/'s'), ordertype ('m'/'l'), misc]
        raw_trade = ["60123.45", "0.5", "1700000000.123", "b", "l", ""]
        normalized = _normalize_kraken_trade(raw_trade)
        self.assertIsNotNone(normalized)
        self.assertEqual(normalized["price"], 60123.45)
        self.assertEqual(normalized["size"], 0.5)
        self.assertEqual(normalized["side"], "buy")
        self.assertEqual(normalized["makerSide"], "sell")
        self.assertEqual(normalized["time"], 1700000000123)

    def test_normalize_kraken_trade_dict(self):
        trade_dict = {"price": 1800.5, "size": 2.0, "time": 1700000000.5, "side": "s"}
        normalized = _normalize_kraken_trade(trade_dict)
        self.assertIsNotNone(normalized)
        self.assertEqual(normalized["price"], 1800.5)
        self.assertEqual(normalized["size"], 2.0)
        self.assertEqual(normalized["side"], "sell")
        self.assertEqual(normalized["makerSide"], "buy")

    @patch("services.data_fetchers.kraken.requests.get")
    def test_fetch_kraken_klines(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "error": [],
            "result": {
                "XBTUSDT": [
                    [1700000000, "60000", "60100", "59900", "60050", "60020", "10.5", 50],
                    [1700000900, "60050", "60200", "60000", "60150", "60100", "8.2", 40],
                ],
                "last": 1700000900,
            },
        }
        mock_get.return_value = mock_resp

        klines = fetch_kraken_klines("BTCUSDT", "15m")
        self.assertEqual(len(klines), 2)
        # Canonical format: [ts_ms, open, high, low, close, vol_base, close_time_ms, quote_vol, 0, '0', '0', '0']
        self.assertEqual(klines[0][0], 1700000000000)
        self.assertEqual(klines[0][1], "60000")
        self.assertEqual(klines[0][4], "60050")
        self.assertEqual(klines[0][5], "10.5")

    @patch("services.data_fetchers.kraken.requests.get")
    def test_fetch_kraken_ticker_price(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "error": [],
            "result": {
                "XBTUSDT": {
                    "c": ["60500.50", "0.01"],
                    "v": ["300.0", "500.0"],
                    "p": ["60200.0", "60300.0"],
                }
            },
        }
        mock_get.return_value = mock_resp

        price = fetch_kraken_ticker_price("BTCUSDT")
        self.assertEqual(price, 60500.50)

    @patch("services.data_fetchers.kraken.requests.get")
    def test_fetch_kraken_order_book(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "error": [],
            "result": {
                "XBTUSDT": {
                    "bids": [["60400.0", "1.5", 1700000000], ["60390.0", "2.0", 1700000000]],
                    "asks": [["60410.0", "1.2", 1700000000], ["60420.0", "3.0", 1700000000]],
                }
            },
        }
        mock_get.return_value = mock_resp

        book = fetch_kraken_order_book("BTCUSDT", limit=50)
        self.assertEqual(len(book["bids"]), 2)
        self.assertEqual(len(book["asks"]), 2)
        self.assertEqual(book["bids"][0][0], "60400.0")
        self.assertEqual(book["asks"][0][0], "60410.0")

    def test_payload_builder_with_kraken_provider(self):
        klines = [
            [i * 900000, 100 + i, 105 + i, 95 + i, 102 + i, 10, i * 900000 + 899999, 1020, 0, "0", "0", "0"]
            for i in range(100)
        ]
        payload = build_payload("BTCUSDT", "15m", "crypto", klines, 50000.0, "kraken")
        self.assertEqual(payload["provider"], "kraken")
        self.assertEqual(payload["symbol"], "BTCUSDT")
        self.assertIn("rsi", payload)
        self.assertIn("orderFlow", payload)
        self.assertEqual(payload["orderFlow"]["provider"], "kraken")

    def test_cache_validation_accepts_kraken(self):
        # get_trading_cached should not raise "Proveedor no soportado" for kraken
        dummy_fetch = lambda s, iv, m, p: {
            "symbol": s,
            "interval": iv,
            "provider": p,
            "market": m,
            "precio": 50000.0,
            "indicadores": {},
        }
        result = get_trading_cached("BTCUSDT", "15m", "crypto", fetch_fn=dummy_fetch, provider="kraken")
        self.assertEqual(result["provider"], "kraken")


if __name__ == "__main__":
    unittest.main()
