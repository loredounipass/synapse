"use client"

import React, { useState } from "react"
import { Terminal, Copy, Check, Trash2, Clock, CheckCircle2, AlertCircle, Loader2 } from "lucide-react"

export default function TerminalViewer({ output, isRunning, onClear }) {
  const [copied, setCopied] = useState(false)

  const handleCopy = () => {
    if (!output) return
    const text = [output.stdout, output.stderr].filter(Boolean).join("\n")
    if (!text) return
    navigator.clipboard.writeText(text)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  return (
    <div className="flex flex-col h-full bg-[#050b0f] font-mono text-xs select-text overflow-hidden rounded-lg border border-emerald-500/20">
      {/* Terminal Top Bar */}
      <div className="flex items-center justify-between px-3 py-2 bg-[#09151c] border-b border-emerald-500/20 text-slate-400">
        <div className="flex items-center gap-2">
          <Terminal className="w-3.5 h-3.5 text-[#00f5c4]" />
          <span className="text-[#00f5c4] font-semibold tracking-wide">CONSOLE / STDOUT</span>
          {output && (
            <span className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] ${
              output.success ? "bg-emerald-500/10 text-emerald-400 border border-emerald-500/30" : "bg-rose-500/10 text-rose-400 border border-rose-500/30"
            }`}>
              {output.success ? <CheckCircle2 className="w-2.5 h-2.5" /> : <AlertCircle className="w-2.5 h-2.5" />}
              {output.success ? "EXIT 0" : "ERROR"}
            </span>
          )}
          {output?.execution_time_ms !== undefined && (
            <span className="inline-flex items-center gap-1 text-[10px] text-slate-400">
              <Clock className="w-2.5 h-2.5" />
              {output.execution_time_ms}ms
            </span>
          )}
        </div>

        <div className="flex items-center gap-1.5">
          <button
            onClick={handleCopy}
            disabled={!output}
            className="p-1 hover:bg-emerald-500/10 rounded text-slate-400 hover:text-emerald-300 transition-colors disabled:opacity-30"
            title="Copiar salida"
          >
            {copied ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
          </button>
          <button
            onClick={onClear}
            disabled={!output && !isRunning}
            className="p-1 hover:bg-rose-500/10 rounded text-slate-400 hover:text-rose-300 transition-colors disabled:opacity-30"
            title="Limpiar terminal"
          >
            <Trash2 className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* Terminal Content Area */}
      <div className="flex-1 p-3 overflow-y-auto scrollbar-hidden scroll-smooth space-y-2 text-slate-200">
        {isRunning ? (
          <div className="flex items-center gap-2 text-emerald-400 animate-pulse py-4">
            <Loader2 className="w-4 h-4 animate-spin text-[#00f5c4]" />
            <span>Ejecutando algoritmo en sandbox aislado (timeout: 5.0s)...</span>
          </div>
        ) : output ? (
          <>
            {output.stdout && (
              <pre className="whitespace-pre-wrap text-emerald-300/90 leading-relaxed font-mono">
                {output.stdout}
              </pre>
            )}
            {output.stderr && (
              <pre className="whitespace-pre-wrap text-rose-400/90 leading-relaxed font-mono bg-rose-950/20 p-2 rounded border border-rose-500/20">
                {output.stderr}
              </pre>
            )}
            {!output.stdout && !output.stderr && (
              <span className="text-slate-500 italic">El script no emitió salida por stdout.</span>
            )}
          </>
        ) : (
          <div className="py-8 text-center text-slate-500 space-y-2">
            <p className="text-slate-400 font-medium">Terminal listo para ejecución.</p>
            <p className="text-[11px] text-slate-600 max-w-sm mx-auto">
              Presiona <span className="text-[#00f5c4] font-semibold">Ejecutar</span> para probar algoritmos de backtesting o cálculos de probabilidad sobre el activo actual.
            </p>
          </div>
        )}
      </div>
    </div>
  )
}
