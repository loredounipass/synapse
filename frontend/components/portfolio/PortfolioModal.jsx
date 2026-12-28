"use client"

import React, { useState } from "react"
import { Briefcase, X, RefreshCw } from "lucide-react"
import { usePortfolio } from "./usePortfolio"
import { BalancesTab } from "./tabs/BalancesTab"
import { PositionsTab } from "./tabs/PositionsTab"
import { OpenOrdersTab } from "./tabs/OpenOrdersTab"
import { ClosedOrdersTab } from "./tabs/ClosedOrdersTab"
import { TradesTab } from "./tabs/TradesTab"
import { LedgerTab } from "./tabs/LedgerTab"
import { BotsTab } from "./tabs/BotsTab"
import { ExecutionsTab } from "./tabs/ExecutionsTab"
import { OrderEditDialog } from "./OrderEditDialog"

const TABS = [
  { id: "balances", label: "Saldos" },
  { id: "positions", label: "Posiciones" },
  { id: "openOrders", label: "Órdenes Abiertas" },
  { id: "closedOrders", label: "Órdenes Cerradas" },
  { id: "executions", label: "Ejecuciones" },
  { id: "trades", label: "Operaciones" },
  { id: "ledger", label: "Ledger" },
  { id: "bots", label: "Bots" },
]

/**
 * Modal del Portafolio (producción): datos reales de Kraken vía /api/portfolio.
 * Orquestador modular: cada pestaña es un componente independiente que recibe
 * sus datos y handlers desde el hook usePortfolio.
 */
export function PortfolioModal({ isOpen, onClose }) {
  const portfolio = usePortfolio({ enabled: isOpen })
  const [editingOrder, setEditingOrder] = useState(null)

  if (!isOpen) return null

  const {
    balances, summary, positions, openOrders, closedOrders,
    trades, ledger, executions, bots, errors, loading,
    activeTab, setActiveTab, configured, executionEnabled, liveConnected,
    refresh, cancelOrder, editOrder, updateBotStatus,
  } = portfolio

  const equity = summary?.equity

  return (
    <div className="fixed inset-0 z-[105] flex items-center justify-center p-3 sm:p-4 bg-black/80 backdrop-blur-sm animate-in fade-in duration-200">
      <div className="w-full max-w-6xl h-[88dvh] max-h-[94dvh] bg-[#0c1420] border border-[#1b2b3d] rounded-2xl shadow-2xl overflow-hidden font-mono text-slate-200 flex flex-col">
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-[#142335] bg-[#070c14]">
          <div className="flex items-center gap-2.5">
            <div className="p-1.5 rounded-lg bg-emerald-400/10 text-emerald-400 border border-emerald-400/20">
              <Briefcase className="w-4 h-4" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="font-bold text-sm tracking-wide text-slate-100">PORTAFOLIO</span>
                {liveConnected && (
                  <span className="text-[10px] px-2 py-0.5 rounded-full bg-emerald-500/20 text-emerald-300 font-bold flex items-center gap-1">
                    <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
                    LIVE WS
                  </span>
                )}
                {!configured && (
                  <span className="text-[10px] px-2 py-0.5 rounded-full bg-yellow-400/20 text-yellow-300 font-bold">
                    Kraken sin configurar
                  </span>
                )}
                {configured && !executionEnabled && (
                  <span className="text-[10px] px-2 py-0.5 rounded-full bg-rose-400/20 text-rose-300 font-bold">
                    Ejecución en pausa
                  </span>
                )}
              </div>
              <div className="text-[10px] text-slate-400">
                {equity != null
                  ? `Equity: $${Number(equity).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
                  : "Datos reales de tu cuenta Kraken"}
              </div>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={refresh}
              disabled={loading}
              className="p-1.5 rounded-lg hover:bg-[#142335] text-slate-400 hover:text-white transition-colors"
              title="Refrescar"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin text-[#00f5c4]" : ""}`} />
            </button>
            <button
              type="button"
              onClick={onClose}
              className="text-slate-400 hover:text-white p-1 rounded-lg hover:bg-slate-800 transition-colors"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Tabs */}
        <div className="px-6 py-2.5 border-b border-[#142335] bg-[#080d16] overflow-x-auto">
          <div className="flex items-center gap-1">
            {TABS.map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id)}
                className={`px-3 py-1.5 rounded-md font-bold text-xs whitespace-nowrap transition-colors ${
                  activeTab === tab.id
                    ? "bg-[#142335] text-[#00f5c4]"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        {/* Contenido */}
        <div className="flex-1 overflow-y-auto p-6">
          {activeTab === "balances" && (
            <BalancesTab balances={balances} error={errors.balances} loading={loading} />
          )}
          {activeTab === "positions" && (
            <PositionsTab positions={positions} error={errors.positions} loading={loading} />
          )}
          {activeTab === "openOrders" && (
            <OpenOrdersTab
              orders={openOrders}
              error={errors.openOrders}
              loading={loading}
              onCancel={cancelOrder}
              onEdit={setEditingOrder}
            />
          )}
          {activeTab === "closedOrders" && (
            <ClosedOrdersTab orders={closedOrders} error={errors.closedOrders} loading={loading} />
          )}
          {activeTab === "executions" && (
            <ExecutionsTab executions={executions} error={errors.executions} loading={loading} />
          )}
          {activeTab === "trades" && (
            <TradesTab trades={trades} error={errors.trades} loading={loading} />
          )}
          {activeTab === "ledger" && (
            <LedgerTab ledger={ledger} error={errors.ledger} loading={loading} />
          )}
          {activeTab === "bots" && (
            <BotsTab bots={bots} error={errors.bots} loading={loading} onUpdateStatus={updateBotStatus} />
          )}
        </div>

        {/* Footer */}
        <div className="px-6 py-3 border-t border-[#142335] bg-[#070c14] flex flex-wrap items-center justify-between gap-3 text-[11px] text-slate-500">
          <div>
            💡 Las órdenes enviadas desde el{" "}
            <span className="text-yellow-300 font-bold">CENTRO DE ALERTAS SETUP</span> al
            activarse aparecen en <span className="text-emerald-400 font-bold">Ejecuciones</span> y{" "}
            <span className="text-emerald-400 font-bold">Órdenes Abiertas</span>.
          </div>
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-1.5 rounded-lg bg-[#142335] text-slate-300 text-xs font-semibold hover:bg-[#1b2b3d] transition-colors"
          >
            Cerrar
          </button>
        </div>
      </div>

      <OrderEditDialog
        isOpen={Boolean(editingOrder)}
        onClose={() => setEditingOrder(null)}
        onSubmit={editOrder}
        order={editingOrder}
      />
    </div>
  )
}
