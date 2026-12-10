"""Blueprint exclusivo para datos históricos de backtesting vía MCP: /api/backtest/history.

Completamente separado de `/api/trading/<symbol>` (velas en vivo).
Solo responde a peticiones autenticadas con contexto MCP (`X-MCP-Backtest: true`)
y utiliza el almacén Redis dedicado `ta:bt:*` junto al feeder worker.
"""

import logging
from flask import Blueprint, jsonify, request

from common.cache import rate_limited
from services.backtest_data import (
    DEFAULT_BACKTEST_DAYS,
    get_or_fetch_backtest_dataset,
    summarize_backtest_dataset,
)

logger = logging.getLogger(__name__)

backtest_bp = Blueprint("backtest", __name__)

_get_cached_fn = None


def init_backtest_routes(get_trading_cached_fn):
    """Inyecta el acceso al snapshot vivo para fusionar la vela actual sin alterar el vivo."""
    global _get_cached_fn
    _get_cached_fn = get_trading_cached_fn


def _is_mcp_authorized() -> bool:
    flag = str(request.headers.get("X-MCP-Backtest") or "").strip().lower()
    return flag in ("1", "true", "yes", "woody-mcp")


@backtest_bp.route("/api/backtest/history", methods=["GET", "POST"])
def backtest_history_endpoint():
    """Consulta o prepara historial de hasta 365 días + indicadores para backtesting MCP."""
    ip = request.remote_addr or "unknown"
    if rate_limited(ip):
        return jsonify({"error": "Too many requests"}), 429

    if not _is_mcp_authorized():
        return jsonify({
            "error": "Acceso denegado: endpoint reservado exclusivamente para backtesting vía MCP.",
            "code": "MCP_ONLY_ENDPOINT",
        }), 403

    payload = request.get_json(silent=True) if request.method == "POST" else {}
    if not isinstance(payload, dict):
        payload = {}

    symbol = payload.get("symbol") or request.args.get("symbol") or "ETHUSDT"
    interval = payload.get("interval") or request.args.get("interval") or "15m"
    market = payload.get("market") or request.args.get("market") or "crypto"
    provider = payload.get("provider") or request.args.get("provider") or "coinbase"
    raw_days = payload.get("days", request.args.get("days", DEFAULT_BACKTEST_DAYS))
    force = str(payload.get("force", request.args.get("force", "false"))).lower() in ("1", "true", "yes")
    include_series = str(
        payload.get("include_series", request.args.get("include_series", "false"))
    ).lower() in ("1", "true", "yes")

    try:
        days = int(raw_days)
    except (TypeError, ValueError):
        return jsonify({"error": "El parámetro 'days' debe ser un entero entre 1 y 365."}), 400

    try:
        dataset = get_or_fetch_backtest_dataset(
            symbol=symbol,
            interval=interval,
            market=market,
            provider=provider,
            days=days,
            force=force,
            live_fetch_fn=_get_cached_fn,
        )
    except ValueError as val_err:
        return jsonify({"error": str(val_err)}), 400
    except Exception as exc:
        logger.warning(f"[BacktestRoute] Error preparando dataset {provider}:{symbol}: {exc}")
        return jsonify({"error": str(exc)}), 502

    if include_series:
        return jsonify({
            **summarize_backtest_dataset(dataset),
            "series": dataset.get("series", {}),
        }), 200

    return jsonify(summarize_backtest_dataset(dataset)), 200
