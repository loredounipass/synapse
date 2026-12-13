"""Utilidades de parseo resiliente y recuperación de tool-calls XML/JSON.

Centraliza la extracción, saneado y reparación de llamadas a herramientas para
`stream.py` y `completion.py`, evitando fugas de etiquetas XML (`<tool_call>`,
`<function=...>`, `<parameter=...>`, `</parameter></function></tool_call>`)
hacia el chat del usuario y recuperando argumentos JSON truncados.
"""

import json
import re
import time
from typing import Any, Dict, List, Optional, Tuple


_XML_BLOCK_RE = re.compile(
    r"<tool_call\b[^>]*>(.*?)</tool_call>",
    re.DOTALL | re.IGNORECASE,
)
_XML_FUNC_OPEN_RE = re.compile(
    r"<function(?:=|\s+name=[\"']?)([A-Za-z0-9_.\-]+)[\"']?\s*>",
    re.IGNORECASE,
)
_XML_PARAM_RE = re.compile(
    r"<parameter(?:=|\s+name=[\"']?)([A-Za-z0-9_.\-]+)[\"']?\s*>(.*?)</parameter>",
    re.DOTALL | re.IGNORECASE,
)
_XML_STRAY_TAG_RE = re.compile(
    r"</?(?:tool_call|function(?:=[^>]*)?|parameter(?:=[^>]*)?)\s*>",
    re.IGNORECASE,
)
_CODE_FIELD_START_RE = re.compile(r'"(?:code|content)"\s*:\s*"')
_PATH_FIELD_RE = re.compile(r'"(?:path|file_path|entrypoint)"\s*:\s*"((?:\\.|[^"\\])*)"')
_TAB_FIELD_RE = re.compile(r'"tab"\s*:\s*"((?:\\.|[^"\\])*)"')
_ACTION_FIELD_RE = re.compile(r'"action"\s*:\s*"((?:\\.|[^"\\])*)"')

_OPEN_BLOCK_PREFIXES = (
    "<tool_call",
    "<function=",
    "<function ",
    "<parameter=",
    "<parameter ",
)
_STRAY_TAG_PREFIXES = (
    "</parameter",
    "</function",
    "</tool_call",
    "<tool_call",
    "<function=",
    "<function ",
    "<parameter=",
    "<parameter ",
)


def _decode_json_string_prefix(raw_after_quote: str) -> str:
    """Decodifica caracteres escapados JSON hasta el cierre no escapado o fin de cadena."""
    out: List[str] = []
    i = 0
    n = len(raw_after_quote)
    while i < n:
        ch = raw_after_quote[i]
        if ch == '"':
            break
        if ch == "\\" and i + 1 < n:
            nxt = raw_after_quote[i + 1]
            if nxt == "n":
                out.append("\n")
                i += 2
                continue
            if nxt == "t":
                out.append("\t")
                i += 2
                continue
            if nxt == "r":
                out.append("\r")
                i += 2
                continue
            if nxt in ('"', "\\", "/"):
                out.append(nxt)
                i += 2
                continue
            if nxt == "u" and i + 5 < n:
                hex_part = raw_after_quote[i + 2:i + 6]
                try:
                    out.append(chr(int(hex_part, 16)))
                    i += 6
                    continue
                except ValueError:
                    pass
        out.append(ch)
        i += 1
    return "".join(out)


def _coerce_param_value(raw_val: str) -> Any:
    """Convierte valores XML de parámetros (booleanos, números, JSON) cuando aplica."""
    stripped = raw_val.strip()
    low = stripped.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low == "null":
        return None
    if stripped.startswith(("{", "[")):
        try:
            return json.loads(stripped)
        except Exception:
            return raw_val
    if re.fullmatch(r"[+-]?\d+", stripped):
        try:
            return int(stripped)
        except ValueError:
            pass
    if re.fullmatch(r"[+-]?\d+\.\d+", stripped):
        try:
            return float(stripped)
        except ValueError:
            pass
    # Conservar saltos/indentación en código Python (quitar solo salto inicial/final de etiqueta XML)
    if raw_val.startswith("\n"):
        raw_val = raw_val[1:]
    if raw_val.endswith("\n"):
        raw_val = raw_val[:-1]
    return raw_val


def parse_tool_arguments(fn_name: str, raw_args: Any) -> Tuple[Dict[str, Any], Optional[str]]:
    """Parsea los argumentos de un tool_call y repara JSON truncado cuando es recuperable."""
    if isinstance(raw_args, dict):
        return raw_args, None
    if raw_args is None:
        return {}, None

    raw_str = str(raw_args)
    if not raw_str.strip():
        return {}, None

    try:
        parsed = json.loads(raw_str)
        if isinstance(parsed, dict):
            return parsed, None
    except Exception:
        pass

    if fn_name in ("run_sandbox_code", "sandbox_write_file"):
        m = _CODE_FIELD_START_RE.search(raw_str)
        if m:
            salvaged_code = _decode_json_string_prefix(raw_str[m.end():])
            if salvaged_code.strip():
                path_match = _PATH_FIELD_RE.search(raw_str)
                salvaged_path = _decode_json_string_prefix(path_match.group(1)) if path_match else None
                try:
                    if not salvaged_path or salvaged_path.endswith(".py"):
                        compile(salvaged_code, "<sandbox>", "exec")
                    if fn_name == "sandbox_write_file" and salvaged_path:
                        return {"path": salvaged_path, "content": salvaged_code}, None
                    if fn_name == "run_sandbox_code":
                        res_dict = {"code": salvaged_code}
                        if salvaged_path:
                            res_dict["entrypoint"] = salvaged_path
                        return res_dict, None
                except SyntaxError:
                    return (
                        {},
                        f"Argumentos JSON truncados por límite de tokens en `{fn_name}` "
                        "(el script quedó incompleto). Vuelve a llamar con un JSON válido completo.",
                    )
        return (
            {},
            f"Argumentos JSON inválidos para `{fn_name}`. Llama de nuevo con JSON válido.",
        )

    if fn_name == "search_chat_history":
        return {"query": raw_str}, None

    return {}, f"Argumentos JSON inválidos o truncados para `{fn_name}`."


def extract_xml_tool_calls(text: str, reasoning_text: str = "") -> Dict[str, Any]:
    """Detecta y extrae tool-calls XML filtrados en texto o reasoning_content."""
    raw_text = text or ""
    raw_reasoning = reasoning_text or ""

    has_leaked_xml = bool(_XML_STRAY_TAG_RE.search(raw_text) or _XML_BLOCK_RE.search(raw_text))
    combined = raw_text

    # Si <tool_call> abrió en reasoning_content y cerró en content, reconstruirlo
    if "<tool_call" in raw_reasoning.lower() and "</tool_call>" in raw_text.lower() and "<tool_call" not in raw_text.lower():
        last_open = raw_reasoning.lower().rfind("<tool_call")
        combined = raw_reasoning[last_open:] + "\n" + raw_text
        has_leaked_xml = True

    recovered_calls: List[Dict[str, Any]] = []
    for idx, block_match in enumerate(_XML_BLOCK_RE.finditer(combined)):
        inner = block_match.group(1) or ""
        stripped_inner = inner.strip()

        # Formato JSON dentro de <tool_call>{...}</tool_call>
        if stripped_inner.startswith("{"):
            try:
                obj = json.loads(stripped_inner)
                name = obj.get("name") or (obj.get("function") or {}).get("name")
                params = obj.get("arguments") or obj.get("parameters") or {}
                if name:
                    recovered_calls.append({
                        "id": f"xml_call_{idx}",
                        "type": "function",
                        "function": {
                            "name": str(name),
                            "arguments": json.dumps(params, ensure_ascii=False) if isinstance(params, dict) else str(params),
                        },
                    })
                continue
            except Exception:
                pass

        fn_match = _XML_FUNC_OPEN_RE.search(inner)
        if not fn_match:
            continue
        fn_name = fn_match.group(1).strip()
        params: Dict[str, Any] = {}
        for p_match in _XML_PARAM_RE.finditer(inner):
            p_name = p_match.group(1).strip()
            p_val = p_match.group(2)
            if p_name == "code":
                # En scripts Python conservar espacios/indentación y quitar solo saltos envolventes
                val = p_val[1:] if p_val.startswith("\n") else p_val
                if val.endswith("\n"):
                    val = val[:-1]
                params[p_name] = val
            else:
                params[p_name] = _coerce_param_value(p_val)

        recovered_calls.append({
            "id": f"xml_call_{idx}",
            "type": "function",
            "function": {
                "name": fn_name,
                "arguments": json.dumps(params, ensure_ascii=False),
            },
        })

    cleaned = _XML_BLOCK_RE.sub("", raw_text)
    cleaned = _XML_STRAY_TAG_RE.sub("", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()

    return {
        "tool_calls": recovered_calls,
        "has_leaked_xml": has_leaked_xml,
        "cleaned_text": cleaned,
    }


def _pending_tag_prefix_len(buf: str) -> int:
    """Devuelve longitud de posible prefijo de etiqueta XML al final de `buf` (0 si no hay)."""
    last_lt = buf.rfind("<")
    if last_lt == -1:
        return 0
    tail = buf[last_lt:].lower()
    # Si ya contiene '>', no es un prefijo abierto sino etiqueta completa/texto
    if ">" in tail:
        return 0
    for prefix in _STRAY_TAG_PREFIXES:
        if prefix.startswith(tail) or tail.startswith(prefix):
            return len(buf) - last_lt
    return 0


class StreamingXmlTagFilter:
    """Filtro de streaming que retiene y limpia etiquetas XML de tool_call sin retrasar texto normal."""

    def __init__(self) -> None:
        self._buf = ""
        self._in_tool_block = False
        self.raw_text_parts: List[str] = []

    def feed(self, chunk: str) -> str:
        if not chunk:
            return ""
        self.raw_text_parts.append(chunk)
        self._buf += chunk
        emitted: List[str] = []

        while self._buf:
            low = self._buf.lower()
            if self._in_tool_block:
                close_idx = low.find("</tool_call>")
                if close_idx != -1:
                    self._buf = self._buf[close_idx + len("</tool_call>"):]
                    self._in_tool_block = False
                    continue
                # Mantener solo los últimos chars por si '</tool_call>' viene partido entre chunks
                if len(self._buf) > 32:
                    self._buf = self._buf[-32:]
                break

            # Buscar inicio de bloque XML completo (<tool_call...>) o etiqueta suelta (<function=, </parameter>, etc.)
            lt_idx = self._buf.find("<")
            if lt_idx == -1:
                emitted.append(self._buf)
                self._buf = ""
                break

            if lt_idx > 0:
                emitted.append(self._buf[:lt_idx])
                self._buf = self._buf[lt_idx:]
                low = self._buf.lower()

            # Ahora self._buf empieza con '<'
            gt_idx = self._buf.find(">")
            if gt_idx == -1:
                if _pending_tag_prefix_len(self._buf) > 0:
                    break
                # No es prefijo de tag tool_call (ej. 'ADX < 25'): emitir '<' y continuar
                emitted.append(self._buf[0])
                self._buf = self._buf[1:]
                continue

            tag_slice = self._buf[:gt_idx + 1]
            tag_low = tag_slice.lower()
            if tag_low.startswith("<tool_call"):
                self._in_tool_block = True
                self._buf = self._buf[gt_idx + 1:]
                continue
            if _XML_STRAY_TAG_RE.fullmatch(tag_slice) or tag_low.startswith(_OPEN_BLOCK_PREFIXES):
                # Suprimir etiqueta XML huérfana (</parameter>, </function>, </tool_call>, <function=...>)
                self._buf = self._buf[gt_idx + 1:]
                continue

            # Etiqueta HTML/comparación inofensiva (ej. '< b >' o '<a>')
            emitted.append(tag_slice)
            self._buf = self._buf[gt_idx + 1:]

        return "".join(emitted)

    def flush(self) -> str:
        if self._in_tool_block or not self._buf:
            self._buf = ""
            return ""
        clean_tail = _XML_STRAY_TAG_RE.sub("", self._buf)
        self._buf = ""
        return clean_tail

    @property
    def raw_text(self) -> str:
        return "".join(self.raw_text_parts)


SANDBOX_STREAMABLE_TOOLS = {
    "control_sandbox_ui",
    "list_sandbox_libraries",
    "list_sandbox_templates",
    "run_sandbox_code",
    "sandbox_write_file",
    "sandbox_patch_file",
}


class StreamingSandboxToolTracker:
    """Extrae en tiempo real path/tab/código desde deltas JSON de tool_calls.

    Permite abrir el panel Sandbox, cambiar de pestaña/archivo y mostrar el
    código escribiéndose en el editor sin esperar a que termine la respuesta del LLM.
    """

    def __init__(self, throttle_seconds: float = 0.04) -> None:
        self._throttle_seconds = throttle_seconds
        self._started_indices: set[int] = set()
        self._last_path: Dict[int, str] = {}
        self._last_code_len: Dict[int, int] = {}
        self._last_emit_ts: Dict[int, float] = {}

    def process_delta(self, idx: int, fn_name: str, accumulated_args: str) -> List[Dict[str, Any]]:
        if fn_name not in SANDBOX_STREAMABLE_TOOLS:
            return []

        events: List[Dict[str, Any]] = []
        raw_args = accumulated_args or ""

        path_match = _PATH_FIELD_RE.search(raw_args)
        current_path = None
        if path_match:
            try:
                current_path = json.loads(f'"{path_match.group(1)}"')
            except Exception:
                current_path = _decode_json_string_prefix(path_match.group(1))

        tab_match = _TAB_FIELD_RE.search(raw_args)
        current_tab = tab_match.group(1) if tab_match else None

        action_match = _ACTION_FIELD_RE.search(raw_args)
        current_action = action_match.group(1) if action_match else None

        if idx not in self._started_indices:
            self._started_indices.add(idx)
            target_tab = current_tab or ("editor" if fn_name in (
                "run_sandbox_code", "sandbox_write_file", "sandbox_patch_file",
                "list_sandbox_libraries", "list_sandbox_templates",
            ) else "terminal")
            if fn_name == "control_sandbox_ui" and current_action == "close":
                pass
            else:
                start_ev: Dict[str, Any] = {
                    "type": "sandbox_agent_start",
                    "action": "agent_start",
                    "open_sandbox": True,
                    "tab": target_tab,
                    "is_agent_writing": fn_name in ("run_sandbox_code", "sandbox_write_file", "sandbox_patch_file"),
                    "tool": fn_name,
                }
                if current_path:
                    start_ev["path"] = current_path
                    self._last_path[idx] = current_path
                events.append(start_ev)

        if current_path and self._last_path.get(idx) != current_path:
            self._last_path[idx] = current_path
            events.append({
                "type": "sandbox_focus_file",
                "action": "focus_file",
                "open_sandbox": True,
                "tab": "editor",
                "path": current_path,
                "is_agent_writing": fn_name in ("run_sandbox_code", "sandbox_write_file", "sandbox_patch_file"),
            })

        if fn_name in ("run_sandbox_code", "sandbox_write_file"):
            code_match = _CODE_FIELD_START_RE.search(raw_args)
            if code_match:
                partial_code = _decode_json_string_prefix(raw_args[code_match.end():])
                prev_len = self._last_code_len.get(idx, 0)
                now = time.monotonic()
                if len(partial_code) > prev_len and (now - self._last_emit_ts.get(idx, 0.0) >= self._throttle_seconds):
                    self._last_code_len[idx] = len(partial_code)
                    self._last_emit_ts[idx] = now
                    events.append({
                        "type": "sandbox_code_delta",
                        "path": current_path or self._last_path.get(idx),
                        "code": partial_code,
                        "is_agent_writing": True,
                    })

        return events

