"use client"

import { useState, useEffect, useCallback, useRef, useMemo } from "react"
import {
  fetchSandboxTemplates,
  fetchSandboxLibraries,
  fetchSandboxWorkspace,
  patchSandboxWorkspace,
  saveSandboxFile,
  renameSandboxFile,
  deleteSandboxFile,
  runSandboxCode,
  runSandboxCodeStream,
  stopSandboxRun,
} from "@/services/api/sandboxApi"

const SANDBOX_DRAFT_CACHE_KEY = "synapse_sandbox_workspace_cache_v1"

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

function inferLanguage(path = "") {
  const low = String(path).toLowerCase()
  if (low.endsWith(".py")) return "python"
  if (low.endsWith(".json")) return "json"
  if (low.endsWith(".md")) return "markdown"
  if (low.endsWith(".csv")) return "csv"
  return "text"
}

function createDefaultFilesMap() {
  return {
    "main.py": {
      path: "main.py",
      content: DEFAULT_PYTHON_CODE,
      language: "python",
      last_modified_by: "system",
    },
  }
}

export function useCodeSandbox({
  symbol = "BTC/USDT",
  interval = "15m",
  market = "crypto",
  provider = "coinbase",
  enabled = true,
  onHydrateOpenState = null,
} = {}) {
  const [files, setFiles] = useState(() => createDefaultFilesMap())
  const [openTabs, setOpenTabs] = useState(["main.py"])
  const [activeFilePath, setActiveFilePath] = useState("main.py")
  const [entrypointPath, setEntrypointPath] = useState("main.py")
  const [isExplorerOpen, setIsExplorerOpen] = useState(true)

  // Colapso del explorador WORKSPACE tipo IDE: se recuerda entre sesiones
  // (mismo patrón localStorage que el sidebar del Dashboard).
  useEffect(() => {
    try {
      const saved = localStorage.getItem("synapse_sandbox_explorer_collapsed")
      if (saved !== null) setIsExplorerOpen(saved !== "true")
    } catch {
      // localStorage no disponible
    }
  }, [])

  useEffect(() => {
    try {
      localStorage.setItem("synapse_sandbox_explorer_collapsed", String(!isExplorerOpen))
    } catch {
      // localStorage no disponible
    }
  }, [isExplorerOpen])
  const [isRunning, setIsRunning] = useState(false)
  const [activeRunId, setActiveRunId] = useState(null)
  const [isAgentWriting, setIsAgentWriting] = useState(false)
  const [writingFilePath, setWritingFilePath] = useState(null)
  const [activeTab, setActiveTabState] = useState("terminal") // "terminal" | "editor" | "metrics"
  const [output, setOutput] = useState(null)
  const [templates, setTemplates] = useState([])
  const [libraries, setLibraries] = useState([])
  const [librariesSummary, setLibrariesSummary] = useState(null)
  const [isLibrariesMenuOpen, setIsLibrariesMenuOpen] = useState(false)
  const [backtestDataset, setBacktestDataset] = useState(null)
  const [workspaceLoaded, setWorkspaceLoaded] = useState(false)

  const filesRef = useRef(files)
  filesRef.current = files
  const activeFilePathRef = useRef(activeFilePath)
  activeFilePathRef.current = activeFilePath
  const entrypointPathRef = useRef(entrypointPath)
  entrypointPathRef.current = entrypointPath
  const openTabsRef = useRef(openTabs)
  openTabsRef.current = openTabs

  const hydratedFromDbRef = useRef(false)
  const saveTimerRef = useRef(null)
  const runAbortRef = useRef(null)

  const code = files[activeFilePath]?.content ?? ""

  const persistLocalSnapshot = useCallback((nextState) => {
    try {
      const payload = {
        files: nextState.files ?? filesRef.current,
        openTabs: nextState.openTabs ?? openTabsRef.current,
        activeFilePath: nextState.activeFilePath ?? activeFilePathRef.current,
        entrypointPath: nextState.entrypointPath ?? entrypointPathRef.current,
        activeTab: nextState.activeTab,
        output: nextState.output,
      }
      localStorage.setItem(SANDBOX_DRAFT_CACHE_KEY, JSON.stringify(payload))
    } catch {
      // localStorage no disponible
    }
  }, [])

  // Restaurar caché local instantánea al montar (antes incluso de que responda la DB)
  useEffect(() => {
    if (!enabled) return
    try {
      const raw = localStorage.getItem(SANDBOX_DRAFT_CACHE_KEY)
      if (!raw) return
      const parsed = JSON.parse(raw)
      if (parsed && parsed.files && typeof parsed.files === "object" && Object.keys(parsed.files).length > 0) {
        setFiles(parsed.files)
        if (Array.isArray(parsed.openTabs) && parsed.openTabs.length > 0) {
          setOpenTabs(parsed.openTabs.filter((p) => parsed.files[p]))
        }
        if (parsed.activeFilePath && parsed.files[parsed.activeFilePath]) {
          setActiveFilePath(parsed.activeFilePath)
        }
        if (parsed.entrypointPath && parsed.files[parsed.entrypointPath]) {
          setEntrypointPath(parsed.entrypointPath)
        }
        if (parsed.activeTab && ["terminal", "editor", "metrics"].includes(parsed.activeTab)) {
          setActiveTabState(parsed.activeTab)
        }
        if (parsed.output && typeof parsed.output === "object") {
          setOutput(parsed.output)
        }
      }
    } catch {
      // ignorar JSON corrupto
    }
  }, [enabled])

  // Hidratar workspace IDE completo desde PostgreSQL
  useEffect(() => {
    if (!enabled || hydratedFromDbRef.current) return
    let mounted = true
    fetchSandboxWorkspace()
      .then((data) => {
        if (!mounted || !data?.workspace || !Array.isArray(data?.files)) return
        hydratedFromDbRef.current = true
        const nextFiles = {}
        data.files.forEach((f) => {
          if (f?.path) {
            nextFiles[f.path] = {
              path: f.path,
              content: f.content || "",
              language: f.language || inferLanguage(f.path),
              last_modified_by: f.last_modified_by || "user",
            }
          }
        })
        if (Object.keys(nextFiles).length > 0) {
          setFiles(nextFiles)
          const ws = data.workspace
          const validTabs = (Array.isArray(ws.open_tabs) ? ws.open_tabs : []).filter((p) => nextFiles[p])
          const fallbackPath = nextFiles["main.py"] ? "main.py" : Object.keys(nextFiles)[0]
          const nextActive = ws.active_file_path && nextFiles[ws.active_file_path] ? ws.active_file_path : fallbackPath
          const nextEntry = ws.entrypoint_path && nextFiles[ws.entrypoint_path] ? ws.entrypoint_path : fallbackPath
          setOpenTabs(validTabs.length ? validTabs : [nextActive])
          setActiveFilePath(nextActive)
          setEntrypointPath(nextEntry)
          if (ws.active_tab && ["terminal", "editor", "metrics"].includes(ws.active_tab)) {
            setActiveTabState(ws.active_tab)
          }
          if (ws.last_output && typeof ws.last_output === "object") {
            setOutput(ws.last_output)
          }
          if (typeof ws.is_open === "boolean") {
            onHydrateOpenState?.(ws.is_open)
          }
          persistLocalSnapshot({
            files: nextFiles,
            openTabs: validTabs.length ? validTabs : [nextActive],
            activeFilePath: nextActive,
            entrypointPath: nextEntry,
            activeTab: ws.active_tab,
            output: ws.last_output,
          })
        }
        setWorkspaceLoaded(true)
      })
      .catch((err) => {
        console.warn("[useCodeSandbox] No se pudo hidratar workspace desde DB:", err)
        if (mounted) setWorkspaceLoaded(true)
      })
    return () => {
      mounted = false
    }
  }, [enabled, onHydrateOpenState, persistLocalSnapshot])

  useEffect(() => {
    setBacktestDataset(null)
  }, [symbol, interval, market, provider])

  useEffect(() => {
    return () => {
      if (saveTimerRef.current) clearTimeout(saveTimerRef.current)
      runAbortRef.current?.abort()
    }
  }, [])

  const syncWorkspaceStateToDb = useCallback(
    (patch) => {
      if (!enabled || !hydratedFromDbRef.current) return
      patchSandboxWorkspace(patch).catch((err) => {
        console.debug("[useCodeSandbox] Error sincronizando estado workspace:", err)
      })
    },
    [enabled]
  )

  const setActiveTab = useCallback(
    (nextTab) => {
      setActiveTabState(nextTab)
      persistLocalSnapshot({ activeTab: nextTab })
      syncWorkspaceStateToDb({ active_tab: nextTab })
    },
    [persistLocalSnapshot, syncWorkspaceStateToDb]
  )

  const setCode = useCallback(
    (nextCode) => {
      const targetPath = activeFilePathRef.current || "main.py"
      const updatedFile = {
        ...(filesRef.current[targetPath] || { path: targetPath, language: inferLanguage(targetPath) }),
        path: targetPath,
        content: nextCode,
        last_modified_by: "user",
      }
      const nextFiles = { ...filesRef.current, [targetPath]: updatedFile }
      setFiles(nextFiles)
      persistLocalSnapshot({ files: nextFiles })

      if (enabled && hydratedFromDbRef.current) {
        if (saveTimerRef.current) clearTimeout(saveTimerRef.current)
        saveTimerRef.current = setTimeout(() => {
          saveSandboxFile({
            path: targetPath,
            content: nextCode,
            open_in_editor: true,
          }).catch((err) => {
            console.debug("[useCodeSandbox] Error guardando archivo en DB:", err)
          })
        }, 450)
      }
    },
    [enabled, persistLocalSnapshot]
  )

  const selectFile = useCallback(
    (path) => {
      if (!path || !filesRef.current[path]) return
      setActiveFilePath(path)
      setActiveTabState("editor")
      const nextTabs = openTabsRef.current.includes(path)
        ? openTabsRef.current
        : [...openTabsRef.current, path]
      setOpenTabs(nextTabs)
      persistLocalSnapshot({ activeFilePath: path, openTabs: nextTabs, activeTab: "editor" })
      syncWorkspaceStateToDb({ active_file_path: path, open_tabs: nextTabs, active_tab: "editor" })
    },
    [persistLocalSnapshot, syncWorkspaceStateToDb]
  )

  const closeFileTab = useCallback(
    (path) => {
      const remaining = openTabsRef.current.filter((p) => p !== path)
      if (remaining.length === 0) return
      setOpenTabs(remaining)
      const nextActive = activeFilePathRef.current === path ? remaining[remaining.length - 1] : activeFilePathRef.current
      setActiveFilePath(nextActive)
      persistLocalSnapshot({ openTabs: remaining, activeFilePath: nextActive })
      syncWorkspaceStateToDb({ open_tabs: remaining, active_file_path: nextActive })
    },
    [persistLocalSnapshot, syncWorkspaceStateToDb]
  )

  const createFile = useCallback(
    async (rawPath, initialContent = "") => {
      const clean = String(rawPath || "")
        .trim()
        .replace(/\\/g, "/")
        .replace(/^\/+|\/+$/g, "")
      if (!clean) return false
      const defaultContent =
        initialContent ||
        (clean.endsWith(".py")
          ? `# ${clean}\nfrom synapse_ctx import df, MARKET_CONTEXT, SETUP_PARAMETERS\n`
          : "")
      const fileObj = {
        path: clean,
        content: defaultContent,
        language: inferLanguage(clean),
        last_modified_by: "user",
      }
      const nextFiles = { ...filesRef.current, [clean]: fileObj }
      const nextTabs = openTabsRef.current.includes(clean)
        ? openTabsRef.current
        : [...openTabsRef.current, clean]
      setFiles(nextFiles)
      setOpenTabs(nextTabs)
      setActiveFilePath(clean)
      setActiveTabState("editor")
      persistLocalSnapshot({ files: nextFiles, openTabs: nextTabs, activeFilePath: clean, activeTab: "editor" })

      if (enabled && hydratedFromDbRef.current) {
        try {
          await saveSandboxFile({ path: clean, content: defaultContent, open_in_editor: true })
        } catch (err) {
          console.warn("[useCodeSandbox] Error creando archivo en DB:", err)
        }
      }
      return true
    },
    [enabled, persistLocalSnapshot]
  )

  const renameFile = useCallback(
    async (oldPath, newPath) => {
      const cleanNew = String(newPath || "")
        .trim()
        .replace(/\\/g, "/")
        .replace(/^\/+|\/+$/g, "")
      if (!oldPath || !cleanNew || oldPath === cleanNew || !filesRef.current[oldPath]) return false
      if (filesRef.current[cleanNew]) return false

      const nextFiles = { ...filesRef.current }
      const existing = nextFiles[oldPath]
      delete nextFiles[oldPath]
      nextFiles[cleanNew] = {
        ...existing,
        path: cleanNew,
        language: inferLanguage(cleanNew),
      }
      const nextTabs = openTabsRef.current.map((p) => (p === oldPath ? cleanNew : p))
      const nextActive = activeFilePathRef.current === oldPath ? cleanNew : activeFilePathRef.current
      const nextEntry = entrypointPathRef.current === oldPath ? cleanNew : entrypointPathRef.current

      setFiles(nextFiles)
      setOpenTabs(nextTabs)
      setActiveFilePath(nextActive)
      setEntrypointPath(nextEntry)
      persistLocalSnapshot({
        files: nextFiles,
        openTabs: nextTabs,
        activeFilePath: nextActive,
        entrypointPath: nextEntry,
      })

      if (enabled && hydratedFromDbRef.current) {
        try {
          await renameSandboxFile(oldPath, cleanNew)
        } catch (err) {
          console.warn("[useCodeSandbox] Error renombrando archivo en DB:", err)
        }
      }
      return true
    },
    [enabled, persistLocalSnapshot]
  )

  const deleteFile = useCallback(
    async (path) => {
      const allPaths = Object.keys(filesRef.current)
      if (allPaths.length <= 1 || !filesRef.current[path]) return false

      const nextFiles = { ...filesRef.current }
      delete nextFiles[path]
      const remainingPaths = Object.keys(nextFiles).sort()
      const fallback = nextFiles["main.py"] ? "main.py" : remainingPaths[0]
      let nextTabs = openTabsRef.current.filter((p) => p !== path && nextFiles[p])
      if (nextTabs.length === 0) nextTabs = [fallback]
      const nextActive = activeFilePathRef.current === path ? nextTabs[0] : activeFilePathRef.current
      const nextEntry = entrypointPathRef.current === path ? fallback : entrypointPathRef.current

      setFiles(nextFiles)
      setOpenTabs(nextTabs)
      setActiveFilePath(nextActive)
      setEntrypointPath(nextEntry)
      persistLocalSnapshot({
        files: nextFiles,
        openTabs: nextTabs,
        activeFilePath: nextActive,
        entrypointPath: nextEntry,
      })

      if (enabled && hydratedFromDbRef.current) {
        try {
          await deleteSandboxFile(path)
        } catch (err) {
          console.warn("[useCodeSandbox] Error eliminando archivo en DB:", err)
        }
      }
      return true
    },
    [enabled, persistLocalSnapshot]
  )

  const setEntrypoint = useCallback(
    (path) => {
      if (!path || !filesRef.current[path]) return
      setEntrypointPath(path)
      persistLocalSnapshot({ entrypointPath: path })
      syncWorkspaceStateToDb({ entrypoint_path: path })
    },
    [persistLocalSnapshot, syncWorkspaceStateToDb]
  )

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

    return () => {
      isMounted = false
    }
  }, [enabled, templates.length, libraries.length])

  const stopExecution = useCallback(async () => {
    const rid = activeRunId
    runAbortRef.current?.abort()
    if (rid) {
      stopSandboxRun(rid).catch(() => {})
    }
    setIsRunning(false)
    setActiveRunId(null)
  }, [activeRunId])

  const runCode = useCallback(
    async (customCode, { timeout = null, entrypoint = null } = {}) => {
      const targetEntry = entrypoint || entrypointPathRef.current || activeFilePathRef.current || "main.py"
      const filesMap = {}
      Object.entries(filesRef.current).forEach(([p, f]) => {
        filesMap[p] = f.content
      })
      if (typeof customCode === "string" && customCode.trim()) {
        filesMap[targetEntry] = customCode
      }
      const codeToRun = filesMap[targetEntry] || ""
      if (!codeToRun.trim()) return

      const generatedRunId =
        typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
          ? crypto.randomUUID()
          : `run_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`

      runAbortRef.current?.abort()
      const controller = new AbortController()
      runAbortRef.current = controller

      setIsRunning(true)
      setActiveRunId(generatedRunId)
      setOutput({
        success: true,
        stdout: "",
        stderr: "",
        metrics: {},
        charts: null,
        entrypoint: targetEntry,
        streaming: true,
      })
      setActiveTabState("terminal")

      const payload = {
        code: codeToRun,
        files: filesMap,
        entrypoint: targetEntry,
        run_id: generatedRunId,
        symbol,
        interval,
        market,
        provider,
        ...(timeout ? { timeout } : {}),
        ...(backtestDataset?.dataset_id ? { backtest_dataset_id: backtestDataset.dataset_id } : {}),
      }

      try {
        let finalResult = null
        try {
          finalResult = await runSandboxCodeStream(payload, {
            signal: controller.signal,
            onOutput: (streamName, chunk) => {
              setOutput((prev) => {
                const base = prev || { stdout: "", stderr: "", metrics: {}, charts: null }
                return {
                  ...base,
                  [streamName === "stderr" ? "stderr" : "stdout"]:
                    (base[streamName === "stderr" ? "stderr" : "stdout"] || "") + chunk,
                }
              })
            },
            onResult: (res) => {
              finalResult = res
            },
          })
        } catch (streamErr) {
          if (streamErr?.name === "AbortError") throw streamErr
          // Fallback al endpoint JSON directo si el entorno de test/proxy no soporta ReadableStream
          finalResult = await runSandboxCode(payload)
        }

        if (finalResult && typeof finalResult === "object") {
          if (finalResult.generated_files && typeof finalResult.generated_files === "object") {
            const nextFiles = { ...filesRef.current }
            Object.entries(finalResult.generated_files).forEach(([gp, gc]) => {
              if (typeof gc === "string") {
                nextFiles[gp] = {
                  path: gp,
                  content: gc,
                  language: inferLanguage(gp),
                  last_modified_by: "assistant",
                }
              }
            })
            setFiles(nextFiles)
          }
          setOutput(finalResult)
          persistLocalSnapshot({ output: finalResult, activeTab: "terminal" })
        }
      } catch (err) {
        if (err?.name === "AbortError") {
          setOutput((prev) => ({
            ...(prev || {}),
            success: false,
            stderr: ((prev?.stderr || "") + "\nEjecución detenida por el usuario.").trim(),
            cancelled: true,
          }))
        } else {
          setOutput({
            success: false,
            stdout: "",
            stderr: err?.message || "Error de red al ejecutar en el sandbox.",
            execution_time_ms: 0,
            metrics: {},
            error: String(err?.message || err),
          })
        }
      } finally {
        if (runAbortRef.current === controller) runAbortRef.current = null
        setIsRunning(false)
        setActiveRunId(null)
      }
    },
    [symbol, interval, market, provider, backtestDataset, persistLocalSnapshot]
  )

  const loadTemplate = useCallback(
    (templateId) => {
      const found = templates.find((t) => t.id === templateId)
      if (found && found.code) {
        setCode(found.code)
        setOutput(null)
      }
    },
    [templates, setCode]
  )

  const clearOutput = useCallback(() => {
    setOutput(null)
    persistLocalSnapshot({ output: null })
  }, [persistLocalSnapshot])

  /**
   * Aplica acciones y eventos streaming MCP (SSE `sandbox_action`, `sandbox_code_delta`,
   * `sandbox_exec_start`, `sandbox_output_delta`) en tiempo real.
   */
  const applyAgentAction = useCallback(
    (action) => {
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

      // 1. Streaming de inicio de escritura o foco de archivo
      if (action.action === "agent_start" || action.action === "focus_file") {
        if (typeof action.is_agent_writing === "boolean") {
          setIsAgentWriting(action.is_agent_writing)
        }
        if (action.path) {
          setWritingFilePath(action.path)
          setFiles((prev) => {
            if (prev[action.path]) return prev
            return {
              ...prev,
              [action.path]: {
                path: action.path,
                content: "",
                language: inferLanguage(action.path),
                last_modified_by: "assistant",
              },
            }
          })
          setOpenTabs((prev) => (prev.includes(action.path) ? prev : [...prev, action.path]))
          setActiveFilePath(action.path)
        }
        if (action.tab && ["terminal", "editor", "metrics"].includes(action.tab)) {
          setActiveTabState(action.tab)
        }
        return
      }

      // 2. Streaming de código token-a-token hacia el editor
      if (action.type === "sandbox_code_delta" || action.action === "code_delta") {
        const targetPath = action.path || activeFilePathRef.current || "main.py"
        setIsAgentWriting(true)
        setWritingFilePath(targetPath)
        setActiveTabState("editor")
        setActiveFilePath(targetPath)
        setOpenTabs((prev) => (prev.includes(targetPath) ? prev : [...prev, targetPath]))
        setFiles((prev) => ({
          ...prev,
          [targetPath]: {
            ...(prev[targetPath] || {}),
            path: targetPath,
            content: typeof action.code === "string" ? action.code : (prev[targetPath]?.content || ""),
            language: inferLanguage(targetPath),
            last_modified_by: "assistant",
          },
        }))
        return
      }

      // 3. Inicio de ejecución en vivo
      if (action.type === "sandbox_exec_start" || action.action === "exec_start") {
        setIsAgentWriting(false)
        setWritingFilePath(null)
        setIsRunning(true)
        setOutput({
          success: true,
          stdout: "",
          stderr: "",
          metrics: {},
          charts: null,
          entrypoint: action.entrypoint || entrypointPathRef.current || "main.py",
          streaming: true,
        })
        if (action.tab && ["terminal", "editor", "metrics"].includes(action.tab)) {
          setActiveTabState(action.tab)
        } else {
          setActiveTabState("terminal")
        }
        return
      }

      // 4. Líneas stdout/stderr en tiempo real durante ejecución MCP
      if (action.type === "sandbox_output_delta" || action.action === "output_delta") {
        const key = action.stream === "stderr" ? "stderr" : "stdout"
        const chunk = typeof action.chunk === "string" ? action.chunk : ""
        if (chunk) {
          setOutput((prev) => {
            const base = prev || { success: true, stdout: "", stderr: "", metrics: {}, charts: null }
            return {
              ...base,
              [key]: (base[key] || "") + chunk,
            }
          })
        }
        return
      }

      // 5. Eliminación o renombrado de archivo por Woody
      if (action.action === "delete_file" && action.deleted_path) {
        const delPath = action.deleted_path
        setFiles((prev) => {
          const next = { ...prev }
          delete next[delPath]
          return next
        })
        setOpenTabs((prev) => prev.filter((p) => p !== delPath))
        if (activeFilePathRef.current === delPath) {
          const remaining = Object.keys(filesRef.current).filter((p) => p !== delPath)
          if (remaining.length) setActiveFilePath(remaining[0])
        }
        return
      }

      if (action.action === "rename_file" && action.renamed_file) {
        const { old_path: oldP, new_path: newP } = action.renamed_file
        if (oldP && newP) {
          setFiles((prev) => {
            if (!prev[oldP]) return prev
            const next = { ...prev }
            next[newP] = { ...next[oldP], path: newP, language: inferLanguage(newP) }
            delete next[oldP]
            return next
          })
          setOpenTabs((prev) => prev.map((p) => (p === oldP ? newP : p)))
          if (activeFilePathRef.current === oldP) setActiveFilePath(newP)
          if (entrypointPathRef.current === oldP) setEntrypointPath(newP)
        }
        return
      }

      // 6. Finalización de escritura / ejecución / carga de plantilla
      setIsAgentWriting(false)
      setWritingFilePath(null)

      let nextFilesSnapshot = filesRef.current
      const targetPath = action.path || action.entrypoint || activeFilePathRef.current || "main.py"

      if (action.file && typeof action.file === "object" && action.file.path) {
        const fobj = action.file
        nextFilesSnapshot = {
          ...nextFilesSnapshot,
          [fobj.path]: {
            path: fobj.path,
            content: typeof fobj.content === "string" ? fobj.content : "",
            language: fobj.language || inferLanguage(fobj.path),
            last_modified_by: fobj.last_modified_by || "assistant",
          },
        }
        setFiles(nextFilesSnapshot)
        setOpenTabs((prev) => (prev.includes(fobj.path) ? prev : [...prev, fobj.path]))
        setActiveFilePath(fobj.path)
      } else if (typeof action.code === "string" && action.code.length > 0) {
        nextFilesSnapshot = {
          ...nextFilesSnapshot,
          [targetPath]: {
            ...(nextFilesSnapshot[targetPath] || {}),
            path: targetPath,
            content: action.code,
            language: inferLanguage(targetPath),
            last_modified_by: "assistant",
          },
        }
        setFiles(nextFilesSnapshot)
        setOpenTabs((prev) => (prev.includes(targetPath) ? prev : [...prev, targetPath]))
        setActiveFilePath(targetPath)
      }

      if (action.generated_files && typeof action.generated_files === "object") {
        const merged = { ...nextFilesSnapshot }
        Object.entries(action.generated_files).forEach(([gp, gc]) => {
          if (typeof gc === "string") {
            merged[gp] = {
              path: gp,
              content: gc,
              language: inferLanguage(gp),
              last_modified_by: "assistant",
            }
          }
        })
        nextFilesSnapshot = merged
        setFiles(merged)
      }

      if (typeof action.entrypoint === "string" && action.entrypoint.trim()) {
        setEntrypointPath(action.entrypoint.trim())
      }

      if (action.output && typeof action.output === "object") {
        setIsRunning(false)
        setOutput(action.output)
      }

      if (action.tab && ["terminal", "editor", "metrics"].includes(action.tab)) {
        setActiveTabState(action.tab)
      }

      persistLocalSnapshot({
        files: nextFilesSnapshot,
        activeFilePath: action.file?.path || (action.code ? targetPath : activeFilePathRef.current),
        entrypointPath: action.entrypoint || entrypointPathRef.current,
        activeTab: action.tab,
        output: action.output,
      })
    },
    [persistLocalSnapshot]
  )

  const fileList = useMemo(
    () =>
      Object.values(files).sort((a, b) => a.path.localeCompare(b.path)),
    [files]
  )

  return {
    code,
    setCode,
    files,
    fileList,
    openTabs,
    activeFilePath,
    entrypointPath,
    isExplorerOpen,
    setIsExplorerOpen,
    selectFile,
    closeFileTab,
    createFile,
    renameFile,
    deleteFile,
    setEntrypoint,
    isRunning,
    activeRunId,
    isAgentWriting,
    writingFilePath,
    activeTab,
    setActiveTab,
    output,
    templates,
    libraries,
    librariesSummary,
    isLibrariesMenuOpen,
    setIsLibrariesMenuOpen,
    backtestDataset,
    workspaceLoaded,
    runCode,
    stopExecution,
    loadTemplate,
    clearOutput,
    applyAgentAction,
  }
}
