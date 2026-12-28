# Capa de Ejecución Kraken: MCP, Portafolio y Ejecución Automática de Setups

Este documento describe la capa de **ejecución** de Synapse: la integración con la
API privada de Kraken, la vista **Portafolio** (producción) y la ejecución automática
de Trading Setups desde el **CENTRO DE ALERTAS SETUP**. Complementa a
[`06-motor-de-setups-y-alertas-condicionales.md`](06-motor-de-setups-y-alertas-condicionales.md).

---

## 1. Visión General

Synapse pasó de ser una plataforma de **análisis** (feed → indicadores → Woody AI →
setups → alertas) a una plataforma de **ejecución**, con estas reglas de oro:

1. **Solo se ejecuta lo activado.** Una orden sale hacia Kraken únicamente cuando un
   setup pasa a `ACTIVATED` (precio en zona de entrada + condiciones cumplidas, o sin
   condiciones). Si el setup pasa a `INVALIDATED`/`CANCELLED`, **no se envía nada**.
2. **Las credenciales nunca salen del backend.** El frontend habla exclusivamente con
   `/api/portfolio/*`; Kraken solo recibe llamadas firmadas desde `services/kraken_execution/`.
3. **Ejecución consciente del venue.** El **spot** se opera con la API de Kraken Spot
   (`KRAKENAPI` / `KRAKENAPI_SECRET`); los **perpetuos** con la API de Kraken Futures /
   Derivatives (`KRAKENAPIPFUTUROS` / `KRAKENAPIPFUTUROS_SECRET`), que es una clave y una
   firma DISTINTAS. Cada setup declara su mercado, margen y apalancamiento, y la capa de
   ejecución enruta al venue correspondiente.
4. **Pausa global, no simulación.** No existe modo simulación: `KRAKEN_EXECUTION_ENABLED=false`
   detiene los envíos (registrando el motivo) y `true` (valor por defecto) ejecuta real.
   Una orden o es real o no se envía.

```mermaid
flowchart LR
    subgraph SETUPS ["CENTRO DE ALERTAS SETUP"]
        F[SetupFormModal<br/>order_type · quantity · margen · leverage]
    end
    subgraph ENGINE ["Motor de Setups"]
        E[evaluate_setup_lifecycle]
    end
    subgraph EXEC ["services/execution"]
        G[execution_guard]
        P[order_planner]
        S[execution_service]
        R[execution_reconciler]
    end
    subgraph KRAKEN ["services/kraken_execution (enrutado por mercado)"]
        CS[kraken_client · SPOT]
        CF[kraken_futures_client · PERPETUOS]
    end
    subgraph UI ["Frontend"]
        PM[PortafolioModal<br/>8 pestañas]
        AD[SetupActivationDialog]
    end

    F -->|POST /api/setups| E
    E -->|ACTIVATED| S
    E -->|INVALIDATED| X[no se envía nada]
    S --> G --> P
    P -->|crypto| CS
    P -->|crypto_perp| CF
    S --> PM
    R -->|fills/cancelaciones| PM
    CS -->|kr_order_created / kr_order_update| AD
    CF -->|kr_order_created / kr_order_update| AD
```

---

## 2. Capa 1 — Cliente Privado de Kraken (`services/kraken_execution/`)

| Módulo | Responsabilidad |
| :-- | :-- |
| `kraken_config.py` | Lee credenciales **spot** (`KRAKENAPI`/`KRAKENAPI_SECRET`) y **de futuros** (`KRAKENAPIPFUTUROS`/`KRAKENAPIPFUTUROS_SECRET`), el interruptor maestro `KRAKEN_EXECUTION_ENABLED` (pausa global, default `true`) e intervalos. `is_execution_enabled()` = interruptor; `market_credentials_configured(market)` = credenciales del venue. |
| `kraken_signer.py` | Firma oficial Kraken **spot**: `API-Sign = base64(HMAC_SHA512(secret, path + SHA256(nonce + postdata).digest()))`. Nonce monotónico en el body. |
| `kraken_client.py` | `kraken_private_post(endpoint, fields)`: sesión keep-alive, rate limiting (~10 req/s), reintentos con backoff solo ante 429/5xx/red, timeout 10s. Firma se regenera en cada intento. |
| `kraken_futures_client.py` | **Kraken Futures (perpetuos).** Firma `Authent = base64(HMAC_SHA512(b64decode(secret), SHA256(postData + nonce + path).digest()))` (path sin `/derivatives`). `send_order` (lmt/mkt/stp/take_profit), `cancel_order`, `set_leverage` (leveragepreferences), `get_account`/`get_open_orders`/`get_positions`. Normaliza `sendStatus`. Verificado contra golden vector del SDK python-kraken-sdk. |
| `kraken_errors.py` | `normalize_kraken_response`: extrae `result` del envelope y lanza `KrakenExecutionError(code=...)` con códigos `EAPI:*`. |
| `kraken_pairs.py` | Whitelist por mercado: spot (`CRYPTO_SYMBOLS` → `BTCUSDT→XBTUSDT`, `DOGEUSDT→XDGUSDT`, `PEPEUSDT→PEPEUSD`) y perpetuos (`CRYPTO_PERP_SYMBOLS` → `BTC-PERP→PF_XBTUSD`, vía `KRAKEN_PERP_INSTRUMENTS`). `resolve_kraken_pair(symbol, market)` resuelve el identificador del venue. |
| `kraken_account.py` | `get_balances` (Balance), `get_trade_balance`/`get_portfolio_summary` (TradeBalance: equity, margen, P&L no realizado). |
| `kraken_orders.py` | `get_open_orders`, `get_closed_orders` (OrdersInfo), `add_order`, `edit_order`, `cancel_order`, `cancel_all_orders` + `map_kraken_status`. |
| `kraken_trades.py` | `get_trades_history` (normaliza forma lista/dict) y `get_ledger_entries`. |

### Tools MCP expuestas al modelo (Woody)

Definidas en `services/chat/config.py` (`KRAKEN_TOOLS`, compuestos en `CHAT_TOOLS`),
handlers en `services/chat/tools_kraken.py`, dispatch en `tools.py`, pensamientos y
eventos SSE en `stream.py`, y bloque de capacidades en `prompt.py`:

| Tool | Permiso API | Confirmación |
| :-- | :-- | :-- |
| `kraken_get_balances` / `kraken_get_portfolio` | Query Funds | Libre |
| `kraken_get_open_orders` / `kraken_get_closed_orders` | Query Orders | Libre |
| `kraken_get_trades` / `kraken_get_ledger` | Query Trades / Ledger | Libre |
| `kraken_get_bots` / `kraken_get_executions` | (DB Synapse) | Libre |
| `kraken_cancel_order` / `kraken_edit_order` | Cancel / Modify | Solo a petición explícita |
| `kraken_place_order` | Create Orders | **Dos pasos**: `confirm=true` tras pedirla al usuario |

Cada llamada queda auditada en `kraken_audit_log` (best-effort). **La ejecución
automática de setups NO pasa por el modelo**: la hace el Sentinel mecánicamente.

> **Nota sobre "bots":** Kraken no expone API pública de bots. Los bots de Synapse son
> un registro interno (`execution_bots`): cada setup con `execution_enabled=true` genera
> un bot gestionado 24/7 por el Sentinel, visible en la pestaña Bots del Portafolio.

---

## 2.5 Capa WebSocket — tiempo real (lectura + escritura)

Kraken expone una **WebSocket API privada** (`wss://ws-auth.kraken.com`) que usa la
misma API key pero autenticada con un **token corto de 15 min** obtenido vía REST
`GetWebSocketsToken` (requiere el permiso *Access WebSocket API* de la key). Synapse
la integra en tres módulos nuevos dentro de `services/kraken_execution/`:

| Módulo | Responsabilidad |
| :-- | :-- |
| `kraken_ws_client.py` | `KrakenWsTokenManager` (obtiene/renueva el token) + `KrakenWsClient`: conexión privada persistente (hilo daemon + reconexión con backoff, patrón de `gateways/kraken_stream.py`), suscripción a canales `openOrders`/`ownTrades`, despacho de mensajes y correlación petición/respuesta de trading. |
| `kraken_ws_trading.py` | Escritura en tiempo real: `submit_order` y `cancel_order_router` **prefieren WebSocket** y caen a REST solo ante fallos de *transporte* (no conectado/timeout/red). Un rechazo definitivo de Kraken (saldo insuficiente, par inválido) NO hace fallback. `ws_pair_from_symbol` convierte el símbolo al par con barra (`BTCUSDT` → `XBT/USDT`). |
| `kraken_ws_bridge.py` | `KrakenWsBridge`: retransmite los canales privados hacia Socket.IO (`kr_ws_order_update`, `kr_ws_fill`) y refresca saldos vía REST con debounce (`kr_ws_balances_update`). Singleton `start/stop/get_kraken_ws_bridge`, arrancado en `app.py` solo si hay credenciales. |

### Flujo de lectura en tiempo real

```
Kraken ws-auth ──openOrders/ownTrades──► KrakenWsClient ──handler──► KrakenWsBridge
                                                                         │ Socket.IO
                                                                         ▼
                              kr_ws_order_update / kr_ws_fill / kr_ws_balances_update
                                                                         │
                          usePortfolio (connectAccountEvents) ──debounce 800ms──► recarga
```

El frontend (`tradingSocketClient.js::connectAccountEvents` + `usePortfolio`) se
suscribe a esos eventos y refresca el Portafolio casi al instante (badge **LIVE WS**
en el modal), manteniendo el polling de 10 s como red de seguridad.

### Escritura por WebSocket con fallback

`execution_service` y las rutas del Portafolio usan `submit_order`/`cancel_order_router`:
si el socket está conectado, la orden viaja por `addOrder`/`cancelOrder` (respuesta
`addOrderStatus`/`cancelOrderStatus` con `txid`); si no, o si el fallo es de transporte,
se reintenta automáticamente por REST. La modificación de órdenes sigue por REST
`EditOrder` porque la WebSocket v1 de Kraken no expone enmienda (solo v2 unificada
`amend_order`; `EditOrder` REST está deprecada hasta feb-2027).

### Correctitud del firmador (hallazgo del smoke test en vivo)

El smoke test contra la API real destapó dos fallos en `kraken_signer.py` que las
pruebas unitarias (circulares) no detectaban:
1. El **`nonce` debe viajar en el cuerpo POST** (parámetro obligatorio), no solo en la firma.
2. El mensaje se firma como `urlpath + SHA256(nonce+postdata).digest()` con el SHA256 en
   **bytes crudos** (`.digest()`), nunca en `.hexdigest()`.

Ambos corregidos; `test_kraken_signer.py` ahora contrasta contra una implementación de
referencia del esquema oficial de Kraken y verifica el nonce en el body.

---

## 3. Capa 2 — Vista Portafolio (producción)

"Portafolio Demo" → **"Portafolio"**. Backend: `controllers/routes_portfolio.py`
(blueprint `/api/portfolio`, guard JWT global). Frontend: `components/portfolio/` con
`PortfolioModal` orquestador + 8 pestañas modulares y hook `usePortfolio` (polling 10s,
carga tolerante por recurso):

| Pestaña | Endpoint | Acciones |
| :-- | :-- | :-- |
| Saldos | `GET /balances` | — |
| Posiciones | `GET /positions` (saldos no-stables + precio en vivo + P&L de ejecuciones) | — |
| Órdenes Abiertas | `GET /orders/open` | ✏️ Modificar (`PATCH /orders/<txid>`), ❌ Cancelar (`DELETE`) |
| Órdenes Cerradas | `GET /orders/closed` | — |
| Ejecuciones | `GET /executions` (órdenes Synapse; badge de venue SPOT/PERP y margen·apalancamiento en perpetuos) | — |
| Operaciones | `GET /trades` | — |
| Ledger | `GET /ledger` | — |
| Bots | `GET /bots` | ⏸ Pausar / ▶ Reactivar / ⏹ Detener (`PATCH /bots/<id>`) |

---

## 4. Capa 3 — Ejecución Automática de Setups

### 4.1 Modelo de datos

`trading_setups` ganó: `order_type` ('limit'|'market'), `quantity`, `execution_enabled`,
`execution_state` (JSONB: status, kraken_txid, related_txids, warnings, error),
`leverage` y `margin_usd` (apilan el tamaño en perpetuos).
Nuevas tablas: `execution_orders` (índice único por `setup_id` = idempotencia; columna
`market` distingue venue y `leverage`/`margin_usd` documentan el tamaño del perpetuo),
`execution_bots`, `kraken_audit_log`. Migraciones seguras en `schema.sql` + fallbacks
en `setups_store._ensure_setup_columns` y `chat_store._migrate_setup_columns`. La
migración de `execution_orders` elimina la antigua columna `simulated` y el status
`SIMULATED` (ya no existe modo simulación).

### 4.2 Flujo de ejecución (enrutado por venue)

El único punto de inserción es `setup_engine.evaluate_setup_lifecycle` (ambos
caminos: worker Sentinel y daemon in-app):

- **`ACTIVATED`** → `execution_service.on_setup_activated(setup)`:
  1. `execution_guard`: `execution_enabled`, idempotencia, **interruptor maestro**
     (`KRAKEN_EXECUTION_ENABLED`; si está apagado = pausa global, no se envía nada),
     mercado ejecutable (`crypto` o `crypto_perp`), **credenciales del venue**
     (spot → `KRAKENAPI`; perpetuos → `KRAKENAPIPFUTUROS`), símbolo en whitelist.
  2. `bot_registry.ensure_bot_for_setup` (idempotente).
  3. `order_planner` según mercado:
     - **Spot** (`crypto`): orden principal (limit con `price` / market sin precio) +
       protecciones `stop-loss` y `take-profit` con `expiretm` 24h. Tamaño:
       `quantity` explícita o sizing `risk_amount / |entry − SL|`.
     - **Perpetuos** (`crypto_perp`): `set_leverage` (best-effort) + orden principal
       (`lmt`/`mkt`) + protecciones `stp`/`take_profit` con `reduceOnly`. Tamaño:
       `margin_usd × leverage / entry_price` (o `quantity`/riesgo como fallback).
  4. Envío real al venue (spot → `submit_order` WS/REST; perpetuos → `kraken_futures_client`),
     fila en `execution_orders` con ids reales y evento `kr_order_created`.
- **`INVALIDATED`/`CANCELLED`** → `on_setup_not_executed`: registra el motivo en
  `execution_state` (`skipped_*`) y **no envía nada a Kraken**.
- Lock por setup en proceso + índice único en BD: un setup nunca envía dos veces
  (el Sentinel evalúa cada 5s).

### 4.3 Reconciliación (`workers/reconcile_job.py`)

Ciclo en `workers/main_worker.py` (`KRAKEN_RECONCILE_INTERVAL_SECONDS`, default 15s),
consciente del venue (`row.market`):

1. Órdenes **spot** `PENDING/OPEN/PARTIALLY_FILLED` → consulta `OpenOrders`/`OrdersInfo`;
   actualiza status, `avg_fill_price`, `filled_at` y emite `kr_order_update`.
2. Órdenes **futuros** → consulta `openorders` de Futures; si ya no están abiertas se
   marcan `FILLED` (best-effort; verificar posiciones grandes en Derivatives).
3. Setups en estado terminal → cancela protecciones SL/TP huérfanas (spot o futuros
   según el venue, `protections_closed`) y detiene el bot (`STOPPED`).

---

## 5. Configuración (`backend/.env`)

```bash
# SPOT (api.kraken.com) — firma API-Key + API-Sign
KRAKENAPI=
KRAKENAPI_SECRET=

# PERPETUOS (Kraken Futures / Derivatives) — clave APARTE, firma APIKey + Authent
KRAKENAPIPFUTUROS=
KRAKENAPIPFUTUROS_SECRET=

# Interruptor maestro: true = ejecución real (default) · false = pausa global (no simula)
KRAKEN_EXECUTION_ENABLED=true
KRAKEN_RECONCILE_INTERVAL_SECONDS=15
KRAKEN_ORDER_TIMEOUT_SECONDS=30
```

Las claves de **spot** y de **futuros** son independientes: se crean en cuentas/paneles
distintos (la de futuros en *Kraken Futures → Settings → Create Key*, General API: Full
Access). Un venue sin credenciales deja sus setups en pausa con un motivo claro en
`execution_state` (no falla en silencio ni simula).

Recomendaciones operativas: API keys con **IP whitelisting**, permisos mínimos
(Query Funds/Orders/Trades/Ledger + Create/Modify/Cancel Orders; *Access WebSocket API*
para el feed en tiempo real), y empieza con posiciones pequeñas hasta validar el flujo.

---

## 6. Pruebas

- `tests/test_kraken_signer.py` — firma HMAC **spot** contrastada contra una implementación
  de referencia del esquema oficial (digest en bytes crudos), `nonce` dentro del body POST,
  determinismo, sensibilidad a nonce/path y forma de headers.
- `tests/test_kraken_futures_client.py` — firma `Authent` de **futuros** verificada contra el
  **golden vector** del SDK python-kraken-sdk, stripping del prefijo `/derivatives`,
  `send_order`/`cancel_order`/`set_leverage` con transporte mockeado y mapeo de `sendStatus`.
- `tests/test_kraken_execution.py` — envelope de errores, mapeo de estados,
  account/orders/trades con transporte mockeado, whitelist y mapeo de pares
  (incluye perpetuos → contrato `PF_`).
- `tests/test_kraken_ws.py` — conversión de pares REST↔WS (spot), ciclo de vida del token
  (cache/refresh/invalidate), despacho de mensajes de canales privados, correlación
  petición/respuesta de trading, y el enrutador WS-con-fallback.
- `tests/test_execution_flow.py` — **la regla de oro** y el enrutado por venue:
  activado → envía (spot: entrada+SL+TP; futuros: leverage+entrada+SL+TP), invalidado →
  no envía, idempotencia, pausa global sin envío, errores de Kraken como `ERROR`,
  guard por venue (credenciales spot vs Futures, whitelist), order planner spot
  (limit/market, sizing por riesgo) y de futuros (margen×apalancamiento, `stp`/`take_profit`
  reduce-only).
- `tests/live_kraken_ws_smoke.py` — **smoke test en vivo de solo lectura** (gateado por
  `KRAKEN_LIVE_TEST=1`): obtiene el token WebSocket, conecta a `wss://ws-auth.kraken.com`,
  confirma `subscriptionStatus` de `openOrders` y consulta `Balance`. Nunca envía órdenes.

Estado: **158 pruebas unitarias en verde** + smoke test en vivo 3/3 (token ✓, WS ✓, Balance ✓).
