"""Volatilidad: Average True Range de Wilder (el estándar de TradingView/Binance).

Definición determinista (documentada, sin invención):
  TR_i = max(high_i - low_i, |high_i - close_{i-1}|, |low_i - close_{i-1}|)
  (TR_0 no tiene cierre previo: se usa high_0 - low_0)
  ATR se inicializa con la media simple de los primeros `period` TR y después
  se suaviza con la Recursive Moving Average de Wilder:
      ATR_i = (ATR_{i-1} * (period - 1) + TR_i) / period
  Las posiciones con historia insuficiente devuelve None (NO se rellena con cero:
  un ATR None es "dato ausente", no "volatilidad cero").
"""

from typing import List, Optional


def compute_true_range_series(highs, lows, closes) -> List[float]:
    """True Range por vela. Listas de igual largo; [] si son inconsistentes."""
    n = len(closes)
    if n == 0 or len(highs) != n or len(lows) != n:
        return []
    trs: List[float] = []
    for i in range(n):
        h = float(highs[i])
        l = float(lows[i])
        if i == 0:
            trs.append(max(0.0, h - l))
        else:
            prev_close = float(closes[i - 1])
            trs.append(max(0.0, h - l, abs(h - prev_close), abs(l - prev_close)))
    return trs


def compute_atr_series(highs, lows, closes, period: int = 14) -> List[Optional[float]]:
    """Serie ATR de Wilder del mismo largo que las entradas (None hasta converger)."""
    n = len(closes)
    if period < 1 or n == 0 or len(highs) != n or len(lows) != n:
        return [None] * n
    trs = compute_true_range_series(highs, lows, closes)
    if len(trs) < period:
        return [None] * n
    atr: List[Optional[float]] = [None] * n
    atr[period - 1] = sum(trs[:period]) / period
    for i in range(period, n):
        atr[i] = (atr[i - 1] * (period - 1) + trs[i]) / period
    return atr


def compute_atr(highs, lows, closes, period: int = 14) -> Optional[float]:
    """Valor ATR actual (último de la serie) o None si no hay historia suficiente."""
    series = compute_atr_series(highs, lows, closes, period)
    for value in reversed(series):
        if value is not None:
            return value
    return None
