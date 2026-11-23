"""Pruebas unitarias para el bucle de auto-aprendizaje, post-mortem y auditoría de setups."""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
from uuid import uuid4

# Asegurar backend en sys.path
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from services.setups.setup_engine import evaluate_setup_lifecycle
from database.setups_store import get_setups_performance_summary
from services.chat.tools_setups import handle_audit_past_performance


class TestSetupLifecycleOutcomes(unittest.TestCase):
    @patch("database.setups_store.update_setup_status")
    def test_activated_long_hits_take_profit(self, mock_update):
        mock_update.side_effect = lambda setup_id, status, invalidation_reason, evaluation_details, **kwargs: {
            "id": setup_id,
            "status": status,
            "invalidation_reason": invalidation_reason,
            "evaluation_details": evaluation_details,
            **kwargs,
        }

        # Setup ACTIVATED LONG: Entry=2000, SL=1900, TP=2200 (Risk=100, Reward=200, R:R=2.0)
        setup = {
            "id": str(uuid4()),
            "symbol": "ETHUSDT",
            "direction": "LONG",
            "entry_price": 2000.0,
            "stop_loss": 1900.0,
            "take_profit": 2200.0,
            "status": "ACTIVATED",
            "outcome": "ACTIVATED",
            "rr_ratio": 2.0,
        }

        # Precio actual cruza el TP en 2210.0
        payload = {"precio": 2210.0}

        res = evaluate_setup_lifecycle(setup, market_payload=payload)
        self.assertTrue(res["state_changed"])
        self.assertEqual(res["setup"]["status"], "CLOSED")
        self.assertEqual(res["setup"]["outcome"], "WIN_T1")
        self.assertEqual(res["setup"]["actual_exit_price"], 2210.0)
        self.assertGreaterEqual(res["setup"]["realized_rr"], 2.0)
        self.assertEqual(res["setup"]["post_mortem"]["result"], "WIN")

    @patch("database.setups_store.update_setup_status")
    def test_activated_long_hits_stop_loss(self, mock_update):
        mock_update.side_effect = lambda setup_id, status, invalidation_reason, evaluation_details, **kwargs: {
            "id": setup_id,
            "status": status,
            "invalidation_reason": invalidation_reason,
            "evaluation_details": evaluation_details,
            **kwargs,
        }

        setup = {
            "id": str(uuid4()),
            "symbol": "ETHUSDT",
            "direction": "LONG",
            "entry_price": 2000.0,
            "stop_loss": 1900.0,
            "take_profit": 2200.0,
            "status": "ACTIVATED",
            "outcome": "ACTIVATED",
            "rr_ratio": 2.0,
        }

        # Precio perfora el SL en 1895.0
        payload = {"precio": 1895.0}

        res = evaluate_setup_lifecycle(setup, market_payload=payload)
        self.assertTrue(res["state_changed"])
        self.assertEqual(res["setup"]["status"], "CLOSED")
        self.assertEqual(res["setup"]["outcome"], "STOPPED_OUT")
        self.assertEqual(res["setup"]["actual_exit_price"], 1895.0)
        self.assertLessEqual(res["setup"]["realized_rr"], -1.0)
        self.assertEqual(res["setup"]["post_mortem"]["result"], "LOSS")

    @patch("database.setups_store.update_setup_status")
    def test_activated_short_hits_take_profit(self, mock_update):
        mock_update.side_effect = lambda setup_id, status, invalidation_reason, evaluation_details, **kwargs: {
            "id": setup_id,
            "status": status,
            "invalidation_reason": invalidation_reason,
            "evaluation_details": evaluation_details,
            **kwargs,
        }

        # SHORT: Entry=100, SL=105, TP=90 (Risk=5, Reward=10, R:R=2.0)
        setup = {
            "id": str(uuid4()),
            "symbol": "SOLUSDT",
            "direction": "SHORT",
            "entry_price": 100.0,
            "stop_loss": 105.0,
            "take_profit": 90.0,
            "status": "ACTIVATED",
            "outcome": "ACTIVATED",
            "rr_ratio": 2.0,
        }

        # Precio cae hasta TP
        payload = {"precio": 89.5}

        res = evaluate_setup_lifecycle(setup, market_payload=payload)
        self.assertTrue(res["state_changed"])
        self.assertEqual(res["setup"]["status"], "CLOSED")
        self.assertEqual(res["setup"]["outcome"], "WIN_T1")
        self.assertEqual(res["setup"]["post_mortem"]["result"], "WIN")
        self.assertGreaterEqual(res["setup"]["realized_rr"], 2.0)

    @patch("database.setups_store.update_setup_status")
    def test_activated_short_hits_stop_loss(self, mock_update):
        mock_update.side_effect = lambda setup_id, status, invalidation_reason, evaluation_details, **kwargs: {
            "id": setup_id,
            "status": status,
            "invalidation_reason": invalidation_reason,
            "evaluation_details": evaluation_details,
            **kwargs,
        }

        setup = {
            "id": str(uuid4()),
            "symbol": "SOLUSDT",
            "direction": "SHORT",
            "entry_price": 100.0,
            "stop_loss": 105.0,
            "take_profit": 90.0,
            "status": "ACTIVATED",
            "outcome": "ACTIVATED",
            "rr_ratio": 2.0,
        }

        payload = {"precio": 106.0}

        res = evaluate_setup_lifecycle(setup, market_payload=payload)
        self.assertTrue(res["state_changed"])
        self.assertEqual(res["setup"]["status"], "CLOSED")
        self.assertEqual(res["setup"]["outcome"], "STOPPED_OUT")
        self.assertEqual(res["setup"]["post_mortem"]["result"], "LOSS")


class TestSetupsPerformanceSummary(unittest.TestCase):
    @patch("database.setups_store._get_connection")
    def test_performance_summary_confident_metrics(self, mock_get_conn):
        mock_cursor = MagicMock()
        # 5 trades: 3 wins (R:R=2.0 cada uno), 2 losses (-1.0 cada uno) -> Win Rate = 60%, Profit Factor = 6.0 / 2.0 = 3.0
        mock_rows = [
            {
                "id": uuid4(),
                "owner_id": uuid4(),
                "symbol": "BTCUSDT",
                "direction": "LONG",
                "timeframe": "15m",
                "status": "CLOSED",
                "outcome": "WIN_T1",
                "rr_ratio": 2.0,
                "realized_rr": 2.1,
                "pnl_percent": 3.2,
                "created_at": None,
                "closed_at": None,
                "conditions": "[]",
                "evaluation_details": "{}",
                "post_mortem": "{}",
                "invalidation_reason": None,
            },
            {
                "id": uuid4(),
                "owner_id": uuid4(),
                "symbol": "BTCUSDT",
                "direction": "LONG",
                "timeframe": "15m",
                "status": "CLOSED",
                "outcome": "WIN_T1",
                "rr_ratio": 2.0,
                "realized_rr": 2.0,
                "pnl_percent": 3.0,
                "created_at": None,
                "closed_at": None,
                "conditions": "[]",
                "evaluation_details": "{}",
                "post_mortem": "{}",
                "invalidation_reason": None,
            },
            {
                "id": uuid4(),
                "owner_id": uuid4(),
                "symbol": "ETHUSDT",
                "direction": "SHORT",
                "timeframe": "15m",
                "status": "CLOSED",
                "outcome": "WIN_T1",
                "rr_ratio": 2.5,
                "realized_rr": 2.5,
                "pnl_percent": 4.1,
                "created_at": None,
                "closed_at": None,
                "conditions": "[]",
                "evaluation_details": "{}",
                "post_mortem": "{}",
                "invalidation_reason": None,
            },
            {
                "id": uuid4(),
                "owner_id": uuid4(),
                "symbol": "BTCUSDT",
                "direction": "LONG",
                "timeframe": "15m",
                "status": "CLOSED",
                "outcome": "STOPPED_OUT",
                "rr_ratio": 2.0,
                "realized_rr": -1.0,
                "pnl_percent": -1.5,
                "created_at": None,
                "closed_at": None,
                "conditions": "[]",
                "evaluation_details": "{}",
                "post_mortem": "{}",
                "invalidation_reason": "Stop Loss perforado en 103000",
            },
            {
                "id": uuid4(),
                "owner_id": uuid4(),
                "symbol": "SOLUSDT",
                "direction": "SHORT",
                "timeframe": "15m",
                "status": "CLOSED",
                "outcome": "STOPPED_OUT",
                "rr_ratio": 2.0,
                "realized_rr": -1.0,
                "pnl_percent": -1.8,
                "created_at": None,
                "closed_at": None,
                "conditions": "[]",
                "evaluation_details": "{}",
                "post_mortem": "{}",
                "invalidation_reason": "Stop Loss perforado en 105",
            },
        ]
        mock_cursor.fetchall.return_value = mock_rows
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
        mock_get_conn.return_value.__enter__.return_value = mock_conn

        summary = get_setups_performance_summary(owner_id=uuid4())

        self.assertEqual(summary["total_setups"], 5)
        self.assertEqual(summary["closed_trades_count"], 5)
        self.assertEqual(summary["wins"], 3)
        self.assertEqual(summary["losses"], 2)
        self.assertEqual(summary["win_rate_percent"], 60.0)
        self.assertGreater(summary["profit_factor"], 1.0)
        self.assertEqual(summary["recommendation_mode"], "CONFIDENT")
        self.assertIn("ALTA CONFIANZA", summary["calibration_assessment"])

    @patch("database.setups_store._get_connection")
    def test_performance_summary_defensive_metrics(self, mock_get_conn):
        mock_cursor = MagicMock()
        # 4 trades: 1 win, 3 losses -> Win Rate = 25% -> DEFENSIVE
        mock_rows = [
            {
                "id": uuid4(),
                "owner_id": uuid4(),
                "symbol": "BTCUSDT",
                "direction": "LONG",
                "timeframe": "15m",
                "status": "CLOSED",
                "outcome": "WIN_T1",
                "rr_ratio": 2.0,
                "realized_rr": 2.0,
                "pnl_percent": 3.0,
                "created_at": None,
                "closed_at": None,
                "conditions": "[]",
                "evaluation_details": "{}",
                "post_mortem": "{}",
                "invalidation_reason": None,
            },
            {
                "id": uuid4(),
                "owner_id": uuid4(),
                "symbol": "BTCUSDT",
                "direction": "LONG",
                "timeframe": "15m",
                "status": "CLOSED",
                "outcome": "STOPPED_OUT",
                "rr_ratio": 2.0,
                "realized_rr": -1.0,
                "pnl_percent": -1.5,
                "created_at": None,
                "closed_at": None,
                "conditions": "[]",
                "evaluation_details": "{}",
                "post_mortem": "{}",
                "invalidation_reason": "Stop Loss perforado",
            },
            {
                "id": uuid4(),
                "owner_id": uuid4(),
                "symbol": "BTCUSDT",
                "direction": "LONG",
                "timeframe": "15m",
                "status": "CLOSED",
                "outcome": "STOPPED_OUT",
                "rr_ratio": 2.0,
                "realized_rr": -1.0,
                "pnl_percent": -1.5,
                "created_at": None,
                "closed_at": None,
                "conditions": "[]",
                "evaluation_details": "{}",
                "post_mortem": "{}",
                "invalidation_reason": "Stop Loss perforado",
            },
            {
                "id": uuid4(),
                "owner_id": uuid4(),
                "symbol": "ETHUSDT",
                "direction": "LONG",
                "timeframe": "15m",
                "status": "CLOSED",
                "outcome": "STOPPED_OUT",
                "rr_ratio": 2.0,
                "realized_rr": -1.0,
                "pnl_percent": -1.5,
                "created_at": None,
                "closed_at": None,
                "conditions": "[]",
                "evaluation_details": "{}",
                "post_mortem": "{}",
                "invalidation_reason": "Stop Loss perforado",
            },
        ]
        mock_cursor.fetchall.return_value = mock_rows
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
        mock_get_conn.return_value.__enter__.return_value = mock_conn

        summary = get_setups_performance_summary(owner_id=uuid4())

        self.assertEqual(summary["win_rate_percent"], 25.0)
        self.assertEqual(summary["recommendation_mode"], "DEFENSIVE")
        self.assertIn("ADVERTENCIA DE VOLATILIDAD", summary["calibration_assessment"])

    @patch("database.setups_store._get_connection")
    def test_performance_summary_empty_history(self, mock_get_conn):
        mock_cursor = MagicMock()
        mock_cursor.fetchall.return_value = []
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
        mock_get_conn.return_value.__enter__.return_value = mock_conn

        summary = get_setups_performance_summary(owner_id=uuid4())
        self.assertEqual(summary["total_setups"], 0)
        self.assertEqual(summary["closed_trades_count"], 0)
        self.assertEqual(summary["win_rate_percent"], 0.0)
        self.assertEqual(summary["recommendation_mode"], "STANDARD")
        self.assertIn("CALIBRACIÓN BASE", summary["calibration_assessment"])


class TestAuditPastPerformanceMCPTool(unittest.TestCase):
    @patch("services.chat.tools_setups.get_performance_summary")
    def test_handle_audit_past_performance(self, mock_get_summary):
        mock_get_summary.return_value = {
            "total_setups": 10,
            "win_rate_percent": 70.0,
            "profit_factor": 3.5,
            "recommendation_mode": "CONFIDENT",
            "calibration_assessment": "ALTA CONFIANZA: 70% Win Rate",
            "wins": 7,
            "losses": 3,
            "recent_outcomes": [],
        }

        res, meta = handle_audit_past_performance({"lookback_days": 30, "symbol": "BTCUSDT"}, owner_id=uuid4())
        self.assertTrue(res["success"])
        self.assertEqual(meta["tool"], "audit_past_performance")
        self.assertEqual(meta["win_rate"], 70.0)
        self.assertEqual(meta["profit_factor"], 3.5)
        self.assertEqual(meta["recommendation_mode"], "CONFIDENT")
        self.assertIn("performance_summary", res)


class TestPerformanceRoute(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        patch("database.chat_store.initialize_database").start()
        patch("common.sockets.init_sockets").start()
        patch("gateways.stream_manager.init_market_streams").start()

        from app import app
        from auth.strategies import jwt_strategy

        app.config["TESTING"] = True
        cls.client = app.test_client()
        cls.user_id = uuid4()
        cls.user = {
            "id": cls.user_id,
            "email": "trader@synapse.com",
            "username": "trader",
            "is_active": True,
        }
        cls.token, _, _ = jwt_strategy.encode_access_token(str(cls.user_id))
        cls.auth_headers = {"Authorization": f"Bearer {cls.token}"}

    def test_performance_route_requires_auth(self):
        res = self.client.get("/api/setups/performance")
        self.assertEqual(res.status_code, 401)

    @patch("auth.strategies.jwt_strategy.is_blacklisted", return_value=False)
    @patch("database.user_store.find_by_id")
    @patch("database.setups_store.get_setups_performance_summary")
    def test_performance_route_success(self, mock_summary, mock_user, mock_blacklisted):
        mock_user.return_value = self.user
        mock_summary.return_value = {
            "total_setups": 15,
            "win_rate_percent": 65.0,
            "profit_factor": 2.8,
            "recommendation_mode": "CONFIDENT",
        }

        res = self.client.get("/api/setups/performance?lookback_days=30&symbol=BTCUSDT", headers=self.auth_headers)
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIn("performance", data)
        self.assertEqual(data["performance"]["win_rate_percent"], 65.0)

    @patch("auth.strategies.jwt_strategy.is_blacklisted", return_value=False)
    @patch("database.user_store.find_by_id")
    def test_performance_route_invalid_lookback_days(self, mock_user, mock_blacklisted):
        mock_user.return_value = self.user
        res = self.client.get("/api/setups/performance?lookback_days=invalid", headers=self.auth_headers)
        self.assertEqual(res.status_code, 400)


if __name__ == "__main__":
    unittest.main()
