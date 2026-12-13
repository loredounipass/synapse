"""Contexto de request compartido por los flujos de chat (agente NVIDIA).

Centraliza lo que `nvidia_chat` (completion) y `nvidia_chat_stream` (streaming)
repetian identico: validacion de credenciales/modelo, resolucion de parametros
de inferencia POR MODELO, system prompt, sampling, headers, herramientas y el
armado de mensajes con historial. `build_messages` vive aqui por ser el arma
compartida de historial que ambos consumen.

`resolve_request_context` lanza NvidiaChatError (codes NO_API_KEY /
UNKNOWN_MODEL) en los dos fallos de preparacion; el caller no-streaming deja
propagar el error y el streaming lo captura para emitir su evento de error,
conservando exactamente los mismos mensajes y codigos que antes.
"""

import logging
import re

from services.chat.config import (
    NVIDIA_API_BASE,
    REQUEST_TIMEOUT,
    AVAILABLE_MODELS,
    CHAT_TOOLS,
    WEB_SEARCH_TOOL,
    FETCH_PAGE_TOOL,
    NvidiaChatError,
    get_api_key,
)
from services.chat.prompt import get_trading_system_prompt
from services.setups.parameters_service import build_active_setup_policy

logger = logging.getLogger(__name__)

# Valores por defecto de inferencia cuando el modelo no los especifica.
DEFAULT_TEMPERATURE = 0.6
DEFAULT_MAX_TOKENS = 8192
# Tope de salida para respuestas casuales (charla breve, sin analisis).
CASUAL_MAX_TOKENS = 512


def build_tool_request_options(model_config: dict, request_tools: list, tool_choice) -> dict:
    """Arma tools/tool_choice sin enviar campos no admitidos por el modelo."""
    if model_config.get("supports_tool_choice", True):
        return {"tools": request_tools, "tool_choice": tool_choice}
    if tool_choice == "none":
        return {}
    return {"tools": request_tools}


def _feed_provenance(msg: dict, active_provider: str | None) -> str:
    """Etiqueta el analisis pasado con el feed que lo produjo.

    Cada respuesta del agente se guarda con su proveedor (metadata del mensaje),
    asi que al repetir el historial se le dice al modelo de donde salio cada
    numero. Sin esto, un analisis hecho con Coinbase vuelve al prompt como texto
    suelto y, tras cambiar a Binance, el modelo lo presenta como si fuera el feed
    activo (mezcla de exchanges en la misma sesion).
    """
    provider = msg.get("provider")
    if not isinstance(provider, str) or not provider:
        return ""
    parts = [provider.upper()]
    if msg.get("symbol"):
        parts.append(str(msg["symbol"]))
    if msg.get("timeframe"):
        parts.append(str(msg["timeframe"]))
    tag = " · ".join(parts)
    if active_provider and provider.lower() != str(active_provider).lower():
        return (
            f"[Analisis previo con feed {tag}. El feed ACTIVO es "
            f"{str(active_provider).upper()}: NO reutilices estos valores como si "
            f"vinieran del feed actual, vuelve a la herramienta "
            "`get_selected_market_data`.]\n"
        )
    return f"[Analisis previo con feed {tag}]\n"


def build_messages(
    prompt: str,
    system_prompt: str,
    history: list | None = None,
    active_provider: str | None = None,
) -> list[dict]:
    """Arma la lista de mensajes: system + historial filtrado + prompt actual.

    `active_provider` (opcional) es el feed seleccionado en esta request; se usa
    solo para marcar las respuestas guardadas que provenian de OTRO exchange.
    """
    messages = [{"role": "system", "content": system_prompt}]
    if history:
        for msg in history:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            if role in ("user", "assistant") and content:
                if role == "assistant":
                    content = _feed_provenance(msg, active_provider) + content
                messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": prompt})
    return messages


def resolve_request_context(
    prompt: str,
    model_key: str,
    temperature: float | None,
    max_tokens: int | None,
    history: list | None,
    global_context: str | None,
    indicator_data: dict | None,
    intent: str,
    web_search_enabled: bool,
    streaming: bool,
    geo_context: dict | None = None,
    owner_id=None,
    setup_policy: dict | None = None,
    sandbox_state: dict | None = None,
) -> dict:
    """Resuelve todo lo comun a una llamada al API y lo devuelve en un dict.

    `streaming=True` anade el header Accept: text/event-stream solo si el modelo
    tiene stream habilitado. No realiza la peticion: solo prepara credenciales,
    modelo, sampling, system prompt, herramientas y mensajes iniciales.
    """
    api_key = get_api_key()
    if not api_key:
        raise NvidiaChatError("NVIDIA_API_KEY no está configurado en el servidor.", code="NO_API_KEY")

    model_config = AVAILABLE_MODELS.get(model_key)
    if not model_config:
        raise NvidiaChatError(f"Modelo desconocido: {model_key}", code="UNKNOWN_MODEL")
    model_id = model_config["id"]
    model_name = model_config["name"]
    timeout = float(model_config.get("timeout", REQUEST_TIMEOUT))

    # Los indicadores solo alimentan el system prompt en intents de analisis;
    # en casual/chat se omiten para no inflar el contexto.
    effective_data = indicator_data if intent in ('analysis', 'ambiguous') else None
    resolved_geo = geo_context or (indicator_data.get('geo_context') if isinstance(indicator_data, dict) else None)
    has_sandbox_context = isinstance(sandbox_state, dict) and bool(
        sandbox_state.get("is_open") or sandbox_state.get("last_output") or sandbox_state.get("files")
    )
    is_sandbox_code_prompt = bool(
        re.search(
            r"\b(sandbox|backtest(?:ing)?|python|script|simulaci[oó]n|kelly|monte\s*carlo|archivo|m[oó]dulo|c[oó]digo|ide)\b",
            prompt or "",
            re.IGNORECASE,
        )
        or (
            has_sandbox_context
            and re.search(
                r"\b(error|traceback|fall[oó]|corrige|arregla|debug|terminal|log|stdout|stderr|c[oó]digo|archivo|m[oó]dulo)\b",
                prompt or "",
                re.IGNORECASE,
            )
        )
    )
    is_setup_or_sandbox_prompt = bool(
        is_sandbox_code_prompt
        or re.search(
            r"\b(setup|par[aá]metros?|indicador(?:es)?|activa|desactiva)\b",
            prompt or "",
            re.IGNORECASE,
        )
    )
    effective_setup_policy = setup_policy
    if effective_setup_policy is None and (intent in ("analysis", "ambiguous") or is_setup_or_sandbox_prompt):
        effective_setup_policy = build_active_setup_policy(owner_id)

    system_prompt = get_trading_system_prompt(
        effective_data,
        global_context,
        model_name,
        intent=intent,
        web_search_enabled=web_search_enabled,
        geo_context=resolved_geo,
        setup_policy=effective_setup_policy,
        sandbox_state=sandbox_state,
    )

    # Resuelve los parametros de inferencia POR MODELO (ver AVAILABLE_MODELS),
    # salvo que el caller los pase explicitos. top_p solo se envia cuando el
    # modelo lo admite; Kimi K3.1 Pro lo mantiene fijo en el endpoint.
    if temperature is None:
        temperature = float(model_config.get("temperature", DEFAULT_TEMPERATURE))
    cfg_max = int(model_config.get("max_tokens", DEFAULT_MAX_TOKENS))
    if intent == "casual" and not is_setup_or_sandbox_prompt:
        effective_max_tokens = int(model_config.get("casual_max_tokens", CASUAL_MAX_TOKENS))
    else:
        effective_max_tokens = int(max_tokens) if max_tokens else cfg_max
    sampling = {"temperature": temperature}
    if model_config.get("top_p") is not None:
        sampling["top_p"] = float(model_config["top_p"])
    if model_config.get("top_k") is not None:
        sampling["top_k"] = int(model_config["top_k"])

    url = f"{NVIDIA_API_BASE}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    stream_response = bool(model_config.get("stream", True)) if streaming else False
    if stream_response:
        headers["Accept"] = "text/event-stream"

    request_tools = list(CHAT_TOOLS)
    if web_search_enabled:
        request_tools.append(WEB_SEARCH_TOOL)
        request_tools.append(FETCH_PAGE_TOOL)
    required_initial_tool = (
        "get_selected_market_data"
        if intent in ("analysis", "ambiguous")
        and indicator_data is not None
        and not is_sandbox_code_prompt
        and model_config.get("supports_tool_choice", True)
        else None
    )

    initial_messages = build_messages(
        prompt, system_prompt, history,
        active_provider=(indicator_data or {}).get("provider"),
    )

    return {
        "api_key": api_key,
        "model_config": model_config,
        "stream": stream_response,
        "model_id": model_id,
        "model_name": model_name,
        "request_options": model_config.get("request_options", {}),
        "timeout": timeout,
        "system_prompt": system_prompt,
        "sampling": sampling,
        "effective_max_tokens": effective_max_tokens,
        "url": url,
        "headers": headers,
        "request_tools": request_tools,
        "required_initial_tool": required_initial_tool,
        "initial_messages": initial_messages,
    }
