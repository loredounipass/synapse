"""Blueprint de rutas del Sandbox de Código: /api/sandbox

Soporta ejecución ilimitada en streaming (SSE), cancelación manual, workspace IDE
multi-archivo persistido en PostgreSQL y acceso al catálogo de plantillas/librerías.
"""

import json
import logging
import queue
import threading
from uuid import uuid4

from flask import Blueprint, Response, g, jsonify, request, stream_with_context

from common.cache import get_stock_provider
from database import sandbox_store
from services.sandbox import (
    execute_python_code,
    get_all_templates,
    get_template_by_id,
    inspect_sandbox_libraries,
    stop_sandbox_run,
)
from services.setups.parameters_service import get_sandbox_setup_parameters

logger = logging.getLogger(__name__)

sandbox_bp = Blueprint("sandbox", __name__)

_get_cached_fn = None
_SSE_KEEPALIVE_SECONDS = 8.0


def init_sandbox_routes(get_trading_cached_fn):
    """Inyecta la función de acceso a la caché de mercado."""
    global _get_cached_fn
    _get_cached_fn = get_trading_cached_fn


def _current_owner_id():
    user = getattr(g, "current_user", None)
    if user and user.get("id"):
        return user["id"]
    return None


def _parse_optional_timeout(raw_timeout):
    if raw_timeout is None:
        return None
    try:
        val = float(raw_timeout)
        return val if val > 0 else None
    except (TypeError, ValueError):
        return None


def _prepare_run_inputs(data: dict, owner_id):
    code = data.get("code")
    if code is not None and not isinstance(code, str):
        code = ""
    code = code or ""

    files = data.get("files") if isinstance(data.get("files"), dict) else None
    entrypoint = data.get("entrypoint")
    if not isinstance(entrypoint, str) or not entrypoint.strip():
        entrypoint = "main.py"
    else:
        entrypoint = entrypoint.strip()

    use_workspace = bool(data.get("use_workspace", False))

    # Validate code is not empty BEFORE attempting to load workspace
    # If code is explicitly provided (even if whitespace), check it first
    if code is not None and data.get("code") is not None:
        if not code.strip():
            return None, (jsonify({"error": "El campo 'code' es obligatorio."}), 400)

    if files is None and (use_workspace or not code.strip()) and owner_id and sandbox_store.is_valid_uuid(owner_id):
        try:
            ws_files, ws_entry = sandbox_store.get_workspace_files_map(owner_id)
            files = ws_files
            if not data.get("entrypoint"):
                entrypoint = ws_entry
        except Exception as db_err:
            logger.debug(f"[Sandbox] Workspace DB no disponible al ejecutar: {db_err}")

    if not code.strip() and not (files and isinstance(files.get(entrypoint), str) and files[entrypoint].strip()):
        return None, (jsonify({"error": "El campo 'code' es obligatorio."}), 400)

    symbol = data.get("symbol", "BTC/USDT")
    interval = data.get("interval", "15m")
    market = data.get("market", "crypto")
    provider = data.get("provider", "coinbase")
    if market == "stock":
        provider = get_stock_provider(str(symbol).upper())
    elif market == "crypto_perp":
        provider = "kraken"

    timeout = _parse_optional_timeout(data.get("timeout"))

    context_data = None
    if _get_cached_fn:
        try:
            cached = _get_cached_fn(symbol, interval, market, provider=provider)
            if isinstance(cached, dict) and cached.get("precio") is not None:
                context_data = cached
        except Exception as e:
            logger.warning(f"[Sandbox] No se pudo obtener datos para {symbol} {interval}: {e}")

    backtest_dataset_id = data.get("backtest_dataset_id")
    if backtest_dataset_id is not None and not isinstance(backtest_dataset_id, str):
        backtest_dataset_id = None

    combined_source = code + "\n" + "\n".join(str(v) for v in (files or {}).values())
    setup_parameters = None
    if owner_id and ("SETUP_PARAMETERS" in combined_source or "synapse_ctx" in combined_source):
        setup_parameters = get_sandbox_setup_parameters(owner_id)

    run_id = str(data.get("run_id") or uuid4())

    return {
        "code": code,
        "files": files,
        "entrypoint": entrypoint,
        "context_data": context_data,
        "timeout": timeout,
        "backtest_dataset_id": backtest_dataset_id,
        "setup_parameters": setup_parameters,
        "run_id": run_id,
    }, None


def _persist_execution_side_effects(owner_id, run_inputs: dict, result: dict) -> None:
    if not owner_id or not sandbox_store.is_valid_uuid(owner_id):
        return
    try:
        generated = result.get("generated_files") or {}
        if isinstance(generated, dict):
            for gen_path, gen_content in generated.items():
                if isinstance(gen_content, str):
                    try:
                        sandbox_store.upsert_file(
                            owner_id,
                            gen_path,
                            gen_content,
                            last_modified_by="assistant",
                            open_in_editor=False,
                        )
                    except Exception:
                        pass
        if run_inputs.get("files") is not None or run_inputs.get("code"):
            sandbox_store.update_workspace_state(
                owner_id,
                entrypoint_path=run_inputs.get("entrypoint") or "main.py",
                backtest_dataset_id=run_inputs.get("backtest_dataset_id"),
                last_output=result,
            )
    except Exception as db_err:
        logger.debug(f"[Sandbox] Persistencia post-ejecución omitida: {db_err}")


@sandbox_bp.route("/api/sandbox/run", methods=["POST"])
def run_code():
    """Ejecuta un script o workspace Python en el entorno Sandbox sin límite de tiempo por defecto."""
    data = request.get_json()
    if not isinstance(data, dict):
        return jsonify({"error": "Se requiere un cuerpo JSON válido."}), 400

    owner_id = _current_owner_id()
    run_inputs, err_resp = _prepare_run_inputs(data, owner_id)
    if err_resp:
        return err_resp

    result = execute_python_code(
        code=run_inputs["code"],
        context_data=run_inputs["context_data"],
        timeout=run_inputs["timeout"],
        backtest_dataset_id=run_inputs["backtest_dataset_id"],
        setup_parameters=run_inputs["setup_parameters"],
        files=run_inputs["files"],
        entrypoint=run_inputs["entrypoint"],
        run_id=run_inputs["run_id"],
    )
    result["run_id"] = run_inputs["run_id"]
    _persist_execution_side_effects(owner_id, run_inputs, result)
    return jsonify(result), 200


@sandbox_bp.route("/api/sandbox/run/stream", methods=["POST"])
def run_code_stream():
    """Ejecuta un script/workspace Python transmitiendo stdout/stderr en tiempo real vía SSE."""
    data = request.get_json()
    if not isinstance(data, dict):
        return jsonify({"error": "Se requiere un cuerpo JSON válido."}), 400

    owner_id = _current_owner_id()
    run_inputs, err_resp = _prepare_run_inputs(data, owner_id)
    if err_resp:
        return err_resp

    run_id = run_inputs["run_id"]

    def generate():
        evt_queue: queue.Queue = queue.Queue()
        evt_queue.put({"type": "start", "run_id": run_id, "entrypoint": run_inputs["entrypoint"]})

        def _on_chunk(stream_name: str, chunk: str):
            evt_queue.put({"type": "output", "stream": stream_name, "chunk": chunk})

        def _worker():
            try:
                res = execute_python_code(
                    code=run_inputs["code"],
                    context_data=run_inputs["context_data"],
                    timeout=run_inputs["timeout"],
                    backtest_dataset_id=run_inputs["backtest_dataset_id"],
                    setup_parameters=run_inputs["setup_parameters"],
                    files=run_inputs["files"],
                    entrypoint=run_inputs["entrypoint"],
                    run_id=run_id,
                    on_output_chunk=_on_chunk,
                )
                res["run_id"] = run_id
                _persist_execution_side_effects(owner_id, run_inputs, res)
                evt_queue.put({"type": "result", "result": res})
            except Exception as exc:
                evt_queue.put({"type": "error", "error": str(exc)})
            finally:
                evt_queue.put(None)

        t = threading.Thread(target=_worker, daemon=True)
        t.start()

        while True:
            try:
                ev = evt_queue.get(timeout=_SSE_KEEPALIVE_SECONDS)
            except queue.Empty:
                yield ": keepalive\n\n"
                continue
            if ev is None:
                break
            yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
        t.join(timeout=1.0)

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@sandbox_bp.route("/api/sandbox/stop", methods=["POST"])
def stop_code():
    """Detiene manualmente una ejecución activa del Sandbox por `run_id`."""
    data = request.get_json(silent=True) or {}
    run_id = data.get("run_id")
    if not isinstance(run_id, str) or not run_id.strip():
        return jsonify({"error": "El campo 'run_id' es obligatorio."}), 400
    stopped = stop_sandbox_run(run_id.strip())
    return jsonify({"stopped": stopped, "run_id": run_id.strip()}), 200


@sandbox_bp.route("/api/sandbox/workspace", methods=["GET"])
def get_sandbox_workspace():
    """Carga el workspace IDE persistido y todos los archivos del usuario."""
    owner_id = _current_owner_id()
    if not owner_id:
        return jsonify({"error": "Unauthorized"}), 401
    try:
        data = sandbox_store.get_workspace(owner_id)
        return jsonify(data), 200
    except Exception as exc:
        logger.warning(f"[Sandbox] Error cargando workspace: {exc}")
        return jsonify({"error": str(exc)}), 500


@sandbox_bp.route("/api/sandbox/workspace", methods=["PATCH"])
def patch_sandbox_workspace():
    """Persiste el estado del IDE (pestaña activa, archivo abierto, tabs, is_open, dataset)."""
    owner_id = _current_owner_id()
    if not owner_id:
        return jsonify({"error": "Unauthorized"}), 401
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "JSON object body required."}), 400

    kwargs = {}
    if "active_file_path" in data:
        kwargs["active_file_path"] = data.get("active_file_path")
    if "entrypoint_path" in data:
        kwargs["entrypoint_path"] = data.get("entrypoint_path")
    if "open_tabs" in data:
        kwargs["open_tabs"] = data.get("open_tabs")
    if "active_tab" in data:
        kwargs["active_tab"] = data.get("active_tab")
    if "is_open" in data:
        kwargs["is_open"] = data.get("is_open")
    if "backtest_dataset_id" in data:
        kwargs["backtest_dataset_id"] = data.get("backtest_dataset_id")
    if "last_output" in data:
        kwargs["last_output"] = data.get("last_output")

    try:
        ws = sandbox_store.update_workspace_state(owner_id, **kwargs)
        return jsonify({"workspace": ws}), 200
    except ValueError as val_err:
        return jsonify({"error": str(val_err)}), 400
    except Exception as exc:
        logger.warning(f"[Sandbox] Error actualizando workspace: {exc}")
        return jsonify({"error": str(exc)}), 500


@sandbox_bp.route("/api/sandbox/files", methods=["PUT"])
def save_sandbox_file():
    """Crea o actualiza un archivo en PostgreSQL."""
    owner_id = _current_owner_id()
    if not owner_id:
        return jsonify({"error": "Unauthorized"}), 401
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "JSON object body required."}), 400
    path = data.get("path")
    content = data.get("content", "")
    open_in_editor = bool(data.get("open_in_editor", True))
    set_entrypoint = bool(data.get("set_entrypoint", False))
    try:
        saved = sandbox_store.upsert_file(
            owner_id,
            path,
            content,
            last_modified_by="user",
            open_in_editor=open_in_editor,
            set_entrypoint=set_entrypoint,
        )
        return jsonify({"file": saved}), 200
    except ValueError as val_err:
        return jsonify({"error": str(val_err)}), 400
    except Exception as exc:
        logger.warning(f"[Sandbox] Error guardando archivo: {exc}")
        return jsonify({"error": str(exc)}), 500


@sandbox_bp.route("/api/sandbox/files/rename", methods=["PATCH"])
def rename_sandbox_file():
    """Renombra o mueve un archivo en el workspace IDE."""
    owner_id = _current_owner_id()
    if not owner_id:
        return jsonify({"error": "Unauthorized"}), 401
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "JSON object body required."}), 400
    old_path = data.get("old_path")
    new_path = data.get("new_path")
    try:
        ok, payload = sandbox_store.rename_file(owner_id, old_path, new_path)
        if not ok:
            return jsonify({"error": payload}), 404
        return jsonify({"file": payload}), 200
    except ValueError as val_err:
        return jsonify({"error": str(val_err)}), 400
    except Exception as exc:
        logger.warning(f"[Sandbox] Error renombrando archivo: {exc}")
        return jsonify({"error": str(exc)}), 500


@sandbox_bp.route("/api/sandbox/files", methods=["DELETE"])
def delete_sandbox_file():
    """Elimina un archivo del workspace IDE."""
    owner_id = _current_owner_id()
    if not owner_id:
        return jsonify({"error": "Unauthorized"}), 401
    data = request.get_json(silent=True) or {}
    path = data.get("path") or request.args.get("path")
    try:
        ok, err_msg = sandbox_store.delete_file(owner_id, path)
        if not ok:
            return jsonify({"error": err_msg}), 400
        return jsonify({"deleted": True, "path": sandbox_store.normalize_sandbox_path(path)}), 200
    except ValueError as val_err:
        return jsonify({"error": str(val_err)}), 400
    except Exception as exc:
        logger.warning(f"[Sandbox] Error eliminando archivo: {exc}")
        return jsonify({"error": str(exc)}), 500


@sandbox_bp.route("/api/sandbox/templates", methods=["GET"])
def list_templates():
    """Lista las plantillas cuantitativas disponibles en el Sandbox."""
    templates = get_all_templates()
    return jsonify({"templates": templates}), 200


@sandbox_bp.route("/api/sandbox/templates/<template_id>", methods=["GET"])
def get_template(template_id: str):
    """Devuelve los detalles y código fuente de una plantilla específica."""
    template = get_template_by_id(template_id)
    if not template:
        return jsonify({"error": f"Plantilla '{template_id}' no encontrada."}), 404
    return jsonify({"template": template}), 200


@sandbox_bp.route("/api/sandbox/libraries", methods=["GET"])
def list_libraries():
    """Devuelve el catálogo de librerías científicas y de backtesting del Sandbox."""
    catalog = inspect_sandbox_libraries()
    return jsonify(catalog), 200
