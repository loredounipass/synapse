"""Catálogo canónico (SSOT) de parámetros configurables para Trading Setups.

Define las reglas globales de riesgo/confluencia y los 19 indicadores reales
de Synapse con sus controles UI (toggle, sliders/barritas, números, selects),
límites de validación, valores por defecto y claves reales del feed Redis.
"""

from copy import deepcopy
from typing import Any, Dict, List, Tuple

SCHEMA_VERSION = 1
DEFAULT_PRESET_NAME = "Estándar Institucional"

GLOBAL_RULES_SCHEMA: List[Dict[str, Any]] = [
    {
        "key": "min_rr_ratio",
        # La etiqueta decía "Riesgo/Beneficio" pero el valor es Reward:Risk
        # (default 2.0 con unidad ":1" = ganar 2 por cada 1 arriesgado), como
        # dice su propia description. El orden estaba invertido.
        "label": "Ratio Beneficio/Riesgo Mínimo (R:R)",
        "description": "Relación mínima Reward/Risk exigida para validar un setup.",
        "control": "slider_number",
        "type": "float",
        "min": 1.0,
        "max": 10.0,
        "step": 0.1,
        "unit": ":1",
        "default": 2.0,
    },
    {
        "key": "min_confluence_score",
        "label": "Confluencia MTF Mínima (|Score|)",
        # El umbral es 0..100 y se compara contra el VALOR ABSOLUTO del score;
        # el score MTF real va de -100 a +100. La descripción vieja sugería que
        # el umbral mismo vivía en -100..+100.
        "description": "Umbral mínimo de |Score| para recomendar entrada (el score MTF real va de -100 a +100).",
        "control": "slider_number",
        "type": "int",
        "min": 0,
        "max": 100,
        "step": 5,
        "unit": "/100",
        "default": 65,
    },
    {
        "key": "max_risk_percent",
        "label": "Riesgo Máximo por Trade (%)",
        "description": "Porcentaje máximo de capital a arriesgar en cada setup.",
        "control": "slider_number",
        "type": "float",
        "min": 0.25,
        "max": 10.0,
        "step": 0.25,
        "unit": "%",
        "default": 1.0,
    },
    {
        "key": "min_active_confirmations",
        "label": "Confirmaciones Activas Mínimas",
        "description": "Cantidad mínima de indicadores activos alineados antes de activar.",
        "control": "slider_number",
        "type": "int",
        "min": 1,
        "max": 19,
        "step": 1,
        "unit": " ind.",
        "default": 3,
    },
    {
        "key": "require_mtf_alignment",
        "label": "Exigir Alineación Macro/Táctica (MTF)",
        "description": "Evita setups si 1D/4H contradicen fuertemente el marco táctico.",
        "control": "toggle",
        "type": "bool",
        "default": True,
    },
    {
        "key": "allow_counter_trend",
        "label": "Permitir Setups Contra-Tendencia",
        "description": "Autoriza al agente a formular reversiones frente a la tendencia macro.",
        "control": "toggle",
        "type": "bool",
        "default": False,
    },
    {
        "key": "enforce_strict_validation",
        "label": "Validación Estricta en Creación (MCP)",
        "description": "Si está activo, rechaza crear setups por debajo del R:R mínimo o con indicadores apagados.",
        "control": "toggle",
        "type": "bool",
        "default": False,
    },
]

INDICATORS_CATALOG: List[Dict[str, Any]] = [
    {
        "id": "rsi",
        "name": "RSI (14)",
        "category": "Osciladores",
        "description": "Índice de Fuerza Relativa para sobrecompra/sobreventa y momentum.",
        "feed_keys": ["rsi"],
        "default_enabled": True,
        "fields": [
            {"key": "oversold", "label": "Sobreventa (LONG <=)", "control": "slider_number", "type": "int", "min": 10, "max": 45, "step": 1, "default": 30},
            {"key": "overbought", "label": "Sobrecompra (SHORT >=)", "control": "slider_number", "type": "int", "min": 55, "max": 90, "step": 1, "default": 70},
            {"key": "weight", "label": "Peso en Confluencia", "control": "slider_number", "type": "float", "min": 0.5, "max": 3.0, "step": 0.1, "default": 1.0},
        ],
    },
    {
        "id": "stoch",
        "name": "Stochastic Oscillator (%K/%D)",
        "category": "Osciladores",
        "description": "Oscilador estocástico clásico de 14, 3, 3 periodos.",
        "feed_keys": ["stoch_k", "stoch_d"],
        "default_enabled": True,
        "fields": [
            {"key": "oversold", "label": "Umbral Bajo %K", "control": "slider_number", "type": "int", "min": 5, "max": 35, "step": 1, "default": 20},
            {"key": "overbought", "label": "Umbral Alto %K", "control": "slider_number", "type": "int", "min": 65, "max": 95, "step": 1, "default": 80},
            {"key": "require_cross", "label": "Exigir cruce %K / %D", "control": "toggle", "type": "bool", "default": True},
            {"key": "weight", "label": "Peso en Confluencia", "control": "slider_number", "type": "float", "min": 0.5, "max": 3.0, "step": 0.1, "default": 1.0},
        ],
    },
    {
        "id": "stoch_rsi",
        # Notación completa (14,14,3,3): RSI(14) -> Estocástico(14) con
        # K=SMA(3) y D=SMA(3). Consistente con el dashboard y el prompt.
        "name": "Stochastic RSI (14, 14, 3, 3)",
        "category": "Osciladores",
        "description": "RSI(14) estocasticizado: %K = SMA(3) del estocástico crudo del RSI, %D = SMA(3) del %K.",
        "feed_keys": ["rsi_stoch", "rsi_stoch_d"],
        "default_enabled": False,
        "fields": [
            {"key": "oversold", "label": "Umbral Bajo", "control": "slider_number", "type": "int", "min": 5, "max": 35, "step": 1, "default": 20},
            {"key": "overbought", "label": "Umbral Alto", "control": "slider_number", "type": "int", "min": 65, "max": 95, "step": 1, "default": 80},
            {"key": "weight", "label": "Peso en Confluencia", "control": "slider_number", "type": "float", "min": 0.5, "max": 3.0, "step": 0.1, "default": 0.8},
        ],
    },
    {
        "id": "macd",
        "name": "MACD (12, 26, 9)",
        "category": "Momentum",
        "description": "Convergencia/divergencia de medias e histograma de aceleración.",
        "feed_keys": ["macd_hist", "macd_line", "macd_signal"],
        "default_enabled": True,
        "fields": [
            {
                "key": "mode",
                "label": "Condición de Activación",
                "control": "select",
                "type": "str",
                "options": [
                    {"value": "both", "label": "Histograma + Cruce Línea/Señal"},
                    {"value": "histogram_sign", "label": "Solo Signo de Histograma"},
                    {"value": "signal_cross", "label": "Solo Cruce MACD / Señal"},
                ],
                "default": "both",
            },
            {"key": "weight", "label": "Peso en Confluencia", "control": "slider_number", "type": "float", "min": 0.5, "max": 3.0, "step": 0.1, "default": 1.2},
        ],
    },
    {
        "id": "cci",
        "name": "CCI (20)",
        "category": "Osciladores",
        "description": "Commodity Channel Index para detectar extremos cíclicos.",
        "feed_keys": ["cci"],
        "default_enabled": False,
        "fields": [
            {"key": "oversold", "label": "Sobreventa (LONG <=)", "control": "slider_number", "type": "int", "min": -250, "max": -50, "step": 10, "default": -100},
            {"key": "overbought", "label": "Sobrecompra (SHORT >=)", "control": "slider_number", "type": "int", "min": 50, "max": 250, "step": 10, "default": 100},
            {"key": "weight", "label": "Peso en Confluencia", "control": "slider_number", "type": "float", "min": 0.5, "max": 3.0, "step": 0.1, "default": 0.8},
        ],
    },
    {
        "id": "mfi",
        "name": "MFI (14) Money Flow",
        "category": "Osciladores",
        "description": "Flujo de dinero ponderado por volumen.",
        "feed_keys": ["mfi"],
        "default_enabled": False,
        "fields": [
            {"key": "oversold", "label": "Sobreventa (<=)", "control": "slider_number", "type": "int", "min": 10, "max": 40, "step": 1, "default": 20},
            {"key": "overbought", "label": "Sobrecompra (>=)", "control": "slider_number", "type": "int", "min": 60, "max": 90, "step": 1, "default": 80},
            {"key": "weight", "label": "Peso en Confluencia", "control": "slider_number", "type": "float", "min": 0.5, "max": 3.0, "step": 0.1, "default": 0.8},
        ],
    },
    {
        "id": "adx",
        "name": "ADX (14) Fuerza Tendencial",
        "category": "Tendencia",
        "description": "Mide si hay tendencia consolidada o rango lateral (chop).",
        "feed_keys": ["adx"],
        "default_enabled": True,
        "fields": [
            {"key": "min_adx", "label": "ADX Mínimo Requerido", "control": "slider_number", "type": "float", "min": 10.0, "max": 45.0, "step": 0.5, "default": 20.0},
            {"key": "block_below_min", "label": "Recomendar ESPERAR si ADX < mínimo", "control": "toggle", "type": "bool", "default": True},
            {"key": "weight", "label": "Peso en Confluencia", "control": "slider_number", "type": "float", "min": 0.5, "max": 3.0, "step": 0.1, "default": 1.5},
        ],
    },
    {
        "id": "dmi",
        "name": "Movimiento Direccional (+DI / -DI)",
        "category": "Tendencia",
        "description": "Dominancia entre fuerza compradora (+DI) y vendedora (-DI).",
        "feed_keys": ["plus_di", "minus_di"],
        "default_enabled": True,
        "fields": [
            {"key": "min_di_spread", "label": "Diferencia mínima |+DI - -DI|", "control": "slider_number", "type": "float", "min": 0.0, "max": 25.0, "step": 0.5, "default": 3.0},
            {"key": "require_direction_alignment", "label": "Exigir +DI/-DI a favor", "control": "toggle", "type": "bool", "default": True},
            {"key": "weight", "label": "Peso en Confluencia", "control": "slider_number", "type": "float", "min": 0.5, "max": 3.0, "step": 0.1, "default": 1.0},
        ],
    },
    {
        "id": "squeeze_momentum",
        "name": "Squeeze Momentum (20, 2, 1.5)",
        "category": "Volatilidad",
        # El backend implementa la variante LazyBear (SMA(close) + SMA(True
        # Range)), NO el TTM oficial de TradingView (EMA + ATR Wilder).
        "description": "Compresión Bollinger(20,2) dentro/fuera de Keltner(20,1.5) y momentum LazyBear (regresión lineal).",
        "feed_keys": ["squeeze_state", "squeeze_momentum"],
        "default_enabled": True,
        "fields": [
            {
                "key": "required_state",
                "label": "Estado Squeeze Requerido",
                "control": "select",
                "type": "str",
                "options": [
                    {"value": "any", "label": "Cualquiera (Contextual)"},
                    {"value": "on", "label": "Squeeze ON (Compresión Activa)"},
                    {"value": "off", "label": "Squeeze OFF (Expansión / Release)"},
                    # El backend emite un tercer estado real ('no' = bandas
                    # parcialmente solapadas); el select debía ofrecerlo.
                    {"value": "no", "label": "Squeeze Parcial (Bandas Solapadas)"},
                ],
                "default": "any",
            },
            {"key": "align_momentum_sign", "label": "Alinear signo del histograma", "control": "toggle", "type": "bool", "default": True},
            {"key": "weight", "label": "Peso en Confluencia", "control": "slider_number", "type": "float", "min": 0.5, "max": 3.0, "step": 0.1, "default": 1.2},
        ],
    },
    {
        "id": "bollinger",
        "name": "Bandas de Bollinger (20, 2σ)",
        "category": "Volatilidad",
        "description": "Envolvente de volatilidad y ubicación porcentual %B del precio.",
        "feed_keys": ["bb_upper", "bb_middle", "bb_lower"],
        "default_enabled": True,
        "fields": [
            {"key": "percent_b_min", "label": "%B Mínimo Zona Baja (%)", "control": "slider_number", "type": "int", "min": 0, "max": 45, "step": 1, "default": 15},
            {"key": "percent_b_max", "label": "%B Máximo Zona Alta (%)", "control": "slider_number", "type": "int", "min": 55, "max": 100, "step": 1, "default": 85},
            {
                "key": "mode",
                "label": "Estrategia en Bandas",
                "control": "select",
                "type": "str",
                "options": [
                    {"value": "band_bounce", "label": "Rebote en Banda Extremos"},
                    {"value": "middle_trend", "label": "Tendencia respecto a Media (SMA20)"},
                    {"value": "breakout", "label": "Ruptura de Bandas"},
                ],
                "default": "band_bounce",
            },
            {"key": "weight", "label": "Peso en Confluencia", "control": "slider_number", "type": "float", "min": 0.5, "max": 3.0, "step": 0.1, "default": 1.0},
        ],
    },
    {
        "id": "moving_averages",
        "name": "Medias Móviles (EMA 50/100/200)",
        "category": "Tendencia",
        "description": "Alineación estructural con medias exponenciales clave.",
        "feed_keys": ["ema50", "ema100", "ema200"],
        "default_enabled": True,
        "fields": [
            {
                "key": "alignment_rule",
                "label": "Regla de Alineación",
                "control": "select",
                "type": "str",
                "options": [
                    {"value": "price_vs_ema50", "label": "Precio vs EMA 50"},
                    {"value": "golden_death_cross", "label": "EMA 50 vs EMA 200 (Tendencia Macro)"},
                    {"value": "full_stack", "label": "Stack Completo (50 > 100 > 200)"},
                ],
                "default": "price_vs_ema50",
            },
            {"key": "max_distance_pct", "label": "Distancia máx. aceptable a EMA (%)", "control": "slider_number", "type": "float", "min": 0.2, "max": 10.0, "step": 0.2, "default": 2.5},
            {"key": "weight", "label": "Peso en Confluencia", "control": "slider_number", "type": "float", "min": 0.5, "max": 3.0, "step": 0.1, "default": 1.5},
        ],
    },
    {
        "id": "volume_candle",
        "name": "Volumen por Vela & 24H",
        "category": "Volumen y Liquidez",
        "description": "Validación de participación real de volumen en la vela actual.",
        "feed_keys": ["volCandle", "volCandleBase", "volumen"],
        "default_enabled": True,
        "fields": [
            # En crypto el notional va en USDT; en acciones el quote es USD.
            {"key": "min_candle_volume_usdt", "label": "Volumen Mínimo Vela (USDT/USD)", "control": "slider_number", "type": "int", "min": 0, "max": 10000000, "step": 50000, "default": 0},
            {"key": "volume_multiplier", "label": "Multiplicador vs Promedio (x)", "control": "slider_number", "type": "float", "min": 1.0, "max": 4.0, "step": 0.1, "default": 1.2},
            {"key": "weight", "label": "Peso en Confluencia", "control": "slider_number", "type": "float", "min": 0.5, "max": 3.0, "step": 0.1, "default": 1.0},
        ],
    },
    {
        "id": "liquidity_book",
        "name": "Liquidity Bubble Map (Libro L2)",
        "category": "Volumen y Liquidez",
        # En acciones Yahoo no expone depth público: el mapa cae a proxy de
        # volumen de velas. La etiqueta debe declararlo.
        "description": "Dominancia de bids/asks descansando en el order book (crypto). En acciones no hay L2 público: usa proxy de volumen de velas.",
        "feed_keys": ["buyer_percent", "bid_volume", "ask_volume", "spread"],
        "default_enabled": True,
        "fields": [
            {"key": "min_dominance_pct", "label": "Dominancia Mínima Bid/Ask (%)", "control": "slider_number", "type": "int", "min": 50, "max": 80, "step": 1, "default": 55},
            {"key": "min_bid_ask_ratio", "label": "Ratio Mínimo Bid/Ask", "control": "slider_number", "type": "float", "min": 0.5, "max": 3.0, "step": 0.1, "default": 1.1},
            {"key": "weight", "label": "Peso en Confluencia", "control": "slider_number", "type": "float", "min": 0.5, "max": 3.0, "step": 0.1, "default": 1.0},
        ],
    },
    {
        "id": "order_flow",
        # El nombre viejo decía "Executed" y "(CVD)": el backend (order_flow.py)
        # explicita que el delta es de la MUESTRA y "no se etiqueta como CVD de
        # sesión", y en acciones no hay tape ejecutado (proxy de velas).
        "name": "Order Flow: Delta Agresor (Tape / Proxy)",
        "category": "Order Flow",
        "description": "Delta de volumen comprador − vendedor (agresores). Crypto: tape ejecutado real; acciones: proxy por dirección de vela. No es CVD de sesión.",
        "feed_keys": ["order_flow_delta", "order_flow_delta_percent", "order_flow_buy_volume", "order_flow_sell_volume"],
        "default_enabled": True,
        "fields": [
            {"key": "min_abs_delta_pct", "label": "Delta % Mínimo Absoluto (%)", "control": "slider_number", "type": "int", "min": 0, "max": 50, "step": 1, "default": 5},
            {"key": "require_directional_delta", "label": "Exigir delta a favor de dirección", "control": "toggle", "type": "bool", "default": True},
            {"key": "weight", "label": "Peso en Confluencia", "control": "slider_number", "type": "float", "min": 0.5, "max": 3.0, "step": 0.1, "default": 1.5},
        ],
    },
    {
        "id": "order_blocks",
        "name": "Smart Money: Order Blocks",
        "category": "Smart Money",
        # Honestidad del backend: detecta configuración OHLC de desplazamiento,
        # NO afirma la existencia de órdenes institucionales.
        "description": "Zonas candidatas de price action detectadas por desplazamiento ≥1.2× ATR con cuerpo ≥55%. No afirman órdenes institucionales reales.",
        "feed_keys": ["nearest_order_block_top", "nearest_order_block_bottom"],
        "default_enabled": True,
        "fields": [
            {"key": "max_proximity_pct", "label": "Proximidad máxima al OB (%)", "control": "slider_number", "type": "float", "min": 0.1, "max": 5.0, "step": 0.1, "default": 1.0},
            {"key": "min_impulse_atr", "label": "Desplazamiento mínimo (x ATR)", "control": "slider_number", "type": "float", "min": 0.5, "max": 3.0, "step": 0.1, "default": 1.2},
            {"key": "weight", "label": "Peso en Confluencia", "control": "slider_number", "type": "float", "min": 0.5, "max": 3.0, "step": 0.1, "default": 1.3},
        ],
    },
    {
        "id": "fair_value_gaps",
        "name": "Smart Money: Fair Value Gaps (FVG)",
        "category": "Smart Money",
        "description": "Desbalances de 3 velas para zonas de mitigación y entrada.",
        "feed_keys": ["fvg_top", "fvg_bottom"],
        "default_enabled": True,
        "fields": [
            {"key": "max_fill_pct", "label": "Llenado máximo permitido (%)", "control": "slider_number", "type": "int", "min": 0, "max": 90, "step": 5, "default": 50},
            {"key": "prefer_midpoint_entry", "label": "Priorizar entrada en 50% Midpoint", "control": "toggle", "type": "bool", "default": True},
            {"key": "weight", "label": "Peso en Confluencia", "control": "slider_number", "type": "float", "min": 0.5, "max": 3.0, "step": 0.1, "default": 1.0},
        ],
    },
    {
        "id": "liquidity_swings",
        "name": "Smart Money: Liquidity Swings (2L/2R)",
        "category": "Smart Money",
        "description": "Máximos/mínimos estructurales y barridos de stops (sweeps).",
        "feed_keys": ["swing_high", "swing_low"],
        "default_enabled": True,
        "fields": [
            {
                "key": "required_event",
                "label": "Evento Estructural Preferido",
                "control": "select",
                "type": "str",
                "options": [
                    {"value": "any", "label": "Activo / Barrido / Ruptura"},
                    {"value": "swept", "label": "Solo Sweep (Toma de Liquidez)"},
                    {"value": "broken", "label": "Solo Ruptura Estructural (BOS)"},
                ],
                "default": "any",
            },
            {"key": "sl_buffer_pct", "label": "Margen SL detrás de Swing (%)", "control": "slider_number", "type": "float", "min": 0.1, "max": 2.0, "step": 0.05, "default": 0.25},
            {"key": "weight", "label": "Peso en Confluencia", "control": "slider_number", "type": "float", "min": 0.5, "max": 3.0, "step": 0.1, "default": 1.2},
        ],
    },
    {
        "id": "vpvr",
        "name": "VPVR (POC / VAH / VAL)",
        "category": "Estructura y Niveles",
        "description": "Perfil de volumen visible para zonas de alto volumen y Value Area.",
        "feed_keys": ["vpvr.poc", "vpvr.vah", "vpvr.val"],
        "default_enabled": True,
        "fields": [
            {
                "key": "reference_level",
                "label": "Nivel de Referencia VPVR",
                "control": "select",
                "type": "str",
                "options": [
                    {"value": "poc", "label": "Point of Control (POC)"},
                    {"value": "vah_val", "label": "Extremos Value Area (VAH / VAL)"},
                    {"value": "value_area_70", "label": "Value Area 70% Completo"},
                ],
                "default": "poc",
            },
            # La distancia se mide contra el `reference_level` elegido arriba
            # (POC / VAH-VAL / Value Area), no siempre contra el POC.
            {"key": "max_distance_pct", "label": "Proximidad máxima al nivel de referencia (%)", "control": "slider_number", "type": "float", "min": 0.1, "max": 5.0, "step": 0.1, "default": 1.5},
            {"key": "weight", "label": "Peso en Confluencia", "control": "slider_number", "type": "float", "min": 0.5, "max": 3.0, "step": 0.1, "default": 1.2},
        ],
    },
    {
        "id": "pivot_points",
        "name": "Pivot Points (P, S1–S3, R1–R3)",
        "category": "Estructura y Niveles",
        "description": "Niveles pivote diarios para confluencia de S/R y targets.",
        "feed_keys": ["pivot", "s1", "s2", "s3", "r1", "r2", "r3", "soporte", "resistencia"],
        "default_enabled": True,
        "fields": [
            {
                "key": "confluence_tier",
                "label": "Niveles a Vigilar",
                "control": "select",
                "type": "str",
                "options": [
                    {"value": "any_pivot", "label": "Todos (P, S1-S3, R1-R3)"},
                    {"value": "pivot_p", "label": "Solo Pivote Central (P)"},
                    {"value": "s1_r1", "label": "Primer Rango (P, S1, R1)"},
                    {"value": "s2_r2", "label": "Extremos (S2/S3, R2/R3)"},
                ],
                "default": "any_pivot",
            },
            {"key": "use_for_targets", "label": "Usar Pivotes para Targets/Invalidación", "control": "toggle", "type": "bool", "default": True},
            {"key": "weight", "label": "Peso en Confluencia", "control": "slider_number", "type": "float", "min": 0.5, "max": 3.0, "step": 0.1, "default": 1.0},
        ],
    },
]

INDICATORS_BY_ID: Dict[str, Dict[str, Any]] = {item["id"]: item for item in INDICATORS_CATALOG}

# Indicadores "esenciales" (botón "Solo esenciales" del diálogo de parámetros).
# Vive en el SSOT del catálogo: el frontend lee el flag `essential` inyectado en
# get_catalog_metadata() en vez de mantener su propia lista hardcodeada que
# podía desincronizarse del backend.
ESSENTIAL_INDICATOR_IDS: frozenset = frozenset({
    "rsi",
    "macd",
    "adx",
    "moving_averages",
    "order_flow",
    "order_blocks",
    "liquidity_swings",
    "vpvr",
})

FEED_KEY_TO_INDICATOR_ID: Dict[str, str] = {}
for _ind in INDICATORS_CATALOG:
    for _fk in _ind["feed_keys"]:
        FEED_KEY_TO_INDICATOR_ID[_fk.lower()] = _ind["id"]


def get_default_global_rules() -> Dict[str, Any]:
    return {field["key"]: field["default"] for field in GLOBAL_RULES_SCHEMA}


def get_default_indicators_config() -> Dict[str, Dict[str, Any]]:
    config: Dict[str, Dict[str, Any]] = {}
    for ind in INDICATORS_CATALOG:
        entry: Dict[str, Any] = {"enabled": bool(ind.get("default_enabled", True))}
        for field in ind["fields"]:
            entry[field["key"]] = field["default"]
        config[ind["id"]] = entry
    return config


def get_default_setup_parameters() -> Dict[str, Any]:
    return {
        "preset_name": DEFAULT_PRESET_NAME,
        "schema_version": SCHEMA_VERSION,
        "global_rules": get_default_global_rules(),
        "indicators_config": get_default_indicators_config(),
    }


def _coerce_field_value(spec: Dict[str, Any], raw_val: Any) -> Any:
    if raw_val is None:
        return spec["default"]
    ftype = spec.get("type", "float")
    if ftype == "bool":
        if isinstance(raw_val, bool):
            return raw_val
        if isinstance(raw_val, str):
            low = raw_val.strip().lower()
            if low in ("true", "1", "yes", "on", "si", "sí"):
                return True
            if low in ("false", "0", "no", "off"):
                return False
        return bool(raw_val)
    if ftype == "int":
        try:
            val = int(round(float(raw_val)))
        except (TypeError, ValueError):
            return spec["default"]
        return max(int(spec["min"]), min(int(spec["max"]), val))
    if ftype == "float":
        try:
            val = float(raw_val)
        except (TypeError, ValueError):
            return spec["default"]
        clamped = max(float(spec["min"]), min(float(spec["max"]), val))
        return round(clamped, 4)
    if ftype == "str":
        val = str(raw_val).strip()
        allowed = {opt["value"] for opt in spec.get("options", [])}
        if allowed and val not in allowed:
            return spec["default"]
        return val
    return spec["default"]


def validate_and_normalize_parameters(
    raw_payload: Dict[str, Any] | None,
    base_payload: Dict[str, Any] | None = None,
) -> Tuple[str, Dict[str, Any], Dict[str, Dict[str, Any]]]:
    """Fusiona y valida parámetros entrantes contra el catálogo SSOT.

    Retorna `(preset_name, global_rules, indicators_config)` completamente tipados
    y acotados dentro de los rangos válidos.
    """
    defaults = get_default_setup_parameters()
    base = deepcopy(base_payload) if isinstance(base_payload, dict) else defaults
    incoming = raw_payload if isinstance(raw_payload, dict) else {}

    raw_preset = incoming.get("preset_name", base.get("preset_name", DEFAULT_PRESET_NAME))
    preset_name = str(raw_preset or DEFAULT_PRESET_NAME).strip()[:80] or DEFAULT_PRESET_NAME

    base_global = base.get("global_rules") if isinstance(base.get("global_rules"), dict) else {}
    in_global = incoming.get("global_rules") if isinstance(incoming.get("global_rules"), dict) else {}
    merged_global: Dict[str, Any] = {}
    for spec in GLOBAL_RULES_SCHEMA:
        key = spec["key"]
        raw_val = in_global[key] if key in in_global else base_global.get(key, spec["default"])
        merged_global[key] = _coerce_field_value(spec, raw_val)

    base_inds = base.get("indicators_config") if isinstance(base.get("indicators_config"), dict) else {}
    in_inds = incoming.get("indicators_config") if isinstance(incoming.get("indicators_config"), dict) else {}
    merged_inds: Dict[str, Dict[str, Any]] = {}

    for ind in INDICATORS_CATALOG:
        ind_id = ind["id"]
        b_ind = base_inds.get(ind_id) if isinstance(base_inds.get(ind_id), dict) else {}
        i_ind = in_inds.get(ind_id) if isinstance(in_inds.get(ind_id), dict) else {}

        raw_enabled = i_ind["enabled"] if "enabled" in i_ind else b_ind.get("enabled", ind.get("default_enabled", True))
        ind_entry: Dict[str, Any] = {
            "enabled": _coerce_field_value({"type": "bool", "default": ind.get("default_enabled", True)}, raw_enabled)
        }
        for fspec in ind["fields"]:
            fkey = fspec["key"]
            raw_fval = i_ind[fkey] if fkey in i_ind else b_ind.get(fkey, fspec["default"])
            ind_entry[fkey] = _coerce_field_value(fspec, raw_fval)
        merged_inds[ind_id] = ind_entry

    return preset_name, merged_global, merged_inds


def get_catalog_metadata() -> Dict[str, Any]:
    """Devuelve el esquema completo del catálogo para construir la UI dinámicamente."""
    indicators = deepcopy(INDICATORS_CATALOG)
    for item in indicators:
        # Flag SSOT para el botón "Solo esenciales" del frontend.
        item["essential"] = item["id"] in ESSENTIAL_INDICATOR_IDS
    return {
        "schema_version": SCHEMA_VERSION,
        "total_indicators": len(INDICATORS_CATALOG),
        "global_rules_schema": deepcopy(GLOBAL_RULES_SCHEMA),
        "indicators_catalog": indicators,
    }
