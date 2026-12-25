"""Tests del mapa ESTIMADO de liquidaciones (matemática verificada a mano).

Fórmula: liq_long = entry×(1−1/L+MMR), liq_short = entry×(1+1/L−MMR), MMR=0.005.
Ejemplos con precio 100:
  swing low 95  -> L=100: 95×0.995=94.525 | L=50: 95×0.985=93.575
                   L=25: 95×0.965=91.675 | L=10: 95×0.905=85.975
  swing high 105 -> L=100: 105×1.005=105.525 | L=50: 105×1.015=106.575
                   L=25: 105×1.035=108.675 | L=10: 105×1.095=114.975
"""

import os
import sys
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services.indicators.liquidation_map import estimate_liquidation_map


class TestLiquidationMapMath(unittest.TestCase):
    def test_long_clusters_below_price_hand_computed(self):
        res = estimate_liquidation_map(price=100.0, swing_lows=[95.0])
        longs = res['longs']
        self.assertEqual(len(longs), 3)  # max_clusters=3
        levels = [c['priceLevel'] for c in longs]
        # Ordenados por cercanía al precio: 94.525, 93.575, 91.675
        self.assertAlmostEqual(levels[0], 94.525, places=6)
        self.assertAlmostEqual(levels[1], 93.575, places=6)
        self.assertAlmostEqual(levels[2], 91.675, places=6)
        self.assertEqual(longs[0]['leverageTiers'], [100])
        self.assertEqual(longs[0]['entryProxies'], [95.0])

    def test_short_clusters_above_price_hand_computed(self):
        res = estimate_liquidation_map(price=100.0, swing_highs=[105.0])
        shorts = res['shorts']
        self.assertEqual(len(shorts), 3)
        levels = [c['priceLevel'] for c in shorts]
        # Ordenados por cercanía: 105.525, 106.575, 108.675
        self.assertAlmostEqual(levels[0], 105.525, places=6)
        self.assertAlmostEqual(levels[1], 106.575, places=6)
        self.assertAlmostEqual(levels[2], 108.675, places=6)

    def test_unreachable_liquidations_excluded_but_cascade_kept(self):
        # Swing LOW en 102 (por ENCIMA del precio actual 100): los longs que
        # entraron ahí están atrapados. Sus liquidaciones L100 (101.49) y L50
        # (100.47) quedan por ENCIMA del precio actual -> ya se dispararon ->
        # se excluyen. Las de L25 (98.43) y L10 (92.31) quedan por debajo ->
        # son cascada viva y deben reportarse.
        res = estimate_liquidation_map(price=100.0, swing_lows=[102.0])
        levels = [c['priceLevel'] for c in res['longs']]
        self.assertTrue(all(p < 100.0 for p in levels), "todos los clusters deben estar bajo el precio")
        self.assertAlmostEqual(levels[0], 98.43, places=6)   # L25 más cercano
        self.assertAlmostEqual(levels[1], 92.31, places=6)   # L10
        self.assertNotIn(100, [c['leverageTiers'][0] for c in res['longs']])

        # Espejo para shorts: swing HIGH en 98 (bajo precio 100). L100 (98.49)
        # y L50 (99.47) quedan por debajo -> excluidos; L25 (101.43) y L10
        # (107.31) por encima -> cascada viva.
        res2 = estimate_liquidation_map(price=100.0, swing_highs=[98.0])
        levels2 = [c['priceLevel'] for c in res2['shorts']]
        self.assertTrue(all(p > 100.0 for p in levels2), "todos los clusters deben estar sobre el precio")
        self.assertAlmostEqual(levels2[0], 101.43, places=6)
        self.assertAlmostEqual(levels2[1], 107.31, places=6)

    def test_far_levels_cut_by_distance(self):
        # Swing low a 50% de distancia: todas sus liquidaciones quedan > 15%.
        res = estimate_liquidation_map(price=100.0, swing_lows=[50.0])
        self.assertEqual(res['longs'], [])
        self.assertIsNotNone(res['note'])

    def test_close_levels_merge_into_one_cluster(self):
        # Dos swing lows casi idénticos: sus clusters por tier deben fundirse
        # (< 0.25%) y conservar ambos entry proxies.
        res = estimate_liquidation_map(price=100.0, swing_lows=[95.0, 95.05])
        longs = res['longs']
        self.assertLessEqual(len(longs), 4)  # 4 tiers fundidos, no 8
        multi = [c for c in longs if len(c['entryProxies']) == 2]
        self.assertTrue(multi, "debe existir al menos un cluster fundido con ambos proxies")
        self.assertEqual(sorted(multi[0]['entryProxies']), [95.0, 95.05])


class TestLiquidationMapHonesty(unittest.TestCase):
    def test_disclaimer_and_confidence_always_present(self):
        res = estimate_liquidation_map(price=100.0, swing_lows=[95.0], swing_highs=[105.0])
        self.assertEqual(res['confidence'], 'low')
        self.assertEqual(res['source'], 'estimated_from_price_structure_and_oi')
        self.assertIn('NO es dato de liquidaciones del exchange', res['disclaimer'])
        self.assertIn('methodology', res)
        self.assertEqual(res['maintenanceMarginRate'], 0.005)
        self.assertEqual(res['leverageTiers'], [10, 25, 50, 100])

    def test_oi_and_funding_passthrough(self):
        res = estimate_liquidation_map(
            price=100.0, swing_lows=[95.0],
            open_interest=12345.6, funding_rate=0.0001,
        )
        self.assertEqual(res['openInterest'], 12345.6)
        self.assertEqual(res['fundingRate'], 0.0001)

    def test_missing_price_or_swings_is_disclosed_not_invented(self):
        res = estimate_liquidation_map(price=None, swing_lows=[95.0])
        self.assertEqual(res['longs'], [])
        self.assertIsNotNone(res['note'])
        res2 = estimate_liquidation_map(price=100.0)
        self.assertEqual(res2['longs'], [])
        self.assertEqual(res2['shorts'], [])
        self.assertIsNotNone(res2['note'])


if __name__ == '__main__':
    unittest.main()
