"use client"

import React from "react"
import { Layers, Globe, Cpu, ChevronDown, Bug } from "lucide-react"

/**
 * Grupo de iconos de acciones rápidas: controles SOLO ICONO en botones
 * circulares compactos (sin texto). El significado de cada uno vive en el
 * tooltip/aria-label; los toggles ON/OFF se indican con color, glow y un LED
 * de estado. Presentación pura — recibe el estado y despacha intenciones
 * (onOpenActions / onToggleSwarm / onToggleWebSearch / onOpenModels).
 *
 * Se renderiza INLINE dentro de la barra de entrada del chat (ChatCommandBar),
 * a la par del botón de micrófono, por lo que su contenedor es un grupo flex
 * compacto sin chrome de barra propia (sin fondo, borde superior ni paddings).
 */

// Base común de todos los controles: círculo compacto con micro-interacción
const BASE_BTN =
  "relative flex-shrink-0 w-7 h-7 sm:w-8 sm:h-8 rounded-full border transition-all duration-200 cursor-pointer flex items-center justify-center active:scale-90 shadow-sm"

// Tema apagado compartido de los toggles en estado OFF
const OFF_BTN =
  "bg-[#09151d] border-slate-700/60 hover:border-slate-500/70 hover:bg-slate-800/40"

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
    <div className="flex flex-nowrap items-center gap-1 sm:gap-1.5 flex-shrink-0">
      {/* Estrategias y Análisis: abre la ventana de comandos rápidos.
          El contador vive como insignia sobre el icono. */}
      <button
        type="button"
        onClick={onOpenActions}
        aria-haspopup="dialog"
        aria-label={`Estrategias y Análisis, ${actionCount} comandos`}
        title={`Estrategias y Análisis · ${actionCount} comandos rápidos`}
        className={`${BASE_BTN} bg-[#09151d] border-emerald-500/30 hover:border-emerald-400/70 hover:bg-emerald-950/60 hover:shadow-[0_0_10px_rgba(16,185,129,0.3)] group`}
      >
        <Layers className="w-3.5 h-3.5 text-emerald-400 group-hover:text-emerald-300 transition-colors" />
        <span className="absolute -top-1 -right-1 min-w-[13px] h-[13px] px-[3px] rounded-full bg-emerald-500 text-[#03130d] text-[8px] font-bold leading-none flex items-center justify-center border border-[#050d12] shadow-[0_0_6px_rgba(16,185,129,0.65)]">
          {actionCount}
        </span>
      </button>

      {/* Enjambre Multiagente — ON: glow ámbar + LED pulsante; OFF: apagado */}
      <button
        type="button"
        onClick={onToggleSwarm}
        aria-pressed={swarmEnabled}
        aria-label={swarmEnabled ? "Enjambre multiagente activo" : "Enjambre multiagente inactivo"}
        title={
          swarmEnabled
            ? "Enjambre Multiagente · ACTIVO — los análisis profundos ejecutan a los 5 especialistas (1D/4H/1H/15M/1M) + WEB · clic para desactivar"
            : "Enjambre Multiagente · INACTIVO — los análisis profundos responden sin enjambre · clic para activar"
        }
        className={
          swarmEnabled
            ? `${BASE_BTN} bg-amber-500/15 border-amber-400/70 shadow-[0_0_12px_rgba(245,158,11,0.4)] hover:shadow-[0_0_16px_rgba(245,158,11,0.6)] hover:bg-amber-500/25`
            : `${BASE_BTN} ${OFF_BTN}`
        }
      >
        <Bug className={`w-3.5 h-3.5 transition-colors ${swarmEnabled ? "text-amber-300" : "text-slate-500"}`} />
        {swarmEnabled && (
          <span className="absolute -top-0.5 -right-0.5 w-2 h-2 rounded-full bg-amber-400 border border-[#050d12] shadow-[0_0_6px_rgba(245,158,11,0.95)] animate-pulse" />
        )}
      </button>

      {/* Búsqueda Web (DuckDuckGo) — ON: glow esmerilada + LED pulsante; OFF: apagado */}
      <button
        type="button"
        onClick={onToggleWebSearch}
        aria-pressed={webSearchEnabled}
        aria-label={webSearchEnabled ? "Búsqueda web activa" : "Búsqueda web inactiva"}
        title={
          webSearchEnabled
            ? "Búsqueda Web · ACTIVA (DuckDuckGo) · clic para desactivar"
            : "Búsqueda Web · INACTIVA (DuckDuckGo) · clic para activar"
        }
        className={
          webSearchEnabled
            ? `${BASE_BTN} bg-emerald-500/15 border-emerald-400/70 shadow-[0_0_12px_rgba(16,185,129,0.4)] hover:shadow-[0_0_16px_rgba(16,185,129,0.6)] hover:bg-emerald-500/25`
            : `${BASE_BTN} ${OFF_BTN}`
        }
      >
        <Globe className={`w-3.5 h-3.5 transition-colors ${webSearchEnabled ? "text-emerald-300" : "text-slate-500"}`} />
        {webSearchEnabled && (
          <span className="absolute -top-0.5 -right-0.5 w-2 h-2 rounded-full bg-emerald-400 border border-[#050d12] shadow-[0_0_6px_rgba(16,185,129,0.95)] animate-pulse" />
        )}
      </button>

      {/* Modelo actual: SOLO icono (pill con chevron). El nombre del modelo
          vive en el tooltip/aria-label para no alargar la barra. */}
      <button
        type="button"
        onClick={onOpenModels}
        aria-haspopup="dialog"
        aria-label={`Modelo actual: ${currentModelName}. Cambiar modelo`}
        title={`Modelo actual: ${currentModelName} · clic para cambiar`}
        className="relative flex-shrink-0 w-9 h-7 sm:w-10 sm:h-8 rounded-full border border-cyan-500/30 bg-[#09151d] hover:border-cyan-400/70 hover:bg-cyan-950/50 hover:shadow-[0_0_10px_rgba(34,211,238,0.3)] transition-all duration-200 cursor-pointer flex items-center justify-center gap-0.5 active:scale-90 shadow-sm group"
      >
        <Cpu className="w-3.5 h-3.5 text-cyan-400 group-hover:text-cyan-300 transition-colors" />
        <ChevronDown className="w-2.5 h-2.5 text-cyan-500/80 group-hover:text-cyan-300 transition-colors" />
      </button>
    </div>
  )
}