"""Pruebas unitarias para el Sentinel Daemon de Woody (monitoreo 24/7 de Trading Setups)."""

import os
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
from uuid import uuid4

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from services.setups.sentinel_daemon import (
    SentinelDaemon,
    start_sentinel_daemon,
    stop_sentinel_daemon,
    get_sentinel_daemon,
)


class TestSentinelDaemonLifecycle(unittest.TestCase):
    def tearDown(self):
        stop_sentinel_daemon()

    def test_daemon_start_and_stop(self):
        daemon = SentinelDaemon(poll_interval=0.05)
        self.assertFalse(daemon.is_running)

        daemon.start()
        self.assertTrue(daemon.is_running)

        # Segundo start idempotente
        daemon.start()
        self.assertTrue(daemon.is_running)

        daemon.stop(timeout=1.0)
        self.assertFalse(daemon.is_running)

    def test_singleton_helpers(self):
        daemon = start_sentinel_daemon(poll_interval=0.05)
        self.assertIsNotNone(daemon)
        self.assertTrue(daemon.is_running)

        same_daemon = get_sentinel_daemon()
        self.assertIs(daemon, same_daemon)

        stop_sentinel_daemon()
        self.assertIsNone(get_sentinel_daemon())


class TestSentinelDaemonEvaluation(unittest.TestCase):
    @patch("services.setups.sentinel_daemon.setups_store.get_all_active_setups")
    def test_evaluate_once_empty(self, mock_active):
        mock_active.return_value = []
        daemon = SentinelDaemon(poll_interval=1.0)
        results = daemon.evaluate_once()
        self.assertEqual(results, [])

    @patch("services.setups.sentinel_daemon.evaluate_setup_lifecycle")
    @patch("services.setups.sentinel_daemon.setups_store.get_all_active_setups")
    def test_evaluate_once_triggers_alerts(self, mock_active, mock_eval):
        setup_id_1 = str(uuid4())
        setup_id_2 = str(uuid4())

        mock_active.return_value = [
            {
                "id": setup_id_1,
                "symbol": "BTCUSDT",
                "direction": "LONG",
                "market": "crypto",
                "provider": "coinbase",
                "timeframe": "15m",
                "status": "PENDING",
            },
            {
                "id": setup_id_2,
                "symbol": "ETHUSDT",
                "direction": "SHORT",
                "market": "crypto",
                "provider": "coinbase",
                "timeframe": "15m",
                "status": "ACTIVATED",
            },
        ]

        # Setup 1 se activa (alert_triggered=True, state_changed=True)
        # Setup 2 se cierra en Take Profit (state_changed=True)
        mock_eval.side_effect = [
            {
                "setup": {
                    "id": setup_id_1,
                    "symbol": "BTCUSDT",
                    "direction": "LONG",
                    "entry_price": 104250.0,
                    "status": "ACTIVATED",
                    "outcome": "ACTIVATED",
                },
                "state_changed": True,
                "alert_triggered": True,
            },
            {
                "setup": {
                    "id": setup_id_2,
                    "symbol": "ETHUSDT",
                    "direction": "SHORT",
                    "entry_price": 2700.0,
                    "status": "CLOSED",
                    "outcome": "WIN_T1",
                },
                "state_changed": True,
                "alert_triggered": False,
            },
        ]

        mock_socketio = MagicMock()
        daemon = SentinelDaemon(socketio=mock_socketio, poll_interval=1.0)
        results = daemon.evaluate_once()

        self.assertEqual(len(results), 2)
        # Socket.io debe haber emitido trading_setup_alert y trading_setup_update para ambos
        self.assertGreaterEqual(mock_socketio.emit.call_count, 4)

        emitted_events = [call.args[0] for call in mock_socketio.emit.call_args_list]
        self.assertIn("trading_setup_alert", emitted_events)
        self.assertIn("trading_setup_update", emitted_events)


class TestSentinelStatusRoute(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        patch("database.chat_store.initialize_database").start()
        patch("common.sockets.init_sockets").start()
        patch("gateways.stream_manager.init_market_streams").start()
        patch("services.setups.start_sentinel_daemon").start()

        from app import app
        from auth.strategies import jwt_strategy

        app.config["TESTING"] = True
        cls.client = app.test_client()
        cls.user_id = uuid4()
        cls.user = {
            "id": cls.user_id,
            "email": "sentinel@synapse.com",
            "username": "sentinel_user",
            "is_active": True,
        }
        cls.token, _, _ = jwt_strategy.encode_access_token(str(cls.user_id))
        cls.auth_headers = {"Authorization": f"Bearer {cls.token}"}

    def test_sentinel_status_requires_auth(self):
        res = self.client.get("/api/setups/sentinel/status")
        self.assertEqual(res.status_code, 401)

    @patch("auth.strategies.jwt_strategy.is_blacklisted", return_value=False)
    @patch("database.user_store.find_by_id")
    @patch("controllers.routes_setups.get_sentinel_daemon")
    def test_sentinel_status_running(self, mock_daemon, mock_user, mock_blacklisted):
        mock_user.return_value = self.user
        mock_instance = MagicMock()
        mock_instance.is_running = True
        mock_instance.stats = {
            "is_running": True,
            "poll_interval": 5.0,
            "evaluations_run": 42,
            "last_evaluated_at": time.time(),
        }
        mock_daemon.return_value = mock_instance

        res = self.client.get("/api/setups/sentinel/status", headers=self.auth_headers)
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertTrue(data.get("running"))
        self.assertEqual(data.get("stats", {}).get("evaluations_run"), 42)


if __name__ == "__main__":
    unittest.main()
