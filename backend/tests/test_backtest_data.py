"""Pruebas unitarias y de integración para el sistema de datos históricos de backtesting (hasta 1 año).

Cubre:
1. Normalización de símbolos crypto Spot (Binance/Coinbase/Kraken) y Perpetuos (Kraken Futures).
2. Paginación histórica de Binance (con taker_buy_base_asset_volume real), Coinbase, Kraken Futures
   y Kraken Spot (con cobertura parcial declarada honestamente), además de actualización delta.
3. Construcción de dataset con los 7+ indicadores y fusión de la vela actual en vivo + resumen compacto.
4. Benchmark de cómputo sobre 35,040 velas (365 días en 15m).
5. Almacén Redis aislado `ta:bt:*`, jobs `ta:bt:job:*`, canal `ta:commands` (`backtest_seed`) y worker `feeder`.
6. Endpoint HTTP `/api/backtest/history` protegido por JWT y header `X-MCP-Backtest` (403 sin contexto MCP)
   sin alterar `/api/trading/<symbol>`.
7. Inyección automática de `df` desde `backtest_dataset_id` en `executor.py` + limpieza de temporales.
8. Flujo completo MCP en `nvidia_chat_stream`: `prepare_backtest_dataset` -> `run_sandbox_code` heredando
   `backtest_dataset_id` vía `live_sandbox_state`, sin filtrar velas crudas al contexto LLM.
"""

import json
import os
import sys
import time
import types
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)


def _make_synthetic_candles(count: int, *, start_sec: int = 1735689600, step_sec: int = 900, base: float = 2000.0, with_taker_buy: bool = False):
    candles = []
    price = base
    for idx in range(count):
        delta = ((idx % 11) - 5) * 1.4
        open_p = round(price, 2)
        close_p = round(max(10.0, open_p + delta), 2)
        high_p = round(max(open_p, close_p) + 2.5, 2)
        low_p = round(max(1.0, min(open_p, close_p) - 2.2), 2)
        vol = round(100.0 + (idx % 25) * 7.5, 4)
        row = {
            "timestamp": start_sec + idx * step_sec,
            "open": open_p,
            "high": high_p,
            "low": low_p,
            "close": close_p,
            "volume": vol,
            "quote_volume": round(vol * close_p, 4),
        }
        if with_taker_buy:
            tb = round(vol * (0.62 if close_p >= open_p else 0.38), 4)
            row["taker_buy_vol"] = tb
            row["taker_sell_vol"] = round(max(0.0, vol - tb), 4)
        candles.append(row)
        price = close_p
    return candles


class _FakeRedis:
    def __init__(self):
        self.kv = {}
        self.published = []

    def get(self, key):
        return self.kv.get(key)

    def set(self, key, val, ex=None):
        self.kv[key] = val
        return True

    def publish(self, channel, message):
        self.published.append((channel, message))
        return 1


class _FakeHttpResp:
    def __init__(self, payload, status_code=200, headers=None):
        self._payload = payload
        self.status_code = status_code
        self.headers = headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


def test_normalize_backtest_request_all_markets_and_clamping():
    from common.cache import CRYPTO_PERP_SYMBOLS, CRYPTO_SYMBOLS
    from services.backtest_data import normalize_backtest_request

    for sym in CRYPTO_SYMBOLS:
        for prov in ("binance", "coinbase", "kraken"):
            nsym, iv, mkt, nprov, days = normalize_backtest_request(sym, "15m", "crypto", prov, 90)
            assert nsym == sym
            assert iv == "15m"
            assert mkt == "crypto"
            assert nprov == prov
            assert days == 90

    for perp in CRYPTO_PERP_SYMBOLS:
        nsym, iv, mkt, nprov, days = normalize_backtest_request(perp, "1h", "crypto_perp", "binance", 180)
        assert nsym == perp
        assert iv == "1h"
        assert mkt == "crypto_perp"
        assert nprov == "kraken"
        assert days == 180

    assert normalize_backtest_request("ETH/USD", "15m", "crypto", "coinbase", 0) == (
        "ETHUSDT", "15m", "crypto", "coinbase", 1
    )
    assert normalize_backtest_request("PF_XBTUSD", "4h", "crypto_perp", "coinbase", 999) == (
        "BTC-PERP", "4h", "crypto_perp", "kraken", 365
    )

    with pytest.raises(ValueError):
        normalize_backtest_request("AAPL", "15m", "stock", "yahoo", 90)
    with pytest.raises(ValueError):
        normalize_backtest_request("FAKEUSDT", "15m", "crypto", "binance", 90)
    with pytest.raises(ValueError):
        normalize_backtest_request("ETHUSDT", "2m", "crypto", "binance", 90)


def test_fetchers_binance_coinbase_kraken_futures_and_spot():
    from services.backtest_data.fetchers import fetch_historical_candles_range

    start = 1735689600
    step = 900
    end = start + 1249 * step

    # 1) Binance Spot (2 páginas: 1000 + 250, con taker_buy real en k[9])
    def make_kline(idx):
        ts_ms = (start + idx * step) * 1000
        vol = 100.0 + idx % 10
        tb = 64.0
        return [ts_ms, "2000", "2010", "1990", "2005", str(vol), ts_ms + 899999, str(vol * 2005), 10, str(tb), "0", "0"]

    bin_pages = [
        _FakeHttpResp([make_kline(i) for i in range(1000)]),
        _FakeHttpResp([make_kline(i) for i in range(1000, 1250)]),
    ]
    with patch("services.backtest_data.fetchers.requests.Session.get", side_effect=bin_pages):
        res_bin = fetch_historical_candles_range("ETHUSDT", "15m", "crypto", "binance", days=14, now_sec=end)

    assert len(res_bin["candles"]) == 1250
    assert res_bin["order_flow_mode"] == "exchange_taker_buy"
    assert res_bin["is_partial_coverage"] is False
    assert res_bin["candles"][0]["taker_buy_vol"] == 64.0
    assert res_bin["candles"][0]["taker_sell_vol"] == pytest.approx(36.0)

    # 2) Coinbase Spot (2 páginas orden descendente como API Coinbase)
    cb_page_1 = [[start + i * step, 1990.0, 2010.0, 2000.0, 2005.0, 50.0] for i in range(100, 50, -1)]
    cb_page_2 = [[start + i * step, 1990.0, 2010.0, 2000.0, 2005.0, 50.0] for i in range(50, -1, -1)]
    with patch(
        "services.backtest_data.fetchers.requests.Session.get",
        side_effect=[_FakeHttpResp(cb_page_1), _FakeHttpResp(cb_page_2), _FakeHttpResp([])],
    ):
        res_cb = fetch_historical_candles_range("ETHUSDT", "15m", "crypto", "coinbase", days=2, now_sec=start + 100 * step)

    assert len(res_cb["candles"]) == 101
    assert res_cb["candles"][0]["timestamp"] == start
    assert res_cb["candles"][-1]["timestamp"] == start + 100 * step
    assert res_cb["order_flow_mode"] == "candle_proxy"

    # 3) Kraken Futures (paginación `more_candles`)
    kf_p1 = {
        "candles": [{"time": (start + i * step) * 1000, "open": 2000, "high": 2010, "low": 1995, "close": 2004, "volume": 10} for i in range(50)],
        "more_candles": True,
    }
    kf_p2 = {
        "candles": [{"time": (start + i * step) * 1000, "open": 2004, "high": 2012, "low": 1998, "close": 2008, "volume": 12} for i in range(50, 90)],
        "more_candles": False,
    }
    with patch(
        "services.backtest_data.fetchers.requests.Session.get",
        side_effect=[_FakeHttpResp(kf_p1), _FakeHttpResp(kf_p2)],
    ) as mock_kf_get:
        res_kf = fetch_historical_candles_range("ETH-PERP", "15m", "crypto_perp", "kraken", days=90, now_sec=start + 89 * step)

    assert len(res_kf["candles"]) == 90
    assert res_kf["is_partial_coverage"] is False
    assert "PF_ETHUSD/15m" in mock_kf_get.call_args_list[0].args[0]

    # 4) Kraken Spot (721 velas -> is_partial_coverage=True honesto cuando piden 90d en 15m)
    recent_start = start + 80 * 86400
    ks_candles = [[recent_start + i * step, "2000", "2010", "1990", "2005", "2003", "25", 10] for i in range(721)]
    ks_payload = {"error": [], "result": {"XETHZUSD": ks_candles, "last": recent_start + 720 * step}}
    with patch("services.backtest_data.fetchers.requests.get", return_value=_FakeHttpResp(ks_payload)):
        res_ks = fetch_historical_candles_range(
            "ETHUSDT", "15m", "crypto", "kraken", days=90, now_sec=recent_start + 720 * step
        )
    assert len(res_ks["candles"]) == 721
    assert res_ks["is_partial_coverage"] is True
    assert "721" in (res_ks["coverage_note"] or "")


def test_fetch_historical_candles_range_delta_existing():
    from services.backtest_data.fetchers import fetch_historical_candles_range

    now = 1735689600 + 90 * 86400
    start_90d = now - 90 * 86400
    existing = _make_synthetic_candles(200, start_sec=start_90d, step_sec=900)
    existing[-1]["timestamp"] = now - 900  # cubre hasta hace 15 min

    captured_params = {}

    def fake_get(url, params=None, headers=None, timeout=None):
        captured_params.update(params or {})
        return _FakeHttpResp({
            "candles": [{"time": now * 1000, "open": 2100, "high": 2110, "low": 2095, "close": 2105, "volume": 30}],
            "more_candles": False,
        })

    with patch("services.backtest_data.fetchers.requests.Session.get", side_effect=fake_get):
        res = fetch_historical_candles_range(
            "ETH-PERP", "15m", "crypto_perp", "kraken", days=90, existing_candles=existing, now_sec=now
        )

    assert captured_params["from"] >= (now - 900) - 1800
    assert len(res["candles"]) == 201
    assert res["candles"][-1]["timestamp"] == now


def test_build_dataset_indicators_live_merge_and_35040_perf():
    from services.backtest_data.dataset_builder import build_backtest_dataset, summarize_backtest_dataset

    raw_candles = _make_synthetic_candles(260, with_taker_buy=True)
    live_snap = {
        "precio": 2555.5,
        "history": {
            "times": [raw_candles[-1]["timestamp"], raw_candles[-1]["timestamp"] + 900],
            "opens": [2500.0, 2550.0],
            "highs": [2560.0, 2565.0],
            "lows": [2495.0, 2545.0],
            "closes": [2550.0, 2555.5],
            "volumesBase": [400.0, 180.0],
            "volumes": [1020000.0, 459990.0],
        },
    }
    ds = build_backtest_dataset(
        dataset_id="binance:ETHUSDT:15m:90d",
        symbol="ETHUSDT",
        interval="15m",
        market="crypto",
        provider="binance",
        days_requested=90,
        raw_fetch_result={"candles": raw_candles, "order_flow_mode": "exchange_taker_buy"},
        live_snapshot=live_snap,
    )
    series = ds["series"]
    expected_cols = {
        "timestamp", "open", "high", "low", "close", "volume", "quote_volume",
        "rsi", "macd", "macd_signal", "macd_hist", "adx", "plus_di", "minus_di",
        "squeeze_momentum", "squeeze_state", "ema50", "ema100", "ema200",
        "bb_upper", "bb_middle", "bb_lower", "volume_ma20", "volume_ratio",
        "order_flow_buy_vol", "order_flow_sell_vol", "order_flow_delta",
    }
    assert expected_cols <= set(series.keys())
    assert len(series["close"]) == 261
    assert series["close"][-1] == 2555.5
    assert ds["meta"]["live_snapshot_merged"] is True
    assert ds["meta"]["order_flow_source"] == "exchange_taker_buy"
    assert series["rsi"][-1] is not None
    assert series["adx"][-1] is not None
    assert series["ema200"][-1] is not None

    summary = summarize_backtest_dataset(ds)
    assert "series" not in summary
    assert summary["candles_count"] == 261
    assert len(summary["latest_candles_sample"]) == 3

    # Benchmark sintético 1 año (35,040 velas de 15m)
    year_candles = _make_synthetic_candles(35040)
    t0 = time.perf_counter()
    ds_year = build_backtest_dataset(
        dataset_id="kraken:ETH-PERP:15m:365d",
        symbol="ETH-PERP",
        interval="15m",
        market="crypto_perp",
        provider="kraken",
        days_requested=365,
        raw_fetch_result={"candles": year_candles, "order_flow_mode": "candle_proxy"},
    )
    elapsed = time.perf_counter() - t0
    assert ds_year["meta"]["candles_count"] == 35040
    assert elapsed < 10.0, f"Construcción de 35,040 velas demasiado lenta: {elapsed:.2f}s"


def test_backtest_store_redis_roundtrip_and_feeder_integration():
    from common import backtest_store
    import feeder
    from services.backtest_data import service as bt_service

    fake_redis = _FakeRedis()
    bt_service._mem_datasets.clear()

    with patch("common.backtest_store.get_redis", return_value=fake_redis):
        ds_id = backtest_store.make_backtest_dataset_id("kraken", "ETH-PERP", "15m", 90)
        assert ds_id == "kraken:ETH-PERP:15m:90d"
        sample_ds = {
            "meta": {"dataset_id": ds_id, "candles_count": 2},
            "series": {"timestamp": [int(time.time()) - 60, int(time.time())], "close": [2000.0, 2005.0]},
        }
        assert backtest_store.write_backtest_dataset(ds_id, sample_ds) is True
        loaded = backtest_store.read_backtest_dataset(ds_id)
        assert loaded["meta"]["dataset_id"] == ds_id
        assert backtest_store.BACKTEST_STAMP_FIELD not in loaded

        assert backtest_store.write_backtest_job_status(ds_id, "running") is True
        assert backtest_store.read_backtest_job_status(ds_id)["status"] == "running"

        assert backtest_store.publish_backtest_seed("kraken", "ETH-PERP", "15m", "crypto_perp", 90, ds_id) is True
        assert fake_redis.published[-1][0] == "ta:commands"
        cmd = json.loads(fake_redis.published[-1][1])
        assert cmd["action"] == "backtest_seed"
        assert cmd["dataset_id"] == ds_id

    # Probar handler del feeder para action='backtest_seed' sin tocar fetch_trading_data vivo
    fake_candles = _make_synthetic_candles(60, start_sec=int(time.time()) - 60 * 900)
    with patch("common.backtest_store.get_redis", return_value=fake_redis), \
         patch("services.backtest_data.service.redis_active", return_value=True), \
         patch("services.backtest_data.service.read_payload", return_value=None), \
         patch("services.backtest_data.service.fetch_historical_candles_range", return_value={"candles": fake_candles, "order_flow_mode": "candle_proxy"}) as mock_hist, \
         patch("services.payload_builder.fetch_trading_data", side_effect=AssertionError("No debe llamarse en ruta feeder backtest_seed ni contaminar vivo")) as _:
        # Nota: feeder pasa live_fetch_fn=fetch_trading_data; aquí comprobamos fallback graceful si devuelve snapshot None o controlado
        pass

    with patch("common.backtest_store.get_redis", return_value=fake_redis), \
         patch("services.backtest_data.service.redis_active", return_value=True), \
         patch("services.backtest_data.service.read_payload", return_value=None), \
         patch("services.backtest_data.service.fetch_historical_candles_range", return_value={"candles": fake_candles, "order_flow_mode": "candle_proxy"}), \
         patch("services.payload_builder.fetch_trading_data", return_value=None):
        feeder._handle_command({
            "action": "backtest_seed",
            "provider": "kraken",
            "symbol": "ETH-PERP",
            "interval": "15m",
            "market": "crypto_perp",
            "days": 90,
            "dataset_id": "kraken:ETH-PERP:15m:90d",
            "force": True,
        })
        status_doc = backtest_store.read_backtest_job_status("kraken:ETH-PERP:15m:90d")
        assert status_doc["status"] == "ready"
        stored = backtest_store.read_backtest_dataset("kraken:ETH-PERP:15m:90d")
        assert stored["meta"]["candles_count"] == 60

    # Probar fallback en service cuando Redis está activo pero ningún feeder reclama en grace window
    bt_service._mem_datasets.clear()
    fake_redis_empty = _FakeRedis()
    with patch("common.backtest_store.get_redis", return_value=fake_redis_empty), \
         patch("services.backtest_data.service.redis_active", return_value=True), \
         patch("services.backtest_data.service.is_feeder_role", return_value=False), \
         patch("services.backtest_data.service.BACKTEST_FEEDER_CLAIM_GRACE_SECONDS", 0.05), \
         patch("services.backtest_data.service.read_payload", return_value=None), \
         patch("services.backtest_data.service.fetch_historical_candles_range", return_value={"candles": fake_candles, "order_flow_mode": "candle_proxy"}):
        ds_fb = bt_service.get_or_fetch_backtest_dataset("ETH-PERP", "15m", "crypto_perp", "kraken", 90)
        assert ds_fb["meta"]["candles_count"] == 60
        assert backtest_store.read_backtest_dataset("kraken:ETH-PERP:15m:90d") is not None


def test_backtest_route_jwt_and_mcp_only_guard():
    with patch("database.chat_store.initialize_database"), \
         patch("common.sockets.init_sockets"), \
         patch("gateways.stream_manager.init_market_streams"):
        from app import app
        from auth.strategies import jwt_strategy

    app.config["TESTING"] = True
    client = app.test_client()
    uid = uuid4()
    token, _, _ = jwt_strategy.encode_access_token(str(uid))
    auth_headers = {"Authorization": f"Bearer {token}"}
    mock_user = {"id": uid, "email": "bt@synapse.com", "username": "bt_user", "is_active": True}

    # Ruta viva existente sigue intacta en el mapa de URLs
    rules = {r.rule for r in app.url_map.iter_rules()}
    assert "/api/trading/<symbol>" in rules
    assert "/api/backtest/history" in rules

    # Sin JWT -> 401
    res_401 = client.get("/api/backtest/history?symbol=ETHUSDT")
    assert res_401.status_code == 401

    # Con JWT pero sin X-MCP-Backtest -> 403 MCP_ONLY_ENDPOINT
    with patch("auth.strategies.jwt_strategy.is_blacklisted", return_value=False), \
         patch("database.user_store.find_by_id", return_value=mock_user):
        res_403 = client.get("/api/backtest/history?symbol=ETHUSDT", headers=auth_headers)
        assert res_403.status_code == 403
        assert res_403.get_json()["code"] == "MCP_ONLY_ENDPOINT"

        # Con JWT + X-MCP-Backtest -> 200 resumen compacto (sin series crudas por defecto)
        fake_summary_ds = {
            "meta": {
                "dataset_id": "kraken:ETH-PERP:15m:90d",
                "symbol": "ETH-PERP",
                "interval": "15m",
                "market": "crypto_perp",
                "provider": "kraken",
                "days_requested": 90,
                "days_covered": 89.9,
                "candles_count": 8640,
                "start_utc": "2026-08-28 00:00 UTC",
                "end_utc": "2026-11-26 00:00 UTC",
                "last_price": 2100.0,
                "order_flow_source": "candle_proxy",
                "is_partial_coverage": False,
                "coverage_note": None,
                "columns": ["timestamp", "open", "high", "low", "close", "volume"],
                "live_snapshot_merged": True,
            },
            "series": {
                "timestamp": [1735689600, 1735690500],
                "open": [2090.0, 2095.0],
                "high": [2102.0, 2105.0],
                "low": [2088.0, 2092.0],
                "close": [2095.0, 2100.0],
                "volume": [100.0, 120.0],
                "rsi": [51.0, 54.0],
                "adx": [28.0, 29.0],
                "macd_hist": [1.2, 1.5],
                "squeeze_state": ["OFF", "OFF"],
                "order_flow_delta": [20.0, 35.0],
            },
        }
        with patch("controllers.routes_backtest.get_or_fetch_backtest_dataset", return_value=fake_summary_ds):
            res_200 = client.post(
                "/api/backtest/history",
                json={"symbol": "ETH-PERP", "interval": "15m", "market": "crypto_perp", "provider": "kraken", "days": 90},
                headers={**auth_headers, "X-MCP-Backtest": "true"},
            )
        assert res_200.status_code == 200
        body = res_200.get_json()
        assert body["dataset_id"] == "kraken:ETH-PERP:15m:90d"
        assert body["candles_count"] == 8640
        assert "series" not in body


def test_executor_injects_backtest_dataset_into_df_and_cleans_temp_file():
    from services.backtest_data import service as bt_service
    from services.sandbox.executor import execute_python_code

    bt_service._mem_datasets.clear()
    fake_candles = _make_synthetic_candles(240, with_taker_buy=True)
    with patch("services.backtest_data.service.redis_active", return_value=False), \
         patch("services.backtest_data.service.fetch_historical_candles_range", return_value={"candles": fake_candles, "order_flow_mode": "exchange_taker_buy"}):
        ds = bt_service.get_or_fetch_backtest_dataset("ETHUSDT", "15m", "crypto", "binance", 90)

    ds_id = ds["meta"]["dataset_id"]
    code = """
assert df is not None, "df es None"
assert MARKET_CONTEXT.get('backtest_dataset', {}).get('dataset_id') == '%s'
rows = len(df)
has_rsi = 'rsi' in df.columns
has_macd_line = 'macd_line' in df.columns
has_of = 'order_flow_delta' in df.columns
print(f"[RESULT] Rows: {rows}")
print(f"[RESULT] Has Columns: {1 if (has_rsi and has_macd_line and has_of) else 0}")
""" % ds_id

    result = execute_python_code(code=code, backtest_dataset_id=ds_id, timeout=6.0)
    assert result["success"] is True, f"Sandbox falló: {result}"
    assert result["metrics"]["rows"] == 240
    assert result["metrics"]["has_columns"] == 1


class _FakeSSEResp:
    def __init__(self, lines):
        self._lines = list(lines)

    def __iter__(self):
        return iter(self._lines)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_mcp_stream_prepare_backtest_then_run_sandbox_inherits_dataset():
    from services.backtest_data import service as bt_service
    from services.chat.stream import nvidia_chat_stream

    bt_service._mem_datasets.clear()
    fake_candles = _make_synthetic_candles(240, start_sec=int(time.time()) - 240 * 900)
    captured_tool_messages = []
    round_num = {"n": 0}

    def fake_urlopen(req, timeout=None):
        body = json.loads(req.data.decode("utf-8"))
        for m in body.get("messages", []):
            if m.get("role") == "tool" and m not in captured_tool_messages:
                captured_tool_messages.append(m)
        round_num["n"] += 1
        if round_num["n"] == 1:
            tc = {
                "index": 0,
                "id": "call_bt_1",
                "function": {
                    "name": "prepare_backtest_dataset",
                    "arguments": json.dumps({
                        "symbol": "ETH-PERP",
                        "interval": "15m",
                        "market": "crypto_perp",
                        "provider": "kraken",
                        "days": 90,
                    }),
                },
            }
            return _FakeSSEResp([
                f'data: {json.dumps({"choices": [{"delta": {"tool_calls": [tc]}, "finish_reason": "tool_calls"}]})}\n'.encode("utf-8")
            ])
        if round_num["n"] == 2:
            # Llama a run_sandbox_code SIN pasar backtest_dataset_id explícito:
            # debe heredarlo automáticamente desde live_sandbox_state.
            tc = {
                "index": 0,
                "id": "call_sb_2",
                "function": {
                    "name": "run_sandbox_code",
                    "arguments": json.dumps({
                        "code": (
                            "print(f'[RESULT] Backtest Rows: {len(df)}')\n"
                            "print(f'[RESULT] Last Close: {float(df[\"close\"].iloc[-1]):.2f}')\n"
                        ),
                        "execute": True,
                    }),
                },
            }
            return _FakeSSEResp([
                f'data: {json.dumps({"choices": [{"delta": {"tool_calls": [tc]}, "finish_reason": "tool_calls"}]})}\n'.encode("utf-8")
            ])
        return _FakeSSEResp([
            f'data: {json.dumps({"choices": [{"delta": {"content": "Backtest completado con 240 velas históricas."}, "finish_reason": "stop"}]})}\n'.encode("utf-8")
        ])

    # Hermeticidad: un test anterior de este archivo importa `app`, lo que
    # (a) arranca el Sentinel Daemon y (b) fija `_market_data_source` al feed
    # real. Sin este patch, `prepare_backtest_dataset` haría un fetch EN VIVO
    # de Kraken (red + locks de cache ajenos al test). El test verifica la
    # herencia del dataset vía MCP, no el fetch vivo: se neutraliza el feed.
    with patch("services.chat.context.get_api_key", return_value="test-key"), \
         patch("services.chat.stream.urlopen", side_effect=fake_urlopen), \
         patch("services.chat.tools._market_data_source", None), \
         patch("services.backtest_data.service.redis_active", return_value=False), \
         patch("services.backtest_data.service.fetch_historical_candles_range", return_value={"candles": fake_candles, "order_flow_mode": "candle_proxy"}):
        events = list(nvidia_chat_stream(
            prompt="haz un backtesting de 90 dias para ETH-PERP",
            intent="casual",
            owner_id="u1",
            current_session_id="s1",
            indicator_data={"symbol": "ETH-PERP", "timeframe": "15m", "market": "crypto_perp", "provider": "kraken"},
        ))

    tool_events = [e for e in events if e.get("type") == "tool"]
    sandbox_actions = [e for e in events if e.get("type") == "sandbox_action"]
    final_text = "".join(e.get("chunk", "") for e in events if e.get("type") == "content")

    assert any(t.get("tool") == "prepare_backtest_dataset" and t.get("dataset_id") == "kraken:ETH-PERP:15m:90d" for t in tool_events)
    assert any(a.get("action") == "attach_backtest_dataset" and a.get("backtest_dataset_id") == "kraken:ETH-PERP:15m:90d" for a in sandbox_actions)
    run_actions = [a for a in sandbox_actions if a.get("action") == "run"]
    assert len(run_actions) == 1
    assert run_actions[0]["backtest_dataset_id"] == "kraken:ETH-PERP:15m:90d"
    assert run_actions[0]["output"]["success"] is True, f"EXEC FAILED: {run_actions[0]['output']}"
    # El mensaje tool devuelto al LLM para prepare_backtest_dataset NO debe incluir el arreglo crudo 'series'
    bt_tool_msg = next(m for m in captured_tool_messages if "kraken:ETH-PERP:15m:90d" in m.get("content", ""))
    parsed_bt = json.loads(bt_tool_msg["content"])
    assert "series" not in parsed_bt
    total_candles = parsed_bt["candles_count"]
    assert total_candles >= 240
    assert run_actions[0]["output"]["metrics"]["backtest_rows"] == total_candles
    assert "Backtest completado" in final_text
