"""Operaciones y libro mayor de Kraken.

Permisos de API usados: Query Trades History (`TradesHistory`) y
Query Ledger Entries (`Ledgers`).

Kraken devuelve `trades` y `ledger` como DICT indexado por txid/refid (NO como
lista); se aplanan a LISTA inyectando el id con `normalize_keyed_dict`, para que
el frontend y las tools MCP puedan iterarlos con `.map()` sin crashear.
"""

from services.kraken_execution.kraken_client import (
    kraken_private_post,
    normalize_keyed_dict,
)


def get_trades_history(txid=None, trade_token=None) -> dict:
    """Operaciones ejecutadas (endpoint TradesHistory)."""
    fields = {}
    if txid:
        fields["txid"] = txid
    if trade_token:
        fields["trade_token"] = trade_token
    result = kraken_private_post("TradesHistory", fields) or {}
    trades = normalize_keyed_dict(result, "trades", "txid")
    return {"trades": trades, "count": len(trades)}


def get_ledger_entries(asset=None) -> dict:
    """Entradas del libro mayor (endpoint Ledgers); opcionalmente por activo."""
    fields = {"asset": asset} if asset else {}
    result = kraken_private_post("Ledgers", fields) or {}
    ledger = normalize_keyed_dict(result, "ledger", "id")
    return {"ledger": ledger, "count": len(ledger)}
