"""Tests de costos reales (fees/slippage/funding) y R:R neto.

Valores esperados calculados a mano:
  Binance long 100/98/106: risk 2%, reward 6%, gross RR 3.0
    fees = 0.10+0.10 = 0.20 | slippage = 2×5bps = 0.10 | total 0.30
    net RR = (6−0.30)/(2+0.30) = 5.70/2.30 = 2.478... -> 2.48
  Coinbase maker-entry: fees = 0.30 (maker) + 0.60 (taker salida) = 0.90
  Funding 0.0001/8h × 16h = 2 periodos = 0.02%: LONG lo paga (+), SHORT lo cobra (−).
"""

import os
import sys
import unittest
from unittest.mock import patch

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services.trading_costs import estimate_trade_costs, get_fee_schedule


class TestFeeSchedule(unittest.TestCase):
    def test_known_providers_have_estimates_flagged(self):
        for provider in ('binance', 'coinbase', 'kraken'):
            schedule = get_fee_schedule(provider)
            self.assertIsNotNone(schedule, provider)
            self.assertTrue(schedule['verify'], f"{provider} debe estar marcado verify")
            self.assertGreater(schedule['taker_pct'], 0.0)

    def test_alpaca_is_zero_commission_fact(self):
        schedule = get_fee_schedule('alpaca', market='stock')
        self.assertEqual(schedule['taker_pct'], 0.0)
        self.assertFalse(schedule['verify'])

    def test_kraken_perp_uses_futures_schedule(self):
        schedule = get_fee_schedule('kraken', market='crypto_perp')
        self.assertEqual(schedule['taker_pct'], 0.05)

    def test_yahoo_has_no_schedule(self):
        self.assertIsNone(get_fee_schedule('yahoo', market='stock'))

    def test_env_override(self):
        with patch.dict(os.environ, {'SYNAPSE_FEES_BINANCE_TAKER_PCT': '0.05',
                                     'SYNAPSE_FEES_BINANCE_MAKER_PCT': '0.02'}):
            schedule = get_fee_schedule('binance')
            self.assertEqual(schedule['taker_pct'], 0.05)
            self.assertEqual(schedule['maker_pct'], 0.02)
            self.assertEqual(schedule['source'], 'environment_override')
            self.assertFalse(schedule['verify'])

    def test_invalid_env_falls_back_with_warning(self):
        with patch.dict(os.environ, {'SYNAPSE_FEES_BINANCE_TAKER_PCT': 'no-es-numero'}):
            schedule = get_fee_schedule('binance')
            self.assertEqual(schedule['taker_pct'], 0.10)  # default vigente


class TestNetRRMath(unittest.TestCase):
    def test_binance_long_net_rr_hand_computed(self):
        res = estimate_trade_costs('LONG', entry=100.0, stop=98.0, take_profit=106.0,
                                   provider='binance', market='crypto')
        self.assertEqual(res['risk_pct'], 2.0)
        self.assertEqual(res['reward_pct'], 6.0)
        self.assertEqual(res['gross_rr_ratio'], 3.0)
        self.assertEqual(res['fees_pct'], 0.20)
        self.assertEqual(res['slippage_pct'], 0.10)
        self.assertEqual(res['total_cost_pct'], 0.30)
        # (6 - 0.30) / (2 + 0.30) = 2.478... -> 2.48
        self.assertEqual(res['net_rr_ratio'], 2.48)

    def test_coinbase_maker_entry_lower_fees(self):
        res_taker = estimate_trade_costs('LONG', 100.0, 98.0, 106.0, provider='coinbase')
        res_maker = estimate_trade_costs('LONG', 100.0, 98.0, 106.0, provider='coinbase',
                                         maker_entry=True)
        self.assertEqual(res_taker['fees_pct'], 1.20)   # 0.60 + 0.60
        self.assertEqual(res_maker['fees_pct'], 0.90)   # 0.30 + 0.60
        self.assertGreater(res_taker['total_cost_pct'], res_maker['total_cost_pct'])

    def test_short_direction_math(self):
        # SHORT 100 -> stop 102 (risk 2%), target 94 (reward 6%)
        res = estimate_trade_costs('SHORT', entry=100.0, stop=102.0, take_profit=94.0,
                                   provider='binance')
        self.assertEqual(res['risk_pct'], 2.0)
        self.assertEqual(res['reward_pct'], 6.0)
        self.assertEqual(res['gross_rr_ratio'], 3.0)

    def test_caller_fee_override(self):
        res = estimate_trade_costs('LONG', 100.0, 98.0, 106.0, provider='binance',
                                   taker_fee_pct=0.0, maker_fee_pct=0.0)
        self.assertEqual(res['fees_pct'], 0.0)
        self.assertEqual(res['fee_source'], 'caller_override')
        # solo queda slippage: net = (6-0.1)/(2+0.1) = 5.9/2.1 = 2.809... -> 2.81
        self.assertEqual(res['net_rr_ratio'], 2.81)


class TestFunding(unittest.TestCase):
    def test_perp_long_pays_funding(self):
        res = estimate_trade_costs('LONG', 100.0, 98.0, 106.0, provider='kraken',
                                   market='crypto_perp', funding_rate=0.0001,
                                   expected_hold_hours=16.0)
        # 0.01%/8h × 2 periodos = +0.02% de costo para el long
        self.assertAlmostEqual(res['funding_pct'], 0.02, places=6)
        self.assertTrue(any('PAGA' in a for a in res['assumptions']))

    def test_perp_short_receives_funding(self):
        res = estimate_trade_costs('SHORT', 100.0, 102.0, 94.0, provider='kraken',
                                   market='crypto_perp', funding_rate=0.0001,
                                   expected_hold_hours=16.0)
        self.assertAlmostEqual(res['funding_pct'], -0.02, places=6)
        self.assertTrue(any('COBRA' in a for a in res['assumptions']))

    def test_funding_not_invented_without_hold(self):
        res = estimate_trade_costs('LONG', 100.0, 98.0, 106.0, provider='kraken',
                                   market='crypto_perp', funding_rate=0.0001)
        self.assertIsNone(res['funding_pct'])
        self.assertTrue(any('NO estimado' in a for a in res['assumptions']))
        # El net excluye funding y debe declararlo como cota optimista
        self.assertTrue(any('cota superior' in a for a in res['assumptions']))

    def test_spot_market_has_no_funding(self):
        res = estimate_trade_costs('LONG', 100.0, 98.0, 106.0, provider='binance',
                                   market='crypto', funding_rate=0.0001,
                                   expected_hold_hours=16.0)
        self.assertIsNone(res['funding_pct'])
        self.assertTrue(any('no aplica' in a for a in res['assumptions']))


class TestHonestDegradation(unittest.TestCase):
    def test_unknown_provider_fees_not_invented(self):
        res = estimate_trade_costs('LONG', 100.0, 98.0, 106.0, provider='yahoo',
                                   market='stock')
        self.assertIsNone(res['fees_pct'])
        self.assertTrue(any('no se inventan' in a for a in res['assumptions']))
        # Sin fees: net = gross (solo slippage)... en realidad slippage sí aplica:
        self.assertAlmostEqual(res['net_rr_ratio'],
                               round((6.0 - 0.10) / (2.0 + 0.10), 2))

    def test_zero_risk_not_calculable(self):
        res = estimate_trade_costs('LONG', 100.0, 100.0, 106.0, provider='binance')
        self.assertIsNone(res['gross_rr_ratio'])
        self.assertIsNone(res['net_rr_ratio'])
        self.assertTrue(any('no calculable' in a for a in res['assumptions']))

    def test_bad_inputs_none_safe(self):
        res = estimate_trade_costs('LONG', None, 98.0, 106.0)
        self.assertIsNone(res['net_rr_ratio'])
        self.assertTrue(res['assumptions'])

    def test_negative_reward_disclosed(self):
        # Target del lado incorrecto: reward <= 0 se declara, no se silencia.
        res = estimate_trade_costs('LONG', 100.0, 98.0, 97.0, provider='binance')
        self.assertTrue(any('target del lado incorrecto' in a for a in res['assumptions']))
        self.assertIsNone(res['gross_rr_ratio'])


if __name__ == '__main__':
    unittest.main()
