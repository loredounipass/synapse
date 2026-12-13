"""Manejadores MCP para que Woody Agent controle el entorno Quant Sandbox IDE.

Permite al modelo:
- Abrir/cerrar/cambiar pestañas del panel Sandbox en la UI (`control_sandbox_ui`).
- Gestionar un sistema de archivos modular tipo IDE (`sandbox_list_files`, `sandbox_read_file`,
  `sandbox_write_file`, `sandbox_patch_file`, `sandbox_delete_file`, `sandbox_rename_file`)
  persistido en PostgreSQL.
- Leer el estado actual, listar/cargar plantillas y librerías, preparar datasets históricos
  y ejecutar código/proyectos modulares sin límite de tiempo y con salida en streaming.
"""

import logging
import unicodedata
from typing import Any, Callable, Dict, List, Optional, Tuple
from uuid import uuid4

from database import sandbox_store
from services.sandbox import (
    execute_python_code,
    get_all_templates,
    get_template_by_id,
    inspect_sandbox_libraries,
)

logger = logging.getLogger(__name__)

VALID_TABS = {"terminal", "editor", "metrics"}
MODEL_LOG_CHAR_LIMIT = 16000


def _normalize_tab(tab: Optional[str], default: str = "terminal") -> str:
    if isinstance(tab, str) and tab.strip().lower() in VALID_TABS:
        return tab.strip().lower()
    return default


def _parse_bool(val: Any, default: bool = True) -> bool:
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        low = val.strip().lower()
        if low in ("false", "0", "no", "off"):
            return False
        if low in ("true", "1", "yes", "on"):
            return True
    return bool(val)


def _parse_timeout(val: Any, default: Optional[float] = None) -> Optional[float]:
    """Sin límite por defecto (None). Si se pasa un número positivo, se respeta."""
    if val is None:
        return default
    try:
        parsed = float(val)
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default


def _can_use_db(owner_id: Any) -> bool:
    return bool(owner_id and sandbox_store.is_valid_uuid(owner_id))


def _resolve_workspace_files(owner_id: Any, sandbox_state: Optional[Dict[str, Any]]) -> Tuple[Dict[str, str], str, str]:
    """Obtiene ({path: content}, entrypoint_path, active_file_path) desde estado o DB."""
    state = sandbox_state if isinstance(sandbox_state, dict) else {}
    files_map: Dict[str, str] = {}
    entrypoint = state.get("entrypoint_path") or "main.py"
    active_file = state.get("active_file_path") or entrypoint

    if _can_use_db(owner_id):
        try:
            ws_data = sandbox_store.get_workspace(owner_id)
            for f in ws_data.get("files") or []:
                files_map[f["path"]] = f["content"]
            ws = ws_data.get("workspace") or {}
            entrypoint = state.get("entrypoint_path") or ws.get("entrypoint_path") or entrypoint
            active_file = state.get("active_file_path") or ws.get("active_file_path") or active_file
        except Exception as exc:
            logger.debug(f"[SandboxMCP] Fallback a memoria al leer workspace: {exc}")

    state_files = state.get("files")
    if isinstance(state_files, dict):
        for p, c in state_files.items():
            if isinstance(p, str) and isinstance(c, str):
                files_map[p] = c
    elif isinstance(state_files, list):
        for item in state_files:
            if isinstance(item, dict) and isinstance(item.get("path"), str) and isinstance(item.get("content"), str):
                files_map[item["path"]] = item["content"]

    if not files_map and isinstance(state.get("code"), str) and state["code"].strip():
        files_map[active_file] = state["code"]

    return files_map, entrypoint, active_file


def handle_control_sandbox_ui(args: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Abre, cierra o cambia de pestaña el panel Quant Sandbox en el frontend."""
    action = str(args.get("action") or "open").strip().lower()
    if action not in ("open", "close", "focus_tab"):
        action = "open"

    tab = _normalize_tab(args.get("tab"), default="editor" if action == "open" else "terminal")
    open_flag = False if action == "close" else True

    sandbox_action: Dict[str, Any] = {
        "action": action,
        "open_sandbox": open_flag,
        "tab": tab,
    }
    if isinstance(args.get("path"), str) and args["path"].strip():
        sandbox_action["path"] = args["path"].strip()

    result = {
        "success": True,
        "action": action,
        "open_sandbox": open_flag,
        "active_tab": tab,
        "message": (
            "Quant Sandbox cerrado en la UI."
            if action == "close"
            else f"Quant Sandbox abierto en la pestaña '{tab}'."
        ),
    }
    meta = {
        "tool": "control_sandbox_ui",
        "action": action,
        "tab": tab,
        "sandbox_action": sandbox_action,
    }
    return result, meta


def _chart_summary(output: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    charts = output.get("charts") if isinstance(output, dict) else None
    if not isinstance(charts, dict):
        return None
    return {
        "equity_points": len(charts.get("equity") or []),
        "drawdown_points": len(charts.get("drawdown") or []),
        "candles_count": len((charts.get("candles") or {}).get("close") or []),
        "trades_count": len(charts.get("trades") or []),
        "available_views": [
            name for name, available in (
                ("equity", bool(charts.get("equity"))),
                ("drawdown", bool(charts.get("drawdown"))),
                ("price_and_trades", bool((charts.get("candles") or {}).get("close"))),
            ) if available
        ],
    }


def _without_chart_series(output: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not isinstance(output, dict):
        return None
    compact = {key: value for key, value in output.items() if key != "charts"}
    for log_key in ("stdout", "stderr"):
        val = compact.get(log_key)
        if isinstance(val, str) and len(val) > MODEL_LOG_CHAR_LIMIT:
            compact[log_key] = val[:4000] + "\n... [recortado para contexto] ...\n" + val[-MODEL_LOG_CHAR_LIMIT + 4000:]
    summary = _chart_summary(output)
    if summary:
        compact["has_charts"] = True
        compact["chart_summary"] = summary
    return compact


def _build_terminal_log(output: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Normaliza la salida de terminal (`stdout`, `stderr`, `error`, `exit_code`) para el modelo."""
    if not isinstance(output, dict):
        return None
    stdout = str(output.get("stdout") or "")
    stderr = str(output.get("stderr") or "")
    if len(stdout) > MODEL_LOG_CHAR_LIMIT:
        stdout = stdout[-MODEL_LOG_CHAR_LIMIT:]
    if len(stderr) > MODEL_LOG_CHAR_LIMIT:
        stderr = stderr[-MODEL_LOG_CHAR_LIMIT:]
    error = output.get("error")
    success = bool(output.get("success", False))
    timed_out = bool(output.get("timeout", False))
    parts = []
    if stdout.strip():
        parts.append(f"[STDOUT]\n{stdout.rstrip()}")
    if stderr.strip():
        parts.append(f"[STDERR]\n{stderr.rstrip()}")
    elif error and not success:
        parts.append(f"[ERROR]\n{error}")
    return {
        "exit_code": 0 if success else 1,
        "success": success,
        "timeout": timed_out,
        "has_error": (not success) or bool(stderr.strip()),
        "stdout": stdout,
        "stderr": stderr,
        "error": error,
        "combined_log": "\n".join(parts),
    }


def merge_sandbox_state_from_action(
    sandbox_state: Optional[Dict[str, Any]],
    sandbox_action: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Actualiza in-place el sandbox_state en memoria tras un sandbox_action del mismo turno."""
    target = sandbox_state if isinstance(sandbox_state, dict) else {}
    if not isinstance(sandbox_action, dict):
        return target
    if "open_sandbox" in sandbox_action:
        target["is_open"] = bool(sandbox_action["open_sandbox"])
    if sandbox_action.get("tab"):
        target["active_tab"] = sandbox_action["tab"]

    files = target.get("files")
    if not isinstance(files, dict):
        files = {}
        target["files"] = files

    if isinstance(sandbox_action.get("file"), dict):
        fobj = sandbox_action["file"]
        if isinstance(fobj.get("path"), str) and isinstance(fobj.get("content"), str):
            files[fobj["path"]] = fobj["content"]
            target["active_file_path"] = fobj["path"]
            target["code"] = fobj["content"]

    if isinstance(sandbox_action.get("generated_files"), dict):
        for gpath, gcontent in sandbox_action["generated_files"].items():
            if isinstance(gpath, str) and isinstance(gcontent, str):
                files[gpath] = gcontent

    if isinstance(sandbox_action.get("deleted_path"), str):
        files.pop(sandbox_action["deleted_path"], None)

    if isinstance(sandbox_action.get("renamed_file"), dict):
        old_p = sandbox_action["renamed_file"].get("old_path")
        new_p = sandbox_action["renamed_file"].get("new_path")
        if old_p and new_p and old_p in files:
            files[new_p] = files.pop(old_p)
            if target.get("active_file_path") == old_p:
                target["active_file_path"] = new_p
            if target.get("entrypoint_path") == old_p:
                target["entrypoint_path"] = new_p

    if isinstance(sandbox_action.get("path"), str) and sandbox_action["path"].strip():
        target["active_file_path"] = sandbox_action["path"].strip()

    if isinstance(sandbox_action.get("entrypoint"), str) and sandbox_action["entrypoint"].strip():
        target["entrypoint_path"] = sandbox_action["entrypoint"].strip()

    if isinstance(sandbox_action.get("code"), str):
        target["code"] = sandbox_action["code"]
        active_p = target.get("active_file_path") or target.get("entrypoint_path") or "main.py"
        files[active_p] = sandbox_action["code"]

    if sandbox_action.get("clear_output"):
        target["last_output"] = None
    if isinstance(sandbox_action.get("output"), dict):
        target["last_output"] = sandbox_action["output"]
    if isinstance(sandbox_action.get("backtest_dataset_id"), str):
        target["backtest_dataset_id"] = sandbox_action["backtest_dataset_id"]
    if isinstance(sandbox_action.get("backtest_dataset"), dict):
        target["backtest_dataset"] = sandbox_action["backtest_dataset"]
        if sandbox_action["backtest_dataset"].get("dataset_id"):
            target["backtest_dataset_id"] = sandbox_action["backtest_dataset"]["dataset_id"]
    return target


def handle_get_sandbox_state(
    sandbox_state: Optional[Dict[str, Any]],
    *,
    owner_id: Any = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Devuelve el estado actual del Sandbox (archivos, código activo, pestaña y terminal)."""
    state = sandbox_state if isinstance(sandbox_state, dict) else {}
    files_map, entrypoint, active_file = _resolve_workspace_files(owner_id, state)
    code = state.get("code")
    if not code and active_file in files_map:
        code = files_map[active_file]
    code = code or ""
    last_output = state.get("last_output")
    terminal_log = _build_terminal_log(last_output)
    files_summary = [
        {
            "path": p,
            "lines": len(c.splitlines()),
            "bytes": len(c.encode("utf-8")),
            "is_entrypoint": p == entrypoint,
            "is_active": p == active_file,
        }
        for p, c in sorted(files_map.items())
    ]
    result = {
        "is_open": bool(state.get("is_open", False)),
        "active_tab": state.get("active_tab") or "terminal",
        "active_file_path": active_file,
        "entrypoint_path": entrypoint,
        "files_count": len(files_summary),
        "files": files_summary,
        "code": code,
        "code_lines": len(code.splitlines()) if code else 0,
        "last_output": _without_chart_series(last_output),
        "terminal_log": terminal_log,
        "backtest_dataset_id": state.get("backtest_dataset_id"),
        "backtest_dataset": state.get("backtest_dataset"),
    }
    meta = {
        "tool": "get_sandbox_state",
        "is_open": result["is_open"],
        "active_tab": result["active_tab"],
        "files_count": len(files_summary),
        "has_error": bool(terminal_log and terminal_log.get("has_error")),
    }
    return result, meta


def handle_sandbox_list_files(
    args: Dict[str, Any],
    *,
    owner_id: Any = None,
    sandbox_state: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Lista todos los archivos del workspace IDE del Quant Sandbox."""
    files_map, entrypoint, active_file = _resolve_workspace_files(owner_id, sandbox_state)
    prefix = str(args.get("directory") or "").strip().strip("/")
    items = []
    for p, c in sorted(files_map.items()):
        if prefix and not (p == prefix or p.startswith(prefix + "/")):
            continue
        items.append({
            "path": p,
            "language": sandbox_store.infer_language(p),
            "lines": len(c.splitlines()),
            "bytes": len(c.encode("utf-8")),
            "is_entrypoint": p == entrypoint,
            "is_active": p == active_file,
        })
    result = {
        "success": True,
        "entrypoint_path": entrypoint,
        "active_file_path": active_file,
        "count": len(items),
        "files": items,
    }
    meta = {
        "tool": "sandbox_list_files",
        "success": True,
        "count": len(items),
    }
    return result, meta


def handle_sandbox_read_file(
    args: Dict[str, Any],
    *,
    owner_id: Any = None,
    sandbox_state: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Lee el contenido de un archivo específico del workspace IDE (con rango opcional de líneas)."""
    raw_path = args.get("path") or args.get("file_path")
    try:
        clean_path = sandbox_store.normalize_sandbox_path(raw_path)
    except ValueError as err:
        return {"success": False, "error": str(err)}, {"tool": "sandbox_read_file", "success": False}

    files_map, _, _ = _resolve_workspace_files(owner_id, sandbox_state)
    if clean_path not in files_map:
        return (
            {"success": False, "error": f"Archivo '{clean_path}' no encontrado."},
            {"tool": "sandbox_read_file", "success": False, "path": clean_path},
        )

    content = files_map[clean_path]
    lines = content.splitlines()
    total_lines = len(lines)

    start_line = args.get("start_line")
    end_line = args.get("end_line")
    if start_line is not None or end_line is not None:
        try:
            s_idx = max(1, int(start_line or 1))
        except (TypeError, ValueError):
            s_idx = 1
        try:
            e_idx = min(total_lines, int(end_line or total_lines))
        except (TypeError, ValueError):
            e_idx = total_lines
        sliced = "\n".join(lines[s_idx - 1:e_idx])
    else:
        s_idx = 1
        e_idx = total_lines
        sliced = content

    result = {
        "success": True,
        "path": clean_path,
        "language": sandbox_store.infer_language(clean_path),
        "total_lines": total_lines,
        "start_line": s_idx,
        "end_line": e_idx,
        "content": sliced,
    }
    meta = {"tool": "sandbox_read_file", "success": True, "path": clean_path, "total_lines": total_lines}
    return result, meta


def handle_sandbox_write_file(
    args: Dict[str, Any],
    *,
    owner_id: Any = None,
    sandbox_state: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Crea o sobrescribe un archivo en el workspace IDE y actualiza la UI en vivo."""
    raw_path = args.get("path") or args.get("file_path")
    content = args.get("content")
    if content is None:
        content = args.get("code")
    if not isinstance(content, str):
        return (
            {"success": False, "error": "El parámetro 'content' es obligatorio."},
            {"tool": "sandbox_write_file", "success": False},
        )

    try:
        clean_path = sandbox_store.normalize_sandbox_path(raw_path)
    except ValueError as err:
        return {"success": False, "error": str(err)}, {"tool": "sandbox_write_file", "success": False}

    open_in_editor = _parse_bool(args.get("open_in_editor"), default=True)
    set_entrypoint = _parse_bool(args.get("set_entrypoint"), default=False)

    saved_file = {
        "path": clean_path,
        "content": content,
        "language": sandbox_store.infer_language(clean_path),
        "last_modified_by": "assistant",
    }
    if _can_use_db(owner_id):
        try:
            saved_file = sandbox_store.upsert_file(
                owner_id,
                clean_path,
                content,
                last_modified_by="assistant",
                open_in_editor=open_in_editor,
                set_entrypoint=set_entrypoint,
            )
        except Exception as exc:
            return {"success": False, "error": str(exc)}, {"tool": "sandbox_write_file", "success": False, "path": clean_path}

    sandbox_action: Dict[str, Any] = {
        "action": "write_file",
        "open_sandbox": True,
        "tab": "editor" if open_in_editor else ((sandbox_state or {}).get("active_tab") or "editor"),
        "path": clean_path,
        "file": saved_file,
        "code": content,
        "is_agent_writing": False,
    }
    if set_entrypoint:
        sandbox_action["entrypoint"] = clean_path

    result = {
        "success": True,
        "path": clean_path,
        "lines": len(content.splitlines()),
        "bytes": len(content.encode("utf-8")),
        "set_entrypoint": set_entrypoint,
        "message": f"Archivo '{clean_path}' guardado en el workspace IDE.",
    }
    meta = {
        "tool": "sandbox_write_file",
        "success": True,
        "path": clean_path,
        "lines": result["lines"],
        "sandbox_action": sandbox_action,
    }
    return result, meta


def handle_sandbox_patch_file(
    args: Dict[str, Any],
    *,
    owner_id: Any = None,
    sandbox_state: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Edita fragmentos específicos de un archivo existente sin reescribir todo el archivo."""
    raw_path = args.get("path") or args.get("file_path")
    try:
        clean_path = sandbox_store.normalize_sandbox_path(raw_path)
    except ValueError as err:
        return {"success": False, "error": str(err)}, {"tool": "sandbox_patch_file", "success": False}

    edits = args.get("edits")
    if not isinstance(edits, list) or not edits:
        old_text = args.get("old_text")
        new_text = args.get("new_text", "")
        if isinstance(old_text, str) and old_text:
            edits = [{"old_text": old_text, "new_text": str(new_text), "replace_all": bool(args.get("replace_all", False))}]
        else:
            return (
                {"success": False, "error": "Se requiere 'edits' o ('old_text', 'new_text')."},
                {"tool": "sandbox_patch_file", "success": False, "path": clean_path},
            )

    if _can_use_db(owner_id):
        try:
            ok, payload = sandbox_store.patch_file(owner_id, clean_path, edits, last_modified_by="assistant")
            if not ok:
                return {"success": False, **payload}, {"tool": "sandbox_patch_file", "success": False, "path": clean_path}
            saved_file = payload["file"]
            applied_edits = payload["applied_edits"]
        except Exception as exc:
            return {"success": False, "error": str(exc)}, {"tool": "sandbox_patch_file", "success": False, "path": clean_path}
    else:
        files_map, _, _ = _resolve_workspace_files(owner_id, sandbox_state)
        if clean_path not in files_map:
            return (
                {"success": False, "error": f"El archivo '{clean_path}' no existe."},
                {"tool": "sandbox_patch_file", "success": False, "path": clean_path},
            )
        updated = files_map[clean_path]
        applied_edits = 0
        for idx, edit in enumerate(edits):
            old_t = (edit or {}).get("old_text")
            new_t = (edit or {}).get("new_text", "")
            if not isinstance(old_t, str) or not old_t:
                return {"success": False, "error": f"Edición #{idx + 1} sin old_text válido."}, {"tool": "sandbox_patch_file", "success": False}
            cnt = updated.count(old_t)
            if cnt == 0:
                return {"success": False, "error": f"Fragmento no encontrado en '{clean_path}' (edición #{idx + 1})."}, {"tool": "sandbox_patch_file", "success": False}
            if cnt > 1 and not edit.get("replace_all"):
                return {"success": False, "error": f"Fragmento ambiguo ({cnt} ocurrencias) en '{clean_path}'."}, {"tool": "sandbox_patch_file", "success": False}
            updated = updated.replace(old_t, str(new_t)) if edit.get("replace_all") else updated.replace(old_t, str(new_t), 1)
            applied_edits += 1
        saved_file = {
            "path": clean_path,
            "content": updated,
            "language": sandbox_store.infer_language(clean_path),
            "last_modified_by": "assistant",
        }

    sandbox_action = {
        "action": "write_file",
        "open_sandbox": True,
        "tab": "editor",
        "path": clean_path,
        "file": saved_file,
        "code": saved_file["content"],
        "is_agent_writing": False,
    }
    result = {
        "success": True,
        "path": clean_path,
        "applied_edits": applied_edits,
        "lines": len(saved_file["content"].splitlines()),
        "message": f"Archivo '{clean_path}' actualizado con {applied_edits} cambio(s).",
    }
    meta = {
        "tool": "sandbox_patch_file",
        "success": True,
        "path": clean_path,
        "applied_edits": applied_edits,
        "sandbox_action": sandbox_action,
    }
    return result, meta


def handle_sandbox_delete_file(
    args: Dict[str, Any],
    *,
    owner_id: Any = None,
    sandbox_state: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Elimina un archivo del workspace IDE."""
    raw_path = args.get("path") or args.get("file_path")
    try:
        clean_path = sandbox_store.normalize_sandbox_path(raw_path)
    except ValueError as err:
        return {"success": False, "error": str(err)}, {"tool": "sandbox_delete_file", "success": False}

    if _can_use_db(owner_id):
        try:
            ok, err_msg = sandbox_store.delete_file(owner_id, clean_path)
            if not ok:
                return {"success": False, "error": err_msg}, {"tool": "sandbox_delete_file", "success": False, "path": clean_path}
        except Exception as exc:
            return {"success": False, "error": str(exc)}, {"tool": "sandbox_delete_file", "success": False, "path": clean_path}
    else:
        files_map, _, _ = _resolve_workspace_files(owner_id, sandbox_state)
        if clean_path not in files_map:
            return {"success": False, "error": f"El archivo '{clean_path}' no existe."}, {"tool": "sandbox_delete_file", "success": False}

    sandbox_action = {
        "action": "delete_file",
        "open_sandbox": True,
        "deleted_path": clean_path,
    }
    return (
        {"success": True, "deleted_path": clean_path, "message": f"Archivo '{clean_path}' eliminado."},
        {"tool": "sandbox_delete_file", "success": True, "path": clean_path, "sandbox_action": sandbox_action},
    )


def handle_sandbox_rename_file(
    args: Dict[str, Any],
    *,
    owner_id: Any = None,
    sandbox_state: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Renombra o mueve un archivo dentro del workspace IDE."""
    try:
        old_path = sandbox_store.normalize_sandbox_path(args.get("old_path"))
        new_path = sandbox_store.normalize_sandbox_path(args.get("new_path"))
    except ValueError as err:
        return {"success": False, "error": str(err)}, {"tool": "sandbox_rename_file", "success": False}

    if _can_use_db(owner_id):
        try:
            ok, payload = sandbox_store.rename_file(owner_id, old_path, new_path)
            if not ok:
                return {"success": False, "error": payload}, {"tool": "sandbox_rename_file", "success": False}
        except Exception as exc:
            return {"success": False, "error": str(exc)}, {"tool": "sandbox_rename_file", "success": False}
    else:
        files_map, _, _ = _resolve_workspace_files(owner_id, sandbox_state)
        if old_path not in files_map:
            return {"success": False, "error": f"El archivo '{old_path}' no existe."}, {"tool": "sandbox_rename_file", "success": False}
        if new_path in files_map and new_path != old_path:
            return {"success": False, "error": f"Ya existe '{new_path}'."}, {"tool": "sandbox_rename_file", "success": False}

    sandbox_action = {
        "action": "rename_file",
        "open_sandbox": True,
        "renamed_file": {"old_path": old_path, "new_path": new_path},
        "path": new_path,
    }
    return (
        {"success": True, "old_path": old_path, "new_path": new_path},
        {"tool": "sandbox_rename_file", "success": True, "old_path": old_path, "new_path": new_path, "sandbox_action": sandbox_action},
    )


def handle_list_sandbox_templates(args: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Lista las plantillas cuantitativas o carga una plantilla en el editor del Sandbox."""
    template_id = args.get("template_id")
    load_into_editor = _parse_bool(args.get("load_into_editor"), default=False)

    if isinstance(template_id, str) and template_id.strip():
        tpl = get_template_by_id(template_id.strip())
        if not tpl:
            return (
                {"success": False, "error": f"Plantilla '{template_id}' no encontrada."},
                {"tool": "list_sandbox_templates", "found": 0},
            )
        result = {"success": True, "template": tpl}
        meta: Dict[str, Any] = {
            "tool": "list_sandbox_templates",
            "template_id": tpl["id"],
            "loaded": load_into_editor,
        }
        if load_into_editor:
            meta["sandbox_action"] = {
                "action": "load_template",
                "open_sandbox": True,
                "tab": "editor",
                "code": tpl["code"],
                "clear_output": True,
            }
        return result, meta

    templates = get_all_templates()
    compact = [
        {"id": t["id"], "name": t["name"], "description": t["description"]}
        for t in templates
    ]
    return (
        {"success": True, "count": len(compact), "templates": compact},
        {"tool": "list_sandbox_templates", "found": len(compact)},
    )


def _normalize_filter_token(text: str) -> str:
    clean = unicodedata.normalize("NFKD", str(text or ""))
    clean = "".join(ch for ch in clean if not unicodedata.combining(ch)).lower().strip()
    return clean[:-1] if len(clean) > 4 and clean.endswith("s") else clean


def handle_list_sandbox_libraries(args: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Lista las librerías científicas disponibles en el Sandbox y abre opcionalmente el menú UI."""
    catalog = inspect_sandbox_libraries()
    libraries = catalog.get("libraries", [])
    category = args.get("category")
    open_menu = _parse_bool(args.get("open_menu"), default=True)

    filtered_category = None
    if isinstance(category, str) and category.strip():
        cat_token = _normalize_filter_token(category)
        filtered_category = category.strip()
        libraries = [
            lib for lib in libraries
            if cat_token in _normalize_filter_token(lib.get("category", ""))
            or any(cat_token in _normalize_filter_token(uc) for uc in lib.get("use_cases", []))
            or cat_token in _normalize_filter_token(lib.get("id", ""))
        ]

    installed_count = sum(1 for lib in libraries if lib.get("installed"))
    result = {
        "success": True,
        "filtered_category": filtered_category,
        "summary": catalog.get("summary", {}),
        "categories": catalog.get("categories", []),
        "libraries": libraries,
    }
    meta: Dict[str, Any] = {
        "tool": "list_sandbox_libraries",
        "total_count": len(libraries),
        "installed_count": installed_count,
        "open_menu": open_menu,
    }
    if open_menu:
        meta["sandbox_action"] = {
            "action": "open_libraries_menu",
            "open_sandbox": True,
            "tab": "editor",
            "open_libraries_menu": True,
        }
    return result, meta


def handle_prepare_backtest_dataset(
    args: Dict[str, Any],
    *,
    context_data: Optional[Dict[str, Any]] = None,
    live_fetch_fn=None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Prepara y cachea en Redis un historial extendido (hasta 365 días) para backtesting MCP."""
    from services.backtest_data import get_or_fetch_backtest_dataset, summarize_backtest_dataset

    ctx = context_data if isinstance(context_data, dict) else {}
    symbol = args.get("symbol") or ctx.get("symbol") or "ETHUSDT"
    interval = args.get("interval") or ctx.get("timeframe") or ctx.get("interval") or "15m"
    market = args.get("market") or ctx.get("market") or ("crypto_perp" if str(symbol).upper().endswith("-PERP") else "crypto")
    provider = args.get("provider") or ctx.get("provider") or ("kraken" if market == "crypto_perp" else "coinbase")
    raw_days = args.get("days", 90)
    force = _parse_bool(args.get("force"), default=False)

    try:
        days = int(raw_days)
    except (TypeError, ValueError):
        days = 90

    try:
        dataset = get_or_fetch_backtest_dataset(
            symbol=symbol,
            interval=interval,
            market=market,
            provider=provider,
            days=days,
            force=force,
            live_fetch_fn=live_fetch_fn,
        )
    except Exception as exc:
        return (
            {"success": False, "error": str(exc)},
            {"tool": "prepare_backtest_dataset", "success": False, "error": str(exc)},
        )

    summary = summarize_backtest_dataset(dataset)
    dataset_id = summary.get("dataset_id")
    compact_ui = {
        "dataset_id": dataset_id,
        "symbol": summary.get("symbol"),
        "interval": summary.get("interval"),
        "market": summary.get("market"),
        "provider": summary.get("provider"),
        "days_requested": summary.get("days_requested"),
        "days_covered": summary.get("days_covered"),
        "candles_count": summary.get("candles_count"),
        "start_utc": summary.get("start_utc"),
        "end_utc": summary.get("end_utc"),
        "order_flow_source": summary.get("order_flow_source"),
        "is_partial_coverage": summary.get("is_partial_coverage"),
        "coverage_note": summary.get("coverage_note"),
    }
    summary["usage_hint"] = (
        f"Dataset listo. Llama ahora a `run_sandbox_code` pasando `backtest_dataset_id='{dataset_id}' "
        "para inyectar automáticamente todas estas velas e indicadores históricos en `df`. "
        "El perfil guardado del usuario también estará disponible en `SETUP_PARAMETERS`."
    )
    meta = {
        "tool": "prepare_backtest_dataset",
        "success": True,
        **compact_ui,
        "sandbox_action": {
            "action": "attach_backtest_dataset",
            "open_sandbox": True,
            "backtest_dataset_id": dataset_id,
            "backtest_dataset": compact_ui,
        },
    }
    return summary, meta


def handle_run_sandbox_code(
    args: Dict[str, Any],
    *,
    context_data: Optional[Dict[str, Any]] = None,
    sandbox_state: Optional[Dict[str, Any]] = None,
    setup_parameters: Optional[Dict[str, Any]] = None,
    owner_id: Any = None,
    on_output_chunk: Optional[Callable[[str, str], None]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Escribe/ejecuta código o un proyecto modular Python en el Sandbox sin límite de tiempo."""
    raw_code = args.get("code")
    code = raw_code if isinstance(raw_code, str) else ""

    files_map, ws_entrypoint, active_file = _resolve_workspace_files(owner_id, sandbox_state)
    raw_entry = args.get("entrypoint") or args.get("path") or args.get("file_path")
    if isinstance(raw_entry, str) and raw_entry.strip():
        try:
            entrypoint = sandbox_store.normalize_sandbox_path(raw_entry)
        except ValueError as err:
            return {"success": False, "error": str(err)}, {"tool": "run_sandbox_code", "success": False}
    else:
        entrypoint = ws_entrypoint or active_file or "main.py"

    if not code.strip() and not (files_map.get(entrypoint, "").strip()):
        return (
            {"success": False, "error": "El parámetro 'code' es obligatorio si el entrypoint está vacío."},
            {"tool": "run_sandbox_code", "success": False},
        )

    execute = _parse_bool(args.get("execute"), default=True)
    open_ui = _parse_bool(args.get("open_ui"), default=True)
    timeout = _parse_timeout(args.get("timeout"), default=None)
    backtest_dataset_id = args.get("backtest_dataset_id")
    if not isinstance(backtest_dataset_id, str) or not backtest_dataset_id.strip():
        backtest_dataset_id = (sandbox_state or {}).get("backtest_dataset_id") if isinstance(sandbox_state, dict) else None
    else:
        backtest_dataset_id = backtest_dataset_id.strip()

    saved_file = None
    if code.strip():
        files_map[entrypoint] = code
        saved_file = {
            "path": entrypoint,
            "content": code,
            "language": sandbox_store.infer_language(entrypoint),
            "last_modified_by": "assistant",
        }
        if _can_use_db(owner_id):
            try:
                saved_file = sandbox_store.upsert_file(
                    owner_id,
                    entrypoint,
                    code,
                    last_modified_by="assistant",
                    open_in_editor=True,
                    set_entrypoint=True,
                )
            except Exception as exc:
                logger.debug(f"[SandboxMCP] No se pudo persistir archivo '{entrypoint}': {exc}")

    if not execute:
        tab = _normalize_tab(args.get("tab"), default="editor")
        sandbox_action: Dict[str, Any] = {
            "action": "write",
            "open_sandbox": open_ui,
            "tab": tab,
            "path": entrypoint,
            "entrypoint": entrypoint,
            "code": code or files_map.get(entrypoint, ""),
            "is_agent_writing": False,
        }
        if saved_file:
            sandbox_action["file"] = saved_file
        if backtest_dataset_id:
            sandbox_action["backtest_dataset_id"] = backtest_dataset_id
        result = {
            "success": True,
            "executed": False,
            "entrypoint": entrypoint,
            "backtest_dataset_id": backtest_dataset_id,
            "message": f"Código escrito en '{entrypoint}' del Quant Sandbox.",
        }
        meta = {
            "tool": "run_sandbox_code",
            "executed": False,
            "success": True,
            "entrypoint": entrypoint,
            "sandbox_action": sandbox_action,
        }
        return result, meta

    run_id = str(uuid4())
    exec_result = execute_python_code(
        code=code,
        context_data=context_data,
        timeout=timeout,
        backtest_dataset_id=backtest_dataset_id,
        setup_parameters=setup_parameters,
        files=files_map if files_map else None,
        entrypoint=entrypoint,
        run_id=run_id,
        on_output_chunk=on_output_chunk,
    )

    generated_files = exec_result.get("generated_files") or {}
    if _can_use_db(owner_id):
        try:
            for gen_path, gen_content in generated_files.items():
                if isinstance(gen_content, str):
                    sandbox_store.upsert_file(
                        owner_id,
                        gen_path,
                        gen_content,
                        last_modified_by="assistant",
                        open_in_editor=False,
                    )
            sandbox_store.update_workspace_state(
                owner_id,
                entrypoint_path=entrypoint,
                active_file_path=entrypoint,
                backtest_dataset_id=backtest_dataset_id,
                last_output=exec_result,
            )
        except Exception as exc:
            logger.debug(f"[SandboxMCP] Error persistiendo salida de ejecución: {exc}")

    has_metrics = bool(exec_result.get("metrics"))
    tab = _normalize_tab(args.get("tab"), default="terminal")
    terminal_log = _build_terminal_log(exec_result)
    effective_code = code if code.strip() else files_map.get(entrypoint, "")

    sandbox_action = {
        "action": "run",
        "open_sandbox": open_ui,
        "tab": tab,
        "path": entrypoint,
        "entrypoint": entrypoint,
        "code": effective_code,
        "output": exec_result,
        "generated_files": generated_files,
        "is_agent_writing": False,
    }
    if saved_file:
        sandbox_action["file"] = saved_file
    if backtest_dataset_id:
        sandbox_action["backtest_dataset_id"] = backtest_dataset_id

    result = {
        "executed": True,
        "entrypoint": entrypoint,
        "symbol": (context_data or {}).get("symbol"),
        "timeframe": (context_data or {}).get("timeframe"),
        "provider": (context_data or {}).get("provider"),
        "market": (context_data or {}).get("market"),
        "backtest_dataset_id": backtest_dataset_id,
        "has_metrics": has_metrics,
        "generated_file_paths": sorted(generated_files.keys()),
        "terminal_log": terminal_log,
        **exec_result,
    }
    result = _without_chart_series(result) or result
    if not exec_result.get("success"):
        if exec_result.get("timeout"):
            result["self_debug_instruction"] = (
                "TIMEOUT: El script excedió el timeout explícito indicado. Optimiza el cálculo o ejecuta sin timeout."
            )
        else:
            result["self_debug_instruction"] = (
                "EJECUCIÓN FALLIDA: Inspecciona 'stderr' y 'terminal_log', corrige el error en el archivo correspondiente "
                "(`sandbox_patch_file`, `sandbox_write_file` o `run_sandbox_code`) y vuelve a ejecutar hasta obtener success=True."
            )
    meta = {
        "tool": "run_sandbox_code",
        "executed": True,
        "entrypoint": entrypoint,
        "success": bool(exec_result.get("success")),
        "execution_time_ms": exec_result.get("execution_time_ms"),
        "metrics_count": len(exec_result.get("metrics") or {}),
        "setup_parameters_injected": bool(setup_parameters),
        "sandbox_action": sandbox_action,
    }
    return result, meta
