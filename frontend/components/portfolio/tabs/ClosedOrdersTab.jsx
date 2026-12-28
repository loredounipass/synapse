"use client"

import React from "react"
import { EmptyState, StatusBadge, TabError, fmtNum, fmtTime } from "./format"

export function ClosedOrdersTab({ orders, error, loading }) {
  if (error) return <TabError message={error} />

  if (!loading && orders.length === 0) {
    return (
      <EmptyState
        title="SIN ÓRDENES CERRADAS"
        hint="El historial de órdenes cerradas (ejecutadas, canceladas o expiradas) de tu cuenta Kraken aparecerá aquí."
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
            <th className="px-3.5 py-3">Costo</th>
            <th className="px-3.5 py-3">Estado</th>
            <th className="px-3.5 py-3">Cerrada</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-[#142335]">
          {orders.map((order, idx) => {
            const executed = order.executed || {}
            const status = (order.status || "").toLowerCase()
            return (
              <tr key={order.txid || idx} className="hover:bg-[#0c1420]/60 transition-colors">
                <td className="px-3.5 py-3 whitespace-nowrap">
                  <div className="font-bold text-slate-100">{order.descr?.pair || "—"}</div>
                  <div className="text-[10px] text-slate-500 uppercase">{order.descr?.type || "—"}</div>
                </td>
                <td className="px-3.5 py-3 whitespace-nowrap">
                  <span className={`font-bold ${order.descr?.type === "buy" ? "text-emerald-400" : "text-rose-400"}`}>
                    {String(order.descr?.type || "").toUpperCase() || "—"}
                  </span>
                </td>
                <td className="px-3.5 py-3 whitespace-nowrap">
                  {fmtNum(executed.volume ?? order.descr?.volume, 8)}
                </td>
                <td className="px-3.5 py-3 whitespace-nowrap">
                  {executed.price != null ? fmtNum(executed.price) : order.descr?.price ? fmtNum(order.descr.price) : "—"}
                </td>
                <td className="px-3.5 py-3 whitespace-nowrap">
                  {executed.cost != null ? fmtNum(executed.cost, 2) : "—"}
                </td>
                <td className="px-3.5 py-3 whitespace-nowrap">
                  <StatusBadge status={status.toUpperCase() || "—"} />
                </td>
                <td className="px-3.5 py-3 whitespace-nowrap text-slate-500">
                  {fmtTime(order.closedtm ? order.closedtm * 1000 : null)}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
