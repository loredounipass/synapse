"use client"

import React, { useState, useMemo, useRef, useEffect, useLayoutEffect, useCallback } from "react"
import { Play, Copy, Check, Code2, Loader2, Sparkles, BookOpen } from "lucide-react"
import SandboxLibrariesMenu from "./SandboxLibrariesMenu"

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
  "pd", "np", "sp", "sm", "scipy", "sympy", "statsmodels", "sklearn", "ta", "df", "MARKET_CONTEXT",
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
  libraries = [],
  librariesSummary = null,
  isLibrariesMenuOpen = false,
  setIsLibrariesMenuOpen = null,
}) {
  const [copied, setCopied] = useState(false)
  const scrollContainerRef = useRef(null)
  const textareaRef = useRef(null)
  const autoScrollClearRafRef = useRef(null)
  const isAutoScrollingRef = useRef(false)
  const userPausedScrollRef = useRef(false)
  const lastScrollTopRef = useRef(0)

  const handleCopy = () => {
    navigator.clipboard.writeText(code)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  const installedLibsCount = useMemo(
    () => librariesSummary?.installed_count ?? libraries.filter((l) => l.installed).length,
    [librariesSummary, libraries]
  )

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
      const el = scrollContainerRef.current
      lastScrollTopRef.current = el ? el.scrollTop : 0
    }
  }, [isAgentWriting])

  // Auto-scroll síncrono post-commit (useLayoutEffect) sin cancelaciones rAF:
  // sigue cada línea que Woody escribe hasta el final sin detenerse, salvo que el usuario suba manualmente.
  useLayoutEffect(() => {
    const el = scrollContainerRef.current
    if (!el || !isAgentWriting || userPausedScrollRef.current) return
    if (el.scrollHeight <= el.clientHeight) return

    isAutoScrollingRef.current = true
    el.scrollTop = el.scrollHeight
    lastScrollTopRef.current = el.scrollTop

    if (autoScrollClearRafRef.current != null) {
      cancelAnimationFrame(autoScrollClearRafRef.current)
    }
    autoScrollClearRafRef.current = requestAnimationFrame(() => {
      autoScrollClearRafRef.current = null
      isAutoScrollingRef.current = false
    })
  }, [code, isAgentWriting])

  useEffect(() => {
    return () => {
      if (autoScrollClearRafRef.current != null) {
        cancelAnimationFrame(autoScrollClearRafRef.current)
      }
    }
  }, [])

  const handleEditorWheel = (e) => {
    const el = scrollContainerRef.current
    if (!el || !isAgentWriting) return
    if (e.deltaY < 0 && el.scrollHeight > el.clientHeight) {
      userPausedScrollRef.current = true
    }
  }

  const handleEditorScroll = () => {
    const el = scrollContainerRef.current
    if (!el || !isAgentWriting) return
    const currentTop = el.scrollTop
    const distanceFromBottom = el.scrollHeight - currentTop - el.clientHeight

    if (isAutoScrollingRef.current) {
      // Ignorar el evento scroll disparado por nuestro propio scrollTop = scrollHeight,
      // pero respetar si el usuario arrastró la barra hacia arriba explícitamente.
      if (currentTop < lastScrollTopRef.current - 4 && distanceFromBottom > 24) {
        userPausedScrollRef.current = true
      }
      lastScrollTopRef.current = currentTop
      return
    }

    if (currentTop < lastScrollTopRef.current - 2 && distanceFromBottom > 24) {
      userPausedScrollRef.current = true
    } else if (distanceFromBottom <= 24) {
      userPausedScrollRef.current = false
    }
    lastScrollTopRef.current = currentTop
  }

  const handleInsertLibrarySnippet = useCallback(
    (snippet) => {
      if (!snippet || typeof snippet !== "string") return
      const current = code || ""
      const existingLines = new Set(current.split("\n").map((l) => l.trim()))
      const missingLines = snippet
        .split("\n")
        .map((l) => l.trimEnd())
        .filter((l) => l.trim() && !existingLines.has(l.trim()))

      if (missingLines.length === 0) return

      const block = missingLines.join("\n")
      if (!current.trim()) {
        setCode(block + "\n")
        return
      }
      setCode(block + "\n" + current)
    },
    [code, setCode]
  )

  const handleKeyDown = (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault()
      if (!isRunning && !isAgentWriting) onRun()
      return
    }

    if (e.key !== "Tab") return
    e.preventDefault()

    const textarea = textareaRef.current
    if (!textarea) return
    const start = textarea.selectionStart
    const end = textarea.selectionEnd
    const value = code || ""

    if (e.shiftKey) {
      const lineStart = value.lastIndexOf("\n", start - 1) + 1
      const segment = value.slice(lineStart, end)
      let removedBeforeStart = 0
      const updated = segment
        .split("\n")
        .map((line, idx) => {
          const match = line.match(/^( {1,4}|\t)/)
          if (!match) return line
          if (idx === 0) {
            removedBeforeStart = Math.min(match[0].length, Math.max(0, start - lineStart))
          }
          return line.slice(match[0].length)
        })
        .join("\n")

      const nextCode = value.slice(0, lineStart) + updated + value.slice(end)
      setCode(nextCode)
      const delta = segment.length - updated.length
      requestAnimationFrame(() => {
        if (!textareaRef.current) return
        textareaRef.current.selectionStart = Math.max(lineStart, start - removedBeforeStart)
        textareaRef.current.selectionEnd = Math.max(lineStart, end - delta)
      })
      return
    }

    const nextCode = value.slice(0, start) + "    " + value.slice(end)
    setCode(nextCode)
    requestAnimationFrame(() => {
      if (!textareaRef.current) return
      textareaRef.current.selectionStart = start + 4
      textareaRef.current.selectionEnd = start + 4
    })
  }

  return (
    <div className="flex flex-col h-full bg-[#050b0f] font-mono text-xs overflow-hidden rounded-lg border border-emerald-500/20">
      {/* Editor Control Bar */}
      <div className="flex items-center justify-between px-3 py-2 bg-[#09151c] border-b border-emerald-500/20 text-slate-300 gap-2 flex-wrap">
        <div className="flex items-center gap-2 flex-shrink-0">
          <Code2 className="w-3.5 h-3.5 text-[#00f5c4]" />
          <span className="text-[#00f5c4] font-semibold tracking-wide whitespace-nowrap">PYTHON SCRIPT</span>

          {isAgentWriting && (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] bg-emerald-500/15 text-[#00f5c4] border border-[#00f5c4]/40 animate-pulse">
              <Sparkles className="w-2.5 h-2.5" />
              Escribiendo...
            </span>
          )}
        </div>

        <div className="flex items-center gap-1.5 flex-wrap">
          {templates && templates.length > 0 && (
            <select
              onChange={(e) => {
                if (e.target.value) onLoadTemplate(e.target.value)
              }}
              defaultValue=""
              title="Cargar plantilla cuantitativa"
              className="w-[124px] sm:w-[136px] truncate bg-[#0e1c24] border border-emerald-500/25 hover:border-emerald-500/45 text-emerald-300 text-[11px] font-mono rounded px-2 py-1 outline-none transition-colors cursor-pointer"
            >
              <option value="" disabled>
                Plantillas...
              </option>
              {templates.map((tpl) => (
                <option key={tpl.id} value={tpl.id}>
                  {tpl.name}
                </option>
              ))}
            </select>
          )}

          {libraries.length > 0 && setIsLibrariesMenuOpen && (
            <button
              type="button"
              onClick={() => setIsLibrariesMenuOpen((prev) => !prev)}
              className={`flex items-center gap-1.5 px-2.5 py-1 rounded border text-[11px] font-mono transition-colors ${
                isLibrariesMenuOpen
                  ? "bg-emerald-500/20 text-[#00f5c4] border-emerald-500/50"
                  : "bg-[#0e1c24] hover:border-emerald-500/45 text-emerald-300 border-emerald-500/25"
              }`}
              title="Abrir menú de librerías científicas y de backtesting"
            >
              <BookOpen className="w-3 h-3" />
              <span>Librerías</span>
              <span className="px-1 rounded bg-emerald-500/15 text-[#00f5c4] text-[9px] font-bold">
                {installedLibsCount}/{libraries.length}
              </span>
            </button>
          )}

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
            className="flex items-center gap-1.5 px-2.5 py-1 bg-emerald-500/20 hover:bg-emerald-500/30 text-[#00f5c4] border border-emerald-500/50 rounded font-semibold text-[11px] font-mono shadow-[0_0_10px_rgba(0,245,196,0.15)] transition-all disabled:opacity-50"
            title="Ejecutar script (Ctrl+Enter)"
          >
            {isRunning ? (
              <>
                <Loader2 className="w-3 h-3 animate-spin" />
                <span>Ejecutando...</span>
              </>
            ) : (
              <>
                <Play className="w-3 h-3 fill-[#00f5c4]" />
                <span>Ejecutar</span>
              </>
            )}
          </button>
        </div>
      </div>

      {/* Menú colapsable de Librerías Científicas & Backtesting */}
      <SandboxLibrariesMenu
        libraries={libraries}
        summary={librariesSummary}
        isOpen={isLibrariesMenuOpen}
        onClose={() => setIsLibrariesMenuOpen && setIsLibrariesMenuOpen(false)}
        onInsertSnippet={handleInsertLibrarySnippet}
      />

      {/* Viewport unificado con scroll funcional pero scrollbar oculto */}
      <div
        ref={scrollContainerRef}
        onScroll={handleEditorScroll}
        onWheel={handleEditorWheel}
        className="flex-1 overflow-auto scrollbar-hidden relative"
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
              ref={textareaRef}
              value={code}
              onChange={(e) => setCode(e.target.value)}
              onKeyDown={handleKeyDown}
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
