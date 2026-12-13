"use client"

import React, { useMemo, useState, useEffect, useRef } from "react"
import {
  Terminal,
  Copy,
  Check,
  Trash2,
  Clock,
  CheckCircle2,
  AlertCircle,
  Loader2,
  WrapText,
  AlignLeft,
  Square,
} from "lucide-react"
import TerminalOutputLine from "./TerminalOutputLine"

function splitTerminalLines(text) {
  if (typeof text !== "string" || !text.length) return []
  return text.replace(/\r\n/g, "\n").split("\n")
}

export default function TerminalViewer({
  output,
  isRunning,
  onClear,
  onStop,
  entrypointPath = "main.py",
  symbol = "BTC/USDT",
  interval = "15m",
}) {
  const [copied, setCopied] = useState(false)
  const [wrapMode, setWrapMode] = useState(false)
  const bodyRef = useRef(null)

  const stdoutLines = useMemo(() => splitTerminalLines(output?.stdout), [output?.stdout])
  const stderrLines = useMemo(() => splitTerminalLines(output?.stderr), [output?.stderr])
  const metricsCount = output?.metrics ? Object.keys(output.metrics).length : 0
  const effectiveEntry = output?.entrypoint || entrypointPath || "main.py"

  useEffect(() => {
    if (isRunning && bodyRef.current) {
      bodyRef.current.scrollTop = bodyRef.current.scrollHeight
    }
  }, [isRunning, output?.stdout, output?.stderr])

  const handleCopy = () => {
    if (!output) return
    const text = [output.stdout, output.stderr].filter(Boolean).join("\n")
    if (!text) return
    navigator.clipboard.writeText(text)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  const isTimeout = Boolean(
    output &&
      !output.success &&
      typeof output.error === "string" &&
      output.error.toLowerCase().includes("timeout")
  )

  return (
    <div className="flex flex-col h-full bg-[#04090d] font-mono text-xs select-text overflow-hidden rounded-lg border border-emerald-500/20 shadow-inner">
      {/* Linux TTY Top Chrome */}
      <div className="flex items-center justify-between px-3 py-2 bg-[#08131a] border-b border-emerald-500/20 text-slate-400 gap-2 flex-wrap">
        <div className="flex items-center gap-2 min-w-0">
          <div className="hidden sm:flex items-center gap-1 mr-1">
            <span className="w-2 h-2 rounded-full bg-rose-500/60" />
            <span className="w-2 h-2 rounded-full bg-amber-400/60" />
            <span className="w-2 h-2 rounded-full bg-emerald-400/70" />
          </div>
          <Terminal className="w-3.5 h-3.5 text-[#00f5c4] flex-shrink-0" />
          <span className="text-[#00f5c4] font-semibold tracking-wide truncate">
            tty0 · bash
          </span>

          {!isRunning && output && !output.streaming && (
            <span
              className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-semibold ${
                output.success
                  ? "bg-emerald-500/10 text-emerald-400 border border-emerald-500/30"
                  : isTimeout
                    ? "bg-amber-500/10 text-amber-300 border border-amber-500/30"
                    : "bg-rose-500/10 text-rose-400 border border-rose-500/30"
              }`}
            >
              {output.success ? (
                <CheckCircle2 className="w-2.5 h-2.5" />
              ) : (
                <AlertCircle className="w-2.5 h-2.5" />
              )}
              {output.success ? "EXIT 0" : output.cancelled ? "STOPPED" : isTimeout ? "TIMEOUT" : "EXIT 1"}
            </span>
          )}

          {isRunning && (
            <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-semibold bg-cyan-500/15 text-cyan-300 border border-cyan-500/30 animate-pulse">
              <Loader2 className="w-2.5 h-2.5 animate-spin" />
              RUNNING
            </span>
          )}

          {output?.execution_time_ms !== undefined && (
            <span className="inline-flex items-center gap-1 text-[10px] text-slate-400">
              <Clock className="w-2.5 h-2.5 text-cyan-400/70" />
              {output.execution_time_ms}ms
            </span>
          )}
        </div>

        <div className="flex items-center gap-1.5">
          {isRunning && onStop && (
            <button
              type="button"
              onClick={onStop}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded border text-[10px] bg-rose-500/20 text-rose-300 border-rose-500/40 hover:bg-rose-500/30 transition-colors"
              title="Detener ejecución"
            >
              <Square className="w-2.5 h-2.5 fill-current" />
              <span>Detener</span>
            </button>
          )}

          <button
            type="button"
            onClick={() => setWrapMode((prev) => !prev)}
            className={`inline-flex items-center gap-1 px-2 py-0.5 rounded border text-[10px] transition-colors ${
              wrapMode
                ? "bg-emerald-500/15 text-[#00f5c4] border-emerald-500/40"
                : "bg-[#050b0f] text-slate-400 hover:text-slate-200 border-emerald-500/20"
            }`}
            title={
              wrapMode
                ? "Modo Wrap activo (dobla líneas largas)"
                : "Modo Scroll-X activo (conserva tablas alineadas)"
            }
          >
            {wrapMode ? <WrapText className="w-3 h-3" /> : <AlignLeft className="w-3 h-3" />}
            <span>{wrapMode ? "Wrap" : "Scroll-X"}</span>
          </button>

          <button
            type="button"
            onClick={handleCopy}
            disabled={!output}
            className="p-1 hover:bg-emerald-500/10 rounded text-slate-400 hover:text-emerald-300 transition-colors disabled:opacity-30"
            title="Copiar salida completa"
          >
            {copied ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
          </button>

          <button
            type="button"
            onClick={onClear}
            disabled={!output && !isRunning}
            className="p-1 hover:bg-rose-500/10 rounded text-slate-400 hover:text-rose-300 transition-colors disabled:opacity-30"
            title="Limpiar terminal"
          >
            <Trash2 className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* Linux Console Stream Body */}
      <div
        ref={bodyRef}
        className={`flex-1 p-3 overflow-y-auto scrollbar-hidden scroll-smooth text-slate-200 ${
          wrapMode ? "overflow-x-hidden" : "overflow-x-auto"
        }`}
      >
        {/* Prompt PS1 */}
        <div className="mb-2.5 pb-1.5 border-b border-emerald-500/10 text-[11px] leading-relaxed whitespace-nowrap">
          <span className="text-[#00f5c4] font-semibold">woody@synapse</span>
          <span className="text-slate-500">:</span>
          <span className="text-cyan-400">~/quant-sandbox</span>{" "}
          <span className="text-amber-300/90">({symbol}·{interval})</span>
          <span className="text-slate-400"> $ </span>
          <span className="text-slate-200">python3 {effectiveEntry}</span>
        </div>

        {(output && (stdoutLines.length > 0 || stderrLines.length > 0)) ? (
          <div className={wrapMode ? "space-y-2 whitespace-pre-wrap break-words" : "space-y-2 whitespace-pre min-w-max"}>
            {stdoutLines.length > 0 && (
              <div className="space-y-0.5">
                {stdoutLines.map((line, idx) => (
                  <TerminalOutputLine key={`out-${idx}`} line={line} stream="stdout" />
                ))}
              </div>
            )}

            {stderrLines.length > 0 && (
              <div className="mt-2 bg-rose-950/25 p-2.5 rounded border border-rose-500/25 space-y-0.5">
                <div className="text-[10px] uppercase tracking-wider text-rose-400 font-bold mb-1">
                  stderr / traceback
                </div>
                {stderrLines.map((line, idx) => (
                  <TerminalOutputLine key={`err-${idx}`} line={line} stream="stderr" />
                ))}
              </div>
            )}

            {isRunning && (
              <div className="flex items-center gap-2 text-emerald-400 animate-pulse pt-1">
                <Loader2 className="w-3.5 h-3.5 animate-spin text-[#00f5c4]" />
                <span className="text-[11px]">Streaming en vivo...</span>
              </div>
            )}
          </div>
        ) : isRunning ? (
          <div className="flex items-center gap-2 text-emerald-400 animate-pulse py-3">
            <Loader2 className="w-4 h-4 animate-spin text-[#00f5c4]" />
            <span>Ejecutando proceso Python en sandbox modular (sin límite de tiempo)...</span>
          </div>
        ) : output ? (
          <span className="text-slate-500 italic">
            Proceso terminado sin salida en stdout ni stderr.
          </span>
        ) : (
          <div className="py-8 text-center text-slate-500 space-y-2 whitespace-normal">
            <p className="text-slate-400 font-medium">TTY listo para ejecución cuantitativa.</p>
            <p className="text-[11px] text-slate-600 max-w-sm mx-auto">
              Presiona <span className="text-[#00f5c4] font-semibold">Ejecutar</span> o pide a Woody que diseñe módulos y backtests sobre{" "}
              <span className="text-cyan-300">{symbol}</span>.
            </p>
          </div>
        )}
      </div>

      {/* Tmux-style Bottom Statusline */}
      <div className="px-3 py-1 bg-[#071118] border-t border-emerald-500/15 flex items-center justify-between text-[10px] text-slate-500">
        <div className="flex items-center gap-2">
          <span className="px-1.5 py-0.2 rounded bg-emerald-500/15 text-[#00f5c4] font-semibold">
            [quant-sandbox]
          </span>
          <span>UTF-8</span>
          <span>·</span>
          <span>{stdoutLines.length} líneas stdout</span>
        </div>
        <div className="flex items-center gap-2">
          <span>{metricsCount} KPIs</span>
          <span>·</span>
          <span className="text-cyan-300/80">{wrapMode ? "WRAP" : "SCROLL-X"}</span>
        </div>
      </div>
    </div>
  )
}
