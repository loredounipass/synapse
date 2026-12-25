"""Calculador de VPVR (Volume Profile Visible Range / Perfil de Volumen de Rango Visible).

Implementación canónica estilo TradingView con 'Number of Rows' (número de filas)
y 'Value Area Volume %' (porcentaje de volumen del área de valor, 70% estándar).

Calcula la distribución horizontal del volumen real negociado en cada nivel
de precio dentro de la ventana de velas visibles:
- POC (Point of Control): Nivel de precio con el mayor volumen acumulado.
- VAH (Value Area High): Límite superior del 70% del volumen negociado alrededor del POC.
- VAL (Value Area Low): Límite inferior del 70% del volumen negociado alrededor del POC.
- Filas (Rows): Distribución de volumen de compra (up) vs venta (down) por fila.
"""

import math
from typing import Any, Dict, List, Optional


def compute_vpvr(
    opens: List[float],
    highs: List[float],
    lows: List[float],
    closes: List[float],
    volumes: List[float],
    num_rows: int = 24,
    value_area_pct: float = 0.70,
) -> Dict[str, Any]:
    """Calcula el Volume Profile Visible Range (VPVR) particionado por número de filas.

    Args:
        opens: Precios de apertura de las velas visibles.
        highs: Precios máximos de las velas visibles.
        lows: Precios mínimos de las velas visibles.
        closes: Precios de cierre de las velas visibles.
        volumes: Volúmenes de cada vela (quote_volumes o base_volumes reales).
        num_rows: Cantidad de niveles/filas horizontales (por defecto 24, estándar TV).
        value_area_pct: Fracción de volumen para el área de valor (por defecto 0.70 = 70%).

    Returns:
        Diccionario con POC, VAH, VAL, total_volume, value_area_volume y rows.
    """
    empty_result: Dict[str, Any] = {
        "num_rows": max(1, int(num_rows)),
        "poc": None,
        "poc_volume": None,
        "vah": None,
        "val": None,
        "total_volume": 0.0,
        "value_area_volume": 0.0,
        "value_area_percent": int(round(value_area_pct * 100)),
        "rows": [],
    }

    if not closes or not highs or not lows or not opens or not volumes:
        return empty_result

    n_bars = min(len(opens), len(highs), len(lows), len(closes), len(volumes))
    if n_bars < 1:
        return empty_result

    # Filtrar velas y validar tipos numéricos
    clean_bars = []
    for i in range(n_bars):
        o, h, l, c, v = opens[i], highs[i], lows[i], closes[i], volumes[i]
        if o is None or h is None or l is None or c is None or v is None:
            continue
        try:
            fo, fh, fl, fc, fv = float(o), float(h), float(l), float(c), float(v)
            if not (math.isfinite(fo) and math.isfinite(fh) and math.isfinite(fl) and math.isfinite(fc)):
                continue
            fv = max(0.0, fv if math.isfinite(fv) else 0.0)
            if fh < fl:
                fh, fl = fl, fh
            clean_bars.append((fo, fh, fl, fc, fv))
        except (ValueError, TypeError):
            continue

    if not clean_bars:
        return empty_result

    min_price = min(b[2] for b in clean_bars)
    max_price = max(b[1] for b in clean_bars)
    total_raw_vol = sum(b[4] for b in clean_bars)

    num_rows = max(5, min(200, int(num_rows)))
    price_span = max_price - min_price

    # Caso borde: rango plano o una sola vela sin variación
    if price_span <= 1e-12:
        mid = (max_price + min_price) / 2.0
        return {
            "num_rows": num_rows,
            "poc": round(mid, 8),
            "poc_volume": round(total_raw_vol, 4),
            "vah": round(mid, 8),
            "val": round(mid, 8),
            "total_volume": round(total_raw_vol, 4),
            "value_area_volume": round(total_raw_vol, 4),
            "value_area_percent": int(round(value_area_pct * 100)),
            "rows": [
                {
                    "price": round(mid, 8),
                    "price_low": round(min_price, 8),
                    "price_high": round(max_price, 8),
                    "total_volume": round(total_raw_vol, 4),
                    # Rango plano: sin mechas no hay direccion de vela que
                    # asignar. Antes se partia el volumen 50/50 entre buy/sell,
                    # presentando direccion FABRICADA; ahora viaja 0/0 con
                    # direction_known=False y la UI pinta barra neutral.
                    "buy_volume": 0.0,
                    "sell_volume": 0.0,
                    "direction_known": False,
                    "is_poc": True,
                    "in_value_area": True,
                    "volume_percent": 100.0,
                }
            ],
        }

    row_step = price_span / num_rows

    # Inicializar cubetas de filas
    row_lows = [min_price + i * row_step for i in range(num_rows)]
    row_highs = [min_price + (i + 1) * row_step for i in range(num_rows)]
    # Asegurar que el último bin cubra exactamente el máximo por redondeo flotante
    row_highs[-1] = max_price

    row_buy_vol = [0.0] * num_rows
    row_sell_vol = [0.0] * num_rows
    row_total_vol = [0.0] * num_rows

    # Distribuir el volumen de cada vela entre las filas que intersecta
    for o, h, l, c, v in clean_bars:
        if v <= 0.0:
            continue

        bar_range = h - l
        is_bullish = c >= o

        if bar_range <= 1e-12:
            # Vela doji sin mechas: asignar 100% a la fila que contiene el precio
            row_idx = min(num_rows - 1, max(0, int((c - min_price) / row_step)))
            row_total_vol[row_idx] += v
            if is_bullish:
                row_buy_vol[row_idx] += v
            else:
                row_sell_vol[row_idx] += v
        else:
            for i in range(num_rows):
                r_low = row_lows[i]
                r_high = row_highs[i]

                # Longitud del solapamiento entre la vela [l, h] y la fila [r_low, r_high]
                overlap = max(0.0, min(h, r_high) - max(l, r_low))
                if overlap > 0.0:
                    fraction = overlap / bar_range
                    part_vol = v * fraction
                    row_total_vol[i] += part_vol
                    if is_bullish:
                        row_buy_vol[i] += part_vol
                    else:
                        row_sell_vol[i] += part_vol

    calculated_total_volume = sum(row_total_vol)

    # 1. Identificar POC (Point of Control): fila con mayor volumen acumulado
    poc_idx = 0
    max_row_vol = -1.0
    for i in range(num_rows):
        if row_total_vol[i] > max_row_vol:
            max_row_vol = row_total_vol[i]
            poc_idx = i

    poc_price = (row_lows[poc_idx] + row_highs[poc_idx]) / 2.0
    poc_volume = row_total_vol[poc_idx]

    # 2. Calcular Área de Valor (VAH y VAL) acumulando el 70% del volumen desde el POC
    va_indices = {poc_idx}
    va_volume = poc_volume
    target_va_vol = calculated_total_volume * value_area_pct

    up_ptr = poc_idx + 1
    down_ptr = poc_idx - 1

    while va_volume < target_va_vol and (up_ptr < num_rows or down_ptr >= 0):
        vol_up = row_total_vol[up_ptr] if up_ptr < num_rows else -1.0
        vol_down = row_total_vol[down_ptr] if down_ptr >= 0 else -1.0

        if vol_up >= vol_down and vol_up >= 0.0:
            va_volume += vol_up
            va_indices.add(up_ptr)
            up_ptr += 1
        elif vol_down > vol_up and vol_down >= 0.0:
            va_volume += vol_down
            va_indices.add(down_ptr)
            down_ptr -= 1
        else:
            break

    vah_price = max(row_highs[i] for i in va_indices)
    val_price = min(row_lows[i] for i in va_indices)

    # Construir lista de filas en orden descendente de precio (más alto a más bajo, para visualización TV)
    rows_output = []
    for i in reversed(range(num_rows)):
        r_mid = (row_lows[i] + row_highs[i]) / 2.0
        r_tot = round(row_total_vol[i], 4)
        b_vol = round(row_buy_vol[i], 4)
        s_vol = round(max(0.0, r_tot - b_vol), 4)
        vol_pct = (r_tot / calculated_total_volume * 100.0) if calculated_total_volume > 0 else 0.0

        rows_output.append({
            "price": round(r_mid, 8),
            "price_low": round(row_lows[i], 8),
            "price_high": round(row_highs[i], 8),
            "total_volume": r_tot,
            # buy/sell = split por DIRECCION DE VELA (c >= o → buy), no por
            # agresor del tape ejecutado. direction_known lo declara explicito.
            "buy_volume": b_vol,
            "sell_volume": s_vol,
            "direction_known": True,
            "is_poc": i == poc_idx,
            "in_value_area": i in va_indices,
            "volume_percent": round(vol_pct, 2),
        })

    return {
        "num_rows": num_rows,
        "poc": round(poc_price, 8),
        "poc_volume": round(poc_volume, 4),
        "vah": round(vah_price, 8),
        "val": round(val_price, 8),
        "total_volume": round(calculated_total_volume, 4),
        "value_area_volume": round(va_volume, 4),
        "value_area_percent": int(round(value_area_pct * 100)),
        "rows": rows_output,
    }
