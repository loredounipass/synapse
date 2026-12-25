"""Tests del régimen cuantitativo y del scoring MTF de 3 capas + veto.

Reglas verificadas (ver services/chat/regime.py y mtf_orchestrator.py):
  - COMPRESSION: squeeze ON en la mayoría de TFs.
  - HIGH_VOLATILITY: bb_width dominante >= 1.75× mediana (squeeze off).
  - TREND_UP/DOWN: ADX >= 25 + DI dominante + precio lado correcto de EMA50.
  - RANGE: ADX < 20. NEUTRAL: resto.
  - T1 ±8 (EMAs), T2 ±5 (order flow + absorción), T3 ±7 (indicadores).
  - Veto: T1 y T2 opuestos con |comp| >= 2.5 -> score ×0.6 + contradiction.
"""

import os
import sys
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services.chat.regime import detect_market_regime, REGIME_WEIGHT_PROFILES
from services.chat.mtf_orchestrator import (
    _evaluate_timeframe_quant,
    analyze_multi_timeframe_concurrently,
)


def _snap(tf, **kwargs):
    base = {
        'timeframe': tf, 'precio': 100.0, 'ema50': 95.0, 'ema200': 90.0,
        'rsi': 55.0, 'macdHistogram': 0.5, 'adx': 26.0,
        'plusDi': 24.0, 'minusDi': 12.0, 'squeezeState': 'off',
        'buySignals': 5, 'sellSignals': 2, 'neutralSignals': 1,
    }
    base.update(kwargs)
    return base


class TestRegimeDetection(unittest.TestCase):
    def test_trend_up(self):
        res = detect_market_regime([_snap('1d'), _snap('4h'), _snap('15m')])
        self.assertEqual(res['regime'], 'TREND_UP')
        self.assertEqual(res['dominantTimeframe'], '1d')
        self.assertEqual(res['weights'], REGIME_WEIGHT_PROFILES['TREND_UP'])

    def test_trend_down(self):
        snaps = [_snap('1d', precio=80.0, ema50=85.0, ema200=90.0,
                     plusDi=12.0, minusDi=24.0, rsi=40.0, macdHistogram=-0.5,
                     buySignals=2, sellSignals=5)]
        res = detect_market_regime(snaps)
        self.assertEqual(res['regime'], 'TREND_DOWN')

    def test_range_low_adx(self):
        res = detect_market_regime([_snap('1d', adx=15.0)])
        self.assertEqual(res['regime'], 'RANGE')

    def test_compression_majority_squeeze(self):
        snaps = [
            _snap('1d', squeezeState='on'), _snap('4h', squeezeState='on'),
            _snap('1h', squeezeState='on'), _snap('15m', squeezeState='off'),
            _snap('5m', squeezeState='off'),
        ]
        res = detect_market_regime(snaps)
        self.assertEqual(res['regime'], 'COMPRESSION')

    def test_high_volatility_by_bb_width_ratio(self):
        # bb_width 1d = (110-90)/100 = 20%; resto ~4% -> mediana 4% -> 20 >= 1.75×4
        snaps = [
            _snap('1d', bbUpper=110.0, bbMiddle=100.0, bbLower=90.0),
            _snap('4h', bbUpper=102.0, bbMiddle=100.0, bbLower=98.0),
            _snap('1h', bbUpper=102.0, bbMiddle=100.0, bbLower=98.0),
            _snap('15m', bbUpper=102.0, bbMiddle=100.0, bbLower=98.0),
        ]
        res = detect_market_regime(snaps)
        self.assertEqual(res['regime'], 'HIGH_VOLATILITY')

    def test_strong_adx_without_direction_is_neutral(self):
        # ADX fuerte pero precio DEBAJO de EMA50 con +DI dominante: sin dirección.
        res = detect_market_regime([_snap('1d', precio=90.0, ema50=95.0)])
        self.assertEqual(res['regime'], 'NEUTRAL')

    def test_no_snapshots_neutral(self):
        res = detect_market_regime([])
        self.assertEqual(res['regime'], 'NEUTRAL')
        self.assertIsNone(res['dominantTimeframe'])


class TestTierScoring(unittest.TestCase):
    def _base_snapshot(self, **over):
        data = _snap('15m')
        data.pop('timeframe')
        data.update(over)
        return data

    def test_tier1_structure_only(self):
        res = _evaluate_timeframe_quant(self._base_snapshot())
        # precio 100 > ema50 95 (+4) y ema50 95 > ema200 90 (+4) -> T1 = 8
        self.assertEqual(res['tier1'], 8.0)
        self.assertEqual(res['tier2'], 0.0)  # sin order flow/absorción: 0, no inventado

    def test_tier2_order_flow_delta(self):
        res = _evaluate_timeframe_quant(self._base_snapshot(
            orderFlow={'deltaPercent': 12.0},
        ))
        # delta 12% > umbral 5% -> +3 × (peso default 1.5/1.5 = 1.0)
        self.assertEqual(res['tier2'], 3.0)

    def test_tier2_absorption_alignment(self):
        res = _evaluate_timeframe_quant(self._base_snapshot(
            orderFlow={'deltaPercent': 12.0},
            absorption={'state': 'bullish_absorption'},
        ))
        self.assertEqual(res['tier2'], 5.0)  # +3 delta +2 absorción, cap ±5

        res_bear = _evaluate_timeframe_quant(self._base_snapshot(
            orderFlow={'deltaPercent': -12.0},
            absorption={'state': 'bearish_absorption'},
        ))
        self.assertEqual(res_bear['tier2'], -5.0)

    def test_tier2_respects_user_min_abs_delta(self):
        policy = {'active_indicators': [
            {'id': 'moving_averages', 'parameters': {}},
            {'id': 'order_flow', 'parameters': {'min_abs_delta_pct': 15, 'weight': 1.5}},
        ]}
        res = _evaluate_timeframe_quant(
            self._base_snapshot(orderFlow={'deltaPercent': 12.0}), setup_policy=policy,
        )
        self.assertEqual(res['tier2'], 0.0)  # 12% < umbral usuario 15%

    def test_tier2_disabled_indicator_is_ignored(self):
        policy = {'active_indicators': [
            {'id': 'moving_averages', 'parameters': {}},
        ]}
        res = _evaluate_timeframe_quant(
            self._base_snapshot(orderFlow={'deltaPercent': 30.0},
                                absorption={'state': 'bullish_absorption'}),
            setup_policy=policy,
        )
        self.assertEqual(res['tier2'], 0.0)  # order_flow apagado por el usuario

    def test_contradiction_veto_damps_score(self):
        # T1 = +8 (estructura alcista) con T2 = -5 (flow+absorción bajistas):
        # T3 neutro (rsi 50, macd 0, adx ausente, votos parejos).
        data = self._base_snapshot(
            rsi=50.0, macdHistogram=0.0, buySignals=3, sellSignals=3,
            orderFlow={'deltaPercent': -12.0},
            absorption={'state': 'bearish_absorption'},
        )
        data.pop('adx', None)
        data.pop('plusDi', None)
        data.pop('minusDi', None)
        res = _evaluate_timeframe_quant(data)
        self.assertEqual(res['tier1'], 8.0)
        self.assertEqual(res['tier2'], -5.0)
        self.assertTrue(res['contradiction'])
        # (8 - 5 + 0) × 0.6 = 1.8
        self.assertAlmostEqual(res['score'], 1.8)
        self.assertEqual(res['bias'], 'NEUTRAL')

    def test_no_veto_when_only_one_side(self):
        res = _evaluate_timeframe_quant(self._base_snapshot(
            orderFlow={'deltaPercent': 12.0},
        ))
        self.assertFalse(res['contradiction'])


class TestOrchestratorRegimeIntegration(unittest.TestCase):
    def _mock_fetch(self, squeeze_on_tfs=('1h',), bb=None):
        def fetch(symbol, tf, market, provider='coinbase'):
            is_bull = tf in ('1d', '4h', '1h', '15m')
            data = _snap(
                tf,
                precio=1700.0 if is_bull else 1690.0,
                ema50=1650.0 if is_bull else 1720.0,
                ema200=1600.0 if is_bull else 1750.0,
                rsi=60.0 if is_bull else 45.0,
                macdHistogram=1.0 if is_bull else -0.5,
                adx=28.0,
                plusDi=26.0 if is_bull else 15.0,
                minusDi=14.0 if is_bull else 25.0,
                squeezeState='on' if tf in squeeze_on_tfs else 'off',
                buySignals=7 if is_bull else 2,
                sellSignals=2 if is_bull else 7,
                neutralSignals=1,
            )
            if bb and tf in bb:
                data.update(bb[tf])
            return data
        return fetch

    def test_regime_detected_and_weights_applied(self):
        res = analyze_multi_timeframe_concurrently(
            self._mock_fetch(), symbol='ETHUSDT', current_interval='15m',
            market='crypto_perp', provider='kraken',
        )
        self.assertEqual(res['regime'], 'TREND_UP')  # 1d: adx 28, +DI>-DI, precio>ema50
        self.assertEqual(res['weights_applied'], REGIME_WEIGHT_PROFILES['TREND_UP'])
        self.assertIn('REGIME: TREND_UP', res['summary_compact'])
        # Las evaluaciones traen el desglose por capas
        for ev in res['evaluations']:
            self.assertIn('tier1', ev)
            self.assertIn('tier2', ev)
            self.assertIn('tier3', ev)
            self.assertIn('contradiction', ev)

    def test_regime_override(self):
        res = analyze_multi_timeframe_concurrently(
            self._mock_fetch(), symbol='ETHUSDT', current_interval='15m',
            market='crypto_perp', provider='kraken', regime_override='RANGE',
        )
        self.assertEqual(res['regime'], 'RANGE')
        self.assertEqual(res['weights_applied'], REGIME_WEIGHT_PROFILES['RANGE'])
        self.assertIn('override', res['regime_reason'])

    def test_compression_majority_changes_weights(self):
        res = analyze_multi_timeframe_concurrently(
            self._mock_fetch(squeeze_on_tfs=('1d', '4h', '1h')),
            symbol='ETHUSDT', current_interval='15m',
            market='crypto_perp', provider='kraken',
        )
        self.assertEqual(res['regime'], 'COMPRESSION')
        self.assertEqual(res['weights_applied'], REGIME_WEIGHT_PROFILES['COMPRESSION'])


if __name__ == '__main__':
    unittest.main()
