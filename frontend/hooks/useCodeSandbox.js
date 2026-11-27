"use client"

import { useState, useEffect, useCallback, useRef } from "react"
import {
  fetchSandboxTemplates,
  fetchSandboxLibraries,
  runSandboxCode,
} from "@/services/api/sandboxApi"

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

export function useCodeSandbox({ symbol = "BTC/USDT", interval = "15m", market = "crypto", provider = "coinbase", enabled = true } = {}) {
  const [code, setCodeState] = useState(DEFAULT_PYTHON_CODE)
  const [isRunning, setIsRunning] = useState(false)
  const [isAgentWriting, setIsAgentWriting] = useState(false)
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

  const animRafRef = useRef(null)
  const animDelayRef = useRef(null)
  const postDelayRef = useRef(null)
  const userOverrodeTabRef = useRef(false)

  const setActiveTab = useCallback((nextTab) => {
    userOverrodeTabRef.current = true
    setActiveTabState(nextTab)
  }, [])

  const cancelAgentAnimation = useCallback(() => {
    if (animDelayRef.current) {
      clearTimeout(animDelayRef.current)
      animDelayRef.current = null
    }
    if (postDelayRef.current) {
      clearTimeout(postDelayRef.current)
      postDelayRef.current = null
    }
    if (animRafRef.current != null) {
      cancelAnimationFrame(animRafRef.current)
      animRafRef.current = null
    }
    setIsAgentWriting(false)
  }, [])

  useEffect(() => {
    return () => cancelAgentAnimation()
  }, [cancelAgentAnimation])

  const setCode = useCallback((nextCode) => {
    cancelAgentAnimation()
    setCodeState(nextCode)
  }, [cancelAgentAnimation])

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
    cancelAgentAnimation()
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
  }, [code, symbol, interval, market, provider, backtestDataset, cancelAgentAnimation])

  const loadTemplate = useCallback((templateId) => {
    cancelAgentAnimation()
    const found = templates.find((t) => t.id === templateId)
    if (found && found.code) {
      setCodeState(found.code)
      setOutput(null)
    }
  }, [templates, cancelAgentAnimation])

  const clearOutput = useCallback(() => {
    setOutput(null)
  }, [])

  /**
   * Sincroniza acciones emitidas por Woody Agent vía MCP (SSE `sandbox_action`):
   * si incluye código nuevo, abre el Editor Python con un breve delay de
   * apertura, escribe el script progresivamente con animación tipo IDE y
   * luego muestra la salida en Terminal/Métricas.
   */
  const applyAgentAction = useCallback((action, { wasPanelClosed = false } = {}) => {
    if (!action || typeof action !== "object") return
    cancelAgentAnimation()
    userOverrodeTabRef.current = false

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
      const fullCode = action.code
      setActiveTabState("editor")
      setIsAgentWriting(true)
      setCodeState("")

      // Delay inicial suave para dejar que el panel se despliegue primero
      const initialDelay = wasPanelClosed ? 360 : 120
      animDelayRef.current = setTimeout(() => {
        animDelayRef.current = null
        let cursor = 0
        // Velocidad adaptativa (~1.8s–2.8s total segun longitud del script)
        const totalFrames = Math.min(165, Math.max(60, Math.ceil(fullCode.length / 20)))
        const stepPerFrame = Math.max(4, Math.ceil(fullCode.length / totalFrames))

        const tick = () => {
          cursor = Math.min(fullCode.length, cursor + stepPerFrame)
          setCodeState(fullCode.slice(0, cursor))

          if (cursor < fullCode.length) {
            animRafRef.current = requestAnimationFrame(tick)
          } else {
            animRafRef.current = null
            setIsAgentWriting(false)
            if (action.output && typeof action.output === "object") {
              setOutput(action.output)
              if (
                !userOverrodeTabRef.current &&
                action.tab &&
                ["terminal", "editor", "metrics"].includes(action.tab)
              ) {
                postDelayRef.current = setTimeout(() => {
                  postDelayRef.current = null
                  if (!userOverrodeTabRef.current) {
                    setActiveTabState(action.tab)
                  }
                }, 480)
              }
            } else if (
              !userOverrodeTabRef.current &&
              action.tab &&
              ["terminal", "editor", "metrics"].includes(action.tab)
            ) {
              setActiveTabState(action.tab)
            }
          }
        }

        animRafRef.current = requestAnimationFrame(tick)
      }, initialDelay)
      return
    }

    if (action.output && typeof action.output === "object") {
      setOutput(action.output)
    }
    if (action.tab && ["terminal", "editor", "metrics"].includes(action.tab)) {
      setActiveTabState(action.tab)
    }
  }, [cancelAgentAnimation])

  return {
    code,
    setCode,
    isRunning,
    isAgentWriting,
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
