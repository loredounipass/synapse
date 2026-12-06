"use client"

import { useState, useEffect, useCallback } from "react"
import {
  fetchSandboxTemplates,
  fetchSandboxLibraries,
  runSandboxCode,
} from "@/services/api/sandboxApi"

const DEFAULT_PYTHON_CODE = `# Woody Agent - Algoritmo Cuantitativo de Backtesting
import json
import numpy as np
import pandas as pd

def run_simulation(df):
    """Evalúa cruces de medias y conserva las series reales del backtest."""
    print("[Sandbox] Inicializando motor de cálculo cuantitativo...")
    if df is None or df.empty or "close" not in df.columns:
        n = 500
        np.random.seed(42)
        returns = np.random.normal(0.0006, 0.012, n)
        prices = 100 * np.cumprod(1 + returns)
        df = pd.DataFrame({"close": prices, "volume": np.random.uniform(500, 2000, n)})

    closes = df["close"].astype(float).values
    n_candles = len(closes)
    print(f"[Sandbox] Historial analizado: {n_candles} velas")

    fast_ma = pd.Series(closes).rolling(window=10).mean().values
    slow_ma = pd.Series(closes).rolling(window=30).mean().values

    initial_capital = 10000.0
    period_returns = np.zeros(n_candles)
    trade_returns = []
    trades_log = []

    for i in range(30, n_candles - 1):
        if fast_ma[i] > slow_ma[i] and fast_ma[i-1] <= slow_ma[i-1]:
            entry_price = float(closes[i])
            exit_price = float(closes[i+1])
            ret = (exit_price - entry_price) / entry_price
            period_returns[i+1] += ret
            trade_returns.append(ret)
            trades_log.append({
                "entry_index": i,
                "exit_index": i + 1,
                "entry_price": entry_price,
                "exit_price": exit_price,
                "return_pct": float(ret * 100),
                "direction": "LONG",
            })

    equity = initial_capital * np.cumprod(1 + period_returns)
    benchmark = initial_capital * (closes / closes[0]) if n_candles and closes[0] else np.zeros(n_candles)
    wins = sum(1 for ret in trade_returns if ret > 0)
    losses = sum(1 for ret in trade_returns if ret < 0)
    total_trades = len(trade_returns)
    win_rate = wins / total_trades if total_trades else 0.0
    gross_win = sum(ret for ret in trade_returns if ret > 0)
    gross_loss = abs(sum(ret for ret in trade_returns if ret < 0))
    profit_factor = gross_win / gross_loss if gross_loss > 0 else 0.0
    total_return_pct = (equity[-1] / initial_capital - 1) * 100 if len(equity) else 0.0

    print(f"[RESULT] Total Trades: {total_trades}")
    print(f"[RESULT] Win Rate: {win_rate * 100:.2f}%")
    print(f"[RESULT] Profit Factor: {profit_factor:.2f}")
    print(f"[RESULT] Retorno Compuesto: {total_return_pct:.2f}%")

    timestamps = df["timestamp"].tolist() if "timestamp" in df.columns else list(range(n_candles))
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
        "trades": total_trades,
        "win_rate": round(win_rate * 100, 1),
        "profit_factor": round(profit_factor, 2),
        "total_return_pct": round(total_return_pct, 2),
    }

if "df" in globals() and df is not None:
    results = run_simulation(df)
else:
    results = run_simulation(None)
`

export function useCodeSandbox({ symbol = "BTC/USDT", interval = "15m", market = "crypto", provider = "coinbase", enabled = true } = {}) {
  const [code, setCodeState] = useState(DEFAULT_PYTHON_CODE)
  const [isRunning, setIsRunning] = useState(false)
  const [activeTab, setActiveTabState] = useState("terminal") // "terminal" | "editor" | "metrics"
  const [output, setOutput] = useState(null)
  const [templates, setTemplates] = useState([])
  const [libraries, setLibraries] = useState([])
  const [librariesSummary, setLibrariesSummary] = useState(null)
  const [isLibrariesMenuOpen, setIsLibrariesMenuOpen] = useState(false)
  const [backtestDataset, setBacktestDataset] = useState(null)

  useEffect(() => {
    setBacktestDataset(null)
  }, [symbol, interval, market, provider])

  const setActiveTab = useCallback((nextTab) => {
    setActiveTabState(nextTab)
  }, [])

  const setCode = useCallback((nextCode) => {
    setCodeState(nextCode)
  }, [])

  // Cargar plantillas y catálogo de librerías desde el backend
  useEffect(() => {
    if (!enabled) return
    let isMounted = true

    if (templates.length === 0) {
      fetchSandboxTemplates()
        .then((data) => {
          if (isMounted && data?.templates) {
            setTemplates(data.templates)
          }
        })
        .catch((err) => {
          console.warn("[useCodeSandbox] No se pudieron cargar plantillas:", err)
        })
    }

    if (libraries.length === 0) {
      fetchSandboxLibraries()
        .then((data) => {
          if (isMounted && Array.isArray(data?.libraries)) {
            setLibraries(data.libraries)
            setLibrariesSummary(data.summary || null)
          }
        })
        .catch((err) => {
          console.warn("[useCodeSandbox] No se pudieron cargar librerías:", err)
        })
    }

    return () => { isMounted = false }
  }, [enabled, templates.length, libraries.length])

  const runCode = useCallback(async (customCode, { timeout = 10.0 } = {}) => {
    const codeToRun = typeof customCode === "string" ? customCode : code
    if (!codeToRun || !codeToRun.trim()) return

    setIsRunning(true)
    setOutput(null)

    try {
      const data = await runSandboxCode({
        code: codeToRun,
        symbol,
        interval,
        market,
        provider,
        timeout,
        ...(backtestDataset?.dataset_id ? { backtest_dataset_id: backtestDataset.dataset_id } : {}),
      })
      setOutput(data)
      setActiveTabState("terminal")
    } catch (err) {
      setOutput({
        success: false,
        stdout: "",
        stderr: err?.message || "Error de red al ejecutar en el sandbox.",
        execution_time_ms: 0,
        metrics: {},
        error: String(err?.message || err),
      })
      setActiveTabState("terminal")
    } finally {
      setIsRunning(false)
    }
  }, [code, symbol, interval, market, provider, backtestDataset])

  const loadTemplate = useCallback((templateId) => {
    const found = templates.find((t) => t.id === templateId)
    if (found && found.code) {
      setCodeState(found.code)
      setOutput(null)
    }
  }, [templates])

  const clearOutput = useCallback(() => {
    setOutput(null)
  }, [])

  /**
   * Aplica acciones MCP (SSE `sandbox_action`) sin animaciones artificiales:
   * el código y la salida ya llegaron completos desde el backend.
   */
  const applyAgentAction = useCallback((action) => {
    if (!action || typeof action !== "object") return

    if (action.clear_output) {
      setOutput(null)
    }

    if (action.backtest_dataset && typeof action.backtest_dataset === "object") {
      setBacktestDataset(action.backtest_dataset)
    }

    if (typeof action.open_libraries_menu === "boolean") {
      setIsLibrariesMenuOpen(action.open_libraries_menu)
    } else if (action.action === "open_libraries_menu") {
      setIsLibrariesMenuOpen(true)
    }

    if (typeof action.code === "string" && action.code.length > 0) {
      setCodeState(action.code)
    }

    if (action.output && typeof action.output === "object") {
      setOutput(action.output)
    }
    if (action.tab && ["terminal", "editor", "metrics"].includes(action.tab)) {
      setActiveTabState(action.tab)
    }
  }, [])

  return {
    code,
    setCode,
    isRunning,
    isAgentWriting: false,
    activeTab,
    setActiveTab,
    output,
    templates,
    libraries,
    librariesSummary,
    isLibrariesMenuOpen,
    setIsLibrariesMenuOpen,
    backtestDataset,
    runCode,
    loadTemplate,
    clearOutput,
    applyAgentAction,
  }
}
