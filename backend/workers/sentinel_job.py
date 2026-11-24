"""Worker Job para el Sentinel Daemon (Monitoreo 24/7 de Trading Setups).

Diseñado para ejecutarse desacoplado de la API Flask en un contenedor worker dedicado
mediante BullMQ / Redis queues, garantizando alta disponibilidad sin sobrecargar el servidor web.
"""

import logging
import time
from typing import Any, Dict, List, Optional
from database.setups_store import get_all_active_setups
from services.setups.setup_engine import evaluate_setup_lifecycle

logger = logging.getLogger(__name__)


def process_sentinel_cycle(fetch_fn=None, socketio_emitter=None) -> Dict[str, Any]:
    """Ejecuta un ciclo completo de evaluación de setups activos (PENDING y ACTIVATED).

    Retorna un reporte del ciclo con conteo de evaluados, activados, cerrados y errores.
    """
    stats = {
        "timestamp": time.time(),
        "evaluated_count": 0,
        "activated_count": 0,
        "closed_count": 0,
        "errors_count": 0,
    }

    try:
        active_setups = get_all_active_setups()
        stats["evaluated_count"] = len(active_setups)

        for setup in active_setups:
            setup_id = setup.get("id")
            symbol = setup.get("symbol", "")
            current_status = setup.get("status", "PENDING")

            try:
                eval_res = evaluate_setup_lifecycle(
                    setup=setup,
                    fetch_fn=fetch_fn,
                )
                state_changed = eval_res.get("state_changed", False)
                if state_changed:
                    updated_setup = eval_res.get("setup", {})
                    new_status = updated_setup.get("status", "")
                    outcome = updated_setup.get("outcome", "")

                    if new_status == "ACTIVATED":
                        stats["activated_count"] += 1
                    elif new_status == "CLOSED":
                        stats["closed_count"] += 1

                    logger.info(
                        f"[SentinelWorker] Setup {setup_id} ({symbol}) cambió: "
                        f"{current_status} -> {new_status} ({outcome})"
                    )

                    if socketio_emitter:
                        try:
                            socketio_emitter(
                                event="trading_setup_alert",
                                data={
                                    "setup_id": setup_id,
                                    "symbol": symbol,
                                    "status": new_status,
                                    "outcome": outcome,
                                },
                            )
                        except Exception as e_sock:
                            logger.warning(f"[SentinelWorker] Error emitiendo alerta: {e_sock}")

            except Exception as e_eval:
                logger.warning(f"[SentinelWorker] Error evaluando setup {setup_id}: {e_eval}")
                stats["errors_count"] += 1

    except Exception as e:
        logger.error(f"[SentinelWorker] Error en ciclo sentinel: {e}", exc_info=True)
        stats["errors_count"] += 1

    return stats
