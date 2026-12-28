"""Dispatch de tool-calls del agente.

Recibe el nombre de función y sus argumentos emitidos por el modelo, ejecuta la
herramienta correspondiente (memoria o búsqueda web) y devuelve una tupla
(resultado_para_el_modelo, meta_de_telemetria).
"""

import logging
import datetime

from services.chat.memory import search_chat_history
from services.chat.web_search import web_search
from services.chat.web_scraper import fetch_web_page
from services.chat.tools_setups import (
    handle_get_user_setup_parameters,
    handle_update_user_setup_parameters,
    handle_create_trading_setup,
    handle_list_trading_setups,
    handle_update_trading_setup,
    handle_delete_trading_setup,
    handle_audit_past_performance,
)
from services.setups.parameters_service import get_sandbox_setup_parameters
from services.chat.tools_kraken import KRAKEN_TOOL_HANDLERS
from services.chat.tools_sandbox import (
    handle_control_sandbox_ui,
    handle_get_sandbox_state,
    handle_list_sandbox_libraries,
    handle_list_sandbox_templates,
    handle_prepare_backtest_dataset,
    handle_run_sandbox_code,
    handle_sandbox_delete_file,
    handle_sandbox_list_files,
    handle_sandbox_patch_file,
    handle_sandbox_read_file,
    handle_sandbox_rename_file,
    handle_sandbox_write_file,
)
from common.cache import get_stock_provider
from database import chat_store

logger = logging.getLogger(__name__)

# Fuente autoritativa del feed (se inyecta desde app.py con la funcion de cache).
# Sin ella la tool era un mero espejo del snapshot del request: si el snapshot
# venia vacio o sin 'provider', reportaba "sin datos" aunque el exchange
# estuviera respondiendo, y el agente retractaba un analisis correcto.
_market_data_source = None


def set_market_data_source(fetch_fn):
    """Inyecta fetch_fn(symbol, interval, market, provider=...) -> payload."""
    global _market_data_source
    _market_data_source = fetch_fn


def _resolve_feed_snapshot(data):
    """Devuelve (data, provider, available) consultando el feed cuando el
    snapshot del request no lo trae. La tool es la fuente de verdad."""
    market = data.get("market", "crypto")
    provider = (
        get_stock_provider(data.get("symbol", ""))
        if market == "stock"
        else ("kraken" if market == "crypto_perp" else data.get("provider"))
    )
    available = (
        provider in ("binance", "coinbase", "kraken", "alpaca", "yahoo")
        and data.get("provider") == provider
        and data.get("precio") is not None
    )
    if available or _market_data_source is None or not data.get("symbol"):
        return data, provider, available

    try:
        fetched = _market_data_source(
            data["symbol"],
            data.get("timeframe") or "15m",
            market,
            provider=provider if provider in ("binance", "coinbase", "kraken", "alpaca", "yahoo") else (
                get_stock_provider(data["symbol"]) if market == "stock" else ("kraken" if market == "crypto_perp" else "coinbase")
            ),
        )
    except Exception as error:
        logger.warning(
            f"[Chat] Feed propio de la tool fallo para {data.get('symbol')}: {error}"
        )
        return data, provider, False

    if not isinstance(fetched, dict) or fetched.get("precio") is None:
        return data, provider, False

    # El feed prevalece; la identidad del request (symbol/timeframe/market)
    # del snapshot original no se pisa con el payload del exchange.
    data = {**fetched, **{k: v for k, v in data.items() if v is not None}}
    market = data.get("market", "crypto")
    provider = (
        get_stock_provider(data.get("symbol", ""))
        if market == "stock"
        else ("kraken" if market == "crypto_perp" else data.get("provider"))
    )
    if provider:
        data["provider"] = provider
    return data, provider, provider in ("binance", "coinbase", "kraken", "alpaca", "yahoo")


def run_tool_call(
    fn_name, args, *, prompt, owner_id, current_session_id, indicator_data=None, sandbox_state=None, on_output_chunk=None
):
    """Ejecuta una tool-call del modelo. Devuelve (resultado_para_el_modelo, meta_de_telemetria)."""
    args = args if isinstance(args, dict) else {}
    if fn_name == "get_selected_market_data":
        data = indicator_data if isinstance(indicator_data, dict) else {}
        data, selected_provider, available = _resolve_feed_snapshot(data)
        market = data.get("market", "crypto")
        history = data.get("history")
        times = history.get("times") if isinstance(history, dict) else None
        order_flow = data.get("orderFlow")
        order_flow_provider = (
            order_flow.get("provider")
            if isinstance(order_flow, dict)
            else None
        )
        order_flow_matches_provider = (
            order_flow_provider == selected_provider
            if order_flow_provider
            else False
        )
        result = {
            "available": available,
            "source": "backend_selected_market_feed",
            "provider": selected_provider,
            "symbol": data.get("symbol"),
            "market": market,
            "timeframe": data.get("timeframe"),
            "price": data.get("precio"),
            "volume_24h": data.get("volumen"),
            "candle_volume": data.get("volCandle"),
            "best_bid": data.get("bestBid"),
            "best_ask": data.get("bestAsk"),
            "order_book_source": data.get("orderBookSource"),
            # La dominancia se agrega en una banda de precio y el libro es un
            # snapshot: sin estos dos campos el modelo no puede decir de cuando es
            # ni con que ancho se midio.
            "buyer_percent": data.get("buyerPercent"),
            "order_book_band_percent": data.get("orderBookBandPercent"),
            "book_age_seconds": data.get("bookAgeSeconds"),
            "order_flow": order_flow if order_flow_matches_provider else None,
            "order_flow_provider": order_flow_provider,
            "order_flow_matches_selected_provider": order_flow_matches_provider,
            "rsi": data.get("rsi"),
            "macd_histogram": data.get("macdHistogram"),
            "adx": data.get("adx"),
            "pivot": data.get("pivot"),
            "vpvr": {
                "poc": data.get("vpvr", {}).get("poc") if isinstance(data.get("vpvr"), dict) else None,
                "vah": data.get("vpvr", {}).get("vah") if isinstance(data.get("vpvr"), dict) else None,
                "val": data.get("vpvr", {}).get("val") if isinstance(data.get("vpvr"), dict) else None,
            } if isinstance(data.get("vpvr"), dict) else None,
            "data_timestamp": times[-1] if isinstance(times, list) and times else None,
            "server_time_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
            "user_local_time": data.get("geo_context", {}).get("formatted_local") if isinstance(data.get("geo_context"), dict) else None,
            "user_timezone": data.get("geo_context", {}).get("timezone") if isinstance(data.get("geo_context"), dict) else None,
            "user_location": data.get("geo_context", {}).get("location_summary") if isinstance(data.get("geo_context"), dict) else None,
        }
        if not available:
            result["message"] = (
                "El backend no tiene un precio disponible en el feed seleccionado "
                "para esta solicitud. No inventes valores de mercado."
            )
        meta = {
            "tool": "get_selected_market_data",
            "provider": selected_provider,
            "symbol": data.get("symbol"),
            "available": available,
        }
    elif fn_name == "search_chat_history":
        query = args.get("query", prompt)
        sym = args.get("symbol")
        requested_session_id = args.get("session_id")
        session_name = args.get("session_name")
        result = search_chat_history(
            query=query, symbol=sym,
            session_id=requested_session_id,
            session_name=session_name,
            owner_id=owner_id,
        )
        meta = {"tool": "search_chat_history", "query": query, "symbol": sym,
                "session_id": requested_session_id,
                "session_name": session_name,
                "found": result.get("found_records", 0)}
    elif fn_name == "rename_chat_session":
        title = args.get("title")
        if not isinstance(title, str) or not title.strip():
            result = {"renamed": False, "error": "A non-empty session title is required."}
        elif not chat_store.update_session_title(owner_id, current_session_id, title.strip()):
            result = {"renamed": False, "error": "Current chat session was not found."}
        else:
            result = {"renamed": True, "session_id": str(current_session_id), "title": title.strip()}
        meta = {
            "tool": "rename_chat_session",
            "session_id": str(current_session_id),
            "title": result.get("title"),
            "renamed": result.get("renamed", False),
        }
    elif fn_name == "get_user_setup_parameters":
        result, meta = handle_get_user_setup_parameters(args, owner_id=owner_id)
    elif fn_name == "update_user_setup_parameters":
        result, meta = handle_update_user_setup_parameters(args, owner_id=owner_id)
    elif fn_name == "create_trading_setup":
        result, meta = handle_create_trading_setup(
            args, owner_id=owner_id, fetch_fn=_market_data_source, context_data=indicator_data
        )
    elif fn_name == "list_trading_setups":
        result, meta = handle_list_trading_setups(args, owner_id=owner_id)
    elif fn_name == "update_trading_setup":
        result, meta = handle_update_trading_setup(args, owner_id=owner_id, fetch_fn=_market_data_source)
    elif fn_name == "delete_trading_setup":
        result, meta = handle_delete_trading_setup(args, owner_id=owner_id)
    elif fn_name == "audit_past_performance":
        result, meta = handle_audit_past_performance(args, owner_id=owner_id)
    elif fn_name in KRAKEN_TOOL_HANDLERS:
        # Capa de ejecución Kraken: dispatch por tabla (ver tools_kraken.py).
        result, meta = KRAKEN_TOOL_HANDLERS[fn_name](args, owner_id=owner_id)
    elif fn_name == "control_sandbox_ui":
        result, meta = handle_control_sandbox_ui(args)
    elif fn_name == "get_sandbox_state":
        result, meta = handle_get_sandbox_state(sandbox_state, owner_id=owner_id)
    elif fn_name == "sandbox_list_files":
        result, meta = handle_sandbox_list_files(args, owner_id=owner_id, sandbox_state=sandbox_state)
    elif fn_name == "sandbox_read_file":
        result, meta = handle_sandbox_read_file(args, owner_id=owner_id, sandbox_state=sandbox_state)
    elif fn_name == "sandbox_write_file":
        result, meta = handle_sandbox_write_file(args, owner_id=owner_id, sandbox_state=sandbox_state)
    elif fn_name == "sandbox_patch_file":
        result, meta = handle_sandbox_patch_file(args, owner_id=owner_id, sandbox_state=sandbox_state)
    elif fn_name == "sandbox_delete_file":
        result, meta = handle_sandbox_delete_file(args, owner_id=owner_id, sandbox_state=sandbox_state)
    elif fn_name == "sandbox_rename_file":
        result, meta = handle_sandbox_rename_file(args, owner_id=owner_id, sandbox_state=sandbox_state)
    elif fn_name == "list_sandbox_templates":
        result, meta = handle_list_sandbox_templates(args)
    elif fn_name == "list_sandbox_libraries":
        result, meta = handle_list_sandbox_libraries(args)
    elif fn_name == "prepare_backtest_dataset":
        data = indicator_data if isinstance(indicator_data, dict) else {}
        result, meta = handle_prepare_backtest_dataset(
            args, context_data=data, live_fetch_fn=_market_data_source
        )
    elif fn_name == "run_sandbox_code":
        data = indicator_data if isinstance(indicator_data, dict) else {}
        resolved_data, _, _ = _resolve_feed_snapshot(data)
        setup_parameters = None
        code = args.get("code")
        combined_text = (code if isinstance(code, str) else "") + " " + str((sandbox_state or {}).get("files") or "")
        if owner_id and ("SETUP_PARAMETERS" in combined_text or "synapse_ctx" in combined_text or not isinstance(code, str)):
            setup_parameters = get_sandbox_setup_parameters(owner_id)
        result, meta = handle_run_sandbox_code(
            args,
            context_data=resolved_data,
            sandbox_state=sandbox_state,
            setup_parameters=setup_parameters,
            owner_id=owner_id,
            on_output_chunk=on_output_chunk,
        )
    elif fn_name == "web_search":
        query = args.get("query", prompt)
        result = web_search(
            query=query, max_results=args.get("max_results", 6), time_range=args.get("time_range"),
            search_type=args.get("search_type"), source=args.get("source"),
        )
        meta = {"tool": "web_search", "query": query, "search_type": args.get("search_type") or "web",
                "found": result.get("count", 0), "results": result.get("results", []),
                "provider": result.get("provider")}
    elif fn_name == "fetch_web_page":
        target_url = args.get("url", "")
        subpath = args.get("subpath")
        chunk_index = int(args.get("chunk_index", 0) or 0)
        result = fetch_web_page(url=target_url, subpath=subpath, chunk_index=chunk_index)
        meta = {
            "tool": "fetch_web_page",
            "url": result.get("url") or target_url,
            "title": result.get("title", ""),
            "subpath": subpath,
            "word_count": result.get("word_count", 0),
            "chunk_index": result.get("chunk_index", 0),
            "total_chunks": result.get("total_chunks", 1),
            "has_more": bool(result.get("has_more")),
        }
    else:
        result = {"error": f"herramienta desconocida: {fn_name}"}
        meta = {"tool": fn_name, "found": 0}
    return result, meta
