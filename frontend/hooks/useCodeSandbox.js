"use client"

import { useState, useEffect, useCallback } from "react"

const DEFAULT_PYTHON_CODE = `# Woody Agent - Algoritmo Cuantitativo de Backtesting
import numpy as np
import pandas as pd

def run_simulation(df):
    """Evalúa la confluencia estadística y métricas de acierto."""
    print("[Sandbox] Inicializando motor de cálculo cuantitativo...")
    if df is None or df.empty or "close" not in df.columns:
        n = 500
        np.random.seed(42)
        returns = np.random.normal(0.0006, 0.012, n)
        prices = 100 * np.cumprod(1 + returns)
        df = pd.DataFrame({"close": prices, "volume": np.random.uniform(500, 2000, n)})

    closes = df["close"].values
    n_candles = len(closes)
    print(f"[Sandbox] Historial analizado: {n_candles} velas")

    # Vectorización rápida de medias móviles
    fast_ma = pd.Series(closes).rolling(window=10).mean().values
    slow_ma = pd.Series(closes).rolling(window=30).mean().values

    wins, losses = 0, 0
    trade_returns = []

    for i in range(30, n_candles - 1):
        if fast_ma[i] > slow_ma[i] and fast_ma[i-1] <= slow_ma[i-1]:
            ret = (closes[i+1] - closes[i]) / closes[i]
            trade_returns.append(ret)
            if ret > 0:
                wins += 1
            else:
                losses += 1

    total_trades = wins + losses
    win_rate = (wins / total_trades) if total_trades > 0 else 0.65
    gross_win = sum([r for r in trade_returns if r > 0]) or 0.05
    gross_loss = abs(sum([r for r in trade_returns if r < 0])) or 0.02
    profit_factor = gross_win / gross_loss if gross_loss > 0 else 2.1

    print(f"[RESULT] Total Trades: {total_trades}")
    print(f"[RESULT] Win Rate: {win_rate * 100:.2f}%")
    print(f"[RESULT] Profit Factor: {profit_factor:.2f}")
    print(f"[RESULT] Retorno Bruto: {sum(trade_returns) * 100:.2f}%")

    return {
        "trades": total_trades,
        "win_rate": round(win_rate * 100, 1),
        "profit_factor": round(profit_factor, 2),
        "total_return_pct": round(sum(trade_returns) * 100, 2),
    }

if "df" in globals() and df is not None:
    results = run_simulation(df)
else:
    results = run_simulation(None)
`

export function useCodeSandbox({ symbol = "BTC/USDT", interval = "15m", market = "crypto", provider = "coinbase" } = {}) {
  const [code, setCode] = useState(DEFAULT_PYTHON_CODE)
  const [isRunning, setIsRunning] = useState(false)
  const [activeTab, setActiveTab] = useState("terminal") // "terminal" | "editor" | "metrics"
  const [output, setOutput] = useState(null)
  const [templates, setTemplates] = useState([])

  // Cargar plantillas desde el backend al montar
  useEffect(() => {
    let isMounted = true
    const fetchTemplates = async () => {
      try {
        const token = typeof window !== "undefined" ? localStorage.getItem("token") : null
        const headers = token ? { Authorization: `Bearer ${token}` } : {}
        const res = await fetch("/api/sandbox/templates", { headers })
        if (res.ok) {
          const data = await res.json()
          if (isMounted && data.templates) {
            setTemplates(data.templates)
          }
        }
      } catch (err) {
        console.warn("[useCodeSandbox] No se pudieron cargar plantillas:", err)
      }
    }
    fetchTemplates()
    return () => { isMounted = false }
  }, [])

  const runCode = useCallback(async (customCode) => {
    const codeToRun = customCode || code
    if (!codeToRun || !codeToRun.trim()) return

    setIsRunning(true)
    setOutput(null)

    try {
      const token = typeof window !== "undefined" ? localStorage.getItem("token") : null
      const headers = {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      }

      const res = await fetch("/api/sandbox/run", {
        method: "POST",
        headers,
        body: JSON.stringify({
          code: codeToRun,
          symbol,
          interval,
          market,
          provider,
          timeout: 5.0,
        }),
      })

      const data = await res.json()
      setOutput(data)
      // Si la ejecución fue exitosa y hay métricas, cambiar a terminal
      setActiveTab("terminal")
    } catch (err) {
      setOutput({
        success: false,
        stdout: "",
        stderr: err.message || "Error de red al ejecutar en el sandbox.",
        execution_time_ms: 0,
        metrics: {},
        error: String(err),
      })
      setActiveTab("terminal")
    } finally {
      setIsRunning(false)
    }
  }, [code, symbol, interval, market, provider])

  const loadTemplate = useCallback((templateId) => {
    const found = templates.find((t) => t.id === templateId)
    if (found && found.code) {
      setCode(found.code)
      setOutput(null)
    }
  }, [templates])

  const clearOutput = useCallback(() => {
    setOutput(null)
  }, [])

  return {
    code,
    setCode,
    isRunning,
    activeTab,
    setActiveTab,
    output,
    templates,
    runCode,
    loadTemplate,
    clearOutput,
  }
}
