"""Motor de Ejecución de Código Cuantitativo en Sandbox (Modular y Sin Límites).

Ejecuta scripts y proyectos modulares de Python (backtesting, simuladores Monte Carlo,
cálculo de Kelly, pipelines multi-archivo) en un workspace aislado con:
- Sin límite artificial de tiempo por defecto (timeout=None), con cancelación manual vía run_id.
- Streaming en tiempo real de stdout/stderr línea por línea.
- Soporte completo de workspace multi-archivo (imports locales + synapse_ctx compartido).
- Inyección transparente de `df`, `MARKET_CONTEXT`, `SETUP_PARAMETERS` y `compact_chart_payload`.
"""

import ast
import hashlib
import json
import logging
import math
import os
import pickle
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS: Optional[float] = None
MAX_TIMEOUT_SECONDS: Optional[float] = None
MAX_OUTPUT_CHARS = 250_000
MAX_CHART_POINTS = 1200
MAX_CHART_TRADES = 400
MAX_GENERATED_FILE_BYTES = 512 * 1024

_ACTIVE_RUNS_LOCK = threading.Lock()
_ACTIVE_RUNS: Dict[str, Dict[str, Any]] = {}

_CONTEXT_PICKLE_LOCK = threading.Lock()
_CONTEXT_PICKLE_CACHE: Dict[str, bytes] = {}
MAX_CONTEXT_CACHE_ENTRIES = 12


_CHART_COMPACTION_HELPER = r'''
import math as _sb_math
import numbers as _sb_numbers


def _sb_to_json_safe(value, replace_nonfinite=True):
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if _sb_math.isfinite(value):
            return value
        return None if replace_nonfinite else value
    type_name = type(value).__name__
    if type_name in ("bool_", "bool8"):
        return bool(value)
    if type_name in ("NAType", "NaTType"):
        return None
    if isinstance(value, _sb_numbers.Integral):
        return int(value)
    if isinstance(value, _sb_numbers.Real):
        fval = float(value)
        if _sb_math.isfinite(fval):
            return fval
        return None if replace_nonfinite else fval
    if isinstance(value, dict):
        return {
            (str(int(k)) if isinstance(k, _sb_numbers.Integral) and not isinstance(k, bool) else str(k)):
            _sb_to_json_safe(v, replace_nonfinite=replace_nonfinite)
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_sb_to_json_safe(v, replace_nonfinite=replace_nonfinite) for v in value]
    if type_name == "datetime64":
        if "NaT" in str(value):
            return None
        try:
            return int(value.astype("datetime64[s]").astype("int64"))
        except Exception:
            return str(value)
    if hasattr(value, "timestamp") and callable(value.timestamp):
        try:
            return _sb_to_json_safe(value.timestamp(), replace_nonfinite=replace_nonfinite)
        except Exception:
            return None
    if hasattr(value, "isoformat") and callable(value.isoformat):
        try:
            return value.isoformat()
        except Exception:
            return str(value)
    if hasattr(value, "item") and callable(value.item) and getattr(value, "ndim", 1) == 0:
        try:
            return _sb_to_json_safe(value.item(), replace_nonfinite=replace_nonfinite)
        except Exception:
            pass
    if hasattr(value, "tolist") and callable(value.tolist):
        try:
            return _sb_to_json_safe(value.tolist(), replace_nonfinite=replace_nonfinite)
        except Exception:
            pass
    return value


def _sb_json_default(value):
    converted = _sb_to_json_safe(value, replace_nonfinite=True)
    if converted is not value:
        return converted
    raise TypeError(f"Object of type {value.__class__.__name__} is not JSON serializable")


def _sb_as_list(seq):
    if isinstance(seq, list):
        return seq
    if isinstance(seq, tuple):
        return list(seq)
    if hasattr(seq, "tolist") and callable(seq.tolist) and not isinstance(seq, (str, bytes)):
        try:
            converted = seq.tolist()
            if isinstance(converted, list):
                return converted
        except Exception:
            pass
    return None


def _sb_as_nonneg_int(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, _sb_numbers.Integral):
        iv = int(value)
        return iv if iv >= 0 else None
    if isinstance(value, _sb_numbers.Real):
        fval = float(value)
        if _sb_math.isfinite(fval) and fval >= 0 and fval.is_integer():
            return int(fval)
    return None


if not getattr(json, "_synapse_safe_dumps_patched", False):
    _orig_json_dumps = json.dumps

    def _sandbox_json_dumps(obj, *args, **kwargs):
        if "default" in kwargs or "cls" in kwargs:
            return _orig_json_dumps(obj, *args, **kwargs)
        try:
            return _orig_json_dumps(obj, *args, default=_sb_json_default, **kwargs)
        except TypeError as exc:
            if "keys must be" in str(exc):
                cleaned = _sb_to_json_safe(obj, replace_nonfinite=kwargs.get("allow_nan") is False)
                return _orig_json_dumps(cleaned, *args, default=_sb_json_default, **kwargs)
            raise
        except ValueError:
            if kwargs.get("allow_nan") is False:
                cleaned = _sb_to_json_safe(obj, replace_nonfinite=True)
                return _orig_json_dumps(cleaned, *args, default=_sb_json_default, **kwargs)
            raise

    json.dumps = _sandbox_json_dumps
    json._synapse_safe_dumps_patched = True


def _chart_sample_indices(length, limit):
    if length <= limit:
        return list(range(length))
    if limit <= 1:
        return [length - 1]
    return sorted({round(i * (length - 1) / (limit - 1)) for i in range(limit)})


def compact_chart_payload(payload, max_points=1200, max_trades=400):
    """Compacta series largas antes de serializarlas sin inventar datos."""
    if not isinstance(payload, dict):
        return _sb_to_json_safe(payload, replace_nonfinite=True)
    max_points = max(2, int(max_points))
    max_trades = max(1, int(max_trades))
    compact = dict(payload)
    series_names = ("timestamps", "equity", "benchmark", "drawdown")
    normalized_series = {}
    for name in series_names:
        seq = _sb_as_list(payload.get(name))
        if seq is not None:
            normalized_series[name] = seq
    series_count = max((len(seq) for seq in normalized_series.values()), default=0)
    if series_count:
        indices = _chart_sample_indices(series_count, max_points)
        for name, values in normalized_series.items():
            if len(values) == series_count:
                compact[name] = [values[i] for i in indices]
            else:
                compact[name] = values

    candles = payload.get("candles")
    candle_times = None
    if isinstance(candles, dict):
        candle_times = _sb_as_list(candles.get("timestamp"))
        if candle_times is None:
            candle_times = _sb_as_list(candles.get("times"))
        compact_candles = dict(candles)
        close_values = _sb_as_list(candles.get("close"))
        if close_values is None:
            close_values = _sb_as_list(candles.get("closes"))
        candle_count = len(close_values) if close_values is not None else 0
        if candle_count:
            candle_indices = _chart_sample_indices(candle_count, max_points)
            for name, raw_values in candles.items():
                values = _sb_as_list(raw_values)
                if values is not None and len(values) == candle_count:
                    compact_candles[name] = [values[i] for i in candle_indices]
                elif values is not None:
                    compact_candles[name] = values
        compact["candles"] = compact_candles

    trades = payload.get("trades")
    if isinstance(trades, list) and trades:
        timestamps = normalized_series.get("timestamps") or []
        if candle_times is None:
            candle_times = []
        trade_indices = _chart_sample_indices(len(trades), max_trades)
        compact_trades = []
        for trade_index in trade_indices:
            trade = trades[trade_index]
            if not isinstance(trade, dict):
                compact_trades.append(trade)
                continue
            normalized = dict(trade)
            if normalized.get("entry_timestamp") is None and normalized.get("entry_time") is not None:
                normalized["entry_timestamp"] = normalized.get("entry_time")
            if normalized.get("exit_timestamp") is None and normalized.get("exit_time") is not None:
                normalized["exit_timestamp"] = normalized.get("exit_time")
            for index_field, timestamp_field in (
                ("entry_index", "entry_timestamp"),
                ("exit_index", "exit_timestamp"),
            ):
                idx = _sb_as_nonneg_int(normalized.get(index_field))
                if idx is not None:
                    normalized[index_field] = idx
                if normalized.get(timestamp_field) is not None or idx is None:
                    continue
                if idx < len(candle_times):
                    normalized[timestamp_field] = candle_times[idx]
                elif idx < len(timestamps):
                    normalized[timestamp_field] = timestamps[idx]
                elif not candle_times and not timestamps:
                    normalized[timestamp_field] = idx
            compact_trades.append(normalized)
        compact["trades"] = compact_trades
    return _sb_to_json_safe(compact, replace_nonfinite=True)
'''


def _code_needs_dataframe(code: str) -> bool:
    """Evita importar pandas en scripts que nunca usan el DataFrame inyectado."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return True
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == "df":
            return True
        if isinstance(node, ast.ImportFrom) and node.module == "synapse_ctx":
            return True
        if isinstance(node, ast.Import) and any(alias.name == "synapse_ctx" for alias in node.names):
            return True
    return False


def _workspace_needs_dataframe(files_map: Dict[str, str]) -> bool:
    return any(_code_needs_dataframe(content) for path, content in files_map.items() if path.endswith(".py"))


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
            elif isinstance(value, float) and math.isfinite(value) and value >= 0 and value.is_integer():
                normalized[field] = int(value)
        for field, alt_field in (("entry_timestamp", "entry_time"), ("exit_timestamp", "exit_time")):
            raw_ts = trade.get(field) if trade.get(field) is not None else trade.get(alt_field)
            if raw_ts is not None:
                normalized[field] = raw_ts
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
                v_clean = v.replace(",", "").replace("$", "")
                m = re.match(r"^([+-]?\d+(?:\.\d+)?)\s*(?:%|x|ms|bps)?(?:\s*\(.*\))?$", v_clean, re.IGNORECASE)
                if m:
                    num_str = m.group(1)
                    metrics[k] = float(num_str) if "." in num_str else int(num_str)
                else:
                    metrics[k] = v
    return metrics


def stop_sandbox_run(run_id: str) -> bool:
    """Detiene inmediatamente una ejecución activa identificada por `run_id`."""
    if not run_id:
        return False
    with _ACTIVE_RUNS_LOCK:
        entry = _ACTIVE_RUNS.get(str(run_id))
        if not entry:
            return False
        entry["cancelled"] = True
        proc = entry.get("proc")
    if proc is not None:
        try:
            proc.kill()
            return True
        except Exception:
            return False
    return True


def _build_synapse_ctx_source(context_path: str, needs_dataframe: bool) -> str:
    return """import json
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
        import warnings as _warnings
        _warnings.filterwarnings(
            "ignore",
            message=r".*Downcasting object dtype arrays on [.]fillna, [.]ffill, [.]bfill.*",
            category=FutureWarning,
        )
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
""" % (_CHART_COMPACTION_HELPER, context_path, needs_dataframe)


def _normalize_rel_path(raw_path: str) -> str:
    cleaned = str(raw_path or "").strip().replace("\\", "/").strip("/")
    parts = [p for p in cleaned.split("/") if p and p not in (".", "..")]
    return "/".join(parts) or "main.py"


def _scan_generated_files(workspace_dir: str, initial_files: Dict[str, str]) -> Dict[str, str]:
    """Detecta archivos nuevos o modificados escritos por el script dentro del workspace."""
    ignored_names = {"_synapse_entry.py", "synapse_ctx.py", "_synapse_context.pkl"}
    allowed_exts = {".py", ".json", ".csv", ".md", ".txt", ".yaml", ".yml"}
    generated: Dict[str, str] = {}
    root = Path(workspace_dir)
    for file_path in root.rglob("*"):
        if not file_path.is_file():
            continue
        rel = file_path.relative_to(root).as_posix()
        if any(part == "__pycache__" for part in file_path.relative_to(root).parts):
            continue
        if rel in ignored_names or rel.endswith(".pyc"):
            continue
        if file_path.suffix.lower() not in allowed_exts:
            continue
        try:
            if file_path.stat().st_size > MAX_GENERATED_FILE_BYTES:
                continue
            text = file_path.read_text(encoding="utf-8")
        except Exception:
            continue
        if initial_files.get(rel) != text:
            generated[rel] = text
    return generated


def execute_python_code(
    code: str = "",
    context_data: Optional[Dict[str, Any]] = None,
    timeout: Optional[float] = DEFAULT_TIMEOUT_SECONDS,
    backtest_dataset: Optional[Dict[str, Any]] = None,
    backtest_dataset_id: Optional[str] = None,
    setup_parameters: Optional[Dict[str, Any]] = None,
    files: Optional[Dict[str, str]] = None,
    entrypoint: str = "main.py",
    run_id: Optional[str] = None,
    on_output_chunk: Optional[Callable[[str, str], None]] = None,
) -> Dict[str, Any]:
    """Ejecuta código o un workspace modular Python en un subproceso aislado.

    `timeout=None` (por defecto) ejecuta sin límite de tiempo.
    """
    clean_code = textwrap.dedent(code).strip() if isinstance(code, str) else ""
    norm_entry = _normalize_rel_path(entrypoint or "main.py")

    workspace_files: Dict[str, str] = {}
    if isinstance(files, dict) and files:
        for raw_p, raw_c in files.items():
            if isinstance(raw_c, str):
                workspace_files[_normalize_rel_path(raw_p)] = raw_c
    if clean_code:
        workspace_files[norm_entry] = clean_code

    entry_code = workspace_files.get(norm_entry, "")
    if not entry_code or not entry_code.strip():
        return {
            "success": False,
            "stdout": "",
            "stderr": "Código vacío.",
            "execution_time_ms": 0.0,
            "metrics": {},
            "charts": None,
            "error": "Código no suministrado.",
            "timeout": False,
            "entrypoint": norm_entry,
            "generated_files": {},
        }

    request_started_at = time.perf_counter()
    resolved_bt = backtest_dataset if isinstance(backtest_dataset, dict) else None
    if resolved_bt is None and backtest_dataset_id:
        try:
            from services.backtest_data import get_backtest_dataset_by_id
            resolved_bt = get_backtest_dataset_by_id(backtest_dataset_id)
        except Exception as bt_err:
            logger.warning(f"[Sandbox] No se pudo cargar dataset de backtest '{backtest_dataset_id}': {bt_err}")

    history_data: Dict[str, Any] = {}
    market_meta: Dict[str, Any] = {}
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
                    "atr": hist.get("atr") or [],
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

    # Timeout opcional: None = sin límite.
    effective_timeout: Optional[float] = None
    if timeout is not None:
        try:
            parsed_t = float(timeout)
            if math.isfinite(parsed_t) and parsed_t > 0:
                effective_timeout = parsed_t
        except (TypeError, ValueError):
            effective_timeout = None

    needs_dataframe = _workspace_needs_dataframe(workspace_files)
    setup_dict = setup_parameters if isinstance(setup_parameters, dict) else {}

    # Cachear el pickle del dataset grande para acelerar ejecuciones iterativas.
    cache_key = None
    context_bytes = None
    if backtest_dataset_id and resolved_bt is not None and not context_data:
        setup_sig = hashlib.sha256(json.dumps(setup_dict, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:12]
        cache_key = f"{backtest_dataset_id}:{setup_sig}"
        with _CONTEXT_PICKLE_LOCK:
            context_bytes = _CONTEXT_PICKLE_CACHE.get(cache_key)

    if context_bytes is None:
        context_payload = {
            "history": history_data,
            "market": market_meta,
            "setup_parameters": setup_dict,
        }
        context_bytes = pickle.dumps(context_payload, protocol=pickle.HIGHEST_PROTOCOL)
        if cache_key:
            with _CONTEXT_PICKLE_LOCK:
                _CONTEXT_PICKLE_CACHE.pop(cache_key, None)
                _CONTEXT_PICKLE_CACHE[cache_key] = context_bytes
                while len(_CONTEXT_PICKLE_CACHE) > MAX_CONTEXT_CACHE_ENTRIES:
                    oldest = next(iter(_CONTEXT_PICKLE_CACHE))
                    _CONTEXT_PICKLE_CACHE.pop(oldest, None)

    workspace_dir = tempfile.mkdtemp(prefix="synapse_sb_")
    context_path = os.path.join(workspace_dir, "_synapse_context.pkl")
    ctx_module_path = os.path.join(workspace_dir, "synapse_ctx.py")
    entry_runner_path = os.path.join(workspace_dir, "_synapse_entry.py")

    try:
        with open(context_path, "wb") as cf:
            cf.write(context_bytes)

        for rel_path, file_content in workspace_files.items():
            dest_path = Path(workspace_dir) / rel_path
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            dest_path.write_text(file_content, encoding="utf-8")

        with open(ctx_module_path, "w", encoding="utf-8") as mf:
            mf.write(_build_synapse_ctx_source(context_path, needs_dataframe))

        target_script_abs = str((Path(workspace_dir) / norm_entry).resolve())
        entry_runner_src = (
            "import os\n"
            "import sys\n"
            f"sys.path.insert(0, {workspace_dir!r})\n"
            "from synapse_ctx import df, MARKET_CONTEXT, SETUP_PARAMETERS, compact_chart_payload\n"
            f"_target = {target_script_abs!r}\n"
            "_ns = {\n"
            "    '__name__': '__main__',\n"
            "    '__file__': _target,\n"
            "    '__package__': None,\n"
            "    'df': df,\n"
            "    'MARKET_CONTEXT': MARKET_CONTEXT,\n"
            "    'SETUP_PARAMETERS': SETUP_PARAMETERS,\n"
            "    'compact_chart_payload': compact_chart_payload,\n"
            "}\n"
            "with open(_target, 'r', encoding='utf-8') as _f:\n"
            "    _src = _f.read()\n"
            "exec(compile(_src, _target, 'exec'), _ns)\n"
        )
        with open(entry_runner_path, "w", encoding="utf-8") as ef:
            ef.write(entry_runner_src)

        sub_env = os.environ.copy()
        sub_env["PYTHONIOENCODING"] = "utf-8"
        sub_env["PYTHONUTF8"] = "1"
        sub_env["PYTHONUNBUFFERED"] = "1"
        sub_env["MPLBACKEND"] = "Agg"
        existing_pypath = sub_env.get("PYTHONPATH", "")
        sub_env["PYTHONPATH"] = workspace_dir + (os.pathsep + existing_pypath if existing_pypath else "")
        sub_env.pop("PYTHONDONTWRITEBYTECODE", None)

        preparation_ms = round((time.perf_counter() - request_started_at) * 1000.0, 2)
        start_time = time.perf_counter()

        proc = subprocess.Popen(
            [sys.executable, "-u", entry_runner_path],
            cwd=workspace_dir,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=sub_env,
        )

        if run_id:
            with _ACTIVE_RUNS_LOCK:
                _ACTIVE_RUNS[str(run_id)] = {"proc": proc, "cancelled": False}

        stdout_chunks: List[str] = []
        stderr_chunks: List[str] = []

        def _pump_pipe(pipe, bucket: List[str], stream_name: str):
            try:
                for line in iter(pipe.readline, ""):
                    bucket.append(line)
                    if on_output_chunk is not None:
                        if stream_name == "stdout" and line.lstrip().startswith("[CHART]"):
                            continue
                        try:
                            on_output_chunk(stream_name, line)
                        except Exception:
                            pass
            finally:
                try:
                    pipe.close()
                except Exception:
                    pass

        t_out = threading.Thread(target=_pump_pipe, args=(proc.stdout, stdout_chunks, "stdout"), daemon=True)
        t_err = threading.Thread(target=_pump_pipe, args=(proc.stderr, stderr_chunks, "stderr"), daemon=True)
        t_out.start()
        t_err.start()

        timed_out = False
        try:
            proc.wait(timeout=effective_timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            proc.kill()
            try:
                proc.wait(timeout=1.5)
            except Exception:
                pass

        t_out.join(timeout=2.0)
        t_err.join(timeout=2.0)

        cancelled = False
        if run_id:
            with _ACTIVE_RUNS_LOCK:
                entry = _ACTIVE_RUNS.pop(str(run_id), None)
                cancelled = bool(entry and entry.get("cancelled"))

        execution_finished_at = time.perf_counter()
        duration_ms = round((execution_finished_at - start_time) * 1000.0, 2)

        raw_stdout = "".join(stdout_chunks)
        raw_stderr = "".join(stderr_chunks)

        charts = _parse_charts_from_output(raw_stdout)
        clean_stdout = _without_chart_lines(raw_stdout)

        if len(clean_stdout) > MAX_OUTPUT_CHARS:
            clean_stdout = clean_stdout[:MAX_OUTPUT_CHARS] + "\n... [Salida truncada]"
        if len(raw_stderr) > MAX_OUTPUT_CHARS:
            raw_stderr = raw_stderr[:MAX_OUTPUT_CHARS] + "\n... [Errores truncados]"

        metrics = _parse_metrics_from_output(clean_stdout)
        generated_files = _scan_generated_files(workspace_dir, workspace_files)
        processing_ms = round((time.perf_counter() - execution_finished_at) * 1000.0, 2)

        if timed_out:
            timeout_message = f"Ejecución abortada: tiempo límite de {effective_timeout}s excedido."
            if raw_stderr.strip():
                timeout_message += "\n" + raw_stderr
            return {
                "success": False,
                "stdout": clean_stdout,
                "stderr": timeout_message,
                "execution_time_ms": duration_ms,
                "metrics": metrics,
                "charts": charts,
                "error": "TimeoutExpired",
                "timeout": True,
                "cancelled": False,
                "entrypoint": norm_entry,
                "generated_files": generated_files,
                "timing": {
                    "preparation_ms": preparation_ms,
                    "execution_ms": duration_ms,
                    "output_processing_ms": processing_ms,
                    "total_ms": round((time.perf_counter() - request_started_at) * 1000.0, 2),
                },
            }

        if cancelled:
            cancel_msg = "Ejecución detenida manualmente por el usuario."
            full_err = f"{raw_stderr}\n{cancel_msg}".strip() if raw_stderr.strip() else cancel_msg
            return {
                "success": False,
                "stdout": clean_stdout,
                "stderr": full_err,
                "execution_time_ms": duration_ms,
                "metrics": metrics,
                "charts": charts,
                "error": "CancelledByUser",
                "timeout": False,
                "cancelled": True,
                "entrypoint": norm_entry,
                "generated_files": generated_files,
                "timing": {
                    "preparation_ms": preparation_ms,
                    "execution_ms": duration_ms,
                    "output_processing_ms": processing_ms,
                    "total_ms": round((time.perf_counter() - request_started_at) * 1000.0, 2),
                },
            }

        success = (proc.returncode == 0)
        return {
            "success": success,
            "stdout": clean_stdout,
            "stderr": raw_stderr,
            "execution_time_ms": duration_ms,
            "metrics": metrics,
            "charts": charts,
            "error": raw_stderr if not success else None,
            "timeout": False,
            "cancelled": False,
            "entrypoint": norm_entry,
            "generated_files": generated_files,
            "timing": {
                "preparation_ms": preparation_ms,
                "execution_ms": duration_ms,
                "output_processing_ms": processing_ms,
                "total_ms": round((time.perf_counter() - request_started_at) * 1000.0, 2),
            },
        }
    except Exception as e:
        duration_ms = round((time.perf_counter() - request_started_at) * 1000.0, 2)
        return {
            "success": False,
            "stdout": "",
            "stderr": str(e),
            "execution_time_ms": duration_ms,
            "metrics": {},
            "charts": None,
            "error": str(e),
            "timeout": False,
            "cancelled": False,
            "entrypoint": norm_entry,
            "generated_files": {},
            "timing": {
                "preparation_ms": 0.0,
                "execution_ms": duration_ms,
                "output_processing_ms": 0.0,
                "total_ms": duration_ms,
            },
        }
    finally:
        if run_id:
            with _ACTIVE_RUNS_LOCK:
                _ACTIVE_RUNS.pop(str(run_id), None)
        shutil.rmtree(workspace_dir, ignore_errors=True)
