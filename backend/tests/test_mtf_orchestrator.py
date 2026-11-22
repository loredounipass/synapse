import os
import sys
import unittest
from unittest.mock import MagicMock

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services.chat.mtf_orchestrator import (
    _evaluate_timeframe_quant,
    analyze_multi_timeframe_concurrently,
)
from services.chat.prompt import get_trading_system_prompt


class TestMTFOrchestratorAndMarketContext(unittest.TestCase):
    def test_evaluate_timeframe_quant_bullish(self):
        sample_bullish = {
            "timeframe": "1h",
            "precio": 1700.0,
            "ema50": 1650.0,
            "ema200": 1600.0,
            "rsi": 62.0,
            "macdHistogram": 1.25,
            "adx": 30.0,
            "plusDi": 28.0,
            "minusDi": 14.0,
            "buySignals": 8,
            "sellSignals": 1,
            "squeezeState": "off",
        }
        res = _evaluate_timeframe_quant(sample_bullish)
        self.assertEqual(res["timeframe"], "1h")
        self.assertEqual(res["bias"], "BULLISH")
        self.assertGreater(res["score"], 10.0)

    def test_evaluate_timeframe_quant_bearish(self):
        sample_bearish = {
            "timeframe": "4h",
            "precio": 1500.0,
            "ema50": 1600.0,
            "ema200": 1650.0,
            "rsi": 38.0,
            "macdHistogram": -2.5,
            "adx": 32.0,
            "plusDi": 12.0,
            "minusDi": 30.0,
            "buySignals": 1,
            "sellSignals": 9,
            "squeezeState": "off",
        }
        res = _evaluate_timeframe_quant(sample_bearish)
        self.assertEqual(res["timeframe"], "4h")
        self.assertEqual(res["bias"], "BEARISH")
        self.assertLess(res["score"], -10.0)

    def test_analyze_multi_timeframe_concurrently(self):
        def mock_fetch(symbol, tf, market, provider="coinbase"):
            is_bull = tf in ("1d", "4h", "1h", "15m")
            return {
                "timeframe": tf,
                "precio": 1700.0 if is_bull else 1690.0,
                "ema50": 1650.0 if is_bull else 1720.0,
                "ema200": 1600.0 if is_bull else 1750.0,
                "rsi": 60.0 if is_bull else 45.0,
                "macdHistogram": 1.0 if is_bull else -0.5,
                "adx": 28.0,
                "plusDi": 26.0 if is_bull else 15.0,
                "minusDi": 14.0 if is_bull else 25.0,
                "squeezeState": "on" if tf == "1h" else "off",
                "buySignals": 7 if is_bull else 2,
                "sellSignals": 2 if is_bull else 7,
                "neutralSignals": 1,
            }

        mtf_res = analyze_multi_timeframe_concurrently(
            mock_fetch,
            symbol="ETHUSDT",
            current_interval="15m",
            market="crypto_perp",
            provider="kraken",
        )

        self.assertIn("confluence_score", mtf_res)
        self.assertGreater(mtf_res["confluence_score"], 40)
        self.assertEqual(mtf_res["macro_trend"], "BULLISH")
        self.assertIn("1h", mtf_res["coiled_squeezes"])
        self.assertIn("MTF_CONFLUENCE_SCORE", mtf_res["summary_compact"])
        self.assertGreater(len(mtf_res["snapshots"]), 3)

    def test_prompt_specialization_crypto_perp(self):
        data = {
            "symbol": "ETHUSDT",
            "market": "crypto_perp",
            "provider": "kraken",
            "timeframe": "15m",
            "precio": 1677.20,
            "buySignals": 5,
            "sellSignals": 2,
            "neutralSignals": 1,
        }
        prompt = get_trading_system_prompt(indicator_data=data, intent="analysis")
        self.assertIn("CRYPTO PERPETUAL FUTURES (Kraken Futures)", prompt)
        self.assertIn("Funding Rate", prompt)
        self.assertIn("ALPHA SELECTIVO VS PACIENCIA ESTRATÉGICA", prompt)
        self.assertIn("Reward/Risk Ratio >= 2.0", prompt)

    def test_prompt_specialization_stock(self):
        data = {
            "symbol": "AAPL",
            "market": "stock",
            "provider": "alpaca",
            "timeframe": "1d",
            "precio": 225.50,
            "buySignals": 6,
            "sellSignals": 1,
            "neutralSignals": 1,
        }
        prompt = get_trading_system_prompt(indicator_data=data, intent="analysis")
        self.assertIn("EQUITIES / STOCK MARKET", prompt)
        self.assertIn("Pre-Market", prompt)
        self.assertIn("ALPHA SELECTIVO", prompt)


if __name__ == "__main__":
    unittest.main()
