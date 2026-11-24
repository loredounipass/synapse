"""Pruebas unitarias para el Enjambre Multiagente Asimétrico (Woody Swarm)."""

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
from services.chat.swarm.orchestrator import run_asymmetric_swarm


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
    )

    assert all(s["type"] == "agent_status" for s in statuses)
    by_agent = {}
    for s in statuses:
        by_agent.setdefault(s["agent"], []).append(s["status"])

    for tf in ("4h", "1h", "15m", "1m"):
        assert by_agent[tf] == ["running", "done"]
    assert by_agent["1d"] == ["running", "error"]
    assert by_agent["web"] == ["running", "done"]
