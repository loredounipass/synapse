# Base de Datos, Persistencia y Modelos

## 1. Estrategia de Persistencia Híbrida

Synapse implementa una arquitectura de almacenamiento complementaria:
- **Redis (Memoria Volátil de Ultra-Baja Latencia)**: Ticks de mercado, libros de órdenes, series de 500 velas para gráficos, leases de salas y blacklist de tokens JWT.
- **PostgreSQL (Base de Datos Relacional ACID)**: Usuarios, seguridad, preferencias personalizadas, historial de sesiones y mensajes de chat estructurados, y auditoría de setups de trading.

---

## 2. Esquema Relacional de PostgreSQL (`backend/database/schema.sql`)

El archivo [`backend/database/schema.sql`](file:///c:/Users/erick/Downloads/synapse/backend/database/schema.sql) define la estructura institucional de tablas e índices:

```mermaid
erDiagram
    USERS ||--o{ CHAT_PREFERENCES : has
    USERS ||--o{ MARKET_DATA_PREFERENCES : has
    USERS ||--o{ CHAT_SESSIONS : owns
    USERS ||--o{ TRADING_SETUPS : creates
    CHAT_SESSIONS ||--o{ CHAT_MESSAGES : contains

    USERS {
        uuid id PK
        text email UK
        text username UK
        text password_hash
        boolean is_active
        timestamptz created_at
        timestamptz updated_at
    }

    CHAT_PREFERENCES {
        uuid owner_id PK
        text selected_model
        boolean web_search_enabled
        boolean legacy_imported
        timestamptz updated_at
    }

    MARKET_DATA_PREFERENCES {
        uuid owner_id PK
        text crypto_provider
        timestamptz updated_at
    }

    CHAT_SESSIONS {
        uuid id PK
        uuid owner_id FK
        text title
        text symbol
        text market
        text interval
        timestamptz created_at
        timestamptz updated_at
    }

    CHAT_MESSAGES {
        bigint id PK
        uuid session_id FK
        text role
        text content
        bigint timestamp
        jsonb metadata
    }

    TRADING_SETUPS {
        uuid id PK
        uuid owner_id FK
        text symbol
        text market
        text provider
        text timeframe
        text direction
        double entry_price
        double stop_loss
        double take_profit
        double rr_ratio
        jsonb conditions
        text status
        jsonb evaluation_details
        timestamptz created_at
    }
```

---

## 3. Detalle de Tablas y Restricciones de Integridad

### 3.1. Tabla `users`
- Almacena las cuentas de usuario registradas.
- Índices únicos insensibles a mayúsculas (`users_email_lower_idx` y `users_username_lower_idx`) creados sobre `lower(email)` y `lower(username)` para evitar duplicidades accidentales.
- Eliminación lógica mediante la bandera booleana `is_active`.

### 3.2. Tablas `chat_preferences` y `market_data_preferences`
- Claves primarias vinculadas al `owner_id`.
- `market_data_preferences.crypto_provider` tiene una restricción `CHECK (crypto_provider IN ('binance', 'coinbase', 'kraken'))` que garantiza que los usuarios no puedan inyectar proveedores no soportados en la base de datos.

### 3.3. Tablas `chat_sessions` y `chat_messages`
- Las sesiones registran el contexto en el que se generó la conversación: `symbol`, `market` y `interval`.
- **Integridad Referencial en Cascada**: `chat_messages.session_id REFERENCES chat_sessions(id) ON DELETE CASCADE`. Si un usuario elimina una sesión de chat, todos los mensajes asociados se purgan atómicamente sin dejar registros huérfanos.
- **Campo `metadata JSONB`**: Almacena metadatos enriquecidos de cada mensaje, tales como el exchange de procedencia (`provider`), precio del activo al momento del mensaje, eventos de herramientas ejecutadas (scraping web o análisis MTF) y badges.
- **Índices de Rendimiento**:
  - `chat_sessions_owner_updated_idx` en `(owner_id, updated_at DESC)` para listar conversaciones recientes al instante.
  - `chat_messages_session_timestamp_idx` en `(session_id, timestamp, id)` para paginación eficiente de mensajes sin table scans.

### 3.4. Tabla `trading_setups`
- Diseñada para auditoría cuantitativa y ejecución táctica.
- Restricciones `CHECK`:
  - `direction IN ('LONG', 'SHORT')`
  - `status IN ('PENDING', 'ACTIVATED', 'INVALIDATED', 'CANCELLED', 'CLOSED')`
  - `market IN ('crypto', 'crypto_perp', 'stock')`
  - `provider IN ('binance', 'coinbase', 'alpaca', 'yahoo', 'kraken')`
- **Flexibilidad JSONB**:
  - `conditions`: Lista de reglas estructuradas evaluables por [`condition_evaluator.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/setups/condition_evaluator.py).
  - `evaluation_details`: Guarda la traza del último análisis de mercado, porcentaje de coincidencia de condiciones y sellos temporales.

---

## 4. Capa de Acceso a Datos (DAOs en Python)

Los archivos en [`backend/database/`](file:///c:/Users/erick/Downloads/synapse/backend/database/) encapsulan las consultas SQL mediante transacciones parametrizadas seguras para prevenir inyecciones SQL:

- [`chat_store.py`](file:///c:/Users/erick/Downloads/synapse/backend/database/chat_store.py): Inicialización de esquemas (`initialize_database`), recuperación del estado completo del chat (`get_state`), creación de sesiones y persistencia de mensajes con timestamps milimétricos.
- [`setups_store.py`](file:///c:/Users/erick/Downloads/synapse/backend/database/setups_store.py): Creación de setups, consultas filtradas por estado o símbolo, actualización de transiciones de ciclo de vida (`update_setup_status_and_evaluation`) y eliminación segura.
- [`user_store.py`](file:///c:/Users/erick/Downloads/synapse/backend/database/user_store.py): Registro de credenciales, búsqueda por ID o username/email con normalización `lower()`.
- [`market_preferences.py`](file:///c:/Users/erick/Downloads/synapse/backend/database/market_preferences.py): Lectura y actualización transaccional de proveedores preferidos (`upsert`).
