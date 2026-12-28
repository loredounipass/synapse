"use client"

import React from "react"
import { EmptyState, TabError, fmtNum, fmtTime } from "./format"

const TYPE_LABELS = {
  deposit: "Depósito",
  withdrawal: "Retiro",
  trade: "Trade",
  transfer: "Transferencia",
  fee: "Comisión",
  rebate: "Rebate",
  adjustment: "Ajuste",
}

export function LedgerTab({ ledger, error, loading }) {
  if (error) return <TabError message={error} />

  if (!loading && ledger.length === 0) {
    return (
      <EmptyState
        title="SIN MOVIMIENTOS EN EL LIBRO MAYOR"
        hint="Depósitos, retiros, trades, comisiones y ajustes de tu cuenta Kraken aparecerán aquí."
      />
    )
  }

  return (
    <div className="overflow-x-auto rounded-xl border border-[#142335]">
      <table className="w-full text-left text-xs text-slate-300">
        <thead className="bg-[#0c1420] text-[11px] uppercase tracking-wider text-slate-400 border-b border-[#142335]">
          <tr>
            <th className="px-3.5 py-3">Activo</th>
            <th className="px-3.5 py-3">Tipo</th>
            <th className="px-3.5 py-3">Ref</th>
            <th className="px-3.5 py-3">Cambio</th>
            <th className="px-3.5 py-3">Balance</th>
            <th className="px-3.5 py-3">Fecha</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-[#142335]">
          {ledger.map((entry, idx) => {
            const change = Number(entry.amount ?? 0)
            const isPositive = change >= 0
            return (
              <tr key={entry.id || idx} className="hover:bg-[#0c1420]/60 transition-colors">
                <td className="px-3.5 py-3 whitespace-nowrap font-bold text-slate-100">{entry.asset || "—"}</td>
                <td className="px-3.5 py-3 whitespace-nowrap uppercase text-slate-400">
                  {TYPE_LABELS[String(entry.type || "").toLowerCase()] || entry.type || "—"}
                </td>
                <td className="px-3.5 py-3 whitespace-nowrap text-slate-500 max-w-[140px] truncate" title={entry.refid || ""}>
                  {entry.refid || "—"}
                </td>
                <td className={`px-3.5 py-3 whitespace-nowrap font-semibold ${isPositive ? "text-emerald-400" : "text-rose-400"}`}>
                  {isPositive ? "+" : ""}{fmtNum(change, 8)}
                </td>
                <td className="px-3.5 py-3 whitespace-nowrap">{fmtNum(entry.balance, 8)}</td>
                <td className="px-3.5 py-3 whitespace-nowrap text-slate-500">
                  {fmtTime(entry.time ? entry.time * 1000 : null)}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
