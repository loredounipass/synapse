"""Sentinel Daemon: Servicio centinela en segundo plano para supervisión 24/7 de Trading Setups.

Monitorea continuamente setups en estado PENDING y ACTIVATED contra los feeds de mercado en Redis,
evalúa disparadores de entrada y salida, actualiza outcomes y emite alertas en tiempo real
vía WebSockets (Socket.IO) sin requerir interacción manual del usuario en el navegador.
"""

import logging
import os
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from database import setups_store
from services.setups.setup_engine import evaluate_setup_lifecycle

logger = logging.getLogger(__name__)

DEFAULT_POLL_INTERVAL = float(os.getenv("SENTINEL_POLL_INTERVAL_SECONDS", "5.0"))


class SentinelDaemon:
    """Demoniio centinela autónomo para monitoreo continuo de setups."""

    def __init__(
        self,
        socketio: Optional[Any] = None,
        fetch_fn: Optional[Callable] = None,
        poll_interval: Optional[float] = None,
    ):
        self.socketio = socketio
        self.fetch_fn = fetch_fn
        self.poll_interval = float(poll_interval or DEFAULT_POLL_INTERVAL)
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._evaluation_count = 0
        self._last_evaluated_at: Optional[float] = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def stats(self) -> Dict[str, Any]:
        return {
            "is_running": self.is_running,
            "poll_interval": self.poll_interval,
            "evaluations_run": self._evaluation_count,
            "last_evaluated_at": self._last_evaluated_at,
        }

    def start(self) -> None:
        """Inicia el hilo daemon en segundo plano si no está activo."""
        with self._lock:
            if self.is_running:
                logger.info("[SentinelDaemon] El daemon ya se encuentra activo.")
                return

            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                name="WoodySentinelDaemon",
                daemon=True,
            )
            self._thread.start()
            logger.info(
                f"[SentinelDaemon] 🛡️ Sentinel Daemon iniciado con intervalo de {self.poll_interval}s."
            )

    def stop(self, timeout: float = 3.0) -> None:
        """Detiene el hilo daemon de forma ordenada."""
        with self._lock:
            if not self.is_running:
                return

            self._stop_event.set()
            if self._thread:
                self._thread.join(timeout=timeout)
                self._thread = None
            logger.info("[SentinelDaemon] Sentinel Daemon detenido.")

    def evaluate_once(self) -> List[Dict[str, Any]]:
        """Ejecuta una ronda completa de evaluación sobre todos los setups activos."""
        results: List[Dict[str, Any]] = []

        try:
            active_setups = setups_store.get_all_active_setups()
        except Exception as exc:
            logger.error(f"[SentinelDaemon] Error consultando setups activos de la BD: {exc}")
            return results

        if not active_setups:
            return results

        for setup in active_setups:
            setup_id = setup.get("id")
            symbol = setup.get("symbol", "")
            direction = setup.get("direction", "")
            market = setup.get("market", "crypto")
            provider = setup.get("provider", "coinbase")
            timeframe = setup.get("timeframe", "15m")

            try:
                eval_res = evaluate_setup_lifecycle(setup, fetch_fn=self.fetch_fn)
                results.append(eval_res)

                state_changed = eval_res.get("state_changed", False)
                alert_triggered = eval_res.get("alert_triggered", False)

                if state_changed or alert_triggered:
                    updated_setup = eval_res.get("setup", {})
                    new_status = updated_setup.get("status", "")
                    outcome = updated_setup.get("outcome", "")

                    alert_payload = {
                        "type": "setup_alert",
                        "setup": updated_setup,
                        "status": new_status,
                        "outcome": outcome,
                        "symbol": symbol,
                        "direction": direction,
                        "alert_triggered": alert_triggered,
                        "state_changed": state_changed,
                        "message": (
                            f"🎉 SETUP ACTIVADO: {symbol} {direction} en ${updated_setup.get('entry_price')}"
                            if new_status == "ACTIVATED"
                            else f"📊 SETUP {new_status}: {symbol} {direction} ({outcome})"
                        ),
                        "timestamp": time.time(),
                    }

                    logger.info(f"[SentinelDaemon] 🔔 {alert_payload['message']}")

                    if self.socketio:
                        try:
                            # Difusión global de la alerta
                            self.socketio.emit("trading_setup_alert", alert_payload)
                            self.socketio.emit("trading_setup_update", {"setup": updated_setup})

                            # Difusión en la sala específica del par
                            room_name = f"{market}:{provider}:{symbol}:{timeframe}"
                            self.socketio.emit("trading_setup_alert", alert_payload, room=room_name)
                        except Exception as emit_err:
                            logger.warning(
                                f"[SentinelDaemon] Error emitiendo alerta vía WebSockets: {emit_err}"
                            )

            except Exception as exc:
                logger.error(
                    f"[SentinelDaemon] Error evaluando setup {setup_id} ({symbol} {direction}): {exc}"
                )

        self._evaluation_count += 1
        self._last_evaluated_at = time.time()
        return results

    def _run_loop(self) -> None:
        """Bucle principal de ejecución del daemon."""
        logger.info("[SentinelDaemon] Bucle de monitoreo 24/7 en marcha...")
        while not self._stop_event.is_set():
            try:
                self.evaluate_once()
            except Exception as exc:
                logger.error(f"[SentinelDaemon] Error inesperado en el ciclo del centinela: {exc}")

            # Dormir respetando la señal de parada
            self._stop_event.wait(self.poll_interval)


# ─────────────────────────────────────────────────────────────────────────────
# Singleton / Helper de Ciclo de Vida del Daemon
# ─────────────────────────────────────────────────────────────────────────────
_daemon_instance: Optional[SentinelDaemon] = None
_daemon_lock = threading.Lock()


def start_sentinel_daemon(
    socketio: Optional[Any] = None,
    fetch_fn: Optional[Callable] = None,
    poll_interval: Optional[float] = None,
) -> SentinelDaemon:
    """Crea e inicia la instancia global del Sentinel Daemon."""
    global _daemon_instance
    with _daemon_lock:
        if _daemon_instance is None:
            _daemon_instance = SentinelDaemon(
                socketio=socketio,
                fetch_fn=fetch_fn,
                poll_interval=poll_interval,
            )
        else:
            if socketio and not _daemon_instance.socketio:
                _daemon_instance.socketio = socketio
            if fetch_fn and not _daemon_instance.fetch_fn:
                _daemon_instance.fetch_fn = fetch_fn

        if not _daemon_instance.is_running:
            _daemon_instance.start()

        return _daemon_instance


def stop_sentinel_daemon() -> None:
    """Detiene la instancia global del Sentinel Daemon si está activa."""
    global _daemon_instance
    with _daemon_lock:
        if _daemon_instance:
            _daemon_instance.stop()
            _daemon_instance = None


def get_sentinel_daemon() -> Optional[SentinelDaemon]:
    """Obtiene la instancia global actual del Sentinel Daemon."""
    return _daemon_instance
