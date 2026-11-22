# Agente Woody v3.0, Orquestación MTF y Chat

## 1. Filosofía y Rol del Agente Woody

El Agente **Woody** no es un chatbot conversacional genérico. En su versión 3.0, opera como un **Estratega Cuantitativo Senior y Trader Algorítmico Multitemporal**.

Su propósito fundamental no es describir pasivamente los datos visibles en el gráfico, sino:
1. **Identificar setups con ventaja estadística comprobada (Edge)** únicamente cuando existan condiciones cuantitativas válidas.
2. **Reconocer con precisión quirúrgica el tipo de mercado** en el que se encuentra operando: Criptomonedas Spot, Derivados Perpetuos (`crypto_perp`) o Acciones/ETFs (`stock`).
3. **Imponer una estricta disciplina de capital**: si el mercado se encuentra en rango sucio, conflicto temporal o con ratio riesgo/beneficio insuficiente, el agente debe emitir con total convicción el veredicto **`ESPERAR`** y plantear gatillos condicionales futuros.
4. **Hacer transparente su proceso de razonamiento** mediante streaming continuo de pensamientos (`thoughts`) paso a paso.

---

## 2. Orquestación Concurrente Multi-Timeframe (MTF)

El módulo [`backend/services/chat/mtf_orchestrator.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/chat/mtf_orchestrator.py) soluciona la ceguera de marco temporal único evaluando en paralelo **6 temporalidades distintas** antes de emitir una respuesta:

```
                          SOLICITUD DE ANÁLISIS
                                    │
                                    ▼
                     [ mtf_orchestrator.py ]
                     ThreadPoolExecutor (6 workers)
                     ┌──────┬──────┬──────┬──────┬──────┬──────┐
                     ▼      ▼      ▼      ▼      ▼      ▼
                   [ 1d ] [ 4h ] [ 1h ] [ 15m] [ 5m ] [ 1m ]
                     │      │      │      │      │      │
                     └──────┴──────┴──────┴──────┴──────┴──────┘
                                    │
                                    ▼
                     [ MATRIZ DE CONFLUENCIA MTF ]
                     - Score Ponderado: -100 a +100
                     - Alineación: BULLISH / BEARISH / CONFLICTED
                     - Coiled Squeezes detectados
                                    │
                                    ▼
                     [ Prompts & Thinking Stream ]
                     [ Agente Woody (LLM) ]
```

### 2.1. Ponderaciones Jerárquicas por Temporalidad
El análisis institucional reconoce que las temporalidades mayores gobiernan la estructura direccional mientras que las menores gobiernan el timing de entrada:

| Timeframe | Rol Analítico | Peso en el Score ($\omega_i$) |
| :--- | :--- | :--- |
| **`1d`** | Macro secular / Estructura de fondo | **0.25 (25%)** |
| **`4h`** | Estructura institucional y Order Blocks macro | **0.20 (20%)** |
| **`1h`** | Filtro direccional intermedio y tendencia de sesión | **0.20 (20%)** |
| **`15m`**| Marco operativo táctico principal | **0.20 (20%)** |
| **`5m`** | Micro-liquidez, imbalances y absorción | **0.10 (10%)** |
| **`1m`** | Micro tape, gatillo inmediato y divergencias de tick | **0.05 (5%)** |

### 2.2. Algoritmo de Evaluación Cuantitativa por Marco
Cada marco se evalúa matemáticamente en la función `_evaluate_timeframe_quant(data)` otorgando de $-20$ a $+20$ puntos:
- **Estructura y Medias Móviles ($\pm 8$ pts)**: Posición del precio respecto a la EMA 50 y alineación de EMA 50 vs EMA 200.
- **Momentum y Osciladores ($\pm 6$ pts)**: RSI por encima de 55 o debajo de 45 (con amortiguación por sobrecompra extrema $> 75$) e Histograma del MACD positivo/negativo.
- **Fuerza de Expansión ($\pm 4$ pts)**: $\text{ADX} \ge 25$ evaluando dominancia de $+DI$ vs $-DI$. Si el ADX es débil ($< 20$), el sesgo se comprime un $30\%$.
- **Votación de Indicadores ($\pm 2$ pts)**: Balance de señales `buySignals` vs `sellSignals`.

### 2.3. Síntesis de Confluencia
La Matriz consolida el puntaje global normalizado a la escala $[-100, +100]$:
$$\text{Confluence Score} = \sum_{i=1}^{6} (\text{Score}_i \times 5) \times \omega_i$$

- **`BULLISH_CONFLUENCE`**: Score $\ge +50$ y tendencia macro diaria/4h alineada al alza.
- **`BEARISH_CONFLUENCE`**: Score $\le -50$ y macro bajista.
- **`CONFLICTED_TIME_FRAMES`**: Marcos menores subiendo contra marcos mayores bajando, o divergencia flagrante.
- **`COILED_SQUEEZES`**: Lista de timeframes que se encuentran en estado `SQUEEZE ON`, alertando de una inminente explosión de volatilidad en cadena.

---

## 3. Protocolo de "Alpha Selectivo"

Definido en [`backend/services/chat/prompt.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/chat/prompt.py), el agente Woody se rige por un mandato inquebrantable:

> [!IMPORTANT]
> **Condiciones de Activación de un Setup**:
> Woody **SOLO** está autorizado a emitir una recomendación de entrada operativa si:
> 1. El **Puntaje de Confluencia MTF** es contundente: $|\text{Confluence Score}| \ge 65\%$.
> 2. El **Ratio Riesgo/Beneficio ($R:R$)** hacia el Take Profit 1 es $\ge 2.0$.
> 3. El precio se encuentra cerca de una zona de alta probabilidad (Order Block sin mitigar, POC del VPVR, o retroceso a EMA clave).

Si cualquiera de estos criterios no se cumple, el agente debe declarar con firmeza:
```
Veredicto: ESPERAR
Motivo: Confluencia insuficiente (+32/100) y divergencia con la tendencia diaria.
Gatillo de Validación Futura: Esperar pullback al Bullish Order Block en $1.709,10 con confirmación de absorción en el tape.
```

---

## 4. Consciencia Operativa de Mercado

Woody adapta sus recomendaciones al tipo específico de activo:

| Tipo de Mercado | Parámetro `market` | Reglas Cuantitativas Específicas |
| :--- | :--- | :--- |
| **Derivados Perpetuos** | `crypto_perp` | Analiza el **Funding Rate**, riesgo de liquidación, base swap y recomienda apalancamientos prudentes (**3x a 5x máximo**), exigiendo Stop Loss técnico obligatorio. |
| **Acciones y ETFs** | `stock` | Considera horarios bursátiles de Wall Street (9:30 AM – 4:00 PM EST), riesgos de gaps entre sesiones y correlación con índices macro (`SPY`, `QQQ`). |
| **Cripto Spot** | `crypto` | Enfocado en acumulación spot, compras promediadas (DCA) en soportes y ausencia de riesgo de liquidación forzada. |

---

## 5. Streaming de Razonamiento (Live Thinking)

Synapse expone el proceso cognitivo del modelo a través de Server-Sent Events (SSE) en [`backend/services/chat/stream.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/chat/stream.py):

```mermaid
sequenceDiagram
    participant Web as Terminal Woody (Frontend)
    participant Flask as /api/chat (SSE Stream)
    participant Woody as Motor de Streaming (stream.py)
    participant MTF as MTF Orchestrator

    Web->>Flask: POST /api/chat { prompt, symbol, interval, market, provider }
    Flask->>MTF: analyze_multi_timeframe_concurrently()
    MTF-->>Flask: Matriz de Confluencia (-32, CONFLICTED)
    
    Flask->>Woody: Inicia generador SSE (nvidia_chat_stream)
    
    Woody-->>Web: event: thought (Contexto Operativo: CRYPTO_PERP · KRAKEN · ETH-PERP)
    Woody-->>Web: event: tool (mtf_analysis, score: -32, coiled: ["1m", "5m"])
    
    loop Proceso de Razonamiento del Modelo
        Woody-->>Web: event: thought (Tokens de razonamiento interno del LLM...)
    end
    
    loop Generación de la Respuesta Final
        Woody-->>Web: event: content (Tokens del informe estructurado...)
    end

    opt Si el modelo decide crear un Setup
        Woody-->>Web: event: tool (create_trading_setup, { direction: LONG, entry, sl, tp })
    end
    
    Woody-->>Web: event: done
```

El usuario observa en tiempo real un contenedor interactivo con el distintivo logo de Woody pulsando, mostrando exactamente cómo el modelo procesa los datos numéricos antes de redactar la conclusión final.
