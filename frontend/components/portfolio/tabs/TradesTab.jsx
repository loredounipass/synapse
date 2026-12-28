"use client"

import React from "react"
import { EmptyState, TabError, fmtNum, fmtTime } from "./format"

export function TradesTab({ trades, error, loading }) {
  if (error) return <TabError message={error} />

  if (!loading && trades.length === 0) {
    return (
      <EmptyState
        title="SIN OPERACIONES EJECUTADAS"
        hint="Tus fills ejecutados en Kraken (precio, volumen, comisión) aparecerán aquí."
      />
    )
  }

  return (
    <div className="overflow-x-auto rounded-xl border border-[#142335]">
      <table className="w-full text-left text-xs text-slate-300">
        <thead className="bg-[#0c1420] text-[11px] uppercase tracking-wider text-slate-400 border-b border-[#142335]">
          <tr>
            <th className="px-3.5 py-3">Par</th>
            <th className="px-3.5 py-3">Lado</th>
            <th className="px-3.5 py-3">Tipo</th>
            <th className="px-3.5 py-3">Precio</th>
            <th className="px-3.5 py-3">Volumen</th>
            <th className="px-3.5 py-3">Costo</th>
            <th className="px-3.5 py-3">Comisión</th>
            <th className="px-3.5 py-3">Fecha</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-[#142335]">
          {trades.map((trade, idx) => (
            <tr key={trade.txid || idx} className="hover:bg-[#0c1420]/60 transition-colors">
              <td className="px-3.5 py-3 whitespace-nowrap font-bold text-slate-100">{trade.pair || "—"}</td>
              <td className="px-3.5 py-3 whitespace-nowrap">
                <span className={`font-bold ${trade.type === "buy" ? "text-emerald-400" : "text-rose-400"}`}>
                  {String(trade.type || "").toUpperCase() || "—"}
                </span>
              </td>
              <td className="px-3.5 py-3 whitespace-nowrap uppercase text-slate-400">{trade.ordertype || "—"}</td>
              <td className="px-3.5 py-3 whitespace-nowrap">{fmtNum(trade.price)}</td>
              <td className="px-3.5 py-3 whitespace-nowrap">{fmtNum(trade.vol, 8)}</td>
              <td className="px-3.5 py-3 whitespace-nowrap">{fmtNum(trade.cost, 2)}</td>
              <td className="px-3.5 py-3 whitespace-nowrap text-slate-500">{fmtNum(trade.fee, 6)}</td>
              <td className="px-3.5 py-3 whitespace-nowrap text-slate-500">
                {fmtTime(trade.time ? trade.time * 1000 : null)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
