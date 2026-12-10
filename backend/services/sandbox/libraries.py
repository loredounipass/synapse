"""Catálogo e introspección de librerías cuantitativas del Quant Sandbox.

Provee un menú estructurado de librerías de matemáticas, cálculo simbólico,
estadística/econometría, física estocástica, predicción/ML y backtesting tanto
para Woody Agent (vía MCP `list_sandbox_libraries`) como para el editor UI.
"""

import importlib.metadata
import importlib.util
from typing import Any, Dict, List

SANDBOX_LIBRARIES_CATALOG: List[Dict[str, Any]] = [
    {
        "id": "numpy",
        "name": "NumPy",
        "import_name": "numpy",
        "pip_name": "numpy",
        "category": "Core Vectorial & Álgebra",
        "description": "Tensores multidimensionales, álgebra lineal, FFT rápido y simulación estocástica vectorizada.",
        "import_snippet": "import numpy as np",
        "modules": ["np.linalg", "np.fft", "np.random"],
        "use_cases": ["Retornos logarítmicos", "Correlaciones matriciales", "Monte Carlo vectorizado"],
    },
    {
        "id": "pandas",
        "name": "Pandas",
        "import_name": "pandas",
        "pip_name": "pandas",
        "category": "Core Vectorial & Álgebra",
        "description": "DataFrames temporales (`df` pre-cargado), resampling MTF, rolling windows y análisis tabular.",
        "import_snippet": "import pandas as pd",
        "modules": ["pd.DataFrame", "pd.Series", "pd.to_datetime"],
        "use_cases": ["Limpieza OHLCV", "Resampling temporal", "Tablas de métricas"],
    },
    {
        "id": "scipy",
        "name": "SciPy (Stats, Optimize, Signal, FFT, Integrate)",
        "import_name": "scipy",
        "pip_name": "scipy",
        "category": "Matemáticas, Física & Cálculo",
        "description": "Optimización numérica, ecuaciones diferenciales (ODEs), transformada de Fourier, filtrado de señales y tests estadísticos.",
        "import_snippet": "from scipy import stats, optimize, signal, fft, integrate",
        "modules": ["scipy.stats", "scipy.optimize", "scipy.signal", "scipy.fft", "scipy.integrate"],
        "use_cases": ["Optimización Sharpe/Markowitz", "Ciclos espectrales FFT", "Procesos Ornstein-Uhlenbeck (ODE)", "Tests t-Student / KS"],
    },
    {
        "id": "sympy",
        "name": "SymPy (Cálculo Simbólico)",
        "import_name": "sympy",
        "pip_name": "sympy",
        "category": "Matemáticas, Física & Cálculo",
        "description": "Cálculo diferencial e integral simbólico, derivadas exactas, ecuaciones y optimización analítica.",
        "import_snippet": "import sympy as sp",
        "modules": ["sp.symbols", "sp.diff", "sp.integrate", "sp.solve"],
        "use_cases": ["Derivadas analíticas de utilidad/Kelly", "Griegos Black-Scholes exactos", "Integrales simbólicas"],
    },
    {
        "id": "statsmodels",
        "name": "Statsmodels (ARIMA, Cointegración, OLS)",
        "import_name": "statsmodels",
        "pip_name": "statsmodels",
        "category": "Estadística & Econometría",
        "description": "Series temporales ARIMA/SARIMAX, Holt-Winters, tests de estacionariedad ADF/KPSS, cointegración y regresiones OLS.",
        "import_snippet": "import statsmodels.api as sm\nfrom statsmodels.tsa.arima.model import ARIMA\nfrom statsmodels.tsa.stattools import adfuller, coint",
        "modules": ["statsmodels.tsa.arima.model", "statsmodels.tsa.stattools", "statsmodels.api"],
        "use_cases": ["Pronóstico ARIMA", "Test raíz unitaria ADF", "Cointegración Engle-Granger", "Regresión factorial OLS"],
    },
    {
        "id": "scikit_learn",
        "name": "Scikit-Learn (Predicción & ML)",
        "import_name": "sklearn",
        "pip_name": "scikit-learn",
        "category": "Predicción & Machine Learning",
        "description": "Modelos predictivos, validación temporal estricta sin leakage (`TimeSeriesSplit`), PCA y clustering de regímenes.",
        "import_snippet": "from sklearn.ensemble import RandomForestClassifier, GradientBoostingRegressor\nfrom sklearn.model_selection import TimeSeriesSplit\nfrom sklearn.preprocessing import StandardScaler",
        "modules": ["sklearn.ensemble", "sklearn.linear_model", "sklearn.model_selection", "sklearn.cluster", "sklearn.metrics"],
        "use_cases": ["Clasificación direccional con TimeSeriesSplit", "Clustering KMeans de volatilidad", "Regresión Ridge/GradientBoosting"],
    },
    {
        "id": "ta",
        "name": "TA (Technical Analysis Lib)",
        "import_name": "ta",
        "pip_name": "ta",
        "category": "Backtesting & Indicadores",
        "description": "Cálculo vectorial rápido de >40 indicadores adicionales (ATR, Keltner, Ichimoku, VWAP, OBV, Donchian) sobre `df`.",
        "import_snippet": "import ta",
        "modules": ["ta.volatility", "ta.momentum", "ta.trend", "ta.volume"],
        "use_cases": ["Stops dinámicos por ATR", "Canales Keltner/Donchian", "Flujo OBV y VWAP"],
    },
    {
        "id": "math_stdlib",
        "name": "Python Math & Statistics (Stdlib)",
        "import_name": "math",
        "pip_name": None,
        "category": "Matemáticas, Física & Cálculo",
        "description": "Funciones matemáticas exactas (`math`, `cmath`, `statistics`, `decimal`, `fractions`) siempre disponibles sin overhead.",
        "import_snippet": "import math, statistics",
        "modules": ["math", "cmath", "statistics", "decimal", "fractions"],
        "use_cases": ["Cálculo exacto decimal", "Fórmulas rápidas de probabilidad"],
    },
]


def _package_version(pip_name: str | None, import_name: str) -> str | None:
    candidates = [pip_name, import_name]
    for name in candidates:
        if not name:
            continue
        try:
            return importlib.metadata.version(name)
        except Exception:
            continue
    return "stdlib" if pip_name is None else None


def inspect_sandbox_libraries() -> Dict[str, Any]:
    """Inspecciona el entorno Python del Sandbox y devuelve el menú de librerías."""
    libraries: List[Dict[str, Any]] = []
    categories: List[str] = []
    installed_count = 0

    for entry in SANDBOX_LIBRARIES_CATALOG:
        cat = entry["category"]
        if cat not in categories:
            categories.append(cat)
        is_installed = importlib.util.find_spec(entry["import_name"]) is not None
        if is_installed:
            installed_count += 1
        version = _package_version(entry.get("pip_name"), entry["import_name"]) if is_installed else None
        libraries.append({
            **entry,
            "installed": is_installed,
            "version": version,
        })

    return {
        "total_count": len(libraries),
        "installed_count": installed_count,
        "summary": {
            "total_count": len(libraries),
            "installed_count": installed_count,
        },
        "categories": categories,
        "libraries": libraries,
    }
