"""Registro y ciclo de vida de los bots de ejecución automática.

Un bot = una automatización 24/7 gestionada por el Sentinel a partir de un
setup con `execution_enabled=true`. Se crea de forma idempotente cuando el
setup se activa y se detiene cuando el setup entra en estado terminal.
"""

import logging
from typing import Any, Dict, Optional

from database import bots_store

logger = logging.getLogger(__name__)


def ensure_bot_for_setup(setup: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Devuelve el bot del setup, creándolo si aún no existe (idempotente)."""
    if not setup or not setup.get("execution_enabled"):
        return None
    setup_id = setup.get("id")
    owner_id = setup.get("owner_id")
    if not setup_id or not owner_id:
        return None

    try:
        existing = bots_store.get_bot_by_setup(setup_id)
        if existing:
            return existing
        symbol = str(setup.get("symbol") or "").upper()
        direction = str(setup.get("direction") or "").upper()
        return bots_store.create_bot(
            owner_id=owner_id,
            name=f"Bot {symbol} {direction}",
            symbol=symbol,
            market=str(setup.get("market") or "crypto").lower(),
            setup_id=setup_id,
            strategy="setup_auto_execution",
            config={
                "order_type": setup.get("order_type") or "limit",
                "quantity": setup.get("quantity"),
                "entry_price": setup.get("entry_price"),
                "stop_loss": setup.get("stop_loss"),
                "take_profit": setup.get("take_profit"),
            },
        )
    except Exception as exc:
        logger.warning(f"[BotRegistry] No se pudo registrar bot para setup {setup_id}: {exc}")
        return None


def stop_bot_for_setup(setup_id: Any, status: str = "STOPPED") -> Optional[Dict[str, Any]]:
    """Detiene/pausa el bot enlazado a un setup (llamado por el reconciler)."""
    if not setup_id:
        return None
    try:
        return bots_store.update_bot_status_by_setup(setup_id, status)
    except Exception as exc:
        logger.warning(f"[BotRegistry] No se pudo actualizar bot del setup {setup_id}: {exc}")
        return None
