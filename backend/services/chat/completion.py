"""Cliente de completions NVIDIA no-streaming (`nvidia_chat`).

Ejecuta el loop iterativo de tool-calling (memoria MCP + web_search) y
devuelve (texto, tools_used). Todo el armado del request (credenciales,
modelo, sampling, system prompt, headers, herramientas, mensajes) se resuelve
en services.chat.context.resolve_request_context; aqui solo vive la ronda de
llamadas y el manejo de errores HTTP/URL/JSON, lanzando NvidiaChatError.
"""

import json
import logging
from urllib.request import Request
from urllib.error import URLError, HTTPError

from services.chat.config import NvidiaChatError
from services.chat.context import build_tool_request_options, resolve_request_context
from services.chat.nvidia_http import NvidiaHttpError, post_chat_json
from services.chat.tool_parsing import extract_xml_tool_calls, parse_tool_arguments
from services.chat.tools import run_tool_call
from services.chat.tools_sandbox import merge_sandbox_state_from_action

logger = logging.getLogger(__name__)

# Compatibilidad con tests unitarios que parchean `services.chat.completion.urlopen`.
# En producción permanece en None y todo tráfico va por `requests.Session` (nvidia_http).
urlopen = None

# Maximo de rondas de tool-calling antes de forzar una sintesis final sin tools.
MAX_TOOL_ROUNDS = 8


def _post_chat(url, payload_dict, headers, timeout):
    """Envía POST JSON usando `nvidia_http` (o `urlopen` si fue parcheado en tests)."""
    if urlopen is not None:
        req = Request(
            url,
            data=json.dumps(payload_dict).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    return post_chat_json(url, payload_dict, headers, timeout=timeout)


def nvidia_chat(
    prompt: str,
    model_key: str = "nvidia-nemotron",
    temperature: float | None = None,
    max_tokens: int | None = None,
    history: list | None = None,
    global_context: str | None = None,
    indicator_data: dict | None = None,
    intent: str = "analysis",
    owner_id=None,
    current_session_id: str | None = None,
    web_search_enabled: bool = False,
    geo_context: dict | None = None,
    sandbox_state: dict | None = None,
) -> tuple[str, list]:
    """Call the NVIDIA API with MCP-style tool calling support for memory recall.
    Returns (response_text, tools_used). Raises NvidiaChatError on failure."""
    live_sandbox_state = dict(sandbox_state) if isinstance(sandbox_state, dict) else {}
    ctx = resolve_request_context(
        prompt, model_key, temperature, max_tokens, history,
        global_context, indicator_data, intent, web_search_enabled, streaming=False,
        geo_context=geo_context, owner_id=owner_id, sandbox_state=live_sandbox_state,
    )
    model_id = ctx["model_id"]
    model_name = ctx["model_name"]
    request_options = ctx["request_options"]
    timeout = ctx["timeout"]
    sampling = ctx["sampling"]
    effective_max_tokens = ctx["effective_max_tokens"]
    url = ctx["url"]
    headers = ctx["headers"]
    request_tools = ctx["request_tools"]
    required_initial_tool = ctx["required_initial_tool"]
    initial_messages = ctx["initial_messages"]

    messages = list(initial_messages)
    tools_used = []
    xml_recovery_attempts = 0

    try:
        for round_index in range(MAX_TOOL_ROUNDS):
            tool_choice = "auto"
            if round_index == 0 and required_initial_tool:
                tool_choice = {
                    "type": "function",
                    "function": {"name": required_initial_tool},
                }
            payload_dict = {
                "model": model_id,
                "messages": messages,
                **sampling,
                "max_tokens": effective_max_tokens,
                **request_options,
                # `tools` se mantiene en TODAS las rondas: si desaparece, el modelo
                # emite el tool_call como texto (XML) y se filtra al usuario.
                **build_tool_request_options(ctx["model_config"], request_tools, tool_choice),
            }
            data = _post_chat(url, payload_dict, headers, timeout)
            choices = data.get("choices", [])
            if not choices:
                logger.error(f"NVIDIA API returned no choices: {data}")
                raise NvidiaChatError("El modelo no devolvió respuesta. Intenta de nuevo.", code="NO_CHOICES")

            choice_msg = choices[0].get("message", {})
            tool_calls = choice_msg.get("tool_calls", [])

            if not tool_calls:
                raw_content = choice_msg.get("content", "") or ""
                raw_reasoning = choice_msg.get("reasoning_content", "") or ""
                xml_info = extract_xml_tool_calls(raw_content, raw_reasoning)
                if xml_info["tool_calls"]:
                    tool_calls = xml_info["tool_calls"]
                    choice_msg = {"role": "assistant", "content": "", "tool_calls": tool_calls}
                    logger.warning(f"[NvidiaChat] Recuperados {len(tool_calls)} tool_call(s) desde XML en content")
                elif (
                    xml_info["has_leaked_xml"]
                    and xml_recovery_attempts < 2
                    and round_index + 1 < MAX_TOOL_ROUNDS
                ):
                    xml_recovery_attempts += 1
                    messages.append({
                        "role": "assistant",
                        "content": xml_info["cleaned_text"] or "Intenté ejecutar una herramienta.",
                    })
                    messages.append({
                        "role": "user",
                        "content": (
                            "SISTEMA: Tu turno anterior emitió etiquetas XML de herramienta malformadas/truncadas "
                            "sin ejecutarlas. Invoca `run_sandbox_code` mediante JSON válido sin etiquetas XML en texto."
                        ),
                    })
                    continue
                else:
                    if round_index == 0 and required_initial_tool:
                        raise NvidiaChatError(
                            "No se pudo verificar el proveedor de mercado seleccionado mediante la herramienta de datos.",
                            code="MARKET_DATA_TOOL_REQUIRED",
                        )
                    content = xml_info["cleaned_text"] if xml_info["has_leaked_xml"] else raw_content
                    if not content or not content.strip():
                        raise NvidiaChatError("El modelo devolvió una respuesta vacía.", code="EMPTY_RESPONSE")
                    return content.strip(), tools_used

            logger.info(f"[NvidiaChat] {model_name} requested {len(tool_calls)} tool call(s)")
            messages.append(choice_msg)
            for tc in tool_calls:
                fn = tc.get("function", {})
                fn_name = fn.get("name")
                raw_args = fn.get("arguments", "{}")
                args, parse_err = parse_tool_arguments(fn_name, raw_args)
                if parse_err:
                    result = {"success": False, "error": parse_err}
                    meta = {"tool": fn_name, "success": False}
                else:
                    result, meta = run_tool_call(
                        fn_name, args,
                        prompt=prompt, owner_id=owner_id, current_session_id=current_session_id,
                        indicator_data=indicator_data,
                        sandbox_state=live_sandbox_state,
                    )
                if isinstance(meta, dict) and meta.get("sandbox_action"):
                    merge_sandbox_state_from_action(live_sandbox_state, meta["sandbox_action"])
                tools_used.append(meta)
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.get("id"),
                    "name": fn_name,
                    "content": json.dumps(result, ensure_ascii=False),
                })

        # Se agotaron las rondas de herramientas: sintesis final conservando tools con tool_choice='none'.
        final_messages = messages + [{
            "role": "user",
            "content": (
                "Has alcanzado el límite de rondas de herramientas. No invoques más herramientas ni emitas "
                "etiquetas XML; sintetiza ahora la respuesta final para el usuario."
            ),
        }]
        payload_final = {
            "model": model_id,
            "messages": final_messages,
            **sampling,
            "max_tokens": effective_max_tokens,
            **request_options,
            **build_tool_request_options(ctx["model_config"], request_tools, "none"),
        }
        data_final = _post_chat(url, payload_final, headers, timeout)
        final_content = data_final.get("choices", [{}])[0].get("message", {}).get("content", "") or ""
        final_xml = extract_xml_tool_calls(final_content)
        clean_final = final_xml["cleaned_text"] if final_xml["has_leaked_xml"] else final_content
        return (clean_final.strip() if clean_final else ""), tools_used

    except (HTTPError, NvidiaHttpError) as e:
        if isinstance(e, NvidiaHttpError) and e.status_code is None:
            logger.error(f"NVIDIA API request failed for {model_id}: {e}")
            raise NvidiaChatError(f"No se pudo conectar al API de NVIDIA: {e}", code="URL_ERROR")
        status_code = e.status_code if isinstance(e, NvidiaHttpError) else e.code
        body = e.body if isinstance(e, NvidiaHttpError) else e.read().decode("utf-8", errors="replace")
        logger.error(f"NVIDIA API HTTP {status_code} for model {model_id}: {body}")

        # Si el modelo no soporta el parametro tools (HTTP 400), reintentar sin tools
        if (
            not required_initial_tool
            and status_code == 400
            and ("tool" in body.lower() or "schema" in body.lower() or "not supported" in body.lower())
        ):
            logger.warning(f"[NvidiaChat] Retrying without tools for {model_name}...")
            payload_no_tools = {
                "model": model_id,
                "messages": initial_messages,
                **sampling,
                "max_tokens": effective_max_tokens,
                **request_options,
            }
            try:
                data_retry = _post_chat(url, payload_no_tools, headers, timeout)
                content_retry = data_retry.get("choices", [{}])[0].get("message", {}).get("content", "")
                return content_retry.strip(), []
            except Exception as retry_err:
                logger.error(f"[NvidiaChat] Retry without tools also failed: {retry_err}")

        detail = ""
        try:
            err_json = json.loads(body)
            detail = err_json.get("detail", "") or err_json.get("message", "") or err_json.get("error", "")
            if isinstance(detail, dict):
                detail = detail.get("message", str(detail))
        except Exception:
            detail = body[:200] if body else ""
        raise NvidiaChatError(
            f"Error del modelo {model_name} (HTTP {status_code}): {detail or 'Error desconocido del API'}",
            code=f"HTTP_{status_code}"
        )
    except URLError as e:
        logger.error(f"NVIDIA API request failed for {model_id}: {e.reason}")
        raise NvidiaChatError(f"No se pudo conectar al API de NVIDIA: {e.reason}", code="URL_ERROR")
    except json.JSONDecodeError as e:
        logger.error(f"NVIDIA API invalid JSON for {model_id}: {e}")
        raise NvidiaChatError("Respuesta invalida del API de NVIDIA.", code="JSON_ERROR")
    except NvidiaChatError:
        raise
    except Exception as e:
        logger.exception(f"Unexpected NVIDIA API error for {model_id}: {e}")
        raise NvidiaChatError(f"Error inesperado: {str(e)}", code="UNEXPECTED")
