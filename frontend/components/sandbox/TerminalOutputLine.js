"use client"

import React from "react"

const ANSI_ESCAPE_RE = /\x1b\[([0-9;]*)m/g

const ANSI_COLORS = {
  "30": "text-slate-500",
  "31": "text-rose-400",
  "32": "text-emerald-400",
  "33": "text-amber-300",
  "34": "text-sky-400",
  "35": "text-fuchsia-400",
  "36": "text-cyan-300",
  "37": "text-slate-200",
  "90": "text-slate-500",
  "91": "text-rose-300",
  "92": "text-[#00f5c4]",
  "93": "text-amber-200",
  "94": "text-sky-300",
  "95": "text-fuchsia-300",
  "96": "text-cyan-200",
  "97": "text-white",
}

function renderAnsiSegments(line, defaultClass) {
  const nodes = []
  let lastIdx = 0
  let currentColor = defaultClass
  let isBold = false
  let isDim = false
  let match

  ANSI_ESCAPE_RE.lastIndex = 0
  while ((match = ANSI_ESCAPE_RE.exec(line)) !== null) {
    if (match.index > lastIdx) {
      const text = line.slice(lastIdx, match.index)
      const cls = [currentColor, isBold ? "font-bold" : "", isDim ? "opacity-70" : ""]
        .filter(Boolean)
        .join(" ")
      nodes.push(
        <span key={`${match.index}-seg`} className={cls}>
          {text}
        </span>
      )
    }

    const codes = (match[1] || "0").split(";")
    for (const c of codes) {
      if (c === "0" || c === "") {
        currentColor = defaultClass
        isBold = false
        isDim = false
      } else if (c === "1") {
        isBold = true
      } else if (c === "2") {
        isDim = true
      } else if (ANSI_COLORS[c]) {
        currentColor = ANSI_COLORS[c]
      }
    }
    lastIdx = ANSI_ESCAPE_RE.lastIndex
  }

  if (nodes.length === 0) return null

  if (lastIdx < line.length) {
    const cls = [currentColor, isBold ? "font-bold" : "", isDim ? "opacity-70" : ""]
      .filter(Boolean)
      .join(" ")
    nodes.push(
      <span key="tail" className={cls}>
        {line.slice(lastIdx)}
      </span>
    )
  }

  return nodes
}

export default function TerminalOutputLine({ line, stream = "stdout" }) {
  const text = line ?? ""
  const trimmed = text.trim()

  if (!trimmed) {
    return <div className="h-3" />
  }

  const defaultClass = stream === "stderr" ? "text-rose-300" : "text-slate-200"

  // Si el script emitió códigos ANSI explícitos, respetarlos en React de forma segura
  if (text.includes("\x1b[")) {
    const ansiNodes = renderAnsiSegments(text, defaultClass)
    if (ansiNodes) {
      return <div className="leading-[1.45]">{ansiNodes}</div>
    }
  }

  if (stream === "stderr") {
    const isTraceback =
      trimmed.startsWith("Traceback") ||
      trimmed.startsWith("File ") ||
      /^[A-Za-z_]*Error:/.test(trimmed) ||
      /^[A-Za-z_]*Exception:/.test(trimmed)

    if (trimmed.startsWith("File ")) {
      return <div className="leading-[1.45] text-amber-300/95 pl-2">{text}</div>
    }
    if (/^[A-Za-z_]*(Error|Exception|Warning):/.test(trimmed)) {
      return <div className="leading-[1.45] text-rose-400 font-semibold">{text}</div>
    }
    return (
      <div className={`leading-[1.45] ${isTraceback ? "text-rose-300 font-semibold" : "text-rose-300/90"}`}>
        {text}
      </div>
    )
  }

  // [RESULT] KPI destacado
  const resultMatch = text.match(/^(\s*)\[RESULT\]\s*([^:]+):(.*)$/)
  if (resultMatch) {
    const [, indent, label, value] = resultMatch
    return (
      <div className="leading-[1.5] py-0.5 flex items-baseline gap-1.5">
        {indent && <span>{indent}</span>}
        <span className="px-1.5 py-0.2 rounded bg-emerald-500/15 border border-emerald-500/35 text-[#00f5c4] text-[10px] font-bold tracking-wide flex-shrink-0">
          RESULT
        </span>
        <span className="text-slate-300">{label.trim()}:</span>
        <span className="text-cyan-300 font-semibold">{value.trim()}</span>
      </div>
    )
  }

  // Etiquetas de sistema [Sandbox], [INFO], [OK], [WARN], [ERR]
  const tagMatch = text.match(/^(\s*)\[(Sandbox|INFO|OK|WARN|WARNING|ERR|ERROR)\](.*)$/i)
  if (tagMatch) {
    const [, indent, tag, rest] = tagMatch
    const upper = tag.toUpperCase()
    const tagStyle =
      upper === "ERR" || upper === "ERROR"
        ? "bg-rose-500/15 border-rose-500/35 text-rose-300"
        : upper === "WARN" || upper === "WARNING"
          ? "bg-amber-500/15 border-amber-500/35 text-amber-300"
          : upper === "OK"
            ? "bg-emerald-500/15 border-emerald-500/35 text-[#00f5c4]"
            : "bg-cyan-500/15 border-cyan-500/35 text-cyan-300"

    return (
      <div className="leading-[1.45] flex items-baseline gap-1.5">
        {indent && <span>{indent}</span>}
        <span className={`px-1.5 py-0.2 rounded border text-[10px] font-semibold flex-shrink-0 ${tagStyle}`}>
          {upper}
        </span>
        <span className="text-slate-200">{rest}</span>
      </div>
    )
  }

  // Separadores puros (===, ---, ───, ═══)
  if (/^[=\-─═+┼┬┴|]{4,}$/.test(trimmed)) {
    return <div className="leading-[1.2] text-emerald-500/35 select-none">{text}</div>
  }

  // Encabezados de sección (=== SECCIÓN === o [1] Título...)
  if (
    /^={2,}.+={2,}$/.test(trimmed) ||
    /^\[[0-9]+\]\s+.+/.test(trimmed)
  ) {
    return (
      <div className="leading-[1.5] pt-1 text-[#00f5c4] font-semibold tracking-wide">
        {text}
      </div>
    )
  }

  // Tablas ASCII o Unicode box-drawing
  if (/[┌┐└┘├┤┬┴┼─│═║]/.test(trimmed) || trimmed.includes("|")) {
    return <div className="leading-[1.45] text-slate-300">{text}</div>
  }

  return <div className="leading-[1.45] text-emerald-200/90">{text}</div>
}
