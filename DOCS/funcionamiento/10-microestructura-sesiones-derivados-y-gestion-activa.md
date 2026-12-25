# Capa 10: Microestructura, Sesiones, Derivados, Costos Reales y Gestión Activa

Esta capa convierte el análisis de Woody en un flujo de operador completo: estructura mecánica, absorción del tape, anti-FOMO cuantitativo, sesiones bursátiles DST-correctas, derivados en vivo (OI/funding/liquidaciones estimadas), R:R neto de costos reales y gestión activa del trade (break-even, parciales, trailing, TP2). Todo con la misma regla de honestidad del sistema: **dato ausente = N/A declarado, nunca inventado**.

---

## 1. Indicadores microestructurales nuevos

| Módulo | Qué calcula | Convención documentada |
| :--- | :--- | :--- |
| [`services/indicators/volatility.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/indicators/volatility.py) | ATR(14) de Wilder | RMA clásica; historia insuficiente → `None` (no cero) |
| [`services/indicators/market_structure.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/indicators/market_structure.py) | Estructura mecánica + anti-FOMO | Swings 2L/2R (misma convención que liquidity swings); etiquetas HH/HL/LH/LL; BOS = quiebre a favor de tendencia; CHoCH = quiebre en contra; tras un quiebre el nivel se descarta como referencia (sin eventos duplicados) |
| [`services/indicators/absorption.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/indicators/absorption.py) | Absorción + CVD | Absorción = agresión anómala (delta z ≥ 2) SIN progreso de precio (≤ 0.30 ATR) y cierre en contra. Tape REAL agrupado por vela para crypto; PROXY direccional etiquetado para stocks. Velas con < 5 trades no puntúan |
| [`services/indicators/liquidation_map.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/indicators/liquidation_map.py) | Mapa ESTIMADO de liquidaciones | `liq_long ≈ entry×(1−1/L+MMR)`, `liq_short ≈ entry×(1+1/L−MMR)`, MMR 0.5%, L∈{10,25,50,100}; clusters fundidos a <0.25% y recortados a ≤15% del precio. **Siempre** etiquetado `confidence: low` + disclaimer |

El `chase analysis` (anti-FOMO) mide desde el último BOS/CHoCH: velas transcurridas, extensión en ATR vs umbral (1.5×) y si hubo retesteo de mecha al nivel. `chaseRisk=TRUE` ⇒ doctrina de ESPERAR con gatillo de pullback.

## 2. Sesiones y ventanas de liquidez (DST-correcto)

[`services/sessions/session_engine.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/sessions/session_engine.py) clasifica en tiempo real:

- **Sesiones** (horario local real de cada plaza, conversión UTC vía `zoneinfo` → el DST se aplica solo): Sídney/ASX 10:00–16:00, Tokio/TSE 09:00–15:00, Londres/LSE 08:00–16:30, NY/NYSE 09:30–16:00.
- **Killzones**: aperturas/cierres (2h) de cada plaza + **solapamiento Londres-NY calculado dinámicamente** (cambia con el DST de cada plaza, no hardcodeado).
- **Niveles de sesión**: high/low de la ventana MÁS RECIENTE de cada sesión (en curso o la última completada) → Asia High/Low, Londres High/Low, NY High/Low, Sídney High/Low.
- **PDH/PDL**: explícitos en el payload (`pdh`/`pdl`, del día UTC previo que ya usaban los pivotes).
- **Festivos**: el motor NO conoce calendarios — lo declara y el system prompt instruye al agente a verificar con `web_search` cuando la tesis dependa de la sesión.

## 3. Derivados en vivo (perps)

`fetch_perp_derivatives()` ([`kraken_futures.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/data_fetchers/kraken_futures.py)) expone con caché de 30 s lo que el ticker YA reportaba y antes se descartaba: **Open Interest, Funding Rate (decimal crudo), Mark e Index** (+ basis en el prompt). Honestidad de unidades: el endpoint no informa el intervalo de funding → se prohíbe anualizar la tasa. El prompt eliminó el funding hardcodeado ("~0.0016%/hr") y ahora cita solo el valor live con su nota.

## 4. Régimen cuantitativo + pesos MTF adaptativos + jerarquía de 3 capas

[`services/chat/regime.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/chat/regime.py) clasifica el mercado de forma determinista (COMPRESSION → HIGH_VOLATILITY → TREND_UP/DOWN → RANGE → NEUTRAL) sobre los snapshots ya fetchados (ADX/+DI/−DI/squeeze/BB width/EMA50/precio) y el orquestador aplica **pesos por régimen** (tendencia → macro-dominante 1d 0.30; rango → táctico 15m 0.25; compresión → balanceado; alta volatilidad → rápido-reactivo).

El scoring por timeframe en [`mtf_orchestrator.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/chat/mtf_orchestrator.py) ahora es una **jerarquía de 3 capas** (−20..+20):

1. **T1 Estructura y liquidez HTF (±8)**: precio vs EMA50, EMA50 vs EMA200.
2. **T2 Order Flow + absorción (±5)**: delta % del tape (umbral `min_abs_delta_pct` y peso del usuario) + estado de absorción. Si el usuario apagó `order_flow`, T2 = 0.
3. **T3 Indicadores como confirmación (±7)**: RSI ±1.5, MACD ±2.5, ADX/DMI ±2, votación ±1.

**Veto por contradicción**: T1 y T2 opuestos con |componente| ≥ 2.5 → score ×0.6 + `contradiction: true`.

## 5. Costos reales y R:R neto

[`services/trading_costs.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/trading_costs.py): fees por proveedor (**estimaciones del tier público base, `verify: True`, override por env `SYNAPSE_FEES_<PROVIDER>_{TAKER,MAKER}_PCT` o por parámetro**), slippage (default 5 bps/pierna, env `SYNAPSE_SLIPPAGE_BPS`) y funding solo en perps con tasa + tenencia esperadas (`expected_hold_hours`; sin ellas el funding NO se estima y se declara). Fórmula documentada: `net_rr = (reward% − costo%)/(risk% + costo%)`.

## 6. Gestión activa de setups (opt-in)

Columnas nuevas en `trading_setups`: `take_profit_2`, `management_rules`, `management_state`. El Sentinel ([`setup_engine.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/setups/setup_engine.py)) evalúa contra snapshots vivos:

1. **Parcial en TP1** (`partial_enabled`, `partial_pct`%): bankea R parcial; el resto corre hacia TP2/SL.
2. **Break-Even** (`be_enabled`, `be_trigger_r`): stop efectivo → entrada al alcanzar el trigger.
3. **Trailing ATR** (`trailing_atr_mult`): solo con beneficio abierto, ratchet a k×ATR(14) del payload vivo (`atr14`), nunca en contra.
4. **Salidas**: stop efectivo primero (conservador) → `WIN_T1` si la R total ponderada (bankeada + resto) es positiva, si no `STOPPED_OUT`; TP2 → `WIN_T2`.

Sin `management_rules` el comportamiento es **100% legacy** (todo-o-nada). El precio de salida registrado es el snapshot observado (convención legacy honesta); el nivel efectivo queda en el post-mortem. Además, `calculate_setup_metrics` ahora devuelve **sizing exacto** (`position_size_units = riesgo_$ / |entrada−stop|`, `position_notional`) cuando hay `risk_amount`.

## 7. Perfil adaptativo

El system prompt incluye el **ADAPTIVE SETUP PROFILE PROTOCOL**: el perfil del usuario es baseline, y el agente PUEDE desviarse de umbrales/alineaciones cuando la evidencia mecánica contradice la premisa del perfil — con 4 obligaciones (declaración explícita, justificación de tiers 1-2, registro en `notes`, desviación mínima). Piso innegociable: `max_risk_percent`, coherencia matemática SL/TP, stop estructural y prohibición de inventar datos.

## 8. Claves de condición nuevas (setups)

`condition_evaluator` + schema del tool aceptan: `atr14`, `pdh`, `pdl`, `market_structure_trend`, `absorption_state`, `chase_risk`, `cvd_divergence`, `open_interest`, `funding_rate` (además del fallback por dot-path que ya existía).

## 9. Tests

`tests/test_microstructure_indicators.py`, `tests/test_sessions.py`, `tests/test_liquidation_map.py`, `tests/test_trading_costs.py`, `tests/test_regime_and_tiers.py`, `tests/test_payload_microstructure.py`, `tests/test_setup_management.py`, `tests/test_prompt_microstructure.py` — matemáticas verificadas a mano (ATR Wilder, R:R neto, clusters de liquidación, DST invierno/verano, absorción end-to-end con tape sintético).
