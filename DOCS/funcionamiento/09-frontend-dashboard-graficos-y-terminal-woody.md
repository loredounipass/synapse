# Frontend: Dashboard, Gráficos y Terminal Woody

## 1. Arquitectura de Frontend (Next.js 15 & React 19)

El frontend de Synapse está desarrollado sobre **Next.js 15 (App Router)** y **React 19**, utilizando componentes del lado del cliente (`"use client"`) para orquestar interfaces financieras dinámicas en tiempo real sin recargar la página.

### Principales Módulos Visuales:
- **Dashboard Central (`components/Dashboard.js`)**: Controlador maestro del estado de mercado (activo seleccionado, temporalidad, proveedor activo, suscripciones de socket).
- **Lienzo de Gráficos Financieros (`components/indicators/`)**: Suite de visualizaciones interactivas de alto rendimiento con TradingView Lightweight Charts.
- **Terminal del Agente Woody (`components/AiChat.js`)**: Interfaz conversacional agéntica con streaming de pensamiento en vivo, visualización de confluencia multitemporal y tarjetas de setups.

```
                                  APLICACIÓN FRONTEND
                                           │
         ┌─────────────────────────────────┼─────────────────────────────────┐
         ▼                                 ▼                                 ▼
   [ Dashboard.js ]             [ Lightweight Charts ]             [ Terminal Woody ]
   - CoinSelector               - CandleChart (Velas + Vol)        - useChatSession (SSE)
   - Selector Timeframe         - MACD, RSI, Stoch Charts          - Live Thinking Accordion
   - Switch Proveedor           - Squeeze Momentum Chart           - TradingSetupCard
   - useTradingSocket           - Order Blocks & VPVR              - MtfAnalysisCard
```

---

## 2. Gestión del Flujo en Tiempo Real (`useTradingSocket.js`)

El hook [`frontend/hooks/useTradingSocket.js`](file:///c:/Users/erick/Downloads/synapse/frontend/hooks/useTradingSocket.js) y el cliente singleton [`frontend/services/realtime/tradingSocketClient.js`](file:///c:/Users/erick/Downloads/synapse/frontend/services/realtime/tradingSocketClient.js) administran la conexión Socket.IO:

1. **Suscripción Reactiva**:
   Cuando el usuario cambia de activo (ej: de `BTCUSDT` a `ETH-PERP`) o de temporalidad (ej: de `15m` a `1h`), el hook emite automáticamente:
   ```javascript
   socket.emit("leave", { room: oldRoom });
   socket.emit("join", { room: newRoom });
   ```
2. **Sincronización sin Parpadeos**:
   Al recibir el evento `trading_data_update`, el hook actualiza el estado interno de React. Los gráficos actualizan exclusivamente la última barra viva y las líneas de indicadores sin redibujar todo el canvas, manteniendo una tasa constante de 60 cuadros por segundo (FPS).
3. **Reconexión Automática**:
   Si la conexión se interrumpe, el cliente reintenta con backoff exponencial y re-suscribe todas las salas activas en cuanto se restablece el enlace.

---

## 3. Gráficos Técnicos con Lightweight Charts

Ubicados en [`frontend/components/indicators/`](file:///c:/Users/erick/Downloads/synapse/frontend/components/indicators/), Synapse desacopla cada indicador en paneles independientes y sincronizados:

### 3.1. Gráfico Principal de Acción del Precio (`CandleChart.js`)
- Renderiza velas japonesas con colores institucionales (verde esmeralda alcista `#10b981`, rojo carmesí bajista `#ef4444`).
- Superpone las tres medias móviles clave: **EMA 50** (azul cielo), **EMA 100** (violeta), **EMA 200** (ámbar).
- Renderiza las **Bandas de Bollinger** como canales dinámicos semitransparentes.
- Incluye el volumen transaccional en la parte inferior con barras coloreadas según el sentido de la vela.

### 3.2. Paneles de Osciladores Sincronizados
- **`MacdIndicatorChart.js`**: Dibuja la línea rápida (MACD), la línea lenta (Signal) y el histograma coloreado con 4 tonalidades según la aceleración del momentum.
- **`RsiOscillatorChart.js`**: Muestra la línea de fuerza relativa con líneas punteadas en los niveles clave 30 (sobreventa) y 70 (sobrecompra).
- **`SqueezeMomentumChart.js`**: Visualiza las fases del TTM Squeeze mediante puntos centrales (`Squeeze ON` / `Squeeze OFF`) e histograma de regresión de volatilidad.

### 3.3. Paneles Smart Money y Liquidez
- **`PriceActionZonesPanel.js`**: Dibuja cajas de rangos de precios correspondientes a **Order Blocks** no mitigados y **Fair Value Gaps (FVG)** directamente sobre la escala de precios.
- **`VpvrPanel.js`**: Renderiza el perfil de volumen horizontal destacando con una línea dorada el **Point of Control (POC)** y la zona de valor (VAH/VAL).
- **`OrderFlowSwingsPanel.js`**: Muestra las etiquetas de **Swing High / Swing Low**, barra visual de dominancia compradora vs vendedora y cálculo del Net Delta de volumen.

---

## 4. Terminal Conversacional del Agente Woody (`AiChat.js`)

Ubicado en [`frontend/components/AiChat.js`](file:///c:/Users/erick/Downloads/synapse/frontend/components/AiChat.js), es un modal flotante no intrusivo con soporte para maximizar, minimizar y arrastrar sobre el dashboard.

### 4.1. Visualización de "Live Thinking" y Subagentes Concurrentes
En [`frontend/components/chat/ChatMessageList.js`](file:///c:/Users/erick/Downloads/synapse/frontend/components/chat/ChatMessageList.js):
- Mientras el modelo genera tokens del tipo `thought`, se muestra el panel interactivo `AgentPanel` integrado en el flujo del chat.
- **Badge `SUBAGENTES RUNNING`**: Justo después de la etiqueta `PENSAMIENTO EN VIVO` (o `ANALIZANDO`), se despliega una píldora visual en cian con animación de pulso y rotación (`Layers`) que indica la ejecución activa y concurrente de los subagentes multitemporalidad.
- En cuanto el modelo concluye el análisis y comienza a transmitir el informe (`isTyping = true`), tanto el pensamiento en vivo como el badge de subagentes se retiran automáticamente de la vista principal ("a como ya lo hace").
- La traza completa de razonamiento queda archivada dentro de un acordeón desplegable colapsable (`<details>`) con la etiqueta "Razonamiento del modelo" para consulta posterior del usuario sin saturar la conversación.

### 4.2. Tarjeta Interactiva de Confluencia MTF (`MtfAnalysisCard`)
Cuando el backend emite el evento `mtf_analysis`:
- Muestra una insignia global con el puntaje consolidado (ej: `Confluencia: -32/100 · En Conflicto`).
- Despliega una cuadrícula con chips interactivos por temporalidad (`1d`, `4h`, `1h`, `15m`, `5m`, `1m`):
  - Verde: Sesgo alcista (`BULLISH`).
  - Rojo: Sesgo bajista (`BEARISH`).
  - Gris: Neutral / Consolidación (`NEUTRAL`).
- Resalta con una alerta visual de pulso los marcos que tengan un Squeeze comprimido (`Coiled Squeeze`).

### 4.3. Tarjeta de Setup Táctico (`TradingSetupCard`)
Cuando Woody formula un plan operativo bajo el protocolo Alpha Selectivo, no lo entrega como simple texto: renderiza un componente visual con:
- Insignia de Dirección: **`LONG`** (verde) o **`SHORT`** (rojo).
- Bloque numérico destacado: **Precio de Entrada**, **Stop Loss**, **Take Profit 1** y **Take Profit 2**.
- Barra de progreso del **Ratio Riesgo/Beneficio ($R:R$)** (ej: `R:R 2.45:1`).
- Botón de un solo clic para **"Copiar Niveles"** o **"Guardar en Setups Planificados"**.

### 4.4. Tarjeta de Navegación Web y Scraping (`WebScrapingCard`)
Muestra las páginas web reales que Woody ha visitado e inspeccionado, con el dominio, recuento de palabras leídas y enlace externo para verificar la fuente original de la información.
