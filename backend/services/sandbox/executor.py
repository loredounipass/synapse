"""Motor de Ejecución Segura de Código Cuantitativo en Sandbox.

Ejecuta scripts de Python (backtesting, simuladores Monte Carlo, cálculo de Kelly)
en un subproceso aislado con control estricto de timeout, captura de stdout/stderr,
medición de latencia e inyección transparente del dataset OHLCV del activo analizado.
"""

import json
import logging
import os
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
) -> Dict[str, Any]:
    """Ejecuta código Python en un subproceso aislado e inyecta el contexto de mercado.

    Retorna un diccionario con:
    - success: bool
    - stdout: str
    - stderr: str
    - execution_time_ms: float
    - metrics: dict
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
            "error": "Código no suministrado.",
            "timeout": False,
        }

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
    bt_data_path = None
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
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as bf:
            bt_data_path = bf.name
            json.dump(bt_series, bf)

    # Clamp de timeout seguro
    try:
        timeout = min(MAX_TIMEOUT_SECONDS, max(1.0, float(timeout)))
    except (TypeError, ValueError):
        timeout = DEFAULT_TIMEOUT_SECONDS

    # Script wrapper que inyecta df, MARKET_CONTEXT y ejecuta el código (imports pesados lazy)
    if bt_data_path:
        hist_loader_snippet = (
            "with open(%s, 'r', encoding='utf-8') as _bt_f:\n"
            "    _hist = json.load(_bt_f)"
        ) % (repr(bt_data_path),)
    else:
        hist_loader_snippet = "_hist = %s" % (repr(history_data),)

    wrapper_header = """
import sys
import json

# Inyección de DataFrame y utilidades cuantitativas
%s
MARKET_CONTEXT = %s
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

try:
    import numpy as np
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
""" % (hist_loader_snippet, repr(market_meta))
    clean_code = textwrap.dedent(code).strip()
    full_script = wrapper_header + "\n" + clean_code

    # Guardar en archivo temporal para ejecución en subproceso limpio
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as f:
        temp_path = f.name
        f.write(full_script)

    sub_env = os.environ.copy()
    sub_env["PYTHONIOENCODING"] = "utf-8"
    sub_env["PYTHONUTF8"] = "1"
    sub_env["MPLBACKEND"] = "Agg"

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
        duration_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
        success = (proc.returncode == 0)

        # Truncar salida si fuera excesivamente extensa
        if len(stdout) > MAX_OUTPUT_CHARS:
            stdout = stdout[:MAX_OUTPUT_CHARS] + "\n... [Salida truncada]"
        if len(stderr) > MAX_OUTPUT_CHARS:
            stderr = stderr[:MAX_OUTPUT_CHARS] + "\n... [Errores truncados]"

        metrics = _parse_metrics_from_output(stdout)

        return {
            "success": success,
            "stdout": stdout,
            "stderr": stderr,
            "execution_time_ms": duration_ms,
            "metrics": metrics,
            "error": stderr if not success else None,
            "timeout": False,
        }

    except subprocess.TimeoutExpired:
        if proc:
            proc.kill()
            try:
                proc.communicate(timeout=1.0)
            except Exception:
                pass
        duration_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
        return {
            "success": False,
            "stdout": "",
            "stderr": f"Ejecución abortada: tiempo límite de {timeout}s excedido.",
            "execution_time_ms": duration_ms,
            "metrics": {},
            "error": "TimeoutExpired",
            "timeout": True,
        }
    except Exception as e:
        duration_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
        return {
            "success": False,
            "stdout": "",
            "stderr": str(e),
            "execution_time_ms": duration_ms,
            "metrics": {},
            "error": str(e),
            "timeout": False,
        }
    finally:
        # Limpieza de archivos temporales
        for p in (temp_path, bt_data_path):
            try:
                if p and os.path.exists(p):
                    os.remove(p)
            except Exception:
                pass
