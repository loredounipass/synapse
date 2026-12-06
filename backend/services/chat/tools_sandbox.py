"""Manejadores MCP para que Woody Agent controle el entorno Quant Sandbox.

Permite al modelo abrir/cerrar/cambiar pestañas del panel Sandbox en la UI,
leer el código y salida actual, listar o cargar plantillas y escribir/ejecutar
scripts de Python con los datos OHLCV e indicadores reales del activo activo.
"""

import unicodedata
from typing import Any, Dict, Optional, Tuple
from services.sandbox import (
    execute_python_code,
    get_all_templates,
    get_template_by_id,
    inspect_sandbox_libraries,
)
from services.sandbox.executor import MAX_TIMEOUT_SECONDS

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


def _parse_timeout(val: Any, default: float = 10.0) -> float:
    try:
        parsed = float(val if val is not None else default)
    except (TypeError, ValueError):
        parsed = default
    return min(MAX_TIMEOUT_SECONDS, max(1.0, parsed))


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
    if isinstance(sandbox_action.get("code"), str):
        target["code"] = sandbox_action["code"]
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


def handle_get_sandbox_state(sandbox_state: Optional[Dict[str, Any]]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Devuelve el estado actual del Sandbox (código, pestaña y log de terminal)."""
    state = sandbox_state if isinstance(sandbox_state, dict) else {}
    code = state.get("code") or ""
    last_output = state.get("last_output")
    terminal_log = _build_terminal_log(last_output)
    result = {
        "is_open": bool(state.get("is_open", False)),
        "active_tab": state.get("active_tab") or "terminal",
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
        "has_error": bool(terminal_log and terminal_log.get("has_error")),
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
    timeout = _parse_timeout(args.get("timeout"), default=10.0)
    backtest_dataset_id = args.get("backtest_dataset_id")
    if not isinstance(backtest_dataset_id, str) or not backtest_dataset_id.strip():
        backtest_dataset_id = (sandbox_state or {}).get("backtest_dataset_id") if isinstance(sandbox_state, dict) else None
    else:
        backtest_dataset_id = backtest_dataset_id.strip()

    if not execute:
        tab = _normalize_tab(args.get("tab"), default="editor")
        sandbox_action = {
            "action": "write",
            "open_sandbox": open_ui,
            "tab": tab,
            "code": code,
        }
        if backtest_dataset_id:
            sandbox_action["backtest_dataset_id"] = backtest_dataset_id
        result = {
            "success": True,
            "executed": False,
            "backtest_dataset_id": backtest_dataset_id,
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
        backtest_dataset_id=backtest_dataset_id,
        setup_parameters=setup_parameters,
    )
    has_metrics = bool(exec_result.get("metrics"))
    default_tab = "terminal"
    tab = _normalize_tab(args.get("tab"), default=default_tab)

    terminal_log = _build_terminal_log(exec_result)
    sandbox_action = {
        "action": "run",
        "open_sandbox": open_ui,
        "tab": tab,
        "code": code,
        "output": exec_result,
    }
    if backtest_dataset_id:
        sandbox_action["backtest_dataset_id"] = backtest_dataset_id
    result = {
        "executed": True,
        "symbol": (context_data or {}).get("symbol"),
        "timeframe": (context_data or {}).get("timeframe"),
        "provider": (context_data or {}).get("provider"),
        "market": (context_data or {}).get("market"),
        "backtest_dataset_id": backtest_dataset_id,
        "has_metrics": has_metrics,
        "terminal_log": terminal_log,
        **exec_result,
    }
    # Las series completas viajan en sandbox_action para la UI, no en el
    # mensaje de herramienta que se vuelve a enviar al modelo.
    result = _without_chart_series(result) or result
    if not exec_result.get("success"):
        if exec_result.get("timeout"):
            result["self_debug_instruction"] = (
                "TIMEOUT: No repitas el mismo barrido. Reduce combinaciones con una búsqueda gruesa y acotada, "
                "vectoriza señales y calcula cada indicador una sola vez. Conserva la separación train/OOS, "
                "las métricas y una única gráfica compacta con `compact_chart_payload`; vuelve a ejecutar "
                "con el script optimizado antes de emitir tu respuesta final."
            )
        else:
            result["self_debug_instruction"] = (
                "EJECUCIÓN FALLIDA: Inspecciona 'stderr' y 'terminal_log', corrige el error en el código Python "
                "y vuelve a llamar inmediatamente a `run_sandbox_code` con el script corregido hasta obtener success=True "
                "antes de emitir tu respuesta final."
            )
    meta = {
        "tool": "run_sandbox_code",
        "executed": True,
        "success": bool(exec_result.get("success")),
        "execution_time_ms": exec_result.get("execution_time_ms"),
        "metrics_count": len(exec_result.get("metrics") or {}),
        "setup_parameters_injected": bool(setup_parameters),
        "sandbox_action": sandbox_action,
    }
    return result, meta
