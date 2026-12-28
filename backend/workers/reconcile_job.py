"""Worker Job: reconciliación periódica de órdenes ejecutadas contra Kraken.

Diseñado para ejecutarse desacoplado de la API Flask en el contenedor worker
(mismo patrón que `sentinel_job.py`): sincroniza el estado de las órdenes
enviadas (fills, cancelaciones), marca las simuladas como FILLED y cierra
protecciones SL/TP huérfanas de setups ya terminados.
"""

import logging
import time
from typing import Any, Callable, Dict, Optional

from services.execution.execution_reconciler import (
    cleanup_orphan_protections,
    reconcile_once,
)

logger = logging.getLogger(__name__)


def process_reconcile_cycle(socketio_emitter: Optional[Callable] = None) -> Dict[str, Any]:
    """Ejecuta un ciclo completo de reconciliación + limpieza de protecciones.

    `socketio_emitter` (opcional) recibe (event=..., data=...) para retransmitir
    los eventos kr_order_update / kr_protections_closed a los clientes.
    """
    emitter = None
    if socketio_emitter:
        def emitter(event: str, data: Dict[str, Any]):
            socketio_emitter(event=event, data=data)

    started = time.time()
    stats: Dict[str, Any] = {
        "timestamp": started,
        "reconcile": reconcile_once(emitter=emitter),
        "cleanup": cleanup_orphan_protections(emitter=emitter),
    }
    stats["duration_ms"] = round((time.time() - started) * 1000, 1)

    reconcile = stats["reconcile"]
    if reconcile.get("updated", 0) > 0 or stats["cleanup"].get("canceled", 0) > 0:
        logger.info(
            f"[ReconcileWorker] checked={reconcile.get('checked', 0)} "
            f"updated={reconcile.get('updated', 0)} "
            f"protections_canceled={stats['cleanup'].get('canceled', 0)} "
            f"errors={reconcile.get('errors', 0) + stats['cleanup'].get('errors', 0)}"
        )
    return stats
