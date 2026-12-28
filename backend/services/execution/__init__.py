"""Capa de ejecución automática de trades (setups → Kraken).

Re-agrega la API pública del paquete siguiendo el patrón de
`services/setups/__init__.py`.
"""

from services.execution.execution_guard import GuardVerdict, evaluate_setup_execution
from services.execution.order_planner import (
    build_entry_order,
    build_futures_entry_order,
    build_futures_leverage,
    build_futures_protection_orders,
    build_protection_orders,
    compute_futures_size,
    compute_quantity,
    protection_expiretm,
)
from services.execution.execution_service import (
    on_setup_activated,
    on_setup_not_executed,
    set_execution_emitter,
    sync_stop_loss,
)
from services.execution.execution_reconciler import (
    cleanup_orphan_protections,
    reconcile_once,
)
from services.execution.bot_registry import (
    ensure_bot_for_setup,
    stop_bot_for_setup,
)

__all__ = [
    "GuardVerdict", "evaluate_setup_execution",
    "build_entry_order", "build_protection_orders", "compute_quantity",
    "build_futures_entry_order", "build_futures_protection_orders",
    "build_futures_leverage", "compute_futures_size", "protection_expiretm",
    "on_setup_activated", "on_setup_not_executed", "set_execution_emitter",
    "sync_stop_loss",
    "reconcile_once", "cleanup_orphan_protections",
    "ensure_bot_for_setup", "stop_bot_for_setup",
]
