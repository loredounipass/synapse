"use client"

import React from "react"
import { Layers, Globe, Cpu, ChevronDown, Bug } from "lucide-react"

/**
 * Barra inferior del compositor de acciones: botón que abre la ventana de
 * acciones rápidas, toggle del Enjambre Multiagente (ON/OFF), toggle de
 * búsqueda web (DuckDuckGo) y botón que abre el selector de modelo.
 * Presentación pura — recibe el estado y despacha intenciones
 * (onOpenActions / onToggleSwarm / onToggleWebSearch / onOpenModels).
 */
export default function QuickActionsToolbar({
  actionCount,
  onOpenActions,
  swarmEnabled = false,
  onToggleSwarm,
  webSearchEnabled = false,
  onToggleWebSearch,
  currentModelName = "Nemotron 3 Nano Omni",
  onOpenModels,
}) {
  return (
    <div className="px-2 py-1 sm:px-4 sm:py-1.5 bg-[#050d12]/40 backdrop-blur-sm border-t border-emerald-500/10 flex flex-nowrap items-center gap-1 sm:gap-2 z-10 overflow-x-auto [&::-webkit-scrollbar]:hidden [-ms-overflow-style:none] [scrollbar-width:none]">
      <button
        type="button"
        onClick={onOpenActions}
        aria-haspopup="dialog"
        className="flex-shrink-0 bg-[#09151d] hover:bg-emerald-950/60 border border-emerald-500/30 hover:border-emerald-400/60 text-[10px] sm:text-[11px] font-mono text-slate-300 hover:text-white px-2 sm:px-2.5 py-1 rounded-full transition-all cursor-pointer whitespace-nowrap shadow-sm flex items-center gap-1.5 active:scale-95"
      >
        <Layers className="w-3 h-3 text-emerald-400" />
        <span className="sm:hidden">Acciones</span>
        <span className="hidden sm:inline">Estrategias y Análisis</span>
        <span className="text-[8px] bg-emerald-500/15 border border-emerald-500/30 text-emerald-300 px-1 py-px rounded-full font-bold">
          {actionCount}
        </span>
      </button>

      {/* Enjambre Multiagente (5 especialistas MTF + WEB) — toggle ON/OFF */}
      <button
        type="button"
        onClick={onToggleSwarm}
        aria-pressed={swarmEnabled}
        title="Enjambre Multiagente Woody Prime. ACTÍVALO para que los análisis profundos ejecuten automáticamente a los 5 especialistas (1D/4H/1H/15M/1M) + WEB, o DESACTÍVALO para responder sin enjambre"
        className={`flex-shrink-0 text-[10px] sm:text-[11px] font-mono px-2 sm:px-2.5 py-1 rounded-full transition-all cursor-pointer whitespace-nowrap shadow-sm flex items-center gap-1.5 active:scale-95 border ${
          swarmEnabled
            ? "bg-amber-500/20 border-amber-400/60 text-amber-200"
            : "bg-[#09151d] border-slate-700/60 text-slate-400 hover:border-slate-500/60 hover:text-slate-200"
        }`}
      >
        <Bug className={`w-3 h-3 ${swarmEnabled ? "text-amber-300" : "text-slate-500"}`} />
        <span className="hidden sm:inline">Enjambre</span>
        <span className="sm:hidden">Enj</span>
        <span
          className={`text-[8px] font-bold px-1 py-px rounded-full border ${
            swarmEnabled
              ? "text-amber-200 bg-amber-500/20 border-amber-400/50"
              : "text-slate-500 bg-slate-800/40 border-slate-700"
          }`}
        >
          {swarmEnabled ? "ON" : "OFF"}
        </span>
      </button>

      {/* Habilidad de busqueda web (DuckDuckGo) — toggle ON/OFF */}
      <button
        type="button"
        onClick={onToggleWebSearch}
        aria-pressed={webSearchEnabled}
        title="Buscar en la web (DuckDuckGo). Activar o desactivar esta habilidad"
        className={`flex-shrink-0 text-[10px] sm:text-[11px] font-mono px-2 sm:px-2.5 py-1 rounded-full transition-all cursor-pointer whitespace-nowrap shadow-sm flex items-center gap-1.5 active:scale-95 border ${
          webSearchEnabled
            ? "bg-emerald-500/20 border-emerald-400/60 text-emerald-200"
            : "bg-[#09151d] border-slate-700/60 text-slate-400 hover:border-slate-500/60 hover:text-slate-200"
        }`}
      >
        <Globe className={`w-3 h-3 ${webSearchEnabled ? "text-emerald-300" : "text-slate-500"}`} />
        <span className="hidden sm:inline">Web Search</span>
        <span
          className={`text-[8px] font-bold px-1 py-px rounded-full border ${
            webSearchEnabled
              ? "text-emerald-200 bg-emerald-500/20 border-emerald-400/50"
              : "text-slate-500 bg-slate-800/40 border-slate-700"
          }`}
        >
          {webSearchEnabled ? "ON" : "OFF"}
        </span>
      </button>

      <button
        type="button"
        onClick={onOpenModels}
        aria-haspopup="dialog"
        title={`Modelo actual: ${currentModelName}. Cambiar modelo`}
        className="ml-auto flex-shrink-0 max-w-[100px] sm:max-w-[150px] bg-[#09151d] hover:bg-cyan-950/50 border border-cyan-500/30 hover:border-cyan-400/60 text-[10px] sm:text-[11px] font-mono text-slate-300 hover:text-white px-2 py-1 rounded-full transition-all cursor-pointer shadow-sm flex items-center gap-1 active:scale-95"
      >
        <Cpu className="w-3 h-3 text-cyan-400 flex-shrink-0" />
        <span className="text-slate-500 hidden sm:inline flex-shrink-0">Modelo:</span>
        <span className="min-w-0 truncate">{currentModelName}</span>
        <ChevronDown className="w-3 h-3 text-cyan-400 flex-shrink-0" />
      </button>
    </div>
  )
}
