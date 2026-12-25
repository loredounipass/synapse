"""Tests de integración: la capa microestructural llega al payload del builder.

Verifica cableado real (no mocks del cálculo, solo de las Fuentes Externas:
tape de trades y ticker de derivados):
  - atr14 / history['atr']
  - marketStructure + chaseAnalysis
  - absorción end-to-end con tape sintético (delta agresivo anomalo + vela
    bajista sin progreso -> bearish_absorption)
  - cvdDivergence + deltaSource honesto
  - sessions (DST-safe) + pdh/pdl
  - derivados perps (OI/funding/mark/index) + liquidationMap con disclaimer
"""

import os
import sys
import unittest
from unittest.mock import patch

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services.payload_builder.builder import build_payload

NO_ORDER_BOOK = {
    "bid_vol": None, "ask_vol": None, "best_bid": None, "best_ask": None,
    "buyer_percent": None, "ob_source": None, "ob_band": None,
    "book_age": None, "depth_raw": None,
}

INTERVAL_MS = 15 * 60 * 1000
T0_MS = 1_700_000_000_000


def _synthetic_klines(n=60):
    """60 velas 15m subiendo 100 -> ~105; la última es bajista de cuerpo mínimo.

    kline Binance: [ts_ms, open, high, low, close, base_vol, 0, quote_vol]
    """
    klines = []
    closes = [100.0 + 5.0 * i / 59.0 for i in range(60)]
    for i in range(60):
        ts = T0_MS + i * INTERVAL_MS
        if i < 59:
            open_ = closes[i - 1] if i > 0 else 100.0
            close = closes[i]
            high = close + 0.03
            low = open_ - 0.03
        else:
            # Vela final: apertura ~cierre previo, cierre 0.02 POR DEBAJO
            # (cuerpo mínimo bajista), mechas cortas.
            open_ = closes[58]
            close = open_ - 0.02
            high = open_ + 0.07
            low = close - 0.05
        base_vol = 10.0
        quote_vol = base_vol * close
        klines.append([ts, f"{open_:.6f}", f"{high:.6f}", f"{low:.6f}",
                       f"{close:.6f}", base_vol, 0, f"{quote_vol:.6f}"])
    return klines


def _synthetic_tape(klines):
    """Tape sintético: 11 velas base con 2 trades (~delta ±0.5) y la última
    vela con 12 compras grandes (delta anomalo) -> absorción bajista."""
    trades = []
    n = len(klines)
    for i in range(n - 12, n - 1):
        ts = klines[i][0]
        close = float(klines[i][4])
        trades.append({"id": f"t-{i}-b", "time": ts + 60_000, "side": "buy",
                       "price": close + 0.01, "size": 0.1})
        trades.append({"id": f"t-{i}-s", "time": ts + 120_000, "side": "sell",
                       "price": close - 0.01, "size": 0.095})
    last_ts = klines[-1][0]
    last_close = float(klines[-1][4])
    for j in range(12):
        trades.append({"id": f"spike-{j}", "time": last_ts + 30_000 + j * 1_000,
                       "side": "buy", "price": last_close + 0.03, "size": 0.2})
    return trades


def _build(klines, market="crypto", provider="binance", tape=None, derivatives=None):
    trades = tape if tape is not None else []
    with (
        patch("services.payload_builder.builder.compute_liquidity",
              return_value=dict(NO_ORDER_BOOK)),
        patch("services.payload_builder.builder.get_order_flow_trades",
              return_value=list(trades)),
        patch("services.payload_builder.price_action.get_order_flow_trades",
              return_value=list(trades)),
        patch("services.payload_builder.builder.fetch_perp_derivatives",
              return_value=derivatives or {}),
    ):
        return build_payload("ETHUSDT", "15m", market, klines,
                             vol_24h=500000.0, provider=provider)


class TestBuilderMicrostructureWiring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.klines = _synthetic_klines()
        cls.payload = _build(cls.klines, tape=_synthetic_tape(cls.klines))

    def test_atr_present_and_positive(self):
        self.assertIsNotNone(self.payload.get("atr14"))
        self.assertGreater(self.payload["atr14"], 0.0)
        self.assertIn("atr", self.payload["history"])
        self.assertEqual(len(self.payload["history"]["atr"]), len(self.payload["history"]["closes"]))

    def test_market_structure_shape(self):
        ms = self.payload.get("marketStructure")
        self.assertIsInstance(ms, dict)
        self.assertIn(ms.get("trend"), ("bullish", "bearish", "range"))
        self.assertIn("labels", ms)
        self.assertIn("events", ms)
        self.assertIn("dataSufficient", ms)

    def test_chase_analysis_shape(self):
        chase = self.payload.get("chaseAnalysis")
        self.assertIsInstance(chase, dict)
        self.assertIn("chaseRisk", chase)  # True, False o None (sin evento)
        self.assertIn("reason", chase)

    def test_absorption_end_to_end_bearish(self):
        # La vela final recibe 12 compras agresivas anomalias pero cierra
        # ABAJO con cuerpo mínimo: absorción bajista detectada end-to-end.
        absorption = self.payload.get("absorption")
        self.assertEqual(absorption.get("state"), "bearish_absorption")
        self.assertEqual(absorption.get("source"), "executed_trades")
        self.assertTrue(absorption.get("dataSufficient"))
        self.assertGreaterEqual(absorption.get("deltaZ", 0), 2.0)
        self.assertLessEqual(absorption.get("progressAtr", 1), 0.30)

    def test_cvd_and_delta_source(self):
        self.assertEqual(self.payload.get("deltaSource"), "executed_trades")
        cvd = self.payload.get("cvdDivergence")
        self.assertIn(cvd.get("divergence"), ("bullish", "bearish", "none"))

    def test_sessions_context_present(self):
        sessions = self.payload.get("sessions")
        self.assertIsInstance(sessions, dict)
        self.assertIn("serverUtc", sessions)
        self.assertEqual(set(sessions.get("sessions", {}).keys()),
                         {"sydney", "asia", "london", "new_york"})
        self.assertIn("sessionLevels", sessions)
        self.assertIn("killzones", sessions)
        self.assertIn("holidayDisclaimer", sessions)

    def test_pdh_pdl_explicit(self):
        self.assertIsNotNone(self.payload.get("pdh"))
        self.assertIsNotNone(self.payload.get("pdl"))
        self.assertGreater(self.payload["pdh"], self.payload["pdl"])

    def test_no_derivatives_fields_for_spot(self):
        self.assertNotIn("openInterest", self.payload)
        self.assertNotIn("liquidationMap", self.payload)


class TestBuilderPerpDerivatives(unittest.TestCase):
    def test_perp_payload_has_derivatives_and_liq_map(self):
        klines = _synthetic_klines()
        derivatives = {
            "openInterest": 12345.6,
            "fundingRate": 0.0001,
            "markPrice": 104.9,
            "indexPrice": 104.95,
            "source": "kraken_futures_ticker",
            "fundingNote": "nota cruda",
        }
        payload = _build(klines, market="crypto_perp", provider="kraken",
                         tape=_synthetic_tape(klines), derivatives=derivatives)
        self.assertEqual(payload["openInterest"], 12345.6)
        self.assertEqual(payload["fundingRate"], 0.0001)
        self.assertEqual(payload["markPrice"], 104.9)
        self.assertEqual(payload["derivativesSource"], "kraken_futures_ticker")

        liq = payload.get("liquidationMap")
        self.assertIsInstance(liq, dict)
        self.assertIn("disclaimer", liq)
        self.assertIn("NO es dato de liquidaciones del exchange", liq["disclaimer"])
        self.assertEqual(liq["confidence"], "low")
        self.assertEqual(liq["source"], "estimated_from_price_structure_and_oi")
        self.assertIn("longs", liq)
        self.assertIn("shorts", liq)
        # OI/funding viajan dentro del mapa estimado (passthrough honesto)
        self.assertEqual(liq["openInterest"], 12345.6)


class TestBuilderGracefulDegradation(unittest.TestCase):
    def test_no_tape_means_no_absorption_not_invented(self):
        payload = _build(_synthetic_klines(), tape=[])
        absorption = payload["absorption"]
        self.assertEqual(absorption.get("state"), "none")
        self.assertFalse(absorption.get("dataSufficient"))
        self.assertIsNone(absorption.get("deltaZ"))

    def test_stock_market_uses_proxy_delta_source(self):
        klines = _synthetic_klines()
        payload = _build(klines, market="stock", provider="yahoo", tape=[])
        # En stocks el builder usa el proxy direccional por vela (etiquetado).
        self.assertEqual(payload.get("deltaSource"), "candle_volume_direction_proxy")
        self.assertEqual(payload["absorption"].get("source"), "candle_volume_direction_proxy")


if __name__ == "__main__":
    unittest.main()
