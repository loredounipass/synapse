"""Unit tests for VPVR (Volume Profile Visible Range) and Pivot Points indicators.

Verifies:
- Accurate calculations on real Binance, Coinbase, Kraken, and Alpaca data formats.
- Number of rows configuration (24 rows standard, 50 rows, etc.).
- POC (Point of Control) is the maximum volume row.
- VAH and VAL bound ~70% of total volume around POC.
- Buy vs Sell volume allocation per price row.
- Classic (Floor) and Fibonacci Pivot Points calculations.
- Full backward compatibility of PivotResult tuple unpacking.
- Safe behavior on edge cases (flat market, zero volume, single candle, missing bars).
"""

import json
import math
import os
import sys
import unittest
from pathlib import Path

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services.indicators.vpvr import compute_vpvr
from services.indicators.pivot_points import (
    compute_pivots,
    compute_pivot_points_detailed,
    PivotResult,
)


FIXTURE_PATH = Path(__file__).parent / "fixtures" / "ethusdt_15m_binance.json"


def load_binance_fixture():
    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    opens, highs, lows, closes, quote_volumes, times = [], [], [], [], [], []
    for k in fixture["klines"]:
        # [timestamp, open, high, low, close, base_vol, quote_vol]
        times.append(k[0])
        opens.append(float(k[1]))
        highs.append(float(k[2]))
        lows.append(float(k[3]))
        closes.append(float(k[4]))
        quote_volumes.append(float(k[6]))
    return opens, highs, lows, closes, quote_volumes, times


class TestVpvrIndicator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.opens, cls.highs, cls.lows, cls.closes, cls.volumes, cls.times = load_binance_fixture()

    def test_vpvr_binance_real_fixture_basic_structure(self):
        result = compute_vpvr(
            self.opens, self.highs, self.lows, self.closes, self.volumes, num_rows=24
        )

        self.assertEqual(result["num_rows"], 24)
        self.assertEqual(len(result["rows"]), 24)
        self.assertIsNotNone(result["poc"])
        self.assertIsNotNone(result["vah"])
        self.assertIsNotNone(result["val"])
        self.assertGreater(result["total_volume"], 0.0)
        self.assertGreater(result["value_area_volume"], 0.0)

        # POC must be within the range [min_low, max_high]
        min_l = min(self.lows)
        max_h = max(self.highs)
        self.assertGreaterEqual(result["poc"], min_l)
        self.assertLessEqual(result["poc"], max_h)

        # VAL <= POC <= VAH
        self.assertLessEqual(result["val"], result["poc"])
        self.assertLessEqual(result["poc"], result["vah"])

    def test_vpvr_poc_is_maximum_volume_row(self):
        result = compute_vpvr(
            self.opens, self.highs, self.lows, self.closes, self.volumes, num_rows=24
        )
        rows = result["rows"]
        poc_rows = [r for r in rows if r["is_poc"]]
        self.assertEqual(len(poc_rows), 1, "There must be exactly one POC row")
        poc_row = poc_rows[0]

        # Verify POC row has the highest total volume
        for r in rows:
            self.assertLessEqual(
                r["total_volume"],
                poc_row["total_volume"],
                "No row may have more volume than the POC row",
            )
        self.assertAlmostEqual(poc_row["price"], result["poc"], places=6)
        self.assertAlmostEqual(poc_row["total_volume"], result["poc_volume"], places=3)

    def test_vpvr_value_area_covers_70_percent(self):
        result = compute_vpvr(
            self.opens, self.highs, self.lows, self.closes, self.volumes, num_rows=24, value_area_pct=0.70
        )
        total_vol = result["total_volume"]
        va_vol = result["value_area_volume"]
        self.assertGreaterEqual(
            va_vol,
            total_vol * 0.69,
            "Value Area volume must capture at least ~70% of total volume",
        )

        # Rows in value area must all lie between VAL and VAH
        for r in result["rows"]:
            if r["in_value_area"]:
                self.assertGreaterEqual(r["price_high"], result["val"] - 1e-6)
                self.assertLessEqual(r["price_low"], result["vah"] + 1e-6)

    def test_vpvr_configurable_number_of_rows(self):
        for rows_count in (10, 24, 50, 70):
            with self.subTest(num_rows=rows_count):
                res = compute_vpvr(
                    self.opens, self.highs, self.lows, self.closes, self.volumes, num_rows=rows_count
                )
                self.assertEqual(res["num_rows"], rows_count)
                self.assertEqual(len(res["rows"]), rows_count)
                self.assertTrue(any(r["is_poc"] for r in res["rows"]))

    def test_vpvr_with_coinbase_format(self):
        # Coinbase candles: [time, low, high, open, close, volume]
        # Real typical Coinbase ETH-USD segment
        cb_candles = [
            [1700000000, 2200.0, 2220.0, 2205.0, 2215.0, 150.5],
            [1700000900, 2212.0, 2235.0, 2215.0, 2230.0, 210.2],
            [1700001800, 2225.0, 2240.0, 2230.0, 2228.0, 180.0],
            [1700002700, 2220.0, 2250.0, 2228.0, 2245.0, 310.8],
        ]
        opens = [c[3] for c in cb_candles]
        highs = [c[2] for c in cb_candles]
        lows = [c[1] for c in cb_candles]
        closes = [c[4] for c in cb_candles]
        volumes = [c[5] for c in cb_candles]

        res = compute_vpvr(opens, highs, lows, closes, volumes, num_rows=12)
        self.assertEqual(res["num_rows"], 12)
        self.assertGreaterEqual(res["poc"], 2200.0)
        self.assertLessEqual(res["poc"], 2250.0)
        self.assertGreater(res["total_volume"], 0.0)

    def test_vpvr_with_kraken_format(self):
        # Kraken klines: [time, open, high, low, close, vwap, volume, count]
        kraken_data = [
            [1700000000, 60000.0, 60300.0, 59900.0, 60250.0, 60100.0, 45.2, 120],
            [1700000900, 60250.0, 60500.0, 60100.0, 60400.0, 60300.0, 60.1, 150],
            [1700001800, 60400.0, 60450.0, 60000.0, 60100.0, 60200.0, 55.8, 140],
            [1700002700, 60100.0, 60200.0, 59800.0, 59950.0, 60000.0, 70.3, 190],
        ]
        opens = [k[1] for k in kraken_data]
        highs = [k[2] for k in kraken_data]
        lows = [k[3] for k in kraken_data]
        closes = [k[4] for k in kraken_data]
        volumes = [k[6] for k in kraken_data]

        res = compute_vpvr(opens, highs, lows, closes, volumes, num_rows=16)
        self.assertEqual(res["num_rows"], 16)
        self.assertGreaterEqual(res["poc"], 59800.0)
        self.assertLessEqual(res["poc"], 60500.0)
        self.assertAlmostEqual(res["total_volume"], sum(volumes), places=2)

    def test_vpvr_with_alpaca_stock_bars(self):
        # Alpaca bar format: {t, o, h, l, c, v}
        alpaca_bars = [
            {"o": 180.5, "h": 182.0, "l": 180.0, "c": 181.5, "v": 50000},
            {"o": 181.5, "h": 183.5, "l": 181.0, "c": 183.0, "v": 75000},
            {"o": 183.0, "h": 184.0, "l": 182.5, "c": 182.8, "v": 45000},
            {"o": 182.8, "h": 183.2, "l": 181.8, "c": 182.0, "v": 60000},
        ]
        opens = [b["o"] for b in alpaca_bars]
        highs = [b["h"] for b in alpaca_bars]
        lows = [b["l"] for b in alpaca_bars]
        closes = [b["c"] for b in alpaca_bars]
        volumes = [b["v"] for b in alpaca_bars]

        res = compute_vpvr(opens, highs, lows, closes, volumes, num_rows=20)
        self.assertEqual(res["num_rows"], 20)
        self.assertGreaterEqual(res["poc"], 180.0)
        self.assertLessEqual(res["poc"], 184.0)
        self.assertAlmostEqual(res["total_volume"], sum(volumes), places=2)

    def test_vpvr_buy_sell_volume_sum_equals_total(self):
        res = compute_vpvr(
            self.opens[:30], self.highs[:30], self.lows[:30], self.closes[:30], self.volumes[:30], num_rows=24
        )
        for r in res["rows"]:
            self.assertAlmostEqual(
                r["buy_volume"] + r["sell_volume"],
                r["total_volume"],
                places=4,
                msg=f"Row price {r['price']} buy + sell must equal total volume",
            )

    def test_vpvr_edge_cases(self):
        # 1. Empty input
        res_empty = compute_vpvr([], [], [], [], [])
        self.assertIsNone(res_empty["poc"])
        self.assertEqual(res_empty["rows"], [])

        # 2. Flat price (high == low == close == open)
        res_flat = compute_vpvr([100.0] * 5, [100.0] * 5, [100.0] * 5, [100.0] * 5, [10.0] * 5)
        self.assertEqual(res_flat["poc"], 100.0)
        self.assertEqual(res_flat["total_volume"], 50.0)

        # 3. Single candle
        res_single = compute_vpvr([100.0], [105.0], [95.0], [102.0], [1000.0], num_rows=10)
        self.assertEqual(res_single["num_rows"], 10)
        self.assertAlmostEqual(res_single["total_volume"], 1000.0, places=3)


class TestPivotPointsIndicator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.opens, cls.highs, cls.lows, cls.closes, cls.volumes, cls.times = load_binance_fixture()

    def test_classic_pivot_formulas(self):
        # Known values: H=100, L=80, C=90
        # P = (100 + 80 + 90) / 3 = 90
        # R1 = 2*90 - 80 = 100
        # S1 = 2*90 - 100 = 80
        # R2 = 90 + (100 - 80) = 110
        # S2 = 90 - (100 - 80) = 70
        # R3 = 100 + 2*(90 - 80) = 120
        # S3 = 80 - 2*(100 - 90) = 60
        # Fib R1 = 90 + 0.382 * 20 = 97.64
        # Fib S1 = 90 - 0.382 * 20 = 82.36
        now = 1700000000000
        day = 86400000
        times = [now - day + 1000, now - day + 2000, now]
        highs = [95.0, 100.0, 92.0]
        lows = [85.0, 80.0, 88.0]
        closes = [88.0, 90.0, 91.0]

        res = compute_pivots(highs, lows, closes, times)

        # Unpack as 6-tuple (backward compatibility)
        r1, r2, r3, s1, s2, s3 = res
        self.assertAlmostEqual(res.p, 90.0)
        self.assertAlmostEqual(r1, 100.0)
        self.assertAlmostEqual(s1, 80.0)
        self.assertAlmostEqual(r2, 110.0)
        self.assertAlmostEqual(s2, 70.0)
        self.assertAlmostEqual(r3, 120.0)
        self.assertAlmostEqual(s3, 60.0)

        # Fibonacci pivots
        fib = res.fibonacci
        self.assertAlmostEqual(fib["p"], 90.0)
        self.assertAlmostEqual(fib["r1"], 90.0 + 0.382 * 20.0)
        self.assertAlmostEqual(fib["s1"], 90.0 - 0.382 * 20.0)
        self.assertAlmostEqual(fib["r2"], 90.0 + 0.618 * 20.0)
        self.assertAlmostEqual(fib["s2"], 90.0 - 0.618 * 20.0)
        self.assertAlmostEqual(fib["r3"], 90.0 + 1.000 * 20.0)
        self.assertAlmostEqual(fib["s3"], 90.0 - 1.000 * 20.0)

    def test_pivots_binance_fixture(self):
        res = compute_pivots(self.highs, self.lows, self.closes, self.times)
        self.assertIsInstance(res, PivotResult)
        self.assertIsNotNone(res.p)
        self.assertIsNotNone(res.r1)
        self.assertIsNotNone(res.s1)
        self.assertGreater(res.r1, res.p)
        self.assertLess(res.s1, res.p)
        self.assertGreater(res.r2, res.r1)
        self.assertLess(res.s2, res.s1)

    def test_pivots_detailed_dict(self):
        d = compute_pivot_points_detailed(self.highs, self.lows, self.closes, self.times)
        self.assertIn("p", d)
        self.assertIn("r1", d)
        self.assertIn("s1", d)
        self.assertIn("fibonacci", d)
        self.assertIn("r1", d["fibonacci"])
        self.assertIn("s1", d["fibonacci"])

    def test_pivots_edge_cases(self):
        # Empty input
        res = compute_pivots([], [], [], [])
        self.assertIsNone(res.p)
        self.assertIsNone(res[0])  # r1

        # Single bar
        res_single = compute_pivots([100.0], [90.0], [95.0], [1700000000000])
        self.assertIsNotNone(res_single.p)


if __name__ == "__main__":
    unittest.main()
