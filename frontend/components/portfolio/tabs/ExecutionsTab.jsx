"use client"

import React from "react"
import { EmptyState, StatusBadge, TabError, fmtNum, fmtPrice, fmtTime } from "./format"

/**
 * Órdenes registradas por Synapse (capa de ejecución): las enviadas a Kraken
 * desde setups activados. Distingue el venue (SPOT vs PERP/futuros) y muestra
 * margen/apalancamiento cuando aplica (perpetuos).
 */
export function ExecutionsTab({ executions, error, loading }) {
  if (error) return <TabError message={error} />

  if (!loading && executions.length === 0) {
    return (
      <EmptyState
        title="SIN EJECUCIONES REGISTRADAS"
        hint="Cuando un setup activado envíe una orden a Kraken (spot o futuros), quedará registrada aquí con su identificador y estado."
      />
    )
  }

  return (
    <div className="overflow-x-auto rounded-xl border border-[#142335]">
      <table className="w-full text-left text-xs text-slate-300">
        <thead className="bg-[#0c1420] text-[11px] uppercase tracking-wider text-slate-400 border-b border-[#142335]">
          <tr>
            <th className="px-3.5 py-3">Activo / Dirección</th>
            <th className="px-3.5 py-3">Venue</th>
            <th className="px-3.5 py-3">Tipo</th>
            <th className="px-3.5 py-3">Cantidad</th>
            <th className="px-3.5 py-3">Entrada</th>
            <th className="px-3.5 py-3">Estado</th>
            <th className="px-3.5 py-3">ID Kraken</th>
            <th className="px-3.5 py-3">Enviada</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-[#142335]">
          {executions.map((order) => {
            const isPerp = String(order.market || "").toLowerCase() === "crypto_perp"
            return (
              <tr key={order.id} className="hover:bg-[#0c1420]/60 transition-colors">
                <td className="px-3.5 py-3 whitespace-nowrap">
                  <div className="flex items-center gap-1.5">
                    <span className="font-bold text-slate-100">{order.symbol}</span>
                    <span className={`text-[9px] font-bold px-1.5 py-0.5 rounded ${order.direction === "LONG" ? "bg-emerald-500/20 text-emerald-400" : "bg-rose-500/20 text-rose-400"}`}>
                      {order.direction}
                    </span>
                  </div>
                </td>
                <td className="px-3.5 py-3 whitespace-nowrap">
                  <span className={`text-[9px] font-bold px-1.5 py-0.5 rounded ${isPerp ? "bg-violet-500/20 text-violet-300" : "bg-sky-500/20 text-sky-300"}`}>
                    {isPerp ? "PERP" : "SPOT"}
                  </span>
                </td>
                <td className="px-3.5 py-3 whitespace-nowrap uppercase text-slate-400">{order.order_type}</td>
                <td className="px-3.5 py-3 whitespace-nowrap">
                  {fmtNum(order.quantity, 8)}
                  {isPerp && (order.leverage || order.margin_usd) ? (
                    <div className="text-[10px] text-slate-500">
                      {order.margin_usd ? `${fmtNum(order.margin_usd, 2)} USD` : ""}
                      {order.leverage ? ` · ${order.leverage}x` : ""}
                    </div>
                  ) : null}
                </td>
                <td className="px-3.5 py-3 whitespace-nowrap">
                  {order.entry_price ? fmtPrice(order.entry_price) : "—"}
                  {order.avg_fill_price ? (
                    <div className="text-[10px] text-slate-500">Fill: {fmtPrice(order.avg_fill_price)}</div>
                  ) : null}
                </td>
                <td className="px-3.5 py-3 whitespace-nowrap">
                  <StatusBadge status={order.status} />
                  {order.error && (
                    <div className="text-[10px] text-rose-400/80 max-w-[180px] truncate" title={order.error}>{order.error}</div>
                  )}
                </td>
                <td className="px-3.5 py-3 whitespace-nowrap text-slate-500 max-w-[120px] truncate" title={order.kraken_txid || ""}>
                  {order.kraken_txid || "—"}
                </td>
                <td className="px-3.5 py-3 whitespace-nowrap text-slate-500">{fmtTime(order.sent_at || order.created_at)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
