"use client"

import React, { useState, useMemo, useRef, useEffect } from "react"
import { Play, Copy, Check, Code2, Loader2, Sparkles } from "lucide-react"

const PYTHON_KEYWORDS = new Set([
  "import", "from", "as", "def", "class", "return", "if", "elif", "else",
  "for", "in", "while", "break", "continue", "try", "except", "finally",
  "with", "and", "or", "not", "is", "pass", "raise", "assert", "yield",
  "lambda", "global", "nonlocal", "del", "async", "await",
])

const PYTHON_CONSTANTS = new Set(["None", "True", "False", "self", "cls"])

const PYTHON_BUILTINS = new Set([
  "print", "len", "range", "sum", "min", "max", "abs", "round",
  "enumerate", "zip", "sorted", "reversed", "any", "all", "map", "filter",
  "list", "dict", "set", "tuple", "float", "int", "str", "bool",
  "isinstance", "hasattr", "getattr", "open", "type",
  "pd", "np", "df", "MARKET_CONTEXT",
])

// Tokenizador Python de una sola pasada (seguro contra XSS, sin innerHTML)
const PY_TOKEN_RE =
  /(#[^\n]*)|([frbuFRBU]{0,2}(?:"""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'))|(@[A-Za-z_][A-Za-z0-9_.]*)|(\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b)|([A-Za-z_][A-Za-z0-9_]*(?=\s*\())|(\b[A-Za-z_][A-Za-z0-9_]*\b)|([=+\-*/<>!%&|^~]+)|([()[\]{}.,:;])/g

function highlightPythonCode(text) {
  if (!text) return null
  const nodes = []
  let lastIndex = 0
  let match

  PY_TOKEN_RE.lastIndex = 0
  while ((match = PY_TOKEN_RE.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index))
    }

    const [
      full,
      comment,
      strLit,
      decorator,
      numberLit,
      funcCall,
      ident,
      operator,
      punct,
    ] = match

    let colorClass = null
    if (comment) {
      colorClass = "text-[#6A9955] italic"
    } else if (strLit) {
      colorClass = "text-[#CE9178]"
    } else if (decorator) {
      colorClass = "text-[#DCDCAA]"
    } else if (numberLit) {
      colorClass = "text-[#B5CEA8]"
    } else if (funcCall) {
      if (PYTHON_KEYWORDS.has(funcCall)) {
        colorClass = "text-[#C586C0] font-semibold"
      } else if (PYTHON_BUILTINS.has(funcCall)) {
        colorClass = "text-[#4EC9B0]"
      } else {
        colorClass = "text-[#DCDCAA]"
      }
    } else if (ident) {
      if (PYTHON_KEYWORDS.has(ident)) {
        colorClass =
          ident === "def" || ident === "class"
            ? "text-[#569CD6] font-semibold"
            : "text-[#C586C0] font-semibold"
      } else if (PYTHON_CONSTANTS.has(ident)) {
        colorClass = "text-[#569CD6] font-semibold"
      } else if (PYTHON_BUILTINS.has(ident)) {
        colorClass = "text-[#4EC9B0]"
      } else {
        colorClass = "text-[#9CDCFE]"
      }
    } else if (operator) {
      colorClass = "text-[#D4D4D4]"
    } else if (punct) {
      colorClass = "text-slate-400"
    }

    if (colorClass) {
      nodes.push(
        <span key={match.index} className={colorClass}>
          {full}
        </span>
      )
    } else {
      nodes.push(full)
    }

    lastIndex = PY_TOKEN_RE.lastIndex
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex))
  }
  return nodes
}

export default function CodeEditorViewer({
  code,
  setCode,
  onRun,
  isRunning,
  isAgentWriting = false,
  templates = [],
  onLoadTemplate,
}) {
  const [copied, setCopied] = useState(false)
  const scrollContainerRef = useRef(null)
  const userPausedScrollRef = useRef(false)
  const lastLineCountRef = useRef(0)

  const handleCopy = () => {
    navigator.clipboard.writeText(code)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  const lineCount = code ? code.split("\n").length : 1
  const lineNumbers = useMemo(
    () => Array.from({ length: lineCount }, (_, i) => i + 1),
    [lineCount]
  )

  const highlightedCode = useMemo(() => highlightPythonCode(code), [code])

  // Reiniciar pausa de scroll cuando empieza una nueva escritura del agente
  useEffect(() => {
    if (isAgentWriting) {
      userPausedScrollRef.current = false
      lastLineCountRef.current = 0
    }
  }, [isAgentWriting])

  // Auto-scroll smooth siguiendo las líneas mientras Woody escribe el script
  useEffect(() => {
    const el = scrollContainerRef.current
    if (!el || !isAgentWriting || userPausedScrollRef.current) return
    if (lineCount !== lastLineCountRef.current) {
      lastLineCountRef.current = lineCount
      el.scrollTo({
        top: el.scrollHeight,
        behavior: "smooth",
      })
    }
  }, [code, lineCount, isAgentWriting])

  const handleEditorScroll = () => {
    const el = scrollContainerRef.current
    if (!el || !isAgentWriting) return
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight
    userPausedScrollRef.current = distanceFromBottom > 60
  }

  return (
    <div className="flex flex-col h-full bg-[#050b0f] font-mono text-xs overflow-hidden rounded-lg border border-emerald-500/20">
      {/* Editor Control Bar */}
      <div className="flex items-center justify-between px-3 py-2 bg-[#09151c] border-b border-emerald-500/20 text-slate-300 gap-2 flex-wrap">
        <div className="flex items-center gap-2">
          <Code2 className="w-3.5 h-3.5 text-[#00f5c4]" />
          <span className="text-[#00f5c4] font-semibold tracking-wide">PYTHON SCRIPT</span>

          {isAgentWriting && (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] bg-emerald-500/15 text-[#00f5c4] border border-[#00f5c4]/40 animate-pulse">
              <Sparkles className="w-2.5 h-2.5" />
              Escribiendo...
            </span>
          )}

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
            disabled={isRunning || isAgentWriting}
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

      {/* Viewport unificado con scroll funcional pero scrollbar oculto */}
      <div
        ref={scrollContainerRef}
        onScroll={handleEditorScroll}
        className="flex-1 overflow-auto scrollbar-hidden scroll-smooth relative"
      >
        <div className="flex min-h-full min-w-full w-max">
          {/* Numeración de líneas alineada con el scroll del código */}
          <div className="w-10 py-3 bg-[#070e13] border-r border-emerald-500/10 text-slate-600 select-none text-right pr-2.5 font-mono text-[11px] leading-[1.625rem] sticky left-0 z-10 flex-shrink-0">
            {lineNumbers.map((num) => (
              <div key={num}>{num}</div>
            ))}
          </div>

          {/* Capas superpuestas: Syntax Highlighter (<pre>) + Textarea interactivo */}
          <div className="relative flex-1 min-w-[320px] min-h-full">
            <pre
              aria-hidden="true"
              className="m-0 p-3 font-mono text-xs leading-[1.625rem] whitespace-pre text-[#D4D4D4] pointer-events-none select-none min-h-full"
            >
              {highlightedCode || (
                <span className="text-slate-600"># Escribe aquí el código de Python...</span>
              )}
              {isAgentWriting && (
                <span className="inline-block w-1.5 h-3.5 ml-0.5 bg-[#00f5c4] align-middle animate-pulse shadow-[0_0_8px_#00f5c4]" />
              )}
            </pre>

            <textarea
              value={code}
              onChange={(e) => setCode(e.target.value)}
              spellCheck={false}
              wrap="off"
              autoCapitalize="off"
              autoComplete="off"
              autoCorrect="off"
              className="absolute inset-0 w-full h-full m-0 p-3 bg-transparent text-transparent caret-[#00f5c4] font-mono text-xs leading-[1.625rem] whitespace-pre resize-none outline-none overflow-hidden selection:bg-emerald-500/30"
              aria-label="Editor de código Python"
            />
          </div>
        </div>
      </div>
    </div>
  )
}
