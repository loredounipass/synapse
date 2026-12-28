"use client"

import React from "react"
import { TrendingUp, TrendingDown } from "lucide-react"
import { EmptyState, TabError, fmtPrice, fmtNum, fmtUsd, fmtPct } from "./format"

export function PositionsTab({ positions, error, loading }) {
  if (error) return <TabError message={error} />

  if (!loading && positions.length === 0) {
    return (
      <EmptyState
        title="SIN POSICIONES ABIERTAS"
        hint="Las posiciones se construyen desde tus saldos reales de Kraken y las ejecuciones de tus setups."
      />
    )
  }

  return (
    <div className="overflow-x-auto rounded-xl border border-[#142335]">
      <table className="w-full text-left text-xs text-slate-300">
        <thead className="bg-[#0c1420] text-[11px] uppercase tracking-wider text-slate-400 border-b border-[#142335]">
          <tr>
            <th className="px-3.5 py-3">Activo</th>
            <th className="px-3.5 py-3">Balance</th>
            <th className="px-3.5 py-3">Entrada</th>
            <th className="px-3.5 py-3">Actual</th>
            <th className="px-3.5 py-3 text-right">P&L</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-[#142335]">
          {positions.map((pos) => {
            const isPositive = (pos.pnl ?? 0) >= 0
            return (
              <tr key={pos.asset} className="hover:bg-[#0c1420]/60 transition-colors">
                <td className="px-3.5 py-3 whitespace-nowrap">
                  <div className="flex items-center gap-2">
                    <span className={`p-1 rounded ${isPositive ? "bg-emerald-500/20 text-emerald-400" : "bg-rose-500/20 text-rose-400"}`}>
                      {isPositive ? <TrendingUp className="w-3.5 h-3.5" /> : <TrendingDown className="w-3.5 h-3.5" />}
                    </span>
                    <div>
                      <div className="font-bold text-slate-100">{pos.symbol}</div>
                      <div className="text-[10px] text-slate-500">
                        {pos.has_execution ? "Con ejecución Synapse" : "Solo balance"}
                      </div>
                    </div>
                  </div>
                </td>
                <td className="px-3.5 py-3 whitespace-nowrap font-semibold">{fmtNum(pos.balance, 8)}</td>
                <td className="px-3.5 py-3 whitespace-nowrap">{pos.entry_price ? fmtPrice(pos.entry_price) : "—"}</td>
                <td className="px-3.5 py-3 whitespace-nowrap">{pos.current_price ? fmtPrice(pos.current_price) : "—"}</td>
                <td className="px-3.5 py-3 whitespace-nowrap text-right">
                  {pos.pnl != null ? (
                    <div>
                      <div className={`font-bold ${isPositive ? "text-emerald-400" : "text-rose-400"}`}>{fmtUsd(pos.pnl)}</div>
                      <div className={`text-[10px] ${isPositive ? "text-emerald-400/80" : "text-rose-400/80"}`}>{fmtPct(pos.pnl_percent)}</div>
                    </div>
                  ) : (
                    <span className="text-slate-500">—</span>
                  )}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
