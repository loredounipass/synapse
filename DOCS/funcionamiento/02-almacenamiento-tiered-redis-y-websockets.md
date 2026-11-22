# Almacenamiento Tiered en Redis y WebSockets

## 1. El Reto del Rendimiento: Arquitectura Tiered Storage

En plataformas de trading de alta frecuencia con gráficos multi-indicador, cada snapshot contiene el historial completo de precios (500 velas) y las series temporales de 28 indicadores técnicos (RSI, MACD, Bandas de Bollinger, Medias Móviles, etc.). 

### Mediciones Reales de Carga (Benchmark ETHUSDT 15m)
- **Payload Completo Sin Comprimir**: ~450 KB de JSON por tick.
- **Payload Completo con Gzip**: 98.9 KB gzip.
- **Frecuencia de Actualización**: Ticks de mercado cada 1.0 – 1.5 segundos.

Reescribir 98.9 KB gzip en Redis cada segundo para 96 combinaciones de mercado saturaría la memoria, el ancho de banda y el CPU de Redis. Para resolver esto, Synapse implementa un esquema de **Tiered Storage (Almacenamiento por Capas)** en [`backend/common/market_store.py`](file:///c:/Users/erick/Downloads/synapse/backend/common/market_store.py):

```
┌────────────────────────────────────────────────────────────────────────┐
│                          REDIS TIERED STORAGE                          │
├────────────────────────────────────────────────────────────────────────┤
│ 1. TIER CALIENTE (Hot Tier)                                            │
│    Clave: ta:snap:{provider}:{symbol}:{interval}                      │
│    Peso: ~3.2 KB gzip                                                  │
│    Contenido: Precio vivo, último valor de cada indicador, order book, │
│               order flow delta, señales técnicas, pivotes diarios.     │
│    Frecuencia: Se reescribe en CADA TICK del mercado (~1.5s).          │
│    TTL: 180 segundos.                                                  │
├────────────────────────────────────────────────────────────────────────┤
│ 2. TIER HISTÓRICO (History Tier)                                       │
│    Clave: ta:hist:{provider}:{symbol}:{interval}                      │
│    Peso: ~95.7 KB gzip                                                 │
│    Contenido: Arreglos de 500 puntos para graficar (opens, highs, lows,│
│               closes, series completas de RSI, MACD, EMAs, etc.).      │
│    Frecuencia: Se actualiza en ticks para la vela viva y al cierre.    │
│    TTL: 3600 segundos (1 hora).                                        │
├────────────────────────────────────────────────────────────────────────┤
│ 3. CINTA DE TRADES (Order Tape Stream)                                 │
│    Clave: ta:tape:{provider}:{symbol}                                  │
│    Estructura: Redis Stream (XADD con MAXLEN 1000).                   │
│    Contenido: Últimas 1000 ejecuciones con marca de tiempo, lado       │
│               agresivo (buy/sell), tamaño y precio.                   │
│    TTL: 3600 segundos.                                                │
└────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Esquema de Claves y Canales Pub/Sub de Redis

| Recurso | Tipo en Redis | Formato de Clave | Descripción / Propósito |
| :--- | :--- | :--- | :--- |
| **Hot Snapshot** | `String` (gzip JSON) | `ta:snap:{provider}:{symbol}:{interval}` | Snapshot ligero para el Agente Woody, widgets del dashboard y evaluador de setups. |
| **Historial Completo** | `String` (gzip JSON) | `ta:hist:{provider}:{symbol}:{interval}` | Series temporales para pintar las gráficas en el navegador del cliente. |
| **Tape de Trades** | `Stream` | `ta:tape:{provider}:{symbol}` | Flujo de operaciones individuales para calcular Delta de Volumen y Order Flow. |
| **Salas Activas** | `ZSet` (Sorted Set) | `ta:rooms` | Miembros `{node_id}\|{room}` con score igual a la fecha de expiración del lease. |
| **Canal Updates** | `Pub/Sub` | `ta:updates` | Emite `{provider, symbol, interval, timestamp}` cada vez que se persiste un tick. |
| **Canal Commands**| `Pub/Sub` | `ta:commands` | Encola peticiones manuales de recálculo (`refresh`) desde la API hacia el Feeder. |

---

## 3. Ensamblado Transparente de Payloads (`read_payload`)

Cuando un cliente web solicita datos por REST o cuando un socket recién conectado pide la foto inicial de la sala, [`market_store.py`](file:///c:/Users/erick/Downloads/synapse/backend/common/market_store.py) ejecuta una lectura combinada:

```python
def read_payload(provider, symbol, interval):
    # 1. Lee el snapshot caliente
    hot = read_snapshot(provider, symbol, interval)
    if not hot:
        return None

    # 2. Lee el historial de series
    hist = read_history(provider, symbol, interval)
    if hist:
        # 3. Fusiona el diccionario de historia dentro del payload devuelto
        hot['history'] = hist.get('history', {})
    
    # 4. Limpia sellos internos antes de entregar al cliente
    return strip_internal(hot)
```

Este mecanismo es completamente invisible para la API y para el frontend: ambos reciben el JSON completo consolidado sin necesidad de conocer que internamente Redis lo dividió para optimizar el rendimiento.

---

## 4. Capa de WebSockets en Tiempo Real (`common/sockets.py`)

Synapse utiliza **Flask-SocketIO** respaldado por la cola de mensajes de Redis (`message_queue=redis_url()`). Esto permite que múltiples réplicas del backend en diferentes contenedores o servidores emitan actualizaciones a cualquier cliente conectado, sin importar en qué instancia física resida su socket.

### Formato de Nomenclatura de Salas
Cada sala de mercado sigue una estructura canónica obligatoria:
```
${market}:${provider}:${symbol}:${interval}
```
*Ejemplos*:
- `crypto:coinbase:BTCUSDT:15m`
- `crypto:binance:ETHUSDT:1h`
- `crypto_perp:kraken:ETH-PERP:15m`
- `stock:alpaca:AAPL:15m`
- `stock:yahoo:^NDX:1d`

> [!NOTE]
> Para evitar ambigüedades en criptomonedas, el servidor rechaza cualquier sala cripto que omita el proveedor. Las salas de acciones de 3 partes (`stock:AAPL:15m`) asumen `alpaca` o `yahoo` según el tipo de activo.

### Eventos Soportados en Socket.IO

```mermaid
sequenceDiagram
    participant Cliente as Frontend (useTradingSocket)
    participant Socket as Socket.IO Gateway (sockets.py)
    participant Redis as Redis (ta:rooms / ta:updates)
    participant Feeder as Feeder Worker (feeder.py)

    Cliente->>Socket: emit("join", { room: "crypto_perp:kraken:ETH-PERP:15m" })
    Socket->>Redis: room_register("crypto_perp:kraken:ETH-PERP:15m")
    Socket->>Cliente: emit("joined", { room: "..." })

    loop Cada Tick de Mercado
        Feeder->>Redis: write_payload() -> PUBLISH ta:updates
        Redis->>Socket: Mensaje Pub/Sub ta:updates
        Socket->>Cliente: emit("trading_data_update", { room, data: payload })
    end

    opt Refresh Manual
        Cliente->>Socket: emit("request_refresh", { room: "..." })
        Socket->>Redis: PUBLISH ta:commands (action: refresh)
        Redis->>Feeder: Encola comando en _COMMAND_QUEUE
        Feeder->>Redis: fetch_trading_data() -> write_payload()
    end

    Cliente->>Socket: emit("leave", { room: "..." })
    Socket->>Redis: room_release("crypto_perp:kraken:ETH-PERP:15m")
```

### Mecanismos de Protección y Control de Abuso
Para prevenir saturación por clientes maliciosos o reconexiones en bucle:
1. **Límite de Salas por Conexión (`MAX_ROOMS_PER_SOCKET = 10`)**: Un único socket no puede suscribirse a más de 10 salas simultáneamente.
2. **Throttling de Refresco Manual (`REFRESH_THROTTLE_SECONDS = 5.0`)**: Si un usuario pulsa repetidamente el botón de refresco, las solicitudes subsecuentes en menos de 5 segundos son ignoradas silenciosamente.
3. **Deduplicación de Firmas (`data_signature`)**: El socket calcula un hash rápido del payload antes de emitirlo. Si los datos calculados son idénticos al tick anterior, se suprime la emisión para ahorrar ancho de banda del cliente.
4. **Circuito de Fallo con Backoff**: Si una sala acumula 3 fallos consecutivos al consultar datos, entra en enfriamiento por 300 segundos para proteger la estabilidad del proceso.
