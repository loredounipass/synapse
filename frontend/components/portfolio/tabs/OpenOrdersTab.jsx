"use client"

import React from "react"
import { Pencil, XCircle } from "lucide-react"
import { EmptyState, StatusBadge, TabError, fmtNum, fmtTime } from "./format"

export function OpenOrdersTab({ orders, error, loading, onCancel, onEdit }) {
  if (error) return <TabError message={error} />

  if (!loading && orders.length === 0) {
    return (
      <EmptyState
        title="SIN ÓRDENES ABIERTAS"
        hint="Cuando un setup activado envíe una orden a Kraken, aparecerá aquí y podrás modificarla o cancelarla."
      />
    )
  }

  return (
    <div className="overflow-x-auto rounded-xl border border-[#142335]">
      <table className="w-full text-left text-xs text-slate-300">
        <thead className="bg-[#0c1420] text-[11px] uppercase tracking-wider text-slate-400 border-b border-[#142335]">
          <tr>
            <th className="px-3.5 py-3">Par / Tipo</th>
            <th className="px-3.5 py-3">Lado</th>
            <th className="px-3.5 py-3">Cantidad</th>
            <th className="px-3.5 py-3">Precio</th>
            <th className="px-3.5 py-3">Estado</th>
            <th className="px-3.5 py-3">Creada</th>
            <th className="px-3.5 py-3 text-right">Acciones</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-[#142335]">
          {orders.map((order) => {
            const descr = order.descr || {}
            const txid = order.txid
            const status = (order.status || descr.status || "open").toLowerCase()
            return (
              <tr key={txid} className="hover:bg-[#0c1420]/60 transition-colors">
                <td className="px-3.5 py-3 whitespace-nowrap">
                  <div className="font-bold text-slate-100">{descr.pair || "—"}</div>
                  <div className="text-[10px] text-slate-500 uppercase">{descr.type || "—"}</div>
                </td>
                <td className="px-3.5 py-3 whitespace-nowrap">
                  <span className={`font-bold ${descr.type === "buy" ? "text-emerald-400" : "text-rose-400"}`}>
                    {String(descr.type || "").toUpperCase() || "—"}
                  </span>
                </td>
                <td className="px-3.5 py-3 whitespace-nowrap">{fmtNum(order.vol ?? descr.volume, 8)}</td>
                <td className="px-3.5 py-3 whitespace-nowrap">
                  {descr.price ? fmtNum(descr.price) : "Mercado"}
                </td>
                <td className="px-3.5 py-3 whitespace-nowrap">
                  <StatusBadge status={status === "ok" ? "OPEN" : status.toUpperCase()} />
                </td>
                <td className="px-3.5 py-3 whitespace-nowrap text-slate-500">
                  {fmtTime(order.opentm ? order.opentm * 1000 : null)}
                </td>
                <td className="px-3.5 py-3 whitespace-nowrap text-right">
                  <div className="flex items-center justify-end gap-1.5">
                    <button
                      type="button"
                      onClick={() => onEdit && onEdit({ txid, pair: descr.pair, descr })}
                      className="p-1.5 rounded hover:bg-[#142335] text-slate-400 hover:text-[#00f5c4] transition-colors"
                      title="Modificar orden"
                    >
                      <Pencil className="w-3.5 h-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => onCancel && onCancel(txid)}
                      className="p-1.5 rounded hover:bg-[#142335] text-slate-400 hover:text-rose-400 transition-colors"
                      title="Cancelar orden"
                    >
                      <XCircle className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
