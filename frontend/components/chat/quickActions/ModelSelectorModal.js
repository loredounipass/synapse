"use client"

import React, { useState } from "react"
import { Check, Cpu, Layers, Sparkles, RotateCcw } from "lucide-react"
import QuickActionModal from "./QuickActionModal"

const SWARM_AGENTS_META = [
  { key: "1d", label: "Especialista 1D", role: "Tendencia Macro Secular" },
  { key: "4h", label: "Especialista 4H", role: "Estructura Institucional" },
  { key: "1h", label: "Especialista 1H", role: "Filtro Direccional" },
  { key: "15m", label: "Especialista 15M", role: "Ejecución Táctica" },
  { key: "1m", label: "Especialista 1M", role: "Microestructura y Tape" },
  { key: "web", label: "Agente Web Intel", role: "Catalizadores y Noticias" },
  { key: "prime", label: "Woody Prime", role: "Orquestador y Decisión Final" },
]

const ASYMMETRIC_PRESET = {
  "1d": "nvidia-nemotron-super-vl",
  "4h": "nvidia-nemotron-super-vl",
  "1h": "nvidia-nemotron-super-vl",
  "15m": "nvidia-nemotron",
  "1m": "nvidia-nemotron",
  web: "nvidia-nemotron-super-vl",
  prime: "nvidia-nemotron-super-vl",
}

/**
 * Ventana emergente del SELECTOR DE MODELOS:
 * - Pestaña 1 ("Chat Principal"): selecciona el modelo del chat estándar.
 * - Pestaña 2 ("Enjambre (7 Agentes)"): permite elegir desde el cliente qué
 *   modelo utiliza cada especialista (1D, 4H, 1H, 15M, 1M), el agente WEB y PRIME.
 */
export default function ModelSelectorModal({
  open,
  models = [],
  selectedModel,
  onSelect,
  agentModels = ASYMMETRIC_PRESET,
  onUpdateAgentModels,
  onClose,
}) {
  const [activeTab, setActiveTab] = useState("chat") // "chat" | "swarm"

  if (!open) return null

  const applyPreset = (presetMap) => {
    if (!onUpdateAgentModels) return
    const validKeys = new Set(models.map((m) => m.key))
    const fallback = models[0]?.key || "nvidia-nemotron"
    const next = {}
    Object.entries(presetMap).forEach(([agentKey, modelKey]) => {
      next[agentKey] = validKeys.size === 0 || validKeys.has(modelKey) ? modelKey : fallback
    })
    onUpdateAgentModels(next)
  }

  const handleSingleAgentChange = (agentKey, modelKey) => {
    if (!onUpdateAgentModels) return
    onUpdateAgentModels({
      ...agentModels,
      [agentKey]: modelKey,
    })
  }

  return (
    <QuickActionModal
      title="MODELOS DE IA"
      subtitle="Configura el motor del chat principal y cada agente del enjambre"
      HeaderIcon={activeTab === "swarm" ? Layers : Cpu}
      accent="cyan"
      panelMaxWidth="max-w-[560px]"
      labelledBy="model-selector-title"
      onClose={onClose}
    >
      {/* Selector de Pestañas */}
      <div className="px-4 pt-3 pb-2 border-b border-slate-800/80 flex items-center gap-2">
        <button
          type="button"
          onClick={() => setActiveTab("chat")}
          className={`flex-1 flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-mono font-semibold transition-all border ${
            activeTab === "chat"
              ? "bg-cyan-500/15 text-cyan-300 border-cyan-500/45"
              : "bg-[#08131a] text-slate-400 border-slate-800 hover:text-slate-200"
          }`}
        >
          <Cpu className="w-3.5 h-3.5" />
          <span>Chat Principal</span>
        </button>
        <button
          type="button"
          onClick={() => setActiveTab("swarm")}
          className={`flex-1 flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-mono font-semibold transition-all border ${
            activeTab === "swarm"
              ? "bg-emerald-500/15 text-[#00f5c4] border-emerald-500/45"
              : "bg-[#08131a] text-slate-400 border-slate-800 hover:text-slate-200"
          }`}
        >
          <Layers className="w-3.5 h-3.5" />
          <span>Enjambre (7 Agentes)</span>
        </button>
      </div>

      {activeTab === "chat" ? (
        <div className="p-4 space-y-2.5">
          {models.length === 0 && (
            <div className="rounded-xl border border-slate-800 bg-[#09151d]/80 px-4 py-5 text-center text-xs font-mono text-slate-500">
              Cargando modelos disponibles...
            </div>
          )}
          {models.map((model) => {
            const isSelected = selectedModel === model.key
            return (
              <button
                type="button"
                key={model.key}
                onClick={() => onSelect(model.key)}
                aria-pressed={isSelected}
                className={`w-full text-left rounded-xl border px-4 py-3.5 transition-all flex items-center gap-3 ${
                  isSelected
                    ? "bg-emerald-950/50 border-emerald-500/60 shadow-[0_0_18px_rgba(16,185,129,0.08)]"
                    : "bg-[#09151d]/80 border-slate-700/60 hover:border-cyan-500/50 hover:bg-cyan-950/30"
                }`}
              >
                <div className={`w-9 h-9 rounded-lg border flex items-center justify-center flex-shrink-0 ${
                  isSelected
                    ? "bg-emerald-950/60 border-emerald-500/40"
                    : "bg-slate-900/70 border-slate-700/60"
                }`}>
                  <Cpu className={`w-4 h-4 ${isSelected ? "text-emerald-400" : "text-cyan-400"}`} />
                </div>
                <div className="flex-1 min-w-0">
                  <div className={`text-xs font-mono font-bold truncate ${isSelected ? "text-emerald-300" : "text-slate-200"}`}>
                    {model.name}
                  </div>
                  <div className="flex items-center gap-1.5 mt-1 flex-wrap">
                    <span className="text-[10px] font-mono text-slate-500 uppercase tracking-wider">
                      {model.provider}
                    </span>
                    <span
                      title={model.reasoning ? "Muestra su razonamiento paso a paso" : "Responde directo, sin cadena de pensamiento"}
                      className={`text-[8.5px] font-mono font-bold px-1.5 py-0.5 rounded uppercase tracking-wider border ${
                        model.reasoning
                          ? "text-emerald-300 bg-emerald-500/10 border-emerald-500/30"
                          : "text-amber-300 bg-amber-500/10 border-amber-500/30"
                      }`}
                    >
                      {model.reasoning ? "Razona" : "Rapido"}
                    </span>
                  </div>
                </div>
                {model.free && (
                  <span className="text-[9px] font-mono font-bold text-cyan-300 bg-cyan-500/10 border border-cyan-500/30 px-2 py-0.5 rounded-full flex-shrink-0">
                    GRATIS
                  </span>
                )}
                {isSelected && <Check className="w-4 h-4 text-emerald-400 flex-shrink-0" />}
              </button>
            )
          })}
        </div>
      ) : (
        <div className="p-4 space-y-3 max-h-[65vh] overflow-y-auto cyber-scrollbar">
          {/* Presets rápidos */}
          <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-slate-800/70">
            <span className="text-[10.5px] font-mono text-slate-400 flex items-center gap-1.5">
              <Sparkles className="w-3.5 h-3.5 text-[#00f5c4]" />
              Presets de asignación:
            </span>
            <div className="flex items-center gap-1.5 flex-wrap">
              <button
                type="button"
                onClick={() => applyPreset(ASYMMETRIC_PRESET)}
                className="px-2 py-1 rounded-md text-[10px] font-mono border border-emerald-500/35 text-[#00f5c4] bg-emerald-500/10 hover:bg-emerald-500/20 transition-colors flex items-center gap-1"
              >
                <RotateCcw className="w-2.5 h-2.5" />
                Asimétrico
              </button>
              <button
                type="button"
                onClick={() =>
                  applyPreset({
                    "1d": "nvidia-nemotron-super-vl",
                    "4h": "nvidia-nemotron-super-vl",
                    "1h": "nvidia-nemotron-super-vl",
                    "15m": "nvidia-nemotron-super-vl",
                    "1m": "nvidia-nemotron",
                    web: "nvidia-nemotron-super-vl",
                    prime: "nvidia-nemotron-super-vl",
                  })
                }
                className="px-2 py-1 rounded-md text-[10px] font-mono border border-cyan-500/35 text-cyan-300 bg-cyan-500/10 hover:bg-cyan-500/20 transition-colors"
              >
                Máxima Precisión
              </button>
              <button
                type="button"
                onClick={() =>
                  applyPreset({
                    "1d": "nvidia-nemotron",
                    "4h": "nvidia-nemotron",
                    "1h": "nvidia-nemotron",
                    "15m": "nvidia-nemotron",
                    "1m": "nvidia-nemotron",
                    web: "nvidia-nemotron",
                    prime: "nvidia-nemotron-super-vl",
                  })
                }
                className="px-2 py-1 rounded-md text-[10px] font-mono border border-amber-500/35 text-amber-300 bg-amber-500/10 hover:bg-amber-500/20 transition-colors"
              >
                Ultra Rápido
              </button>
            </div>
          </div>

          {/* Lista de los 7 agentes configurables */}
          <div className="space-y-2">
            {SWARM_AGENTS_META.map((agent) => {
              const currentModelKey = agentModels?.[agent.key] || ASYMMETRIC_PRESET[agent.key]
              const isPrime = agent.key === "prime"
              return (
                <div
                  key={agent.key}
                  className={`rounded-xl border p-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 ${
                    isPrime
                      ? "bg-emerald-950/25 border-emerald-500/40"
                      : "bg-[#09151d]/80 border-slate-800/80"
                  }`}
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span
                        className={`text-[10px] font-mono font-bold px-1.5 py-0.5 rounded uppercase ${
                          isPrime
                            ? "bg-[#00f5c4]/15 text-[#00f5c4] border border-[#00f5c4]/40"
                            : "bg-cyan-500/10 text-cyan-300 border border-cyan-500/25"
                        }`}
                      >
                        {agent.key.toUpperCase()}
                      </span>
                      <span className="text-xs font-mono font-bold text-slate-100 truncate">
                        {agent.label}
                      </span>
                    </div>
                    <div className="text-[10.5px] text-slate-400 mt-0.5">{agent.role}</div>
                  </div>

                  <select
                    aria-label={`Modelo para ${agent.label}`}
                    value={currentModelKey}
                    onChange={(e) => handleSingleAgentChange(agent.key, e.target.value)}
                    className="sm:w-56 bg-[#061017] border border-emerald-500/30 rounded-lg px-2.5 py-1.5 text-[11px] font-mono text-slate-100 focus:outline-none focus:border-[#00f5c4]"
                  >
                    {models.map((m) => (
                      <option key={m.key} value={m.key} className="bg-[#061017] text-slate-100">
                        {m.name} ({m.reasoning ? "Razona" : "Rápido"}{m.free ? " · Gratis" : ""})
                      </option>
                    ))}
                  </select>
                </div>
              )
            })}
          </div>
        </div>
      )}
    </QuickActionModal>
  )
}
