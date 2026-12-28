"""Configuración estática del agente de chat NVIDIA.

Contiene constantes de la API, catálogo de modelos, esquemas de las
herramientas expuestas al modelo (MCP de memoria + búsqueda web), la excepción
de error y el lector de la API key. Separado de agent.py (orquestador)
para mantener el módulo principal enfocado en el loop de llamadas.
"""

import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)

NVIDIA_API_KEY_ENV = "NVIDIA_API_KEY"
NVIDIA_API_BASE = "https://integrate.api.nvidia.com/v1"
REQUEST_TIMEOUT = 180


# Catalogo de modelos con SUS parametros de inferencia correctos por modelo
# (verificado contra la API real de integrate.api.nvidia.com y las model cards
# de build.nvidia.com / docs.nvidia.com).
#   - temperature/top_p: Los modelos Nemotron-3 / 3.5 recomiendan
#     temperature=1.0 y top_p=0.95 (estan RL-trained esperando temp alta; usar
#     0.3 los degrada).
#   - max_tokens: techo de salida por modelo. Verificado contra la API real:
#     Nano/Super VL tienen tope de max_tokens de 1.048.576. El peor caso de
#     entrada (system prompt con TODOS los indicadores + MTF de 6 marcos + price
#     action + series + web_search) son ~6.8k tokens y cabe holgadamente en la
#     ventana, asi que analizar todo NUNCA se limita por entrada. El techo de
#     SALIDA si importa: en los razonadores el `thinking` comparte presupuesto
#     con el informe, por eso van a 49152 (~5% del tope).
#     finish_reason='length' se recupera ademas con auto-continuacion en
#     nvidia_chat_stream.
#   - timeout: los grandes (Super VL 120B) son mas lentos -> timeout mayor.
AVAILABLE_MODELS = {
    "nvidia-nemotron": {
        "id": "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
        "name": "Nemotron 3 Nano Omni",
        "provider": "NVIDIA",
        "free": True,
        "reasoning": True,
        "temperature": 1.0,
        "top_p": 0.95,
        "max_tokens": 49152,
        "stream": True,
        "timeout": 180,
    },
    "nvidia-nemotron-super-vl": {
        "id": "nvidia/nemotron-3.5-super-vl-120b-a12b",
        "name": "Nemotron 3.5 Super VL 120B A12B",
        "provider": "NVIDIA",
        "free": True,
        "reasoning": True,
        "temperature": 1.0,
        "top_p": 0.95,
        "max_tokens": 49152,
        "stream": True,
        "timeout": 240,
        "request_options": {
            "seed": 42,
            "chat_template_kwargs": {"enable_thinking": True},
        },
    },
    "qwen4-35b-a3b": {
        "id": "qwen/qwen4-35b-a3b",
        "name": "Qwen4 35B A3B",
        "provider": "Qwen",
        "free": True,
        "reasoning": False,
        "temperature": 0.7,
        "top_p": 0.9,
        "max_tokens": 32768,
        "stream": True,
        "timeout": 180,
    },

}


# ---------------------------------------------------------------------------
# Configuración de modelos por defecto del Enjambre (sobrescribible por usuario)
# ---------------------------------------------------------------------------
SWARM_AGENT_KEYS = ("1d", "4h", "1h", "15m", "1m", "web", "prime")

DEFAULT_AGENT_MODELS = {
    "1d": "nvidia-nemotron-super-vl",
    "4h": "nvidia-nemotron-super-vl",
    "1h": "nvidia-nemotron-super-vl",
    "15m": "nvidia-nemotron",
    "1m": "nvidia-nemotron",
    "web": "nvidia-nemotron-super-vl",
    "prime": "nvidia-nemotron-super-vl",
}


def normalize_agent_models(raw_models=None, base_models=None) -> dict[str, str]:
    """Combina y valida los modelos asignados a cada agente del enjambre."""
    resolved = dict(DEFAULT_AGENT_MODELS)
    if isinstance(base_models, dict):
        for k, v in base_models.items():
            key = str(k).lower()
            if key in SWARM_AGENT_KEYS and isinstance(v, str) and v in AVAILABLE_MODELS:
                resolved[key] = v
    if isinstance(raw_models, dict):
        for k, v in raw_models.items():
            key = str(k).lower()
            if key in SWARM_AGENT_KEYS and isinstance(v, str) and v in AVAILABLE_MODELS:
                resolved[key] = v
    return resolved


# ---------------------------------------------------------------------------
# MCP-style Tool Definitions
# ---------------------------------------------------------------------------
BASE_CHAT_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_selected_market_data",
            "description": "Consulta el snapshot de mercado del proveedor seleccionado por el usuario para el activo y timeframe de esta solicitud. Debes usarlo antes de responder cualquier análisis de mercado. El resultado procede del feed de mercado elegido por el backend; no acepta un proveedor alternativo.",
            "parameters": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_chat_history",
            "description": "Busca en TODOS los mensajes de TODAS las sesiones guardadas del usuario, sin límite de sesiones, mensajes ni resultados. Úsala para encontrar mensajes exactos, detalles, niveles, recomendaciones o conversaciones pasadas. Puedes filtrar por ID de sesión o por parte de su nombre; también puedes filtrar por símbolo. Devuelve cada mensaje encontrado con su sesión, ID, autor, fecha y contenido completo. NO la uses para noticias o información externa: para eso existe web_search.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Término, activo o concepto clave a buscar en el historial (ej: 'soporte ETH', 'estrategia', 'invalidation', 'BTC')"
                    },
                    "symbol": {
                        "type": "string",
                        "description": "Símbolo del activo si la búsqueda es específica de una moneda o acción (ej: 'ETHUSDT', 'SOLUSDT', 'AAPL')"
                    },
                    "session_id": {
                        "type": "string",
                        "description": "ID UUID de una sesión específica para limitar la búsqueda a esa sesión"
                    },
                    "session_name": {
                        "type": "string",
                        "description": "Nombre o fragmento del nombre de una sesión específica"
                    }
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "rename_chat_session",
            "description": "Asigna un nombre breve, específico y descriptivo a la sesión ACTUAL usando el tema real de la conversación. Llama a esta herramienta cuando el usuario ya haya expresado el tema o después de la primera respuesta sustantiva; no la llames por un saludo o antes de tener contexto. El título debe identificar el tema y activo si aplica, no usar el nombre genérico '[símbolo] Analysis'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "Título conciso basado en el contenido real de esta conversación, en el idioma del usuario"
                    }
                },
                "required": ["title"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_user_setup_parameters",
            "description": "Consulta los parámetros cuantitativos, reglas globales de riesgo (R:R mínimo, confluencia mínima, riesgo %) y la lista de los 19 indicadores configurados por el usuario actual. OBLIGATORIO llamarla antes de realizar análisis de mercado, crear/proponer un trading setup o iniciar una optimización de parámetros por backtest. Solo los indicadores con enabled=true deben considerarse; los desactivados deben ignorarse por completo.",
            "parameters": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_user_setup_parameters",
            "description": "Activa, desactiva y edita los valores de los parámetros de setup del usuario (reglas globales y cualquiera de los 19 indicadores) guardándolos en PostgreSQL y actualizando la interfaz en vivo. Úsala siempre que el usuario pida activar/desactivar indicadores, cambiar umbrales (ej. RSI, ADX, R:R mínimo, confluencia, riesgo %) o restaurar defaults. Para mejorar el winrate de un backtest, ejecuta primero una búsqueda acotada solo en train, valida el candidato elegido una vez en OOS y guarda únicamente el perfil final aceptado; nunca guardes cada prueba ni optimices sobre OOS.",
            "parameters": {
                "type": "object",
                "properties": {
                    "preset_name": {
                        "type": "string",
                        "description": "Opcional. Nuevo nombre para el perfil de parámetros del usuario."
                    },
                    "enable_indicators": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Lista de IDs de indicadores a activar (enabled=true). IDs válidos: rsi, stoch, stoch_rsi, macd, cci, mfi, adx, dmi, squeeze_momentum, bollinger, moving_averages, volume_candle, liquidity_book, order_flow, order_blocks, fair_value_gaps, liquidity_swings, vpvr, pivot_points."
                    },
                    "disable_indicators": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Lista de IDs de indicadores a desactivar (enabled=false) para que queden ignorados en los setups."
                    },
                    "global_rules": {
                        "type": "object",
                        "description": "Reglas globales a actualizar: min_rr_ratio (1.0-10.0), min_confluence_score (0-100), max_risk_percent (0.25-10.0), min_active_confirmations (1-19), require_mtf_alignment (bool), allow_counter_trend (bool), enforce_strict_validation (bool)."
                    },
                    "indicators_config": {
                        "type": "object",
                        "description": "Diccionario indexado por ID de indicador para editar su toggle `enabled` y parámetros específicos (ej: {'rsi': {'enabled': true, 'oversold': 25, 'overbought': 75}, 'adx': {'min_adx': 25}})."
                    },
                    "reset_to_defaults": {
                        "type": "boolean",
                        "description": "Si es true, restaura todos los parámetros y toggles a sus valores predeterminados antes de aplicar otros cambios."
                    }
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_trading_setup",
            "description": "Crea un setup de trading formal en el sistema de alertas. Debe llamarse cuando formules o recomiendes un setup con entrada, stop loss y take profit, o cuando el usuario solicite registrar una alerta de setup. Permite configurar condiciones multi-indicador para validar la entrada.",
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {
                        "type": "string",
                        "description": "Símbolo del activo (ej: 'BTCUSDT', 'ETHUSDT', 'AAPL')"
                    },
                    "direction": {
                        "type": "string",
                        "enum": ["LONG", "SHORT"],
                        "description": "Dirección de la operación: LONG (compra) o SHORT (venta)"
                    },
                    "entry_price": {
                        "type": "number",
                        "description": "Precio numérico de entrada / activación"
                    },
                    "stop_loss": {
                        "type": "number",
                        "description": "Precio de stop loss o invalidación de la estructura"
                    },
                    "take_profit": {
                        "type": "number",
                        "description": "Precio objetivo de toma de ganancia (Target)"
                    },
                    "market": {
                        "type": "string",
                        "enum": ["crypto", "crypto_perp", "stock"],
                        "description": "Tipo de mercado: 'crypto', 'crypto_perp' o 'stock'"
                    },
                    "provider": {
                        "type": "string",
                        "enum": ["binance", "coinbase", "kraken", "alpaca", "yahoo"],
                        "description": "Proveedor de datos de mercado"
                    },
                    "timeframe": {
                        "type": "string",
                        "description": "Temporalidad para la evaluación (ej: '15m', '1h', '4h')"
                    },
                    "risk_amount": {
                        "type": "number",
                        "description": "Riesgo en dólares asignado al setup (opcional)"
                    },
                    "risk_percent": {
                        "type": "number",
                        "description": "Porcentaje de riesgo de la cuenta (ej: 1.0 para 1%)"
                    },
                    "conditions": {
                        "type": "array",
                        "description": "Lista de condiciones multi-indicador para activar el setup. Ej: [{'indicator': 'rsi', 'operator': '<=', 'value': 35, 'label': 'RSI <= 35'}, {'indicator': 'volCandle', 'operator': '>', 'value': 500, 'label': 'Volumen > 500'}]",
                        "items": {
                            "type": "object",
                            "properties": {
                                "indicator": {
                                    "type": "string",
                                    "description": "Indicador técnico o nivel a evaluar (soporta TODOS los indicadores del sistema sin restricción): soportes y resistencias ('s1', 's2', 's3', 'r1', 'r2', 'r3', 'soporte', 'resistencia'), medias móviles ('ema50', 'ema100', 'ema200'), Bollinger ('bb_upper', 'bb_middle', 'bb_lower'), osciladores ('rsi', 'adx', 'macd_hist', 'squeeze_state', 'stoch_k', 'mfi'), order flow ('order_flow_delta', 'order_flow_delta_percent', 'order_flow_buy_volume', 'order_flow_sell_volume'), volumen ('volCandle', 'volumen', 'buyer_percent'), velas ('candle_close', 'candle_high', 'candle_low'), price action ('nearest_order_block_top', 'fvg_top', 'swing_high'), microestructura ('atr14', 'pdh', 'pdl', 'market_structure_trend', 'absorption_state', 'chase_risk', 'cvd_divergence', 'open_interest', 'funding_rate'), etc."
                                },
                                "operator": {
                                    "type": "string",
                                    "enum": [">", ">=", "<", "<=", "==", "!="],
                                    "description": "Operador relacional matemático"
                                },
                                "value": {
                                    "description": "Valor numérico o cadena de umbral esperado (ej: 35.0, 'ON', 500)"
                                },
                                "label": {
                                    "type": "string",
                                    "description": "Descripción humana de la regla de confirmación"
                                }
                            },
                            "required": ["indicator", "operator", "value"]
                        }
                    },
                    "notes": {
                        "type": "string",
                        "description": "Tesis o justificación técnica detallada del setup"
                    },
                    "take_profit_2": {
                        "type": "number",
                        "description": "Objetivo extendido TP2 (opcional). DEBE estar más allá de TP1 del lado correcto (LONG: TP2 > TP1; SHORT: TP2 < TP1). Solo tiene efecto con gestión de parciales activa."
                    },
                    "management": {
                        "type": "object",
                        "description": "Reglas de GESTIÓN ACTIVA (todo opt-in; sin este objeto el setup es todo-o-nada legacy). Úsalo cuando la tesis justifique gestión activa (break-even, parciales, trailing).",
                        "properties": {
                            "be_enabled": {
                                "type": "boolean",
                                "description": "Mover el stop a Break-Even (entrada) al alcanzar be_trigger_r de beneficio"
                            },
                            "be_trigger_r": {
                                "type": "number",
                                "description": "Beneficio en R que activa el Break-Even (default 1.0)"
                            },
                            "partial_enabled": {
                                "type": "boolean",
                                "description": "Cerrar un parcial en TP1 y dejar correr el resto hacia TP2/SL"
                            },
                            "partial_pct": {
                                "type": "number",
                                "description": "Porcentaje a cerrar en TP1 (1-100, default 50)"
                            },
                            "trailing_enabled": {
                                "type": "boolean",
                                "description": "Stop trailing por ATR(14) del feed vivo (solo con beneficio abierto)"
                            },
                            "trailing_atr_mult": {
                                "type": "number",
                                "description": "Multiplicador de ATR para la distancia del trailing (default 2.0)"
                            }
                        }
                    },
                    "expected_hold_hours": {
                        "type": "number",
                        "description": "Horas de tenencia ESPERADAS del trade. Solo en crypto_perp: permite incluir el costo/beneficio de FUNDING en el R:R neto. Sin este dato el funding NO se estima (se declara)."
                    },
                    "funding_rate": {
                        "type": "number",
                        "description": "Funding rate decimal por intervalo (ej: 0.0001 = 0.01%). Si se omite en crypto_perp, se lee del feed vivo del contrato."
                    }
                },
                "required": ["symbol", "direction", "entry_price", "stop_loss", "take_profit"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_trading_setups",
            "description": "Lista los setups de trading registrados por el usuario. Permite consultar setups activos o historial para dar seguimiento.",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "enum": ["PENDING", "ACTIVATED", "INVALIDATED", "ALL"],
                        "description": "Filtrar por estado del setup"
                    },
                    "symbol": {
                        "type": "string",
                        "description": "Filtrar por símbolo de activo"
                    }
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "update_trading_setup",
            "description": "REEDITA un setup ya creado (cualquier campo). Úsala para ajustar niveles, condiciones o parámetros de ejecución de un setup existente — p.ej. MOVER EL STOP LOSS PARA PROTEGER LA GANENCIA (trailing/break-even) cuando el precio va a favor, cambiar el take-profit, la cantidad, el apalancamiento, etc. Solo `setup_id` es obligatorio; envía únicamente los campos a cambiar. Si el setup ya está ACTIVATED con orden viva en Kraken y cambias el stop_loss, el stop en el exchange se sincroniza automáticamente.",
            "parameters": {
                "type": "object",
                "properties": {
                    "setup_id": {
                        "type": "string",
                        "description": "UUID del setup a reeditar"
                    },
                    "entry_price": {"type": "number", "description": "Nuevo precio de entrada"},
                    "stop_loss": {"type": "number", "description": "Nuevo stop loss (muévelo a favor para proteger la ganancia)"},
                    "take_profit": {"type": "number", "description": "Nuevo take profit"},
                    "take_profit_2": {"type": "number", "description": "Nuevo objetivo extendido TP2"},
                    "direction": {"type": "string", "enum": ["LONG", "SHORT"], "description": "Dirección del setup"},
                    "conditions": {"type": "array", "description": "Nueva lista de condiciones técnicas (reemplaza la anterior)"},
                    "notes": {"type": "string", "description": "Nueva tesis/notas"},
                    "risk_amount": {"type": "number", "description": "Riesgo en $ del trade"},
                    "risk_percent": {"type": "number", "description": "Riesgo % de la cuenta"},
                    "order_type": {"type": "string", "enum": ["limit", "market"], "description": "Tipo de orden de ejecución"},
                    "quantity": {"type": "number", "description": "Cantidad del trade (unidades base / contratos)"},
                    "execution_enabled": {"type": "boolean", "description": "Activar/desactivar la auto-ejecución en Kraken"},
                    "leverage": {"type": "number", "description": "Apalancamiento (perpetuos)"},
                    "margin_usd": {"type": "number", "description": "Margen en USD (perpetuos)"},
                    "management": {
                        "type": "object",
                        "description": "Reglas de gestión activa: {be_enabled, be_trigger_r, partial_enabled, partial_pct, trailing_enabled, trailing_atr_mult}",
                        "properties": {
                            "be_enabled": {"type": "boolean"},
                            "be_trigger_r": {"type": "number"},
                            "partial_enabled": {"type": "boolean"},
                            "partial_pct": {"type": "number"},
                            "trailing_enabled": {"type": "boolean"},
                            "trailing_atr_mult": {"type": "number"}
                        }
                    }
                },
                "required": ["setup_id"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "delete_trading_setup",
            "description": "Elimina o cancela un setup de trading del usuario.",
            "parameters": {
                "type": "object",
                "properties": {
                    "setup_id": {
                        "type": "string",
                        "description": "UUID del setup a eliminar"
                    }
                },
                "required": ["setup_id"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "audit_past_performance",
            "description": "Audita el historial de rendimiento, tasa de acierto (Win Rate), R:R promedio realizado, factor de ganancia y auto-aprendizaje de los setups formulados por Woody (Self-Learning Loop). Úsala para autocalibrar tu nivel de agresividad antes de emitir un nuevo setup o cuando el usuario consulte sobre tu efectividad, historial o calibración estadística.",
            "parameters": {
                "type": "object",
                "properties": {
                    "lookback_days": {
                        "type": "integer",
                        "description": "Número de días hacia atrás a auditar (ej: 7, 30, 90). Si se omite, audita todo el historial disponible."
                    },
                    "symbol": {
                        "type": "string",
                        "description": "Opcional. Filtrar la auditoría por símbolo específico (ej: 'BTCUSDT', 'ETHUSDT')."
                    }
                },
                "additionalProperties": False
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "control_sandbox_ui",
            "description": "Abre, cierra o cambia de pestaña el panel interactivo Quant Sandbox (entorno Python y terminal dividida) en la interfaz del usuario. Úsala cuando el usuario pida abrir o mostrar el sandbox, el editor o las métricas.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["open", "close", "focus_tab"],
                        "description": "Acción sobre el panel: 'open' (abrir), 'close' (ocultar) o 'focus_tab' (abrir y enfocar una pestaña)."
                    },
                    "tab": {
                        "type": "string",
                        "enum": ["terminal", "editor", "metrics"],
                        "description": "Pestaña a mostrar: 'terminal', 'editor' o 'metrics'."
                    },
                    "path": {
                        "type": "string",
                        "description": "Opcional. Archivo del workspace a enfocar en el editor."
                    }
                },
                "required": ["action"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_sandbox_state",
            "description": "Lee el estado actual del Quant Sandbox del usuario: si está abierto, pestaña activa, archivos del workspace, código activo en el editor y último resultado (stdout, stderr, métricas).",
            "parameters": {
                "type": "object",
                "properties": {},
                "additionalProperties": False
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "sandbox_list_files",
            "description": "Lista los archivos y módulos del workspace IDE del Quant Sandbox (rutas, líneas, entrypoint activo y archivo abierto).",
            "parameters": {
                "type": "object",
                "properties": {
                    "directory": {
                        "type": "string",
                        "description": "Opcional. Subcarpeta a filtrar (ej: 'strategies' o 'indicators')."
                    }
                },
                "additionalProperties": False
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "sandbox_read_file",
            "description": "Lee el contenido de un archivo específico del workspace IDE del Quant Sandbox (opcionalmente por rango de líneas).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Ruta relativa del archivo (ej: 'main.py', 'strategies/squeeze.py')."
                    },
                    "start_line": {
                        "type": "integer",
                        "description": "Opcional. Línea inicial (base 1)."
                    },
                    "end_line": {
                        "type": "integer",
                        "description": "Opcional. Línea final (base 1)."
                    }
                },
                "required": ["path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "sandbox_write_file",
            "description": "Crea o actualiza un archivo/módulo en el workspace IDE del Quant Sandbox (persistido en PostgreSQL y visible en tiempo real en el editor UI). Puedes llamar múltiples `sandbox_write_file` en paralelo en un mismo turno para crear proyectos modulares (`indicators/...`, `strategies/...`, `main.py`).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Ruta relativa del archivo (ej: 'indicators/regime.py', 'strategies/ema_rsi.py', 'main.py')."
                    },
                    "content": {
                        "type": "string",
                        "description": "Contenido completo del archivo."
                    },
                    "open_in_editor": {
                        "type": "boolean",
                        "description": "Por defecto true: abre el archivo en el editor de la UI."
                    },
                    "set_entrypoint": {
                        "type": "boolean",
                        "description": "Opcional. Si es true, marca este archivo como punto de entrada principal al ejecutar."
                    }
                },
                "required": ["path", "content"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "sandbox_patch_file",
            "description": "Edita fragmentos específicos de un archivo existente en el Sandbox sin reescribir todo el archivo (mucho más rápido y con menor latencia que `sandbox_write_file`).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Ruta relativa del archivo a editar."
                    },
                    "edits": {
                        "type": "array",
                        "description": "Lista de reemplazos exactos a aplicar secuencialmente.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "old_text": {"type": "string"},
                                "new_text": {"type": "string"},
                                "replace_all": {"type": "boolean"}
                            },
                            "required": ["old_text", "new_text"]
                        }
                    }
                },
                "required": ["path", "edits"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "sandbox_delete_file",
            "description": "Elimina un archivo del workspace IDE del Quant Sandbox.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Ruta relativa del archivo a eliminar."
                    }
                },
                "required": ["path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "sandbox_rename_file",
            "description": "Renombra o mueve un archivo dentro del workspace IDE del Quant Sandbox.",
            "parameters": {
                "type": "object",
                "properties": {
                    "old_path": {"type": "string"},
                    "new_path": {"type": "string"}
                },
                "required": ["old_path", "new_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_sandbox_templates",
            "description": "Lista las plantillas cuantitativas disponibles en el Sandbox (backtest EMA+RSI, Kelly Criterion, Monte Carlo, Ornstein-Uhlenbeck+FFT, ARIMA+ADF, RandomForest ML) o devuelve/carga el código de una plantilla específica.",
            "parameters": {
                "type": "object",
                "properties": {
                    "template_id": {
                        "type": "string",
                        "description": "Opcional. ID de la plantilla a inspeccionar o cargar (ej: 'backtest_ema_rsi', 'kelly_criterion', 'monte_carlo', 'scipy_ornstein_uhlenbeck_fft', 'statsmodels_arima_adf', 'sklearn_timeseries_ml')."
                    },
                    "load_into_editor": {
                        "type": "boolean",
                        "description": "Si es true junto a template_id, abre el Sandbox y carga la plantilla en el editor del usuario."
                    }
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_sandbox_libraries",
            "description": "Abre el menú de librerías científicas del Quant Sandbox y consulta qué módulos de matemáticas, estadísticas, física, cálculo, predicción y backtesting están instalados y en qué versión (NumPy, Pandas, SciPy, SymPy, Statsmodels, Scikit-Learn, TA, Stdlib). DEBES llamarla antes de diseñar un backtest o modelo cuantitativo/predictivo.",
            "parameters": {
                "type": "object",
                "properties": {
                    "category": {
                        "type": "string",
                        "description": "Opcional. Filtro por categoría o uso (ej: 'estadísticas', 'cálculo', 'física', 'predicción', 'backtesting', 'indicadores')."
                    },
                    "open_menu": {
                        "type": "boolean",
                        "description": "Por defecto true: abre el Quant Sandbox en el editor y despliega visualmente el menú de librerías."
                    }
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "prepare_backtest_dataset",
            "description": "Descarga y almacena en caché Redis (vía feeder) un historial extendido de hasta 1 año (1 a 365 días) fusionado con la vela actual en vivo y TODOS los indicadores técnicos calculados + Order Flow histórico por vela para backtesting real en Binance, Coinbase y Kraken (Spot o Perpetuos `-PERP`). Devuelve un resumen compacto y `dataset_id` para usar en `run_sandbox_code`.",
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {
                        "type": "string",
                        "description": "Opcional. Símbolo crypto (ej: 'ETHUSDT', 'BTCUSDT', 'ETH-PERP', 'BTC-PERP'). Por defecto usa el activo seleccionado."
                    },
                    "interval": {
                        "type": "string",
                        "description": "Opcional. Temporalidad ('1m', '5m', '15m', '30m', '1h', '4h', '6h', '1d'). Por defecto usa el timeframe activo."
                    },
                    "market": {
                        "type": "string",
                        "enum": ["crypto", "crypto_perp"],
                        "description": "Opcional. 'crypto' para Spot o 'crypto_perp' para Kraken Futures perpetuos."
                    },
                    "provider": {
                        "type": "string",
                        "enum": ["binance", "coinbase", "kraken"],
                        "description": "Opcional. Proveedor ('binance', 'coinbase' o 'kraken'). Para 'crypto_perp' usa automáticamente 'kraken'."
                    },
                    "days": {
                        "type": "integer",
                        "description": "Días de historial a cargar (1 a 365). Por defecto 90; usa 365 para 1 año completo."
                    },
                    "force": {
                        "type": "boolean",
                        "description": "Opcional. Si es true fuerza re-descarga ignorando el caché Redis vigente."
                    }
                },
                "additionalProperties": False
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "run_sandbox_code",
            "description": "Escribe (opcional) y ejecuta un script o proyecto modular Python en el Quant Sandbox del usuario (inyectando `df`, `MARKET_CONTEXT`, `SETUP_PARAMETERS` y `synapse_ctx`), sin límite artificial de tiempo de ejecución y con salida en tiempo real. Si ya escribiste los módulos con `sandbox_write_file`, puedes omitir `code` y pasar solo `entrypoint` (ej: 'main.py').",
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {
                        "type": "string",
                        "description": "Opcional si el archivo `entrypoint` ya existe en el workspace. Código Python a escribir/ejecutar en `entrypoint`."
                    },
                    "entrypoint": {
                        "type": "string",
                        "description": "Opcional. Archivo principal a ejecutar dentro del workspace IDE (por defecto 'main.py' o el entrypoint activo)."
                    },
                    "backtest_dataset_id": {
                        "type": "string",
                        "description": "Opcional. `dataset_id` devuelto por `prepare_backtest_dataset` para inyectar en `df` el historial completo de 90–365 días en lugar de la ventana corta del gráfico."
                    },
                    "execute": {
                        "type": "boolean",
                        "description": "Por defecto true (escribe y ejecuta). Pasa false si solo deseas escribir el script en el editor sin ejecutarlo."
                    },
                    "open_ui": {
                        "type": "boolean",
                        "description": "Por defecto true: abre automáticamente el panel Quant Sandbox en la UI."
                    },
                    "tab": {
                        "type": "string",
                        "enum": ["terminal", "editor", "metrics"],
                        "description": "Pestaña a enfocar tras la acción ('terminal', 'editor' o 'metrics')."
                    },
                    "timeout": {
                        "type": "number",
                        "description": "Opcional. Tiempo máximo de ejecución en segundos. Omitir para ejecución sin límite de tiempo."
                    }
                }
            }
        }
    }
]


# ---------------------------------------------------------------------------
# MCP Tools de la Capa de Ejecución Kraken (cuenta privada del usuario)
# ---------------------------------------------------------------------------
KRAKEN_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "kraken_get_balances",
            "description": "Consulta los saldos de la cuenta de Kraken del usuario (Query Funds): balance por activo. Úsala cuando el usuario pregunte por sus saldos, fondos o disponibilidad de activos en Kraken.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kraken_get_portfolio",
            "description": "Consulta la cartera consolidada en Kraken: equity, balance neto de trading, margen y P&L no realizado, además de los saldos por activo. Úsala cuando el usuario pregunte por su portafolio, equity o rendimiento de la cuenta.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kraken_get_open_orders",
            "description": "Lista las órdenes abiertas en Kraken del usuario. Permite filtrar por símbolo. Úsala cuando el usuario pregunte por sus órdenes activas/abiertas.",
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "description": "Opcional. Filtrar por símbolo (ej: 'BTCUSDT')."},
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kraken_get_closed_orders",
            "description": "Lista las órdenes cerradas/históricas en Kraken del usuario (OrdersInfo). Úsala cuando el usuario pregunte por órdenes ejecutadas, canceladas o expiradas Previously.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kraken_get_trades",
            "description": "Consulta las operaciones ejecutadas (TradeHistory) en Kraken: fills con precio, volumen, comisión y par. Úsala cuando el usuario pregunte por sus operaciones/trades ejecutados.",
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "description": "Opcional. Filtrar por símbolo."},
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kraken_get_ledger",
            "description": "Consulta las entradas del libro mayor de Kraken (Ledgers): depósitos, retiros, trades, fees y ajustes. Úsala cuando el usuario pregunte por movimientos de cuenta/ledger.",
            "parameters": {
                "type": "object",
                "properties": {
                    "asset": {"type": "string", "description": "Opcional. Filtrar por activo (ej: 'USDT')."},
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kraken_get_bots",
            "description": "Lista los bots de ejecución automática del usuario (automatizaciones creadas desde setups con ejecución habilitada) con su estado ACTIVE/PAUSED/STOPPED. Úsala cuando el usuario pregunte por sus bots o automatizaciones.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kraken_get_executions",
            "description": "Lista las órdenes registradas por Synapse en la capa de ejecución (enviadas a Kraken spot o futuros) con su estado, identificador y enlace al setup. Úsala para dar seguimiento a los trades automáticos de los setups.",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {"type": "string", "description": "Opcional. Filtrar por estado (PENDING, OPEN, PARTIALLY_FILLED, FILLED, CANCELED, EXPIRED, ERROR)."},
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kraken_get_fees",
            "description": "Consulta las COMISIONES (tasas maker/taker) de Kraken para órdenes limit y market. En Kraken: la tasa MAKER aplica a órdenes limit que descansan en el libro (añaden liquidez) y la tasa TAKER a órdenes market (retiran liquidez). Devuelve las comisiones actuales del usuario según su volumen de 30 días, la tabla de niveles y el volumen. Usa el endpoint centralizado TradeVolume (fuente autoritativa para spot y futuros; los endpoints de comisiones de Futures fueron deprecados). Úsala cuando el usuario pregunte por comisiones, tarifas, fees o costos de operar en Kraken.",
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "description": "Opcional. Símbolo para consultar su par (ej: 'BTCUSDT' o 'BTC-PERP'). Si se omite, devuelve el volumen de 30 días sin comisiones por par."},
                    "include_schedule": {"type": "boolean", "description": "Opcional (default true). Incluir la tabla completa de niveles de comisiones por volumen."},
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kraken_cancel_order",
            "description": "Cancela una orden abierta en Kraken por su txid. LLÁMALA SOLO si el usuario pide explícitamente cancelar esa orden en esta conversación.",
            "parameters": {
                "type": "object",
                "properties": {
                    "txid": {"type": "string", "description": "ID de la orden a cancelar."},
                },
                "required": ["txid"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kraken_edit_order",
            "description": "Modifica el precio (y price2) de una orden abierta en Kraken. LLÁMALA SOLO si el usuario pide explícitamente modificar esa orden en esta conversación.",
            "parameters": {
                "type": "object",
                "properties": {
                    "txid": {"type": "string", "description": "ID de la orden a modificar."},
                    "pair": {"type": "string", "description": "Par Kraken de la orden (ej: 'XBTUSDT')."},
                    "price": {"type": "number", "description": "Nuevo precio (órdenes límite)."},
                    "price2": {"type": "number", "description": "Nuevo precio2 (limit/stop-limit)."},
                },
                "required": ["txid", "pair"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kraken_place_order",
            "description": "Coloca una orden manual en Kraken (limit o market). REQUIERE dos pasos: primero explica la orden y pide confirmación al usuario; solo cuando el usuario confirme explícitamente, vuelve a llamar con confirm=true. Nunca la llames sin confirmación previa del usuario. La ejecución automática de setups NO pasa por esta tool.",
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "description": "Símbolo de la app (ej: 'BTCUSDT'). Solo activos de la whitelist."},
                    "direction": {"type": "string", "enum": ["LONG", "SHORT"], "description": "LONG = compra, SHORT = venta."},
                    "order_type": {"type": "string", "enum": ["limit", "market"], "description": "Tipo de orden."},
                    "quantity": {"type": "number", "description": "Cantidad en unidades del activo base."},
                    "price": {"type": "number", "description": "Precio límite (obligatorio si order_type='limit')."},
                    "confirm": {"type": "boolean", "description": "Debe ser true SOLO después de que el usuario haya confirmado explícitamente."},
                },
                "required": ["symbol", "direction", "order_type", "quantity"],
            },
        },
    },
]

# Composición final expuesta al modelo: tools base + capa de ejecución Kraken.
CHAT_TOOLS = BASE_CHAT_TOOLS + KRAKEN_TOOLS


# Herramienta de busqueda web (solo se expone al modelo cuando el usuario la
# activa desde la barra de Acciones Rapidas). Backed by services.chat.web_search.
WEB_SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": "web_search",
        "description": "Busca informacion actualizada en internet. Usala cuando la respuesta dependa de datos externos que NO estan en los indicadores del terminal ni en el historial. NO la uses para el precio en vivo ni para senales tecnicas: eso viene exclusivamente del terminal.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Consulta PROFESIONAL que TU construyes a partir de lo que pidio el usuario. Usa operadores de busqueda avanzados para maximizar la precision de los resultados: terminos exactos entre comillas, exclusiones con -, operadores booleanos (OR, AND), site: si lo consideras necesario, etc. La query debe reflejar EXACTAMENTE el tema que pidio el usuario — cualquier coin, token, ticker, proyecto, protocolo, exchange o topico. NO la limites a Bitcoin/Ethereum ni sustituyas un major cuando el usuario pidio otra cosa."
                },
                "search_type": {
                    "type": "string",
                    "enum": ["web", "news"],
                    "description": "Tipo de busqueda: 'news' = resultados de prensa/medios/articulos recientes; 'web' (o omitir) = busqueda general sin restringir."
                },
                "time_range": {
                    "type": "string",
                    "enum": ["day", "week", "month", "year"],
                    "description": "Ventana de frescura. Usa 'day' o 'week' para noticias de mercado recientes."
                },
                "max_results": {
                    "type": "integer",
                    "description": "Numero maximo de resultados (por defecto 6, maximo 10)."
                }
            },
            "required": ["query"]
        }
    }
}


# Herramienta de lectura y scraping profundo de paginas web.
FETCH_PAGE_TOOL = {
    "type": "function",
    "function": {
        "name": "fetch_web_page",
        "description": "Entra a una URL y extrae su contenido de texto principal en formato Markdown estructurado y limpio de publicidad, scripts y menus. Tambien extrae enlaces internos para permitirte cambiar entre subpaginas (/docs, /whitepaper, /tokenomics, /page/2) y paginar contenidos extensos con chunk_index. Usala para leer en profundidad paginas descubiertas con web_search o provistas por el usuario.",
        "parameters": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "URL absoluta de la pagina web a leer (ej: 'https://docs.uniswap.org/contracts/v3/overview')."
                },
                "subpath": {
                    "type": "string",
                    "description": "Opcional. Subruta relativa para cambiar o navegar a otra pagina dentro del mismo sitio (ej: '/tokenomics', '/docs/architecture', '/page/2'). Si se provee, se resuelve contra la URL base."
                },
                "chunk_index": {
                    "type": "integer",
                    "description": "Indice del fragmento a leer (0 para el inicio, 1 para continuar si has_more es true)."
                }
            },
            "required": ["url"]
        }
    }
}


class NvidiaChatError(Exception):
    """Custom exception to carry specific error info from NVIDIA API."""
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def get_api_key() -> Optional[str]:
    key = os.environ.get(NVIDIA_API_KEY_ENV)
    if not key:
        logger.warning("NVIDIA_API_KEY not set in environment")
    return key
