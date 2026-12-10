"""Cálculo canónico de Pivot Points (Puntos Pivote Clásicos y Fibonacci estilo TradingView/Binance).

Soporta:
1. Puntos Pivote Clásicos (Floor Trader Pivots):
   P = (H + L + C) / 3
   R1 = 2P - L, S1 = 2P - H
   R2 = P + (H - L), S2 = P - (H - L)
   R3 = H + 2(P - L), S3 = L - 2(H - P)
2. Puntos Pivote Fibonacci:
   P = (H + L + C) / 3
   R1 = P + 0.382 * (H - L), S1 = P - 0.382 * (H - L)
   R2 = P + 0.618 * (H - L), S2 = P - 0.618 * (H - L)
   R3 = P + 1.000 * (H - L), S3 = P - 1.000 * (H - L)
"""

from typing import Any, Dict, Optional, Tuple


class PivotResult(tuple):
    """Tupla de 6 elementos (r1, r2, r3, s1, s2, s3) para compatibilidad total con unpacks existentes,

    enriquecida con atributos para el pivote central 'p' y niveles Fibonacci.
    """

    def __new__(
        cls,
        r1: Optional[float],
        r2: Optional[float],
        r3: Optional[float],
        s1: Optional[float],
        s2: Optional[float],
        s3: Optional[float],
        p: Optional[float] = None,
        fibonacci: Optional[Dict[str, Optional[float]]] = None,
        h: Optional[float] = None,
        l: Optional[float] = None,
        c: Optional[float] = None,
    ):
        return super().__new__(cls, (r1, r2, r3, s1, s2, s3))

    def __init__(
        self,
        r1: Optional[float],
        r2: Optional[float],
        r3: Optional[float],
        s1: Optional[float],
        s2: Optional[float],
        s3: Optional[float],
        p: Optional[float] = None,
        fibonacci: Optional[Dict[str, Optional[float]]] = None,
        h: Optional[float] = None,
        l: Optional[float] = None,
        c: Optional[float] = None,
    ):
        self.p = p
        self.pivot = p
        self.r1 = r1
        self.r2 = r2
        self.r3 = r3
        self.s1 = s1
        self.s2 = s2
        self.s3 = s3
        self.h = h
        self.l = l
        self.c = c
        self.fibonacci = fibonacci or {
            "p": None,
            "r1": None,
            "r2": None,
            "r3": None,
            "s1": None,
            "s2": None,
            "s3": None,
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "p": self.p,
            "pivot": self.pivot,
            "r1": self.r1,
            "r2": self.r2,
            "r3": self.r3,
            "s1": self.s1,
            "s2": self.s2,
            "s3": self.s3,
            "h": self.h,
            "l": self.l,
            "c": self.c,
            "fibonacci": self.fibonacci,
        }


def _extract_previous_session_bars(times, highs, lows, closes):
    """Extrae las barras del último día completado UTC (o ventana móvil de 24h para cripto/stocks)."""
    if not times:
        return None
    now_ms = times[-1]
    day_ms = 86400000
    today_start = (now_ms // day_ms) * day_ms
    bars = None
    for back in range(1, 8):
        day_start = today_start - back * day_ms
        day_bars = [
            (t, h, l, c)
            for t, h, l, c in zip(times, highs, lows, closes)
            if day_start <= t < day_start + day_ms
        ]
        if len(day_bars) >= 1:
            bars = day_bars
            break
    if bars is None:
        bars = [
            (t, h, l, c)
            for t, h, l, c in zip(times, highs, lows, closes)
            if t <= now_ms and now_ms - t <= day_ms
        ]
        bars = bars[:-1] if len(bars) > 1 else bars
    return bars


def compute_pivots(highs, lows, closes, times) -> PivotResult:
    """Calcula Puntos Pivote Diarios Clásicos y Fibonacci.

    Retorna un PivotResult desempaquetable como (r1, r2, r3, s1, s2, s3)
    con atributos .p, .pivot, y .fibonacci.
    """
    if not times:
        return PivotResult(None, None, None, None, None, None, p=None)

    bars = _extract_previous_session_bars(times, highs, lows, closes)
    if not bars or len(bars) < 1:
        return PivotResult(None, None, None, None, None, None, p=None)

    h = float(max(b[1] for b in bars))
    l = float(min(b[2] for b in bars))
    c = float(bars[-1][3])
    diff = h - l

    # Pivote Central
    p = (h + l + c) / 3.0

    # 1. Puntos Pivote Clásicos (Floor Trader)
    r1 = 2.0 * p - l
    s1 = 2.0 * p - h
    r2 = p + diff
    s2 = p - diff
    r3 = h + 2.0 * (p - l)
    s3 = l - 2.0 * (h - p)

    # 2. Puntos Pivote Fibonacci (0.382, 0.618, 1.000)
    fib_pivots = {
        "p": p,
        "r1": p + 0.382 * diff,
        "r2": p + 0.618 * diff,
        "r3": p + 1.000 * diff,
        "s1": p - 0.382 * diff,
        "s2": p - 0.618 * diff,
        "s3": p - 1.000 * diff,
    }

    return PivotResult(r1, r2, r3, s1, s2, s3, p=p, fibonacci=fib_pivots, h=h, l=l, c=c)


def compute_pivot_points_detailed(highs, lows, closes, times) -> Dict[str, Any]:
    """Retorna un diccionario completo con todos los niveles de pivote clásicos y Fibonacci."""
    res = compute_pivots(highs, lows, closes, times)
    return res.to_dict()
