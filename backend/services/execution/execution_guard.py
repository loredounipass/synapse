"""Reglas de seguridad antes de enviar una orden real a Kraken.

El guard es determinista y sin efectos secundarios: devuelve un GuardVerdict
con `allowed`, `reason` y `warnings`. Ninguna otra capa decide si se ejecuta.

Conscious del venue:
  - 'crypto'      -> exige credenciales SPOT  (KRAKENAPI / KRAKENAPI_SECRET).
  - 'crypto_perp' -> exige credenciales de KRaken FUTURES
                     (KRAKENAPIPFUTUROS / KRAKENAPIPFUTUROS_SECRET).

El interruptor maestro KRAKEN_EXECUTION_ENABLED=false es una PAUSA GLOBAL (no
simulación): no se envía nada y se registra el motivo.
"""

from dataclasses import dataclass, field
from typing import List

from services.kraken_execution.kraken_config import (
    is_execution_enabled,
    market_credentials_configured,
)
from services.kraken_execution.kraken_pairs import (
    EXECUTABLE_MARKETS,
    is_tradable,
)


@dataclass
class GuardVerdict:
    allowed: bool
    reason: str = ""
    warnings: List[str] = field(default_factory=list)


def evaluate_setup_execution(setup: dict, already_executed: bool = False) -> GuardVerdict:
    """Evalúa si un setup ACTIVATED puede ejecutarse (real) en su venue."""
    if not setup or not setup.get("execution_enabled"):
        return GuardVerdict(
            False, reason="El setup no tiene ejecución automática habilitada."
        )

    if already_executed:
        return GuardVerdict(
            False,
            reason="Este setup ya fue enviado a Kraken (idempotencia: no se duplica).",
        )

    # Interruptor maestro: pausa global de envíos (no es simulación).
    if not is_execution_enabled():
        return GuardVerdict(
            False,
            reason=(
                "Ejecución desactivada globalmente (KRAKEN_EXECUTION_ENABLED=false). "
                "No se envió nada a Kraken."
            ),
        )

    market = str(setup.get("market") or "").lower()
    symbol = str(setup.get("symbol") or "").upper()

    if market not in EXECUTABLE_MARKETS:
        return GuardVerdict(
            False, reason=f"Mercado '{market}' no ejecutable en Kraken."
        )

    # Credenciales del venue correspondiente.
    if not market_credentials_configured(market):
        if market == "crypto_perp":
            return GuardVerdict(
                False,
                reason=(
                    "Faltan credenciales de Kraken Futures "
                    "(KRAKENAPIPFUTUROS / KRAKENAPIPFUTUROS_SECRET). Los perpetuos "
                    "requieren una clave de Derivatives aparte de la spot."
                ),
            )
        return GuardVerdict(
            False,
            reason=(
                "Faltan credenciales de Kraken Spot "
                "(KRAKENAPI / KRAKENAPI_SECRET)."
            ),
        )

    # Whitelist de activos de la app para ese mercado.
    if not is_tradable(symbol, market):
        return GuardVerdict(
            False,
            reason=(
                f"Símbolo {symbol} fuera de la whitelist de activos de la app "
                f"para el mercado '{market}'."
            ),
        )

    warnings: List[str] = []
    if market == "crypto":
        if not setup.get("quantity") and not setup.get("risk_amount"):
            warnings.append(
                "Sin cantidad ni risk_amount: la orden se enviará con cantidad 0 y "
                "Kraken la rechazará; define cantidad o riesgo en el setup."
            )
    else:  # crypto_perp
        has_margin = bool(setup.get("margin_usd"))
        has_lev = bool(setup.get("leverage"))
        if not has_margin and not setup.get("quantity") and not setup.get("risk_amount"):
            warnings.append(
                "Sin margen/cantidad/riesgo: la orden de futuros no tendrá tamaño "
                "definido; define margen + apalancamiento o cantidad."
            )
        if has_margin and not has_lev:
            warnings.append(
                "Margen sin apalancamiento: se usará el apalancamiento actual de tu "
                "cuenta Kraken Futures para ese contrato."
            )

    return GuardVerdict(True, warnings=warnings)
