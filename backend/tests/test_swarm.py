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
