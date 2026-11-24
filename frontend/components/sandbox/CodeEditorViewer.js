"use client"

import React, { useState } from "react"
import { Play, RotateCcw, Copy, Check, Code2, Loader2, Sparkles } from "lucide-react"

export default function CodeEditorViewer({
  code,
  setCode,
  onRun,
  isRunning,
  templates = [],
  onLoadTemplate,
}) {
  const [copied, setCopied] = useState(false)

  const handleCopy = () => {
    navigator.clipboard.writeText(code)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  // Contar líneas para numeración
  const lineCount = code ? code.split("\n").length : 1
  const lineNumbers = Array.from({ length: lineCount }, (_, i) => i + 1)

  return (
    <div className="flex flex-col h-full bg-[#050b0f] font-mono text-xs overflow-hidden rounded-lg border border-emerald-500/20">
      {/* Editor Control Bar */}
      <div className="flex items-center justify-between px-3 py-2 bg-[#09151c] border-b border-emerald-500/20 text-slate-300 gap-2 flex-wrap">
        <div className="flex items-center gap-2">
          <Code2 className="w-3.5 h-3.5 text-[#00f5c4]" />
          <span className="text-[#00f5c4] font-semibold tracking-wide">PYTHON SCRIPT</span>

          {templates && templates.length > 0 && (
            <select
              onChange={(e) => {
                if (e.target.value) onLoadTemplate(e.target.value)
              }}
              defaultValue=""
              className="bg-[#0e1c24] border border-emerald-500/30 text-emerald-300 text-[11px] rounded px-2 py-0.5 outline-none hover:border-emerald-500 transition-colors cursor-pointer"
            >
              <option value="" disabled>
                Cargar plantilla...
              </option>
              {templates.map((tpl) => (
                <option key={tpl.id} value={tpl.id}>
                  {tpl.name}
                </option>
              ))}
            </select>
          )}
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={handleCopy}
            className="p-1 hover:bg-emerald-500/10 rounded text-slate-400 hover:text-emerald-300 transition-colors"
            title="Copiar código"
          >
            {copied ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
          </button>

          <button
            onClick={() => onRun()}
            disabled={isRunning}
            className="flex items-center gap-1.5 px-3 py-1 bg-emerald-500/20 hover:bg-emerald-500/30 text-[#00f5c4] border border-emerald-500/50 rounded font-semibold text-xs shadow-[0_0_10px_rgba(0,245,196,0.15)] transition-all disabled:opacity-50"
          >
            {isRunning ? (
              <>
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                <span>Ejecutando...</span>
              </>
            ) : (
              <>
                <Play className="w-3.5 h-3.5 fill-[#00f5c4]" />
                <span>Ejecutar</span>
              </>
            )}
          </button>
        </div>
      </div>

      {/* Editor Main Canvas with Line Numbers */}
      <div className="flex-1 flex overflow-hidden relative">
        {/* Line Numbers Column */}
        <div className="w-9 py-3 bg-[#070e13] border-r border-emerald-500/10 text-slate-600 select-none text-right pr-2 font-mono text-[11px] leading-[1.625rem]">
          {lineNumbers.map((num) => (
            <div key={num}>{num}</div>
          ))}
        </div>

        {/* Text Area */}
        <textarea
          value={code}
          onChange={(e) => setCode(e.target.value)}
          spellCheck={false}
          className="flex-1 p-3 bg-transparent text-emerald-100 font-mono text-xs leading-[1.625rem] resize-none outline-none overflow-y-auto selection:bg-emerald-500/30"
          placeholder="# Escribe aquí el código de Python..."
        />
      </div>
    </div>
  )
}
