# Pipeline de Datos, Feeders y Adaptadores

## 1. El Paradigma "Single Writer" (`feeder.py`)

En sistemas de información de mercados, permitir que múltiples servidores de aplicación o hilos de usuario consulten directamente las APIs de los exchanges conlleva bloqueos por rate limiting, latencia acumulada y datos discrepantes entre usuarios.

Synapse implementa un patrón **Single Writer**:
- El script [`backend/feeder.py`](file:///c:/Users/erick/Downloads/synapse/backend/feeder.py) es el **único proceso** del ecosistema que tiene autorización para abrir sockets y emitir llamadas REST contra los exchanges externos.
- La API HTTP (`app.py`), los servidores de WebSocket (`sockets.py`) y el Agente de Trading Woody **nunca contactan directamente a los exchanges**. Todos leen exclusivamente de la capa de almacenamiento en memoria de Redis.
- Con $N$ réplicas del backend o cientos de usuarios simultáneos analizando `ETHUSDT 15m`, se genera exactamente **1 sola conexión y consulta** al exchange.

```
                     ┌──────────────────┐
                     │ Binance / Kraken │
                     │ Coinbase / Alpaca│
                     └─────────┬────────┘
                               │ WS Ticks / Klines
                               ▼
                    ┌─────────────────────┐
                    │  feeder.py (Worker) │  <--- ÚNICO ESCRITOR
                    └──────────┬──────────┘
                               │ Writes (Hot + Hist)
                               ▼
                    ┌─────────────────────┐
                    │   Redis (ta:snap)   │
                    └────┬───────────┬────┘
                         │ Reads     │ Reads
           ┌─────────────┴──┐     ┌──┴─────────────┐
           ▼                ▼     ▼                ▼
     [ API Replica 1 ]  [ API 2 ] [ Woody Agent ]  [ Sockets ]
```

---

## 2. Orquestador de Streams en Vivo (`gateways/stream_manager.py`)

El archivo [`backend/gateways/stream_manager.py`](file:///c:/Users/erick/Downloads/synapse/backend/gateways/stream_manager.py) centraliza la puesta en marcha de los hilos de streaming para los diferentes mercados y proveedores.

### Temporalidades en Stream
Synapse mantiene streams simultáneos en los marcos temporales estándar:
```python
STREAM_TIMEFRAMES = ['1m', '5m', '15m', '1h', '6h', '1d']
```

### Hooks de Desacoplamiento
Para evitar que los adaptadores dependan directamente de Redis o de Flask, `stream_manager.py` inyecta dos funciones callbacks (hooks):
1. **`store_hook(key, payload)`**: Escribe el snapshot precalculado en Redis y publica el aviso en el canal de Pub/Sub. Si Redis está deshabilitado en entornos de desarrollo local, degrada transparentemente a un caché en memoria local (`store_payload` en `cache.py`).
2. **`subscribers_hook(room)`**: Consulta si algún usuario en cualquier nodo del clúster está visualizando activamente ese símbolo y temporalidad. Si una sala no tiene suscriptores (`has_subscribers(room) == False`), los cálculos pesados de indicadores se omiten para ahorrar ciclos de CPU.

---

## 3. Adaptadores de Datos (`services/data_fetchers/`)

Cada proveedor de mercado tiene características, límites de velocidad y formatos de datos propios. Synapse cuenta con adaptadores modulares que normalizan todas las salidas a una estructura canónica común:

### 3.1. Binance Spot (`services/data_fetchers/binance.py` y `gateways/binance_stream.py`)
- **Conexión REST**: Consulta el endpoint `/api/v3/klines` y `/api/v3/ticker/24hr`.
- **Conexión WebSocket**: Abre conexiones contra `wss://stream.binance.com:9443/stream` suscribiéndose al stream combinado de klines (`<symbol>@kline_<interval>`) y libro de órdenes individual (`<symbol>@bookTicker`).
- **Manejo de Ticks**: Procesa la vela en formación en tiempo real, actualiza los precios de apertura, máximo, mínimo y cierre actual, y registra trades individuales para alimentar el acumulador de Order Flow.

### 3.2. Coinbase Spot (`services/data_fetchers/coinbase_client.py` y `gateways/coinbase_stream.py`)
- **Paginación Temporal ISO-8601**: La API REST de Coinbase devuelve como máximo 300 velas por petición. Los submódulos `coinbase_klines.py` dividen el rango temporal hacia atrás en bloques secuenciales de fechas ISO para reconstruir un historial completo de 500 velas sin vacíos temporales.
- **Libro de Órdenes Nivel 2**: En `coinbase_order_book.py`, se consulta el snapshot L2 de profundidad para extraer los mejores 50 bids y asks, agrupando paredes de liquidez y calculando el spread bid-ask exacto.
- **Order Flow**: `coinbase_order_flow.py` analiza el tape de trades recientes clasificando cada ejecución por lado agresivo (taker buy vs taker sell).

### 3.3. Kraken Spot y Perpetuals (`services/data_fetchers/kraken.py` y `kraken_futures.py`)
- **Mercado Spot**: Consume la API v1 de Kraken (`/0/public/OHLC`, `/0/public/Depth`). Mapea símbolos canónicos como `ETHUSDT` al identificador interno de Kraken (`XETHZUSD` o `ETHUSDT`).
- **Derivados Perpetuos (`kraken_futures.py` y `gateways/kraken_futures_stream.py`)**:
  - Consume la API de derivados institucionales de Kraken Futures (`https://futures.kraken.com/derivatives/api/v3/sendpublicmarketdata`).
  - Símbolo normalizado: `ETH-PERP` se traduce internamente al contrato perpetual de Kraken: `PF_ETHUSD`.
  - Normalización OHLC: Los timestamps en segundos de Kraken se multiplican por 1000 para sincronizarlos con la marca milimétrica de Binance y Coinbase.
  - Métricas de Derivados: Incorpora Funding Rate actual, Open Interest y volumen nocional de contratos.

### 3.4. Acciones y ETFs con Alpaca y Yahoo (`services/data_fetchers/alpaca.py` y `yahoo.py`)
- **Alpaca Markets**: Conexión primaria para acciones de Estados Unidos (Apple, Tesla, Nvidia, SPY, QQQ) usando la API v2 de Market Data (IEX feed).
- **Yahoo Finance (`yahoo.py`)**: Utilizado como proveedor de respaldo y para índices mundiales como `^NDX` (Nasdaq 100) y materias primas. Incluye filtros de fin de semana y horarios de pre-market/after-market.

---

## 4. Normalización Canónica de Velas (Klines)

Independientemente del exchange de origen, todas las velas se estructuran antes de entrar al motor cuantitativo en un arreglo de 8 elementos:

```python
kline = [
    timestamp_ms,    # 0: Entero epoch en milisegundos (ej: 1714824000000)
    open_price,      # 1: Float precio de apertura
    high_price,      # 2: Float precio máximo de la vela
    low_price,       # 3: Float precio mínimo de la vela
    close_price,     # 4: Float precio de cierre actual
    base_volume,     # 5: Float volumen transaccionado en moneda base (ej: ETH)
    close_time_ms,   # 6: Entero epoch de finalización de la vela
    quote_volume,    # 7: Float volumen transaccionado en moneda cotizada (ej: USDT)
]
```

Esta uniformidad garantiza que [`services/payload_builder/kline_parser.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/payload_builder/kline_parser.py) pueda extraer vectores numéricos de `opens`, `highs`, `lows`, `closes`, `timestamps` y `volumes` sin depender de las particularidades sintácticas de cada exchange.

---

## 5. Control de Demanda Reactivo: Lease de Salas (`ta:rooms`)

Para no malgastar recursos computacionales calculando 96 combinaciones de símbolos y temporalidades cuando nadie las está observando, Synapse implementa un registro de interés mediante **Leases en Redis**:

1. **Registro**: Cuando un usuario abre el dashboard o cambia de temporalidad en el frontend, el socket emite `join`. La API ejecuta:
   ```python
   market_store.room_register(f"{market}:{provider}:{symbol}:{interval}")
   ```
   Esto inserta la clave en un Sorted Set (`ta:rooms`) con un score igual al timestamp actual $+ 90$ segundos de vida (TTL dinámico).

2. **Heartbeat y Renovación**:
   Mientras el cliente permanezca conectado, el socket renueva el lease cada 30 segundos. Si el usuario cierra el navegador o pierde la conexión, el lease expira automáticamente.

3. **Auto-Poda (`rooms_prune`)**:
   El Feeder corre una tarea periódica cada 60 segundos podando todas las salas cuyo lease haya caducado. En cuanto una sala queda sin suscriptores, el Feeder detiene el recálculo de indicadores para esa combinación.

4. **Comandos de Refresh Manual (`ta:commands`)**:
   Si un usuario presiona el botón "Refresh Data" en la interfaz, la API no ejecuta una llamada REST; publica un comando en el canal Redis `ta:commands`. La cola de consumo de `feeder.py` toma la petición de forma serializada, previniendo tormentas de peticiones concurrentes contra los exchanges.
