"use client"

import React from "react"
import { Layers, Zap, X } from "lucide-react"

/**
 * SwarmConfirmationCard:
 * Tarjeta inline en el chat que solicita confirmación antes de ejecutar el
 * enjambre multiagente asimétrico. Muestra el contexto activo (símbolo,
 * proveedor, mercado, temporalidad) y dos botones: confirmar o rechazar.
 *
 * Estilo: cyberpunk terminal, coherente con el diseño del resto del chat.
 */
export default function SwarmConfirmationCard({
  symbol,
  provider,
  market,
  interval,
  onConfirm,
  onDecline,
  disabled = false,
}) {
  const marketLabel =
    market === "crypto_perp"
      ? "Perpetuos"
      : market === "stock"
        ? "Acciones"
        : "Spot Crypto"

  const providerLabel = (provider || "coinbase").charAt(0).toUpperCase() + (provider || "coinbase").slice(1)

  return (
    <div className="w-full my-3 animate-in fade-in slide-in-from-bottom-2 duration-300">
      <div className="relative max-w-[95%] sm:max-w-[85%] md:max-w-[78%] rounded-xl border border-cyan-500/40 bg-[#071a24]/90 backdrop-blur-md shadow-[0_8px_32px_rgba(0,245,196,0.08),0_0_20px_rgba(6,182,212,0.1)] overflow-hidden">
        {/* Barra superior con gradiente */}
        <div className="h-[2px] w-full bg-gradient-to-r from-transparent via-[#00f5c4] to-transparent opacity-60" />

        <div className="p-4 sm:p-5 space-y-3.5">
          {/* Encabezado */}
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-cyan-950/70 border border-cyan-500/40 flex items-center justify-center flex-shrink-0 shadow-[0_0_12px_rgba(6,182,212,0.2)]">
              <Layers className="w-4 h-4 text-cyan-300" />
            </div>
            <div className="min-w-0">
              <div className="text-xs sm:text-[13px] font-mono font-bold text-white tracking-wide">
                ANÁLISIS PROFUNDO MULTIAGENTE
              </div>
              <div className="text-[10px] font-mono text-slate-400 flex items-center gap-1.5 mt-0.5">
                <span className="text-[#00f5c4] font-semibold">{symbol}</span>
                <span className="text-slate-600">·</span>
                <span>{providerLabel}</span>
                <span className="text-slate-600">·</span>
                <span>{marketLabel}</span>
                <span className="text-slate-600">·</span>
                <span>{interval}</span>
              </div>
            </div>
          </div>

          {/* Descripción */}
          <div className="text-[12px] sm:text-[13px] font-sans text-slate-300 leading-relaxed">
            He detectado que solicitas un análisis profundo del mercado. ¿Deseas activar el{" "}
            <span className="text-[#00f5c4] font-semibold">enjambre asimétrico de agentes</span>?
          </div>

          {/* Detalle de agentes */}
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-1.5 text-[10px] font-mono">
            {["1m Tape", "15m Táctico", "1h Filtro", "4h Estructura", "1D Macro", "Web Intel"].map(
              (agent, i) => (
                <div
                  key={i}
                  className="flex items-center gap-1.5 px-2 py-1 rounded-md bg-cyan-950/40 border border-cyan-500/20 text-cyan-300"
                >
                  <span className="w-1.5 h-1.5 rounded-full bg-cyan-400/70" />
                  <span className="truncate">{agent}</span>
                </div>
              )
            )}
          </div>

          {/* Botones de acción */}
          <div className="flex items-center gap-2.5 pt-1">
            <button
              onClick={onConfirm}
              disabled={disabled}
              className="flex-1 flex items-center justify-center gap-2 px-4 py-2 rounded-lg font-mono text-[11px] sm:text-xs font-bold tracking-wider uppercase transition-all
                bg-emerald-500/15 border border-emerald-500/50 text-emerald-300
                hover:bg-emerald-500/25 hover:border-emerald-400/70 hover:text-emerald-200 hover:shadow-[0_0_16px_rgba(16,185,129,0.25)]
                disabled:opacity-40 disabled:cursor-not-allowed"
            >
              <Zap className="w-3.5 h-3.5" />
              Sí, ejecutar análisis profundo
            </button>
            <button
              onClick={onDecline}
              disabled={disabled}
              className="flex items-center justify-center gap-1.5 px-4 py-2 rounded-lg font-mono text-[11px] sm:text-xs font-semibold tracking-wider uppercase transition-all
                bg-slate-800/60 border border-slate-700/60 text-slate-400
                hover:bg-slate-700/60 hover:border-slate-600/80 hover:text-slate-300
                disabled:opacity-40 disabled:cursor-not-allowed"
            >
              <X className="w-3.5 h-3.5" />
              No
            </button>
          </div>
        </div>

        {/* Barra inferior */}
        <div className="h-[1px] w-full bg-gradient-to-r from-transparent via-cyan-500/30 to-transparent" />
      </div>
    </div>
  )
}
