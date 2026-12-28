"""Cliente de streaming SSE del agente NVIDIA (`nvidia_chat_stream`).

Emite eventos en tiempo real (type: thought / content / tool / done / error)
mientras el modelo razona y responde. Comparte con `nvidia_chat` el armado del
request via services.chat.context.resolve_request_context (aqui con
streaming=True). Los dos fallos de preparacion (NO_API_KEY / UNKNOWN_MODEL) se
convierten en un evento de error, igual que antes.

MAX_CONTINUATIONS: en razonadores, finish_reason='length' corta el informe; se
re-invoca hasta completarlo sin repetir. empty_rounds evita el bucle inoperante
cuando una ronda gasta todo el presupuesto en 'thinking'.
"""

import json
import logging
import queue
import threading
from urllib.request import Request

from services.chat.config import NvidiaChatError
from services.chat.context import build_tool_request_options, resolve_request_context
from services.chat.nvidia_http import (
    NvidiaStreamInterruptedError,
    iter_nvidia_sse_chunks,
)
from services.chat.tool_parsing import (
    StreamingSandboxToolTracker,
    StreamingXmlTagFilter,
    extract_xml_tool_calls,
    parse_tool_arguments,
)
from services.chat.tools import run_tool_call
from services.chat.tools_sandbox import merge_sandbox_state_from_action

logger = logging.getLogger(__name__)

# Compatibilidad con tests unitarios que parchean `services.chat.stream.urlopen`.
# En producción permanece en None y todo tráfico va por `requests.Session` (nvidia_http).
urlopen = None

# Maximo de rondas de tool-calling y de continuaciones por longitud.
MAX_TOOL_ROUNDS = 14
MAX_CONTINUATIONS = 6


def _open_stream_chunks(url, payload_dict, headers, timeout, streaming):
    """Abre el stream SSE usando `nvidia_http` (o `urlopen` si fue parcheado en tests)."""
    if urlopen is not None:
        req = Request(
            url,
            data=json.dumps(payload_dict).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urlopen(req, timeout=timeout) as resp:
            yield from _iter_chunks(resp, streaming)
        return

    yield from iter_nvidia_sse_chunks(
        url,
        payload_dict,
        headers,
        timeout=timeout,
        streaming=streaming,
    )


def _iter_chunks(resp, streaming=True):
    """Yield API chunks in a common shape for streamed and regular responses."""
    if not streaming:
        data = json.loads(resp.read().decode("utf-8"))
        for choice in data.get("choices", []):
            message = choice.get("message", {})
            delta = {
                key: message[key]
                for key in ("content", "reasoning_content")
                if message.get(key) is not None
            }
            if message.get("tool_calls"):
                delta["tool_calls"] = [
                    {**tool_call, "index": index}
                    for index, tool_call in enumerate(message["tool_calls"])
                ]
            yield {
                "choices": [{
                    "finish_reason": choice.get("finish_reason"),
                    "delta": delta,
                }],
            }
        return

    for raw_line in resp:
        line = raw_line.decode("utf-8").strip()
        if not line or line == "data: [DONE]":
            continue
        if not line.startswith("data: "):
            continue
        try:
            yield json.loads(line[6:])
        except Exception:
            pass


def nvidia_chat_stream(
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
):
    """Generates real-time SSE events for model reasoning (thoughts) and response content."""
    live_sandbox_state = dict(sandbox_state) if isinstance(sandbox_state, dict) else {}
    try:
        ctx = resolve_request_context(
            prompt, model_key, temperature, max_tokens, history,
            global_context, indicator_data, intent, web_search_enabled, streaming=True,
            geo_context=geo_context, owner_id=owner_id, sandbox_state=live_sandbox_state,
        )
    except NvidiaChatError as e:
        yield {"type": "error", "error": str(e), "error_code": e.code}
        return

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
    stream_response = ctx["stream"]
    initial_messages = ctx["initial_messages"]

    messages = list(initial_messages)
    tools_used = []
    answered = False
    xml_recovery_attempts = 0

    try:
        yield {"type": "agent_status", "agent": "prime", "status": "running"}

        # Pensamiento inicial transparente: Contexto operativo y Concurrencia MTF
        if intent in ("analysis", "ambiguous") and indicator_data:
            m_type = str(indicator_data.get("market", "crypto")).upper()
            sym = indicator_data.get("symbol", "")
            tf = indicator_data.get("timeframe", "")
            prov = str(indicator_data.get("provider", "")).upper()
            mtf_info = indicator_data.get("mtf_analysis") or {}
            c_score = mtf_info.get("confluence_score")
            c_align = mtf_info.get("alignment")

            header_thought = f"\n[⚙️ Contexto Operativo: {m_type} · {prov} · {sym} ({tf})]\n"
            if c_score is not None:
                header_thought += f"[⏱️ Concurrencia MTF: Puntuación de Confluencia {c_score:+d}/100 ({c_align})]\n"
            yield {"type": "thought", "chunk": header_thought}

            if mtf_info:
                mtf_event = {
                    "type": "tool",
                    "tool": "mtf_analysis",
                    "name": "mtf_analysis",
                    "confluence_score": c_score if c_score is not None else 0,
                    "alignment": c_align or "",
                    "macro_trend": mtf_info.get("macro_trend", "NEUTRAL"),
                    "evaluations": mtf_info.get("evaluations", []),
                    "coiled_squeezes": mtf_info.get("coiled_squeezes", []),
                    "conflicts": mtf_info.get("conflicts", ""),
                    "market": indicator_data.get("market", "crypto"),
                    "provider": indicator_data.get("provider", ""),
                    "symbol": indicator_data.get("symbol", ""),
                    "timeframe": indicator_data.get("timeframe", ""),
                }
                tools_used.append(mtf_event)
                yield mtf_event

            swarm_err = indicator_data.get("swarm_error")
            if swarm_err:
                yield {"type": "thought", "chunk": f"[⚠️ Enjambre Asimétrico reportó error: {swarm_err}. Continuando con análisis directo de Woody Prime]\n"}

            swarm_syn = indicator_data.get("swarm_synthesis")
            if isinstance(swarm_syn, dict) and swarm_syn:
                tf_reps = swarm_syn.get("timeframe_reports") or {}
                web_rep = swarm_syn.get("web_report") or {}
                manifest = swarm_syn.get("handoff_manifest") or {}
                if "specialists_completed" in manifest:
                    comp_list = manifest.get("specialists_completed") or []
                else:
                    comp_list = [
                        tf for tf, rep in tf_reps.items()
                        if isinstance(rep, dict) and rep.get("execution_mode") not in ("error", "timeout", "no_data")
                    ]
                fail_list = manifest.get("specialists_failed") or []
                expected_count = manifest.get("specialists_expected", 5)
                reported_list = manifest.get("specialists_reported")
                if not isinstance(reported_list, list):
                    reported_list = list(tf_reps.keys())
                pending_list = manifest.get("specialists_pending")
                if not isinstance(pending_list, list):
                    pending_list = [tf for tf in ("1d", "4h", "1h", "15m", "1m") if tf not in reported_list]
                web_enabled = manifest.get("web_enabled", bool(web_rep))
                web_ok = manifest.get("web_completed", bool(isinstance(web_rep, dict) and web_rep.get("queries_executed")))
                web_error = manifest.get("web_error")
                web_cnt = manifest.get("web_findings_count", len(web_rep.get("findings", [])) if isinstance(web_rep, dict) else 0)

                swarm_thought = (
                    f"[🐝 Enjambre Asimétrico Woody Prime: {len(comp_list)} especialistas MTF completados "
                    f"→ Acción={swarm_syn.get('recommended_action', 'WAIT')} ({swarm_syn.get('final_confluence', 0.0):+.1f}%)]\n"
                )
                if isinstance(web_rep, dict) and web_rep.get("queries_executed"):
                    swarm_thought += (
                        f"[🌐 Agente Web Asimétrico: {len(web_rep.get('queries_executed', []))} búsquedas tras hipótesis "
                        f"→ Sentimiento={web_rep.get('sentiment_bias', 'NEUTRAL')}]\n"
                    )
                swarm_thought += (
                    f"[📥 Handoff Verificado → Prime ({swarm_syn.get('orchestrator_model', model_key)}): "
                    f"{len(comp_list)}/{expected_count} especialistas exitosos; "
                    f"reportes={len(reported_list)}/{expected_count}; pendientes={pending_list} | "
                    f"Web: {'OK (' + str(web_cnt) + ' hallazgos)' if web_ok else ('Deshabilitado' if not web_enabled else 'Error/Sin datos')}]\n"
                )
                if web_error:
                    swarm_thought += f"[⚠️ Agente Web: {web_error}]\n"
                yield {"type": "thought", "chunk": swarm_thought}

                swarm_event = {
                    "type": "tool",
                    "tool": "woody_swarm",
                    "name": "woody_swarm",
                    "specialists_count": len(tf_reps),
                    "specialists_expected": expected_count,
                    "specialists_completed": comp_list,
                    "specialists_failed": fail_list,
                    "specialists_reported": reported_list,
                    "specialists_pending": pending_list,
                    "recommended_action": swarm_syn.get("recommended_action"),
                    "final_confluence": swarm_syn.get("final_confluence"),
                    "web_sentiment": web_rep.get("sentiment_bias") if isinstance(web_rep, dict) else None,
                    "web_completed": web_ok,
                    "web_findings_count": web_cnt,
                    "models_used": manifest.get("models_used", {}),
                }
                tools_used.append(swarm_event)
                yield swarm_event
                yield {
                    "type": "swarm_handoff",
                    "specialists_expected": expected_count,
                    "specialists_completed": comp_list,
                    "specialists_failed": fail_list,
                    "specialists_reported": reported_list,
                    "specialists_pending": pending_list,
                    "web_enabled": web_enabled,
                    "web_completed": web_ok,
                    "web_error": web_error,
                    "web_findings_count": web_cnt,
                    "prime_model": swarm_syn.get("orchestrator_model", model_key),
                    "models_used": manifest.get("models_used", {}),
                }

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
                # `tools` en TODAS las rondas: si desaparece, el modelo emite el
                # tool_call como texto (XML) y se filtra al usuario.
                **build_tool_request_options(ctx["model_config"], request_tools, tool_choice),
                "stream": stream_response,
            }
            tool_calls_acc = []
            round_content = []
            round_reasoning = []
            xml_filter = StreamingXmlTagFilter()
            sandbox_tracker = StreamingSandboxToolTracker()
            finish_reason = None
            stream_interrupted = False
            try:
                for chunk_json in _open_stream_chunks(
                    url, payload_dict, headers, timeout, stream_response
                ):
                    try:
                        choices = chunk_json.get("choices", [])
                        if not choices:
                            continue
                        if choices[0].get("finish_reason"):
                            finish_reason = choices[0]["finish_reason"]
                        delta = choices[0].get("delta", {})

                        # Stream real-time reasoning / thoughts
                        if "reasoning_content" in delta and delta["reasoning_content"]:
                            round_reasoning.append(delta["reasoning_content"])
                            yield {"type": "thought", "chunk": delta["reasoning_content"]}

                        # Stream real-time response content (filtrando etiquetas XML de tool_call)
                        if "content" in delta and delta["content"]:
                            clean_chunk = xml_filter.feed(delta["content"])
                            if clean_chunk:
                                round_content.append(clean_chunk)
                                yield {"type": "content", "chunk": clean_chunk}

                        # Accumulate tool calls (memoria, web o Sandbox IDE) y emitir deltas al editor en vivo
                        if "tool_calls" in delta and delta["tool_calls"]:
                            for tc in delta["tool_calls"]:
                                raw_idx = tc.get("index")
                                idx = int(raw_idx) if isinstance(raw_idx, (int, float)) else 0
                                while len(tool_calls_acc) <= idx:
                                    tool_calls_acc.append({"id": "", "function": {"name": "", "arguments": ""}})
                                if tc.get("id"):
                                    tool_calls_acc[idx]["id"] = tc["id"]
                                fn = tc.get("function", {})
                                if fn.get("name"):
                                    tool_calls_acc[idx]["function"]["name"] = fn["name"]
                                if fn.get("arguments"):
                                    tool_calls_acc[idx]["function"]["arguments"] += fn["arguments"]
                                cur_name = tool_calls_acc[idx]["function"]["name"]
                                if cur_name:
                                    for sb_ev in sandbox_tracker.process_delta(
                                        idx, cur_name, tool_calls_acc[idx]["function"]["arguments"]
                                    ):
                                        yield sb_ev
                    except Exception as chunk_err:
                        logger.debug(f"[NvidiaChatStream] Error procesando chunk SSE: {chunk_err}")
            except NvidiaStreamInterruptedError as inter_err:
                stream_interrupted = True
                logger.warning(f"[NvidiaChatStream] Stream SSE interrumpido en ronda {round_index}: {inter_err}")

            tail_chunk = xml_filter.flush()
            if tail_chunk:
                round_content.append(tail_chunk)
                yield {"type": "content", "chunk": tail_chunk}

            # Recuperar tool_calls XML filtradas en content/reasoning si el parser del modelo falló
            if not tool_calls_acc:
                xml_info = extract_xml_tool_calls(xml_filter.raw_text, "".join(round_reasoning))
                if xml_info["tool_calls"]:
                    tool_calls_acc = xml_info["tool_calls"]
                    logger.warning(
                        f"[NvidiaChatStream] Recuperados {len(tool_calls_acc)} tool_call(s) desde XML filtrado."
                    )
                elif (
                    xml_info["has_leaked_xml"]
                    and xml_recovery_attempts < 2
                    and round_index + 1 < MAX_TOOL_ROUNDS
                ):
                    xml_recovery_attempts += 1
                    logger.warning(
                        "[NvidiaChatStream] XML de herramienta truncado/huérfano detectado; solicitando reintento JSON limpio."
                    )
                    messages.append({
                        "role": "assistant",
                        "content": xml_info["cleaned_text"] or "Intenté ejecutar una herramienta.",
                    })
                    messages.append({
                        "role": "user",
                        "content": (
                            "SISTEMA: Tu respuesta anterior incluyó código o etiquetas XML de herramienta malformadas/truncadas "
                            "(como </parameter></function></tool_call>) sin usar function-calling JSON válido, por lo que no se ejecutó. "
                            "No escribas etiquetas XML en texto: llama a `run_sandbox_code` mediante tool-calling JSON válido con el "
                            "script Python completo bien indentado."
                        ),
                    })
                    continue

            # Sin tool_calls => la respuesta final fue streamiada en esta ronda.
            if not tool_calls_acc:
                if round_index == 0 and required_initial_tool:
                    yield {"type": "agent_status", "agent": "prime", "status": "error"}
                    if stream_interrupted:
                        yield {
                            "type": "error",
                            "error": "La conexión con el modelo se interrumpió antes de completar la llamada de datos.",
                            "error_code": "STREAM_TRUNCATED",
                        }
                    else:
                        yield {
                            "type": "error",
                            "error": (
                                "No se pudo verificar el proveedor de mercado seleccionado "
                                "mediante la herramienta de datos."
                            ),
                            "error_code": "MARKET_DATA_TOOL_REQUIRED",
                        }
                    return
                full_text = "".join(round_content)
                is_incomplete = (
                    finish_reason == "length"
                    or finish_reason is None
                    or stream_interrupted
                )
                if is_incomplete and not full_text.strip():
                    logger.warning(
                        "[NvidiaChatStream] Stream cerrado sin contenido útil (finish_reason=%s, interrupted=%s).",
                        finish_reason, stream_interrupted,
                    )
                    yield {"type": "agent_status", "agent": "prime", "status": "error"}
                    yield {
                        "type": "error",
                        "error": "La conexión con el modelo se cerró antes de generar una respuesta.",
                        "error_code": "STREAM_TRUNCATED",
                    }
                    return
                answered = True
                # Si el modelo se cortó por límite de tokens (finish_reason=='length')
                # o por truncamiento silencioso (finish_reason is None / corte de red),
                # continuar la generación hasta completar el informe, sin repetir.
                cont = 0
                empty_rounds = 0
                while is_incomplete and cont < MAX_CONTINUATIONS:
                    cont += 1
                    reason_label = "longitud" if finish_reason == "length" else "truncamiento silencioso"
                    logger.info(
                        f"[NvidiaChatStream] respuesta cortada por {reason_label}; "
                        f"continuando {cont}/{MAX_CONTINUATIONS}"
                    )
                    req_messages = messages + [
                        {"role": "assistant", "content": full_text},
                        {"role": "user", "content": "Continuá EXACTAMENTE desde donde quedaste, sin repetir lo ya escrito y sin títulos nuevos: completá la respuesta hasta el final."},
                    ]
                    cont_payload = {
                        "model": model_id,
                        "messages": req_messages,
                        **sampling,
                        "max_tokens": effective_max_tokens,
                        **request_options,
                        **build_tool_request_options(ctx["model_config"], request_tools, "none"),
                        "stream": stream_response,
                    }
                    more = []
                    cont_filter = StreamingXmlTagFilter()
                    finish_reason = None
                    cont_interrupted = False
                    try:
                        for cj in _open_stream_chunks(
                            url, cont_payload, headers, timeout, stream_response
                        ):
                            try:
                                ch2 = cj.get("choices", [])
                                if not ch2:
                                    continue
                                if ch2[0].get("finish_reason"):
                                    finish_reason = ch2[0]["finish_reason"]
                                d2 = ch2[0].get("delta", {})
                                if d2.get("reasoning_content"):
                                    yield {"type": "thought", "chunk": d2["reasoning_content"]}
                                if d2.get("content"):
                                    clean_more = cont_filter.feed(d2["content"])
                                    if clean_more:
                                        more.append(clean_more)
                                        yield {"type": "content", "chunk": clean_more}
                            except Exception:
                                pass
                    except NvidiaStreamInterruptedError as inter_cont:
                        cont_interrupted = True
                        logger.warning(f"[NvidiaChatStream] Continuación {cont} interrumpida: {inter_cont}")
                    cont_tail = cont_filter.flush()
                    if cont_tail:
                        more.append(cont_tail)
                        yield {"type": "content", "chunk": cont_tail}
                    full_text += "".join(more)
                    is_incomplete = (
                        finish_reason == "length"
                        or finish_reason is None
                        or cont_interrupted
                    )
                    if more:
                        empty_rounds = 0
                    else:
                        # En modelos de razonamiento una ronda de continuation puede
                        # gastar todo el presupuesto en 'thinking' y no emitir contenido
                        # visible (more vacio) con finish_reason='length'. No rendirse al
                        # primer vacio: reintentar hasta 2 seguidos antes de cortar.
                        empty_rounds += 1
                        if empty_rounds >= 2:
                            break  # sin progreso real: evitar bucle inoperante
                if is_incomplete and full_text.strip():
                    if finish_reason == "length":
                        yield {"type": "content", "chunk": "\n\n> \u26a0\ufe0f La respuesta se cort\u00f3 por el l\u00edmite de tokens del modelo."}
                    else:
                        logger.warning(
                            "[NvidiaChatStream] Respuesta truncada silenciosamente (finish_reason=%s).",
                            finish_reason,
                        )
                        yield {"type": "content", "chunk": "\n\n> \u26a0\ufe0f La conexi\u00f3n con el modelo se interrumpi\u00f3 antes de completar la respuesta."}
                break

            assistant_tool_msg = {"role": "assistant", "content": "", "tool_calls": []}
            for tc in tool_calls_acc:
                assistant_tool_msg["tool_calls"].append({
                    "id": tc.get("id") or "call_0",
                    "type": "function",
                    "function": tc.get("function", {})
                })
            messages.append(assistant_tool_msg)

            for tc in tool_calls_acc:
                fn = tc.get("function", {})
                fn_name = fn.get("name")
                raw_args = fn.get("arguments", "{}")
                args, parse_err = parse_tool_arguments(fn_name, raw_args)
                if parse_err:
                    result = {"success": False, "error": parse_err}
                    meta = {"tool": fn_name, "success": False}
                    tools_used.append(meta)
                    yield {
                        "type": "tool",
                        "tool": fn_name,
                        "name": fn_name,
                        "success": False,
                    }
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.get("id") or "call_0",
                        "name": fn_name,
                        "content": json.dumps(result, ensure_ascii=False),
                    })
                    continue

                query = args.get("query", prompt)
                stype = str(args.get("search_type") or args.get("source") or "web").lower() if fn_name == "web_search" else None
                if fn_name == "web_search":
                    label = "de noticias" if stype == "news" else "en la web"
                    yield {"type": "thought", "chunk": f"\n[🔍 Buscando {label}: '{query}']\n"}
                elif fn_name == "fetch_web_page":
                    u = args.get("url", "")
                    sp = args.get("subpath")
                    if sp:
                        yield {"type": "thought", "chunk": f"\n[🔄 Navegando a subpágina: '{sp}' en {u}]\n"}
                    else:
                        yield {"type": "thought", "chunk": f"\n[📖 Leyendo página web: '{u}']\n"}
                elif fn_name == "rename_chat_session":
                    yield {"type": "thought", "chunk": "\n[Actualizando el nombre de la sesión]\n"}
                elif fn_name == "create_trading_setup":
                    dir_s = args.get("direction", "LONG")
                    sym_s = args.get("symbol", "")
                    yield {"type": "thought", "chunk": f"\n[⚙️ Formulando y registrando setup {dir_s} para {sym_s} con confirmaciones técnicas]\n"}
                elif fn_name == "list_trading_setups":
                    yield {"type": "thought", "chunk": "\n[📋 Consultando setups de trading activos en la base de datos]\n"}
                elif fn_name == "update_trading_setup":
                    yield {"type": "thought", "chunk": "\n[🔄 Actualizando niveles o condiciones del setup]\n"}
                elif fn_name == "delete_trading_setup":
                    yield {"type": "thought", "chunk": "\n[🗑️ Cancelando/eliminando setup de trading]\n"}
                elif fn_name == "audit_past_performance":
                    sym = args.get("symbol")
                    target_txt = f" para {sym}" if sym else ""
                    yield {"type": "thought", "chunk": f"\n[📊 Auditando historial de aciertos, Win Rate y aprendizaje continuo de Woody{target_txt}]\n"}
                elif fn_name == "get_selected_market_data":
                    provider = (
                        "yahoo"
                        if indicator_data and indicator_data.get("market") == "stock"
                        else (indicator_data or {}).get("provider", "desconocido")
                    )
                    yield {
                        "type": "thought",
                        "chunk": f"\n[Verificando el feed de mercado seleccionado mediante MCP: {provider}]\n",
                    }
                elif fn_name == "control_sandbox_ui":
                    act = args.get("action", "open")
                    yield {"type": "thought", "chunk": f"\n[🖥️ Controlando interfaz Quant Sandbox ({act})]\n"}
                elif fn_name == "get_sandbox_state":
                    yield {"type": "thought", "chunk": "\n[🔎 Inspeccionando archivos y terminal del Quant Sandbox]\n"}
                elif fn_name == "sandbox_list_files":
                    yield {"type": "thought", "chunk": "\n[📁 Listando archivos del workspace IDE]\n"}
                elif fn_name == "sandbox_read_file":
                    yield {"type": "thought", "chunk": f"\n[📄 Leyendo archivo `{args.get('path', '')}`]\n"}
                elif fn_name == "sandbox_write_file":
                    yield {"type": "thought", "chunk": f"\n[✍️ Escribiendo módulo `{args.get('path', '')}` en el Sandbox IDE]\n"}
                elif fn_name == "sandbox_patch_file":
                    yield {"type": "thought", "chunk": f"\n[🛠️ Aplicando cambios puntuales en `{args.get('path', '')}`]\n"}
                elif fn_name == "sandbox_delete_file":
                    yield {"type": "thought", "chunk": f"\n[🗑️ Eliminando archivo `{args.get('path', '')}`]\n"}
                elif fn_name == "sandbox_rename_file":
                    yield {"type": "thought", "chunk": f"\n[✏️ Renombrando `{args.get('old_path', '')}` → `{args.get('new_path', '')}`]\n"}
                elif fn_name == "list_sandbox_templates":
                    yield {"type": "thought", "chunk": "\n[📚 Consultando plantillas cuantitativas del Quant Sandbox]\n"}
                elif fn_name == "list_sandbox_libraries":
                    yield {"type": "thought", "chunk": "\n[📦 Abriendo menú de librerías científicas y de backtesting del Quant Sandbox]\n"}
                elif fn_name == "prepare_backtest_dataset":
                    bt_days = args.get("days", 90)
                    bt_sym = args.get("symbol") or (indicator_data or {}).get("symbol", "")
                    yield {"type": "thought", "chunk": f"\n[📊 Descargando/preparando historial de backtesting ({bt_days} días · {bt_sym}) en almacén Redis dedicado...]\n"}
                elif fn_name == "run_sandbox_code":
                    exec_flag = str(args.get("execute", True)).lower() not in ("false", "0", "no")
                    ep_name = args.get("entrypoint") or args.get("path") or live_sandbox_state.get("entrypoint_path") or "main.py"
                    msg_txt = (
                        f"Ejecutando `{ep_name}` en el Quant Sandbox"
                        if exec_flag
                        else f"Escribiendo `{ep_name}` en el editor del Quant Sandbox"
                    )
                    yield {"type": "thought", "chunk": f"\n[⚡ {msg_txt}...]\n"}
                elif fn_name == "get_user_setup_parameters":
                    yield {"type": "thought", "chunk": "\n[🎛️ Consultando tu perfil y parámetros activos de setup]\n"}
                elif fn_name == "update_user_setup_parameters":
                    yield {"type": "thought", "chunk": "\n[⚙️ Actualizando tus parámetros y toggles de indicadores de setup en la base de datos]\n"}
                elif fn_name.startswith("kraken_"):
                    yield {"type": "thought", "chunk": f"\n[🏦 Acceso MCP a la API privada de Kraken: '{fn_name}']\n"}
                else:
                    yield {"type": "thought", "chunk": f"\n[Accediendo a memoria MCP: '{query}']\n"}

                if fn_name in ("web_search", "fetch_web_page"):
                    yield {"type": "agent_status", "agent": "web", "status": "running"}

                is_live_sandbox_exec = (
                    fn_name == "run_sandbox_code"
                    and str(args.get("execute", True)).lower() not in ("false", "0", "no")
                )
                if is_live_sandbox_exec:
                    open_ui_flag = str(args.get("open_ui", True)).lower() not in ("false", "0", "no")
                    ep_name = args.get("entrypoint") or args.get("path") or live_sandbox_state.get("entrypoint_path") or "main.py"
                    yield {
                        "type": "sandbox_exec_start",
                        "open_sandbox": open_ui_flag,
                        "tab": args.get("tab") or "terminal",
                        "entrypoint": ep_name,
                    }
                    exec_queue: queue.Queue = queue.Queue()

                    def _exec_worker():
                        try:
                            r_out, m_out = run_tool_call(
                                fn_name, args,
                                prompt=prompt, owner_id=owner_id, current_session_id=current_session_id,
                                indicator_data=indicator_data,
                                sandbox_state=live_sandbox_state,
                                on_output_chunk=lambda s_name, chunk: exec_queue.put(("chunk", s_name, chunk)),
                            )
                            exec_queue.put(("done", r_out, m_out))
                        except Exception as exec_exc:
                            exec_queue.put(("err", exec_exc, None))

                    t_exec = threading.Thread(target=_exec_worker, daemon=True)
                    t_exec.start()
                    result, meta = {}, {}
                    while True:
                        try:
                            kind, p1, p2 = exec_queue.get(timeout=0.5)
                        except queue.Empty:
                            continue
                        if kind == "chunk":
                            yield {"type": "sandbox_output_delta", "stream": p1, "chunk": p2}
                        elif kind == "done":
                            result, meta = p1, p2
                            break
                        elif kind == "err":
                            raise p1
                    t_exec.join(timeout=1.0)
                else:
                    result, meta = run_tool_call(
                        fn_name, args,
                        prompt=prompt, owner_id=owner_id, current_session_id=current_session_id,
                        indicator_data=indicator_data,
                        sandbox_state=live_sandbox_state,
                    )
                if isinstance(meta, dict) and meta.get("sandbox_action"):
                    merge_sandbox_state_from_action(live_sandbox_state, meta["sandbox_action"])
                updated_setup_profile = meta.pop("profile", None) if isinstance(meta, dict) else None
                tools_used.append(meta)

                if fn_name in ("web_search", "fetch_web_page"):
                    web_failed = bool(isinstance(result, dict) and result.get("error"))
                    yield {"type": "agent_status", "agent": "web", "status": "error" if web_failed else "done"}

                if fn_name == "web_search":
                    yield {
                        "type": "tool",
                        "tool": "web_search",
                        "name": "web_search",
                        "query": query,
                        "search_type": stype,
                        "source": stype,
                        "found": result.get("count", 0),
                        "results": result.get("results", []),
                        "provider": result.get("provider"),
                    }
                elif fn_name == "fetch_web_page":
                    yield {
                        "type": "tool",
                        "tool": "fetch_web_page",
                        "name": "fetch_web_page",
                        "url": result.get("url") or args.get("url", ""),
                        "title": result.get("title", ""),
                        "subpath": args.get("subpath"),
                        "word_count": result.get("word_count", 0),
                        "chunk_index": result.get("chunk_index", 0),
                        "total_chunks": result.get("total_chunks", 1),
                        "has_more": bool(result.get("has_more")),
                        "error": result.get("error"),
                    }
                elif fn_name == "rename_chat_session":
                    if result.get("renamed"):
                        yield {
                            "type": "session_renamed",
                            "session_id": result["session_id"],
                            "title": result["title"],
                        }
                    else:
                        yield {"type": "thought", "chunk": f"\n[No se pudo actualizar el título: {result.get('error')}]\n"}
                elif fn_name == "create_trading_setup":
                    yield {
                        "type": "tool",
                        "tool": "create_trading_setup",
                        "name": "create_trading_setup",
                        "success": result.get("success"),
                        "setup": result.get("setup"),
                    }
                elif fn_name == "list_trading_setups":
                    yield {
                        "type": "tool",
                        "name": "list_trading_setups",
                        "count": result.get("count"),
                    }
                elif fn_name == "update_trading_setup":
                    yield {
                        "type": "tool",
                        "name": "update_trading_setup",
                        "success": result.get("success"),
                        "setup": result.get("setup"),
                    }
                elif fn_name == "delete_trading_setup":
                    yield {
                        "type": "tool",
                        "name": "delete_trading_setup",
                        "deleted": result.get("deleted"),
                    }
                elif fn_name == "get_selected_market_data":
                    yield {
                        "type": "tool",
                        "name": "get_selected_market_data",
                        "provider": result.get("provider"),
                        "symbol": result.get("symbol"),
                        "available": result.get("available"),
                    }
                elif fn_name in (
                    "control_sandbox_ui",
                    "get_sandbox_state",
                    "sandbox_list_files",
                    "sandbox_read_file",
                    "sandbox_write_file",
                    "sandbox_patch_file",
                    "sandbox_delete_file",
                    "sandbox_rename_file",
                    "list_sandbox_templates",
                    "list_sandbox_libraries",
                    "prepare_backtest_dataset",
                    "run_sandbox_code",
                ):
                    if meta.get("sandbox_action"):
                        yield {
                            "type": "sandbox_action",
                            **meta["sandbox_action"],
                        }
                    yield {
                        "type": "tool",
                        "tool": fn_name,
                        "name": fn_name,
                        "success": result.get("success", True),
                        "path": meta.get("path"),
                        "entrypoint": meta.get("entrypoint"),
                        "execution_time_ms": meta.get("execution_time_ms"),
                        "metrics_count": meta.get("metrics_count"),
                        "installed_count": meta.get("installed_count"),
                        "total_count": meta.get("total_count"),
                        "dataset_id": meta.get("dataset_id"),
                        "candles_count": meta.get("candles_count"),
                        "days_covered": meta.get("days_covered"),
                        "days_requested": meta.get("days_requested"),
                        "symbol": meta.get("symbol"),
                        "interval": meta.get("interval"),
                        "provider": meta.get("provider"),
                        "order_flow_source": meta.get("order_flow_source"),
                        "is_partial_coverage": meta.get("is_partial_coverage"),
                    }
                elif fn_name == "get_user_setup_parameters":
                    yield {
                        "type": "tool",
                        "tool": "get_user_setup_parameters",
                        "name": "get_user_setup_parameters",
                        "preset_name": result.get("preset_name"),
                        "active_count": result.get("active_count"),
                        "total_count": result.get("total_count"),
                    }
                elif fn_name == "update_user_setup_parameters":
                    if updated_setup_profile:
                        yield {
                            "type": "setup_params_updated",
                            "profile": updated_setup_profile,
                        }
                    yield {
                        "type": "tool",
                        "tool": "update_user_setup_parameters",
                        "name": "update_user_setup_parameters",
                        "success": result.get("success"),
                        "preset_name": result.get("preset_name"),
                        "active_count": result.get("active_count"),
                        "total_count": result.get("total_count"),
                    }
                elif fn_name == "audit_past_performance":
                    yield {
                        "type": "tool",
                        "tool": "audit_past_performance",
                        "name": "audit_past_performance",
                        "total_setups": meta.get("total_setups"),
                        "win_rate": meta.get("win_rate"),
                    }
                elif fn_name.startswith("kraken_"):
                    yield {
                        "type": "tool",
                        "tool": fn_name,
                        "name": fn_name,
                        "success": result.get("success", True),
                        "error": result.get("error"),
                    }
                else:
                    yield {
                        "type": "tool",
                        "tool": "search_chat_history",
                        "query": query,
                        "found": result.get("found_records", 0),
                    }

                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.get("id") or "call_0",
                    "name": fn_name,
                    "content": json.dumps(result, ensure_ascii=False),
                })

        if not answered:
            # Se agotaron las rondas de herramientas sin que el modelo redacte una
            # respuesta final. Conservamos 'tools' con tool_choice='none' para evitar
            # que el chat template degrade a XML crudo (<tool_call>) hacia el usuario.
            logger.info("[NvidiaChatStream] rondas agotadas; forzando respuesta final")
            final_messages = messages + [{
                "role": "user",
                "content": (
                    "Has alcanzado el límite de rondas de herramientas. No llames más herramientas ni emitas "
                    "etiquetas XML <tool_call>; sintetiza ahora la respuesta final para el usuario usando únicamente "
                    "los resultados ya obtenidos."
                ),
            }]
            final_payload = {
                "model": model_id,
                "messages": final_messages,
                **sampling,
                "max_tokens": effective_max_tokens,
                **request_options,
                **build_tool_request_options(ctx["model_config"], request_tools, "none"),
                "stream": stream_response,
            }
            final_filter = StreamingXmlTagFilter()
            final_chunks = []
            final_finish_reason = None
            final_interrupted = False
            try:
                for chunk_json in _open_stream_chunks(
                    url, final_payload, headers, timeout, stream_response
                ):
                    try:
                        choices = chunk_json.get("choices", [])
                        if not choices:
                            continue
                        if choices[0].get("finish_reason"):
                            final_finish_reason = choices[0]["finish_reason"]
                        delta = choices[0].get("delta", {})
                        if delta.get("reasoning_content"):
                            yield {"type": "thought", "chunk": delta["reasoning_content"]}
                        if delta.get("content"):
                            clean_final = final_filter.feed(delta["content"])
                            if clean_final:
                                final_chunks.append(clean_final)
                                yield {"type": "content", "chunk": clean_final}
                    except Exception:
                        pass
            except NvidiaStreamInterruptedError as inter_final:
                final_interrupted = True
                logger.warning(f"[NvidiaChatStream] Síntesis final interrumpida: {inter_final}")
            final_tail = final_filter.flush()
            if final_tail:
                final_chunks.append(final_tail)
                yield {"type": "content", "chunk": final_tail}

            final_text = "".join(final_chunks)
            if final_finish_reason == "length" and final_text.strip():
                yield {"type": "content", "chunk": "\n\n> \u26a0\ufe0f La respuesta se cort\u00f3 por el l\u00edmite de tokens del modelo."}
            elif final_finish_reason is None or final_interrupted:
                if final_text.strip():
                    logger.warning(
                        "[NvidiaChatStream] Síntesis final truncada silenciosamente (finish_reason=%s).",
                        final_finish_reason,
                    )
                    yield {"type": "content", "chunk": "\n\n> \u26a0\ufe0f La conexi\u00f3n con el modelo se interrumpi\u00f3 antes de completar la respuesta."}
                else:
                    yield {"type": "agent_status", "agent": "prime", "status": "error"}
                    yield {
                        "type": "error",
                        "error": "La conexión con el modelo se cerró antes de completar la respuesta.",
                        "error_code": "STREAM_TRUNCATED",
                    }
                    return

        yield {"type": "agent_status", "agent": "prime", "status": "done"}
        yield {"type": "done", "model": model_key, "memory_accessed": tools_used}

    except Exception as e:
        logger.error(f"[NvidiaChatStream] Error: {e}")
        yield {"type": "agent_status", "agent": "prime", "status": "error"}
        yield {"type": "error", "error": str(e), "error_code": "STREAM_ERROR"}
