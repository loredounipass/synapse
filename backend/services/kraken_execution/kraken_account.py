"""Cuenta Kraken: saldos (Query Funds), cartera/equity (TradeBalance).

Permisos de API usados: Query Funds. Las funciones devuelven dicts normalizados
y lanzan KrakenExecutionError en fallos (lo traduce el caller).
"""

from services.kraken_execution.kraken_client import kraken_private_post

# Claves alternatives que Kraken ha usado a lo largo de las versiones de
# TradeBalance; se toleran todas para no romper ante cambios menores del API.
_EQUITY_KEYS = ("eb", "equity")
_FREE_EQUITY_KEYS = ("eb-fl", "free_equity")
_MARGIN_KEYS = ("m", "margin_balance")
_NET_KEYS = ("n", "net_trade_balance", "ntradeBalance")
_COST_KEYS = ("c", "cost", "cost_balance")
_TB_KEYS = ("tb", "trade_balance")
_UPNL_KEYS = ("upnl", "unrealized_net_profit_loss")


def _pick(source: dict, keys):
    for key in keys:
        if source.get(key) is not None:
            return source.get(key)
    return None


def get_balances() -> dict:
    """Saldos por activo: {asset: "balance"} (endpoint Balance)."""
    return kraken_private_post("Balance", {}) or {}


def get_trade_balance(asset=None) -> dict:
    """Balance de trading (endpoint TradeBalance); opcionalmente por activo."""
    fields = {"asset": asset} if asset else {}
    return kraken_private_post("TradeBalance", fields) or {}


def get_portfolio_summary() -> dict:
    """Cartera consolidada: equity + desglose de TradeBalance."""
    tb = get_trade_balance()
    return {
        "equity": _pick(tb, _EQUITY_KEYS),
        "free_equity": _pick(tb, _FREE_EQUITY_KEYS),
        "margin_balance": _pick(tb, _MARGIN_KEYS),
        "net_trade_balance": _pick(tb, _NET_KEYS),
        "cost_balance": _pick(tb, _COST_KEYS),
        "trade_balance": _pick(tb, _TB_KEYS),
        "unrealized_net_profit_loss": _pick(tb, _UPNL_KEYS),
        "raw": tb,
    }
