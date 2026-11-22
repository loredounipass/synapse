# Arquitectura General y Flujo del Sistema Synapse

## 1. Visión Holística del Sistema

Synapse es una plataforma de análisis técnico de nivel institucional, trading cuantitativo y asistencia agéntica basada en inteligencia artificial en tiempo real. Está diseñada para operar con mercados de **criptomonedas spot** (Binance, Coinbase, Kraken), **derivados perpetuos** (Kraken Futures) y **acciones/ETFs** (Alpaca Markets y Yahoo Finance).

El sistema resuelve un problema fundamental de escalabilidad en arquitecturas de trading en tiempo real: **desacoplar completamente el consumo de APIs externas de exchanges de la cantidad de usuarios y agentes conectados**. En lugar de que cada cliente web o subagente de IA consulte al exchange de forma independiente, Synapse implementa un patrón **Single Writer, Multi-Reader** orquestado mediante un proceso Feeder centralizado, almacenamiento en memoria multinivel en Redis y difusión reactiva mediante WebSockets y Server-Sent Events (SSE).

```mermaid
flowchart TD
    subgraph EXCHANGES ["Proveedores Externos de Mercado"]
        BINANCE["Binance Spot (WS / REST)"]
        COINBASE["Coinbase Spot (WS / REST)"]
        KRAKEN["Kraken Spot (WS / REST)"]
        KRAKEN_FUT["Kraken Futures PERP (WS / REST)"]
        ALPACA["Alpaca Securities (IEX WS / REST)"]
        YAHOO["Yahoo Finance (REST Fallback)"]
    end

    subgraph INGESTION ["Capa de Ingestión & Cálculo Único"]
        FEEDER["Worker Feeder (feeder.py)<br/>Proceso Único Escritor"]
        STREAM_MGR["Stream Manager (gateways/stream_manager.py)"]
        QUANT_ENGINE["Motor Cuantitativo (services/payload_builder/builder.py)"]
    end

    subgraph STORAGE ["Capa de Almacenamiento & Caché"]
        REDIS[("Redis In-Memory (Redis 7+)<br/>- Tier Caliente (3.2 KB gzip)<br/>- Tier Histórico (95.7 KB gzip)<br/>- Order Tape Streams<br/>- Rooms Lease (ta:rooms)")]
        POSTGRES[("PostgreSQL 15+<br/>- Users & Auth<br/>- Chat Sessions & Messages<br/>- Trading Setups & Conditions<br/>- Preferences")]
    end

    subgraph BACKEND_API ["Capa de Aplicación & APIs (Flask WSGI)"]
        API_APP["Servidor API (app.py)"]
        SOCKET_IO["Socket.IO Server (common/sockets.py)"]
        WOODY_AGENT["Agente Woody v3.0 (services/chat/completion.py)"]
        MTF_ORCH["Orquestador MTF Concurrente (services/chat/mtf_orchestrator.py)"]
        SCRAPER["Web Scraper & Search (services/chat/web_scraper.py)"]
        SETUPS_SVC["Setup Engine & Evaluator (services/setups/setup_engine.py)"]
    end

    subgraph FRONTEND ["Cliente Web (Next.js 15 / React 19)"]
        DASHBOARD["Dashboard Principal (components/Dashboard.js)"]
        CHARTS["Gráficos Financieros (TradingView Lightweight Charts)"]
        TERMINAL_WOODY["Terminal Agente Woody (components/AiChat.js)"]
        REALTIME_HOOK["useTradingSocket (hooks/useTradingSocket.js)"]
    end

    %% Conexiones Ingestión
    EXCHANGES --> STREAM_MGR
    STREAM_MGR --> FEEDER
    FEEDER --> QUANT_ENGINE
    QUANT_ENGINE --> REDIS

    %% Conexiones Backend - Storage
    REDIS <--> API_APP
    REDIS --> SOCKET_IO
    POSTGRES <--> API_APP

    %% Conexiones Agente
    API_APP --> WOODY_AGENT
    WOODY_AGENT --> MTF_ORCH
    MTF_ORCH -. Consulta Multi-Timeframe .-> REDIS
    WOODY_AGENT --> SCRAPER

    %% Conexiones Frontend
    SOCKET_IO == "ta:updates / trading_data_update" ==> REALTIME_HOOK
    REALTIME_HOOK --> CHARTS
    DASHBOARD <--> API_APP
    TERMINAL_WOODY == "SSE Streaming (/api/chat)" ==> WOODY_AGENT
```

---

## 2. Mapa de Capas del Proyecto

El proyecto está rigurosamente desacoplado en carpetas de propósito único:

| Capa | Ubicación en el Código | Rol Principal |
| :--- | :--- | :--- |
| **Ingestión & Feeder** | [`backend/feeder.py`](file:///c:/Users/erick/Downloads/synapse/backend/feeder.py)<br/>[`backend/gateways/`](file:///c:/Users/erick/Downloads/synapse/backend/gateways/) | Conexión WebSocket y REST directa contra exchanges. Unifica formatos de velas, libros y trades. |
| **Adaptadores de Datos** | [`backend/services/data_fetchers/`](file:///c:/Users/erick/Downloads/synapse/backend/services/data_fetchers/) | Implementación de protocolos específicos por proveedor (Kraken, Binance, Coinbase, Alpaca, Yahoo). |
| **Almacenamiento Tiered** | [`backend/common/market_store.py`](file:///c:/Users/erick/Downloads/synapse/backend/common/market_store.py)<br/>[`backend/common/redis_client.py`](file:///c:/Users/erick/Downloads/synapse/backend/common/redis_client.py) | Esquema de claves Redis comprimidas con Gzip divididas en datos calientes (ticks) e históricos (series). |
| **Motor Cuantitativo** | [`backend/services/indicators/`](file:///c:/Users/erick/Downloads/synapse/backend/services/indicators/)<br/>[`backend/services/payload_builder/`](file:///c:/Users/erick/Downloads/synapse/backend/services/payload_builder/) | Cálculo matemático de EMAs, MACD, RSI, ADX, TTM Squeeze, Order Blocks, FVGs, VPVR, Pivots y Señales. |
| **Agente Woody v3.0** | [`backend/services/chat/`](file:///c:/Users/erick/Downloads/synapse/backend/services/chat/) | Cerebro agéntico: streaming de razonamiento (thinking), análisis MTF concurrente, setups de trading y síntesis de mercado. |
| **Navegación & Scraping** | [`backend/services/chat/web_scraper.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/chat/web_scraper.py)<br/>[`backend/services/chat/web_search.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/chat/web_search.py) | Búsqueda booleana con operadores avanzados y lector web profesional con parseo a Markdown y subrutas. |
| **Motor de Setups** | [`backend/services/setups/`](file:///c:/Users/erick/Downloads/synapse/backend/services/setups/) | Validación de ratios R:R, monitoreo reactivo de condiciones multi-indicador y alertas en tiempo real. |
| **Controladores & REST** | [`backend/controllers/`](file:///c:/Users/erick/Downloads/synapse/backend/controllers/) | Endpoints HTTP protegidos por JWT, rate limiting y streaming SSE. |
| **Persistencia Relacional** | [`backend/database/`](file:///c:/Users/erick/Downloads/synapse/backend/database/) | PostgreSQL: usuarios, sesiones de chat, historial de mensajes estructurado y setups de trading. |
| **Frontend Next.js** | [`frontend/`](file:///c:/Users/erick/Downloads/synapse/frontend/) | Dashboard reactivo, interfaz de gráficos sincronizados, terminal de chat con pensamiento en vivo y modal de setups. |

---

## 3. Flujo del Ciclo de Vida de los Datos (End-to-End)

El viaje de los datos desde que ocurre una transacción en el exchange hasta que el trader la visualiza o el Agente Woody la analiza sigue 5 etapas secuenciales:

```
[Exchange Trade/Tick]
       │
       ▼ (1)
[Gateway WebSocket Stream] ──> Extrae kline viva, book ticker y trade agresivo
       │
       ▼ (2)
[Payload Builder / Quant]  ──> Calcula series de 28 indicadores matemáticos en < 15ms
       │
       ▼ (3)
[Redis Tiered Storage]     ──> Guarda Hot Snapshot (3.2 KB) + History (95 KB) + Tape
       │
       ├─────────────────────────────────┐
       ▼ (4A)                            ▼ (4B)
[Socket.IO Server]                [Woody MTF Orchestrator]
       │                                 │
       ▼                                 ▼
[Frontend Lightweight Charts]     [Agente Cuantitativo LLM]
(El usuario ve el gráfico         (Genera análisis con confluencia
 actualizarse en < 50ms)           multitemporal y setups con R:R)
```

1. **Ingestión por Streams Reactivos**:
   Los gateways en [`backend/gateways/`](file:///c:/Users/erick/Downloads/synapse/backend/gateways/) mantienen conexiones persistentes con los exchanges. Cuando llega un trade, se actualiza el ticker en caché y se registra el volumen comprador/vendedor en la cinta de flujo (`order_flow`).

2. **Cálculo Cuantitativo Puro**:
   El módulo [`services/payload_builder/builder.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/payload_builder/builder.py) ejecuta funciones puras sin efectos secundarios para computar todos los indicadores sobre la serie temporal.

3. **Escritura Asíncrona y Notificación**:
   [`common/market_store.py`](file:///c:/Users/erick/Downloads/synapse/backend/common/market_store.py) serializa en JSON, comprime con gzip y escribe en Redis. Publica un mensaje liviano en el canal Pub/Sub `ta:updates`.

4. **Difusión a Clientes Web**:
   Las instancias del servidor API suscritas a `ta:updates` reciben la notificación y emiten el evento `trading_data_update` a la sala específica de Socket.IO (`market:provider:symbol:interval`), garantizando que los navegadores reciban los datos sin interrogar al exchange.

5. **Consumo por el Agente Woody**:
   Al solicitar un análisis, [`routes_chat.py`](file:///c:/Users/erick/Downloads/synapse/backend/controllers/routes_chat.py) no realiza llamadas externas: extrae instantáneamente de Redis el snapshot del timeframe actual y lanza hilos paralelos con [`mtf_orchestrator.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/chat/mtf_orchestrator.py) para evaluar concurrentemente los demás timeframes, alimentando al LLM con datos consistentes y de latencia cero.

---

## 4. Guía de Navegación de la Documentación

Cada capa del sistema se documenta a profundidad en sus respectivos módulos técnicos dentro de este directorio:

- [**01. Pipeline de Datos, Feeders y Adaptadores**](file:///c:/Users/erick/Downloads/synapse/DOCS/funcionamiento/01-pipeline-de-datos-feeders-y-adaptadores.md): Cómo se capturan los datos de cada exchange y se unifica su formato.
- [**02. Almacenamiento Tiered en Redis y WebSockets**](file:///c:/Users/erick/Downloads/synapse/DOCS/funcionamiento/02-almacenamiento-tiered-redis-y-websockets.md): La arquitectura en dos capas de Redis, compresión gzip y gestión de salas en Socket.IO.
- [**03. Motor Cuantitativo e Indicadores Técnicos**](file:///c:/Users/erick/Downloads/synapse/DOCS/funcionamiento/03-motor-cuantitativo-e-indicadores-tecnicos.md): Fórmulas matemáticas y lógica algorítmica de los 28 indicadores calculados.
- [**04. Agente Woody v3.0, Orquestación MTF y Chat**](file:///c:/Users/erick/Downloads/synapse/DOCS/funcionamiento/04-agente-woody-orquestacion-mtf-y-chat.md): El orquestador concurrente multi-timeframe, matriz de confluencia, streaming SSE de razonamiento y protocolo Alpha Selectivo.
- [**05. Motor de Búsqueda y Web Scraping Profundo**](file:///c:/Users/erick/Downloads/synapse/DOCS/funcionamiento/05-motor-de-busqueda-y-web-scraping-profundo.md): Extracción profunda de páginas web, navegación multiruta, chunking y búsqueda web booleana.
- [**06. Motor de Setups y Alertas Condicionales**](file:///c:/Users/erick/Downloads/synapse/DOCS/funcionamiento/06-motor-de-setups-y-alertas-condicionales.md): Creación, evaluación segura sin `eval`, invalidación y activación de estrategias de trading.
- [**07. Referencia de APIs REST y SSE**](file:///c:/Users/erick/Downloads/synapse/DOCS/funcionamiento/07-referencia-de-apis-rest-y-sse.md): Catálogo completo de endpoints HTTP, seguridad JWT y eventos SSE.
- [**08. Base de Datos, Persistencia y Modelos**](file:///c:/Users/erick/Downloads/synapse/DOCS/funcionamiento/08-base-de-datos-persistencia-y-modelos.md): Estructura relacional de PostgreSQL, índices y esquemas JSONB.
- [**09. Frontend: Dashboard, Gráficos y Terminal Woody**](file:///c:/Users/erick/Downloads/synapse/DOCS/funcionamiento/09-frontend-dashboard-graficos-y-terminal-woody.md): Next.js 15, integración de TradingView Lightweight Charts y terminal conversacional interactivo.
