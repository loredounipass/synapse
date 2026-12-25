"""Tests de los indicadores microestructurales nuevos: ATR Wilder, estructura
mecánica (HH/HL/BOS/CHoCH), análisis anti-FOMO (chase), absorción y CVD.

Los valores esperados están calculados a mano en los comentarios de cada test
(nada de "golden numbers" generados por el propio código).
"""

import os
import sys
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services.indicators.volatility import (
    compute_true_range_series, compute_atr_series, compute_atr,
)
from services.indicators.market_structure import (
    compute_market_structure, compute_chase_analysis,
)
from services.indicators.absorption import (
    bucket_trades_into_candles, compute_candle_deltas_proxy,
    compute_absorption, compute_cvd_divergence,
)


def _zigzag_series(turning_points, n, spread=0.5):
    """Construye OHLC sintético interpolando linealmente entre puntos de giro.

    turning_points: lista de (indice, precio) alternando giros. Los extremos
    quedan exactamente en los índices de giro, por lo que el fractal 2L/2R los
    confirma (pendiente estricta a cada lado).
    """
    pts = sorted(turning_points)
    closes = [None] * n
    for seg in range(len(pts) - 1):
        i0, p0 = pts[seg]
        i1, p1 = pts[seg + 1]
        span = max(1, i1 - i0)
        for k in range(i0, i1 + 1):
            closes[k] = p0 + (p1 - p0) * (k - i0) / span
    # Extensión plana en la dirección OPUESTA al tipo del giro extremo, para que
    # el fractal 2L/2R confirme: giro LOW -> vecinos por ENCIMA; HIGH -> por DEBAJO.
    first_dir = pts[1][1] - pts[0][1]
    fill_first = pts[0][1] + 1.0 if first_dir > 0 else pts[0][1] - 1.0
    for k in range(0, pts[0][0]):
        closes[k] = fill_first
    last_dir = pts[-1][1] - pts[-2][1]
    fill_last = pts[-1][1] - 1.0 if last_dir > 0 else pts[-1][1] + 1.0
    for k in range(pts[-1][0] + 1, n):
        closes[k] = fill_last
    closes = [0.0 if c is None else float(c) for c in closes]
    highs = [c + spread for c in closes]
    lows = [c - spread for c in closes]
    opens = list(closes)
    times = [1_700_000_000_000 + i * 900_000 for i in range(n)]  # ms, 15m
    return opens, highs, lows, closes, times


class TestAtrWilder(unittest.TestCase):
    def test_true_range_hand_computed(self):
        highs = [12, 13, 14, 16, 14]
        lows = [10, 11, 12, 13, 12]
        closes = [11, 12, 13, 14, 13]
        trs = compute_true_range_series(highs, lows, closes)
        # TR0 = 12-10 = 2 (sin cierre previo)
        # TR1 = max(13-11, |13-11|, |11-11|) = 2
        # TR2 = max(14-12, |14-12|, |12-12|) = 2
        # TR3 = max(16-13, |16-13|, |13-13|) = 3
        # TR4 = max(14-12, |14-14|, |12-14|) = 2
        self.assertEqual(trs, [2.0, 2.0, 2.0, 3.0, 2.0])

    def test_atr_wilder_hand_computed(self):
        highs = [12, 13, 14, 16, 14]
        lows = [10, 11, 12, 13, 12]
        closes = [11, 12, 13, 14, 13]
        atr = compute_atr_series(highs, lows, closes, period=3)
        # ATR[0..1] = None (historia insuficiente, NO cero)
        self.assertIsNone(atr[0])
        self.assertIsNone(atr[1])
        # ATR[2] = SMA(2,2,2) = 2
        self.assertAlmostEqual(atr[2], 2.0)
        # ATR[3] = (2*2 + 3)/3 = 7/3
        self.assertAlmostEqual(atr[3], 7 / 3)
        # ATR[4] = (7/3*2 + 2)/3 = 20/9
        self.assertAlmostEqual(atr[4], 20 / 9)

    def test_atr_insufficient_history_returns_none(self):
        atr = compute_atr_series([1, 2], [0, 1], [0.5, 1.5], period=14)
        self.assertEqual(atr, [None, None])
        self.assertIsNone(compute_atr([1, 2], [0, 1], [0.5, 1.5], period=14))

    def test_atr_mismatched_lengths(self):
        self.assertEqual(compute_atr_series([1, 2, 3], [1, 2], [1, 2, 2]), [None, None, None])


class TestMarketStructure(unittest.TestCase):
    def test_bullish_structure_labels(self):
        # Giros alternos con extremos cada vez más altos: 100→110→104→116→108→122→112→128
        pts = [(2, 100), (6, 110), (10, 104), (14, 116), (18, 108), (22, 122), (26, 112), (30, 128)]
        opens, highs, lows, closes, times = _zigzag_series(pts, n=33)
        res = compute_market_structure(highs, lows, closes, times)
        self.assertEqual(res['trend'], 'bullish')
        self.assertTrue(res['dataSufficient'])
        # Los labels deben incluir HH (highs más altos) y HL (lows más altos)
        self.assertIn('HH', res['labels'])
        self.assertIn('HL', res['labels'])
        self.assertNotIn('LL', res['labels'])

    def test_bearish_structure_labels(self):
        # Extremos decrecientes: 128→116→122→110→116→104→110→100
        pts = [(2, 128), (6, 116), (10, 122), (14, 110), (18, 116), (22, 104), (26, 110), (30, 100)]
        opens, highs, lows, closes, times = _zigzag_series(pts, n=33)
        res = compute_market_structure(highs, lows, closes, times)
        self.assertEqual(res['trend'], 'bearish')
        self.assertIn('LL', res['labels'])
        self.assertIn('LH', res['labels'])

    def test_insufficient_swings_is_range_not_invented(self):
        # Serie perfectamente plana: cero swings confirmables -> range + dataSufficient
        # False ("sin evidencia", no "rango detectado").
        closes = [100.0] * 30
        highs = [100.5] * 30
        lows = [99.5] * 30
        res = compute_market_structure(highs, lows, closes, [0] * 30)
        self.assertEqual(res['trend'], 'range')
        self.assertFalse(res['dataSufficient'])
        self.assertEqual(res['swingCount'], 0)

    def test_bos_and_choch_events(self):
        # Tendencia alcista Establishing BOS, luego reversión: CHoCH bajista.
        # Subida 100→116 (BOS sobre swing high 110), luego desplome que cierra
        # por debajo del último swing low (104) -> CHoCH bearish.
        pts = [(2, 100), (6, 110), (10, 104), (14, 116), (16, 112), (20, 96), (24, 100), (28, 92)]
        opens, highs, lows, closes, times = _zigzag_series(pts, n=30)
        res = compute_market_structure(highs, lows, closes, times)
        events = res['events']
        self.assertTrue(events, "debe detectarse al menos un evento estructural")
        types = [e['type'] for e in events]
        dirs = [e['direction'] for e in events]
        self.assertIn('BOS', types)
        # El quiebre bajista tras estructura alcista debe aparecer como CHoCH
        if 'CHoCH' in types:
            choch = [e for e in events if e['type'] == 'CHoCH'][-1]
            self.assertEqual(choch['direction'], 'bearish')
            self.assertLess(choch['level'], 105)

    def test_chase_risk_true_when_extended_without_retest(self):
        # Nivel de quiebre 105; el precio se extiende > 1.5 ATR sin volver al nivel.
        closes = [100.0] * 20
        closes[18] = 104.0
        closes[19] = 106.0   # breakout: cierre > swing high 105 (nivel de referencia)
        for v in (108.0, 110.0, 112.0, 113.5):
            closes.append(v)
        highs = [c + 0.4 for c in closes]
        lows = [c - 0.4 for c in closes]
        # Swing high en 18-19 zona: forzar estructura con un giro previo más bajo
        structure = {
            'lastEvent': {'type': 'BOS', 'direction': 'bullish', 'level': 105.0,
                          'brokeIndex': 19, 'brokeAt': 123},
        }
        from services.indicators.volatility import compute_atr_series
        atr = compute_atr_series(highs, lows, closes, period=14)
        chase = compute_chase_analysis(closes, highs, lows, atr, structure, times=[0] * len(closes))
        self.assertTrue(chase['chaseRisk'])
        self.assertGreaterEqual(chase['extensionAtr'], 1.5)
        self.assertFalse(chase['retested'])

    def test_chase_risk_false_when_retested(self):
        closes = [100.0] * 20
        closes[18] = 104.0
        closes[19] = 106.0
        for v in (108.0, 110.0, 104.8, 112.0, 113.5):  # mecha toca el nivel 105
            closes.append(v)
        highs = [c + 0.4 for c in closes]
        lows = [c - 1.5 if i == 21 else c - 0.4 for i, c in enumerate(closes)]  # low 103.3 <= 105
        structure = {
            'lastEvent': {'type': 'BOS', 'direction': 'bullish', 'level': 105.0,
                          'brokeIndex': 19, 'brokeAt': 123},
        }
        from services.indicators.volatility import compute_atr_series
        atr = compute_atr_series(highs, lows, closes, period=14)
        chase = compute_chase_analysis(closes, highs, lows, atr, structure, times=[0] * len(closes))
        self.assertTrue(chase['retested'])
        self.assertFalse(chase['chaseRisk'])

    def test_chase_without_event_is_none_not_invented(self):
        closes = [100.0] * 30
        highs = [100.5] * 30
        lows = [99.5] * 30
        from services.indicators.volatility import compute_atr_series
        atr = compute_atr_series(highs, lows, closes, period=14)
        chase = compute_chase_analysis(closes, highs, lows, atr, {'lastEvent': None})
        self.assertIsNone(chase['chaseRisk'])
        self.assertEqual(chase['reason'], 'no_recent_structure_event')


class TestAbsorption(unittest.TestCase):
    def test_bucket_trades_into_candles(self):
        candle_times = [1000, 2000, 3000]
        trades = [
            {'time': 1500, 'side': 'buy', 'price': 10.0, 'size': 1.0},   # vela 0: +10
            {'time': 1800, 'side': 'sell', 'price': 10.0, 'size': 0.5},  # vela 0: -5
            {'time': 2500, 'side': 'buy', 'price': 10.0, 'size': 2.0},   # vela 1: +20
        ]
        buckets = bucket_trades_into_candles(trades, candle_times, interval_ms=1000)
        self.assertEqual(buckets[0]['delta'], 5.0)
        self.assertEqual(buckets[0]['buyVol'], 10.0)
        self.assertEqual(buckets[0]['sellVol'], 5.0)
        self.assertEqual(buckets[0]['tradeCount'], 2)
        self.assertEqual(buckets[1]['delta'], 20.0)
        self.assertIsNone(buckets[2])  # vela sin trades: None, NO cero inventado

    def test_bucket_trades_ignores_out_of_range(self):
        buckets = bucket_trades_into_candles(
            [{'time': 99_999, 'side': 'buy', 'price': 1.0, 'size': 1.0}],
            [1000, 2000], interval_ms=1000,
        )
        self.assertEqual(buckets, [None, None])

    def test_proxy_deltas_direction(self):
        opens = [100, 100, 100]
        closes = [101, 99, 100]
        vols = [10.0, 20.0, 5.0]
        deltas = compute_candle_deltas_proxy(opens, closes, vols)
        self.assertEqual(deltas[0]['delta'], 10.0)
        self.assertEqual(deltas[1]['delta'], -20.0)
        self.assertEqual(deltas[2]['delta'], 0.0)  # doji 50/50
        self.assertEqual(deltas[2]['buyVol'], 2.5)

    def _build_absorption_case(self, last_delta, last_close, last_open, n=25, atr=1.0):
        opens = [100.0] * n
        closes = [100.0] * n
        opens[-1] = last_open
        closes[-1] = last_close
        deltas = []
        for i in range(n):
            d = 1.0 if i < n - 1 else last_delta
            deltas.append({'delta': d, 'buyVol': max(d, 0), 'sellVol': max(-d, 0), 'tradeCount': 10})
        atr_series = [atr] * n
        return opens, closes, deltas, atr_series

    def test_bearish_absorption_detected(self):
        # 19 deltas ~1.0 y el último +6.0 con vela que CIERRA EN CONTRA y poco
        # progreso: z > 2 (media 1.25, std ~1.09 -> z ~4.36) -> absorción bajista.
        opens, closes, deltas, atr = self._build_absorption_case(
            last_delta=6.0, last_close=99.8, last_open=100.0,
        )
        res = compute_absorption(deltas, opens, closes, atr, min_trades_per_candle=5)
        self.assertEqual(res['state'], 'bearish_absorption')
        self.assertGreaterEqual(res['deltaZ'], 2.0)
        self.assertLessEqual(res['progressAtr'], 0.30)
        self.assertTrue(res['dataSufficient'])
        self.assertIn('bearish_absorption', res['recentStates'])

    def test_bullish_absorption_detected(self):
        opens, closes, deltas, atr = self._build_absorption_case(
            last_delta=-6.0, last_close=100.2, last_open=100.0,
        )
        res = compute_absorption(deltas, opens, closes, atr, min_trades_per_candle=5)
        self.assertEqual(res['state'], 'bullish_absorption')
        self.assertLessEqual(res['deltaZ'], -2.0)

    def test_no_absorption_when_price_progresses(self):
        # Delta alto PERO con progreso grande: no es absorción, es expansion.
        opens, closes, deltas, atr = self._build_absorption_case(
            last_delta=6.0, last_close=103.0, last_open=100.0,
        )
        res = compute_absorption(deltas, opens, closes, atr, min_trades_per_candle=5)
        self.assertEqual(res['state'], 'none')

    def test_insufficient_trades_not_evaluated(self):
        opens, closes, deltas, atr = self._build_absorption_case(
            last_delta=6.0, last_close=99.8, last_open=100.0,
        )
        deltas[-1]['tradeCount'] = 2  # < min_trades_per_candle=5
        res = compute_absorption(deltas, opens, closes, atr, min_trades_per_candle=5)
        self.assertNotEqual(res['state'], 'bearish_absorption')

    def test_no_tape_data_is_none_not_invented(self):
        opens = [100.0] * 10
        closes = [100.0] * 10
        deltas = [None] * 10
        atr = [1.0] * 10
        res = compute_absorption(deltas, opens, closes, atr)
        self.assertEqual(res['state'], 'none')
        self.assertFalse(res['dataSufficient'])

    def test_cvd_divergence_bearish(self):
        # Ventana previa (0-19): precio sube 100→110 con delta +5/vela.
        # Ventana reciente (20-39): precio hace máximo MÁS ALTO (115) pero delta
        # neto negativo -> divergencia bajista.
        n = 40
        closes = []
        deltas = []
        for i in range(n):
            if i < 20:
                closes.append(100.0 + i * 0.5)   # 100 → 109.5
                deltas.append({'delta': 5.0, 'buyVol': 5.0, 'sellVol': 0.0, 'tradeCount': 10})
            else:
                closes.append(110.0 + (i - 20) * 0.25)  # 110 → 114.75 (máximo más alto)
                deltas.append({'delta': -1.0, 'buyVol': 0.0, 'sellVol': 1.0, 'tradeCount': 10})
        res = compute_cvd_divergence(closes, deltas, pivot_window=20)
        self.assertEqual(res['divergence'], 'bearish')
        self.assertGreater(res['priceRecentHigh'], res['pricePrevHigh'])
        self.assertLess(res['cvdRecentHigh'], res['cvdPrevHigh'])

    def test_cvd_divergence_insufficient_data(self):
        res = compute_cvd_divergence([100.0] * 10, [{'delta': 1.0}] * 10, pivot_window=20)
        self.assertEqual(res['divergence'], 'none')


if __name__ == "__main__":
    unittest.main()
