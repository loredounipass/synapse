"""Pruebas de la consulta de comisiones de Kraken (TradeVolume).

Kraken centralizó las comisiones en el endpoint spot `TradeVolume` (los
endpoints de Futures quedaron deprecados). Estas pruebas verifican la
normalización maker (limit) / taker (market) con la forma documentada de la API.
"""

import unittest
from unittest.mock import patch

from services.kraken_execution import kraken_fees
from services.kraken_execution.kraken_errors import KrakenExecutionError

# Forma documentada de Kraken TradeVolume (resultado tras kraken_private_post).
TRADE_VOLUME_RESPONSE = {
    "currency": "ZUSD",
    "asset_class": "currency",
    "volume": "200709587.4223",
    "inputs": {},
    "fees": {
        "XBTUSDT": {
            "fee": "0.1000",
            "minfee": "0.1000",
            "maxfee": "0.2600",
            "nextfee": "0.0800",
            "tiervolume": "10000000.0000",
            "nextvolume": "50000000.0000",
        }
    },
    "fees_maker": {
        "XBTUSDT": {
            "fee": "0.0000",
            "minfee": "0.0000",
            "maxfee": "0.1600",
            "nextfee": None,
            "tiervolume": "10000000.0000",
            "nextvolume": None,
        }
    },
    "schedules": [
        {
            "pair": "XBTUSDT",
            "class": "currency",
            "tiers": [
                {"maker_fee": "0.0000", "taker_fee": "0.1000", "min_spot_volume": "0", "active": True},
                {"maker_fee": "0.0008", "taker_fee": "0.0800", "min_spot_volume": "50000000", "active": False},
            ],
        }
    ],
}


class TestGetFees(unittest.TestCase):
    @patch("services.kraken_execution.kraken_fees.resolve_kraken_pair", return_value="XBTUSDT")
    @patch("services.kraken_execution.kraken_fees.kraken_private_post")
    def test_symbol_returns_maker_taker(self, mock_post, _mock_resolve):
        mock_post.return_value = dict(TRADE_VOLUME_RESPONSE)
        data = kraken_fees.get_fees(symbol="BTCUSDT", market="crypto")
        self.assertEqual(data["pair"], "XBTUSDT")
        self.assertEqual(data["maker_fee_pct"], 0.0)   # limit
        self.assertEqual(data["taker_fee_pct"], 0.1)   # market
        self.assertEqual(data["volume_30d"], "200709587.4223")
        self.assertIn("schedule", data)
        fields = mock_post.call_args.args[1]
        self.assertEqual(fields["pair"], "XBTUSDT")
        self.assertEqual(fields["fee_schedule"], "true")

    @patch("services.kraken_execution.kraken_fees.resolve_kraken_pair", return_value="XBTUSDT")
    @patch("services.kraken_execution.kraken_fees.kraken_private_post")
    def test_no_symbol_returns_volume_only(self, mock_post, _mock_resolve):
        mock_post.return_value = {"volume": "123.45", "currency": "ZUSD", "fees": {}, "fees_maker": {}}
        data = kraken_fees.get_fees(symbol=None)
        self.assertIsNone(data["maker_fee_pct"])
        self.assertIsNone(data["taker_fee_pct"])
        self.assertEqual(data["volume_30d"], "123.45")
        fields = mock_post.call_args.args[1]
        self.assertNotIn("pair", fields)

    @patch("services.kraken_execution.kraken_fees.perp_to_spot_symbol", return_value="BTCUSDT")
    @patch("services.kraken_execution.kraken_fees.resolve_kraken_pair", return_value="XBTUSDT")
    @patch("services.kraken_execution.kraken_fees.kraken_private_post")
    def test_perp_maps_to_underlying_spot_pair(self, mock_post, _mock_p2s, _mock_resolve):
        mock_post.return_value = dict(TRADE_VOLUME_RESPONSE)
        data = kraken_fees.get_fees(symbol="BTC-PERP", market="crypto_perp")
        self.assertEqual(data["market"], "crypto_perp")
        self.assertEqual(data["pair"], "XBTUSDT")
        self.assertEqual(mock_post.call_args.args[1]["pair"], "XBTUSDT")

    @patch("services.kraken_execution.kraken_fees.resolve_kraken_pair", return_value=None)
    def test_unresolvable_pair_raises(self, _mock_resolve):
        with self.assertRaises(KrakenExecutionError):
            kraken_fees.get_fees(symbol="FAKEUSDT")

    @patch("services.kraken_execution.kraken_fees.resolve_kraken_pair", return_value="XBTUSDT")
    @patch("services.kraken_execution.kraken_fees.kraken_private_post")
    def test_fee_schedule_disabled(self, mock_post, _mock_resolve):
        mock_post.return_value = {"volume": "1", "fees": {}, "fees_maker": {}}
        data = kraken_fees.get_fees(symbol="BTCUSDT", fee_schedule=False)
        self.assertNotIn("fee_schedule", mock_post.call_args.args[1])
        self.assertNotIn("schedule", data)

    def test_pick_fee_entry_tolerates_canonical_key(self):
        # Si la clave es el nombre canónico (XXBTZUSD) y se consultó un par, se toma la primera.
        entry = kraken_fees._pick_fee_entry({"XXBTZUSD": {"fee": "0.25"}}, "XBTUSDT")
        self.assertEqual(entry, {"fee": "0.25"})

    def test_pick_fee_entry_exact_match_preferred(self):
        fees = {"OTHER": {"fee": "0.9"}, "XBTUSDT": {"fee": "0.1"}}
        self.assertEqual(kraken_fees._pick_fee_entry(fees, "XBTUSDT"), {"fee": "0.1"})

    def test_fee_pct_parsing(self):
        self.assertEqual(kraken_fees._fee_pct({"fee": "0.1000"}), 0.1)
        self.assertIsNone(kraken_fees._fee_pct({"fee": "abc"}))
        self.assertIsNone(kraken_fees._fee_pct(None))
        self.assertIsNone(kraken_fees._fee_pct({}))


class TestHandleKrakenGetFees(unittest.TestCase):
    @patch("services.chat.tools_kraken.get_fees")
    def test_handler_ok_spot(self, mock_get_fees):
        from services.chat import tools_kraken
        mock_get_fees.return_value = {"maker_fee_pct": 0.0, "taker_fee_pct": 0.1, "pair": "XBTUSDT"}
        result, _meta = tools_kraken.handle_kraken_get_fees({"symbol": "BTCUSDT"}, owner_id=None)
        self.assertTrue(result["success"])
        self.assertEqual(result["taker_fee_pct"], 0.1)
        kwargs = mock_get_fees.call_args.kwargs
        self.assertEqual(kwargs["symbol"], "BTCUSDT")
        self.assertEqual(kwargs["market"], "crypto")
        self.assertTrue(kwargs["fee_schedule"])

    @patch("services.chat.tools_kraken.get_fees")
    def test_handler_perp_symbol_infers_market(self, mock_get_fees):
        from services.chat import tools_kraken
        mock_get_fees.return_value = {"maker_fee_pct": 0.02, "taker_fee_pct": 0.05}
        tools_kraken.handle_kraken_get_fees({"symbol": "BTC-PERP"}, owner_id=None)
        self.assertEqual(mock_get_fees.call_args.kwargs["market"], "crypto_perp")

    @patch("services.chat.tools_kraken.get_fees")
    def test_handler_include_schedule_false(self, mock_get_fees):
        from services.chat import tools_kraken
        mock_get_fees.return_value = {}
        tools_kraken.handle_kraken_get_fees({"symbol": "BTCUSDT", "include_schedule": False}, owner_id=None)
        self.assertFalse(mock_get_fees.call_args.kwargs["fee_schedule"])

    @patch("services.chat.tools_kraken.get_fees")
    def test_handler_error(self, mock_get_fees):
        from services.chat import tools_kraken
        mock_get_fees.side_effect = KrakenExecutionError("NO_CREDENTIALS", code="NO_CREDENTIALS")
        result, meta = tools_kraken.handle_kraken_get_fees({}, owner_id=None)
        self.assertFalse(result["success"])
        self.assertEqual(result["error_code"], "NO_CREDENTIALS")


if __name__ == "__main__":
    unittest.main()