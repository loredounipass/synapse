"""Bridge WebSocket → Socket.IO: lectura en tiempo real de la cuenta Kraken.

Conecta el cliente WebSocket privado (canales `openOrders` y `ownTrades`) con
el Socket.IO de Synapse para que el frontend reciba actualizaciones EN VIVO sin
esperar al polling:

  - `kr_ws_order_update`    -> cambios en órdenes abiertas (status, vol_exec, ...)
  - `kr_ws_fill`            -> fills ejecutados (ownTrades)
  - `kr_ws_balances_update` -> saldos refrescados vía REST tras una ráfaga de
                               eventos (debounce; Kraken v1 no tiene canal de
                               balances privados, se consulta Balance bajo demanda)

Sigue el patrón de singleton/ciclo de vida de `services/setups/sentinel_daemon.py`.
"""

import logging
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from services.kraken_execution.kraken_config import is_credentials_configured
from services.kraken_execution.kraken_ws_client import get_default_ws_client

logger = logging.getLogger(__name__)

BALANCES_DEBOUNCE_SECONDS = 3.0


def extract_order_updates(payload) -> List[Dict[str, Any]]:
    """Normaliza el payload del canal openOrders a una lista de updates planos.

    El payload v1 es una lista de dicts `{order_id: {...}}` (snapshot o update
    de status). Extrae los campos útiles para la UI/telemetría.
    """
    updates: List[Dict[str, Any]] = []
    if not isinstance(payload, list):
        return updates
    for item in payload:
        if not isinstance(item, dict):
            continue
        for order_id, data in item.items():
            if not isinstance(data, dict):
                continue
            descr = data.get("descr") or {}
            updates.append({
                "order_id": order_id,
                "status": data.get("status"),
                "pair": descr.get("pair"),
                "type": descr.get("type"),
                "ordertype": descr.get("ordertype"),
                "vol": data.get("vol"),
                "vol_exec": data.get("vol_exec"),
                "avg_price": data.get("avg_price"),
                "cancel_reason": data.get("cancel_reason"),
            })
    return updates


class KrakenWsBridge:
    """Cablea los canales privados de Kraken WS hacia Socket.IO."""

    def __init__(self, socketio=None):
        self.socketio = socketio
        self.client = get_default_ws_client()
        self._balances_lock = threading.Lock()
        self._last_balances_refresh = 0.0
        self._started = False

    @property
    def is_started(self) -> bool:
        return self._started

    def start(self):
        if self._started:
            return
        self.client.register_handler("openOrders", self._on_open_orders)
        self.client.register_handler("ownTrades", self._on_own_trades)
        self.client.start()
        self._started = True
        logger.info("[KrakenWsBridge] Bridge de tiempo real iniciado.")

    def stop(self):
        if not self._started:
            return
        self.client.stop()
        self._started = False
        logger.info("[KrakenWsBridge] Bridge de tiempo real detenido.")

    def _emit(self, event: str, data: Dict[str, Any]):
        if self.socketio is None:
            return
        try:
            self.socketio.emit(event, data)
        except Exception as exc:
            logger.warning(f"[KrakenWsBridge] Error emitiendo {event}: {exc}")

    def _on_open_orders(self, payload, raw):
        updates = extract_order_updates(payload)
        self._emit("kr_ws_order_update", {
            "channel": "openOrders",
            "updates": updates,
            "ts": time.time(),
        })
        self._schedule_balances_refresh()

    def _on_own_trades(self, payload, raw):
        self._emit("kr_ws_fill", {
            "channel": "ownTrades",
            "trades": payload if isinstance(payload, list) else [payload],
            "ts": time.time(),
        })
        self._schedule_balances_refresh()

    def _schedule_balances_refresh(self):
        """Debounce: tras una ráfaga de eventos, refresca saldos una sola vez."""
        now = time.time()
        with self._balances_lock:
            if now - self._last_balances_refresh < BALANCES_DEBOUNCE_SECONDS:
                return
            self._last_balances_refresh = now
        threading.Thread(target=self._refresh_balances, daemon=True).start()

    def _refresh_balances(self):
        # Espera a que asentec la ráfaga de eventos antes de consultar Balance.
        time.sleep(2.0)
        try:
            from services.kraken_execution.kraken_account import get_balances
            balances = get_balances()
            self._emit("kr_ws_balances_update", {
                "balances": balances,
                "ts": time.time(),
            })
        except Exception as exc:
            logger.debug(f"[KrakenWsBridge] Refresco de saldos falló: {exc}")


# ─────────────────────────── singleton / ciclo de vida ───────────────────────────

_bridge_instance: Optional[KrakenWsBridge] = None
_bridge_lock = threading.Lock()


def start_kraken_ws_bridge(socketio=None) -> KrakenWsBridge:
    """Crea e inicia el bridge global (solo si hay credenciales de Kraken)."""
    global _bridge_instance
    with _bridge_lock:
        if _bridge_instance is None:
            _bridge_instance = KrakenWsBridge(socketio=socketio)
        elif socketio and not _bridge_instance.socketio:
            _bridge_instance.socketio = socketio

        if is_credentials_configured():
            _bridge_instance.start()
        else:
            logger.info(
                "[KrakenWsBridge] Credenciales Kraken ausentes; bridge en reposo "
                "(configura KRAKENAPI/KRAKENAPI_SECRET para tiempo real)."
            )
        return _bridge_instance


def stop_kraken_ws_bridge():
    global _bridge_instance
    with _bridge_lock:
        if _bridge_instance is not None:
            _bridge_instance.stop()
            _bridge_instance = None


def get_kraken_ws_bridge() -> Optional[KrakenWsBridge]:
    return _bridge_instance
