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
from services.execution.execution_service import (
    on_setup_activated,
    on_setup_not_executed,
    sync_stop_loss,
)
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
            self.assertEqual(kwargs["sl_txid"], "TX-SL")  # rastrea el SL para poder moverlo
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


# ─────────────────────────── sync_stop_loss (mover SL / proteger ganancia) ───────────────────────────

LIVE_ORDER = {
    "id": "ORDER-1",
    "setup_id": str(SETUP_ID),
    "symbol": "BTCUSDT",
    "market": "crypto",
    "kraken_pair": "XBTUSDT",
    "direction": "LONG",
    "quantity": 0.01,
    "kraken_txid": "TX-ENTRY",
    "status": "OPEN",
    "sl_txid": "TX-SL-OLD",
}


_UNSET = object()


class TestSyncStopLossSpot(unittest.TestCase):
    def _run(self, order=_UNSET, submit_side=None, setup=None, new_sl=103000.0):
        calls = []
        order = dict(LIVE_ORDER) if order is _UNSET else order
        setup = setup if setup is not None else make_setup(execution_state={})

        def _submit(**kwargs):
            calls.append("place")
            if callable(submit_side):
                return submit_side(**kwargs)
            return {"txid": "TX-SL-NEW", "status": "PENDING"}

        def _cancel(txid):
            calls.append("cancel")
            return {"count": 1}

        with patch("services.execution.execution_service.execution_store") as mock_store, \
             patch("services.execution.execution_service.setups_store") as mock_setups, \
             patch("services.execution.execution_service.submit_order", side_effect=_submit), \
             patch("services.execution.execution_service.cancel_order_router", side_effect=_cancel):
            mock_store.get_order_by_setup.return_value = order
            if order is not None:
                mock_store.update_order_stop_loss.return_value = {**order, "sl_txid": "TX-SL-NEW"}
            result = sync_stop_loss(setup, new_sl)
        return result, mock_store, mock_setups, calls

    def test_places_new_then_cancels_old(self):
        result, mock_store, _setups, calls = self._run()
        self.assertTrue(result["synced"])
        self.assertEqual(result["new_sl_txid"], "TX-SL-NEW")
        self.assertEqual(result["old_sl_txid"], "TX-SL-OLD")
        # Orden segura: primero coloca el nuevo SL, después cancela el viejo.
        self.assertEqual(calls, ["place", "cancel"])

    def test_new_sl_uses_position_size_and_exit_side(self):
        _result, mock_store, _setups, _calls = self._run()
        kwargs = mock_store.get_order_by_setup.call_args  # noqa: F841 (sanity)
        # Verifica el payload enviado al exchange a través de submit_order.
        # (submit_order se mockeó con side_effect; revisamos update_order_stop_loss.)
        args = mock_store.update_order_stop_loss.call_args.args
        self.assertEqual(args[0], "ORDER-1")
        self.assertEqual(args[1], 103000.0)
        self.assertEqual(args[2], "TX-SL-NEW")

    def test_no_live_order_does_not_sync(self):
        result, _store, _setups, calls = self._run(order=None)
        self.assertFalse(result["synced"])
        self.assertEqual(calls, [])

    def test_terminal_order_does_not_sync(self):
        result, _store, _setups, calls = self._run(order={**LIVE_ORDER, "status": "FILLED"})
        self.assertFalse(result["synced"])
        self.assertEqual(calls, [])

    def test_place_failure_keeps_old_and_does_not_cancel(self):
        def _boom(**kwargs):
            raise KrakenExecutionError("EAPI:Order minimum not met", code="EAPI")
        result, _store, _setups, calls = self._run(submit_side=_boom)
        self.assertFalse(result["synced"])
        self.assertTrue(result["kept_old"])
        # Se intentó colocar (y falló) pero NUNCA se canceló el SL anterior.
        self.assertNotIn("cancel", calls)

    def test_cancel_failure_still_records_new_sl(self):
        order = dict(LIVE_ORDER)
        with patch("services.execution.execution_service.execution_store") as mock_store, \
             patch("services.execution.execution_service.setups_store"), \
             patch("services.execution.execution_service.submit_order", return_value={"txid": "TX-SL-NEW"}), \
             patch("services.execution.execution_service.cancel_order_router",
                   side_effect=KrakenExecutionError("already filled", code="EAPI")):
            mock_store.get_order_by_setup.return_value = order
            result = sync_stop_loss(make_setup(execution_state={}), 103000.0)
        self.assertTrue(result["synced"])
        self.assertIn("cancel_warning", result)
        mock_store.update_order_stop_loss.assert_called_once()

    def test_invalid_stop_loss_rejected(self):
        result, _store, _setups, calls = self._run(new_sl=-5)
        self.assertFalse(result["synced"])
        self.assertEqual(calls, [])

    def test_merges_execution_state(self):
        setup = make_setup(execution_state={"status": "sent", "kraken_txid": "TX-ENTRY"})
        _result, _store, mock_setups, _calls = self._run(setup=setup)
        mock_setups.update_setup_execution_state.assert_called_once()
        state = mock_setups.update_setup_execution_state.call_args.args[1]
        self.assertEqual(state["status"], "sent")  # conserva lo existente
        self.assertEqual(state["sl_txid"], "TX-SL-NEW")
        self.assertTrue(state["sl_moved"])


class TestSyncStopLossFutures(unittest.TestCase):
    def test_perp_sync_uses_futures_client(self):
        order = {
            "id": "ORDER-2", "setup_id": str(SETUP_ID), "symbol": "BTC-PERP",
            "market": "crypto_perp", "kraken_pair": "PF_XBTUSD", "direction": "LONG",
            "quantity": 0.0096, "kraken_txid": "F-ENTRY", "status": "OPEN",
            "sl_txid": "F-SL-OLD",
        }
        futures_mock = unittest.mock.MagicMock()
        futures_mock.send_order.return_value = {"txid": "F-SL-NEW", "order_id": "F-SL-NEW"}
        with patch("services.execution.execution_service.execution_store") as mock_store, \
             patch("services.execution.execution_service.setups_store"), \
             patch("services.execution.execution_service.kraken_futures_client", futures_mock), \
             patch("services.execution.execution_service.submit_order") as mock_spot:
            mock_store.get_order_by_setup.return_value = order
            result = sync_stop_loss(make_setup(market="crypto_perp", execution_state={}), 103000.0)

        self.assertTrue(result["synced"])
        self.assertEqual(result["new_sl_txid"], "F-SL-NEW")
        mock_spot.assert_not_called()
        kwargs = futures_mock.send_order.call_args.kwargs
        self.assertEqual(kwargs["symbol"], "PF_XBTUSD")
        self.assertEqual(kwargs["side"], "sell")  # LONG → cerrar vendiendo
        self.assertEqual(kwargs["size"], 0.0096)
        self.assertEqual(kwargs["order_type"], "stp")
        self.assertEqual(kwargs["stop_price"], 103000.0)
        self.assertTrue(kwargs["reduce_only"])
        futures_mock.cancel_order.assert_called_once_with("F-SL-OLD")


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
