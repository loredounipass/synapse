"""Plantillas cuantitativas y de backtesting para el Code Sandbox de Woody."""

from typing import Any, Dict, List, Optional

SANDBOX_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "backtest_ema_rsi": {
        "id": "backtest_ema_rsi",
        "name": "Backtest EMA 50/200 + RSI Filter",
        "category": "Estrategia",
        "description": "Simula cruces de medias móviles exponenciales con filtro de momentum RSI en el historial del activo.",
        "code": '''# Woody Agent - Backtest de Estrategia Cuantitativa EMA + RSI
import json
import numpy as np
import pandas as pd

def run_backtest(df):
    """Evalúa cruces de medias y emite las series realizadas del backtest."""
    print("[Sandbox] Ejecutando backtesting cuantitativo...")
    if df is None or df.empty or "close" not in df.columns:
        n = 500
        np.random.seed(42)
        returns = np.random.normal(0.0005, 0.015, n)
        prices = 100 * np.cumprod(1 + returns)
        df = pd.DataFrame({"close": prices, "volume": np.random.uniform(100, 1000, n)})

    closes = df["close"].astype(float).values
    n = len(closes)
    ema_fast = pd.Series(closes).ewm(span=20, adjust=False).mean().values
    ema_slow = pd.Series(closes).ewm(span=50, adjust=False).mean().values

    initial_capital = 10000.0
    period_returns = np.zeros(n)
    trades = []
    trades_log = []
    in_pos = False
    entry_price = 0.0
    entry_index = None

    for i in range(1, n):
        if not in_pos and ema_fast[i] > ema_slow[i] and ema_fast[i-1] <= ema_slow[i-1]:
            in_pos = True
            entry_price = float(closes[i])
            entry_index = i
        elif in_pos and ema_fast[i] < ema_slow[i] and ema_fast[i-1] >= ema_slow[i-1]:
            in_pos = False
            exit_price = float(closes[i])
            ret = (exit_price - entry_price) / entry_price
            trades.append(ret)
            period_returns[i] += ret
            trades_log.append({
                "entry_index": entry_index,
                "exit_index": i,
                "entry_price": entry_price,
                "exit_price": exit_price,
                "return_pct": float(ret * 100),
                "direction": "LONG",
            })

    trades = np.array(trades)
    wins = trades[trades > 0]
    losses = trades[trades < 0]
    equity = initial_capital * np.cumprod(1 + period_returns)
    benchmark = initial_capital * (closes / closes[0]) if n and closes[0] else np.zeros(n)
    win_rate = len(wins) / len(trades) if len(trades) else 0.0
    gross_profit = float(np.sum(wins)) if len(wins) else 0.0
    gross_loss = float(np.abs(np.sum(losses))) if len(losses) else 0.0
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else 0.0
    total_return_pct = (equity[-1] / initial_capital - 1) * 100 if n else 0.0

    print(f"[RESULT] Total Trades Realizados: {len(trades)}")
    print(f"[RESULT] Win Rate: {win_rate * 100:.2f}%")
    print(f"[RESULT] Profit Factor: {profit_factor:.2f}")
    print(f"[RESULT] Retorno Total Compuesto: {total_return_pct:.2f}%")

    timestamps = df["timestamp"].tolist() if "timestamp" in df.columns else list(range(n))
    chart_payload = {
        "timestamps": timestamps,
        "equity": equity.tolist(),
        "benchmark": benchmark.tolist(),
        "initial_capital": initial_capital,
        "trades": trades_log,
    }
    ohlcv_columns = ["open", "high", "low", "close", "volume"]
    if all(column in df.columns for column in ohlcv_columns):
        chart_payload["candles"] = {
            "timestamp": timestamps,
            **{column: df[column].tolist() for column in ohlcv_columns},
        }
    print("[CHART] " + json.dumps(compact_chart_payload(chart_payload), allow_nan=False))

    return {
        "trades_count": len(trades),
        "win_rate": round(win_rate * 100, 1),
        "profit_factor": round(profit_factor, 2),
        "total_return_pct": round(total_return_pct, 2),
    }

if "df" in globals() and df is not None:
    results = run_backtest(df)
else:
    results = run_backtest(None)
'''
    },
    "kelly_criterion": {
        "id": "kelly_criterion",
        "name": "Calculadora de Tamaño Óptimo Kelly",
        "category": "Gestión de Riesgo",
        "description": "Calcula el tamaño matemático óptimo de posición fraccional Kelly para maximizar crecimiento de capital.",
        "code": '''# Woody Agent - Calculadora de Tamaño Óptimo de Posición Kelly
import numpy as np

def calculate_kelly(win_rate, reward_risk_ratio):
    """
    Fórmula de Kelly: f* = (p * b - q) / b
    donde:
      p = probabilidad de acierto (win rate)
      q = probabilidad de fallo (1 - p)
      b = ratio beneficio/riesgo (Take Profit / Stop Loss)
    """
    p = win_rate
    q = 1.0 - p
    b = reward_risk_ratio
    
    raw_kelly = (p * b - q) / b
    half_kelly = max(0.0, raw_kelly / 2.0)
    quarter_kelly = max(0.0, raw_kelly / 4.0)
    
    print(f"[RESULT] Win Rate Evaluado: {win_rate * 100:.1f}%")
    print(f"[RESULT] Ratio Beneficio/Riesgo (b): {reward_risk_ratio:.2f}")
    print(f"[RESULT] Full Kelly Teórico: {raw_kelly * 100:.2f}% del capital")
    print(f"[RESULT] Half Kelly (Recomendado Institucional): {half_kelly * 100:.2f}%")
    print(f"[RESULT] Conservative Quarter Kelly: {quarter_kelly * 100:.2f}%")
    
    return {
        "win_rate": round(win_rate * 100, 1),
        "rr_ratio": reward_risk_ratio,
        "half_kelly_pct": round(half_kelly * 100, 2),
        "quarter_kelly_pct": round(quarter_kelly * 100, 2),
    }

# Parámetros por defecto para setup con R:R 2.2 y 62% win rate
results = calculate_kelly(win_rate=0.62, reward_risk_ratio=2.2)
'''
    },
    "monte_carlo": {
        "id": "monte_carlo",
        "name": "Simulación Monte Carlo (1,000 Senderos)",
        "category": "Probabilidad",
        "description": "Simula 1,000 curvas de capital estocásticas para estimar la probabilidad de racha de pérdidas y drawdown máximo.",
        "code": '''# Woody Agent - Simulación Estocástica Monte Carlo de Curvas de Capital
import numpy as np

def run_monte_carlo(n_simulations=1000, n_trades=100, win_rate=0.58, rr=2.0, risk_per_trade=0.01):
    print(f"[Sandbox] Corriendo {n_simulations} simulaciones Monte Carlo ({n_trades} trades)...")
    np.random.seed(42)
    
    initial_capital = 10000.0
    peak_drawdowns = []
    final_equities = []
    
    for _ in range(n_simulations):
        outcomes = np.random.choice([rr, -1.0], size=n_trades, p=[win_rate, 1 - win_rate])
        returns = outcomes * risk_per_trade
        equity_curve = initial_capital * np.cumprod(1 + returns)
        final_equities.append(equity_curve[-1])
        
        # Drawdown máximo en este sendero
        running_max = np.maximum.accumulate(equity_curve)
        drawdowns = (running_max - equity_curve) / running_max
        peak_drawdowns.append(np.max(drawdowns))
        
    median_final = np.median(final_equities)
    var_95_drawdown = np.percentile(peak_drawdowns, 95)
    
    print(f"[RESULT] Capital Mediano Final: ${median_final:,.2f}")
    print(f"[RESULT] Drawdown Máximo al 95% de Confianza (VaR): {var_95_drawdown * 100:.2f}%")
    print(f"[RESULT] Probabilidad de Ruina (< $5,000): {np.mean(np.array(final_equities) < 5000) * 100:.2f}%")
    
        return {
        "median_final_equity": round(median_final, 2),
        "var_95_max_drawdown_pct": round(var_95_drawdown * 100, 2),
        "ruin_probability_pct": round(np.mean(np.array(final_equities) < 5000) * 100, 2),
    }

results = run_monte_carlo()
'''
    },
    "scipy_ornstein_uhlenbeck_fft": {
        "id": "scipy_ornstein_uhlenbeck_fft",
        "name": "Física: Mean-Reversion Ornstein-Uhlenbeck + FFT",
        "category": "Física y Señales",
        "description": "Estima vida media de reversión física (theta/sigma) y ciclos dominantes mediante transformada espectral de Fourier (SciPy).",
        "code": '''# Woody Agent - Modelo Físico Ornstein-Uhlenbeck + Análisis Espectral FFT
import numpy as np
from scipy import stats, fft

closes = df["close"].astype(float).values
log_p = np.log(np.maximum(closes, 1e-9))

# Calibración discretizada Ornstein-Uhlenbeck: dX = theta*(mu - X)dt + sigma*dW
x_t = log_p[:-1]
dx = np.diff(log_p)
slope, intercept, r_val, p_val, _ = stats.linregress(x_t, dx)
theta = max(1e-5, -slope)
half_life = np.log(2.0) / theta
z_score = (log_p[-1] - np.mean(log_p)) / (np.std(log_p) + 1e-9)

# Espectro dominante FFT sobre serie detrended
detrended = closes - np.polyval(np.polyfit(np.arange(len(closes)), closes, 1), np.arange(len(closes)))
freqs = fft.rfftfreq(len(detrended), d=1.0)
power = np.abs(fft.rfft(detrended))
dom_idx = int(np.argmax(power[1:]) + 1) if len(power) > 1 else 1
dom_period = (1.0 / freqs[dom_idx]) if dom_idx < len(freqs) and freqs[dom_idx] > 0 else len(closes)

print("=== FÍSICA ESTOCÁSTICA & CICLOS ESPECTRALES ===")
print(f"[RESULT] Vida Media Reversión (velas): {half_life:.2f}")
print(f"[RESULT] Z-Score Actual: {z_score:+.2f}")
print(f"[RESULT] Ciclo Dominante FFT (velas): {dom_period:.1f}")
print(f"[RESULT] R2 Ajuste OU: {r_val ** 2:.3f}")
'''
    },
    "statsmodels_arima_adf": {
        "id": "statsmodels_arima_adf",
        "name": "Estadística: Estacionariedad ADF + Predicción ARIMA",
        "category": "Estadística y Predicción",
        "description": "Evalúa raíz unitaria con Dickey-Fuller (ADF) y proyecta retornos/precio a 5 velas con ARIMA.",
        "code": '''# Woody Agent - Estacionariedad ADF y Pronóstico ARIMA (Statsmodels)
import warnings
import numpy as np
from statsmodels.tsa.stattools import adfuller
from statsmodels.tsa.arima.model import ARIMA

warnings.filterwarnings("ignore")
closes = df["close"].astype(float).values
returns = np.diff(np.log(np.maximum(closes, 1e-9))) * 100.0

adf_stat, adf_pval, *_ = adfuller(returns if len(returns) > 20 else closes)
model = ARIMA(closes[-min(len(closes), 200):], order=(2, 1, 2)).fit()
forecast = model.forecast(steps=5)
projected_pct = ((forecast[-1] / closes[-1]) - 1.0) * 100.0

print("=== ECONOMETRÍA & PROYECCIÓN ARIMA(2,1,2) ===")
print(f"[RESULT] ADF p-value (Retornos): {adf_pval:.4f}")
print(f"[RESULT] Precio Proyectado (+5 velas): {forecast[-1]:.2f}")
print(f"[RESULT] Retorno Esperado (+5 velas): {projected_pct:+.2f}%")
print(f"[RESULT] AIC del Modelo: {model.aic:.2f}")
'''
    },
    "sklearn_timeseries_ml": {
        "id": "sklearn_timeseries_ml",
        "name": "ML Predictivo: RandomForest (TimeSeriesSplit)",
        "category": "Predicción & ML",
        "description": "Entrena un clasificador direccional con validación temporal estricta sin data leakage.",
        "code": '''# Woody Agent - Backtest Predictivo ML con TimeSeriesSplit (Scikit-Learn)
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import TimeSeriesSplit
from sklearn.metrics import accuracy_score

work = df.copy()
work["ret1"] = work["close"].pct_change()
work["ret3"] = work["close"].pct_change(3)
work["vol_ratio"] = work["volume"] / (work["volume"].rolling(20).mean() + 1e-9)
work["range_pct"] = (work["high"] - work["low"]) / (work["close"] + 1e-9) if "high" in work.columns else 0.01
work["target"] = (work["close"].shift(-1) > work["close"]).astype(int)
work = work.dropna()

features = ["ret1", "ret3", "vol_ratio", "range_pct"]
X = work[features].values
y = work["target"].values

tscv = TimeSeriesSplit(n_splits=4)
scores = []
clf = RandomForestClassifier(n_estimators=80, max_depth=4, random_state=42)
for train_idx, test_idx in tscv.split(X):
    clf.fit(X[train_idx], y[train_idx])
    preds = clf.predict(X[test_idx])
    scores.append(accuracy_score(y[test_idx], preds))

last_prob_up = clf.predict_proba(X[-1:])[0][1] * 100.0
print("=== VALIDACIÓN OUT-OF-SAMPLE (TimeSeriesSplit) ===")
print(f"[RESULT] Accuracy OOS Promedio: {np.mean(scores) * 100:.2f}%")
print(f"[RESULT] Probabilidad Alcista Siguiente Vela: {last_prob_up:.2f}%")
print(f"[RESULT] Muestras Evaluadas: {len(work)}")
'''
    }
}


def get_all_templates() -> List[Dict[str, Any]]:
    """Devuelve la lista de plantillas disponibles sin el código fuente completo."""
    return [
        {
            "id": t["id"],
            "name": t["name"],
            "category": t["category"],
            "description": t["description"],
            "code": t["code"],
        }
        for t in SANDBOX_TEMPLATES.values()
    ]


def get_template_by_id(template_id: str) -> Optional[Dict[str, Any]]:
    """Obtiene una plantilla específica por su ID."""
    return SANDBOX_TEMPLATES.get(template_id)
