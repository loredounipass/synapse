"""Operaciones y libro mayor de Kraken.

Permisos de API usados: Query Trades History (TradeHistory) y
Query Ledger Entries (Ledgers).
"""

from services.kraken_execution.kraken_client import kraken_private_post


def _normalize_trades(raw) -> list:
    """TradeHistory devuelve `trades` como lista o como dict txid->trade."""
    trades = raw.get("trades")
    if isinstance(trades, dict):
        return list(trades.values())
    return trades or []


def get_trades_history(txid=None, trade_token=None) -> dict:
    """Operaciones ejecutadas (endpoint TradeHistory)."""
    fields = {}
    if txid:
        fields["txid"] = txid
    if trade_token:
        fields["trade_token"] = trade_token
    result = kraken_private_post("TradeHistory", fields) or {}
    trades = _normalize_trades(result)
    return {"trades": trades, "count": result.get("count", len(trades))}


def get_ledger_entries(asset=None) -> dict:
    """Entradas del libro mayor (endpoint Ledgers); opcionalmente por activo."""
    fields = {"asset": asset} if asset else {}
    result = kraken_private_post("Ledgers", fields) or {}
    ledger = result.get("ledger") or []
    return {"ledger": ledger, "count": len(ledger)}
