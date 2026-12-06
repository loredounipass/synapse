"""Blueprint de rutas del Sandbox de Código: /api/sandbox

Permite ejecutar scripts de análisis cuantitativo, backtesting y cálculo
de probabilidades en tiempo real con inyección de datos de mercado del activo activo.
"""

import logging
from flask import Blueprint, jsonify, request, g
from common.cache import get_stock_provider
from services.sandbox import (
    execute_python_code,
    get_all_templates,
    get_template_by_id,
    inspect_sandbox_libraries,
)
from services.sandbox.executor import MAX_TIMEOUT_SECONDS
from services.setups.parameters_service import get_sandbox_setup_parameters

logger = logging.getLogger(__name__)

sandbox_bp = Blueprint("sandbox", __name__)

_get_cached_fn = None


def init_sandbox_routes(get_trading_cached_fn):
    """Inyecta la función de acceso a la caché de mercado."""
    global _get_cached_fn
    _get_cached_fn = get_trading_cached_fn


@sandbox_bp.route("/api/sandbox/run", methods=["POST"])
def run_code():
    """Ejecuta un script de Python en el entorno Sandbox aislado."""
    data = request.get_json()
    if not isinstance(data, dict):
        return jsonify({"error": "Se requiere un cuerpo JSON válido."}), 400

    code = data.get("code", "")
    if not isinstance(code, str) or not code.strip():
        return jsonify({"error": "El campo 'code' es obligatorio."}), 400

    symbol = data.get("symbol", "BTC/USDT")
    interval = data.get("interval", "15m")
    market = data.get("market", "crypto")
    provider = data.get("provider", "coinbase")
    if market == "stock":
        provider = get_stock_provider(str(symbol).upper())
    elif market == "crypto_perp":
        provider = "kraken"
    try:
        timeout = float(data.get("timeout", 10.0))
    except (TypeError, ValueError):
        timeout = 10.0
    # Límite único compartido por REST y MCP para el subproceso Python.
    timeout = min(MAX_TIMEOUT_SECONDS, max(1.0, timeout))

    # Obtener el snapshot del mercado si la función de caché está inyectada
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

    setup_parameters = None
    user = getattr(g, "current_user", None)
    if user and user.get("id") and "SETUP_PARAMETERS" in code:
        setup_parameters = get_sandbox_setup_parameters(user["id"])

    result = execute_python_code(
        code=code,
        context_data=context_data,
        timeout=timeout,
        backtest_dataset_id=backtest_dataset_id,
        setup_parameters=setup_parameters,
    )

    return jsonify(result), 200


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
