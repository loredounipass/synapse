"""Tests del system prompt con la capa microestructural nueva.

Verifica render completo (datos presentes), degradación honesta (datos
ausentes -> N/A, nunca inventados) y la eliminación del funding hardcodeado.
"""

import os
import sys
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services.chat.prompt import get_trading_system_prompt


def _base_data(market="crypto_perp", **over):
    data = {
        "symbol": "ETH-PERP",
        "market": market,
        "provider": "kraken" if market == "crypto_perp" else "coinbase",
        "timeframe": "15m",
        "precio": 1700.0,
        "buySignals": 5,
        "sellSignals": 2,
        "neutralSignals": 1,
        "atr14": 12.5,
        "pdh": 1725.0,
        "pdl": 1660.0,
        "marketStructure": {
            "trend": "bullish", "labels": ["HL", "HH", "HL"],
            "events": [{"type": "BOS", "direction": "bullish", "level": 1690.0,
                        "brokeAt": 1732400000 + 86400}],
            "lastEvent": {"type": "BOS", "direction": "bullish", "level": 1690.0,
                          "brokeAt": 1732400000 + 86400},
            "swingCount": 6, "dataSufficient": True,
        },
        "chaseAnalysis": {
            "chaseRisk": True, "referenceLevel": 1690.0, "eventType": "BOS",
            "brokeAt": 1732400000 + 86400, "candlesSince": 9,
            "extensionAtr": 2.4, "retested": False, "retestAt": None,
            "thresholdAtrMult": 1.5, "reason": "extended",
        },
        "absorption": {
            "state": "bearish_absorption", "strength": 0.83, "deltaZ": 3.3,
            "progressAtr": 0.14, "evaluatedAt": 1732409999000, "tradeCount": 12,
            "dataSufficient": True, "candlesEvaluated": 1,
            "source": "executed_trades",
            "recentStates": ["none", "bearish_absorption"],
        },
        "cvdDivergence": {"divergence": "bearish", "note": "precio máximo más alto sin respaldo"},
        "deltaSource": "executed_trades",
        "sessions": {
            "serverUtc": "2026-01-15 15:00:00 UTC",
            "isWeekend": False,
            "sessions": {
                "london": {"label": "Londres (LSE)", "status": "open", "localTime": "15:00",
                           "localOpen": "08:00", "localClose": "16:30",
                           "openUtc": "2026-01-15 08:00 UTC", "closeUtc": "2026-01-15 16:30 UTC"},
                "new_york": {"label": "Nueva York (NYSE regular)", "status": "open",
                             "localTime": "10:00", "localOpen": "09:30", "localClose": "16:00",
                             "openUtc": "2026-01-15 14:30 UTC", "closeUtc": "2026-01-15 21:00 UTC"},
            },
            "activeSessions": ["london", "new_york"],
            "killzones": {"active": ["ny_open"], "next": {"name": "ny_close", "label": "Cierre NY",
                                                           "startsUtc": "2026-01-15 19:00 UTC"}},
            "sessionLevels": {
                "london": {"label": "Londres (LSE)", "high": 1710.0, "low": 1680.0,
                           "candlesInWindow": 12, "windowComplete": False},
            },
            "liquidityNotes": ["Killzone activa: ny_open"],
            "holidayDisclaimer": "Festivos NO verificados automáticamente.",
        },
        "openInterest": 123456.0,
        "fundingRate": 0.0001,
        "markPrice": 1700.5,
        "indexPrice": 1699.8,
        "derivativesSource": "kraken_futures_ticker",
        "liquidationMap": {
            "longs": [{"priceLevel": 1650.0, "distancePct": 2.94, "leverageTiers": [25]}],
            "shorts": [{"priceLevel": 1750.0, "distancePct": 2.94, "leverageTiers": [25]}],
            "source": "estimated_from_price_structure_and_oi",
            "confidence": "low",
            "disclaimer": "ESTIMADO ... NO es dato de liquidaciones del exchange.",
            "note": None,
        },
        "mtf_analysis": {
            "summary_compact": "MTF_CONFLUENCE_SCORE: +58/100",
            "confluence_score": 58,
            "alignment": "4/5 Alcistas",
            "macro_trend": "BULLISH",
            "regime": "TREND_UP",
            "regime_reason": "1d ADX 28.0 >= 25 con +DI > -DI y precio > EMA50",
            "weights_applied": {"1d": 0.30, "4h": 0.25, "1h": 0.20, "15m": 0.15},
            "coiled_squeezes": [],
            "conflicts": "Sin divergencias graves",
        },
    }
    data.update(over)
    return data


class TestPromptFullRender(unittest.TestCase):
    def setUp(self):
        self.prompt = get_trading_system_prompt(indicator_data=_base_data(), intent="analysis")

    def test_atr_and_pdh_pdl_rows(self):
        self.assertIn("ATR (14) Wilder", self.prompt)
        self.assertIn("12.500", self.prompt)  # _fmt: magnitud < 100 -> 3 decimales
        self.assertIn("Previous Day High/Low (PDH/PDL)", self.prompt)
        self.assertIn("1725.00", self.prompt)  # _fmt: magnitud >= 100 -> 2 decimales

    def test_structure_absorption_chase_blocks(self):
        self.assertIn("MARKET STRUCTURE", self.prompt)
        self.assertIn("Trend=BULLISH", self.prompt)
        self.assertIn("ABSORPTION", self.prompt)
        self.assertIn("BEARISH_ABSORPTION", self.prompt)
        self.assertIn("passive sellers", self.prompt)
        self.assertIn("CHASE CHECK", self.prompt)
        self.assertIn("chaseRisk=TRUE", self.prompt)
        self.assertIn("ENTERING HERE IS CHASING", self.prompt.upper())

    def test_cvd_divergence_rendered(self):
        self.assertIn("CVD DIVERGENCE", self.prompt)
        self.assertIn("BEARISH", self.prompt)

    def test_sessions_block(self):
        self.assertIn("SESSIONS & LIQUIDITY WINDOWS", self.prompt)
        self.assertIn("Londres (LSE)", self.prompt)
        self.assertIn("ACTIVE SESSIONS NOW: london, new_york", self.prompt)
        self.assertIn("KILLZONES active: ny_open", self.prompt)
        self.assertIn("SESSION LEVELS", self.prompt)
        self.assertIn("web_search", self.prompt)

    def test_derivatives_and_liquidation(self):
        self.assertIn("DERIVATIVES DATA", self.prompt)
        self.assertIn("Open Interest", self.prompt)
        self.assertIn("Funding Rate (raw decimal as reported)", self.prompt)
        self.assertIn("LIQUIDATION MAP", self.prompt)
        self.assertIn("NO es dato de liquidaciones del exchange", self.prompt)
        self.assertIn("never annualize", self.prompt.lower())

    def test_regime_in_mtf_block(self):
        self.assertIn("MARKET REGIME: TREND_UP", self.prompt)
        self.assertIn("REGIME-ADAPTIVE MTF WEIGHTS APPLIED", self.prompt)

    def test_doctrine_blocks_present(self):
        self.assertIn("STRICT EVIDENCE HIERARCHY", self.prompt)
        self.assertIn("MECHANICAL ANTI-CHASE RULE", self.prompt)
        self.assertIn("SESSION & LIQUIDITY DISCIPLINE", self.prompt)
        self.assertIn("VOLATILITY & POSITION SIZING (ATR)", self.prompt)
        self.assertIn("NET R:R WITH REAL COSTS", self.prompt)
        self.assertIn("ACTIVE MANAGEMENT", self.prompt)
        self.assertIn("REGIME-ADAPTIVE BEHAVIOR", self.prompt)
        self.assertIn("ADAPTIVE SETUP PROFILE PROTOCOL", self.prompt)
        self.assertIn("NEVER DEVIABLE", self.prompt)

    def test_new_condition_keys_documented(self):
        self.assertIn("market_structure_trend", self.prompt)
        self.assertIn("absorption_state", self.prompt)
        self.assertIn("chase_risk", self.prompt)

    def test_no_hardcoded_funding_average(self):
        # El funding hardcodeado "~0.0016%/hr" debe haber desaparecido.
        self.assertNotIn("~0.0016%/hr", self.prompt)

    def test_management_params_documented(self):
        self.assertIn("take_profit_2", self.prompt)
        self.assertIn("expected_hold_hours", self.prompt)
        self.assertIn("be_trigger_r", self.prompt)


class TestPromptGracefulDegradation(unittest.TestCase):
    def test_missing_microstructure_fields_render_na(self):
        data = {
            "symbol": "BTCUSDT", "market": "crypto", "provider": "coinbase",
            "timeframe": "15m", "precio": 50000.0,
            "buySignals": 3, "sellSignals": 3, "neutralSignals": 2,
        }
        prompt = get_trading_system_prompt(indicator_data=data, intent="analysis")
        # Sin datos microestructurales: los bloques declaran N/A, no inventan.
        self.assertIn("MARKET STRUCTURE: N/A (field not supplied)", prompt)
        self.assertIn("ABSORPTION: N/A (field not supplied)", prompt)
        self.assertIn("CHASE CHECK: N/A (field not supplied)", prompt)
        self.assertNotIn("DERIVATIVES DATA", prompt)  # spot: sin bloque derivados
        self.assertNotIn("LIQUIDATION MAP:", prompt)

    def test_absorption_present_but_not_evaluable(self):
        data = _base_data(market="crypto", provider="coinbase")
        data["absorption"] = {"state": "none", "dataSufficient": False, "source": "executed_trades"}
        prompt = get_trading_system_prompt(indicator_data=data, intent="analysis")
        self.assertIn("NOT EVALUABLE", prompt)
        self.assertIn("do NOT claim absorption either way", prompt)

    def test_stock_market_uses_proxy_label(self):
        data = _base_data(market="stock", provider="alpaca", symbol="AAPL")
        data["deltaSource"] = "candle_volume_direction_proxy"
        data["absorption"] = {
            "state": "none", "dataSufficient": True, "source": "candle_volume_direction_proxy",
            "deltaZ": 1.1, "progressAtr": 0.5, "recentStates": [],
        }
        prompt = get_trading_system_prompt(indicator_data=data, intent="analysis")
        self.assertIn("PROXY (candle-direction volume, NOT executed tape)", prompt)
        self.assertNotIn("DERIVATIVES DATA", prompt)

    def test_insufficient_structure_is_disclosed(self):
        data = _base_data()
        data["marketStructure"] = {"trend": "range", "labels": [], "events": [],
                                   "lastEvent": None, "swingCount": 1, "dataSufficient": False}
        prompt = get_trading_system_prompt(indicator_data=data, intent="analysis")
        self.assertIn("insufficient confirmed swings", prompt)
        self.assertIn("NO trend claim is supported by structure", prompt)

    def test_recent_series_includes_atr(self):
        data = _base_data()
        data["history"] = {
            "closes": [100.0 + i for i in range(10)],
            "atr": [1.0 + i * 0.1 for i in range(10)],
        }
        prompt = get_trading_system_prompt(indicator_data=data, intent="analysis")
        self.assertIn("ATR (14) WILDER:", prompt)
        self.assertIn("ABSORPTION STATES", prompt)


if __name__ == "__main__":
    unittest.main()
