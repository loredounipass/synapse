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


def test_execute_python_code_injects_ohlcv_and_market_context():
    context_data = {
        "symbol": "ETHUSDT",
        "timeframe": "1h",
        "market": "crypto",
        "provider": "binance",
        "precio": 3250.0,
        "history": {
            "opens": [3100.0, 3150.0, 3200.0],
            "highs": [3180.0, 3220.0, 3270.0],
            "lows": [3090.0, 3140.0, 3190.0],
            "closes": [3150.0, 3200.0, 3250.0],
            "volumes": [100.0, 150.0, 200.0],
            "rsi": [52.0, 58.0, 64.0],
            "macd_hist": [1.0, 2.0, 3.0],
            "ema50": [3050.0, 3060.0],  # mismatch length must be safely ignored
        },
    }
    code = """
assert "open" in df.columns and "high" in df.columns and "low" in df.columns
assert "ema50" not in df.columns
print(f"[RESULT] Market Symbol: {MARKET_CONTEXT['symbol']}")
print(f"[RESULT] Last Close: {df['close'][-1] if hasattr(df['close'], '__getitem__') else df['close'].iloc[-1]}")
"""
    res = execute_python_code(code=code, context_data=context_data, timeout=5.0)
    assert res["success"] is True, res["stderr"]
    assert res["metrics"]["market_symbol"] == "ETHUSDT"
    assert res["metrics"]["last_close"] == 3250.0


def test_mcp_sandbox_tools_dispatch():
    from services.chat.tools import run_tool_call
    from services.chat.config import CHAT_TOOLS

    tool_names = {t["function"]["name"] for t in CHAT_TOOLS}
    assert {"control_sandbox_ui", "get_sandbox_state", "list_sandbox_templates", "run_sandbox_code"} <= tool_names

    # 1. control_sandbox_ui
    res_ui, meta_ui = run_tool_call(
        "control_sandbox_ui",
        {"action": "open", "tab": "metrics"},
        prompt="abre el sandbox",
        owner_id="u1",
        current_session_id="s1",
    )
    assert res_ui["success"] is True
    assert meta_ui["sandbox_action"]["open_sandbox"] is True
    assert meta_ui["sandbox_action"]["tab"] == "metrics"

    # 2. get_sandbox_state
    res_state, _ = run_tool_call(
        "get_sandbox_state",
        {},
        prompt="lee el sandbox",
        owner_id="u1",
        current_session_id="s1",
        sandbox_state={"is_open": True, "active_tab": "editor", "code": "print(42)"},
    )
    assert res_state["is_open"] is True
    assert res_state["code"] == "print(42)"

    # 3. list_sandbox_templates with load_into_editor
    res_tpl, meta_tpl = run_tool_call(
        "list_sandbox_templates",
        {"template_id": "kelly_criterion", "load_into_editor": True},
        prompt="carga kelly",
        owner_id="u1",
        current_session_id="s1",
    )
    assert res_tpl["success"] is True
    assert meta_tpl["sandbox_action"]["open_sandbox"] is True
    assert "calculate_kelly" in meta_tpl["sandbox_action"]["code"]

    # 4. run_sandbox_code execute=True
    res_run, meta_run = run_tool_call(
        "run_sandbox_code",
        {"code": "print('[RESULT] Score: 99.5')", "execute": True},
        prompt="corre script",
        owner_id="u1",
        current_session_id="s1",
        indicator_data={
            "symbol": "BTCUSDT",
            "timeframe": "15m",
            "market": "crypto",
            "provider": "coinbase",
            "precio": 90000.0,
            "history": {"closes": [89000.0, 90000.0]},
        },
    )
    assert res_run["success"] is True
    assert res_run["metrics"]["score"] == 99.5
    assert meta_run["sandbox_action"]["open_sandbox"] is True
    assert meta_run["sandbox_action"]["output"]["metrics"]["score"] == 99.5


def test_stream_emits_sandbox_action_event():
    import json
    from unittest.mock import MagicMock
    from services.chat.stream import nvidia_chat_stream

    # Simula ronda 1: tool_call run_sandbox_code; ronda 2: respuesta final
    r1_chunks = [
        b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_sb","function":{"name":"run_sandbox_code","arguments":"{\\"code\\": \\"print(\\\\\\"[RESULT] Edge: 1.5\\\\\\")\\"}"}}]},"finish_reason":"tool_calls"}]}\n',
    ]
    r2_chunks = [
        b'data: {"choices":[{"delta":{"content":"Listo, ejecutado."},"finish_reason":"stop"}]}\n',
    ]

    class _FakeResp:
        def __init__(self, lines):
            self._lines = iter(lines)
        def __iter__(self):
            return self._lines
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    with patch("services.chat.context.get_api_key", return_value="test-key"), \
         patch("services.chat.stream.urlopen", side_effect=[_FakeResp(r1_chunks), _FakeResp(r2_chunks)]):
        events = list(nvidia_chat_stream(
            prompt="abre el sandbox y calcula edge",
            intent="casual",
            owner_id="u1",
            current_session_id="s1",
        ))

    sandbox_events = [e for e in events if e.get("type") == "sandbox_action"]
    assert len(sandbox_events) == 1
    assert sandbox_events[0]["open_sandbox"] is True
    assert sandbox_events[0]["output"]["metrics"]["edge"] == 1.5
    assert any(e.get("type") == "content" and "Listo" in e.get("chunk", "") for e in events)


def test_executor_injects_full_indicator_columns_and_timestamp():
    context_data = {
        "symbol": "ETH-PERP",
        "timeframe": "15m",
        "market": "crypto_perp",
        "provider": "kraken",
        "precio": 1673.6,
        "history": {
            "opens": [1670.0, 1671.0],
            "highs": [1675.0, 1680.0],
            "lows": [1668.0, 1669.0],
            "closes": [1672.0, 1673.6],
            "volumes": [500.0, 750.0],
            "times": [1732420000, 1732420900],
            "squeezeMomentum": [-0.5, -0.8],
            "squeezeState": ["on", "on"],
            "bb_upper": [1685.0, 1686.0],
            "bb_middle": [1672.0, 1673.0],
            "bb_lower": [1659.0, 1660.0],
            "plusDi": [18.0, 19.0],
            "minusDi": [25.0, 26.0],
        },
    }
    code = """
for col in ("timestamp", "squeeze_momentum", "squeeze_state", "bb_upper", "plus_di", "minus_di"):
    assert col in df.columns, f"Missing {col}"
print(f"[RESULT] Sqz State: {list(df['squeeze_state'])[-1]}")
print(f"[RESULT] First Ts: {list(df['timestamp'])[0]}")
"""
    res = execute_python_code(code=code, context_data=context_data, timeout=5.0)
    assert res["success"] is True, res["stderr"]
    assert res["metrics"]["sqz_state"] == "on"
    assert res["metrics"]["first_ts"] == 1732420000


def test_sandbox_tools_resilient_arg_parsing_and_casual_token_limit():
    from services.chat.tools_sandbox import handle_run_sandbox_code
    from services.chat.context import resolve_request_context

    # String "false" debe interpretarse como False, y timeout inválido debe usar default 5.0
    res, meta = handle_run_sandbox_code(
        {"code": "print(1)", "execute": "false", "timeout": "invalid"}
    )
    assert res["success"] is True
    assert res["executed"] is False
    assert meta["sandbox_action"]["action"] == "write"

    # Un prompt de backtest clasificado como 'casual' NO debe limitarse a 512 tokens
    with patch("services.chat.context.get_trading_system_prompt", return_value="sys"), \
         patch("services.chat.context.get_api_key", return_value="k"):
        ctx = resolve_request_context(
            prompt="abre el sandbox y haz un backtest de squeeze",
            model_key="nvidia-nemotron",
            temperature=None,
            max_tokens=None,
            history=None,
            global_context=None,
            indicator_data=None,
            intent="casual",
            web_search_enabled=False,
            streaming=True,
        )
    assert ctx["effective_max_tokens"] > 512

