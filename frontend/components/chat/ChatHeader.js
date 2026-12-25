"use client"

import React from "react"
import { History, Trash2, Minus, X, SquarePen, Code2, SlidersHorizontal } from "lucide-react"
import WoodyAgentIcon from "./WoodyAgentIcon"

/**
 * Encabezado superior de la ventana Cyber-Quant:
 * Icono de matraz, título con precio actual,
 * junto a los controles de ventana.
 */
export default function ChatHeader({
  price,
  decimals = 2,
  onOpenSidebar,
  onNewChat,
  onClearChat,
  onMinimize,
  onClose,
  isSandboxOpen,
  onToggleSandbox,
  onOpenSetupParams,
  setupParamsActiveCount,
  setupParamsTotalCount = 19,
  setupParamsDirty = false,
}) {
  const numericPrice = Number(price)
  const formattedPrice = price !== null && price !== undefined && Number.isFinite(numericPrice)
    ? numericPrice.toLocaleString("en-US", {
        minimumFractionDigits: decimals,
        maximumFractionDigits: decimals,
      })
    : "—"

  return (
    <>
      <div className="relative px-3.5 py-3 sm:px-6 sm:py-4 bg-[#071116]/50 backdrop-blur-md border-b border-emerald-500/15 flex items-center justify-between gap-2 z-10">
        {/* Lado Izquierdo: Icono + Título + Subtítulo */}
        <div className="flex items-center gap-2.5 sm:gap-3.5 min-w-0">
          {/* Avatar Cuadrado con el logo robot-trader de Woody Agent */}
          <div className="w-10 h-10 sm:w-11 sm:h-11 rounded-xl bg-emerald-950/40 border border-emerald-500/40 flex items-center justify-center shadow-[0_0_12px_rgba(16,185,129,0.15)] flex-shrink-0">
            <WoodyAgentIcon className="w-6 h-6 text-[#00f5c4]" />
          </div>

          <div className="flex flex-col">
            {/* Título Principal */}
            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-white font-mono font-bold tracking-wider text-sm sm:text-base xl:text-lg">
                WOODY AGENT
              </span>
              <span className="text-slate-600 font-mono hidden sm:inline">•</span>
              <span className="text-emerald-300 font-mono text-xs font-semibold">
                PRECIO ${formattedPrice}
              </span>
            </div>

          </div>
        </div>

        {/* Lado Derecho: Controles de Ventana */}
        <div className="flex items-center gap-1.5">
          {onOpenSetupParams && (
            <button
              onClick={onOpenSetupParams}
              className={`flex items-center gap-1.5 px-2 py-1 rounded-lg text-xs font-mono transition-colors ${
                setupParamsDirty
                  ? "bg-amber-500/15 text-amber-300 border border-amber-500/40"
                  : "text-slate-300 hover:text-[#00f5c4] hover:bg-emerald-950/30 border border-emerald-500/20"
              }`}
              title="Configurar parámetros de setup y los 19 indicadores para Woody Agent"
            >
              <SlidersHorizontal className="w-3.5 h-3.5 text-[#00f5c4]" />
              <span className="hidden md:inline font-semibold">PARÁMETROS</span>
              {typeof setupParamsActiveCount === "number" && (
                <span className="text-[10px] px-1 py-0.2 rounded bg-emerald-500/15 text-[#00f5c4] font-bold">
                  {setupParamsActiveCount}/{setupParamsTotalCount}
                </span>
              )}
            </button>
          )}

          {onToggleSandbox && (
            <button
              onClick={onToggleSandbox}
              className={`flex items-center gap-1 px-2 py-1 rounded-lg text-xs font-mono transition-colors ${
                isSandboxOpen
                  ? "bg-emerald-500/20 text-[#00f5c4] border border-emerald-500/50 shadow-[0_0_10px_rgba(0,245,196,0.2)]"
                  : "text-slate-400 hover:text-emerald-300 hover:bg-emerald-950/30 border border-emerald-500/20"
              }`}
              title={isSandboxOpen ? "Cerrar Split View Sandbox" : "Abrir Split View Sandbox (v0 / Qoder style)"}
            >
              <Code2 className="w-3.5 h-3.5" />
              <span className="hidden md:inline font-semibold">SANDBOX</span>
            </button>
          )}

          <button
            id="ai-chat-new"
            onClick={onNewChat}
            className="p-1.5 text-cyan-300 hover:text-cyan-200 rounded-lg hover:bg-cyan-950/40 border border-cyan-500/30 transition-colors"
            title="Nuevo chat"
          >
            <SquarePen className="w-4 h-4" />
          </button>
          <button
            onClick={onOpenSidebar}
            className="p-1.5 text-slate-400 hover:text-emerald-400 rounded-lg hover:bg-emerald-950/30 transition-colors"
            title="Historial de sesiones"
          >
            <History className="w-4 h-4" />
          </button>
          <button
            id="ai-chat-clear"
            onClick={onClearChat}
            className="p-1.5 text-slate-400 hover:text-rose-400 rounded-lg hover:bg-rose-950/20 transition-colors"
            title="Eliminar conversación"
          >
            <Trash2 className="w-4 h-4" />
          </button>
          <button
            id="ai-chat-minimize"
            onClick={onMinimize}
            className="hidden sm:inline-flex p-1.5 text-slate-400 hover:text-white rounded-lg hover:bg-slate-800/40 transition-colors"
            title="Minimizar ventana"
          >
            <Minus className="w-4 h-4" />
          </button>
          <button
            id="ai-chat-close"
            onClick={onClose}
            className="p-1.5 text-slate-400 hover:text-emerald-400 rounded-lg hover:bg-emerald-950/30 transition-colors"
            title="Cerrar ventana"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      </div>

    </>
  )
}
