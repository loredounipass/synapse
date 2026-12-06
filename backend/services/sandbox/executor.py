"""Motor de Ejecución Segura de Código Cuantitativo en Sandbox.

Ejecuta scripts de Python (backtesting, simuladores Monte Carlo, cálculo de Kelly)
en un subproceso aislado con control estricto de timeout, captura de stdout/stderr,
medición de latencia e inyección transparente del dataset OHLCV del activo analizado.
"""

import ast
import json
import logging
import math
import os
import pickle
import re
import subprocess
import sys
import tempfile
import textwrap
import time
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 10.0
MAX_TIMEOUT_SECONDS = 20.0
MAX_OUTPUT_CHARS = 16000
MAX_CHART_POINTS = 1200
MAX_CHART_TRADES = 400


_CHART_COMPACTION_HELPER = r'''
def _chart_sample_indices(length, limit):
    if length <= limit:
        return list(range(length))
    if limit <= 1:
        return [length - 1]
    return sorted({round(i * (length - 1) / (limit - 1)) for i in range(limit)})


def compact_chart_payload(payload, max_points=1200, max_trades=400):
    """Compacta series largas antes de serializarlas sin inventar datos."""
    if not isinstance(payload, dict):
        return payload
    max_points = max(2, int(max_points))
    max_trades = max(1, int(max_trades))
    compact = dict(payload)
    series_names = ("timestamps", "equity", "benchmark", "drawdown")
    series_lengths = {
        name: len(payload[name])
        for name in series_names
        if isinstance(payload.get(name), list)
    }
    series_count = max(series_lengths.values(), default=0)
    if series_count:
        indices = _chart_sample_indices(series_count, max_points)
        for name in series_names:
            values = payload.get(name)
            if isinstance(values, list) and len(values) == series_count:
                compact[name] = [values[i] for i in indices]

    candles = payload.get("candles")
    candle_times = candles.get("timestamp") if isinstance(candles, dict) else None
    if not isinstance(candle_times, list):
        candle_times = candles.get("times") if isinstance(candles, dict) else None
    if isinstance(candles, dict):
        compact_candles = dict(candles)
        close_values = candles.get("close")
        candle_count = len(close_values) if isinstance(close_values, list) else 0
        if candle_count:
            candle_indices = _chart_sample_indices(candle_count, max_points)
            for name, values in candles.items():
                if isinstance(values, list) and len(values) == candle_count:
                    compact_candles[name] = [values[i] for i in candle_indices]
        compact["candles"] = compact_candles

    trades = payload.get("trades")
    if isinstance(trades, list) and trades:
        timestamps = payload.get("timestamps")
        if not isinstance(timestamps, list):
            timestamps = []
        if not isinstance(candle_times, list):
            candle_times = []
        trade_indices = _chart_sample_indices(len(trades), max_trades)
        compact_trades = []
        for trade_index in trade_indices:
            trade = trades[trade_index]
            if not isinstance(trade, dict):
                compact_trades.append(trade)
                continue
            normalized = dict(trade)
            for index_field, timestamp_field in (
                ("entry_index", "entry_timestamp"),
                ("exit_index", "exit_timestamp"),
            ):
                if normalized.get(timestamp_field) is not None:
                    continue
                idx = normalized.get(index_field)
                if not isinstance(idx, int) or isinstance(idx, bool) or idx < 0:
                    continue
                if idx < len(candle_times):
                    normalized[timestamp_field] = candle_times[idx]
                elif idx < len(timestamps):
                    normalized[timestamp_field] = timestamps[idx]
                elif not candle_times and not timestamps:
                    normalized[timestamp_field] = idx
            compact_trades.append(normalized)
        compact["trades"] = compact_trades
    return compact
'''


def _code_needs_dataframe(code: str) -> bool:
    """Evita importar pandas en scripts que nunca usan el DataFrame inyectado."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return True
    return any(isinstance(node, ast.Name) and node.id == "df" for node in ast.walk(tree))


def _finite_float(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _numeric_series(values: Any, expected_len: Optional[int] = None) -> list:
    if not isinstance(values, list):
        return []
    if expected_len is not None and len(values) != expected_len:
        return []
    return [_finite_float(value) for value in values]


def _sample_indices(length: int, limit: int = MAX_CHART_POINTS) -> list:
    if length <= limit:
        return list(range(length))
    # Muestreo determinista conservando siempre el primer y último punto.
    return sorted({round(i * (length - 1) / (limit - 1)) for i in range(limit)})


def _normalize_backtest_charts(payload: Any) -> Optional[Dict[str, Any]]:
    """Valida y compacta las series reales sin convertir todo el historial."""
    if not isinstance(payload, dict):
        return None

    raw_candles = payload.get("candles") if isinstance(payload.get("candles"), dict) else {}
    raw_close = raw_candles.get("close") or raw_candles.get("closes") or []
    raw_timestamps = payload.get("timestamps") if isinstance(payload.get("timestamps"), list) else []
    raw_equity = payload.get("equity") if isinstance(payload.get("equity"), list) else []
    raw_benchmark = payload.get("benchmark") if isinstance(payload.get("benchmark"), list) else []
    raw_drawdown = payload.get("drawdown") if isinstance(payload.get("drawdown"), list) else []
    n = max(len(raw_timestamps), len(raw_equity), len(raw_benchmark), len(raw_drawdown))
    if not raw_equity and not raw_close:
        return None
    if n == 0:
        n = len(raw_close)

    indices = _sample_indices(n)
    sampled_indices = set(indices)
    timestamps = [raw_timestamps[i] for i in indices] if len(raw_timestamps) == n else indices
    equity = [_finite_float(raw_equity[i]) for i in indices] if len(raw_equity) == n else []
    benchmark = [_finite_float(raw_benchmark[i]) for i in indices] if len(raw_benchmark) == n else []

    drawdown = []
    if len(raw_drawdown) == n:
        drawdown = [_finite_float(raw_drawdown[i]) for i in indices]
    elif len(raw_equity) == n:
        running_peak = None
        sampled_drawdown = {}
        for i, raw_value in enumerate(raw_equity):
            value = _finite_float(raw_value)
            if value is None:
                if i in sampled_indices:
                    sampled_drawdown[i] = None
                continue
            running_peak = value if running_peak is None else max(running_peak, value)
            if i in sampled_indices:
                sampled_drawdown[i] = ((value / running_peak) - 1.0) * 100.0 if running_peak else 0.0
        drawdown = [sampled_drawdown[i] for i in indices]

    candles: Dict[str, Any] = {}
    candle_count = len(raw_close) if isinstance(raw_close, list) else 0
    raw_candle_times = raw_candles.get("timestamp") or raw_candles.get("times") or []
    candle_times_valid = isinstance(raw_candle_times, list) and len(raw_candle_times) == candle_count
    if candle_count:
        def candle_value(*names):
            for name in names:
                values = raw_candles.get(name)
                if isinstance(values, list) and len(values) == candle_count:
                    return values
            return None

        candle_indices = _sample_indices(candle_count)
        closes = [_finite_float(raw_close[i]) for i in candle_indices]

        def sampled_candle_column(*names, default_to_close=False, default_value=None):
            values = candle_value(*names)
            result = []
            for position, i in enumerate(candle_indices):
                value = _finite_float(values[i]) if values is not None else None
                if value is None:
                    value = closes[position] if default_to_close else default_value
                result.append(value)
            return result

        if candle_times_valid:
            candle_times = [raw_candle_times[i] for i in candle_indices]
        elif len(raw_timestamps) == candle_count:
            candle_times = [raw_timestamps[i] for i in candle_indices]
        else:
            candle_times = candle_indices
        candles = {
            "timestamp": candle_times,
            "open": sampled_candle_column("open", "opens", default_to_close=True),
            "high": sampled_candle_column("high", "highs", default_to_close=True),
            "low": sampled_candle_column("low", "lows", default_to_close=True),
            "close": closes,
            "volume": sampled_candle_column("volume", "volumes", default_value=0.0),
        }
        for key in ("ema50", "ema100", "ema200"):
            values = raw_candles.get(key)
            if isinstance(values, list) and len(values) == candle_count:
                candles[key] = [_finite_float(values[i]) for i in candle_indices]

    def source_timestamp(idx: int):
        if candle_times_valid and idx < candle_count:
            return raw_candle_times[idx]
        if idx < n:
            return raw_timestamps[idx] if len(raw_timestamps) == n else idx
        return None

    trades = []
    raw_trades = payload.get("trades") if isinstance(payload.get("trades"), list) else []
    for trade_index in _sample_indices(len(raw_trades), MAX_CHART_TRADES):
        trade = raw_trades[trade_index]
        if not isinstance(trade, dict):
            continue
        normalized = {}
        for field in ("entry_price", "exit_price", "return_pct"):
            value = _finite_float(trade.get(field))
            if value is not None:
                normalized[field] = value
        for field in ("entry_index", "exit_index"):
            value = trade.get(field)
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                normalized[field] = value
        for field in ("entry_timestamp", "exit_timestamp"):
            if trade.get(field) is not None:
                normalized[field] = trade[field]
        for index_field, timestamp_field in (("entry_index", "entry_timestamp"), ("exit_index", "exit_timestamp")):
            idx = normalized.get(index_field)
            if idx is None or timestamp_field in normalized:
                continue
            timestamp = source_timestamp(idx)
            if timestamp is not None:
                normalized[timestamp_field] = timestamp
        if trade.get("direction") is not None:
            normalized["direction"] = str(trade["direction"]).upper()[:12]
        if normalized:
            trades.append(normalized)

    result = {
        "timestamps": timestamps,
        "equity": equity,
        "benchmark": benchmark,
        "drawdown": drawdown,
        "trades": trades,
        "candles": candles,
    }
    initial_capital = _finite_float(payload.get("initial_capital"))
    if initial_capital is not None:
        result["initial_capital"] = initial_capital
    if payload.get("currency"):
        result["currency"] = str(payload["currency"])[:12]
    return result


def _parse_charts_from_output(stdout: str) -> Optional[Dict[str, Any]]:
    """Extrae el último payload `[CHART] {json}` válido sin alterar las métricas."""
    charts = None
    for line in stdout.splitlines():
        clean = line.strip()
        if not clean.startswith("[CHART]"):
            continue
        try:
            payload = json.loads(clean[len("[CHART]"):].strip())
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        normalized = _normalize_backtest_charts(payload)
        if normalized is not None:
            charts = normalized
    return charts


def _without_chart_lines(stdout: str) -> str:
    return "\n".join(line for line in stdout.splitlines() if not line.strip().startswith("[CHART]"))


def _parse_metrics_from_output(stdout: str) -> Dict[str, Any]:
    """Extrae métricas clave reportadas en stdout mediante prefijo [RESULT]."""
    metrics: Dict[str, Any] = {}
    for line in stdout.splitlines():
        line_clean = line.strip()
        if line_clean.startswith("[RESULT]"):
            content = line_clean[len("[RESULT]"):].strip()
            if ":" in content:
                key, val = content.split(":", 1)
                k = key.strip().lower().replace(" ", "_").replace("(", "").replace(")", "").replace("%", "pct")
                v = val.strip()
                # Intentar parsear numérico limpio (soporta '$1,250.50', '+12.4%', '1.85x', '68.5% (12/18)')
                v_clean = v.replace(",", "").replace("$", "")
                m = re.match(r"^([+-]?\d+(?:\.\d+)?)\s*(?:%|x|ms|bps)?(?:\s*\(.*\))?$", v_clean, re.IGNORECASE)
                if m:
                    num_str = m.group(1)
                    metrics[k] = float(num_str) if "." in num_str else int(num_str)
                else:
                    metrics[k] = v
    return metrics


def execute_python_code(
    code: str,
    context_data: Optional[Dict[str, Any]] = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    backtest_dataset: Optional[Dict[str, Any]] = None,
    backtest_dataset_id: Optional[str] = None,
    setup_parameters: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Ejecuta código Python en un subproceso aislado e inyecta el contexto de mercado.

    Retorna un diccionario con:
    - success: bool
    - stdout: str
    - stderr: str
    - execution_time_ms: float
    - metrics: dict
    - charts: Optional[dict] con equity, drawdown, velas y trades
    - error: Optional[str]
    - timeout: bool
    """
    if not code or not isinstance(code, str) or not code.strip():
        return {
            "success": False,
            "stdout": "",
            "stderr": "Código vacío.",
            "execution_time_ms": 0.0,
            "metrics": {},
            "charts": None,
            "error": "Código no suministrado.",
            "timeout": False,
        }

    request_started_at = time.perf_counter()
    resolved_bt = backtest_dataset if isinstance(backtest_dataset, dict) else None
    if resolved_bt is None and backtest_dataset_id:
        try:
            from services.backtest_data import get_backtest_dataset_by_id
            resolved_bt = get_backtest_dataset_by_id(backtest_dataset_id)
        except Exception as bt_err:
            logger.warning(f"[Sandbox] No se pudo cargar dataset de backtest '{backtest_dataset_id}': {bt_err}")

    # Preparar datos del DataFrame para inyección (OHLCV + TODOS los indicadores alineados)
    history_data = {}
    market_meta = {}
    context_path = None
    if context_data and isinstance(context_data, dict):
        for k in (
            "symbol", "timeframe", "interval", "market", "provider",
            "precio", "rsi", "stochK", "stochD", "rsiStoch", "rsiStochD",
            "macdValue", "macdSignal", "macdHistogram",
            "bbUpper", "bbMiddle", "bbLower",
            "squeezeState", "squeezeMomentum",
            "adx", "plusDi", "minusDi", "cci", "mfi",
            "buyerPercent", "bidVolume", "askVolume",
            "s1", "s2", "s3", "r1", "r2", "r3", "pivot",
            "ema50", "ema100", "ema200",
            "buySignals", "sellSignals", "neutralSignals",
        ):
            if context_data.get(k) is not None:
                market_meta[k] = context_data.get(k)

        hist = context_data.get("history") or {}
        if isinstance(hist, dict) and not (resolved_bt and isinstance(resolved_bt.get("series"), dict)):
            closes = hist.get("closes") or hist.get("prices") or []
            n_closes = len(closes) if isinstance(closes, list) else 0
            if n_closes > 0:
                candidate_cols = {
                    "close": closes,
                    "open": hist.get("opens") or [],
                    "high": hist.get("highs") or [],
                    "low": hist.get("lows") or [],
                    "volume": hist.get("volumes") or [],
                    "timestamp": hist.get("times") or [],
                    "rsi": hist.get("rsi") or [],
                    "macd": hist.get("macd_hist") or hist.get("macdHistogram") or [],
                    "macd_line": hist.get("macd") or [],
                    "macd_signal": hist.get("macd_signal") or [],
                    "bb_upper": hist.get("bb_upper") or [],
                    "bb_middle": hist.get("bb_middle") or [],
                    "bb_lower": hist.get("bb_lower") or [],
                    "ema50": hist.get("ema50") or [],
                    "ema100": hist.get("ema100") or [],
                    "ema200": hist.get("ema200") or [],
                    "stoch_k": hist.get("stochK") or [],
                    "stoch_d": hist.get("stochD") or [],
                    "rsi_stoch": hist.get("rsiStoch") or [],
                    "cci": hist.get("cci") or [],
                    "mfi": hist.get("mfi") or [],
                    "adx": hist.get("adx") or [],
                    "plus_di": hist.get("plusDi") or [],
                    "minus_di": hist.get("minusDi") or [],
                    "squeeze_momentum": hist.get("squeezeMomentum") or [],
                    "squeeze_state": hist.get("squeezeState") or [],
                }
                history_data["close"] = closes
                for col_name, col_vals in candidate_cols.items():
                    if col_name == "close":
                        continue
                    if isinstance(col_vals, list) and len(col_vals) == n_closes:
                        history_data[col_name] = col_vals

    if resolved_bt and isinstance(resolved_bt.get("series"), dict) and resolved_bt["series"].get("close"):
        bt_series = dict(resolved_bt["series"])
        if "macd" in bt_series and "macd_line" not in bt_series:
            bt_series["macd_line"] = bt_series["macd"]
        if "stoch_k" in bt_series and "stochK" not in bt_series:
            bt_series["stochK"] = bt_series["stoch_k"]
        if "stoch_d" in bt_series and "stochD" not in bt_series:
            bt_series["stochD"] = bt_series["stoch_d"]
        if "rsi_stoch" in bt_series and "rsiStoch" not in bt_series:
            bt_series["rsiStoch"] = bt_series["rsi_stoch"]
        if "rsi_stoch_d" in bt_series and "rsiStochD" not in bt_series:
            bt_series["rsiStochD"] = bt_series["rsi_stoch_d"]
        bt_meta = dict(resolved_bt.get("meta") or {})
        market_meta["backtest_dataset"] = bt_meta
        for key in ("symbol", "interval", "market", "provider"):
            if bt_meta.get(key) and key not in market_meta:
                market_meta[key] = bt_meta[key]
        if bt_meta.get("interval") and "timeframe" not in market_meta:
            market_meta["timeframe"] = bt_meta["interval"]
        if bt_meta.get("last_price") and "precio" not in market_meta:
            market_meta["precio"] = bt_meta["last_price"]
        history_data = bt_series

    # Clamp de timeout seguro
    try:
        timeout = min(MAX_TIMEOUT_SECONDS, max(1.0, float(timeout)))
    except (TypeError, ValueError):
        timeout = DEFAULT_TIMEOUT_SECONDS

    clean_code = textwrap.dedent(code).strip()
    needs_dataframe = _code_needs_dataframe(clean_code)
    context_payload = {
        "history": history_data,
        "market": market_meta,
        "setup_parameters": setup_parameters if isinstance(setup_parameters, dict) else {},
    }
    with tempfile.NamedTemporaryFile("wb", suffix=".pkl", delete=False) as context_file:
        context_path = context_file.name
        pickle.dump(context_payload, context_file, protocol=pickle.HIGHEST_PROTOCOL)

    # El wrapper mantiene pequeños los imports: pandas solo se carga si el script usa df.
    wrapper_header = """
import json
import pickle

%s
with open(%r, "rb") as _context_file:
    _context = pickle.load(_context_file)
_hist = _context["history"]
MARKET_CONTEXT = _context["market"]
SETUP_PARAMETERS = _context.get("setup_parameters") or {}
if not _hist.get("close"):
    _closes = [round(100.0 + i * 0.15 + ((i %% 5) - 2) * 0.4, 4) for i in range(50)]
    _hist = {
        "open": [round(c - 0.25, 4) for c in _closes],
        "high": [round(c + 0.6, 4) for c in _closes],
        "low": [round(c - 0.6, 4) for c in _closes],
        "close": _closes,
        "volume": [1000.0 + (i %% 7) * 150.0 for i in range(50)],
        "timestamp": [1732400000 + i * 900 for i in range(50)],
    }

df = None
if %r:
    try:
        import pandas as pd
        df = pd.DataFrame(_hist)
    except ImportError:
        class _IlocIndexer:
            def __init__(self, parent):
                self._p = parent
            def __getitem__(self, idx):
                if isinstance(idx, int):
                    return {k: self._p[k][idx] for k in getattr(self._p, "columns", [])}
                return self._p
        class _Series(list):
            def mean(self):
                valid = [x for x in self if x is not None]
                return sum(valid) / len(valid) if valid else 0.0
            @property
            def values(self):
                return self
            @property
            def iloc(self):
                return self
        class _SimpleDataFrame(dict):
            def __init__(self, data):
                self._len = 0
                super().__init__(data or {})
                vals = list(self.values())
                self._len = len(vals[0]) if vals else 0
                self.empty = (self._len == 0)
                self.columns = list(self.keys())
            def __len__(self):
                return getattr(self, "_len", 0)
            def __getitem__(self, key):
                return _Series(super().get(key, []))
            @property
            def iloc(self):
                return _IlocIndexer(self)
        df = _SimpleDataFrame(_hist)
    except Exception:
        df = None

# Código del usuario
""" % (_CHART_COMPACTION_HELPER, context_path, needs_dataframe)
    full_script = wrapper_header + "\n" + clean_code

    # Guardar en archivo temporal para ejecución en subproceso limpio
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as f:
        temp_path = f.name
        f.write(full_script)

    sub_env = os.environ.copy()
    sub_env["PYTHONIOENCODING"] = "utf-8"
    sub_env["PYTHONUTF8"] = "1"
    sub_env["PYTHONUNBUFFERED"] = "1"
    sub_env["MPLBACKEND"] = "Agg"
    sub_env.pop("PYTHONDONTWRITEBYTECODE", None)
    preparation_ms = round((time.perf_counter() - request_started_at) * 1000.0, 2)

    start_time = time.perf_counter()
    proc = None
    try:
        proc = subprocess.Popen(
            [sys.executable, temp_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=sub_env,
        )
        stdout, stderr = proc.communicate(timeout=timeout)
        execution_finished_at = time.perf_counter()
        duration_ms = round((execution_finished_at - start_time) * 1000.0, 2)
        success = (proc.returncode == 0)

        # Extraer las series antes de truncar stdout: una curva larga no debe impedir
        # que las métricas y los gráficos lleguen completos a la UI.
        charts = _parse_charts_from_output(stdout)
        stdout = _without_chart_lines(stdout)

        # Truncar salida si fuera excesivamente extensa
        if len(stdout) > MAX_OUTPUT_CHARS:
            stdout = stdout[:MAX_OUTPUT_CHARS] + "\n... [Salida truncada]"
        if len(stderr) > MAX_OUTPUT_CHARS:
            stderr = stderr[:MAX_OUTPUT_CHARS] + "\n... [Errores truncados]"

        metrics = _parse_metrics_from_output(stdout)
        processing_ms = round((time.perf_counter() - execution_finished_at) * 1000.0, 2)

        return {
            "success": success,
            "stdout": stdout,
            "stderr": stderr,
            "execution_time_ms": duration_ms,
            "metrics": metrics,
            "charts": charts,
            "error": stderr if not success else None,
            "timeout": False,
            "timing": {
                "preparation_ms": preparation_ms,
                "execution_ms": duration_ms,
                "output_processing_ms": processing_ms,
                "total_ms": round((time.perf_counter() - request_started_at) * 1000.0, 2),
            },
        }

    except subprocess.TimeoutExpired as exc:
        stdout = exc.output or ""
        stderr = exc.stderr or ""
        if proc:
            proc.kill()
            try:
                stdout, stderr = proc.communicate(timeout=1.0)
            except Exception:
                pass
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", errors="replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        execution_finished_at = time.perf_counter()
        duration_ms = round((execution_finished_at - start_time) * 1000.0, 2)
        charts = _parse_charts_from_output(stdout or "")
        stdout = _without_chart_lines(stdout or "")
        if len(stdout) > MAX_OUTPUT_CHARS:
            stdout = stdout[:MAX_OUTPUT_CHARS] + "\n... [Salida truncada]"
        metrics = _parse_metrics_from_output(stdout)
        timeout_message = f"Ejecución abortada: tiempo límite de {timeout}s excedido."
        if stderr.strip():
            timeout_message += "\n" + stderr[:MAX_OUTPUT_CHARS]
        processing_ms = round((time.perf_counter() - execution_finished_at) * 1000.0, 2)
        return {
            "success": False,
            "stdout": stdout,
            "stderr": timeout_message,
            "execution_time_ms": duration_ms,
            "metrics": metrics,
            "charts": charts,
            "error": "TimeoutExpired",
            "timeout": True,
            "timing": {
                "preparation_ms": preparation_ms,
                "execution_ms": duration_ms,
                "output_processing_ms": processing_ms,
                "total_ms": round((time.perf_counter() - request_started_at) * 1000.0, 2),
            },
        }
    except Exception as e:
        duration_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
        return {
            "success": False,
            "stdout": "",
            "stderr": str(e),
            "execution_time_ms": duration_ms,
            "metrics": {},
            "charts": None,
            "error": str(e),
            "timeout": False,
            "timing": {
                "preparation_ms": preparation_ms,
                "execution_ms": duration_ms,
                "output_processing_ms": 0.0,
                "total_ms": round((time.perf_counter() - request_started_at) * 1000.0, 2),
            },
        }
    finally:
        # Limpieza de archivos temporales
        for p in (temp_path, context_path):
            try:
                if p and os.path.exists(p):
                    os.remove(p)
            except Exception:
                pass
