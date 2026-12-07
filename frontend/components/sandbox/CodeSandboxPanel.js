"use client"

import React from "react"
import { Terminal, Code2, BarChart3, X, Play, Loader2, Sparkles, Cpu } from "lucide-react"
import TerminalViewer from "./TerminalViewer"
import CodeEditorViewer from "./CodeEditorViewer"
import MetricsVisualizer from "./MetricsVisualizer"

export default function CodeSandboxPanel({
  sandbox,
  symbol = "BTC/USDT",
  interval = "15m",
  onClose,
}) {
  const {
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
  } = sandbox

  const metricsCount = output?.metrics ? Object.keys(output.metrics).length : 0
  const hasCharts = Boolean(output?.charts?.equity?.length || output?.charts?.candles?.close?.length)

  return (
    <div className="sandbox-panel-enter flex flex-col h-full w-full min-w-0 min-h-0 bg-[#050b0f] border-t lg:border-t-0 lg:border-l border-emerald-500/20 select-none overflow-hidden font-sans">
      {/* 1. Header del Sandbox */}
      <div className="px-3 sm:px-4 py-2.5 sm:py-3 bg-[#07131a] border-b border-emerald-500/20 flex items-center justify-between gap-2 flex-shrink-0 min-w-0">
        <div className="flex items-center gap-2 sm:gap-2.5 min-w-0 flex-1">
          <div className="w-7 h-7 rounded-lg bg-emerald-950/60 border border-emerald-500/40 flex items-center justify-center text-[#00f5c4] flex-shrink-0">
            <Cpu className="w-4 h-4" />
          </div>
          <div className="flex flex-col min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-1.5 sm:gap-2 min-w-0">
              <span className="text-white font-mono font-bold text-xs tracking-wider whitespace-nowrap">
                QUANT SANDBOX
              </span>
              <span className="px-1.5 py-0.5 rounded text-[10px] font-mono bg-emerald-500/10 text-emerald-300 border border-emerald-500/30 whitespace-nowrap">
                {symbol} • {interval}
              </span>
              {backtestDataset && (
                <span
                  className="px-1.5 py-0.5 rounded text-[10px] font-mono bg-cyan-500/15 text-cyan-300 border border-cyan-500/35 truncate max-w-[160px] sm:max-w-[190px]"
                  title={`Dataset histórico cargado (${backtestDataset.start_utc || ""} → ${backtestDataset.end_utc || ""} | Order Flow: ${backtestDataset.order_flow_source || "proxy"})`}
                >
                  {backtestDataset.days_covered || backtestDataset.days_requested}D · {(backtestDataset.candles_count || 0).toLocaleString()} velas
                </span>
              )}
            </div>
            <div className="flex items-center gap-1.5 text-[10px] text-slate-400 font-mono min-w-0">
              <span
                className={`w-1.5 h-1.5 rounded-full flex-shrink-0 ${
                  isAgentWriting
                    ? "bg-[#00f5c4] animate-ping"
                    : isRunning
                      ? "bg-cyan-400 animate-ping"
                      : "bg-emerald-400"
                }`}
              />
              <span className="truncate">
                {isAgentWriting
                  ? "WOODY ESCRIBIENDO CÓDIGO..."
                  : isRunning
                    ? "EJECUTANDO SCRIPT..."
                    : "ENTORNO ACTIVO"}
              </span>
            </div>
          </div>
        </div>

        <button
          onClick={onClose}
          className="p-1 hover:bg-emerald-500/10 rounded text-slate-400 hover:text-slate-200 transition-colors flex-shrink-0"
          title="Ocultar Sandbox"
        >
          <X className="w-4 h-4" />
        </button>
      </div>

      {/* 2. Pestañas de Navegación */}
      <div className="flex items-center px-2.5 sm:px-3 py-1.5 bg-[#060e13] border-b border-emerald-500/15 gap-1 text-xs font-mono flex-shrink-0 min-w-0 overflow-x-auto scrollbar-hidden">
        <button
          onClick={() => setActiveTab("terminal")}
          className={`flex items-center gap-1.5 px-2.5 sm:px-3 py-1 rounded transition-colors whitespace-nowrap flex-shrink-0 ${
            activeTab === "terminal"
              ? "bg-emerald-500/20 text-[#00f5c4] border border-emerald-500/40 font-semibold"
              : "text-slate-400 hover:text-slate-200 hover:bg-emerald-500/5"
          }`}
        >
          <Terminal className="w-3.5 h-3.5" />
          <span>Terminal</span>
        </button>

        <button
          onClick={() => setActiveTab("editor")}
          className={`flex items-center gap-1.5 px-2.5 sm:px-3 py-1 rounded transition-colors whitespace-nowrap flex-shrink-0 ${
            activeTab === "editor"
              ? "bg-emerald-500/20 text-[#00f5c4] border border-emerald-500/40 font-semibold"
              : "text-slate-400 hover:text-slate-200 hover:bg-emerald-500/5"
          }`}
        >
          <Code2 className="w-3.5 h-3.5" />
          <span>Editor Python</span>
        </button>

        <button
          onClick={() => setActiveTab("metrics")}
          className={`flex items-center gap-1.5 px-2.5 sm:px-3 py-1 rounded transition-colors whitespace-nowrap flex-shrink-0 ${
            activeTab === "metrics"
              ? "bg-emerald-500/20 text-[#00f5c4] border border-emerald-500/40 font-semibold"
              : "text-slate-400 hover:text-slate-200 hover:bg-emerald-500/5"
          }`}
        >
          <BarChart3 className="w-3.5 h-3.5" />
          <span>{hasCharts ? "Resultados" : "Métricas"}</span>
          {hasCharts && (
            <span className="px-1 py-0.2 bg-cyan-400/15 text-cyan-300 rounded text-[9px] font-bold">
              CHARTS
            </span>
          )}
          {metricsCount > 0 && (
            <span className="px-1 py-0.2 bg-[#00f5c4]/20 text-[#00f5c4] rounded-full text-[9px] font-bold">
              {metricsCount}
            </span>
          )}
        </button>
      </div>

      {/* 3. Contenedor de la Vista Activa */}
      <div className="flex-1 min-h-0 min-w-0 p-2 sm:p-3 overflow-hidden">
        <div key={activeTab} className="sandbox-tab-fade h-full min-h-0 min-w-0">
          {activeTab === "terminal" && (
            <TerminalViewer
              output={output}
              isRunning={isRunning}
              onClear={clearOutput}
              symbol={symbol}
              interval={interval}
            />
          )}
          {activeTab === "editor" && (
            <CodeEditorViewer
              code={code}
              setCode={setCode}
              onRun={runCode}
              isRunning={isRunning}
              isAgentWriting={isAgentWriting}
              templates={templates}
              onLoadTemplate={loadTemplate}
              libraries={libraries}
              librariesSummary={librariesSummary}
              isLibrariesMenuOpen={isLibrariesMenuOpen}
              setIsLibrariesMenuOpen={setIsLibrariesMenuOpen}
            />
          )}
          {activeTab === "metrics" && <MetricsVisualizer metrics={output?.metrics} charts={output?.charts} />}
        </div>
      </div>
    </div>
  )
}
