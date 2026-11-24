"""Manejadores MCP para que Woody Agent controle el entorno Quant Sandbox.

Permite al modelo abrir/cerrar/cambiar pestañas del panel Sandbox en la UI,
leer el código y salida actual, listar o cargar plantillas y escribir/ejecutar
scripts de Python con los datos OHLCV e indicadores reales del activo activo.
"""

from typing import Any, Dict, Optional, Tuple
from services.sandbox import execute_python_code, get_all_templates, get_template_by_id

VALID_TABS = {"terminal", "editor", "metrics"}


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


def _parse_timeout(val: Any, default: float = 5.0) -> float:
    try:
        parsed = float(val if val is not None else default)
    except (TypeError, ValueError):
        parsed = default
    return min(10.0, max(1.0, parsed))


def handle_control_sandbox_ui(args: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Abre, cierra o cambia de pestaña el panel Quant Sandbox en el frontend."""
    action = str(args.get("action") or "open").strip().lower()
    if action not in ("open", "close", "focus_tab"):
        action = "open"

    tab = _normalize_tab(args.get("tab"), default="editor" if action == "open" else "terminal")
    open_flag = False if action == "close" else True

    sandbox_action = {
        "action": action,
        "open_sandbox": open_flag,
        "tab": tab,
    }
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


def handle_get_sandbox_state(sandbox_state: Optional[Dict[str, Any]]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Devuelve el estado actual del Sandbox (código, pestaña y última salida)."""
    state = sandbox_state if isinstance(sandbox_state, dict) else {}
    code = state.get("code") or ""
    last_output = state.get("last_output")
    result = {
        "is_open": bool(state.get("is_open", False)),
        "active_tab": state.get("active_tab") or "terminal",
        "code": code,
        "code_lines": len(code.splitlines()) if code else 0,
        "last_output": last_output,
    }
    meta = {
        "tool": "get_sandbox_state",
        "is_open": result["is_open"],
        "active_tab": result["active_tab"],
    }
    return result, meta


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


def handle_run_sandbox_code(
    args: Dict[str, Any],
    *,
    context_data: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Escribe código Python en el Sandbox y opcionalmente lo ejecuta con datos reales."""
    code = args.get("code", "")
    if not isinstance(code, str) or not code.strip():
        return (
            {"success": False, "error": "El parámetro 'code' es obligatorio y no puede estar vacío."},
            {"tool": "run_sandbox_code", "success": False},
        )

    execute = _parse_bool(args.get("execute"), default=True)
    open_ui = _parse_bool(args.get("open_ui"), default=True)
    timeout = _parse_timeout(args.get("timeout"), default=5.0)

    if not execute:
        tab = _normalize_tab(args.get("tab"), default="editor")
        sandbox_action = {
            "action": "write",
            "open_sandbox": open_ui,
            "tab": tab,
            "code": code,
        }
        result = {
            "success": True,
            "executed": False,
            "message": "Código escrito en el editor del Quant Sandbox.",
        }
        meta = {
            "tool": "run_sandbox_code",
            "executed": False,
            "success": True,
            "sandbox_action": sandbox_action,
        }
        return result, meta

    exec_result = execute_python_code(
        code=code,
        context_data=context_data,
        timeout=timeout,
    )
    has_metrics = bool(exec_result.get("metrics"))
    default_tab = "terminal"
    tab = _normalize_tab(args.get("tab"), default=default_tab)

    sandbox_action = {
        "action": "run",
        "open_sandbox": open_ui,
        "tab": tab,
        "code": code,
        "output": exec_result,
    }
    result = {
        "executed": True,
        "symbol": (context_data or {}).get("symbol"),
        "timeframe": (context_data or {}).get("timeframe"),
        "provider": (context_data or {}).get("provider"),
        "market": (context_data or {}).get("market"),
        "has_metrics": has_metrics,
        **exec_result,
    }
    meta = {
        "tool": "run_sandbox_code",
        "executed": True,
        "success": bool(exec_result.get("success")),
        "execution_time_ms": exec_result.get("execution_time_ms"),
        "metrics_count": len(exec_result.get("metrics") or {}),
        "sandbox_action": sandbox_action,
    }
    return result, meta
