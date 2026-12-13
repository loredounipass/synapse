"""Pruebas unitarias para el Motor de Código y Sandbox Cuantitativo."""

import json
import pytest
from services.sandbox.executor import (
    execute_python_code,
    _parse_metrics_from_output,
    _parse_charts_from_output,
    MAX_CHART_POINTS,
)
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


def test_execute_python_code_extracts_backtest_charts_and_derives_drawdown():
    code = """
import json
payload = {
    "timestamps": [1700000000, 1700000900, 1700001800],
    "equity": [10000.0, 9000.0, 9900.0],
    "benchmark": [10000.0, 10100.0, 10200.0],
    "initial_capital": 10000.0,
    "trades": [{
        "entry_index": 0,
        "exit_index": 1,
        "entry_price": 100.0,
        "exit_price": 90.0,
        "return_pct": -10.0,
        "direction": "LONG",
    }],
    "candles": {
        "timestamp": [1700000000, 1700000900, 1700001800],
        "open": [99.0, 100.0, 91.0],
        "high": [101.0, 102.0, 100.0],
        "low": [98.0, 89.0, 90.0],
        "close": [100.0, 90.0, 99.0],
        "volume": [10.0, 12.0, 11.0],
    },
}
print("[RESULT] Return: -1%")
print("[CHART] " + json.dumps(payload))
"""
    result = execute_python_code(code=code, timeout=10.0)

    assert result["success"] is True
    assert result["metrics"]["return"] == -1
    assert "[CHART]" not in result["stdout"]
    assert result["charts"]["equity"] == [10000.0, 9000.0, 9900.0]
    assert result["charts"]["drawdown"] == pytest.approx([0.0, -10.0, -1.0])
    assert result["charts"]["candles"]["close"] == [100.0, 90.0, 99.0]
    assert result["charts"]["trades"][0]["entry_timestamp"] == 1700000000
    assert result["charts"]["trades"][0]["exit_timestamp"] == 1700000900


def test_backtest_charts_are_downsampled_without_losing_endpoints_or_trades():
    count = MAX_CHART_POINTS + 800
    payload = {
        "timestamps": list(range(count)),
        "equity": [10000.0 + i for i in range(count)],
        "trades": [{"entry_index": 0, "exit_index": count - 1, "entry_price": 1, "exit_price": 2}],
    }
    charts = _parse_charts_from_output("[CHART] " + json.dumps(payload))

    assert charts is not None
    assert len(charts["equity"]) == MAX_CHART_POINTS
    assert charts["equity"][0] == 10000.0
    assert charts["equity"][-1] == 10000.0 + count - 1
    assert charts["trades"][0]["exit_timestamp"] == count - 1


def test_backtest_template_emits_real_chart_series():
    template = get_template_by_id("backtest_ema_rsi")
    context = {"history": {"closes": [100.0 + index * 0.01 for index in range(500)]}}
    result = execute_python_code(code=template["code"], context_data=context, timeout=10.0)

    assert result["success"] is True
    assert len(result["charts"]["equity"]) == 500
    assert len(result["charts"]["drawdown"]) == 500
    assert "[CHART]" not in result["stdout"]


def test_scalar_script_skips_pandas_and_reports_timing_breakdown():
    code = """
import sys
print(f"[RESULT] Pandas Loaded: {int('pandas' in sys.modules)}")
"""
    result = execute_python_code(code=code, timeout=5.0)

    assert result["success"] is True, result["stderr"]
    assert result["metrics"]["pandas_loaded"] == 0
    assert result["timing"]["preparation_ms"] >= 0
    assert result["timing"]["execution_ms"] > 0
    assert result["timing"]["output_processing_ms"] >= 0
    assert result["timing"]["total_ms"] >= result["timing"]["execution_ms"]


def test_setup_parameters_are_injected_without_loading_pandas():
    setup_parameters = {
        "preset_name": "Train Selected",
        "global_rules": {"min_rr_ratio": 3.1},
        "indicators_config": {"adx": {"enabled": True, "min_adx": 24.5}},
        "active_indicator_ids": ["adx"],
        "user_configured": True,
    }
    code = """
import sys
assert SETUP_PARAMETERS["preset_name"] == "Train Selected"
print(f"[RESULT] Min RR: {SETUP_PARAMETERS['global_rules']['min_rr_ratio']}")
print(f"[RESULT] ADX Minimum: {SETUP_PARAMETERS['indicators_config']['adx']['min_adx']}")
print(f"[RESULT] Pandas Loaded: {int('pandas' in sys.modules)}")
"""
    result = execute_python_code(code=code, setup_parameters=setup_parameters, timeout=5.0)

    assert result["success"] is True, result["stderr"]
    assert result["metrics"]["min_rr"] == 3.1
    assert result["metrics"]["adx_minimum"] == 24.5
    assert result["metrics"]["pandas_loaded"] == 0


def test_binary_backtest_dataset_injection_preserves_aliases_and_rows():
    count = 2000
    dataset = {
        "series": {
            "close": [100.0 + i * 0.01 for i in range(count)],
            "timestamp": list(range(count)),
            "stoch_k": [50.0] * count,
            "rsi_stoch_d": [55.0] * count,
        },
        "meta": {"symbol": "BTCUSDT", "interval": "15m", "market": "crypto", "provider": "binance"},
    }
    code = """
assert len(df) == 2000
assert "stochK" in df.columns and "rsiStochD" in df.columns
print(f"[RESULT] Rows: {len(df)}")
print(f"[RESULT] Last Close: {df['close'].iloc[-1]:.2f}")
"""
    result = execute_python_code(code=code, backtest_dataset=dataset, timeout=10.0)

    assert result["success"] is True, result["stderr"]
    assert result["metrics"]["rows"] == count
    assert result["metrics"]["last_close"] == 119.99
    assert result["timing"]["preparation_ms"] < result["timing"]["execution_ms"]


def test_chart_compaction_helper_preserves_endpoints_and_trade_timestamps():
    count = MAX_CHART_POINTS + 800
    code = f"""
import json
payload = {{
    "timestamps": list(range({count})),
    "equity": [10000.0 + i for i in range({count})],
    "candles": {{
        "timestamp": list(range({count})),
        "close": [100.0 + i for i in range({count})],
    }},
    "trades": [{{
        "entry_index": 0,
        "exit_index": {count - 1},
        "entry_price": 100.0,
        "exit_price": {99.0 + count},
    }}],
}}
compact = compact_chart_payload(payload)
print(f"[RESULT] Compact Equity: {{len(compact['equity'])}}")
print(f"[RESULT] Compact Candles: {{len(compact['candles']['close'])}}")
print("[CHART] " + json.dumps(compact, allow_nan=False))
"""
    result = execute_python_code(code=code, timeout=5.0)

    assert result["success"] is True, result["stderr"]
    assert result["metrics"]["compact_equity"] == MAX_CHART_POINTS
    assert result["metrics"]["compact_candles"] == MAX_CHART_POINTS
    assert result["charts"]["timestamps"][0] == 0
    assert result["charts"]["timestamps"][-1] == count - 1
    assert result["charts"]["trades"][0]["entry_timestamp"] == 0
    assert result["charts"]["trades"][0]["exit_timestamp"] == count - 1


def test_timeout_preserves_metrics_emitted_before_the_limit():
    code = """
import time
print("[RESULT] Partial Score: 7.5")
time.sleep(2.0)
"""
    result = execute_python_code(code=code, timeout=1.0)

    assert result["success"] is False
    assert result["timeout"] is True
    assert result["metrics"]["partial_score"] == 7.5
    assert "tiempo límite" in result["stderr"]
    assert result["timing"]["execution_ms"] >= 1000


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
    def test_sandbox_run_injects_saved_setup_parameters(self, mock_find, mock_bl):
        mock_find.return_value = self.user
        profile = {
            "preset_name": "Backtest Winner",
            "global_rules": {"min_rr_ratio": 2.8},
            "indicators_config": {"rsi": {"enabled": True, "oversold": 27}},
            "active_indicator_ids": ["rsi"],
            "user_configured": True,
        }
        code = "print(f\"[RESULT] Min RR: {SETUP_PARAMETERS['global_rules']['min_rr_ratio']}\")\nprint(f\"[RESULT] RSI Oversold: {SETUP_PARAMETERS['indicators_config']['rsi']['oversold']}\")"
        with patch("controllers.routes_sandbox.get_sandbox_setup_parameters", return_value=profile):
            res = self.client.post("/api/sandbox/run", json={"code": code}, headers=self.auth_headers)
        assert res.status_code == 200
        data = res.get_json()
        assert data["success"] is True
        assert data["metrics"]["min_rr"] == 2.8
        assert data["metrics"]["rsi_oversold"] == 27

    @patch("auth.strategies.jwt_strategy.is_blacklisted", return_value=False)
    @patch("database.user_store.find_by_id")
    def test_sandbox_templates_endpoint(self, mock_find, mock_bl):
        mock_find.return_value = self.user
        res = self.client.get("/api/sandbox/templates", headers=self.auth_headers)
        assert res.status_code == 200
        data = res.get_json()
        assert "templates" in data
        assert len(data["templates"]) >= 6

    def test_sandbox_libraries_requires_auth(self):
        res = self.client.get("/api/sandbox/libraries")
        assert res.status_code == 401

    @patch("auth.strategies.jwt_strategy.is_blacklisted", return_value=False)
    @patch("database.user_store.find_by_id")
    def test_sandbox_libraries_endpoint(self, mock_find, mock_bl):
        mock_find.return_value = self.user
        res = self.client.get("/api/sandbox/libraries", headers=self.auth_headers)
        assert res.status_code == 200
        data = res.get_json()
        assert "libraries" in data
        assert "summary" in data
        assert "categories" in data
        ids = {lib["id"] for lib in data["libraries"]}
        assert {"numpy", "pandas", "scipy", "sympy", "statsmodels", "scikit_learn", "ta", "math_stdlib"} <= ids
        assert data["summary"]["total_count"] == len(data["libraries"])

    @patch("auth.strategies.jwt_strategy.is_blacklisted", return_value=False)
    @patch("database.user_store.find_by_id")
    def test_sandbox_run_empty_code_returns_400(self, mock_find, mock_bl):
        mock_find.return_value = self.user
        res = self.client.post(
            "/api/sandbox/run",
            json={"code": "   \n\t  "},
            headers=self.auth_headers,
        )
        assert res.status_code == 400
        assert "obligatorio" in res.get_json().get("error", "")

    @patch("auth.strategies.jwt_strategy.is_blacklisted", return_value=False)
    @patch("database.user_store.find_by_id")
    def test_sandbox_run_runtime_error_returns_200_with_failed_result(self, mock_find, mock_bl):
        mock_find.return_value = self.user
        res = self.client.post(
            "/api/sandbox/run",
            json={"code": "raise RuntimeError('Error simulado en sandbox')"},
            headers=self.auth_headers,
        )
        assert res.status_code == 200
        data = res.get_json()
        assert data["success"] is False
        assert "RuntimeError" in data["stderr"]
        assert data["execution_time_ms"] > 0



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
print(f"[RESULT] Last Close: {df['close'].iloc[-1]}")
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


def test_mcp_sandbox_injects_saved_setup_parameters():
    from services.chat.tools import run_tool_call

    profile = {
        "preset_name": "OOS Accepted",
        "global_rules": {"min_confluence_score": 72},
        "indicators_config": {"rsi": {"enabled": True, "oversold": 26}},
        "active_indicator_ids": ["rsi"],
        "user_configured": True,
    }
    code = "print(f\"[RESULT] Confluence: {SETUP_PARAMETERS['global_rules']['min_confluence_score']}\")\nprint(f\"[RESULT] Oversold: {SETUP_PARAMETERS['indicators_config']['rsi']['oversold']}\")"
    with patch("services.chat.tools.get_sandbox_setup_parameters", return_value=profile):
        res, meta = run_tool_call(
            "run_sandbox_code",
            {"code": code, "execute": True},
            prompt="optimiza el winrate usando los parámetros guardados",
            owner_id="u1",
            current_session_id="s1",
        )

    assert res["success"] is True
    assert res["metrics"]["confluence"] == 72
    assert res["metrics"]["oversold"] == 26
    assert meta["setup_parameters_injected"] is True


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


@patch("services.chat.tools_sandbox.execute_python_code")
def test_mcp_sends_full_charts_to_ui_but_only_summary_to_model(mock_execute):
    from services.chat.tools_sandbox import handle_run_sandbox_code

    mock_execute.return_value = {
        "success": True,
        "stdout": "[RESULT] Return: 2%",
        "stderr": "",
        "execution_time_ms": 12.0,
        "metrics": {"return": 2},
        "charts": {
            "timestamps": [1, 2],
            "equity": [100, 102],
            "drawdown": [0, 0],
            "candles": {"close": [10, 11]},
            "trades": [{"entry_price": 10, "exit_price": 11}],
        },
        "error": None,
        "timeout": False,
    }
    result, meta = handle_run_sandbox_code({"code": "print('ok')"})

    assert "charts" not in result
    assert result["chart_summary"]["equity_points"] == 2
    assert result["chart_summary"]["available_views"] == ["equity", "drawdown", "price_and_trades"]
    assert meta["sandbox_action"]["output"]["charts"]["equity"] == [100, 102]


@patch("services.chat.tools_sandbox.execute_python_code")
def test_mcp_explicit_timeout_reports_clear_self_debug_instruction(mock_execute):
    from services.chat.tools_sandbox import handle_run_sandbox_code

    mock_execute.return_value = {
        "success": False,
        "stdout": "",
        "stderr": "Ejecución abortada: tiempo límite de 20.0s excedido.",
        "execution_time_ms": 20000.0,
        "metrics": {},
        "charts": None,
        "error": "TimeoutExpired",
        "timeout": True,
    }
    result, meta = handle_run_sandbox_code({"code": "for params in grid: pass", "timeout": 20})

    assert meta["success"] is False
    assert "timeout explícito" in result["self_debug_instruction"].lower()


def test_templates_include_scientific_models():
    ids = {t["id"] for t in get_all_templates()}
    assert {
        "backtest_ema_rsi",
        "kelly_criterion",
        "monte_carlo",
        "scipy_ornstein_uhlenbeck_fft",
        "statsmodels_arima_adf",
        "sklearn_timeseries_ml",
    } <= ids


def test_list_sandbox_libraries_mcp_and_unlimited_timeout():
    from services.chat.tools import run_tool_call
    from services.chat.config import CHAT_TOOLS
    from services.chat.tools_sandbox import _parse_timeout

    tool_names = {t["function"]["name"] for t in CHAT_TOOLS}
    assert "list_sandbox_libraries" in tool_names
    assert {
        "sandbox_list_files",
        "sandbox_read_file",
        "sandbox_write_file",
        "sandbox_patch_file",
        "sandbox_delete_file",
        "sandbox_rename_file",
    } <= tool_names

    assert _parse_timeout(None) is None
    assert _parse_timeout(999) == 999.0
    assert _parse_timeout(0.1) == 0.1

    res, meta = run_tool_call(
        "list_sandbox_libraries",
        {"category": "Estadísticas", "open_menu": True},
        prompt="abre menu de librerias de estadisticas",
        owner_id="u1",
        current_session_id="s1",
    )
    assert res["success"] is True
    assert len(res["libraries"]) >= 1
    assert meta["sandbox_action"]["action"] == "open_libraries_menu"
    assert meta["sandbox_action"]["open_sandbox"] is True
    assert meta["sandbox_action"]["open_libraries_menu"] is True
    assert meta["sandbox_action"]["tab"] == "editor"


def test_executor_utf8_fallback_50_candles_and_flexible_metrics():
    code = """
assert df is not None
assert len(df) == 50
for col in ("open", "high", "low", "close", "volume", "timestamp"):
    assert col in df.columns
print("Flujo → Análisis ═ OK")
print("[RESULT] Profit Factor: 1.85x")
print("[RESULT] Net Return: +12.4%")
print("[RESULT] Win Rate: 68.5% (12/18)")
"""
    res = execute_python_code(code=code, context_data=None, timeout=10.0)
    assert res["success"] is True, res["stderr"]
    assert "Flujo → Análisis ═ OK" in res["stdout"]
    assert res["metrics"]["profit_factor"] == 1.85
    assert res["metrics"]["net_return"] == 12.4
    assert res["metrics"]["win_rate"] == 68.5


def test_stream_emits_sandbox_action_for_list_libraries():
    from services.chat.stream import nvidia_chat_stream

    r1_chunks = [
        b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_lib","function":{"name":"list_sandbox_libraries","arguments":"{\\"open_menu\\": true}"}}]},"finish_reason":"tool_calls"}]}\n',
    ]
    r2_chunks = [
        'data: {"choices":[{"delta":{"content":"Menú de librerías abierto."},"finish_reason":"stop"}]}\n'.encode("utf-8"),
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
            prompt="abre el menú de librerías del sandbox",
            intent="casual",
            owner_id="u1",
            current_session_id="s1",
        ))

    sandbox_events = [e for e in events if e.get("type") == "sandbox_action"]
    assert len(sandbox_events) == 1
    assert sandbox_events[0]["action"] == "open_libraries_menu"
    assert sandbox_events[0]["open_libraries_menu"] is True
    assert sandbox_events[0]["open_sandbox"] is True


def test_sandbox_self_healing_loop_receives_terminal_log_and_fixes_error():
    import json
    from services.chat.stream import nvidia_chat_stream

    recorded_tool_msgs = []

    class _FakeResp:
        def __init__(self, lines):
            self._lines = iter(lines)
        def __iter__(self):
            return self._lines
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    round_counter = {"n": 0}

    def fake_urlopen(req, timeout=None):
        body = json.loads(req.data.decode("utf-8"))
        for msg in body.get("messages", []):
            if msg.get("role") == "tool" and msg not in recorded_tool_msgs:
                recorded_tool_msgs.append(msg)

        round_counter["n"] += 1
        if round_counter["n"] == 1:
            return _FakeResp([
                b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c_fail","function":{"name":"run_sandbox_code","arguments":"{\\"code\\": \\"print(\\\\\\"step1\\\\\\")\\\\nprint(undefined_var)\\"}"}}]},"finish_reason":"tool_calls"}]}\n',
            ])
        if round_counter["n"] == 2:
            return _FakeResp([
                b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c_state","function":{"name":"get_sandbox_state","arguments":"{}"}}]},"finish_reason":"tool_calls"}]}\n',
            ])
        if round_counter["n"] == 3:
            return _FakeResp([
                b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c_fix","function":{"name":"run_sandbox_code","arguments":"{\\"code\\": \\"print(\\\\\\"[RESULT] Win Rate: 72.0%\\\\\\")\\"}"}}]},"finish_reason":"tool_calls"}]}\n',
            ])
        return _FakeResp([
            b'data: {"choices":[{"delta":{"content":"Error corregido y backtest ejecutado con Win Rate 72.0%."},"finish_reason":"stop"}]}\n',
        ])

    with patch("services.chat.context.get_api_key", return_value="test-key"), \
         patch("services.chat.stream.urlopen", side_effect=fake_urlopen):
        events = list(nvidia_chat_stream(
            prompt="haz un backtest y corrige si hay errores",
            intent="casual",
            owner_id="u1",
            current_session_id="s1",
        ))

    # 1) Tool 1 (run_sandbox_code fallido): entregó stdout + stderr + terminal_log + self_debug_instruction
    fail_payload = json.loads(recorded_tool_msgs[0]["content"])
    assert fail_payload["success"] is False
    assert "NameError" in fail_payload["stderr"]
    assert fail_payload["terminal_log"]["exit_code"] == 1
    assert fail_payload["terminal_log"]["has_error"] is True
    assert "step1" in fail_payload["terminal_log"]["stdout"]
    assert "self_debug_instruction" in fail_payload

    # 2) Tool 2 (get_sandbox_state en el mismo turno): vio el estado vivo actualizado con el error
    state_payload = json.loads(recorded_tool_msgs[1]["content"])
    assert state_payload["is_open"] is True
    assert state_payload["terminal_log"]["has_error"] is True
    assert "NameError" in state_payload["terminal_log"]["stderr"]

    # 3) Tool 3 (run_sandbox_code corregido): EXIT 0 + métrica recuperada
    fix_payload = json.loads(recorded_tool_msgs[2]["content"])
    assert fix_payload["success"] is True
    assert fix_payload["terminal_log"]["exit_code"] == 0
    assert fix_payload["metrics"]["win_rate"] == 72.0

    sb_actions = [e for e in events if e.get("type") == "sandbox_action"]
    assert len(sb_actions) == 2
    assert sb_actions[0]["output"]["success"] is False
    assert sb_actions[1]["output"]["success"] is True
    assert any(e.get("type") == "content" and "72.0%" in e.get("chunk", "") for e in events)


def test_casual_error_prompt_receives_active_sandbox_terminal_log():
    from services.chat.context import resolve_request_context

    with patch("services.chat.context.get_api_key", return_value="k"):
        ctx = resolve_request_context(
            prompt="corrige ese error por favor",
            model_key="nvidia-nemotron",
            temperature=None,
            max_tokens=None,
            history=None,
            global_context=None,
            indicator_data=None,
            intent="casual",
            web_search_enabled=False,
            streaming=True,
            sandbox_state={
                "is_open": True,
                "active_tab": "terminal",
                "code": "ret = 1 / 0",
                "last_output": {
                    "success": False,
                    "stdout": "Iniciando backtest...",
                    "stderr": "ZeroDivisionError: division by zero",
                    "execution_time_ms": 12.0,
                },
            },
        )

    assert "ACTIVE QUANT SANDBOX TERMINAL LOG (ERROR DETECTED)" in ctx["system_prompt"]
    assert "ZeroDivisionError: division by zero" in ctx["system_prompt"]
    assert "Iniciando backtest..." in ctx["system_prompt"]
    assert "SELF-HEALING REQUIRED" in ctx["system_prompt"]
    assert ctx["effective_max_tokens"] > 512


def test_parse_metrics_advanced_edge_cases():
    stdout = """
    Calculando métricas del sistema...
    [RESULT] Max Drawdown: -14.85%
    [RESULT] Return: +24.12%
    [RESULT] Profit Factor: 2.35x
    [RESULT] Avg Slippage: 15bps
    [RESULT] Latency: 22.5ms
    [RESULT] Win Rate: 68.4% (35/51)
    [RESULT] Net Profit: $14,250.80
    [RESULT] Market Regime: High Volatility Bullish
    [RESULT] Kelly Criterion (Half): 0.125
    [RESULT] Total Trades: 51
    [RESULT] Sharpe Ratio: -0.45
    """
    m = _parse_metrics_from_output(stdout)
    assert m["max_drawdown"] == -14.85
    assert m["return"] == 24.12
    assert m["profit_factor"] == 2.35
    assert m["avg_slippage"] == 15
    assert m["latency"] == 22.5
    assert m["win_rate"] == 68.4
    assert m["net_profit"] == 14250.8
    assert m["market_regime"] == "High Volatility Bullish"
    assert m["kelly_criterion_half"] == 0.125
    assert m["total_trades"] == 51
    assert m["sharpe_ratio"] == -0.45


def test_execute_python_code_stdout_preserves_long_logs_and_truncates_over_max():
    from services.sandbox.executor import MAX_OUTPUT_CHARS
    code = f"""
print("A" * ({MAX_OUTPUT_CHARS} + 2000))
print("[RESULT] Truncated Edge: 3.5")
"""
    res = execute_python_code(code=code, timeout=10.0)
    assert res["success"] is True
    assert "[Salida truncada]" in res["stdout"]
    assert len(res["stdout"]) <= MAX_OUTPUT_CHARS + 100


def test_execute_python_code_empty_and_whitespace_validation():
    for empty_val in ("", "   \n\t  ", None):
        res = execute_python_code(code=empty_val, timeout=5.0)
        assert res["success"] is False
        assert res["stderr"] == "Código vacío."
        assert res["execution_time_ms"] == 0.0
        assert res["metrics"] == {}


def test_execute_python_code_runtime_exceptions_capture():
    res_div = execute_python_code(code="val = 10 / 0", timeout=5.0)
    assert res_div["success"] is False
    assert "ZeroDivisionError" in res_div["stderr"]
    assert res_div["execution_time_ms"] > 0

    res_name = execute_python_code(code="print(var_que_no_existe_123)", timeout=5.0)
    assert res_name["success"] is False
    assert "NameError" in res_name["stderr"]


def test_sandbox_libraries_search_and_query_filtering():
    from services.chat.tools_sandbox import handle_list_sandbox_libraries

    # Filtrar por Machine Learning
    res_ml, _ = handle_list_sandbox_libraries({"category": "Machine Learning"})
    assert res_ml["success"] is True
    ml_ids = [l["id"] for l in res_ml["libraries"]]
    assert "scikit_learn" in ml_ids

    # Filtrar por Estadística (normalización de acento)
    res_stats, _ = handle_list_sandbox_libraries({"category": "Estadística"})
    assert res_stats["success"] is True
    stat_ids = [l["id"] for l in res_stats["libraries"]]
    assert "statsmodels" in stat_ids

    # Filtrar por categoría inexistente
    res_none, _ = handle_list_sandbox_libraries({"category": "inexistente_xyz_categoria"})
    assert res_none["success"] is True
    assert len(res_none["libraries"]) == 0


def test_executor_custom_market_meta_and_ohlcv_resilience():
    context_data = {
        "symbol": "SOLUSDT",
        "timeframe": "5m",
        "market": "crypto",
        "provider": "binance",
        "precio": 195.5,
        "adx": 34.2,
        "mfi": 61.5,
        "buyerPercent": 58.0,
        "history": {
            "closes": [190.0, 192.0, 195.5],
            "adx": [30.0, 32.0, 34.2],
            "mfi": [55.0, 58.0, 61.5],
        },
    }
    code = """
assert MARKET_CONTEXT.get("buyerPercent") == 58.0
assert MARKET_CONTEXT.get("adx") == 34.2
assert "adx" in df.columns
assert "mfi" in df.columns
print(f"[RESULT] Mean ADX: {df['adx'].mean():.2f}")
print(f"[RESULT] Buyer Pct: {MARKET_CONTEXT['buyerPercent']}")
"""
    res = execute_python_code(code=code, context_data=context_data, timeout=5.0)
    assert res["success"] is True, res["stderr"]
    assert res["metrics"]["mean_adx"] == 32.07
    assert res["metrics"]["buyer_pct"] == 58


def test_completion_non_streaming_sandbox_self_healing_loop():
    import json
    from services.chat.completion import nvidia_chat

    class _FakeResp:
        def __init__(self, data_dict):
            self._raw = json.dumps(data_dict).encode("utf-8")
        def read(self):
            return self._raw
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    resp_round1 = _FakeResp({
        "choices": [{
            "message": {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": "c_fail_ns",
                    "type": "function",
                    "function": {
                        "name": "run_sandbox_code",
                        "arguments": json.dumps({"code": "raise ValueError('fallo simulado en test')"})
                    }
                }]
            }
        }]
    })

    resp_round2 = _FakeResp({
        "choices": [{
            "message": {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": "c_fix_ns",
                    "type": "function",
                    "function": {
                        "name": "run_sandbox_code",
                        "arguments": json.dumps({
                            "code": "print('[RESULT] Sharpe Ratio: 2.15')\nprint('[RESULT] Sortino: 3.10')"
                        })
                    }
                }]
            }
        }]
    })

    resp_round3 = _FakeResp({
        "choices": [{
            "message": {
                "role": "assistant",
                "content": "Backtest corregido y ejecutado exitosamente con Sharpe Ratio 2.15 y Sortino 3.10.",
                "tool_calls": []
            }
        }]
    })

    with patch("services.chat.context.get_api_key", return_value="test-key"), \
         patch("services.chat.completion.urlopen", side_effect=[resp_round1, resp_round2, resp_round3]):
        content, tools_used = nvidia_chat(
            prompt="ejecuta el backtest y si falla corrígelo",
            intent="casual",
            owner_id="u1",
            current_session_id="s1",
        )

    assert "Backtest corregido" in content
    assert len(tools_used) == 2
    assert tools_used[0]["success"] is False
    assert tools_used[1]["success"] is True
    assert tools_used[1]["metrics_count"] == 2
    assert tools_used[1]["sandbox_action"]["output"]["metrics"]["sharpe_ratio"] == 2.15
    assert tools_used[1]["sandbox_action"]["output"]["metrics"]["sortino"] == 3.1


def test_stream_parallel_sandbox_tool_calls_in_single_turn():
    from services.chat.stream import nvidia_chat_stream

    r1_chunks = [
        b'data: {"choices":[{"delta":{"tool_calls":['
        b'{"index":0,"id":"c_ui_p","function":{"name":"control_sandbox_ui","arguments":"{\\"action\\": \\"open\\", \\"tab\\": \\"editor\\"}"}},'
        b'{"index":1,"id":"c_run_p","function":{"name":"run_sandbox_code","arguments":"{\\"code\\": \\"print(\\\\\\"[RESULT] Alpha: 4.8%\\\\\\")\\"}"}}'
        b']},"finish_reason":"tool_calls"}]}\n',
    ]
    r2_chunks = [
        b'data: {"choices":[{"delta":{"content":"Sandbox configurado y ejecutado con Alpha 4.8%."},"finish_reason":"stop"}]}\n',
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
            prompt="abre el sandbox y calcula el alpha",
            intent="casual",
            owner_id="u1",
            current_session_id="s1",
        ))

    sb_actions = [e for e in events if e.get("type") == "sandbox_action"]
    assert len(sb_actions) == 2
    assert sb_actions[0]["action"] == "open"
    assert sb_actions[0]["tab"] == "editor"
    assert sb_actions[1]["action"] == "run"
    assert sb_actions[1]["output"]["metrics"]["alpha"] == 4.8
    assert any("Alpha 4.8%" in e.get("chunk", "") for e in events if e.get("type") == "content")


def test_sandbox_json_dumps_handles_int64_and_nan_in_chart_payload():
    code = """
import json
import numbers
from datetime import datetime, timezone

class int64:
    def __init__(self, value):
        self._v = int(value)
    def __int__(self):
        return self._v
    def __index__(self):
        return self._v

numbers.Integral.register(int64)

class ArrayLike:
    def __init__(self, data):
        self._data = data
    def tolist(self):
        return list(self._data)

# Simula un chart_payload emitido sin compact_chart_payload y con int64 + NaN + ArrayLike
chart_payload = {
    "timestamps": ArrayLike([int64(1700000000), int64(1700000900), int64(1700001800)]),
    "equity": [1000.0, 1020.0, float("nan")],
    "initial_capital": int64(1000),
    "trades": [{
        "entry_index": int64(0),
        "exit_index": int64(1),
        "entry_timestamp": int64(1700000000),
        "exit_timestamp": datetime(2023, 11, 14, 22, 28, 20, tzinfo=timezone.utc),
        "entry_price": 2927.0,
        "exit_price": 2998.39,
        "return_pct": 2.44,
        "direction": "LONG",
    }],
    "candles": {
        "timestamp": [int64(1700000000), int64(1700000900), int64(1700001800)],
        "close": [2927.0, 2998.39, 3005.0],
        "ema50": [float("nan"), 2950.0, 2960.0],
    },
}
print("[CHART] " + json.dumps(chart_payload, allow_nan=False))
assert json.loads(json.dumps({int64(1): "ok"})) == {"1": "ok"}

try:
    json.dumps({"unsupported": object()})
    raise AssertionError("Should still raise TypeError for arbitrary non-JSON objects")
except TypeError:
    pass
print("[RESULT] Serialized Cleanly: 1")
"""
    res = execute_python_code(code=code, timeout=10.0)
    assert res["success"] is True, res["stderr"]
    assert res["stderr"].strip() == ""
    assert res["metrics"]["serialized_cleanly"] == 1
    assert res["charts"] is not None
    assert res["charts"]["timestamps"] == [1700000000, 1700000900, 1700001800]
    assert res["charts"]["equity"] == [1000.0, 1020.0, None]
    assert res["charts"]["trades"][0]["entry_index"] == 0
    assert res["charts"]["trades"][0]["exit_index"] == 1
    assert res["charts"]["candles"]["ema50"][0] is None


def test_compact_chart_payload_supports_array_sequences_and_integral_indices():
    count = MAX_CHART_POINTS + 400
    code = f"""
import json
import numbers

class FakeInt64:
    def __init__(self, v): self._v = int(v)
    def __int__(self): return self._v
    def __index__(self): return self._v

numbers.Integral.register(FakeInt64)

class Seq:
    def __init__(self, items): self._items = items
    def tolist(self): return list(self._items)

payload = {{
    "timestamps": Seq([FakeInt64(1700000000 + i * 900) for i in range({count})]),
    "equity": Seq([1000.0 + i for i in range({count})]),
    "candles": {{
        "timestamp": Seq([FakeInt64(1700000000 + i * 900) for i in range({count})]),
        "close": Seq([100.0 + i for i in range({count})]),
    }},
    "trades": [{{
        "entry_index": FakeInt64(5),
        "exit_index": FakeInt64({count - 1}),
        "entry_price": 105.0,
        "exit_price": 200.0,
    }}],
}}
compact = compact_chart_payload(payload)
assert isinstance(compact["trades"][0]["entry_index"], int)
assert compact["trades"][0]["entry_timestamp"] == 1700000000 + 5 * 900
assert compact["trades"][0]["exit_timestamp"] == 1700000000 + ({count - 1}) * 900
print("[CHART] " + json.dumps(compact, allow_nan=False))
"""
    res = execute_python_code(code=code, timeout=10.0)
    assert res["success"] is True, res["stderr"]
    assert len(res["charts"]["equity"]) == MAX_CHART_POINTS
    assert len(res["charts"]["candles"]["close"]) == MAX_CHART_POINTS
    assert res["charts"]["trades"][0]["entry_timestamp"] == 1700000000 + 5 * 900
    assert res["charts"]["trades"][0]["exit_timestamp"] == 1700000000 + (count - 1) * 900


def test_real_numpy_pandas_backtest_shift_and_int64_chart_serialization():
    pytest.importorskip("pandas")
    pytest.importorskip("numpy")
    context = {
        "history": {
            "opens": [100.0 + i for i in range(40)],
            "highs": [102.0 + i for i in range(40)],
            "lows": [99.0 + i for i in range(40)],
            "closes": [101.0 + i for i in range(40)],
            "volumes": [500.0 for _ in range(40)],
            "times": [1700000000 + i * 900 for i in range(40)],
        }
    }
    code = """
import json
import numpy as np
df["sig"] = df["close"] > 105.0
df["entry_signal"] = df["sig"] & (~df["sig"].shift(1).fillna(False))
entry_idx = np.where(df["entry_signal"].values)[0][0]
chart_payload = {
    "timestamps": df["timestamp"].values,
    "equity": np.linspace(1000.0, 1200.0, len(df)),
    "trades": [{"entry_index": entry_idx, "exit_index": np.int64(len(df) - 1), "entry_price": 106.0, "exit_price": 140.0}],
}
print("[CHART] " + json.dumps(chart_payload, allow_nan=False))
"""
    res = execute_python_code(code=code, context_data=context, timeout=10.0)
    assert res["success"] is True, res["stderr"]
    assert res["stderr"].strip() == ""
    assert res["charts"] is not None
    assert res["charts"]["trades"][0]["entry_timestamp"] == 1700000000 + int(res["charts"]["trades"][0]["entry_index"]) * 900


def test_modular_workspace_execution_with_imports_shared_context_and_generated_files():
    files = {
        "indicators/signal.py": (
            "from synapse_ctx import df, MARKET_CONTEXT\n"
            "def compute_mean():\n"
            "    return df['close'].mean(), MARKET_CONTEXT.get('symbol')\n"
        ),
        "main.py": (
            "from indicators.signal import compute_mean\n"
            "avg, sym = compute_mean()\n"
            "with open('summary.txt', 'w', encoding='utf-8') as f:\n"
            "    f.write(f'{sym}:{avg:.2f}')\n"
            "print(f'[RESULT] Mean Close: {avg:.2f}')\n"
        ),
    }
    context = {
        "symbol": "SOLUSDT",
        "history": {"closes": [100.0, 110.0, 120.0]},
    }
    res = execute_python_code(
        files=files,
        entrypoint="main.py",
        context_data=context,
        timeout=None,
    )
    assert res["success"] is True, res["stderr"]
    assert res["metrics"]["mean_close"] == 110.0
    assert res["entrypoint"] == "main.py"
    assert res["generated_files"]["summary.txt"] == "SOLUSDT:110.00"


def test_streaming_output_chunks_and_manual_stop_sandbox_run():
    import threading
    import time
    from services.sandbox.executor import stop_sandbox_run

    chunks = []
    run_id = "test_manual_stop_run_1"
    code = (
        "import time\n"
        "print('linea_1', flush=True)\n"
        "time.sleep(5)\n"
        "print('linea_final')\n"
    )

    def _stop_soon():
        time.sleep(0.45)
        stop_sandbox_run(run_id)

    t = threading.Thread(target=_stop_soon, daemon=True)
    t.start()
    res = execute_python_code(
        code=code,
        run_id=run_id,
        timeout=None,
        on_output_chunk=lambda stream, line: chunks.append((stream, line)),
    )
    t.join(timeout=1.0)

    assert res["success"] is False
    assert res["cancelled"] is True
    assert res["error"] == "CancelledByUser"
    assert any("linea_1" in line for _, line in chunks)


def test_mcp_modular_ide_tools_lifecycle_and_run_entrypoint():
    from services.chat.tools import run_tool_call
    from services.chat.tools_sandbox import merge_sandbox_state_from_action

    state = {"is_open": True, "active_tab": "editor", "files": {"main.py": "print('old')"}}

    # 1. Write modular helper
    res_w, meta_w = run_tool_call(
        "sandbox_write_file",
        {"path": "strategies/alpha.py", "content": "def get_edge():\n    return 2.75\n"},
        prompt="crea modulo alpha",
        owner_id="u1",
        current_session_id="s1",
        sandbox_state=state,
    )
    assert res_w["success"] is True
    merge_sandbox_state_from_action(state, meta_w["sandbox_action"])
    assert "strategies/alpha.py" in state["files"]

    # 2. Patch modular helper
    res_p, meta_p = run_tool_call(
        "sandbox_patch_file",
        {"path": "strategies/alpha.py", "edits": [{"old_text": "return 2.75", "new_text": "return 3.25"}]},
        prompt="ajusta edge",
        owner_id="u1",
        current_session_id="s1",
        sandbox_state=state,
    )
    assert res_p["success"] is True
    merge_sandbox_state_from_action(state, meta_p["sandbox_action"])
    assert "3.25" in state["files"]["strategies/alpha.py"]

    # 3. Read & list files
    res_l, _ = run_tool_call(
        "sandbox_list_files", {}, prompt="lista", owner_id="u1", current_session_id="s1", sandbox_state=state
    )
    assert res_l["count"] == 2
    res_r, _ = run_tool_call(
        "sandbox_read_file", {"path": "strategies/alpha.py"}, prompt="lee", owner_id="u1", current_session_id="s1", sandbox_state=state
    )
    assert "3.25" in res_r["content"]

    # 4. Write main.py importing strategies/alpha.py and run without inline code
    _, meta_m = run_tool_call(
        "sandbox_write_file",
        {"path": "main.py", "content": "from strategies.alpha import get_edge\nprint(f'[RESULT] Edge: {get_edge()}')\n", "set_entrypoint": True},
        prompt="escribe main",
        owner_id="u1",
        current_session_id="s1",
        sandbox_state=state,
    )
    merge_sandbox_state_from_action(state, meta_m["sandbox_action"])

    res_run, meta_run = run_tool_call(
        "run_sandbox_code",
        {"entrypoint": "main.py"},
        prompt="corre main",
        owner_id="u1",
        current_session_id="s1",
        sandbox_state=state,
    )
    assert res_run["success"] is True, res_run.get("stderr")
    assert res_run["metrics"]["edge"] == 3.25
    assert meta_run["entrypoint"] == "main.py"

    # 5. Rename & delete
    res_ren, meta_ren = run_tool_call(
        "sandbox_rename_file",
        {"old_path": "strategies/alpha.py", "new_path": "strategies/beta.py"},
        prompt="renombra",
        owner_id="u1",
        current_session_id="s1",
        sandbox_state=state,
    )
    assert res_ren["success"] is True
    merge_sandbox_state_from_action(state, meta_ren["sandbox_action"])
    assert "strategies/beta.py" in state["files"]

    res_del, meta_del = run_tool_call(
        "sandbox_delete_file",
        {"path": "strategies/beta.py"},
        prompt="borra",
        owner_id="u1",
        current_session_id="s1",
        sandbox_state=state,
    )
    assert res_del["success"] is True
    merge_sandbox_state_from_action(state, meta_del["sandbox_action"])
    assert "strategies/beta.py" not in state["files"]


def test_stream_emits_live_code_deltas_and_output_deltas():
    import time
    from services.chat.stream import nvidia_chat_stream

    r1_chunks = [
        b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c_live","function":{"name":"run_sandbox_code","arguments":"{\\"entrypoint\\": \\"main.py\\", \\"code\\": \\"print(\\\\\\"live_line\\\\\\")\\n"}}]},"finish_reason":null}]}\n',
        b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"print(\\\\\\"[RESULT] LiveScore: 88.5\\\\\\")\\"}"}}]},"finish_reason":"tool_calls"}]}\n',
    ]
    r2_chunks = [
        b'data: {"choices":[{"delta":{"content":"Ejecutado en vivo."},"finish_reason":"stop"}]}\n',
    ]

    class _FakeResp:
        def __init__(self, lines):
            self._lines = list(lines)
        def __iter__(self):
            for l in self._lines:
                time.sleep(0.05)
                yield l
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    with patch("services.chat.context.get_api_key", return_value="test-key"), \
         patch("services.chat.stream.urlopen", side_effect=[_FakeResp(r1_chunks), _FakeResp(r2_chunks)]):
        events = list(nvidia_chat_stream(
            prompt="escribe y corre en sandbox",
            intent="casual",
            owner_id="u1",
            current_session_id="s1",
        ))

    types = [e.get("type") for e in events]
    assert "sandbox_code_delta" in types
    assert "sandbox_exec_start" in types
    assert "sandbox_output_delta" in types
    assert any(e.get("type") == "sandbox_agent_start" and e.get("action") == "agent_start" for e in events)
    assert any(e.get("type") == "sandbox_output_delta" and "live_line" in e.get("chunk", "") for e in events)


def test_sandbox_store_path_validation():
    from database.sandbox_store import normalize_sandbox_path

    assert normalize_sandbox_path("strategies\\ema_v2.py") == "strategies/ema_v2.py"
    assert normalize_sandbox_path("/main.py/") == "main.py"
    for bad in ("", "../secret.py", "a/../b.py", "synapse_ctx.py", "__pycache__/x.pyc"):
        with pytest.raises(ValueError):
            normalize_sandbox_path(bad)


class TestSandboxIdeRoutes(TestSandboxRoutes):
    @patch("auth.strategies.jwt_strategy.is_blacklisted", return_value=False)
    @patch("database.user_store.find_by_id")
    @patch("database.sandbox_store.get_workspace")
    def test_sandbox_workspace_get(self, mock_ws, mock_find, mock_bl):
        mock_find.return_value = self.user
        mock_ws.return_value = {
            "workspace": {"id": "w1", "entrypoint_path": "main.py", "active_file_path": "main.py", "open_tabs": ["main.py"], "active_tab": "editor", "is_open": True},
            "files": [{"path": "main.py", "content": "print(1)", "language": "python", "last_modified_by": "user"}],
        }
        res = self.client.get("/api/sandbox/workspace", headers=self.auth_headers)
        assert res.status_code == 200
        assert res.get_json()["files"][0]["path"] == "main.py"

    @patch("auth.strategies.jwt_strategy.is_blacklisted", return_value=False)
    @patch("database.user_store.find_by_id")
    @patch("database.sandbox_store.upsert_file")
    def test_sandbox_files_put(self, mock_upsert, mock_find, mock_bl):
        mock_find.return_value = self.user
        mock_upsert.return_value = {"path": "mod.py", "content": "x = 1", "language": "python", "last_modified_by": "user"}
        res = self.client.put("/api/sandbox/files", json={"path": "mod.py", "content": "x = 1"}, headers=self.auth_headers)
        assert res.status_code == 200
        assert res.get_json()["file"]["path"] == "mod.py"

    @patch("auth.strategies.jwt_strategy.is_blacklisted", return_value=False)
    @patch("database.user_store.find_by_id")
    def test_sandbox_run_stream_endpoint(self, mock_find, mock_bl):
        mock_find.return_value = self.user
        res = self.client.post(
            "/api/sandbox/run/stream",
            json={"code": "print('hola_stream')\nprint('[RESULT] Ok: 1')"},
            headers=self.auth_headers,
        )
        assert res.status_code == 200
        body = res.get_data(as_text=True)
        assert '"type": "start"' in body
        assert '"type": "output"' in body
        assert "hola_stream" in body
        assert '"type": "result"' in body






