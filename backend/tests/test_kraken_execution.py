"""Pruebas del cliente y dominios de la capa de ejecución Kraken.

El transporte HTTP (`kraken_private_post`) se mockea en cada módulo de dominio
para probar parsing, mapeo de estados y normalización de errores sin red.
"""

import unittest
from unittest.mock import patch

from services.kraken_execution.kraken_errors import (
    KrakenExecutionError,
    normalize_kraken_response,
)
from services.kraken_execution.kraken_orders import map_kraken_status


class TestNormalizeKrakenResponse(unittest.TestCase):
    def test_extracts_result(self):
        payload = {"error": [], "result": {"ZUSD": "100.0"}}
        self.assertEqual(normalize_kraken_response(payload), {"ZUSD": "100.0"})

    def test_raises_on_eapi_error(self):
        payload = {"error": ["EAPI:Invalid key", "EAPI:Invalid signature"], "result": None}
        with self.assertRaises(KrakenExecutionError) as ctx:
            normalize_kraken_response(payload)
        self.assertEqual(ctx.exception.code, "EAPI:Invalid key")

    def test_raises_on_non_dict(self):
        with self.assertRaises(KrakenExecutionError):
            normalize_kraken_response(["not", "a", "dict"])

    def test_empty_result_becomes_empty_dict(self):
        self.assertEqual(normalize_kraken_response({"error": []}), {})


class TestMapKrakenStatus(unittest.TestCase):
    def test_known_statuses(self):
        self.assertEqual(map_kraken_status("ok"), "OPEN")
        self.assertEqual(map_kraken_status("canceled"), "CANCELED")
        self.assertEqual(map_kraken_status("expired"), "EXPIRED")
        self.assertEqual(map_kraken_status("filled"), "FILLED")
        self.assertEqual(map_kraken_status("pending"), "PENDING")

    def test_unknown_status_defaults_to_pending(self):
        self.assertEqual(map_kraken_status("algo_raro"), "PENDING")
        self.assertEqual(map_kraken_status(None), "PENDING")


class TestKrakenAccount(unittest.TestCase):
    @patch("services.kraken_execution.kraken_account.kraken_private_post")
    def test_get_balances(self, mock_post):
        mock_post.return_value = {"ZUSD": "25480.0", "XXBT": "0.5"}
        from services.kraken_execution.kraken_account import get_balances
        result = get_balances()
        self.assertEqual(result["ZUSD"], "25480.0")
        mock_post.assert_called_once_with("Balance", {})

    @patch("services.kraken_execution.kraken_account.kraken_private_post")
    def test_get_portfolio_summary(self, mock_post):
        mock_post.return_value = {"eb": "30000.0", "eb-fl": "29000.0", "m": "500.0"}
        from services.kraken_execution.kraken_account import get_portfolio_summary
        summary = get_portfolio_summary()
        self.assertEqual(summary["equity"], "30000.0")
        self.assertEqual(summary["free_equity"], "29000.0")
        self.assertEqual(summary["margin_balance"], "500.0")


class TestKrakenOrders(unittest.TestCase):
    @patch("services.kraken_execution.kraken_orders.kraken_private_post")
    def test_add_order_limit_fields(self, mock_post):
        mock_post.return_value = {
            "descr": {"pair": "XBTUSDT", "type": "buy", "ordertype": "limit",
                      "status": "pending", "price": "104000.0", "volume": "0.001"},
            "txid": ["TX-ENTRY-1"],
        }
        from services.kraken_execution.kraken_orders import add_order
        result = add_order(
            pair="XBTUSDT", order_side="buy", ordertype="limit",
            volume=0.001, price=104000.0,
        )
        self.assertEqual(result["txid"], "TX-ENTRY-1")
        self.assertEqual(result["status"], "PENDING")
        args, _ = mock_post.call_args
        self.assertEqual(args[0], "AddOrder")
        self.assertEqual(args[1]["pair"], "XBTUSDT")
        self.assertEqual(args[1]["price"], "104000.0")

    @patch("services.kraken_execution.kraken_orders.kraken_private_post")
    def test_add_order_market_omits_price(self, mock_post):
        mock_post.return_value = {"descr": {"status": "ok"}, "txid": ["TX-M"]}
        from services.kraken_execution.kraken_orders import add_order
        add_order(pair="XBTUSDT", order_side="sell", ordertype="market", volume=0.5)
        args, _ = mock_post.call_args
        self.assertNotIn("price", args[1])

    @patch("services.kraken_execution.kraken_orders.kraken_private_post")
    def test_cancel_order(self, mock_post):
        mock_post.return_value = {"count": 1}
        from services.kraken_execution.kraken_orders import cancel_order
        result = cancel_order("TX-1")
        self.assertEqual(result["count"], 1)
        mock_post.assert_called_once_with("CancelOrder", {"txid": "TX-1"})

    @patch("services.kraken_execution.kraken_orders.kraken_private_post")
    def test_edit_order(self, mock_post):
        mock_post.return_value = {"descr": {"status": "ok"}}
        from services.kraken_execution.kraken_orders import edit_order
        result = edit_order("TX-1", "XBTUSDT", price=105000.0)
        self.assertEqual(result["status"], "OPEN")
        args, _ = mock_post.call_args
        self.assertEqual(args[1]["price"], "105000.0")


class TestKrakenTrades(unittest.TestCase):
    @patch("services.kraken_execution.kraken_trades.kraken_private_post")
    def test_trades_history_list_shape(self, mock_post):
        mock_post.return_value = {"count": 2, "trades": [{"txid": "a"}, {"txid": "b"}]}
        from services.kraken_execution.kraken_trades import get_trades_history
        result = get_trades_history()
        self.assertEqual(result["count"], 2)
        self.assertEqual(len(result["trades"]), 2)

    @patch("services.kraken_execution.kraken_trades.kraken_private_post")
    def test_trades_history_dict_shape_normalized(self, mock_post):
        mock_post.return_value = {"count": 2, "trades": {"a": {"txid": "a"}, "b": {"txid": "b"}}}
        from services.kraken_execution.kraken_trades import get_trades_history
        result = get_trades_history()
        self.assertEqual(len(result["trades"]), 2)

    @patch("services.kraken_execution.kraken_trades.kraken_private_post")
    def test_ledger_entries(self, mock_post):
        mock_post.return_value = {"ledger": [{"id": 1, "asset": "USDT"}]}
        from services.kraken_execution.kraken_trades import get_ledger_entries
        result = get_ledger_entries(asset="USDT")
        self.assertEqual(result["count"], 1)
        mock_post.assert_called_once_with("Ledgers", {"asset": "USDT"})


class TestKrakenPairs(unittest.TestCase):
    def test_resolve_known_pairs(self):
        from services.kraken_execution.kraken_pairs import resolve_kraken_pair
        self.assertEqual(resolve_kraken_pair("BTCUSDT"), "XBTUSDT")
        self.assertEqual(resolve_kraken_pair("ETHUSDT"), "ETHUSDT")
        self.assertEqual(resolve_kraken_pair("DOGEUSDT"), "XDGUSDT")
        self.assertEqual(resolve_kraken_pair("PEPEUSDT"), "PEPEUSD")

    def test_unknown_symbol_rejected(self):
        from services.kraken_execution.kraken_pairs import resolve_kraken_pair, is_tradable
        self.assertFalse(is_tradable("FAKEUSDT"))
        self.assertIsNone(resolve_kraken_pair("FAKEUSDT"))

    def test_perp_tradable_via_futures(self):
        # Los perpetuos AHORA son ejecutables, pero vía Kraken Futures (contrato PF_).
        from services.kraken_execution.kraken_pairs import (
            is_tradable,
            resolve_futures_symbol,
            resolve_kraken_pair,
        )
        self.assertTrue(is_tradable("BTC-PERP", "crypto_perp"))
        self.assertEqual(resolve_kraken_pair("BTC-PERP", "crypto_perp"), "PF_XBTUSD")
        self.assertEqual(resolve_futures_symbol("BTC-PERP"), "PF_XBTUSD")
        # Un símbolo -PERP NO es operable en el mercado spot.
        self.assertFalse(is_tradable("BTC-PERP", "crypto"))
        self.assertIsNone(resolve_kraken_pair("BTC-PERP", "crypto"))

    def test_perp_to_spot_mapping(self):
        from services.kraken_execution.kraken_pairs import perp_to_spot_symbol
        self.assertEqual(perp_to_spot_symbol("BTC-PERP"), "BTCUSDT")
        self.assertEqual(perp_to_spot_symbol("FAKE-PERP"), None)
        self.assertIsNone(perp_to_spot_symbol("BTCUSDT"))


if __name__ == "__main__":
    unittest.main()
