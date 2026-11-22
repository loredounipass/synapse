# Referencia de APIs REST y SSE

## 1. Esquema de Autenticación y Seguridad Global

Synapse implementa una política de seguridad estricta basada en **JWT (JSON Web Tokens)** con patrón *Opt-Out* (análogo a `APP_GUARD(JwtAuthGuard)` en NestJS).

- **Protección Automática**: Todas las rutas bajo el prefijo `/api/*` exigen un encabezado HTTP válido:
  ```http
  Authorization: Bearer <accessToken>
  ```
- **Rutas Públicas Explícitas**: Los endpoints que no requieren autenticación deben estar decorados obligatoriamente con `@public` (`backend/auth/guards/public.py`).
- **Rotación de Tokens**:
  - `access_token`: Vida útil de 15 minutos. Contiene en su payload `sub` (User ID), `jti` (Token UUID), `type: access`.
  - `refresh_token`: Vida útil de 7 días. Contiene `type: refresh`.
- **Lista Negra en Redis (`is_blacklisted`)**: Al cerrar sesión (`/api/auth/logout`), el `jti` del token se persiste en Redis con TTL igual al tiempo remanente de expiración, revocándolo de inmediato ante cualquier intento de reutilización.

---

## 2. Catálogo Completo de Endpoints REST

### 2.1. Módulo de Autenticación (`controllers/routes_auth.py`)

| Método | Endpoint | Acceso | Descripción / Payload |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/auth/register` | `@public` | Registra un nuevo usuario con email, username y password. Hasheo seguro Argon2/Bcrypt. |
| `POST` | `/api/auth/login` | `@public` | Autentica credenciales y emite el par `{ access_token, refresh_token, user }`. |
| `POST` | `/api/auth/refresh` | `@public` | Rota el refresh token y devuelve un nuevo `access_token` fresco. |
| `POST` | `/api/auth/logout` | Privado | Invalida los tokens del usuario en Redis y destruye la sesión. |
| `GET` | `/api/auth/me` | Privado | Devuelve la identidad y preferencias del usuario autenticado. |

---

### 2.2. Módulo de Datos de Mercado (`controllers/routes_trading.py`)

| Método | Endpoint | Acceso | Descripción |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/trading/<symbol>` | Privado | Devuelve el payload completo de trading (precio, klines, 28 indicadores). Params: `interval` (def: 15m), `market` (crypto, crypto_perp, stock), `provider` (coinbase, binance, kraken, alpaca, yahoo). |
| `GET` | `/api/trading/provider-preference`| Privado | Obtiene la preferencia de exchange guardada para el usuario (`coinbase`, `binance`, `kraken`). |
| `PATCH`| `/api/trading/provider-preference`| Privado | Actualiza el exchange preferido en PostgreSQL. Body: `{"crypto_provider": "binance"}`. |
| `GET` | `/api/trading/feed-health` | `@public` | Métrica de salud: snapshots vivos en Redis, salas activas y latencia del Feeder. |

---

### 2.3. Módulo de Chat y Agente Woody (`controllers/routes_chat.py`)

| Método | Endpoint | Acceso | Descripción |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/chat` | Privado | **Streaming SSE** del agente de IA. Orquesta análisis concurrente MTF y emite eventos en tiempo real. |
| `GET` | `/api/models` | Privado | Lista de modelos disponibles (`nvidia-nemotron`, `meta-llama-70b`, `deepseek-r1`, etc.). |
| `GET` | `/api/search/health` | Privado | Diagnóstico de conectividad de los motores DuckDuckGo y SerpAPI. |

#### Formato de la Petición a `/api/chat`:
```json
{
  "prompt": "Analiza la estructura actual de ETH-PERP y dime si hay confluencia para entrar",
  "session_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "symbol": "ETH-PERP",
  "interval": "15m",
  "market": "crypto_perp",
  "provider": "kraken",
  "model": "nvidia-nemotron",
  "web_search_enabled": false
}
```

---

### 2.4. Módulo de Sesiones de Chat (`controllers/routes_chat_sessions.py`)

| Método | Endpoint | Acceso | Descripción |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/chat/state` | Privado | Obtiene el estado íntegro: sesiones activas, mensajes y preferencias del usuario. |
| `POST` | `/api/chat/sessions` | Privado | Crea una nueva sesión de chat asociada a un activo y marco temporal. |
| `POST` | `/api/chat/sessions/<id>/messages` | Privado | Persiste un mensaje de usuario o asistente en el historial de PostgreSQL. |
| `PATCH`| `/api/chat/sessions/<id>/welcome` | Privado | Actualiza el mensaje de bienvenida contextual de la sesión. |
| `DELETE`| `/api/chat/sessions/<id>` | Privado | Elimina permanentemente una sesión y todos sus mensajes en cascada. |
| `PATCH`| `/api/chat/preferences` | Privado | Actualiza el modelo por defecto y el switch de web search. |

---

### 2.5. Módulo de Trading Setups (`controllers/routes_setups.py`)

| Método | Endpoint | Acceso | Descripción |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/setups` | Privado | Lista todos los setups del usuario. Filtros opcionales: `?status=PENDING&symbol=BTCUSDT`. |
| `POST` | `/api/setups` | Privado | Registra un nuevo setup con cálculo automático de $R:R$ y evaluación reactiva inicial. |
| `GET` | `/api/setups/<id>` | Privado | Obtiene el detalle de un setup específico con su desglose de evaluación. |
| `PATCH`| `/api/setups/<id>` | Privado | Modifica niveles de precio o notas de un setup pendiente. |
| `DELETE`| `/api/setups/<id>` | Privado | Cancela y elimina el setup. |
| `POST` | `/api/setups/<id>/activate` | Privado | Fuerza manualmente la activación de una orden planificada. |
| `POST` | `/api/setups/evaluate-all` | Privado | Dispara el chequeo del ciclo de vida de todos los setups contra el feed vivo de Redis. |

---

### 2.6. Módulos de Noticias y Síntesis de Voz (TTS)

| Método | Endpoint | Acceso | Descripción |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/news/<symbol>` | Privado | Noticias financieras y sentimiento filtradas por activo desde feeds institucionales. |
| `POST` | `/api/tts` | Privado | Generación de audio de alta fidelidad en español explicando el veredicto del mercado. |

---

## 3. Protocolo de Streaming SSE en `/api/chat`

A diferencia de una respuesta JSON convencional que bloquea la conexión durante 10-20 segundos, `/api/chat` utiliza **Server-Sent Events (`text/event-stream`)**:

```
HTTP/1.1 200 OK
Content-Type: text/event-stream
Cache-Control: no-cache
Connection: keep-alive
X-Accel-Buffering: no
```

### Tipos de Eventos Emitidos por el Generador:

1. **`event: thought`**:
   Tokens de razonamiento interno del modelo. Permiten al frontend mostrar el pensamiento en vivo mientras Woody analiza los datos:
   ```json
   data: {"type": "thought", "chunk": "Evaluando alineación entre 1d (-8.0) y 15m (+6.0)... Conflicto detectado."}
   ```

2. **`event: tool` (MTF Concurrency)**:
   Emite la Matriz de Confluencia Multitemporal consolidada antes de que el modelo comience a redactar:
   ```json
   data: {
     "type": "tool",
     "tool": "mtf_analysis",
     "confluence_score": -32,
     "alignment": "CONFLICTED_TIME_FRAMES",
     "coiled_squeezes": ["1m"]
   }
   ```

3. **`event: tool` (Web Scraping)**:
   Notifica la inspección y lectura profunda de una página web externa:
   ```json
   data: {
     "type": "tool",
     "tool": "fetch_web_page",
     "target_url": "https://coindesk.com/article...",
     "title": "Fed Interest Rate Decision",
     "word_count": 1420
   }
   ```

4. **`event: content`**:
   Tokens de la respuesta visible final redactada para el usuario en Markdown.

5. **`event: done`**:
   Indica la finalización exitosa del stream y el cierre del generador.
