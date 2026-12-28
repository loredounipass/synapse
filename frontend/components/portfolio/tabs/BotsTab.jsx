"use client"

import React from "react"
import { Bot, Pause, Play, Square } from "lucide-react"
import { EmptyState, StatusBadge, TabError, fmtTime } from "./format"

export function BotsTab({ bots, error, loading, onUpdateStatus }) {
  if (error) return <TabError message={error} />

  if (!loading && bots.length === 0) {
    return (
      <EmptyState
        title="SIN BOTS DE EJECUCIÓN"
        hint="Crea un setup en el CENTRO DE ALERTAS SETUP con 'Ejecución automática' activada: al activarse, generará un bot que opera 24/7 y aparecerá aquí."
      />
    )
  }

  return (
    <div className="space-y-2">
      {bots.map((bot) => (
        <div
          key={bot.id}
          className="p-3.5 rounded-lg bg-[#070c14] border border-[#142335] flex items-center justify-between gap-3"
        >
          <div className="flex items-center gap-3 min-w-0">
            <div className="p-2 rounded-lg bg-[#00f5c4]/10 text-[#00f5c4] border border-[#00f5c4]/20">
              <Bot className="w-4 h-4" />
            </div>
            <div className="min-w-0">
              <div className="font-bold text-slate-100 text-xs truncate">{bot.name}</div>
              <div className="text-[10px] text-slate-500 uppercase">
                {bot.symbol} • {bot.market} • {bot.strategy}
              </div>
              <div className="text-[10px] text-slate-600">Creado: {fmtTime(bot.created_at)}</div>
            </div>
          </div>
          <div className="flex items-center gap-2 flex-shrink-0">
            <StatusBadge status={bot.status} />
            {bot.status === "ACTIVE" ? (
              <>
                <button
                  type="button"
                  onClick={() => onUpdateStatus && onUpdateStatus(bot.id, "PAUSED")}
                  className="p-1.5 rounded hover:bg-[#142335] text-slate-400 hover:text-yellow-300 transition-colors"
                  title="Pausar bot"
                >
                  <Pause className="w-3.5 h-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => onUpdateStatus && onUpdateStatus(bot.id, "STOPPED")}
                  className="p-1.5 rounded hover:bg-[#142335] text-slate-400 hover:text-rose-400 transition-colors"
                  title="Detener bot"
                >
                  <Square className="w-3.5 h-3.5" />
                </button>
              </>
            ) : (
              <button
                type="button"
                onClick={() => onUpdateStatus && onUpdateStatus(bot.id, "ACTIVE")}
                className="p-1.5 rounded hover:bg-[#142335] text-slate-400 hover:text-emerald-400 transition-colors"
                title="Reactivar bot"
              >
                <Play className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
        </div>
      ))}
    </div>
  )
}
