"""Pruebas del flujo de ejecución automática (Capa 3).

Cubre la regla de oro del usuario y las salvaguardas, ahora conscientes del
venue (spot vs perpetuos) y SIN modo simulación:
  - Setup ACTIVATED + execution_enabled -> envía orden real a su venue.
  - Setup INVALIDATED/CANCELLED -> NO se envía nada.
  - Idempotencia: un setup activado nunca envía dos veces.
  - KRAKEN_EXECUTION_ENABLED=false -> PAUSA GLOBAL (no se envía nada).
  - Guard: credenciales por venue (spot vs Futures), whitelist, mercados.
  - Order planner: spot (limit/market + SL/TP) y futuros (margen×apalancamiento).
"""

import unittest
from unittest.mock import patch
from uuid import uuid4

from services.execution import execution_guard, order_planner
from services.execution.execution_service import on_setup_activated, on_setup_not_executed
from services.kraken_execution import KrakenExecutionError

OWNER_ID = uuid4()
SETUP_ID = uuid4()


def make_setup(**overrides):
    setup = {
        "id": str(SETUP_ID),
        "owner_id": str(OWNER_ID),
        "symbol": "BTCUSDT",
        "market": "crypto",
        "provider": "kraken",
        "direction": "LONG",
        "entry_price": 104000.0,
        "stop_loss": 102000.0,
        "take_profit": 108000.0,
        "order_type": "limit",
        "quantity": 0.01,
        "risk_amount": 20.0,
        "leverage": None,
        "margin_usd": None,
        "execution_enabled": True,
        "status": "ACTIVATED",
    }
    setup.update(overrides)
    return setup


def make_perp_setup(**overrides):
    base = {
        "symbol": "BTC-PERP",
        "market": "crypto_perp",
        "provider": "kraken",
        "leverage": 10,
        "margin_usd": 100.0,
        "quantity": None,
    }
    base.update(overrides)
    return make_setup(**base)


# ─────────────────────────── Order Planner (spot) ───────────────────────────

class TestOrderPlannerSpot(unittest.TestCase):
    def test_limit_entry_order(self):
        order = order_planner.build_entry_order(make_setup())
        self.assertEqual(order["pair"], "XBTUSDT")
        self.assertEqual(order["order_side"], "buy")
        self.assertEqual(order["ordertype"], "limit")
        self.assertEqual(order["volume"], 0.01)
        self.assertEqual(order["price"], 104000.0)

    def test_market_entry_order_omits_price(self):
        order = order_planner.build_entry_order(make_setup(order_type="market", direction="SHORT"))
        self.assertEqual(order["ordertype"], "market")
        self.assertEqual(order["order_side"], "sell")
        self.assertNotIn("price", order)

    def test_quantity_sizing_from_risk_amount(self):
        setup = make_setup(quantity=None, risk_amount=20.0)
        self.assertEqual(order_planner.compute_quantity(setup), 0.01)

    def test_missing_quantity_raises(self):
        setup = make_setup(quantity=None, risk_amount=0)
        with self.assertRaises(ValueError):
            order_planner.build_entry_order(setup)

    def test_protection_orders_long(self):
        protections = order_planner.build_protection_orders(make_setup(direction="LONG"))
        self.assertEqual(len(protections), 2)
        sl, tp = protections
        self.assertEqual(sl["ordertype"], "stop-loss")
        self.assertEqual(sl["order_side"], "sell")
        self.assertEqual(sl["price"], 102000.0)
        self.assertEqual(tp["ordertype"], "take-profit")
        self.assertEqual(tp["price"], 108000.0)

    def test_protection_orders_short(self):
        protections = order_planner.build_protection_orders(make_setup(direction="SHORT"))
        self.assertTrue(all(p["order_side"] == "buy" for p in protections))


# ─────────────────────────── Order Planner (futuros) ───────────────────────────

class TestOrderPlannerFutures(unittest.TestCase):
    def test_futures_size_from_margin_leverage(self):
        setup = make_perp_setup(margin_usd=100.0, leverage=10, entry_price=104000.0)
        size, info = order_planner.compute_futures_size(setup)
        self.assertAlmostEqual(size, (100.0 * 10) / 104000.0, places=8)
        self.assertEqual(info["method"], "margin_leverage")
        self.assertEqual(info["notional_usd"], 1000.0)

    def test_futures_size_falls_back_to_quantity(self):
        setup = make_perp_setup(margin_usd=None, leverage=None, quantity=0.5)
        size, info = order_planner.compute_futures_size(setup)
        self.assertEqual(size, 0.5)
        self.assertEqual(info["method"], "quantity")

    def test_futures_entry_order_limit(self):
        setup = make_perp_setup()
        order = order_planner.build_futures_entry_order(setup)
        self.assertEqual(order["symbol"], "PF_XBTUSD")
        self.assertEqual(order["side"], "buy")
        self.assertEqual(order["order_type"], "lmt")
        self.assertEqual(order["limit_price"], 104000.0)
        self.assertGreater(order["size"], 0)

    def test_futures_entry_order_market_short(self):
        setup = make_perp_setup(order_type="market", direction="SHORT")
        order = order_planner.build_futures_entry_order(setup)
        self.assertEqual(order["order_type"], "mkt")
        self.assertEqual(order["side"], "sell")
        self.assertNotIn("limit_price", order)

    def test_futures_protection_orders_are_reduce_only(self):
        setup = make_perp_setup(direction="LONG")
        protections = order_planner.build_futures_protection_orders(setup)
        self.assertEqual(len(protections), 2)
        sl, tp = protections
        self.assertEqual(sl["order_type"], "stp")
        self.assertEqual(sl["side"], "sell")
        self.assertEqual(sl["stop_price"], 102000.0)
        self.assertTrue(sl["reduce_only"])
        self.assertEqual(tp["order_type"], "take_profit")
        self.assertEqual(tp["stop_price"], 108000.0)
        self.assertTrue(tp["reduce_only"])

    def test_futures_leverage_config(self):
        cfg = order_planner.build_futures_leverage(make_perp_setup(leverage=10))
        self.assertEqual(cfg, {"symbol": "PF_XBTUSD", "max_leverage": 10, "margin_mode": "isolated"})

    def test_futures_leverage_none_when_absent(self):
        self.assertIsNone(order_planner.build_futures_leverage(make_perp_setup(leverage=None)))


# ─────────────────────────── Guard ───────────────────────────

class TestExecutionGuard(unittest.TestCase):
    def test_disabled_setup_not_allowed(self):
        verdict = execution_guard.evaluate_setup_execution(make_setup(execution_enabled=False))
        self.assertFalse(verdict.allowed)

    def test_already_executed_blocked(self):
        verdict = execution_guard.evaluate_setup_execution(make_setup(), already_executed=True)
        self.assertFalse(verdict.allowed)
        self.assertIn("idempotencia", verdict.reason.lower())

    @patch("services.execution.execution_guard.is_execution_enabled", return_value=False)
    def test_master_switch_off_pauses(self, _enabled):
        verdict = execution_guard.evaluate_setup_execution(make_setup())
        self.assertFalse(verdict.allowed)
        self.assertIn("desactivada", verdict.reason.lower())

    @patch("services.execution.execution_guard.market_credentials_configured", return_value=False)
    @patch("services.execution.execution_guard.is_execution_enabled", return_value=True)
    def test_spot_missing_credentials_blocked(self, _en, _creds):
        verdict = execution_guard.evaluate_setup_execution(make_setup(market="crypto"))
        self.assertFalse(verdict.allowed)
        self.assertIn("spot", verdict.reason.lower())

    @patch("services.execution.execution_guard.market_credentials_configured", return_value=False)
    @patch("services.execution.execution_guard.is_execution_enabled", return_value=True)
    def test_perp_missing_futures_credentials_blocked(self, _en, _creds):
        verdict = execution_guard.evaluate_setup_execution(make_perp_setup())
        self.assertFalse(verdict.allowed)
        self.assertIn("futures", verdict.reason.lower())

    @patch("services.execution.execution_guard.market_credentials_configured", return_value=True)
    @patch("services.execution.execution_guard.is_execution_enabled", return_value=True)
    def test_perp_with_credentials_allowed(self, _en, _creds):
        verdict = execution_guard.evaluate_setup_execution(make_perp_setup())
        self.assertTrue(verdict.allowed)

    @patch("services.execution.execution_guard.market_credentials_configured", return_value=True)
    @patch("services.execution.execution_guard.is_execution_enabled", return_value=True)
    def test_symbol_outside_whitelist_blocked(self, _en, _creds):
        verdict = execution_guard.evaluate_setup_execution(make_setup(symbol="FAKEUSDT"))
        self.assertFalse(verdict.allowed)

    @patch("services.execution.execution_guard.market_credentials_configured", return_value=True)
    @patch("services.execution.execution_guard.is_execution_enabled", return_value=True)
    def test_stock_market_blocked(self, _en, _creds):
        verdict = execution_guard.evaluate_setup_execution(make_setup(market="stock", symbol="AAPL"))
        self.assertFalse(verdict.allowed)

    @patch("services.execution.execution_guard.market_credentials_configured", return_value=True)
    @patch("services.execution.execution_guard.is_execution_enabled", return_value=True)
    def test_perp_margin_without_leverage_warns(self, _en, _creds):
        verdict = execution_guard.evaluate_setup_execution(make_perp_setup(leverage=None))
        self.assertTrue(verdict.allowed)
        self.assertTrue(any("apalancamiento" in w.lower() for w in verdict.warnings))


# ─────────────────────────── on_setup_activated ───────────────────────────

class TestOnSetupActivatedSpot(unittest.TestCase):
    def test_spot_path_sends_entry_and_protections(self):
        setup = make_setup(market="crypto")
        with patch("services.execution.execution_service.execution_store") as mock_store, \
             patch("services.execution.execution_service.setups_store"), \
             patch("services.execution.execution_service.bot_registry") as mock_bots, \
             patch("services.execution.execution_service.submit_order") as mock_submit, \
             patch("services.execution.execution_guard.is_execution_enabled", return_value=True), \
             patch("services.execution.execution_guard.market_credentials_configured", return_value=True):
            mock_store.get_order_by_setup.return_value = None
            mock_store.record_order.return_value = {"id": str(uuid4()), "kraken_txid": "TX-1", "status": "OPEN", "quantity": 0.01}
            mock_bots.ensure_bot_for_setup.return_value = {"id": str(uuid4())}
            mock_submit.side_effect = [
                {"txid": "TX-ENTRY", "txids": ["TX-ENTRY"], "descr": {}, "status": "PENDING"},
                {"txid": "TX-SL", "txids": ["TX-SL"], "descr": {}, "status": "PENDING"},
                {"txid": "TX-TP", "txids": ["TX-TP"], "descr": {}, "status": "PENDING"},
            ]

            result = on_setup_activated(setup)

            self.assertTrue(result["executed"])
            self.assertEqual(mock_submit.call_count, 3)  # entrada + SL + TP
            kwargs = mock_store.record_order.call_args.kwargs
            self.assertEqual(kwargs["kraken_txid"], "TX-ENTRY")
            self.assertEqual(kwargs["kraken_related_txids"], ["TX-SL", "TX-TP"])
            self.assertNotIn("simulated", kwargs)  # ya no existe el modo simulación

    def test_kraken_error_recorded_as_error_order(self):
        setup = make_setup(market="crypto")
        with patch("services.execution.execution_service.execution_store") as mock_store, \
             patch("services.execution.execution_service.setups_store"), \
             patch("services.execution.execution_service.bot_registry") as mock_bots, \
             patch("services.execution.execution_service.submit_order") as mock_submit, \
             patch("services.execution.execution_guard.is_execution_enabled", return_value=True), \
             patch("services.execution.execution_guard.market_credentials_configured", return_value=True):
            mock_store.get_order_by_setup.return_value = None
            mock_store.record_order.return_value = {"id": str(uuid4()), "status": "ERROR"}
            mock_bots.ensure_bot_for_setup.return_value = None
            mock_submit.side_effect = KrakenExecutionError("EAPI:Insufficient funds", code="EAPI:Insufficient funds")

            result = on_setup_activated(setup)

            self.assertFalse(result["executed"])
            self.assertIn("Insufficient funds", result["error"])
            self.assertEqual(mock_store.record_order.call_args.kwargs["status"], "ERROR")

    def test_idempotency_blocks_second_send(self):
        setup = make_setup(market="crypto")
        with patch("services.execution.execution_service.execution_store") as mock_store, \
             patch("services.execution.execution_service.submit_order") as mock_submit, \
             patch("services.execution.execution_guard.is_execution_enabled", return_value=True), \
             patch("services.execution.execution_guard.market_credentials_configured", return_value=True):
            mock_store.get_order_by_setup.return_value = {"id": str(uuid4()), "status": "OPEN"}

            result = on_setup_activated(setup)

            self.assertFalse(result["executed"])
            mock_submit.assert_not_called()

    def test_master_switch_off_blocks_send(self):
        setup = make_setup(market="crypto")
        with patch("services.execution.execution_service.execution_store") as mock_store, \
             patch("services.execution.execution_service.setups_store"), \
             patch("services.execution.execution_service.submit_order") as mock_submit, \
             patch("services.execution.execution_guard.is_execution_enabled", return_value=False):
            mock_store.get_order_by_setup.return_value = None

            result = on_setup_activated(setup)

            self.assertFalse(result["executed"])
            mock_submit.assert_not_called()


class TestOnSetupActivatedFutures(unittest.TestCase):
    def test_perp_path_uses_futures_client(self):
        setup = make_perp_setup()
        futures_mock = unittest.mock.MagicMock()
        futures_mock.send_order.side_effect = [
            {"order_id": "F-ENTRY", "txid": "F-ENTRY", "status": "OPEN", "raw_status": "placed"},
            {"order_id": "F-SL", "txid": "F-SL", "status": "OPEN", "raw_status": "placed"},
            {"order_id": "F-TP", "txid": "F-TP", "status": "OPEN", "raw_status": "placed"},
        ]
        with patch("services.execution.execution_service.execution_store") as mock_store, \
             patch("services.execution.execution_service.setups_store"), \
             patch("services.execution.execution_service.bot_registry") as mock_bots, \
             patch("services.execution.execution_service.kraken_futures_client", futures_mock), \
             patch("services.execution.execution_service.submit_order") as mock_spot, \
             patch("services.execution.execution_guard.is_execution_enabled", return_value=True), \
             patch("services.execution.execution_guard.market_credentials_configured", return_value=True):
            mock_store.get_order_by_setup.return_value = None
            mock_store.record_order.return_value = {"id": str(uuid4()), "kraken_txid": "F-ENTRY", "status": "OPEN", "quantity": 0.0096}
            mock_bots.ensure_bot_for_setup.return_value = {"id": str(uuid4())}

            result = on_setup_activated(setup)

            self.assertTrue(result["executed"])
            # Fija apalancamiento antes de enviar.
            futures_mock.set_leverage.assert_called_once()
            # entrada + SL + TP por el cliente de futuros (NO por el spot).
            self.assertEqual(futures_mock.send_order.call_count, 3)
            mock_spot.assert_not_called()
            kwargs = mock_store.record_order.call_args.kwargs
            self.assertEqual(kwargs["leverage"], 10)
            self.assertEqual(kwargs["margin_usd"], 100.0)
            self.assertEqual(kwargs["kraken_pair"], "PF_XBTUSD")


class TestOnSetupNotExecuted(unittest.TestCase):
    def test_invalidated_records_skip_without_sending(self):
        setup = make_setup(status="INVALIDATED")
        with patch("services.execution.execution_service.setups_store") as mock_setups, \
             patch("services.execution.execution_service.submit_order") as mock_submit:
            on_setup_not_executed(setup, "INVALIDATED")
            mock_submit.assert_not_called()
            mock_setups.update_setup_execution_state.assert_called_once()
            state = mock_setups.update_setup_execution_state.call_args.args[1]
            self.assertEqual(state["status"], "skipped_invalidated")
            self.assertFalse(state["executed"])


if __name__ == "__main__":
    unittest.main()
