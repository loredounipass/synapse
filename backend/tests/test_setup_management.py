"""Tests de gestión activa de setups (parciales, break-even, trailing, TP2),
sizing de posición y R:R neto. Patrón de mock igual que test_setups.py."""

import os
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services.setups.setup_engine import evaluate_setup_lifecycle
from services.setups.setup_service import (
    calculate_setup_metrics,
    normalize_management_rules,
    validate_take_profit_2,
)


def _mock_update(captured):
    """side_effect que captura los kwargs del store y devuelve un setup eco."""
    def side_effect(setup_id, status, invalidation_reason, evaluation_details, **kwargs):
        captured.update({"status": status, "invalidation_reason": invalidation_reason,
                         "evaluation_details": evaluation_details, **kwargs})
        return {"id": setup_id, "status": status, "outcome": kwargs.get("outcome"),
                "realized_rr": kwargs.get("realized_rr"),
                "actual_exit_price": kwargs.get("actual_exit_price"),
                "management_state": kwargs.get("management_state"),
                "post_mortem": kwargs.get("post_mortem")}
    return side_effect


class TestManagementEngine(unittest.TestCase):
    def _base_setup(self, **over):
        setup = {
            "id": str(uuid4()),
            "symbol": "ETHUSDT",
            "direction": "LONG",
            "entry_price": 100.0,
            "stop_loss": 98.0,
            "take_profit": 104.0,
            "status": "ACTIVATED",
            "outcome": "ACTIVATED",
            "rr_ratio": 2.0,
            "management_rules": {},
            "management_state": {},
        }
        setup.update(over)
        return setup

    @patch("database.setups_store.update_setup_status")
    def test_legacy_without_management_rules_unchanged(self, mock_update):
        captured = {}
        mock_update.side_effect = _mock_update(captured)
        res = evaluate_setup_lifecycle(
            self._base_setup(), market_payload={"precio": 105.0},
        )
        self.assertEqual(res["setup"]["status"], "CLOSED")
        self.assertEqual(res["setup"]["outcome"], "WIN_T1")
        self.assertEqual(res["setup"]["actual_exit_price"], 105.0)
        self.assertEqual(res["setup"]["realized_rr"], 2.5)  # (105-100)/(100-98)
        # Sin reglas: no se inventa gestión (effective_stop == SL original)
        mgmt = captured.get("management_state") or {}
        self.assertEqual(mgmt.get("effective_stop"), 98.0)
        self.assertFalse(mgmt.get("be_moved", False))
        self.assertEqual(mgmt.get("partials_taken"), [])

    @patch("database.setups_store.update_setup_status")
    def test_partial_at_tp1_and_break_even(self, mock_update):
        captured = {}
        mock_update.side_effect = _mock_update(captured)
        setup = self._base_setup(
            take_profit_2=110.0,
            management_rules={"partial_enabled": True, "partial_pct": 50.0,
                              "be_enabled": True, "be_trigger_r": 1.0},
        )
        # Precio 104.5: alcanza TP1 (104) -> parcial 50% bankeado;
        # realized_r = 2.25 >= 1.0 -> BE activa (stop efectivo = entrada).
        res = evaluate_setup_lifecycle(setup, market_payload={"precio": 104.5})
        self.assertEqual(res["setup"]["status"], "ACTIVATED")  # el resto sigue corriendo
        mgmt = captured["management_state"]
        self.assertTrue(mgmt["be_moved"])
        self.assertEqual(mgmt["effective_stop"], 100.0)
        self.assertEqual(len(mgmt["partials_taken"]), 1)
        self.assertEqual(mgmt["partials_taken"][0]["pct"], 50.0)
        self.assertEqual(mgmt["partials_taken"][0]["r"], 2.0)  # (104-100)/(100-98)
        self.assertEqual(mgmt["banked_r"], 1.0)  # 50% × 2R
        # El parcial NO cierra el trade: sigue ACTIVATED con TP2 por delante.

    @patch("database.setups_store.update_setup_status")
    def test_win_t2_after_partial(self, mock_update):
        captured = {}
        mock_update.side_effect = _mock_update(captured)
        setup = self._base_setup(
            take_profit_2=110.0,
            management_rules={"partial_enabled": True, "partial_pct": 50.0,
                              "be_enabled": True, "be_trigger_r": 1.0},
            management_state={
                "effective_stop": 100.0,
                "be_moved": True,
                "banked_r": 1.0,
                "partials_taken": [{"pct": 50.0, "price": 104.5, "r": 2.0, "at": 1}],
            },
        )
        # Precio 110: TP2 alcanzado -> WIN_T2 con ponderación del parcial.
        # total_r = 1.0 (bankeado) + 0.5 × ((110-100)/2 = 5.0) = 3.5
        res = evaluate_setup_lifecycle(setup, market_payload={"precio": 110.0})
        self.assertEqual(res["setup"]["status"], "CLOSED")
        self.assertEqual(res["setup"]["outcome"], "WIN_T2")
        self.assertEqual(res["setup"]["realized_rr"], 3.5)
        self.assertEqual(res["setup"]["actual_exit_price"], 110.0)

    @patch("database.setups_store.update_setup_status")
    def test_trailing_stop_ratchet_and_win(self, mock_update):
        captured = {}
        mock_update.side_effect = _mock_update(captured)
        setup = self._base_setup(
            stop_loss=95.0, take_profit=120.0,
            management_rules={"trailing_enabled": True, "trailing_atr_mult": 2.0},
        )
        # Precio 110 con ATR 2: realized_r = 2.0 > 0 -> trail = 110 - 2×2 = 106
        res = evaluate_setup_lifecycle(setup, market_payload={"precio": 110.0, "atr14": 2.0})
        self.assertEqual(res["setup"]["status"], "ACTIVATED")
        mgmt = captured["management_state"]
        self.assertEqual(mgmt["effective_stop"], 106.0)

        # Retroceso a 105: perfora el trailing (106) -> cierre con R positiva
        # bankeada por el trailing: (105-100)/5 = +1.0 -> WIN_T1 (no STOPPED_OUT).
        captured2 = {}
        mock_update.side_effect = _mock_update(captured2)
        setup2 = self._base_setup(
            stop_loss=95.0, take_profit=120.0,
            management_rules={"trailing_enabled": True, "trailing_atr_mult": 2.0},
            management_state={"effective_stop": 106.0, "partials_taken": [], "banked_r": 0.0},
        )
        res2 = evaluate_setup_lifecycle(setup2, market_payload={"precio": 105.0, "atr14": 2.0})
        self.assertEqual(res2["setup"]["status"], "CLOSED")
        self.assertEqual(res2["setup"]["outcome"], "WIN_T1")
        self.assertEqual(res2["setup"]["realized_rr"], 1.0)

    @patch("database.setups_store.update_setup_status")
    def test_trailing_never_moves_against(self, mock_update):
        captured = {}
        mock_update.side_effect = _mock_update(captured)
        setup = self._base_setup(
            stop_loss=95.0, take_profit=120.0,
            management_rules={"trailing_enabled": True, "trailing_atr_mult": 2.0},
            management_state={"effective_stop": 106.0},
        )
        # Precio 107 con ATR 3: trail = 107 - 6 = 101 < 106 -> ratchet NO retrocede.
        res = evaluate_setup_lifecycle(setup, market_payload={"precio": 107.0, "atr14": 3.0})
        mgmt = captured["management_state"]
        self.assertEqual(mgmt["effective_stop"], 106.0)
        self.assertEqual(res["setup"]["status"], "ACTIVATED")

    @patch("database.setups_store.update_setup_status")
    def test_be_not_triggered_below_threshold(self, mock_update):
        captured = {}
        mock_update.side_effect = _mock_update(captured)
        setup = self._base_setup(
            management_rules={"be_enabled": True, "be_trigger_r": 1.0},
        )
        # Precio 101: realized_r = 0.5 < 1.0 -> stop sigue en 98.
        res = evaluate_setup_lifecycle(setup, market_payload={"precio": 101.0})
        mgmt = captured["management_state"]
        self.assertFalse(mgmt.get("be_moved", False))
        self.assertEqual(mgmt["effective_stop"], 98.0)
        self.assertEqual(res["setup"]["status"], "ACTIVATED")

    @patch("database.setups_store.update_setup_status")
    def test_stop_branch_has_priority_over_tp2_in_same_snapshot(self, mock_update):
        captured = {}
        mock_update.side_effect = _mock_update(captured)
        setup = self._base_setup(
            take_profit_2=110.0,
            management_rules={"be_enabled": True, "be_trigger_r": 1.0},
            # trailing/BE subió el stop efectivo POR ENCIMA de TP2 (111 > 110):
            # un snapshot en 111 toca ambos. La evaluación es conservadora:
            # el branch de stop gana (cierre documentado como effective_stop).
            management_state={"effective_stop": 111.0, "be_moved": True,
                              "partials_taken": [], "banked_r": 0.0},
        )
        res = evaluate_setup_lifecycle(setup, market_payload={"precio": 111.0})
        self.assertEqual(res["setup"]["status"], "CLOSED")
        # R en 111 = (111-100)/2 = +5.5 > 0 -> WIN_T1 vía stop efectivo (no WIN_T2)
        self.assertEqual(res["setup"]["outcome"], "WIN_T1")
        self.assertEqual(res["setup"]["post_mortem"]["target_reached"], "effective_stop")
        self.assertEqual(res["setup"]["realized_rr"], 5.5)


class TestManagementRuleNormalization(unittest.TestCase):
    def test_clamps_and_drops_unknown(self):
        rules = normalize_management_rules({
            "be_enabled": True,
            "be_trigger_r": 0.001,      # clamp a 0.1
            "partial_pct": 150.0,        # clamp a 100
            "trailing_atr_mult": -3,     # clamp a 0.1
            "clave_desconocida": "basura",
        })
        self.assertEqual(rules["be_trigger_r"], 0.1)
        self.assertEqual(rules["partial_pct"], 100.0)
        self.assertEqual(rules["trailing_atr_mult"], 0.1)
        self.assertNotIn("clave_desconocida", rules)
        self.assertTrue(rules["be_enabled"])

    def test_invalid_types_ignored(self):
        rules = normalize_management_rules({"be_trigger_r": "no-es-numero", "partial_enabled": "quizas"})
        self.assertNotIn("be_trigger_r", rules)
        # "quizas" -> bool() es True en Python; se acepta como booleano literal.
        self.assertTrue(rules.get("partial_enabled"))

    def test_none_and_non_dict(self):
        self.assertEqual(normalize_management_rules(None), {})
        self.assertEqual(normalize_management_rules("basura"), {})


class TestTakeProfit2Validation(unittest.TestCase):
    def test_long_tp2_must_exceed_tp1(self):
        ok, err = validate_take_profit_2("LONG", 104.0, 103.0)
        self.assertFalse(ok)
        self.assertIn("MAYOR", err)
        ok2, _ = validate_take_profit_2("LONG", 104.0, 110.0)
        self.assertTrue(ok2)

    def test_short_tp2_must_be_below_tp1(self):
        ok, err = validate_take_profit_2("SHORT", 96.0, 97.0)
        self.assertFalse(ok)
        self.assertIn("MENOR", err)
        ok2, _ = validate_take_profit_2("SHORT", 96.0, 90.0)
        self.assertTrue(ok2)

    def test_none_tp2_is_valid(self):
        ok, _ = validate_take_profit_2("LONG", 104.0, None)
        self.assertTrue(ok)


class TestMetricsSizingAndCosts(unittest.TestCase):
    def test_position_sizing_with_risk_amount(self):
        m = calculate_setup_metrics("LONG", 100.0, 98.0, 106.0, risk_amount=200.0)
        # unidades = 200 / (100-98) = 100; nocional = 100 × 100 = 10000
        self.assertEqual(m["position_size_units"], 100.0)
        self.assertEqual(m["position_notional"], 10000.0)
        self.assertEqual(m["rr_ratio"], 3.0)

    def test_no_sizing_without_capital(self):
        m = calculate_setup_metrics("LONG", 100.0, 98.0, 106.0)
        self.assertIsNone(m["position_size_units"])
        self.assertIsNone(m["position_notional"])
        self.assertIsNone(m["net_rr_ratio"])  # sin provider/market: sin costos

    def test_net_rr_with_provider_costs(self):
        m = calculate_setup_metrics(
            "LONG", 100.0, 98.0, 106.0, risk_amount=200.0,
            provider="binance", market="crypto",
        )
        # Binance: fees 0.10+0.10=0.20%, slippage 2×5bps=0.10% -> costo 0.30%
        # net RR = (6 - 0.30) / (2 + 0.30) = 2.478 -> 2.48
        self.assertEqual(m["net_rr_ratio"], 2.48)
        breakdown = m["cost_breakdown"]
        self.assertEqual(breakdown["fees_pct"], 0.20)
        self.assertEqual(breakdown["slippage_pct"], 0.10)
        self.assertTrue(any("tier público base" in a for a in breakdown["assumptions"]))

    def test_short_metrics(self):
        m = calculate_setup_metrics("SHORT", 100.0, 102.0, 94.0, risk_amount=100.0)
        self.assertEqual(m["position_size_units"], 50.0)   # 100 / 2
        self.assertEqual(m["position_notional"], 5000.0)   # 50 × 100
        self.assertEqual(m["rr_ratio"], 3.0)


if __name__ == "__main__":
    unittest.main()
