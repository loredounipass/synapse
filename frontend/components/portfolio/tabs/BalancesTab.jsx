"use client"

import React from "react"
import { Wallet } from "lucide-react"
import { EmptyState, TabError, fmtNum } from "./format"

export function BalancesTab({ balances, error, loading }) {
  if (error) return <TabError message={error} />

  const entries = balances ? Object.entries(balances) : []
  if (!loading && entries.length === 0) {
    return (
      <EmptyState
        title="SIN SALDOS PARA MOSTRAR"
        hint="Configura KRAKENAPI y KRAKENAPI_SECRET en backend/.env y reinicia el backend para ver tus saldos reales de Kraken."
      />
    )
  }

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-2">
        {entries.map(([asset, value]) => (
          <div key={asset} className="p-3 rounded-lg bg-[#070c14] border border-[#142335]">
            <div className="flex items-center gap-1.5 text-[10px] text-slate-400 uppercase tracking-wider">
              <Wallet className="w-3 h-3 text-[#00f5c4]" />
              {asset}
            </div>
            <div className="text-sm font-bold text-white mt-1">{fmtNum(value, 8)}</div>
          </div>
        ))}
      </div>
      {entries.length === 0 && (
        <div className="text-xs text-slate-500 italic">Cargando saldos…</div>
      )}
    </div>
  )
}
