# Motor de Setups y Alertas Condicionales

## 1. Arquitectura del Motor de Setups

Ubicado en [`backend/services/setups/`](file:///c:/Users/erick/Downloads/synapse/backend/services/setups/), este subsistema permite definir, persistir y evaluar estrategias y órdenes límite planificadas que dependen de condiciones cuantitativas multi-indicador.

El motor resuelve una limitación clásica de las órdenes límite tradicionales de exchange: una orden límite estándar solo espera el precio, sin importar si cuando el precio llega el RSI está en sobreventa extrema, el MACD en cruce bajista o el mercado sin volumen. Los **Setups de Synapse** condicionan la activación al cumplimiento estricto de reglas técnicas objetivas.

```mermaid
stateDiagram-v2
    [*] --> PENDING: Creación (Chat Tool o Modal UI)
    
    PENDING --> ACTIVATED: Precio en Zona de Entrada + Condiciones Satisfechas
    PENDING --> INVALIDATED: Ruptura de Estructura / Precio cruza > 35% hacia SL
    PENDING --> CANCELLED: Cancelado por el Usuario
    
    ACTIVATED --> CLOSED: TP alcanzado o SL ejecutado
    
    INVALIDATED --> [*]
    CANCELLED --> [*]
    CLOSED --> [*]
```

---

## 2. Validación Rigurosa de Riesgo/Beneficio ($R:R$)

En [`services/setups/setup_service.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/setups/setup_service.py), antes de persistir cualquier setup en la base de datos relacional, el sistema ejecuta una validación matemática de coherencia:

### En Órdenes de Compra (`LONG`):
- Condición de Coherencia: $\text{Stop Loss} < \text{Entry Price} < \text{Take Profit}$.
- Distancia de Riesgo: $\text{Risk} = \text{Entry} - \text{Stop Loss}$.
- Distancia de Beneficio: $\text{Reward} = \text{Take Profit} - \text{Entry}$.
- Ratio:
  $$R:R = \frac{\text{Reward}}{\text{Risk}}$$

### En Órdenes de Venta (`SHORT`):
- Condición de Coherencia: $\text{Stop Loss} > \text{Entry Price} > \text{Take Profit}$.
- Distancia de Riesgo: $\text{Risk} = \text{Stop Loss} - \text{Entry}$.
- Distancia de Beneficio: $\text{Reward} = \text{Entry} - \text{Take Profit}$.
- Ratio:
  $$R:R = \frac{\text{Reward}}{\text{Risk}}$$

> [!CAUTION]
> Cualquier intento de registrar un setup donde el Stop Loss esté en el lado incorrecto o el ratio $R:R$ sea negativo o inválido es rechazado inmediatamente con un error `400 Bad Request`.

---

## 3. Evaluación Segura de Condiciones sin `eval` (`condition_evaluator.py`)

Muchas plataformas cometen el error crítico de seguridad de utilizar la función `eval()` de Python para evaluar expresiones lógicas enviadas desde el frontend o generadas por IA. Synapse implementa un **Evaluador AST Matemático Seguro** en [`condition_evaluator.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/setups/condition_evaluator.py):

### Operadores de Comparación Permitidos
Utiliza funciones directas del módulo `operator` de Python:
`>`, `>=`, `<`, `<=`, `==`, `!=`.

### Extracción de Indicadores del Snapshot de Redis
El evaluador mapea identificadores textuales a los valores normalizados en memoria:
- `precio`, `price`, `close` $\rightarrow$ Precio de cierre actual.
- `rsi` $\rightarrow$ RSI de 14 períodos.
- `stoch_k`, `stoch_d` $\rightarrow$ Valores estocásticos.
- `macd_hist` $\rightarrow$ Histograma del MACD.
- `adx`, `plus_di`, `minus_di` $\rightarrow$ Fuerza direccional.
- `squeeze_state`, `squeeze_momentum` $\rightarrow$ Estado de volatilidad.
- `buyer_percent` $\rightarrow$ Porcentaje de agresividad compradora en el tape.
- `ema50`, `ema100`, `ema200` $\rightarrow$ Medias móviles.

### Ejemplo de Regla Condicional Estructurada
```json
[
  {
    "indicator": "rsi",
    "operator": "<=",
    "value": 35.0,
    "description": "RSI en zona de sobreventa"
  },
  {
    "indicator": "buyer_percent",
    "operator": ">=",
    "value": 55.0,
    "description": "Presión compradora activa en el tape"
  }
]
```

---

## 4. Ciclo de Vida y Transiciones de Estado (`setup_engine.py`)

1. **Detección de Llegada a Zona (`_is_price_at_entry`)**:
   - Aplica una tolerancia porcentual del **$0.3\%$** ($\text{entry} \times 0.003$) para considerar que el precio ha entrado en la zona de ejecución táctica.
   - Si el precio toca la zona y las condiciones del setup se cumplen al $100\%$, el estado cambia a **`ACTIVATED`**.

2. **Detección de Invalidación Temprana (`_is_price_past_invalidation`)**:
   - Si el precio rompe la entrada en la dirección contraria y recorre más del **$35\%$ de la distancia hacia el Stop Loss** sin haber satisfecho las condiciones requeridas, el setup se marca automáticamente como **`INVALIDATED`**.
   - Esto evita que el trader entre en una posición cuyo contexto de mercado se haya deteriorado antes de tiempo.

3. **Cancelación Manual**:
   - El usuario puede cancelar setups pendientes o activados en cualquier momento desde el modal de Setups en el frontend (`DELETE /api/setups/<id>`).

---

## 5. Integración con el Agente Woody (Tools de Setups)

En [`backend/services/chat/tools_setups.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/chat/tools_setups.py), el LLM tiene registradas funciones nativas para interactuar con este motor:
- **`create_trading_setup`**: Genera un setup completo (Entry, SL, TP, Condiciones e Invalidation Notes) cuando detecta una oportunidad que cumple el Protocolo de Alpha Selectivo.
- **`list_active_setups`**: Permite al modelo consultar qué órdenes tiene pendientes el usuario para emitir advertencias de sobreexposición o correlación de riesgo.
- **`deactivate_setup`**: Cancela o invalida una orden existente si el análisis multitemporal detecta un cambio adverso en la estructura macro.
