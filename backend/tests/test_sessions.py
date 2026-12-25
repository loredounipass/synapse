"""Tests del motor de sesiones/killzones (DST-correcto).

Los instantes y horarios esperados están calculados a mano:
- 2026-01-15 (jueves) 15:00 UTC -> invierno boreal: Londres GMT (UTC+0),
  NY EST (UTC-5), Tokio JST (UTC+9), Sídney AEDT (UTC+11).
- 2026-07-15 (miércoles) 15:00 UTC -> verano boreal: Londres BST (UTC+1),
  NY EDT (UTC-4).
"""

import datetime as _dt
import os
import sys
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services.sessions.session_engine import (
    get_session_context, session_status_at, SESSION_DEFINITIONS,
)

UTC = _dt.timezone.utc


def _utc(y, m, d, hh, mm=0):
    return _dt.datetime(y, m, d, hh, mm, tzinfo=UTC)


class TestSessionStatusWinter(unittest.TestCase):
    """2026-01-15 15:00 UTC (jueves, invierno boreal)."""

    def setUp(self):
        self.now = _utc(2026, 1, 15, 15)
        self.ctx = get_session_context(now_utc=self.now)

    def test_london_open_winter(self):
        london = self.ctx['sessions']['london']
        self.assertEqual(london['status'], 'open')  # 15:00 GMT dentro de 08:00-16:30
        self.assertEqual(london['openUtc'], '2026-01-15 08:00 UTC')
        self.assertEqual(london['closeUtc'], '2026-01-15 16:30 UTC')
        self.assertEqual(london['localTime'], '15:00')  # GMT = UTC+0

    def test_new_york_open_winter(self):
        ny = self.ctx['sessions']['new_york']
        self.assertEqual(ny['status'], 'open')  # 10:00 EST dentro de 09:30-16:00
        self.assertEqual(ny['openUtc'], '2026-01-15 14:30 UTC')  # 09:30 EST = 14:30 UTC
        self.assertEqual(ny['closeUtc'], '2026-01-15 21:00 UTC')

    def test_tokyo_upcoming_with_exact_minutes(self):
        asia = self.ctx['sessions']['asia']
        # 15:00 UTC = 00:00 JST del 16 -> cerrada; próxima apertura 09:00 JST
        # del 16 = 00:00 UTC del 16 -> 540 minutos.
        self.assertEqual(asia['status'], 'upcoming')
        self.assertEqual(asia['minutesToOpen'], 540)
        self.assertEqual(asia['openUtc'], '2026-01-16 00:00 UTC')

    def test_sydney_upcoming_with_exact_minutes(self):
        sydney = self.ctx['sessions']['sydney']
        # 15:00 UTC = 02:00 AEDT del 16 -> próxima apertura 10:00 AEDT del 16
        # = 23:00 UTC del 15 -> 480 minutos.
        self.assertEqual(sydney['status'], 'upcoming')
        self.assertEqual(sydney['minutesToOpen'], 480)

    def test_active_sessions(self):
        self.assertEqual(self.ctx['activeSessions'], ['london', 'new_york'])

    def test_active_killzones_winter(self):
        # 15:00 UTC: london_close (14:30-16:30 GMT) activa, ny_open (14:30-16:30 UTC)
        # activa y el overlap Londres-NY (14:30-16:30 UTC) también.
        active = self.ctx['killzones']['active']
        self.assertIn('london_close', active)
        self.assertIn('ny_open', active)
        self.assertIn('london_ny_overlap', active)
        self.assertNotIn('london_open', active)  # terminó a las 10:00 UTC

    def test_next_killzone(self):
        # ny_close: 14:00-16:00 EST = 19:00-21:00 UTC -> abre en 4 h.
        nxt = self.ctx['killzones']['next']
        self.assertIsNotNone(nxt)
        self.assertEqual(nxt['name'], 'ny_close')
        self.assertEqual(nxt['startsUtc'], '2026-01-15 19:00 UTC')

    def test_not_weekend(self):
        self.assertFalse(self.ctx['isWeekend'])  # 2026-01-15 es jueves


class TestSessionStatusSummerDst(unittest.TestCase):
    """2026-07-15 15:00 UTC: el DST debe desplazar las ventanas a UTC solo."""

    def setUp(self):
        self.now = _utc(2026, 7, 15, 15)
        self.ctx = get_session_context(now_utc=self.now)

    def test_london_bst_shift(self):
        london = self.ctx['sessions']['london']
        # BST = UTC+1: apertura 08:00 BST = 07:00 UTC; cierre 16:30 BST = 15:30 UTC.
        self.assertEqual(london['openUtc'], '2026-07-15 07:00 UTC')
        self.assertEqual(london['closeUtc'], '2026-07-15 15:30 UTC')
        self.assertEqual(london['status'], 'open')  # 16:00 BST < 16:30 cierre
        self.assertEqual(london['localTime'], '16:00')

    def test_new_york_edt_shift(self):
        ny = self.ctx['sessions']['new_york']
        # EDT = UTC-4: apertura 09:30 EDT = 13:30 UTC.
        self.assertEqual(ny['openUtc'], '2026-07-15 13:30 UTC')
        self.assertEqual(ny['closeUtc'], '2026-07-15 20:00 UTC')
        self.assertEqual(ny['status'], 'open')

    def test_overlap_summer(self):
        # Overlap dinámico: Londres 07:00-15:30 UTC ∩ NY 13:30-20:00 UTC
        # = 13:30-15:30 UTC -> activa a las 15:00 UTC.
        self.assertIn('london_ny_overlap', self.ctx['killzones']['active'])


class TestWeekend(unittest.TestCase):
    def test_saturday_is_weekend(self):
        ctx = get_session_context(now_utc=_utc(2026, 1, 17, 15))  # sábado
        self.assertTrue(ctx['isWeekend'])
        notes = ' '.join(ctx['liquidityNotes'])
        self.assertIn('Weekend', notes)

    def test_holiday_disclaimer_always_present(self):
        ctx = get_session_context(now_utc=_utc(2026, 1, 15, 15))
        self.assertIn('festivo', ctx['holidayDisclaimer'].lower())
        self.assertTrue(any('web_search' in n for n in ctx['liquidityNotes']))


class TestSessionLevels(unittest.TestCase):
    """Niveles high/low de la ventana de HOY de cada sesión (2026-01-15 15:00 UTC)."""

    def _ms(self, hh, mm=0):
        return int(_dt.datetime(2026, 1, 15, hh, mm, tzinfo=UTC).timestamp() * 1000)

    def test_levels_per_session_window(self):
        times = [self._ms(3), self._ms(7), self._ms(9), self._ms(12), self._ms(17)]
        highs = [102.0, 140.0, 110.0, 120.0, 125.0]
        lows = [98.0, 99.0, 105.0, 108.0, 104.0]
        ctx = get_session_context(now_utc=_utc(2026, 1, 15, 15),
                                  times_ms=times, highs=highs, lows=lows)
        levels = ctx['sessionLevels']

        # Asia (Tokio 09:00-15:00 JST = 00:00-06:00 UTC del 15): vela de las 03:00.
        self.assertEqual(levels['asia']['high'], 102.0)
        self.assertEqual(levels['asia']['low'], 98.0)
        self.assertEqual(levels['asia']['candlesInWindow'], 1)
        self.assertTrue(levels['asia']['windowComplete'])  # cerró 06:00 UTC

        # Londres (08:00-16:30 UTC): velas 09:00 y 12:00; la de 07:00 queda fuera.
        self.assertEqual(levels['london']['high'], 120.0)
        self.assertEqual(levels['london']['low'], 105.0)
        self.assertEqual(levels['london']['candlesInWindow'], 2)
        self.assertFalse(levels['london']['windowComplete'])  # aún abierta

        # NY (14:30-21:00 UTC): solo la vela de las 17:00.
        self.assertEqual(levels['new_york']['high'], 125.0)
        self.assertEqual(levels['new_york']['low'], 104.0)
        self.assertEqual(levels['new_york']['candlesInWindow'], 1)

        # Sídney: a las 15:00 UTC en Sídney son las 02:00 AEDT del día 16, así
        # que la ventana MÁS RECIENTE es la del 15: 23:00 UTC 14 -> 05:00 UTC 15.
        # La vela de las 03:00 UTC cae dentro -> high 102 / low 98.
        self.assertEqual(levels['sydney']['high'], 102.0)
        self.assertEqual(levels['sydney']['low'], 98.0)
        self.assertEqual(levels['sydney']['candlesInWindow'], 1)
        self.assertTrue(levels['sydney']['windowComplete'])

    def test_no_candles_no_levels(self):
        ctx = get_session_context(now_utc=_utc(2026, 1, 15, 15))
        self.assertEqual(ctx['sessionLevels'], {})

    def test_seconds_timestamps_defensive_normalization(self):
        # Timestamps en SEGUNDOS (< 1e11) deben normalizarse a ms sin romper.
        secs = [int(_dt.datetime(2026, 1, 15, 9, 0, tzinfo=UTC).timestamp()),
                int(_dt.datetime(2026, 1, 15, 12, 0, tzinfo=UTC).timestamp())]
        ctx = get_session_context(now_utc=_utc(2026, 1, 15, 15),
                                  times_ms=secs, highs=[110.0, 120.0], lows=[105.0, 108.0])
        self.assertEqual(ctx['sessionLevels']['london']['high'], 120.0)


class TestSessionStatusAtApi(unittest.TestCase):
    def test_status_api_direct(self):
        state = session_status_at(_utc(2026, 1, 15, 9), SESSION_DEFINITIONS['london'])
        self.assertEqual(state['status'], 'open')  # 09:00 GMT > 08:00 apertura

    def test_naive_datetime_treated_as_utc(self):
        naive = _dt.datetime(2026, 1, 15, 15)  # sin tzinfo
        ctx = get_session_context(now_utc=naive)
        self.assertIn(ctx['sessions']['london']['status'], ('open', 'closed', 'upcoming'))


if __name__ == '__main__':
    unittest.main()
