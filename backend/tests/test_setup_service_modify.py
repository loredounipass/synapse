"""Pruebas de `modify_trading_setup` (re-edición de setups).

Cubre:
  - La corrección del NameError que bloqueaba TODA la re-edición (el bloque
    muerto `resolve_setup_market_context(symbol=symbol, ...)`).
  - Sincronización del stop-loss en Kraken cuando un setup ACTIVATED cambia su
    stop_loss (mover el SL para proteger la ganancia).
  - Mapeo `management` → `management_rules` que envía el modelo.
"""

import unittest
from unittest.mock import patch
from uuid import uuid4

from services.setups import setup_service


def _current_setup(**overrides):
    setup = {
        "id": str(uuid4()),
        "owner_id": str(uuid4()),
        "symbol": "BTCUSDT",
        "market": "crypto",
        "provider": "kraken",
        "direction": "LONG",
        "entry_price": 104000.0,
        "stop_loss": 102000.0,
        "take_profit": 108000.0,
        "status": "ACTIVATED",
        "execution_state": {"status": "sent"},
    }
    setup.update(overrides)
    return setup


_METRICS = {
    "risk_amount": 20.0,
    "risk_percent": 1.0,
    "reward_amount": 40.0,
    "rr_ratio": 2.0,
}


class _ModifyBase(unittest.TestCase):
    """Contexto de mocks común para modify_trading_setup."""

    def _patches(self, current, updated):
        p_store = patch("services.setups.setup_service.setups_store")
        p_eval = patch("services.setups.setup_service.evaluate_setup_lifecycle")
        p_market = patch(
            "services.setups.setup_service.resolve_setup_market_context",
            return_value=("crypto", "kraken", "15m"),
        )
        p_metrics = patch(
            "services.setups.setup_service.calculate_setup_metrics",
            return_value=dict(_METRICS),
        )
        return p_store, p_eval, p_market, p_metrics


class TestModifyTradingSetupRuns(_ModifyBase):
    def test_modify_completes_without_name_error(self):
        """Regresión: el bloque muerto con variables sin definir ya no rompe."""
        current = _current_setup(status="PENDING")
        updated = dict(current)
        p_store, p_eval, p_market, p_metrics = self._patches(current, updated)
        with p_store as mock_store, p_eval as mock_eval, p_market, p_metrics:
            mock_store.get_setup_by_id.return_value = current
            mock_store.update_setup.return_value = updated
            mock_eval.return_value = {"setup": updated}

            result = setup_service.modify_trading_setup(
                current["id"], current["owner_id"], {"take_profit": 109000.0}
            )

        self.assertIsNotNone(result)
        mock_eval.assert_called_once()  # PENDING → re-evaluación


class TestModifyTradingSetupSLSync(_ModifyBase):
    def test_activated_stop_loss_change_syncs_sl(self):
        current = _current_setup(status="ACTIVATED", stop_loss=102000.0)
        updated = dict(current)
        p_store, p_eval, p_market, p_metrics = self._patches(current, updated)
        with p_store as mock_store, p_eval, p_market, p_metrics, \
                patch("services.execution.sync_stop_loss",
                      return_value={"synced": True, "new_sl_txid": "TX-NEW"}) as mock_sync:
            mock_store.get_setup_by_id.return_value = current
            mock_store.update_setup.return_value = updated

            result = setup_service.modify_trading_setup(
                current["id"], current["owner_id"], {"stop_loss": 103000.0}
            )

        mock_sync.assert_called_once()
        self.assertEqual(mock_sync.call_args.args[1], 103000.0)  # nuevo SL
        self.assertIn("stop_loss_sync", result)

    def test_activated_same_stop_loss_does_not_sync(self):
        current = _current_setup(status="ACTIVATED", stop_loss=102000.0)
        updated = dict(current)
        p_store, p_eval, p_market, p_metrics = self._patches(current, updated)
        with p_store as mock_store, p_eval, p_market, p_metrics, \
                patch("services.execution.sync_stop_loss") as mock_sync:
            mock_store.get_setup_by_id.return_value = current
            mock_store.update_setup.return_value = updated

            setup_service.modify_trading_setup(
                current["id"], current["owner_id"], {"stop_loss": 102000.0}
            )

        mock_sync.assert_not_called()  # mismo valor → no se toca el exchange

    def test_activated_no_stop_loss_in_updates_does_not_sync(self):
        current = _current_setup(status="ACTIVATED")
        updated = dict(current)
        p_store, p_eval, p_market, p_metrics = self._patches(current, updated)
        with p_store as mock_store, p_eval, p_market, p_metrics, \
                patch("services.execution.sync_stop_loss") as mock_sync:
            mock_store.get_setup_by_id.return_value = current
            mock_store.update_setup.return_value = updated

            setup_service.modify_trading_setup(
                current["id"], current["owner_id"], {"take_profit": 109000.0}
            )

        mock_sync.assert_not_called()

    def test_sync_failure_does_not_revert_setup_edit(self):
        current = _current_setup(status="ACTIVATED", stop_loss=102000.0)
        updated = dict(current)
        p_store, p_eval, p_market, p_metrics = self._patches(current, updated)
        with p_store as mock_store, p_eval, p_market, p_metrics, \
                patch("services.execution.sync_stop_loss",
                      return_value={"synced": False, "reason": "orden no viva"}):
            mock_store.get_setup_by_id.return_value = current
            mock_store.update_setup.return_value = updated

            result = setup_service.modify_trading_setup(
                current["id"], current["owner_id"], {"stop_loss": 103000.0}
            )

        # La edición del setup se completa aunque el sync no aplique.
        self.assertIsNotNone(result)
        self.assertEqual(result.get("stop_loss_sync", {}).get("synced"), False)


class TestModifyTradingSetupManagementMapping(_ModifyBase):
    def test_management_maps_to_management_rules(self):
        current = _current_setup(status="ACTIVATED")
        updated = dict(current)
        p_store, p_eval, p_market, p_metrics = self._patches(current, updated)
        with p_store as mock_store, p_eval, p_market, p_metrics:
            mock_store.get_setup_by_id.return_value = current
            mock_store.update_setup.return_value = updated

            setup_service.modify_trading_setup(
                current["id"],
                current["owner_id"],
                {"management": {"be_enabled": True, "be_trigger_r": 1.0}},
            )

        sent_updates = mock_store.update_setup.call_args.args[2]
        self.assertIn("management_rules", sent_updates)
        self.assertNotIn("management", sent_updates)


if __name__ == "__main__":
    unittest.main()