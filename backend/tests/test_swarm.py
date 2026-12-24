"""Pruebas unitarias para el Enjambre Multiagente Asimétrico (Woody Swarm)."""

import os

import pytest
from unittest.mock import MagicMock, patch

from services.chat.config import AVAILABLE_MODELS
from services.chat.swarm.protocols import (
    TimeframeReport,
    AsymmetricHypothesis,
    WebIntelReport,
    SwarmSynthesis,
)
from services.chat.swarm.timeframe_agent import (
    evaluate_timeframe_indicators,
    analyze_timeframe,
    TIMEFRAME_MODEL_ROUTING,
)
from services.chat.swarm.web_intelligence import (
    formulate_targeted_queries,
    run_web_intelligence,
)
from services.chat.swarm.orchestrator import SWARM_TIMEFRAMES, run_asymmetric_swarm


def test_protocols_to_dict():
    rep = TimeframeReport(
        timeframe="15m",
        bias="BULLISH",
        score=14.5,
        price=3100.0,
        model_used="nvidia-nemotron",
    )
    d = rep.to_dict()
    assert d["timeframe"] == "15m"
    assert d["bias"] == "BULLISH"
    assert d["score"] == 14.5
    assert d["price"] == 3100.0

    hyp = AsymmetricHypothesis(
        symbol="ETH/USDT",
        primary_timeframe="15m",
        dominant_bias="BULLISH",
        confluence_score=68.0,
    )
    d_hyp = hyp.to_dict()
    assert d_hyp["symbol"] == "ETH/USDT"
    assert d_hyp["dominant_bias"] == "BULLISH"


def test_evaluate_timeframe_indicators_bullish():
    data = {
        "timeframe": "1h",
        "precio": 3200.0,
        "ema50": 3100.0,
        "ema200": 2900.0,
        "rsi": 62.0,
        "macdHistogram": 12.5,
        "adx": 30.0,
        "plusDi": 28.0,
        "minusDi": 14.0,
        "buySignals": 4,
        "sellSignals": 1,
    }
    result = evaluate_timeframe_indicators(data)
    assert result["bias"] == "BULLISH"
    assert result["score"] > 5.0
    assert result["timeframe"] == "1h"


def test_evaluate_timeframe_indicators_bearish():
    data = {
        "timeframe": "4h",
        "precio": 2800.0,
        "ema50": 3000.0,
        "ema200": 3100.0,
        "rsi": 38.0,
        "macdHistogram": -15.0,
        "adx": 28.0,
        "plusDi": 12.0,
        "minusDi": 29.0,
        "buySignals": 0,
        "sellSignals": 5,
    }
    result = evaluate_timeframe_indicators(data)
    assert result["bias"] == "BEARISH"
    assert result["score"] < -5.0


def test_analyze_timeframe_model_routing():
    mock_fetch = MagicMock(return_value={
        "precio": 3000.0,
        "ema50": 2950.0,
        "rsi": 55.0,
    })
    rep_1m = analyze_timeframe("BTC/USDT", "1m", fetch_fn=mock_fetch)
    assert rep_1m.model_used == TIMEFRAME_MODEL_ROUTING["1m"]

    rep_1d = analyze_timeframe("BTC/USDT", "1d", fetch_fn=mock_fetch)
    assert rep_1d.model_used == TIMEFRAME_MODEL_ROUTING["1d"]

    for tf, model_key in TIMEFRAME_MODEL_ROUTING.items():
        assert model_key in AVAILABLE_MODELS, f"Swarm routing for {tf} points to unknown model {model_key}"


def test_formulate_targeted_queries():
    hyp_bull = AsymmetricHypothesis(
        symbol="ETH/USDT",
        primary_timeframe="15m",
        dominant_bias="BULLISH",
        confluence_score=75.0,
        coiled_squeezes=["1h"],
    )
    queries = formulate_targeted_queries(hyp_bull)
    assert len(queries) >= 1
    assert "ETH" in queries[0]
    assert "catalyst" in queries[0] or "breakout" in queries[0]


def test_run_web_intelligence_mock():
    hyp = AsymmetricHypothesis(
        symbol="SOL/USDT",
        primary_timeframe="15m",
        dominant_bias="BULLISH",
        confluence_score=60.0,
    )
    mock_search = MagicMock(return_value={
        "count": 2,
        "results": [
            {"title": "Solana surges on ETF inflow rumors", "snippet": "Massive institutional demand and breakout", "url": "https://sol.com"},
            {"title": "Solana network upgrade", "snippet": "TPS improves with new validator client", "url": "https://sol2.com"},
        ]
    })
    report = run_web_intelligence(hyp, search_fn=mock_search)
    assert report.sentiment_bias == "POSITIVE"
    assert len(report.findings) == 2
    assert len(report.macro_catalysts) >= 1


def test_run_asymmetric_swarm_synthesis():
    def dummy_fetch(sym, tf, mkt, provider="coinbase"):
        return {
            "precio": 3000.0,
            "ema50": 2900.0,
            "ema200": 2800.0,
            "rsi": 60.0,
            "macdHistogram": 5.0,
            "adx": 26.0,
            "plusDi": 22.0,
            "minusDi": 12.0,
            "buySignals": 3,
            "sellSignals": 0,
        }

    mock_search = MagicMock(return_value={
        "count": 1,
        "results": [{"title": "Crypto market rallies", "snippet": "Bitcoin and Ethereum break resistance", "url": "https://test.com"}]
    })

    synthesis = run_asymmetric_swarm(
        symbol="ETH/USDT",
        current_interval="15m",
        fetch_fn=dummy_fetch,
        search_fn=mock_search,
        include_web=True,
        use_llm=False,
    )

    assert synthesis.symbol == "ETH/USDT"
    assert synthesis.hypothesis.dominant_bias == "BULLISH"
    assert synthesis.recommended_action == "BUY"
    assert synthesis.final_confluence >= 30.0
    assert len(synthesis.timeframe_reports) == 5
    assert synthesis.suggested_backtest_code is not None
    assert "run_simulation" in synthesis.suggested_backtest_code


def test_swarm_barrier_ordering_specialists_before_hypothesis_and_web_before_main():
    """Verifica con delays reales que:
    1) Todos los 5 especialistas corren concurrentemente y TODOS terminan ANTES del agente web.
    2) El agente web recibe la hipótesis consolidada de los 5 especialistas (no espera al revés).
    3) El orquestador principal (SwarmSynthesis) espera tanto a los 5 especialistas como al agente web.
    """
    import threading
    import time

    events_log = []
    log_lock = threading.Lock()
    observed_hypothesis = {}

    delays = {"1d": 0.12, "4h": 0.08, "1h": 0.05, "15m": 0.03, "1m": 0.01}

    def slow_fetch(sym, tf, mkt, provider="coinbase"):
        time.sleep(delays.get(tf, 0.02))
        with log_lock:
            events_log.append(f"specialist_done:{tf}")
        return {
            "precio": 3000.0,
            "ema50": 2900.0,
            "ema200": 2800.0,
            "rsi": 62.0,
            "macdHistogram": 4.0,
            "adx": 28.0,
            "plusDi": 25.0,
            "minusDi": 12.0,
            "buySignals": 4,
            "sellSignals": 0,
        }

    def tracked_search(query, max_results=3, search_type="news"):
        with log_lock:
            events_log.append(f"web_search:{query}")
        time.sleep(0.05)
        return {
            "count": 1,
            "results": [{"title": "ETH rally catalyst breakout", "snippet": "surge inflow", "url": "https://eth.news/1"}],
        }

    from services.chat.swarm import orchestrator as orch_mod

    orig_web = orch_mod.run_web_intelligence

    def wrapped_web(hypothesis, search_fn=None, **kwargs):
        with log_lock:
            events_log.append("web_start")
            observed_hypothesis["alignments"] = dict(hypothesis.timeframe_alignments)
            observed_hypothesis["confluence"] = hypothesis.confluence_score
        res = orig_web(hypothesis=hypothesis, search_fn=search_fn, **kwargs)
        with log_lock:
            events_log.append("web_done")
        return res

    with patch.object(orch_mod, "run_web_intelligence", side_effect=wrapped_web):
        synthesis = run_asymmetric_swarm(
            symbol="ETHUSDT",
            current_interval="15m",
            market="crypto",
            provider="binance",
            fetch_fn=slow_fetch,
            search_fn=tracked_search,
            include_web=True,
            timeout_seconds=4.0,
            use_llm=False,
        )

    # 1) Los 5 especialistas debieron terminar ANTES de 'web_start' (incluido el más lento: 1d)
    web_start_idx = events_log.index("web_start")
    web_done_idx = events_log.index("web_done")
    for tf in ("1d", "4h", "1h", "15m", "1m"):
        spec_idx = events_log.index(f"specialist_done:{tf}")
        assert spec_idx < web_start_idx, f"{tf} terminó después del arranque web: {events_log}"

    # 2) El agente web recibió la hipótesis con los 5 marcos completos
    assert set(observed_hypothesis["alignments"].keys()) == {"1d", "4h", "1h", "15m", "1m"}
    assert observed_hypothesis["confluence"] > 0

    # 3) El orquestador principal solo retorna DESPUÉS de que terminó el agente web
    assert web_start_idx < web_done_idx
    assert synthesis.web_report is not None
    assert len(synthesis.web_report.findings) == 1
    assert synthesis.final_confluence > observed_hypothesis["confluence"]  # +5 ajuste positivo web


def test_swarm_timeout_marks_incomplete_specialists_cleanly():
    import time

    def stalled_fetch(sym, tf, mkt, provider="coinbase"):
        if tf == "1d":
            time.sleep(0.35)
        return {"precio": 100.0, "rsi": 55.0}

    synthesis = run_asymmetric_swarm(
        symbol="BTCUSDT",
        current_interval="15m",
        fetch_fn=stalled_fetch,
        include_web=False,
        timeout_seconds=0.1,
        use_llm=False,
    )
    assert set(synthesis.timeframe_reports.keys()) == {"1d", "4h", "1h", "15m", "1m"}
    assert "Timeout" in synthesis.timeframe_reports["1d"].notes


def test_swarm_synthesis_is_injected_into_main_agent_prompt_and_stream():
    from services.chat.prompt import get_trading_system_prompt
    from services.chat.stream import nvidia_chat_stream

    def ok_fetch(sym, tf, mkt, provider="coinbase"):
        return {"precio": 2000.0, "ema50": 1900.0, "rsi": 65.0, "adx": 30.0, "plusDi": 26.0, "minusDi": 12.0}

    mock_search = MagicMock(return_value={
        "count": 1,
        "results": [{"title": "ETH breakout news", "snippet": "bullish rally surge", "url": "https://example.com/eth"}],
    })

    syn = run_asymmetric_swarm(
        symbol="ETHUSDT",
        current_interval="15m",
        market="crypto",
        provider="binance",
        fetch_fn=ok_fetch,
        search_fn=mock_search,
        include_web=True,
        use_llm=False,
    )

    indicator_data = {
        "symbol": "ETHUSDT",
        "timeframe": "15m",
        "market": "crypto",
        "provider": "binance",
        "precio": 2000.0,
        "swarm_synthesis": syn.to_dict(),
    }

    prompt_text = get_trading_system_prompt(indicator_data, intent="analysis")
    assert "WOODY PRIME ASYMMETRIC SWARM SYNTHESIS" in prompt_text
    assert "ETH breakout news" in prompt_text
    assert "https://example.com/eth" in prompt_text

    # Verifica que nvidia_chat_stream emita las trazas del enjambre al frontend
    r1 = [b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1","function":{"name":"get_selected_market_data","arguments":"{}"}}]},"finish_reason":"tool_calls"}]}\n']
    r2 = [b'data: {"choices":[{"delta":{"content":"Analisis final consolidado."},"finish_reason":"stop"}]}\n']

    class _FakeResp:
        def __init__(self, lines):
            self._lines = iter(lines)
        def __iter__(self):
            return self._lines
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    with patch("services.chat.context.get_api_key", return_value="k"), \
         patch("services.chat.stream.urlopen", side_effect=[_FakeResp(r1), _FakeResp(r2)]):
        events = list(nvidia_chat_stream(
            prompt="analiza ETHUSDT",
            indicator_data=indicator_data,
            intent="analysis",
            owner_id="u1",
            current_session_id="s1",
        ))

    swarm_tools = [e for e in events if e.get("type") == "tool" and e.get("tool") == "woody_swarm"]
    assert len(swarm_tools) == 1
    assert swarm_tools[0]["specialists_count"] == 5
    assert any(e.get("type") == "thought" and "Enjambre Asimétrico" in e.get("chunk", "") for e in events)


def test_swarm_progress_callback_emits_live_agent_statuses():
    import time

    statuses = []

    def fetch_fn(sym, tf, mkt, provider="coinbase"):
        if tf == "1d":
            time.sleep(0.25)
        return {"precio": 2500.0, "rsi": 60.0}

    def search_fn(query, max_results=3, search_type="news"):
        return {"count": 1, "results": [{"title": "Rally", "snippet": "surge", "url": "https://x.com"}]}

    run_asymmetric_swarm(
        symbol="ETHUSDT",
        current_interval="15m",
        fetch_fn=fetch_fn,
        search_fn=search_fn,
        include_web=True,
        timeout_seconds=0.1,
        progress_cb=statuses.append,
        use_llm=False,
    )

    assert all(s["type"] == "agent_status" for s in statuses)
    by_agent = {}
    for s in statuses:
        by_agent.setdefault(s["agent"], []).append(s["status"])

    for tf in ("4h", "1h", "15m", "1m"):
        assert by_agent[tf] == ["running", "done"]
    assert by_agent["1d"] == ["running", "error"]
    assert by_agent["web"] == ["running", "done"]


def test_swarm_uses_user_agent_models_invokes_llm_and_verifies_handoff():
    """Verifica que:
    1) Los especialistas y el agente web ejecutan el modelo seleccionado por el usuario (no hardcodeado).
    2) El agente principal (Prime) espera y recibe en su prompt TODOS los outputs LLM + cuantitativos + web.
    3) El stream SSE emite `swarm_handoff` verificado antes de la respuesta de Prime.
    """
    from services.chat.prompt import get_trading_system_prompt
    from services.chat.stream import nvidia_chat_stream

    custom_models = {
        "1d": "nvidia-nemotron",
        "4h": "nvidia-nemotron",
        "1h": "nvidia-nemotron",
        "15m": "nvidia-nemotron-super-vl",
        "1m": "nvidia-nemotron",
        "web": "nvidia-nemotron-super-vl",
        "prime": "nvidia-nemotron-super-vl",
    }

    called_models = []

    def fake_llm_step(*, model_key, system_prompt, user_prompt, **kwargs):
        called_models.append(model_key)
        return {
            "ok": True,
            "text": f"Análisis real ejecutado por {model_key}",
            "model_key": model_key,
            "model_id": model_key,
            "mode": "llm",
            "reason": None,
        }

    def ok_fetch(sym, tf, mkt, provider="coinbase"):
        return {
            "precio": 2500.0,
            "ema50": 2400.0,
            "ema200": 2300.0,
            "rsi": 62.0,
            "adx": 28.0,
            "plusDi": 25.0,
            "minusDi": 12.0,
        }

    mock_search = MagicMock(return_value={
        "count": 1,
        "results": [{"title": "ETH institutional rally", "snippet": "surge inflow", "url": "https://eth.example/news"}],
    })

    with patch("services.chat.swarm.timeframe_agent.run_agent_llm_step", side_effect=fake_llm_step), \
         patch("services.chat.swarm.web_intelligence.run_agent_llm_step", side_effect=fake_llm_step):
        syn = run_asymmetric_swarm(
            symbol="ETHUSDT",
            current_interval="15m",
            market="crypto",
            provider="coinbase",
            fetch_fn=ok_fetch,
            search_fn=mock_search,
            include_web=True,
            agent_models=custom_models,
            use_llm=True,
        )

    assert syn.orchestrator_model == "nvidia-nemotron-super-vl"
    assert syn.timeframe_reports["1d"].model_used == "nvidia-nemotron"
    assert syn.timeframe_reports["1d"].execution_mode == "llm"
    assert "Análisis real ejecutado por nvidia-nemotron" in syn.timeframe_reports["1d"].llm_analysis
    assert syn.web_report.model_used == "nvidia-nemotron-super-vl"
    assert syn.web_report.execution_mode == "llm"
    assert "nvidia-nemotron-super-vl" in called_models
    assert syn.handoff_manifest["web_completed"] is True
    assert syn.handoff_manifest["models_used"]["prime"] == "nvidia-nemotron-super-vl"
    assert set(syn.handoff_manifest["specialists_completed"]) == {"1d", "4h", "1h", "15m", "1m"}

    indicator_data = {
        "symbol": "ETHUSDT",
        "timeframe": "15m",
        "market": "crypto",
        "provider": "coinbase",
        "precio": 2500.0,
        "swarm_synthesis": syn.to_dict(),
    }
    prompt_text = get_trading_system_prompt(indicator_data, intent="analysis")
    assert "Handoff Verification: Specialists Completed=" in prompt_text
    for tf in SWARM_TIMEFRAMES:
        specialist_output = syn.timeframe_reports[tf].llm_analysis
        assert specialist_output
        assert f"Specialist Analysis ({tf.upper()}): {specialist_output}" in prompt_text
    assert "Web Agent Synthesis: Análisis real ejecutado por nvidia-nemotron-super-vl" in prompt_text

    r1 = [b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1","function":{"name":"get_selected_market_data","arguments":"{}"}}]},"finish_reason":"tool_calls"}]}\n']
    r2 = [b'data: {"choices":[{"delta":{"content":"Listo."},"finish_reason":"stop"}]}\n']

    class _FakeResp:
        def __init__(self, lines):
            self._lines = iter(lines)
        def __iter__(self):
            return self._lines
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    with patch("services.chat.context.get_api_key", return_value="k"), \
         patch("services.chat.stream.urlopen", side_effect=[_FakeResp(r1), _FakeResp(r2)]):
        events = list(nvidia_chat_stream(
            prompt="analiza ETHUSDT",
            model_key="nvidia-nemotron-super-vl",
            indicator_data=indicator_data,
            intent="analysis",
            owner_id="u1",
            current_session_id="s1",
        ))

    handoffs = [e for e in events if e.get("type") == "swarm_handoff"]
    assert len(handoffs) == 1
    assert handoffs[0]["prime_model"] == "nvidia-nemotron-super-vl"
    assert handoffs[0]["web_completed"] is True
    assert set(handoffs[0]["specialists_completed"]) == {"1d", "4h", "1h", "15m", "1m"}


def test_backend_swarm_decline_and_confirmation_gate_and_agent_models_prefs():
    """Verifica en Flask que:
    1) Cuando swarm_decision='declined', NO corre ni MTF ni Swarm.
    2) Con enforce_backend_swarm_gate=True sin decisión, el backend devuelve swarm_confirmation_required.
    3) PATCH /api/chat/preferences valida y guarda agent_models.
    """
    from datetime import datetime, timezone
    from uuid import uuid4

    with patch("database.chat_store.initialize_database"), \
         patch("common.sockets.init_sockets"), \
         patch("gateways.stream_manager.init_market_streams"), \
         patch("services.setups.start_sentinel_daemon"):
        from app import app
        from auth.strategies import jwt_strategy

    app.config["TESTING"] = True
    client = app.test_client()
    uid = uuid4()
    sid = str(uuid4())
    token, _, _ = jwt_strategy.encode_access_token(str(uid))
    user = {
        "id": uid,
        "email": "swarm@synapse.com",
        "username": "swarm_tester",
        "is_active": True,
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc),
    }
    state = {
        "selected_model": "nvidia-nemotron",
        "web_search_enabled": False,
        "agent_models": {"1d": "nvidia-nemotron-super-vl", "prime": "nvidia-nemotron-super-vl"},
        "sessions": [{"id": sid, "title": "BTC Analysis", "symbol": "BTCUSDT", "messages": []}],
    }
    headers = {"Authorization": f"Bearer {token}"}

    with patch("app.user_store.find_by_id", return_value=user), \
         patch("auth.strategies.jwt_strategy.is_blacklisted", return_value=False), \
         patch("controllers.routes_chat.chat_store.get_state", return_value=state), \
         patch("controllers.routes_chat._get_cached_fn", return_value={"precio": 90000.0, "provider": "coinbase"}), \
         patch("controllers.routes_chat.analyze_multi_timeframe_concurrently") as mock_mtf, \
         patch("controllers.routes_chat.run_asymmetric_swarm") as mock_swarm, \
         patch("controllers.routes_chat.nvidia_chat", return_value=("Respuesta directa sin enjambre.", [])):
        # 1. Usuario dice NO -> CERO MTF y CERO Swarm
        res_decline = client.post(
            "/api/chat",
            headers=headers,
            json={
                "prompt": "analiza BTCUSDT en 15m",
                "session_id": sid,
                "swarm_decision": "declined",
                "skip_swarm": True,
                "confirmed_swarm": False,
            },
        )
        assert res_decline.status_code == 200
        mock_mtf.assert_not_called()
        mock_swarm.assert_not_called()

        # 2. Gate autoritativo en backend sin confirmación previa -> pide confirmación
        res_gate = client.post(
            "/api/chat",
            headers=headers,
            json={
                "prompt": "analiza BTCUSDT en 15m",
                "session_id": sid,
                "enforce_backend_swarm_gate": True,
            },
        )
        assert res_gate.status_code == 200
        assert res_gate.get_json()["type"] == "swarm_confirmation_required"
        mock_mtf.assert_not_called()
        mock_swarm.assert_not_called()

    # 3. PATCH /api/chat/preferences valida agent_models
    with patch("app.user_store.find_by_id", return_value=user), \
         patch("auth.strategies.jwt_strategy.is_blacklisted", return_value=False), \
         patch("controllers.routes_chat_sessions.chat_store.get_state", return_value=state), \
         patch("controllers.routes_chat_sessions.chat_store.update_preferences") as mock_upd:
        bad_res = client.patch(
            "/api/chat/preferences",
            headers=headers,
            json={"agent_models": {"1d": "modelo-inexistente"}},
        )
        assert bad_res.status_code == 400

        ok_res = client.patch(
            "/api/chat/preferences",
            headers=headers,
            json={"agent_models": {"1d": "nvidia-nemotron", "prime": "nvidia-nemotron-super-vl"}},
        )
        assert ok_res.status_code == 200
        mock_upd.assert_called_once()
        _, upd_kwargs = mock_upd.call_args
        assert upd_kwargs["agent_models"]["1d"] == "nvidia-nemotron"
        assert upd_kwargs["agent_models"]["prime"] == "nvidia-nemotron-super-vl"


def test_swarm_default_timeout_is_none_and_waits_for_all_specialists_before_web():
    """Verifica que por defecto (timeout_seconds=None) el orquestador espera a TODOS los
    especialistas sin cortarlos, luego corre el Agente Web y finalmente retorna la síntesis.
    """
    import inspect
    import concurrent.futures
    from services.chat.swarm import orchestrator as orch_mod

    sig = inspect.signature(run_asymmetric_swarm)
    assert sig.parameters["timeout_seconds"].default is None

    observed_as_completed_timeouts = []
    orig_as_completed = concurrent.futures.as_completed

    def spy_as_completed(fs, timeout=None):
        observed_as_completed_timeouts.append(timeout)
        return orig_as_completed(fs, timeout=timeout)

    def fetch_fn(sym, tf, mkt, provider="coinbase"):
        return {
            "precio": 95000.0,
            "ema50": 93000.0,
            "ema200": 90000.0,
            "rsi": 61.0,
            "adx": 27.0,
            "plusDi": 25.0,
            "minusDi": 12.0,
        }

    def search_fn(query, max_results=3, search_type="news"):
        return {"count": 1, "results": [{"title": "BTC catalyst", "snippet": "surge inflow", "url": "https://btc.news"}]}

    with patch.object(orch_mod.concurrent.futures, "as_completed", side_effect=spy_as_completed):
        syn = run_asymmetric_swarm(
            symbol="BTCUSDT",
            current_interval="15m",
            fetch_fn=fetch_fn,
            search_fn=search_fn,
            include_web=True,
            use_llm=False,
        )

    assert observed_as_completed_timeouts == [None]
    assert set(syn.handoff_manifest["specialists_completed"]) == {"1d", "4h", "1h", "15m", "1m"}
    assert syn.handoff_manifest["specialists_failed"] == []
    assert syn.handoff_manifest["web_completed"] is True


def test_prompt_orchestration_directive_only_on_success_not_swarm_error():
    from services.chat.prompt import get_trading_system_prompt

    err_prompt = get_trading_system_prompt(
        {"symbol": "BTCUSDT", "timeframe": "15m", "swarm_error": "upstream error"},
        intent="analysis",
    )
    assert "SWARM EXECUTION NOTICE" in err_prompt
    assert "ORCHESTRATION DIRECTIVE" not in err_prompt

    def ok_fetch(sym, tf, mkt, provider="coinbase"):
        return {"precio": 100.0, "ema50": 95.0, "rsi": 60.0}

    syn = run_asymmetric_swarm(
        symbol="BTCUSDT",
        current_interval="15m",
        fetch_fn=ok_fetch,
        include_web=False,
        use_llm=False,
    )
    ok_prompt = get_trading_system_prompt(
        {"symbol": "BTCUSDT", "timeframe": "15m", "swarm_synthesis": syn.to_dict()},
        intent="analysis",
    )
    assert "ORCHESTRATION DIRECTIVE" in ok_prompt


def test_routes_chat_sse_full_swarm_pipeline_specialists_then_web_then_prime():
    """Prueba end-to-end del endpoint SSE /api/chat:
    1) Corre MTF + 5 especialistas concurrentes y los espera a todos.
    2) Luego espera al Agente Web (con la hipótesis técnica previa).
    3) Entrega TODOS los outputs + ORCHESTRATION DIRECTIVE al Agente Principal (Prime).
    4) Verifica el orden cronológico de los eventos SSE recibidos por el cliente.
    """
    import json
    import time
    from datetime import datetime, timezone
    from uuid import uuid4

    with patch("database.chat_store.initialize_database"), \
         patch("common.sockets.init_sockets"), \
         patch("gateways.stream_manager.init_market_streams"), \
         patch("services.setups.start_sentinel_daemon"):
        from app import app
        from auth.strategies import jwt_strategy

    app.config["TESTING"] = True
    client = app.test_client()
    uid = uuid4()
    sid = str(uuid4())
    token, _, _ = jwt_strategy.encode_access_token(str(uid))
    user = {
        "id": uid,
        "email": "e2e_swarm@synapse.com",
        "username": "e2e_swarm",
        "is_active": True,
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc),
    }
    state = {
        "selected_model": "nvidia-nemotron",
        "web_search_enabled": True,
        "agent_models": {"1d": "nvidia-nemotron", "web": "nvidia-nemotron-super-vl", "prime": "nvidia-nemotron-super-vl"},
        "sessions": [{"id": sid, "title": "ETH Analysis", "symbol": "ETHUSDT", "messages": []}],
    }
    headers = {"Authorization": f"Bearer {token}"}

    timeline = []
    captured_prime_system_prompts = []

    def fake_cached(sym, tf, mkt, provider="coinbase"):
        if tf == "1d":
            time.sleep(0.06)
        return {
            "precio": 2600.0,
            "ema50": 2500.0,
            "ema200": 2300.0,
            "rsi": 63.0,
            "adx": 29.0,
            "plusDi": 25.0,
            "minusDi": 12.0,
            "provider": provider,
            "symbol": sym,
            "timeframe": tf,
            "market": mkt,
        }

    def fake_llm_step(*, model_key, system_prompt, user_prompt, **kwargs):
        if "Web Intelligence Agent" in system_prompt:
            timeline.append("web_llm")
            return {"ok": True, "text": "Síntesis web confirmada por LLM.", "model_key": model_key, "model_id": model_key, "mode": "llm", "reason": None}
        timeline.append("specialist_llm")
        return {"ok": True, "text": f"Lectura especialista con {model_key}.", "model_key": model_key, "model_id": model_key, "mode": "llm", "reason": None}

    def fake_web_search(query, max_results=3, search_type="news"):
        timeline.append("web_search")
        return {"count": 1, "results": [{"title": "ETH Rally ETF", "snippet": "surge inflow", "url": "https://eth.news/etf"}]}

    class _FakePrimeResp:
        def __init__(self, lines):
            self._lines = iter(lines)
        def __iter__(self):
            return self._lines
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    prime_round = {"n": 0}

    def fake_urlopen(req, timeout=None):
        body = json.loads(req.data.decode("utf-8"))
        for msg in body.get("messages", []):
            if msg.get("role") == "system" and msg.get("content") not in captured_prime_system_prompts:
                captured_prime_system_prompts.append(msg.get("content", ""))
        prime_round["n"] += 1
        if prime_round["n"] == 1:
            return _FakePrimeResp([
                b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c_mkt","function":{"name":"get_selected_market_data","arguments":"{}"}}]},"finish_reason":"tool_calls"}]}\n',
            ])
        timeline.append("prime_llm")
        return _FakePrimeResp([
            b'data: {"choices":[{"delta":{"content":"Veredicto final de Prime con todos los reportes."},"finish_reason":"stop"}]}\n',
        ])

    with patch("app.user_store.find_by_id", return_value=user), \
         patch("auth.strategies.jwt_strategy.is_blacklisted", return_value=False), \
         patch("controllers.routes_chat.chat_store.get_state", return_value=state), \
         patch("controllers.routes_chat._get_cached_fn", side_effect=fake_cached), \
         patch("services.chat.swarm.timeframe_agent.run_agent_llm_step", side_effect=fake_llm_step), \
         patch("services.chat.swarm.web_intelligence.run_agent_llm_step", side_effect=fake_llm_step), \
         patch("services.chat.swarm.web_intelligence.web_search", side_effect=fake_web_search), \
         patch("services.chat.context.get_api_key", return_value="test-key"), \
         patch("services.chat.stream.urlopen", side_effect=fake_urlopen):
        res = client.post(
            "/api/chat",
            headers=headers,
            json={
                "prompt": "analiza ETHUSDT completo",
                "session_id": sid,
                "symbol": "ETHUSDT",
                "interval": "15m",
                "market": "crypto",
                "provider": "coinbase",
                "swarm_decision": "confirmed",
                "confirmed_swarm": True,
                "stream": True,
            },
        )
        raw_sse = res.get_data(as_text=True)

    assert res.status_code == 200
    sse_events = []
    for line in raw_sse.splitlines():
        if line.startswith("data: "):
            try:
                sse_events.append(json.loads(line[6:]))
            except Exception:
                pass

    # Verificar orden global: especialistas -> web -> prime
    first_web_idx = timeline.index("web_search")
    prime_idx = timeline.index("prime_llm")
    assert all(i < first_web_idx for i, tag in enumerate(timeline) if tag == "specialist_llm")
    assert first_web_idx < timeline.index("web_llm") < prime_idx

    # Verificar eventos SSE de estado y handoff hacia Prime
    agent_seq = [(e.get("agent"), e.get("status")) for e in sse_events if e.get("type") == "agent_status"]
    for tf in ("1d", "4h", "1h", "15m", "1m"):
        assert (tf, "done") in agent_seq
    assert ("web", "done") in agent_seq
    assert ("prime", "running") in agent_seq
    assert ("prime", "done") in agent_seq

    web_done_sse = agent_seq.index(("web", "done"))
    prime_run_sse = agent_seq.index(("prime", "running"))
    for tf in ("1d", "4h", "1h", "15m", "1m"):
        assert agent_seq.index((tf, "done")) < agent_seq.index(("web", "running"))
    assert web_done_sse < prime_run_sse

    handoffs = [e for e in sse_events if e.get("type") == "swarm_handoff"]
    assert len(handoffs) == 1
    assert set(handoffs[0]["specialists_completed"]) == {"1d", "4h", "1h", "15m", "1m"}
    assert handoffs[0]["web_completed"] is True

    # Verificar que el Agente Principal recibió TODOS los outputs en su prompt
    assert len(captured_prime_system_prompts) == 1
    prime_sys = captured_prime_system_prompts[0]
    for tf_hdr in ("[1D]", "[4H]", "[1H]", "[15M]", "[1M]"):
        assert tf_hdr in prime_sys
    assert "Síntesis web confirmada por LLM." in prime_sys
    assert "https://eth.news/etf" in prime_sys
    assert "ORCHESTRATION DIRECTIVE" in prime_sys
    assert any(e.get("type") == "content" and "Veredicto final de Prime" in e.get("chunk", "") for e in sse_events)


def test_swarm_all_specialist_failures_reach_prime_without_false_completion():
    """Los cinco reportes de error llegan a Prime, pero ninguno cuenta como exitoso."""
    from services.chat.prompt import get_trading_system_prompt
    from services.chat.stream import nvidia_chat_stream

    with patch(
        "services.chat.swarm.orchestrator.analyze_timeframe",
        side_effect=RuntimeError("feed offline"),
    ):
        syn = run_asymmetric_swarm(
            symbol="BTCUSDT",
            current_interval="15m",
            include_web=False,
            use_llm=False,
        )

    manifest = syn.handoff_manifest
    assert manifest["specialists_completed"] == []
    assert set(manifest["specialists_failed"]) == set(SWARM_TIMEFRAMES)
    assert set(manifest["specialists_reported"]) == set(SWARM_TIMEFRAMES)
    assert manifest["specialists_pending"] == []

    prompt_text = get_trading_system_prompt(
        {"symbol": "BTCUSDT", "timeframe": "15m", "swarm_synthesis": syn.to_dict()},
        intent="analysis",
    )
    assert "Specialists Completed=[]" in prompt_text
    assert "Reports Received=5/5" in prompt_text
    assert "All 5 timeframe specialists and the Asymmetric Web Intelligence Agent" not in prompt_text
    for tf in SWARM_TIMEFRAMES:
        assert f"- [{tf.upper()}]" in prompt_text
        assert "Error en worker: feed offline" in prompt_text

    r1 = [b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1","function":{"name":"get_selected_market_data","arguments":"{}"}}]},"finish_reason":"tool_calls"}]}\n']
    r2 = [b'data: {"choices":[{"delta":{"content":"Prime recibio los errores."},"finish_reason":"stop"}]}\n']

    class _FakeResp:
        def __init__(self, lines):
            self._lines = iter(lines)

        def __iter__(self):
            return self._lines

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    with patch("services.chat.context.get_api_key", return_value="k"), \
         patch("services.chat.stream.urlopen", side_effect=[_FakeResp(r1), _FakeResp(r2)]):
        events = list(nvidia_chat_stream(
            prompt="analiza BTCUSDT",
            indicator_data={"symbol": "BTCUSDT", "timeframe": "15m", "swarm_synthesis": syn.to_dict()},
            intent="analysis",
            owner_id="u1",
            current_session_id="s1",
        ))

    handoff = next(e for e in events if e.get("type") == "swarm_handoff")
    assert handoff["specialists_completed"] == []
    assert set(handoff["specialists_failed"]) == set(SWARM_TIMEFRAMES)
    assert set(handoff["specialists_reported"]) == set(SWARM_TIMEFRAMES)
    assert handoff["web_enabled"] is False
    assert handoff["web_completed"] is False


def test_prime_prompt_preserves_partial_specialist_output_and_web_error():
    """Un fallo parcial no oculta los outputs correctos ni el error del agente web."""
    from services.chat.prompt import get_trading_system_prompt

    def fake_specialist(*, symbol, timeframe, provider, market, model_override=None, **kwargs):
        if timeframe == "4h":
            raise RuntimeError("4h feed offline")
        return TimeframeReport(
            timeframe=timeframe,
            bias="BULLISH",
            score=10.0,
            symbol=symbol,
            provider=provider,
            market=market,
            notes=f"notes::{timeframe}",
            model_used=model_override or "nvidia-nemotron",
            llm_analysis=f"OUTPUT::{timeframe}",
            execution_mode="llm",
        )

    with patch("services.chat.swarm.orchestrator.analyze_timeframe", side_effect=fake_specialist), \
         patch("services.chat.swarm.orchestrator.run_web_intelligence", side_effect=RuntimeError("web unavailable")):
        syn = run_asymmetric_swarm(
            symbol="ETHUSDT",
            current_interval="15m",
            include_web=True,
            use_llm=False,
        )

    assert set(syn.handoff_manifest["specialists_completed"]) == set(SWARM_TIMEFRAMES) - {"4h"}
    assert syn.handoff_manifest["specialists_failed"] == ["4h"]
    assert syn.handoff_manifest["web_completed"] is False
    assert syn.handoff_manifest["web_error"] == "web unavailable"

    prompt_text = get_trading_system_prompt(
        {"symbol": "ETHUSDT", "timeframe": "15m", "swarm_synthesis": syn.to_dict()},
        intent="analysis",
    )
    for tf in set(SWARM_TIMEFRAMES) - {"4h"}:
        assert f"Specialist Analysis ({tf.upper()}): OUTPUT::{tf}" in prompt_text
    assert "- [4H]" in prompt_text
    assert "Error en worker: 4h feed offline" in prompt_text
    assert "Web Completed=False" in prompt_text
    assert "Web Error=web unavailable" in prompt_text
    assert "Web intelligence did not complete" in prompt_text


@pytest.mark.skipif(
    os.getenv("RUN_LIVE_SWARM_TEST") != "1",
    reason="Prueba externa: ejecutar solo con RUN_LIVE_SWARM_TEST=1 y NVIDIA_API_KEY.",
)
def test_live_swarm_all_llm_agents_and_prime_receive_complete_handoff():
    """Sonda externa opcional: ejecuta 5 especialistas + web + Prime sin simular NVIDIA."""
    import json
    from pathlib import Path

    from dotenv import load_dotenv
    from services.chat.prompt import get_trading_system_prompt
    from services.chat.swarm.llm_runner import run_agent_llm_step

    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    if not os.getenv("NVIDIA_API_KEY"):
        pytest.skip("NVIDIA_API_KEY no configurada")

    # bolt/ultra/kimi/minimax no responden en esta cuenta NVIDIA (timeout o 404
    # "Not found for account"): la sonda usa por defecto un modelo verificado
    # como funcional y admite override puntual via LIVE_SWARM_MODEL.
    selected_model = os.getenv("LIVE_SWARM_MODEL", "nvidia-nemotron")
    agent_models = {
        key: selected_model
        for key in (*SWARM_TIMEFRAMES, "web", "prime")
    }

    def live_fetch(sym, tf, mkt, provider="coinbase"):
        return {
            "precio": 2600.0,
            "ema50": 2500.0,
            "ema100": 2400.0,
            "ema200": 2300.0,
            "rsi": 61.0,
            "macdHistogram": 4.0,
            "adx": 29.0,
            "plusDi": 26.0,
            "minusDi": 12.0,
            "buySignals": 4,
            "sellSignals": 0,
        }

    def deterministic_search(query, max_results=3, search_type="news"):
        return {
            "count": 1,
            "results": [{
                "title": "ETH institutional inflow and network upgrade",
                "snippet": "Institutional inflow surges after the successful network upgrade.",
                "url": "https://example.com/eth-live-swarm",
            }],
        }

    syn = run_asymmetric_swarm(
        symbol="ETHUSDT",
        current_interval="15m",
        market="crypto",
        provider="coinbase",
        fetch_fn=live_fetch,
        search_fn=deterministic_search,
        include_web=True,
        agent_models=agent_models,
        timeout_seconds=180.0,
        use_llm=True,
    )

    assert set(syn.handoff_manifest["specialists_completed"]) == set(SWARM_TIMEFRAMES)
    assert set(syn.handoff_manifest["specialists_reported"]) == set(SWARM_TIMEFRAMES)
    assert syn.handoff_manifest["specialists_pending"] == []
    assert syn.handoff_manifest["web_completed"] is True
    for tf in SWARM_TIMEFRAMES:
        report = syn.timeframe_reports[tf]
        assert report.execution_mode == "llm", f"{tf} no completó su llamada LLM"
        assert report.llm_analysis.strip(), f"{tf} devolvió un análisis vacío"
    assert syn.web_report is not None
    assert syn.web_report.execution_mode == "llm"
    assert syn.web_report.llm_synthesis.strip()

    prime_prompt = get_trading_system_prompt(
        {"symbol": "ETHUSDT", "timeframe": "15m", "swarm_synthesis": syn.to_dict()},
        intent="analysis",
    )
    for tf in SWARM_TIMEFRAMES:
        assert syn.timeframe_reports[tf].llm_analysis in prime_prompt
    assert syn.web_report.llm_synthesis in prime_prompt

    prime_result = run_agent_llm_step(
        model_key=selected_model,
        system_prompt=prime_prompt,
        user_prompt=(
            "Confirma en una sola frase que recibiste los cinco reportes temporales y el reporte web. "
            "No agregues recomendaciones financieras ni datos nuevos."
        ),
        timeout=120.0,
        max_tokens=300,
    )
    assert prime_result["ok"] is True, prime_result.get("reason")
    assert prime_result["text"].strip()

    print("\nLIVE_SWARM_OUTPUT=" + json.dumps({
        "specialists": {
            tf: {
                "mode": syn.timeframe_reports[tf].execution_mode,
                "analysis_chars": len(syn.timeframe_reports[tf].llm_analysis),
            }
            for tf in SWARM_TIMEFRAMES
        },
        "reported": syn.handoff_manifest["specialists_reported"],
        "pending": syn.handoff_manifest["specialists_pending"],
        "web": {
            "mode": syn.web_report.execution_mode,
            "synthesis_chars": len(syn.web_report.llm_synthesis),
        },
        "prime": {
            "ok": prime_result["ok"],
            "response_chars": len(prime_result["text"]),
            "preview": prime_result["text"][:240],
        },
    }, ensure_ascii=False))

