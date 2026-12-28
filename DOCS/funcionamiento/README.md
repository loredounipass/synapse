# Documentación Técnica del Sistema Synapse (`funcionamiento/`)

Bienvenido a la documentación técnica, arquitectónica y de funcionamiento paso a paso de **Synapse**.

Esta suite documental explica de forma modular, clara y rigurosamente fundamentada en el código fuente cómo opera cada capa de la plataforma: desde la ingestión de datos en exchanges internacionales, pasando por el almacenamiento en memoria y el motor cuantitativo, hasta la orquestación concurrente del Agente Woody v3.0 y la interfaz en Next.js 15.

---

## 📚 Índice de Módulos Técnicos

| Documento | Capa Técnica | Temas Clave Cubiertos |
| :--- | :--- | :--- |
| [**`00-arquitectura-general-y-flujo-del-sistema.md`**](file:///c:/Users/erick/Downloads/synapse/DOCS/funcionamiento/00-arquitectura-general-y-flujo-del-sistema.md) | **Arquitectura Global** | Diagrama de flujo de datos extremo a extremo, desacoplamiento, patrón *Single Writer, Multi-Reader*, mapa de capas. |
| [**`01-pipeline-de-datos-feeders-y-adaptadores.md`**](file:///c:/Users/erick/Downloads/synapse/DOCS/funcionamiento/01-pipeline-de-datos-feeders-y-adaptadores.md) | **Ingestión & Feeder** | Proceso único escritor (`feeder.py`), adaptadores de Binance, Coinbase, Kraken (Spot y Perpetuos), Alpaca y Yahoo Finance. Normalización canónica de velas y leases de salas (`ta:rooms`). |
| [**`02-almacenamiento-tiered-redis-y-websockets.md`**](file:///c:/Users/erick/Downloads/synapse/DOCS/funcionamiento/02-almacenamiento-tiered-redis-y-websockets.md) | **Caché & WebSockets** | Arquitectura en capas de Redis: Hot Tier (3.2 KB gzip) vs History Tier (95.7 KB gzip), Tape Streams, canales Pub/Sub y Socket.IO con control de abuso. |
| [**`03-motor-cuantitativo-e-indicadores-tecnicos.md`**](file:///c:/Users/erick/Downloads/synapse/DOCS/funcionamiento/03-motor-cuantitativo-e-indicadores-tecnicos.md) | **Motor Cuantitativo** | Cálculo algorítmico y fórmulas de los 28 indicadores: EMAs, RSI, MACD, ADX/DMI, TTM Squeeze, Order Blocks, FVGs, VPVR, Pivots, Consenso y Order Flow. |
| [**`04-agente-woody-orquestacion-mtf-y-chat.md`**](file:///c:/Users/erick/Downloads/synapse/DOCS/funcionamiento/04-agente-woody-orquestacion-mtf-y-chat.md) | **Agente Woody v3.0** | Orquestador concurrente multi-timeframe (MTF), matriz de confluencia (-100 a +100), protocolo "Alpha Selectivo", streaming de razonamiento (pensamiento en vivo) y especialización por mercado. |
| [**`05-motor-de-busqueda-y-web-scraping-profundo.md`**](file:///c:/Users/erick/Downloads/synapse/DOCS/funcionamiento/05-motor-de-busqueda-y-web-scraping-profundo.md) | **Web Search & Scraping** | Búsqueda booleana avanzada, motor de lectura profunda y extracción de contenido con BeautifulSoup, conversión a Markdown limpio, descubrimiento de enlaces internos y paginación en chunks. |
| [**`06-motor-de-setups-y-alertas-condicionales.md`**](file:///c:/Users/erick/Downloads/synapse/DOCS/funcionamiento/06-motor-de-setups-y-alertas-condicionales.md) | **Setups & Estrategias** | Validación matemática de $R:R \ge 2.0$, evaluador de reglas condicionales multi-indicador seguro sin `eval`, invalidación temprana por ruptura de estructura y ciclo de vida de órdenes. |
| [**`07-referencia-de-apis-rest-y-sse.md`**](file:///c:/Users/erick/Downloads/synapse/DOCS/funcionamiento/07-referencia-de-apis-rest-y-sse.md) | **APIs & Seguridad** | Catálogo de todos los endpoints REST (`/api/trading`, `/api/chat`, `/api/setups`, `/api/auth`), guard global JWT, revocación por lista negra en Redis y especificación de eventos SSE. |
| [**`08-base-de-datos-persistencia-y-modelos.md`**](file:///c:/Users/erick/Downloads/synapse/DOCS/funcionamiento/08-base-de-datos-persistencia-y-modelos.md) | **PostgreSQL & Esquemas** | Modelo entidad-relación, restricciones `CHECK`, índices optimizados, esquemas JSONB para metadatos y condiciones, y DAOs en Python. |
| [**`09-frontend-dashboard-graficos-y-terminal-woody.md`**](file:///c:/Users/erick/Downloads/synapse/DOCS/funcionamiento/09-frontend-dashboard-graficos-y-terminal-woody.md) | **Frontend Next.js 15** | Integración de TradingView Lightweight Charts sincronizados a 60 FPS, terminal flotante del Agente Woody, acordeón de pensamiento en vivo y tarjetas interactivas de setups y scraping. |
| [**`10-microestructura-sesiones-derivados-y-gestion-activa.md`**](file:///c:/Users/erick/Downloads/synapse/DOCS/funcionamiento/10-microestructura-sesiones-derivados-y-gestion-activa.md) | **Microestructura & Operador** | ATR Wilder, estructura mecánica (HH/HL/BOS/CHoCH), absorción del tape + CVD, anti-FOMO cuantitativo, sesiones DST-correctas con killzones y niveles de sesión, derivados en vivo (OI/funding/liquidaciones estimadas), régimen cuantitativo con pesos MTF adaptativos, jerarquía de 3 capas con veto por contradicción, R:R neto de costos reales y gestión activa (BE, parciales, trailing, TP2). |
| [**`11-capa-ejecucion-kraken.md`**](file:///c:/Users/erick/Downloads/synapse/DOCS/funcionamiento/11-capa-ejecucion-kraken.md) | **Ejecución Kraken** | Cliente privado firmado (HMAC-SHA512) con rate limiting, 11 tools MCP de cuenta (saldos, cartera, órdenes, operaciones, ledger, bots), vista Portafolio de producción con modificar/cancelar órdenes, ejecución automática de setups al ACTIVARSE (nunca al invalidarse), idempotencia, modo simulación, reconciler de órdenes en el worker y auditoría de llamadas. |

---

## 🛠️ Tecnologías y Stack del Sistema

- **Backend**: Python 3.12 / Flask / Flask-SocketIO / Gunicorn / Werkzeug.
- **Frontend**: Next.js 15 (App Router) / React 19 / Tailwind CSS / TradingView Lightweight Charts / Lucide Icons.
- **Almacenamiento en Memoria**: Redis 7+ (Streams, Sorted Sets, Pub/Sub, String Gzip).
- **Persistencia**: PostgreSQL 15+ (JSONB, Triggers, UUIDs nativos, Índices btree).
- **Inteligencia Artificial**: NVIDIA NIM / OpenAI API Spec (Nemotron, Llama 3, DeepSeek R1) con soporte nativo para tool-calling y streaming de pensamientos (`reasoning_content`).
- **Web Scraping**: BeautifulSoup4 / urllib con TLS/SSL hardening y descompresión Gzip/Deflate.
