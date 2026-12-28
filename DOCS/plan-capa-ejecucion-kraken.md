# Plan Profesional — Capa de Ejecución Kraken (MCP · Portafolio · Alertas · Workers)

> **Estado:** Aprobado para implementación por fases.
> **Alcance:** Capas 1–4 de `modulo-capa-de-ejecucion.txt`.
> **Principio rector:** seguir los patrones existentes de Synapse (blueprints Flask,
> submódulos con nombres referentes, MCP-style tools en `services/chat`, Sentinel
> Daemon 24/7, PostgreSQL + Redis, hooks y servicios de API en el frontend).
> **Nada de monolitos:** cada archivo < ~300 líneas, un responsabilidad por módulo.

---

## 0. Resumen Ejecutivo

Synapse hoy es una plataforma de **análisis** (feed Redis → indicadores → Woody AI →
setups → alertas). Esta capa de trabajo la convierte en una plataforma de **ejecución**:

1. **Capa 1 — Ejecución API Kraken + MCP:** cliente REST privado de Kraken
   (firmado HMAC-SHA512) en un nuevo paquete `services/kraken_execution/`, expuesto al
   modelo Woody como herramientas MCP (saldos, posiciones, órdenes, cartera, órdenes
   cerradas, operaciones, ledger, bots) con el mismo patrón que
   `tools_setups.py` / `tools_sandbox.py`.
2. **Capa 2 — Portafolio (producción):** la vista "Portafolio Demo" pasa a llamarse
   **"Portafolio"** (ya renombrada) y se alimenta de datos reales de Kraken vía un
   nuevo blueprint `/api/portfolio/*`, con pestañas para saldos, posiciones, órdenes
   abiertas/cerradas, operaciones, ledger y bots, y acciones de **modificar/cerrar
   órdenes**.
3. **Capa 3 — Centro de Alertas Setup + Ejecución:** los setups del CENTRO DE ALERTAS
   SETUP ganan `order_type` (limit/market), `quantity` y `execution_enabled`. Regla de
   oro: **solo se envía a Kraken cuando el setup pasa a `ACTIVATED`** (con o sin
   condiciones); si pasa a `INVALIDATED`/`CANCELLED`, **no se envía nada**. Todo lo
   enviado aparece en la vista Portafolio.
4. **Capa 4 — Arquitectura modular, workers y planificación:** integración con el
   `workers/main_worker.py` (ciclo Sentinel + nuevo job de reconciliación), tablas
   nuevas en PostgreSQL (`execution_orders`, `execution_bots`, `kraken_audit_log`),
   eventos Socket.IO para actualizaciones en vivo y suite de pruebas.

**Variable de entorno:** `KRAKENAPI=` (API key) + `KRAKENAPI_SECRET=` (secret de
firma) + `KRAKEN_EXECUTION_ENABLED=false` (interruptor maestro) ya agregadas a
`backend/.env` y `backend/.env.example`.

---

## 1. Análisis de la Arquitectura Actual (contexto obtenido)

### 1.1 Capas existentes y patrones a replicar

| Capa | Ubicación | Patrón a seguir |
| :-- | :-- | :-- |
| Rutas REST | `backend/controllers/routes_*.py` | Blueprint + `init_*_routes(fn)` para inyección de dependencias (evita imports circulares) + guard JWT global en `app.py` |
| Lógica de negocio | `backend/services/<dominio>/` | Submódulos con nombres referentes (`setup_engine.py`, `condition_evaluator.py`, `sentinel_daemon.py`) + `__init__.py` que re-exporta API pública |
| Tools MCP del modelo | `backend/services/chat/` | Esquemas en `config.py` (`CHAT_TOOLS`), handlers en `tools_setups.py`/`tools_sandbox.py`, dispatch en `tools.py::run_tool_call`, pensamientos/eventos en `stream.py`, bloque de capacidades en `prompt.py` |
| Persistencia | `backend/database/` | `schema.sql` con migraciones seguras (`IF NOT EXISTS` / `DO $$`) + DAO por tabla (`setups_store.py`) con `psycopg` + `dict_row` |
| Workers | `backend/workers/` | `main_worker.py` (loop 1s) → `sentinel_job.py` / `backtest_job.py`; contenedor `worker` en `docker-compose.yml` |
| Daemon in-app | `services/setups/sentinel_daemon.py` | hilo daemon + singleton `start/stop/get` (fallback cuando no hay worker separado) |
| Frontend | `frontend/components/<dominio>/`, `frontend/services/api/` | `ENDPOINTS` centralizado, `httpClient.js` con JWT/auto-refresh, hooks `use*.js` + componentes modulares + modales |
| Real-time | `common/sockets.py` + `useTradingSocket.js` | rooms por sala, eventos `trading_setup_alert` / `trading_setup_update` ya emitidos por el Sentinel |

### 1.2 Flujo actual de setups (punto de anclaje de la Capa 3)

```
SetupFormModal (UI) ──POST /api/setups──► routes_setups.py
        │                                      │
        │                                      ▼
        │                          setup_service.create_trading_setup()
        │                                      │  (valida niveles, métricas R:R,
        │                                      ▼   resolve_setup_market_context)
        │                          setups_store.create_setup()  [PostgreSQL]
        │
        ├──► Sentinel (worker o daemon in-app, cada 5s)
        │        evaluate_setup_lifecycle():
        │          PENDING ──precio en zona + condiciones OK──► ACTIVATED  🔔
        │          PENDING ──SL alcanzado / condiciones fallidas──► INVALIDATED
        │          ACTIVATED ──TP/SL/gestión──► CLOSED (WIN_T1/WIN_T2/STOPPED_OUT)
        │        emite socket.io: trading_setup_alert + trading_setup_update
        │
        └──► useSetups.js (polling 10s + evento socket) → SetupsModal / SetupActivationDialog
```

**Punto de inserción exacto:** `evaluate_setup_lifecycle()` en
`services/setups/setup_engine.py` es el único lugar donde un setup cambia a
`ACTIVATED` o `INVALIDATED`. La ejecución se engancha ahí (vía hook post-transición),
no en la UI ni en el modelo. Esto garantiza la regla del usuario:
**activado → envía; invalidado → no envía.**

### 1.3 Activos y mercados permitidos (restricción de la Capa 3)

Whitelist canónica ya existente en `backend/common/cache.py`:

- `CRYPTO_SYMBOLS` = BTCUSDT, ETHUSDT, SOLUSDT, PEPEUSDT, BNBUSDT, DOGEUSDT, XRPUSDT, SHIBUSDT
- `CRYPTO_PERP_SYMBOLS` = BTC-PERP … PEPE-PERP (8)
- `STOCK_SYMBOLS` = AAPL … EURUSD=X (14)

Kraken spot ya tiene mapeo de símbolos en `services/data_fetchers/kraken.py`
(`kraken_pair`, `KRAKEN_WS_PAIRS`: XBT/USDT, XDG/USDT, PEPEUSD…). Kraken Futures
tiene `KRAKEN_PERP_INSTRUMENTS` (PF_XBTUSD…). **La ejecución solo aceptará símbolos
de estas whitelists** y los mapeará al par de Kraken correspondiente; cualquier otro
símbolo se rechaza con error claro (mismo criterio que `get_trading_cached`).

### 1.4 Lo que NO existe todavía (y hay que construir)

- ❌ Cliente REST **privado/autenticado** de Kraken (hoy solo hay market data público).
- ❌ Blueprint `/api/portfolio/*`.
- ❌ Tablas de ejecución (`execution_orders`, bots, auditoría).
- ❌ Tools MCP de Kraken + esquemas + bloque de prompt.
- ❌ Job de reconciliación de órdenes en el worker.

---

## 2. Diseño Modular — Árbol de Archivos Propuesto

```
backend/
├── services/
│   └── kraken_execution/                 ← CAPA 1 (nuevo paquete)
│       ├── __init__.py                   # re-exporta API pública
│       ├── kraken_signer.py              # firma HMAC-SHA512 + nonce + headers API
│       ├── kraken_client.py              # sesión HTTP con reintentos/rate-limit/circuit-breaker
│       │                                 #   (sigue el patrón de data_fetchers/http_client.py)
│       ├── kraken_account.py             # Balance, BalanceEx (equity/cartera), TradeBalance
│       ├── kraken_orders.py              # OpenOrders, OrderInfo (cerradas), AddOrder,
│       │                                 #   EditOrder, CancelOrder, CancelAll, QueryOrders
│       ├── kraken_trades.py              # TradesHistory (operaciones), LedgersEntries
│       ├── kraken_pairs.py               # whitelist + mapeo símbolo canónico ↔ par Kraken
│       │                                 #   (reusa kraken_pair / KRAKEN_PERP_INSTRUMENTS)
│       ├── kraken_errors.py              # normalización de errores EAPI:* y rate limits
│       └── kraken_config.py              # lectura KRAKENAPI / KRAKENAPI_SECRET / flag maestro
│
├── services/
│   └── execution/                        ← CAPA 3 (nuevo paquete)
│       ├── __init__.py
│       ├── execution_service.py          # orquesta: setup ACTIVATED → plan → Kraken → registro
│       ├── order_planner.py              # construye payloads Kraken desde el setup
│       │                                 #   (limit: entry+SL+TP+cantidad; market: entrada sola)
│       ├── execution_guard.py            # reglas de seguridad: flag maestro, whitelist,
│       │                                 #   max_risk_percent, idempotencia, dry-run
│       ├── execution_reconciler.py       # sincroniza estado órdenes Kraken ↔ DB ↔ setups
│       └── bot_registry.py               # registro de "bots" (automatizaciones activas)
│
├── services/chat/
│   ├── tools_kraken.py                   ← CAPA 1 (nuevo): handlers MCP de Kraken
│   ├── config.py                         # + KRAKEN_TOOLS (esquemas) y merge en CHAT_TOOLS
│   ├── tools.py                          # + dispatch de las nuevas tools en run_tool_call
│   ├── stream.py                         # + pensamientos/eventos SSE de las tools Kraken
│   └── prompt.py                         # + bloque "KRAKEN EXECUTION CAPABILITY (MCP)"
│
├── controllers/
│   └── routes_portfolio.py               ← CAPA 2 (nuevo): /api/portfolio/*
│
├── database/
│   ├── schema.sql                        # + tablas execution_orders, execution_bots,
│   │                                     #   kraken_audit_log (migraciones seguras)
│   ├── execution_store.py                ← nuevo DAO (patrón setups_store.py)
│   └── bots_store.py                     ← nuevo DAO
│
├── workers/
│   ├── sentinel_job.py                   # + hook post-ACTIVATED → execution_service
│   ├── reconcile_job.py                  ← nuevo: job de reconciliación de órdenes
│   └── main_worker.py                    # + ciclo del reconciler (intervalo configurable)
│
└── .env / .env.example                   # KRAKENAPI, KRAKENAPI_SECRET,
                                          # KRAKEN_EXECUTION_ENABLED  ✅ YA AGREGADOS

frontend/
├── services/api/
│   ├── endpoints.js                      # + bloque "Portfolio endpoints"
│   └── portfolioApi.js                   ← nuevo: fetch/modify/cancel de órdenes, saldos, etc.
├── components/
│   └── portfolio/                        ← CAPA 2 (nuevo, reemplaza modales demo)
│       ├── PortfolioModal.jsx            # orquestador (tabs) — se mueve/ensambla desde
│       │                                 #   dashboard-sidebar/modals
│       ├── tabs/BalancesTab.jsx
│       ├── tabs/PositionsTab.jsx
│       ├── tabs/OpenOrdersTab.jsx        # + acciones Modificar / Cancelar / Cerrar
│       ├── tabs/ClosedOrdersTab.jsx
│       ├── tabs/TradesTab.jsx
│       ├── tabs/LedgerTab.jsx
│       ├── tabs/BotsTab.jsx
│       ├── OrderEditDialog.jsx           # modificar orden (precio/cantidad)
│       └── usePortfolio.js               # hook de datos + eventos socket
├── components/dashboard-sidebar/
│   ├── components/SidebarToolsNav.jsx    # ✅ "Portafolio" (Demo quitado)
│   └── hooks/useDemoPortfolio.js         # se elimina al migrar a usePortfolio(real)
└── components/setups/
    ├── SetupFormModal.jsx                # + order_type, quantity, execution_enabled
    ├── SetupsTable.jsx                   # + badge de ejecución (enviada / pendiente)
    └── useSetups.js                      # + detección de eventos kr_order_update
```

---

## 3. Capa 1 — Ejecución API Kraken + Integración MCP

### 3.1 Cliente privado (`services/kraken_execution/`)

- **`kraken_config.py`**: lee `KRAKENAPI`, `KRAKENAPI_SECRET`, `KRAKEN_EXECUTION_ENABLED`.
  Si falta la key/secret o el flag está en `false`, el cliente opera en **modo simulación**
  (registra la intención en `kraken_audit_log` y devuelve un txid sintético) — nunca lanza
  órdenes reales sin flag explícito.
- **`kraken_signer.py`**: firma estándar Kraken (`API-Sign`, `API-Key`, `nonce`);
  base `https://api.kraken.com/0/private`.
- **`kraken_client.py`**: `requests.Session` + reintentos con backoff + circuit breaker
  (clon del patrón de `services/data_fetchers/http_client.py`, adaptado a POST privado).
  Timeout 10s, max 2 reintentos solo para 429/5xx.
- **Módulos de dominio** (uno por familia de endpoints, < 250 líneas c/u):

| Módulo | Funciones | Permisos de API usados |
| :-- | :-- | :-- |
| `kraken_account.py` | `get_balances()`, `get_equity()` (cartera), `get_trade_balance()` | Query Funds |
| `kraken_orders.py` | `get_open_orders()`, `get_closed_orders()`, `add_order()`, `edit_order()`, `cancel_order()`, `cancel_all()` | Create & Modify Orders, Cancel & Close Orders, Query Open/Closed Orders |
| `kraken_trades.py` | `get_trades_history()`, `get_ledger_entries()` | Query Entries Ledger, Query Trades |
| `kraken_pairs.py` | `resolve_kraken_pair(symbol, market)`, `is_tradable(symbol, market)` | (mapeo local + Asset Info opcional) |
| `kraken_bots.py`* | registro interno de bots (ver 3.4) | — |

\* **Nota honesta sobre "bots":** la API pública de Kraken **no expone un endpoint de
bots**. Los "bots" del Portafolio se implementan como **registro interno en PostgreSQL**
(`execution_bots`): cada automatización creada desde un setup con `execution_enabled`
(es el Sentinel ejecutándolo 24/7) se registra como bot con su estado, símbolo, estrategia
y enlace al setup/órdenes. La UI los muestra como "Bots" y el modelo puede consultarlos
vía MCP. Si en el futuro Kraken expone algo, se añade el adaptador sin tocar el resto.

- **Depósito/retiro/transferencia/direcciones**: los permisos de fondos existen en la key,
  pero **no se exponen** en esta fase (fuera del flujo de setups y con riesgo operativo
  alto). Quedan documentados como fase opcional `kraken_funds.py` con doble confirmación.

### 3.2 Tools MCP para el modelo (patrón `tools_setups.py`)

Nuevo `services/chat/tools_kraken.py` con handlers `(args, owner_id) -> (result, meta)`:

| Tool MCP | Descripción |
| :-- | :-- |
| `kraken_get_balances` | Saldos de la cuenta (Query Funds) |
| `kraken_get_portfolio` | Cartera/equity consolidado + posiciones abiertas |
| `kraken_get_open_orders` | Órdenes abiertas (filtro symbol/op) |
| `kraken_get_closed_orders` | Órdenes cerradas/históricas |
| `kraken_get_trades` | Operaciones ejecutadas (TradesHistory) |
| `kraken_get_ledger` | Entradas del libro mayor |
| `kraken_get_bots` | Bots/automatizaciones activas del usuario |
| `kraken_cancel_order` | Cancelar orden abierta (txid) |
| `kraken_edit_order` | Modificar precio/cantidad de orden abierta |
| `kraken_place_order` | **Solo bajo confirmación explícita del usuario** (ver guard) |

Integración (siguiendo el patrón exacto de las tools de setups):

1. **`config.py`**: lista `KRAKEN_TOOLS` con esquemas JSON; se concatena:
   `CHAT_TOOLS = BASE_CHAT_TOOLS + KRAKEN_TOOLS` (refactor mínimo: renombrar la lista
   actual a `BASE_CHAT_TOOLS` y componer).
2. **`tools.py`**: ramas `elif fn_name == "kraken_*": result, meta = handle_...(args, owner_id=owner_id)`
   dentro de `run_tool_call`.
3. **`stream.py`**: pensamientos (`[🏦 Consultando saldos en Kraken vía MCP]`) y eventos
   `{"type": "tool", "tool": "kraken_get_balances", ...}` para la UI del chat.
4. **`prompt.py`**: bloque `=== KRAKEN EXECUTION CAPABILITY (MCP) ===` explicando:
   - Qué puede consultar libremente (saldos, órdenes, operaciones, ledger, bots, cartera).
   - Que **jamás** llame `kraken_place_order` / `kraken_cancel_order` / `kraken_edit_order`
     sin que el usuario lo haya pedido explícitamente en esa conversación.
   - Que la ejecución automática de setups NO pasa por el modelo: la hace el Sentinel
     (evita que el LLM sea el punto de fallo de dinero real).
5. **Telemetría/auditoría**: cada llamada privada escribe en `kraken_audit_log`
   (tool, owner, endpoint, timestamp, éxito, error) — mismo espíritu que `tools_used`.

### 3.3 Seguridad de la Capa 1

- La key/secret **solo viven en el backend** (env). El frontend nunca habla con Kraken.
- Guard JWT ya cubre `/api/portfolio/*` (guard global en `app.py`).
- `kraken_place_order` desde MCP exige `confirm_token` de dos pasos (el modelo primero
  llama `kraken_preview_order`, el usuario confirma en UI, y solo entonces se ejecuta).
  Fase 2 de esta capa; la fase 1 es solo lectura + cancel/edit con auditoría.
- Rate limiting propio del cliente (Kraken: 15 calls/s por key; el cliente limita a ~10).

### 3.4 Registro de bots (`execution_bots`)

```sql
CREATE TABLE IF NOT EXISTS execution_bots (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id UUID NOT NULL REFERENCES users(id),
    setup_id UUID REFERENCES trading_setups(id),
    name TEXT NOT NULL,
    symbol TEXT NOT NULL,
    market TEXT NOT NULL CHECK (market IN ('crypto','crypto_perp')),
    strategy TEXT NOT NULL DEFAULT 'setup_auto_execution',
    status TEXT NOT NULL DEFAULT 'ACTIVE'
        CHECK (status IN ('ACTIVE','PAUSED','STOPPED','ERROR')),
    config JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS execution_bots_owner_idx ON execution_bots (owner_id, status);
```

Un bot se crea automáticamente cuando un setup se guarda con `execution_enabled=true`
(y se puede pausar/detener desde la pestaña Bots del Portafolio).

---

## 4. Capa 2 — Vista Portafolio (Producción)

### 4.1 Backend: blueprint `/api/portfolio`

Nuevo `controllers/routes_portfolio.py` (patrón `routes_setups.py`, inyección de
`init_portfolio_routes()` desde `app.py`):

| Endpoint | Método | Descripción |
| :-- | :-- | :-- |
| `/api/portfolio/balances` | GET | Saldos por activo (Balance) |
| `/api/portfolio/summary` | GET | Cartera: equity + P&L 24h + posiciones resumidas |
| `/api/portfolio/positions` | GET | Posiciones abiertas |
| `/api/portfolio/orders/open` | GET | Órdenes abiertas |
| `/api/portfolio/orders/closed` | GET | Órdenes cerradas (QueryOrders CLOSED) |
| `/api/portfolio/orders/<txid>` | PATCH | Modificar orden (precio/cantidad) → `edit_order` |
| `/api/portfolio/orders/<txid>` | DELETE | Cancelar/cerrar orden → `cancel_order` |
| `/api/portfolio/trades` | GET | Operaciones (TradesHistory) |
| `/api/portfolio/ledger` | GET | Entradas del libro mayor |
| `/api/portfolio/bots` | GET/POST/PATCH | Registro de bots (listar/crear/pausar) |

Todas las rutas pasan por el guard JWT global; el `owner_id` se resuelve como en
`routes_setups.py::_get_current_user_id`.

### 4.2 Frontend: componentes modulares

- `components/portfolio/` con un tab por recurso (lista de la sección 2). Cada tab es
  un componente pequeño (< 200 líneas) que consume `usePortfolio`.
- `usePortfolio.js`: carga inicial + suscripción socket a `kr_order_update` /
  `kr_balance_update` (emitidos por el reconciler y por las tools MCP) + refresh
  manual. Reemplaza a `useDemoPortfolio` (que se elimina).
- **OpenOrdersTab** con acciones por fila: ✏️ Modificar (abre `OrderEditDialog`),
  ❌ Cancelar (confirmación + `DELETE`). Estas acciones hits a `/api/portfolio/orders/*`.
- Sidebar: el botón ya dice **"Portafolio"**; el badge `+$1.2k` se reemplaza por el
  P&L real de `/summary` (o se oculta si no hay datos).
- El modal actual (`dashboard-sidebar/modals/PortfolioModal.jsx`) se delega al nuevo
  orquestador `components/portfolio/PortfolioModal.jsx` (mantiene el ancho/estilo
  `max-w-6xl` tipo SetupsModal porque ahora tiene 7 pestañas).

---

## 5. Capa 3 — Centro de Alertas Setup + Lógica de Ejecución

### 5.1 Extensión del modelo de datos (`trading_setups`)

Migración segura (patrón `DO $$ ... IF NOT EXISTS` ya usado en `schema.sql`):

```sql
ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS order_type TEXT
    NOT NULL DEFAULT 'limit' CHECK (order_type IN ('limit','market'));
ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS quantity DOUBLE PRECISION;
ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS execution_enabled BOOLEAN
    NOT NULL DEFAULT FALSE;
ALTER TABLE trading_setups ADD COLUMN IF NOT EXISTS execution_state JSONB
    NOT NULL DEFAULT '{}'::jsonb;   -- {status, kraken_txids[], sent_at, error}
```

`setups_store.py` añade las columnas al `INSERT/UPDATE/serialize` (mismo mecanismo de
`_ensure_setup_columns`).

### 5.2 UI del CENTRO DE ALERTAS SETUP (`SetupFormModal.jsx`)

Nuevos campos (solo visibles cuando `market` es crypto/crypto_perp, porque la ejecución
es Kraken):

- **Tipo de orden:** `Límite` (por defecto) | `Mercado`.
- **Cantidad del trade:** unidades del activo (o `risk_amount` → sizing automático con
  `metrics.position_size_units` si el usuario deja vacío).
- **Ejecución automática:** toggle "Enviar a Kraken al activarse" (`execution_enabled`).
- Validación: símbolo ∈ whitelist de la app **y** par tradable en Kraken
  (`kraken_pairs.is_tradable`); si no, error de formulario.
- `SetupsTable.jsx`: badge nuevo "🤖 Auto-exec" + enlace al estado de ejecución
  (`execution_state`) y a la orden en el Portafolio.

### 5.3 Regla de ejecución (el corazón del pedido)

```
                    ┌────────────────────────────────────────────┐
                    │  evaluate_setup_lifecycle (setup_engine)   │
                    └───────────────┬────────────────────────────┘
                                    │ transición de estado
              ┌─────────────────────┼─────────────────────┐
              ▼                     ▼                     ▼
        ACTIVATED            INVALIDATED / CANCELLED     CLOSED
              │                     │                     │
              ▼                     ▼                     ▼
  ┌───────────────────────┐   NO SE ENVÍA NADA    (gestión de posición
  │ execution_service.    │   (queda registrado    ya ejecutada: el
  │ on_setup_activated()  │    el motivo)          reconciler cierra
  │  1. guard: flag       │                          el bot/estado)
  │     maestro ON        │
  │  2. guard: whitelist  │
  │  3. guard: idempotencia│
  │     (execution_state  │
  │      .sent_at == null)│
  │  4. order_planner →   │
  │     payload Kraken    │
  │  5. kraken_orders.    │
  │     add_order(...)    │
  │  6. execution_store   │
  │     .record(...)      │
  │  7. socket: kr_order_ │
  │     created           │
  └───────────────────────┘
```

- **Setup sin condiciones:** `cond_eval["passed"]` es trivialmente true (0 condiciones),
  así que al tocar la zona de entrada → `ACTIVATED` → se envía. ✔ (exactamente lo pedido)
- **Setup con condiciones:** se envía solo si todas se cumplen en el momento de
  activación. ✔
- **Invalidado:** `INVALIDATED`/`CANCELLED` → nada sale a Kraken; se guarda
  `execution_state = {status: "skipped_invalidated", reason}` para trazabilidad. ✔
- **Idempotencia:** clave `setup_id` + flag `sent_at`; un setup activado nunca envía
  dos veces (el Sentinel corre cada 5s y puede re-evaluar).
- **Modo simulación:** con `KRAKEN_EXECUTION_ENABLED=false` se registra la orden como
  `SIMULATED` en `execution_orders` y aparece en el Portafolio con badge "SIM" — permite
  probar todo el flujo sin dinero real.

### 5.4 Order planner (limit vs market)

- **Límite (lo normal):** orden principal `limit` en `entry_price` con la cantidad;
  SL y TP se envían como órdenes condicionales de Kraken:
  - LONG: `stop-loss` (sell, `stop_price=SL`) + `take-profit` (sell, `limit_price=TP`)
    con `deferred=True` (se activan al ejecutarse la entrada).
  - SHORT: espejo en buy.
  - Si Kraken rechaza los condicionales (p. ej. par sin soporte), fallback: registrar
    SL/TP como vigilancia interna del reconciler (close a mercado al tocar nivel) y
    avisar en `execution_state.warnings`.
- **Mercado:** `market` order en la dirección del setup con la cantidad; SL/TP
  condicionales igual que arriba.
- **Cantidad:** `quantity` explícita del formulario, o `position_size_units` calculado
  desde `risk_amount / |entry − SL|` (ya existe en `calculate_setup_metrics`).

### 5.5 Tabla `execution_orders`

```sql
CREATE TABLE IF NOT EXISTS execution_orders (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id UUID NOT NULL REFERENCES users(id),
    setup_id UUID REFERENCES trading_setups(id),
    bot_id UUID REFERENCES execution_bots(id),
    symbol TEXT NOT NULL,
    market TEXT NOT NULL,
    kraken_pair TEXT NOT NULL,
    direction TEXT NOT NULL CHECK (direction IN ('LONG','SHORT')),
    order_type TEXT NOT NULL CHECK (order_type IN ('limit','market')),
    quantity DOUBLE PRECISION NOT NULL,
    entry_price DOUBLE PRECISION,
    stop_loss DOUBLE PRECISION,
    take_profit DOUBLE PRECISION,
    status TEXT NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('SIMULATED','PENDING','OPEN','FILLED',
                          'PARTIALLY_FILLED','CANCELED','EXPIRED','ERROR')),
    kraken_txid TEXT,                  -- txid de la orden principal
    kraken_related_txids JSONB NOT NULL DEFAULT '[]'::jsonb,  -- SL/TP condicionales
    avg_fill_price DOUBLE PRECISION,
    error TEXT,
    sent_at TIMESTAMPTZ,
    filled_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS execution_orders_owner_status_idx
    ON execution_orders (owner_id, status);
CREATE INDEX IF NOT EXISTS execution_orders_setup_idx ON execution_orders (setup_id);
CREATE UNIQUE INDEX IF NOT EXISTS execution_orders_setup_unique
    ON execution_orders (setup_id) WHERE setup_id IS NOT NULL;  -- idempotencia
```

### 5.6 Eventos en tiempo real

Nuevos eventos Socket.IO (mismo canal que `trading_setup_alert`):

- `kr_order_created` — orden enviada a Kraken (llega a `usePortfolio` y `useSetups`).
- `kr_order_update` — cambio de estado (OPEN→FILLED, cancelada, etc.).
- `kr_balance_update` — saldos/cartera refrescados.

El `SetupActivationDialog` muestra además "Orden enviada a Kraken ✅ (txid …)" cuando
`execution_state.status == 'sent'`.

---

## 6. Capa 4 — Workers, Reconciliación y Planificación

### 6.1 Integración con workers existentes

- **`workers/sentinel_job.py`**: después de `evaluate_setup_lifecycle`, si
  `state_changed and new_status == 'ACTIVATED'` → llama
  `execution_service.on_setup_activated(setup)` (try/except aislado: un fallo de
  ejecución NUNCA tumbar el ciclo Sentinel).
- **`services/setups/sentinel_daemon.py`** (daemon in-app, fallback sin worker): mismo
  hook en `evaluate_once()` para paridad de comportamiento.
- **Nuevo `workers/reconcile_job.py`** + ciclo en `main_worker.py` (intervalo
  `KRAKEN_RECONCILE_INTERVAL_SECONDS`, default 15s):
  1. Lee `execution_orders` en estado PENDING/OPEN/PARTIALLY_FILLED.
  2. Consulta `OrderInfo`/`QueryOrders` en Kraken (batch).
  3. Actualiza status, `avg_fill_price`, `filled_at`; emite `kr_order_update`.
  4. Cuando la orden principal queda FILLED y los condicionales SL/TP están vivos,
     marca el bot `ACTIVE`; si el setup cierra por TP/SL en el engine, cierra los
     condicionales restantes (`cancel_order`) y marca el bot `STOPPED`.
  5. Reintenta con backoff las órdenes en ERROR (máx. 3, luego flag para revisión
     manual en la UI).

### 6.2 Variables de entorno nuevas (además de las ya agregadas)

```
KRAKEN_RECONCILE_INTERVAL_SECONDS=15
KRAKEN_ORDER_TIMEOUT_SECONDS=30      # tiempo máx. para que una limit quede OPEN
```

### 6.3 Fases de implementación (orden sugerido)

| Fase | Entrega | Archivos clave | Criterio de aceptación |
| :-- | :-- | :-- | :-- |
| **F0** | Esqueleto + config | `kraken_execution/kraken_config.py`, `kraken_signer.py`, `kraken_client.py`, `.env` ✅ | Unit test de firma contra vector oficial Kraken; cliente en dry-run no lanza HTTP |
| **F1** | Lectura cuenta (MCP + REST) | `kraken_account.py`, `kraken_orders.py`, `kraken_trades.py`, `tools_kraken.py`, esquemas en `config.py`, dispatch en `tools.py`, eventos en `stream.py`, bloque en `prompt.py`, `routes_portfolio.py` (GETs) | Woody responde "¿cuáles son mis saldos/órdenes?" con datos reales; `/api/portfolio/*` GET 200 con JWT |
| **F2** | Portafolio UI | `components/portfolio/*`, `portfolioApi.js`, `usePortfolio.js`, eliminación de `useDemoPortfolio` | 7 pestañas con datos reales; modificar/cancelar orden funciona end-to-end |
| **F3** | Ejecución de setups | migración `trading_setups`, `SetupFormModal`, `execution_service.py`, `order_planner.py`, `execution_guard.py`, `execution_store.py`, hook en `sentinel_job.py` + `sentinel_daemon.py` | Setup sin condiciones activado → orden SIMULATED/real en Portafolio; invalidado → nada enviado (test con mock) |
| **F4** | Reconciliación + bots | `reconcile_job.py`, `main_worker.py`, `bot_registry.py`, pestaña Bots, eventos socket | Órdenes cambian a FILLED solas; bots se pausan/al	canizan con el ciclo de vida del setup |
| **F5** | Hardening | rate limiting, auditoría completa, tests de integración con mock de Kraken, docs `DOCS/funcionamiento/11-capa-ejecucion-kraken.md` | Suite `backend/tests/test_kraken_execution.py` + `test_execution_flow.py` en verde |

### 6.4 Plan de pruebas

- `backend/tests/test_kraken_signer.py` — firma HMAC contra vectores oficiales.
- `backend/tests/test_kraken_execution.py` — cliente con `requests` mockeado:
  balances, add_order (limit/market), cancel, edit, errores EAPI.
- `backend/tests/test_execution_flow.py` — el flujo clave del usuario:
  - setup **sin condiciones** + `execution_enabled` → activado → 1 orden enviada;
  - setup **invalidado** → 0 órdenes;
  - re-evaluación del Sentinel → no duplica (idempotencia);
  - flag maestro `false` → nada sale (SIMULATED).
- `frontend/tests/portfolio.test.tsx` — tabs + acciones de orden con API mockeada.
- Prueba manual de humo con key real en cuenta demo/pequeña antes de F5.

### 6.5 Riesgos y mitigaciones

| Riesgo | Mitigación |
| :-- | :-- |
| Dinero real saliendo por bug | Flag maestro `KRAKEN_EXECUTION_ENABLED=false` por defecto + modo simulación + índice único de idempotencia + límite `max_risk_percent` del perfil del usuario aplicado en `execution_guard` |
| Doble envío (Sentinel 5s + daemon + worker) | Unique index por `setup_id` + check `sent_at` + lock por setup en `execution_service` |
| Órfanas SL/TP en Kraken | Reconciler cierra condicionales cuando el setup cierra; alerta en UI si quedan vivas > N min |
| Rate limit de Kraken | Cliente con limiter token-bucket (~10 req/s) + backoff |
| Key filtrada | Solo backend, nunca en frontend/logs; auditoría en `kraken_audit_log`; recomendación de IP-whitelist en Kraken |
| Símbolos no tradables | Whitelist doble: `common/cache.py` + `kraken_pairs.is_tradable` (Asset Info) |

---

## 7. Qué ya quedó hecho en esta sesión

1. ✅ `KRAKENAPI=`, `KRAKENAPI_SECRET=`, `KRAKEN_EXECUTION_ENABLED=false` agregados a
   `backend/.env` y `backend/.env.example`.
2. ✅ "Portafolio Demo" → **"Portafolio"** en `SidebarToolsNav.jsx` (botón + tooltip) y
   en el header de `PortfolioModal.jsx` (incluye comentarios/docstrings actualizados).

Siguiente paso inmediato sugerido: **Fase 0 + Fase 1** (cliente firmado + tools MCP de
lectura), que desbloquean ver datos reales en el chat y en la vista Portafolio sin
tocar todavía la ejecución de dinero real.
