"""Punto de entrada principal para el Contenedor Worker (BullMQ / Redis Queues).

Ejecuta los jobs desacoplados de:
- Sentinel Daemon 24/7 (Monitoreo de órdenes y niveles clave)
- Cola de Backtesting y Cómputo Cuantitativo
"""

import logging
import os
import signal
import sys
import time
from pathlib import Path
from dotenv import load_dotenv

# Cargar variables de entorno
load_dotenv()
_backend_env = Path(__file__).resolve().parent.parent / ".env"
if _backend_env.is_file():
    load_dotenv(_backend_env)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("TradingWorker")

from common.cache import get_trading_cached
from common.redis_client import redis_url
from database.chat_store import initialize_database
from services.kraken_execution.kraken_config import reconcile_interval_seconds
from workers.sentinel_job import process_sentinel_cycle
from workers.backtest_job import process_backtest_job
from workers.reconcile_job import process_reconcile_cycle

_running = True


def _signal_handler(signum, frame):
    global _running
    logger.info(f"[TradingWorker] Señal recibida ({signum}). Deteniendo gracefully...")
    _running = False


def run_worker_loop():
    """Bucle de ejecución del worker desacoplado."""
    global _running
    signal.signal(signal.SIGINT, _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)

    poll_interval = float(os.getenv("SENTINEL_POLL_INTERVAL_SECONDS", "5.0"))
    reconcile_interval = reconcile_interval_seconds()
    logger.info(
        f"[TradingWorker] Iniciado en Redis: {redis_url()} | "
        f"Intervalo Sentinel: {poll_interval}s | Intervalo Reconciler Kraken: {reconcile_interval}s"
    )

    # Inicializar esquema de base de datos si fuera necesario
    try:
        initialize_database()
    except Exception as e:
        logger.warning(f"[TradingWorker] Warning inicializando DB: {e}")

    last_sentinel_run = 0.0
    last_reconcile_run = 0.0

    while _running:
        now = time.time()
        # 1. Ejecutar ciclo de monitoreo Sentinel si venció el intervalo
        if now - last_sentinel_run >= poll_interval:
            try:
                stats = process_sentinel_cycle(fetch_fn=get_trading_cached)
                if stats["evaluated_count"] > 0:
                    logger.debug(
                        f"[TradingWorker:Sentinel] Evaluados: {stats['evaluated_count']} | "
                        f"Activados: {stats['activated_count']} | Cerrados: {stats['closed_count']}"
                    )
            except Exception as e:
                logger.error(f"[TradingWorker:Sentinel] Error en ciclo: {e}")
            last_sentinel_run = now

        # 2. Reconciliar órdenes ejecutadas contra Kraken (capa de ejecución)
        if now - last_reconcile_run >= reconcile_interval:
            try:
                process_reconcile_cycle()
            except Exception as e:
                logger.error(f"[TradingWorker:Reconciler] Error en ciclo: {e}")
            last_reconcile_run = now

        # Pequeño sleep para no saturar CPU
        time.sleep(1.0)

    logger.info("[TradingWorker] Worker finalizado con éxito.")


if __name__ == "__main__":
    run_worker_loop()
