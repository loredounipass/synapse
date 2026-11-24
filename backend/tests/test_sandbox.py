"""Pruebas unitarias para el Motor de Código y Sandbox Cuantitativo."""

import pytest
from services.sandbox.executor import execute_python_code, _parse_metrics_from_output
from services.sandbox.templates import get_all_templates, get_template_by_id


def test_execute_python_code_success():
    code = """
print("[RESULT] Win Rate: 68.5%")
print("[RESULT] Profit Factor: 2.14")
print("[RESULT] Total Trades: 120")
print("Cálculo finalizado exitosamente.")
"""
    result = execute_python_code(code=code, timeout=5.0)
    assert result["success"] is True
    assert "Win Rate: 68.5%" in result["stdout"]
    assert result["execution_time_ms"] > 0
    assert result["metrics"]["win_rate"] == 68.5
    assert result["metrics"]["profit_factor"] == 2.14
    assert result["metrics"]["total_trades"] == 120
    assert result["timeout"] is False


def test_execute_python_code_with_dataframe_context():
    context_data = {
        "history": {
            "closes": [100.0, 102.0, 104.5, 103.0, 106.0],
            "volumes": [500, 600, 800, 450, 900],
        }
    }
    code = """
if df is not None:
    print(f"[RESULT] Closes Count: {len(df)}")
    print(f"[RESULT] Mean Price: {df['close'].mean():.2f}")
"""
    result = execute_python_code(code=code, context_data=context_data, timeout=5.0)
    assert result["success"] is True
    assert result["metrics"]["closes_count"] == 5
    assert result["metrics"]["mean_price"] == 103.1


def test_execute_python_code_timeout():
    code = """
import time
time.sleep(2.0)
print("No debería llegar aquí")
"""
    result = execute_python_code(code=code, timeout=0.4)
    assert result["success"] is False
    assert result["timeout"] is True
    assert "tiempo límite" in result["stderr"] or "TimeoutExpired" in str(result["error"])


def test_execute_python_code_syntax_error():
    code = "def invalid_syntax(:"
    result = execute_python_code(code=code, timeout=3.0)
    assert result["success"] is False
    assert "SyntaxError" in result["stderr"]


def test_templates_catalog():
    templates = get_all_templates()
    assert len(templates) >= 3
    ids = [t["id"] for t in templates]
    assert "backtest_ema_rsi" in ids
    assert "kelly_criterion" in ids
    assert "monte_carlo" in ids

    kelly = get_template_by_id("kelly_criterion")
    assert kelly is not None
    assert "calculate_kelly" in kelly["code"]


from unittest.mock import patch
from uuid import uuid4


class TestSandboxRoutes:
    @classmethod
    def setup_class(cls):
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
            "email": "quant@synapse.com",
            "username": "quant_trader",
            "is_active": True,
        }
        cls.token, _, _ = jwt_strategy.encode_access_token(str(cls.user_id))
        cls.auth_headers = {"Authorization": f"Bearer {cls.token}"}

    def test_sandbox_run_requires_auth(self):
        res = self.client.post("/api/sandbox/run", json={"code": "print(1)"})
        assert res.status_code == 401

    @patch("auth.strategies.jwt_strategy.is_blacklisted", return_value=False)
    @patch("database.user_store.find_by_id")
    def test_sandbox_run_endpoint(self, mock_find, mock_bl):
        mock_find.return_value = self.user
        payload = {
            "code": "print('[RESULT] Win Rate: 65.0%')",
            "symbol": "BTC/USDT",
            "interval": "15m",
            "timeout": 4.0,
        }
        res = self.client.post("/api/sandbox/run", json=payload, headers=self.auth_headers)
        assert res.status_code == 200
        data = res.get_json()
        assert data["success"] is True
        assert data["metrics"]["win_rate"] == 65.0

    @patch("auth.strategies.jwt_strategy.is_blacklisted", return_value=False)
    @patch("database.user_store.find_by_id")
    def test_sandbox_templates_endpoint(self, mock_find, mock_bl):
        mock_find.return_value = self.user
        res = self.client.get("/api/sandbox/templates", headers=self.auth_headers)
        assert res.status_code == 200
        data = res.get_json()
        assert "templates" in data
        assert len(data["templates"]) >= 3

