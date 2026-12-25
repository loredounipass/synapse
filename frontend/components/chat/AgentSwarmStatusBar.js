"use client"

import React from "react"

const AGENT_NODES = [
  { key: "1d", label: "1D", role: "Especialista Macro 1D" },
  { key: "4h", label: "4H", role: "Especialista Estructura 4H" },
  { key: "1h", label: "1H", role: "Especialista Filtro 1H" },
  { key: "15m", label: "15M", role: "Especialista Táctico 15M" },
  { key: "1m", label: "1M", role: "Especialista Tape 1M" },
  { key: "web", label: "WEB", role: "Agente de Inteligencia Web" },
  { key: "prime", label: "PRIME", role: "Orquestador Principal Woody" },
]

const STATUS_META = {
  running: {
    dot: "bg-emerald-400 shadow-[0_0_8px_#10b981] animate-pulse",
    text: "text-emerald-300",
    label: "Corriendo",
  },
  error: {
    dot: "bg-rose-500 shadow-[0_0_8px_#f43f5e] animate-pulse",
    text: "text-rose-400 font-bold",
    label: "Error / Fallo",
  },
  stopped: {
    dot: "bg-rose-500 shadow-[0_0_8px_#f43f5e]",
    text: "text-rose-400",
    label: "Detenido",
  },
  done: {
    dot: "bg-slate-500",
    text: "text-slate-400",
    label: "Terminado",
  },
  idle: {
    dot: "bg-slate-600/80",
    text: "text-slate-500",
    label: "Listo",
  },
}

/**
 * Barra minimalista (sin cajitas) ubicada arriba del chat con puntos de estado:
 * - Verde pulsando: agente corriendo
 * - Rojo pulsando: agente con FALLO (error, sin datos o timeout)
 * - Rojo: agente detenido manualmente
 * - Gris: agente terminado / en espera
 * El motivo exacto del fallo (si el backend lo reportó) se muestra en el tooltip.
 */
export default function AgentSwarmStatusBar({ agentStatuses = {}, agentDetails = {}, agentModels = {}, models = [] }) {
  const modelNameByKey = React.useMemo(() => {
    const map = {}
    ;(models || []).forEach((m) => {
      if (m?.key) map[m.key] = m.name
    })
    return map
  }, [models])
  const values = AGENT_NODES.map((n) => agentStatuses[n.key] || "idle")
  const runningCount = values.filter((s) => s === "running").length
  const errorCount = values.filter((s) => s === "error").length
  const stoppedCount = values.filter((s) => s === "stopped").length
  const doneCount = values.filter((s) => s === "done").length

  let summaryText = "EN ESPERA"
  let summaryClass = "text-slate-500"
  if (runningCount > 0) {
    summaryText = `${runningCount} ACTIVO${runningCount > 1 ? "S" : ""}`
    summaryClass = "text-emerald-400"
  } else if (errorCount > 0) {
    summaryText = `${errorCount} EN FALLO${errorCount > 1 ? "S" : ""}`
    summaryClass = "text-rose-400 font-bold animate-pulse"
  } else if (stoppedCount > 0) {
    summaryText = `${stoppedCount} DETENIDO${stoppedCount > 1 ? "S" : ""}`
    summaryClass = "text-rose-400"
  } else if (doneCount > 0) {
    summaryText = "COMPLETADO"
    summaryClass = "text-slate-400"
  }

  return (
    <div
      className="px-4 py-1.5 sm:px-6 bg-[#050c10]/30 border-b border-emerald-500/10 flex items-center justify-between gap-3 z-10 overflow-x-auto scrollbar-hidden"
      aria-label="Estado del enjambre de agentes"
    >
      <div className="flex items-center gap-3 sm:gap-4 min-w-0">
        <span className="text-[9px] xl:text-[10.5px] font-mono font-semibold tracking-[0.16em] text-slate-500 uppercase flex-shrink-0">
          ENJAMBRE
        </span>

        <div className="flex items-center gap-2.5 sm:gap-3.5">
          {AGENT_NODES.map((node) => {
            const st = agentStatuses[node.key] || "idle"
            const meta = STATUS_META[st] || STATUS_META.idle
            const assignedModelKey = agentModels?.[node.key]
            const assignedModelLabel = assignedModelKey ? (modelNameByKey[assignedModelKey] || assignedModelKey) : null
            const detail = agentDetails?.[node.key]
            const detailText = detail
              ? ` — ${String(detail).length > 140 ? `${String(detail).slice(0, 140)}…` : String(detail)}`
              : ""
            return (
              <span
                key={node.key}
                title={`${node.role}${assignedModelLabel ? ` (${assignedModelLabel})` : ""}: ${meta.label}${(st === "error" || st === "stopped") ? detailText : ""}`}
                className="inline-flex items-center gap-1.5 flex-shrink-0 transition-colors duration-200"
              >
                <span className={`w-2 h-2 rounded-full transition-all duration-200 ${meta.dot}`} />
                <span className={`text-[9.5px] xl:text-[11px] font-mono tracking-wider font-medium ${meta.text}`}>
                  {node.label}
                </span>
              </span>
            )
          })}
        </div>
      </div>

      <span className={`text-[9px] xl:text-[10.5px] font-mono font-semibold tracking-wider uppercase flex-shrink-0 ${summaryClass}`}>
        {summaryText}
      </span>
    </div>
  )
}
