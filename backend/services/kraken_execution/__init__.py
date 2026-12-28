"""Capa de ejecución privada de Kraken.

Re-agrega la API pública del paquete siguiendo el patrón de
`services/data_fetchers/__init__.py`: los consumers (tools MCP, rutas REST,
execution service, reconciler) importan desde `services.kraken_execution`.
"""

from services.kraken_execution.kraken_config import (
    get_api_key,
    get_api_secret,
    get_futures_api_key,
    get_futures_api_secret,
    is_credentials_configured,
    is_execution_enabled,
    is_futures_configured,
    market_credentials_configured,
    order_timeout_seconds,
    reconcile_interval_seconds,
)
from services.kraken_execution.kraken_errors import (
    KrakenExecutionError,
    normalize_kraken_response,
)
from services.kraken_execution.kraken_client import kraken_private_post
from services.kraken_execution.kraken_signer import (
    build_nonce,
    build_signed_headers,
    sign_request,
)
from services.kraken_execution.kraken_pairs import (
    EXECUTABLE_MARKETS,
    STABLE_ASSETS,
    is_executable_market,
    is_tradable,
    perp_to_spot_symbol,
    resolve_futures_symbol,
    resolve_kraken_pair,
)
from services.kraken_execution import kraken_futures_client
from services.kraken_execution.kraken_futures_client import (
    build_authent,
    cancel_order as futures_cancel_order,
    get_account as futures_get_account,
    get_open_orders as futures_get_open_orders,
    get_positions as futures_get_positions,
    send_order as futures_send_order,
    set_leverage as futures_set_leverage,
)
from services.kraken_execution.kraken_account import (
    get_balances,
    get_portfolio_summary,
    get_trade_balance,
)
from services.kraken_execution.kraken_orders import (
    add_order,
    cancel_all_orders,
    cancel_order,
    edit_order,
    get_closed_orders,
    get_open_orders,
    map_kraken_status,
)
from services.kraken_execution.kraken_trades import (
    get_ledger_entries,
    get_trades_history,
)
from services.kraken_execution.kraken_fees import (
    get_fees,
    get_trade_volume,
)
from services.kraken_execution.kraken_ws_client import (
    KrakenWsClient,
    KrakenWsTokenManager,
    WS_AUTH_URL,
    WS_TRANSPORT_ERROR_CODES,
    get_default_ws_client,
)
from services.kraken_execution.kraken_ws_trading import (
    cancel_order_router,
    submit_order,
    ws_pair_from_symbol,
)
from services.kraken_execution.kraken_ws_bridge import (
    KrakenWsBridge,
    get_kraken_ws_bridge,
    start_kraken_ws_bridge,
    stop_kraken_ws_bridge,
)

__all__ = [
    "get_api_key", "get_api_secret", "get_futures_api_key",
    "get_futures_api_secret", "is_credentials_configured", "is_execution_enabled",
    "is_futures_configured", "market_credentials_configured",
    "order_timeout_seconds", "reconcile_interval_seconds",
    "KrakenExecutionError", "normalize_kraken_response", "kraken_private_post",
    "build_nonce", "build_signed_headers", "sign_request",
    "EXECUTABLE_MARKETS", "STABLE_ASSETS", "is_executable_market", "is_tradable",
    "perp_to_spot_symbol", "resolve_futures_symbol", "resolve_kraken_pair",
    "kraken_futures_client", "build_authent", "futures_cancel_order",
    "futures_get_account", "futures_get_open_orders", "futures_get_positions",
    "futures_send_order", "futures_set_leverage",
    "get_balances", "get_portfolio_summary", "get_trade_balance",
    "add_order", "cancel_all_orders", "cancel_order", "edit_order",
    "get_closed_orders", "get_open_orders", "map_kraken_status",
    "get_ledger_entries", "get_trades_history",
    "get_fees", "get_trade_volume",
    "KrakenWsClient", "KrakenWsTokenManager", "WS_AUTH_URL",
    "WS_TRANSPORT_ERROR_CODES", "get_default_ws_client",
    "cancel_order_router", "submit_order", "ws_pair_from_symbol",
    "KrakenWsBridge", "get_kraken_ws_bridge",
    "start_kraken_ws_bridge", "stop_kraken_ws_bridge",
]
