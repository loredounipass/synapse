"""Worker Job para Backtesting y Cómputo Cuantitativo Pesado.

Recibe tareas encoladas desde la API o el Sandbox de la UI, ejecuta las
simulaciones en subprocesos aislados y publica los resultados en Redis.
"""

import json
import logging
from typing import Any, Dict
from services.sandbox.executor import execute_python_code

logger = logging.getLogger(__name__)


def process_backtest_job(job_data: Dict[str, Any], fetch_fn=None) -> Dict[str, Any]:
    """Ejecuta una tarea de backtest y computación cuantitativa en segundo plano."""
    code = job_data.get("code", "")
    symbol = job_data.get("symbol", "BTC/USDT")
    interval = job_data.get("interval", "15m")
    market = job_data.get("market", "crypto")
    provider = job_data.get("provider", "coinbase")
    timeout = float(job_data.get("timeout", 8.0))

    logger.info(f"[BacktestWorker] Procesando simulación para {symbol} ({interval})")

    context_data = None
    if fetch_fn:
        try:
            cached = fetch_fn(symbol, interval, market, provider=provider)
            if isinstance(cached, dict) and cached.get("precio") is not None:
                context_data = cached
        except Exception as e:
            logger.warning(f"[BacktestWorker] No se pudo obtener dataset para {symbol}: {e}")

    result = execute_python_code(
        code=code,
        context_data=context_data,
        timeout=timeout,
    )

    logger.info(
        f"[BacktestWorker] Simulación completada para {symbol} en "
        f"{result.get('execution_time_ms', 0)}ms (Success: {result.get('success')})"
    )
    return result
