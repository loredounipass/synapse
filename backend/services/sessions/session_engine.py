"""Motor de sesiones bursátiles y ventanas de liquidez (DST-correcto).

DEFINICIONES (documentadas — horarios reales de cada plaza, no inventados):

 Sesiones (horario LOCAL de cada plaza; el conversión a UTC la hace zoneinfo,
 por lo que el DST de cada país se aplica solo):
   - sydney:     Australia/Sydney 10:00-16:00  (horario regular ASX)
   - asia:       Asia/Tokyo       09:00-15:00  (sesión diurna del TSE)
   - london:     Europe/London    08:00-16:30  (horario regular LSE)
   - new_york:   America/New_York 09:30-16:00  (sesión regular NYSE)

 Killzones (ventanas de liquidez institucional, definidas en hora local de su
 sesión — convención documentada y configurable; son las ventanas de apertura
 y cierre de cada plaza + el solapamiento Londres-NY, que es el de máxima
 liquidez bursátil):
   - asia_open:           Tokyo   09:00-11:00
   - london_open:         London  08:00-10:00
   - london_close:        London  14:30-16:30
   - ny_open:             NY      09:30-11:30
   - ny_close:            NY      14:00-16:00
   - london_ny_overlap:   intersección CALCULADA de las ventanas de Londres y
                          NY (no hardcodeada: cambia con el DST de cada plaza)

 NIVELES DE SESIÓN (sessionLevels): máximo/mínimo de las velas CUYA APERTURA
 cae dentro de la ventana MÁS RECIENTE de cada sesión — la que está en curso
 o, si aún no abrió hoy (en la timezone de la sesión), la de ayer, que es la
 última completada. Es la referencia útil para el trading (Asia High/Low,
 Londres High/Low...): si a las 15:00 UTC en Tokio ya es medianoche, la
 "sesión de Asia" relevante para el agente es la que cerró a las 06:00 UTC,
 no la que abre en 9 horas.
 Si no hay velas en la ventana → high/low None (dato ausente, no cero
 inventado).

 FESTIVOS: este motor NO conoce el calendario de festivos de cada plaza (eso
 requiere fuente externa). El contexto lo declara explícitamente y el agente
 debe verificarlo con su herramienta de búsqueda web cuando la operación
 dependa de la sesión (instrucción en el system prompt). Nunca se afirma "hoy
 es festivo" ni "hoy es día hábil" sin evidencia.
"""

import datetime as _dt
from bisect import bisect_right
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

UTC = _dt.timezone.utc

# Definición canónica de sesiones (horario local de la plaza).
SESSION_DEFINITIONS: Dict[str, Dict[str, Any]] = {
    'sydney': {
        'label': 'Sídney (ASX)',
        'timezone': 'Australia/Sydney',
        'open_local': (10, 0),
        'close_local': (16, 0),
    },
    'asia': {
        'label': 'Asia (Tokyo/TSE)',
        'timezone': 'Asia/Tokyo',
        'open_local': (9, 0),
        'close_local': (15, 0),
    },
    'london': {
        'label': 'Londres (LSE)',
        'timezone': 'Europe/London',
        'open_local': (8, 0),
        'close_local': (16, 30),
    },
    'new_york': {
        'label': 'Nueva York (NYSE regular)',
        'timezone': 'America/New_York',
        'open_local': (9, 30),
        'close_local': (16, 0),
    },
}

# Killzones en hora local de su sesión (convención documentada, configurable).
KILLZONE_DEFINITIONS: Dict[str, Dict[str, Any]] = {
    'asia_open': {'session': 'asia', 'open_local': (9, 0), 'close_local': (11, 0),
                  'label': 'Apertura Asia'},
    'london_open': {'session': 'london', 'open_local': (8, 0), 'close_local': (10, 0),
                    'label': 'Apertura Londres'},
    'london_close': {'session': 'london', 'open_local': (14, 30), 'close_local': (16, 30),
                     'label': 'Cierre Londres'},
    'ny_open': {'session': 'new_york', 'open_local': (9, 30), 'close_local': (11, 30),
                'label': 'Apertura Nueva York'},
    'ny_close': {'session': 'new_york', 'open_local': (14, 0), 'close_local': (16, 0),
                 'label': 'Cierre Nueva York'},
    # 'london_ny_overlap' se calcula dinámicamente (intersección de ventanas).
}


def _local_window_utc(now_utc: _dt.datetime, tz_name: str,
                      open_local, close_local) -> Dict[str, Any]:
    """Ventana [apertura, cierre] UTC de HOY en la timezone de la sesión.

    Construye el datetime local con zoneinfo (el offset correcto —incluyendo
    DST— se resuelve automáticamente) y lo convierte a UTC.
    """
    tz = ZoneInfo(tz_name)
    local_today = now_utc.astimezone(tz).date()
    open_naive = _dt.datetime.combine(local_today, _dt.time(*open_local))
    close_naive = _dt.datetime.combine(local_today, _dt.time(*close_local))
    open_utc = open_naive.replace(tzinfo=tz).astimezone(UTC)
    close_utc = close_naive.replace(tzinfo=tz).astimezone(UTC)
    # Si el cierre cae antes que la apertura (ventana que cruza medianoche),
    # el cierre pertenece al día siguiente. (Ninguna sesión actual cruza, pero
    # el motor soporta definiciones futuras.)
    if close_utc <= open_utc:
        close_utc += _dt.timedelta(days=1)
    return {'openUtc': open_utc, 'closeUtc': close_utc, 'tz': tz}


def _most_recent_window_utc(now_utc: _dt.datetime, tz_name: str,
                            open_local, close_local) -> Dict[str, Any]:
    """Ventana MÁS RECIENTE de una sesión: la de hoy (tz de la sesión) si ya
    abrió; si no, la de ayer (la última completada). DST-safe."""
    window = _local_window_utc(now_utc, tz_name, open_local, close_local)
    if now_utc >= window['openUtc']:
        return window
    tz = window['tz']
    local_yesterday = now_utc.astimezone(tz).date() - _dt.timedelta(days=1)
    open_naive = _dt.datetime.combine(local_yesterday, _dt.time(*open_local))
    close_naive = _dt.datetime.combine(local_yesterday, _dt.time(*close_local))
    open_utc = open_naive.replace(tzinfo=tz).astimezone(UTC)
    close_utc = close_naive.replace(tzinfo=tz).astimezone(UTC)
    if close_utc <= open_utc:
        close_utc += _dt.timedelta(days=1)
    return {'openUtc': open_utc, 'closeUtc': close_utc, 'tz': tz}


def _fmt_utc(dt_utc: _dt.datetime) -> str:
    return dt_utc.strftime('%Y-%m-%d %H:%M UTC')


def session_status_at(now_utc: _dt.datetime, session_def: Dict[str, Any]) -> Dict[str, Any]:
    """Estado de UNA sesión en un instante dado: open/closed/upcoming + horarios."""
    window = _local_window_utc(now_utc, session_def['timezone'],
                               session_def['open_local'], session_def['close_local'])
    open_utc, close_utc = window['openUtc'], window['closeUtc']
    local_now = now_utc.astimezone(window['tz'])

    if open_utc <= now_utc < close_utc:
        status = 'open'
        minutes_to_open = None
        minutes_since_close = None
    else:
        # Próxima apertura: hoy si aún no abrió, sino mañana.
        if now_utc < open_utc:
            next_open = open_utc
        else:
            next_open = open_utc + _dt.timedelta(days=1)
        # Recalcular la apertura "mañana" en la tz de la sesión (DST-safe).
        next_local_date = now_utc.astimezone(window['tz']).date()
        if now_utc >= close_utc:
            next_local_date = next_local_date + _dt.timedelta(days=1)
        next_open_naive = _dt.datetime.combine(next_local_date, _dt.time(*session_def['open_local']))
        next_open = next_open_naive.replace(tzinfo=window['tz']).astimezone(UTC)
        status = 'upcoming' if (next_open - now_utc) <= _dt.timedelta(hours=24) else 'closed'
        minutes_to_open = int((next_open - now_utc).total_seconds() // 60)
        minutes_since_close = int((now_utc - close_utc).total_seconds() // 60) if now_utc >= close_utc else None

    return {
        'label': session_def['label'],
        'timezone': session_def['timezone'],
        'status': status,
        'localTime': local_now.strftime('%H:%M'),
        'localOpen': '%02d:%02d' % session_def['open_local'],
        'localClose': '%02d:%02d' % session_def['close_local'],
        'openUtc': _fmt_utc(open_utc),
        'closeUtc': _fmt_utc(close_utc),
        'minutesToOpen': minutes_to_open,
        'minutesSinceClose': minutes_since_close,
    }


def _compute_overlap_window(now_utc: _dt.datetime) -> Optional[Dict[str, Any]]:
    """Intersección DINÁMICA de las ventanas de hoy de Londres y NY (DST-safe)."""
    london = _local_window_utc(now_utc, SESSION_DEFINITIONS['london']['timezone'],
                               SESSION_DEFINITIONS['london']['open_local'],
                               SESSION_DEFINITIONS['london']['close_local'])
    ny = _local_window_utc(now_utc, SESSION_DEFINITIONS['new_york']['timezone'],
                           SESSION_DEFINITIONS['new_york']['open_local'],
                           SESSION_DEFINITIONS['new_york']['close_local'])
    start = max(london['openUtc'], ny['openUtc'])
    end = min(london['closeUtc'], ny['closeUtc'])
    if start >= end:
        return None
    return {'openUtc': start, 'closeUtc': end}


def get_session_context(now_utc: Optional[_dt.datetime] = None,
                        times_ms: Optional[List[int]] = None,
                        highs: Optional[List[float]] = None,
                        lows: Optional[List[float]] = None) -> Dict[str, Any]:
    """Contexto completo de sesiones/killzones/niveles para un instante.

    times_ms/highs/lows: series de velas (apertura en ms) para calcular los
    niveles de sesión de HOY (high/low de las velas dentro de cada ventana).
    """
    if now_utc is None:
        now_utc = _dt.datetime.now(UTC)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=UTC)

    sessions: Dict[str, Any] = {}
    active_sessions: List[str] = []
    for name, definition in SESSION_DEFINITIONS.items():
        state = session_status_at(now_utc, definition)
        sessions[name] = state
        if state['status'] == 'open':
            active_sessions.append(name)

    # --- Killzones: ventanas activas + próxima que abre (en 24h)
    killzone_windows: List[Dict[str, Any]] = []
    for kz_name, kz in KILLZONE_DEFINITIONS.items():
        session_def = SESSION_DEFINITIONS[kz['session']]
        window = _local_window_utc(now_utc, session_def['timezone'],
                                   kz['open_local'], kz['close_local'])
        killzone_windows.append({
            'name': kz_name, 'label': kz['label'],
            'openUtc': window['openUtc'], 'closeUtc': window['closeUtc'],
        })
    overlap = _compute_overlap_window(now_utc)
    if overlap is not None:
        killzone_windows.append({
            'name': 'london_ny_overlap',
            'label': 'Solapamiento Londres-NY (máxima liquidez bursátil)',
            'openUtc': overlap['openUtc'], 'closeUtc': overlap['closeUtc'],
        })

    active_killzones = [
        kz['name'] for kz in killzone_windows
        if kz['openUtc'] <= now_utc < kz['closeUtc']
    ]
    upcoming = sorted(
        (kz for kz in killzone_windows if kz['openUtc'] > now_utc),
        key=lambda kz: kz['openUtc'],
    )
    next_killzone = None
    for kz in upcoming:
        if (kz['openUtc'] - now_utc) <= _dt.timedelta(hours=24):
            next_killzone = {'name': kz['name'], 'label': kz['label'],
                             'startsUtc': _fmt_utc(kz['openUtc'])}
            break

    # --- Niveles de sesión de HOY (high/low de velas dentro de la ventana)
    session_levels: Dict[str, Any] = {}
    n_candles = len(highs) if highs and lows and times_ms else 0
    if n_candles:
        times_norm = list(times_ms)
        if max(times_norm) < 1_0000_0000_000:  # segundos -> ms (defensivo)
            times_norm = [int(t) * 1000 for t in times_norm]
        for name, definition in SESSION_DEFINITIONS.items():
            window = _most_recent_window_utc(now_utc, definition['timezone'],
                                             definition['open_local'], definition['close_local'])
            start_ms = int(window['openUtc'].timestamp() * 1000)
            end_ms = int(window['closeUtc'].timestamp() * 1000)
            lo = bisect_right(times_norm, start_ms - 1)
            hi = bisect_right(times_norm, end_ms - 1)
            window_highs = [float(highs[i]) for i in range(lo, hi) if highs[i] is not None]
            window_lows = [float(lows[i]) for i in range(lo, hi) if lows[i] is not None]
            session_levels[name] = {
                'label': definition['label'],
                'high': max(window_highs) if window_highs else None,
                'low': min(window_lows) if window_lows else None,
                'candlesInWindow': hi - lo,
                'windowComplete': now_utc >= window['closeUtc'],
                'windowOpenUtc': _fmt_utc(window['openUtc']),
                'windowCloseUtc': _fmt_utc(window['closeUtc']),
            }

    # --- Fin de semana (referencia NY, plaza que fija el calendario global bursátil)
    ny_now = now_utc.astimezone(ZoneInfo(SESSION_DEFINITIONS['new_york']['timezone']))
    is_weekend = ny_now.weekday() >= 5

    # --- Notas de liquidez (deterministas, sin afirmar festivos)
    notes: List[str] = []
    if is_weekend:
        notes.append(
            'Weekend (referencia NY): las acciones están CERRADAS; el cripto opera 24/7 '
            'pero con liquidez y spreads sensiblemente peores. Evitar entradas sin gatillo '
            'explícito y con riesgo reducido.'
        )
    if not active_sessions:
        notes.append(
            'Ninguna sesión bursátil principal abierta: liquidez institucional baja. '
            'Cualquier entrada ahora exige gatillo mecánico y riesgo reducido.'
        )
    if active_killzones:
        notes.append(f"Killzone activa: {', '.join(active_killzones)} (ventana de mayor presión institucional).")
    if next_killzone:
        notes.append(f"Próxima killzone: {next_killzone['label']} desde {next_killzone['startsUtc']}.")
    notes.append(
        'Festivos: este motor NO conoce calendarios de festivos. Si la operación depende '
        'de la sesión (apertura/cierre, killzones), VERIFICAR con web_search si hoy es '
        'festivo en la plaza correspondiente antes de afirmar que la liquidez es normal.'
    )

    return {
        'serverUtc': now_utc.strftime('%Y-%m-%d %H:%M:%S UTC'),
        'isWeekend': is_weekend,
        'sessions': sessions,
        'activeSessions': active_sessions,
        'killzones': {'active': active_killzones, 'next': next_killzone},
        'sessionLevels': session_levels,
        'liquidityNotes': notes,
        'holidayDisclaimer': 'Festivos NO verificados automáticamente: usar web_search cuando la sesión sea crítica.',
    }
