# Motor Cuantitativo e Indicadores Técnicos

## 1. Arquitectura del Motor Cuantitativo

El motor de análisis cuantitativo de Synapse está ubicado en [`backend/services/indicators/`](file:///c:/Users/erick/Downloads/synapse/backend/services/indicators/) y ensamblado en [`backend/services/payload_builder/builder.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/payload_builder/builder.py).

Está diseñado bajo principios de **programación funcional pura**:
- Todas las funciones reciben arreglos nativos de Python (`float`, `int`) extraídos de las klines y devuelven arreglos numéricos o valores escalares.
- No mantienen estado mutable interno entre ejecuciones, eliminando condiciones de carrera en entornos multihilo.
- Manejan de manera estricta los valores nulos (`None`) en las fases iniciales de calentamiento (warm-up periods) de las medias móviles y osciladores.

---

## 2. Catálogo de Indicadores y Fórmulas Matemáticas

Synapse calcula y monitoriza concurrentemente **28 métricas e indicadores técnicos** en cada ciclo de análisis:

```
                                  PAYLOAD CUANTITATIVO
                                           │
         ┌──────────────────┬──────────────┴─────┬──────────────────┐
         ▼                  ▼                    ▼                  ▼
    [ TENDENCIA ]     [ OSCILADORES ]     [ VOLATILIDAD ]    [ SMART MONEY & LIQ ]
    - EMA 50, 100, 200 - RSI (14)          - Bollinger (20,2) - Order Blocks (OB)
    - SMA 20           - Stoch (%K, %D)    - Keltner Channels - Fair Value Gaps (FVG)
    - ADX / DMI        - Stoch RSI         - TTM Squeeze      - Liquidity Swings
    - Consenso Señal   - CCI (20), MFI     - Pivot Points     - VPVR & Order Flow
```

---

### 2.1. Medias Móviles Exponenciales (`moving_averages.py`)
Calcula las medias móviles de corto, mediano y largo plazo:
$$\text{EMA}_t = \text{Close}_t \times \alpha + \text{EMA}_{t-1} \times (1 - \alpha), \quad \text{donde } \alpha = \frac{2}{N + 1}$$
- **EMA 50**: Tendencia táctica inmediata.
- **EMA 100**: Nivel intermedio de soporte/resistencia dinámico.
- **EMA 200**: Frontera estructural institucional (Golden Cross / Death Cross).

---

### 2.2. Osciladores de Momentum (`oscillators.py`)

#### A. Relative Strength Index (RSI - 14 períodos)
Implementa el suavizado exponencial de Wilder (Wilder's Smoothing):
$$\text{RS} = \frac{\text{Promedio Móvil de Ganancias (14)}}{\text{Promedio Móvil de Pérdidas (14)}}, \quad \text{RSI} = 100 - \frac{100}{1 + \text{RS}}$$
- Rango $[0, 100]$. Umbrales estándar: Sobrecompra $> 70$, Sobreventa $< 30$.

#### B. Oscilador Estocástico (%K, %D)
$$\%K = \frac{\text{Close} - \text{Low}_{14}}{\text{High}_{14} - \text{Low}_{14}} \times 100, \quad \%D = \text{SMA}_3(\%K)$$

#### C. Stochastic RSI
Aplica la fórmula del oscilador estocástico directamente sobre la serie del RSI en lugar del precio, detectando micro-agotamientos de momentum mucho antes que el RSI tradicional:
$$\text{StochRSI} = \frac{\text{RSI} - \text{RSI Low}_{14}}{\text{RSI High}_{14} - \text{RSI Low}_{14}} \times 100$$

#### D. Moving Average Convergence Divergence (MACD 12, 26, 9)
$$\text{MACD Line} = \text{EMA}_{12}(\text{Close}) - \text{EMA}_{26}(\text{Close})$$
$$\text{Signal Line} = \text{EMA}_{9}(\text{MACD Line})$$
$$\text{Histogram} = \text{MACD Line} - \text{Signal Line}$$

#### E. Average Directional Index & DMI (ADX 14, +DI, -DI)
Mide la **fuerza de la tendencia** independientemente de su dirección:
- $+DM$ y $-DM$ calculados por el movimiento direccional entre máximos y mínimos.
- Suavizado mediante True Range ($TR$).
- $\text{ADX} \ge 25$: Tendencia fuerte y direccional (mercado en expansión tendencial).
- $\text{ADX} < 20$: Mercado lateral, sin fuerza, propicio para estrategias de reversión a la media.

#### F. Commodity Channel Index (CCI 20) y Money Flow Index (MFI 14)
- **CCI**: Mide la desviación estadística del precio típico respecto a su media simple de 20 períodos dividida por la desviación media absoluta.
- **MFI (Canónico)**: A diferencia de cálculos inexactos basados en volumen cotizado, Synapse computa el Money Flow multiplicando el precio típico por el **volumen en moneda base**, cuantificando la entrada y salida de capital real sin distorsión por la cotización del activo.

---

### 2.3. Bandas de Bollinger y TTM Squeeze (`squeeze_momentum.py`)

Identifica fases de acumulación y compresión de volatilidad antes de explosiones direccionales.

#### Detección del Squeeze
Compara las **Bandas de Bollinger** $(20, 2.0\sigma)$ con los **Canales de Keltner** $(20, 1.5 \times \text{ATR}_{14})$:
- **`SQUEEZE ON`**: Las Bandas de Bollinger entran completamente *dentro* de los Canales de Keltner. La volatilidad está comprimida; la energía del mercado se está acumulando.
- **`SQUEEZE OFF`**: Las Bandas de Bollinger se expanden y salen *fuera* de los Canales de Keltner. La compresión se ha liberado; el movimiento direccional se encuentra en desarrollo.

#### Momentum Delta del Squeeze
Calcula la regresión lineal del precio des-tendenciado:
- Histograma **positivo y creciente** (verde claro): Impulso alcista acelerándose.
- Histograma **positivo y decreciente** (verde oscuro): Agotamiento de compra / desaceleración.
- Histograma **negativo y decreciente** (rojo claro): Impulso bajista acelerándose.
- Histograma **negativo y creciente** (rojo oscuro): Agotamiento de venta / absorción.

---

### 2.4. Smart Money Concepts y Liquidez (`price_action_zones.py`)

Synapse automatiza la detección algorítmica de zonas institucionales sobre las velas:

1. **Order Blocks (OB Alcistas y Bajistas)**:
   - *Bullish Order Block*: Última vela bajista previa a un impulso fuerte que rompe la estructura del mercado al alza (BOS - Break of Structure).
   - *Bearish Order Block*: Última vela alcista previa a un impulso que quiebra la estructura a la baja.
   - Cada bloque almacena su rango de precios (`top`, `bottom`), si ha sido mitigado (`mitigated`), su volumen y el timestamp de origen.

2. **Fair Value Gaps (FVG - Desequilibrios de Liquidez)**:
   - Detecta ineficiencias de 3 velas donde la mecha de la vela 1 no solapa la mecha de la vela 3.
   - Almacena el umbral de mitigación y el 50% del gap (Consecutive Encroachment).

3. **Liquidity Swings (Swing Highs y Swing Lows)**:
   - Máximos y mínimos locales calculados mediante fractales de 5 velas (2 velas previas y 2 posteriores con cotizaciones inferiores/superiores). Representan las zonas de parada (Stop Loss) de la masa donde reside la liquidez institucional (Buy-side y Sell-side liquidity).

---

### 2.5. Perfil de Volumen por Rango Visible (VPVR - `vpvr.py`)

Calcula la distribución horizontal del volumen transaccionado en el marco visible de 500 velas:
- Divide el rango vertical $[Low_{min}, High_{max}]$ en 24 niveles o franjas de precio.
- Asigna el volumen ponderado de cada vela a su nivel correspondiente.
- **POC (Point of Control)**: Nivel exacto de precio donde se negoció el mayor volumen de todo el período (máxima aceptación institucional).
- **VAH (Value Area High)** y **VAL (Value Area Low)**: Franja que encierra el 70% del volumen negociado alrededor del POC.

---

### 2.6. Puntos Pivote Diarios (`pivot_points.py`)
A partir del día calendario anterior, calcula los niveles clásicos intradía:
$$P = \frac{High + Low + Close}{3}$$
$$R_1 = (2 \times P) - Low, \quad S_1 = (2 \times P) - High$$
$$R_2 = P + (High - Low), \quad S_2 = P - (High - Low)$$
$$R_3 = High + 2 \times (P - Low), \quad S_3 = Low - 2 \times (High - P)$$

---

### 2.7. Motor de Consenso de Señales (`signal_consensus.py`)

Para ofrecer un veredicto instantáneo en el dashboard (ej: `6 BUY | 4 HOLD | 2 SELL`), Synapse ejecuta un algoritmo de votación multi-indicador:

| Indicador | Voto de COMPRA (`BUY`) | Voto de VENTA (`SELL`) | Voto NEUTRAL (`HOLD`) |
| :--- | :--- | :--- | :--- |
| **RSI (14)** | $\text{RSI} < 30$ (Sobreventa) | $\text{RSI} > 70$ (Sobrecompra) | $30 \le \text{RSI} \le 70$ |
| **Estocástico (%K, %D)** | Ambos $< 20$ | Ambos $> 80$ | Entre 20 y 80 |
| **CCI (20)** | $\text{CCI} < -100$ | $\text{CCI} > 100$ | Entre -100 y 100 |
| **MFI (14)** | $\text{MFI} < 20$ | $\text{MFI} > 80$ | Entre 20 y 80 |
| **MACD** | $\text{MACD Line} > \text{Signal}$ | $\text{MACD Line} < \text{Signal}$ | Cruzando |
| **ADX + DMI** | $\text{ADX} \ge 20$ y $+DI > -DI$ | $\text{ADX} \ge 20$ y $-DI > +DI$ | $\text{ADX} < 20$ |
| **EMA 50, 100, 200** | $\text{Precio} > \text{EMA}$ | $\text{Precio} < \text{EMA}$ | - |
| **Estructura EMA** | $\text{EMA}_{50} > \text{EMA}_{200}$ | $\text{EMA}_{50} < \text{EMA}_{200}$ | - |

---

### 2.8. Flujo de Órdenes y Tape Delta (`order_flow.py`)

Analiza la agresividad en el libro de órdenes en tiempo real:
- **Net Delta**: $\sum \text{Volumen Taker Buy} - \sum \text{Volumen Taker Sell}$.
- **Buyer Dominance %**: Porcentaje de compras agresivas sobre el volumen total reciente. Un valor $> 60\%$ indica presión de absorción compradora activa.
