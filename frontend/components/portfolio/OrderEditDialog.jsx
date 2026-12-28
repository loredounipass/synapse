"use client"

import React, { useState, useEffect } from "react"
import { Pencil, X } from "lucide-react"

/**
 * Diálogo para modificar una orden abierta de Kraken (precio / price2).
 * Solo órdenes límite: el par se resuelve desde la propia orden.
 */
export function OrderEditDialog({ isOpen, onClose, onSubmit, order }) {
  const [price, setPrice] = useState("")
  const [price2, setPrice2] = useState("")
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (isOpen && order) {
      setPrice(order.descr?.price != null ? String(order.descr.price) : "")
      setPrice2(order.descr?.price2 != null ? String(order.descr.price2) : "")
    }
  }, [isOpen, order])

  if (!isOpen || !order) return null

  const handleSubmit = async (e) => {
    e.preventDefault()
    setSaving(true)
    const payload = { pair: order.pair }
    if (price.trim() !== "") payload.price = Number(price)
    if (price2.trim() !== "") payload.price2 = Number(price2)
    const ok = await onSubmit(order.txid, payload)
    setSaving(false)
    if (ok) onClose()
  }

  return (
    <div className="fixed inset-0 z-[160] flex items-center justify-center p-4 bg-black/85 backdrop-blur-sm animate-in fade-in duration-200">
      <div className="w-full max-w-md bg-[#0c1420] border border-[#1b2b3d] rounded-xl shadow-2xl overflow-hidden font-mono text-slate-200">
        <div className="flex items-center justify-between px-5 py-4 border-b border-[#142335] bg-[#070c14]">
          <div className="flex items-center gap-2 text-[#00f5c4] font-bold text-sm">
            <Pencil className="w-4 h-4" />
            <span>MODIFICAR ORDEN</span>
          </div>
          <button type="button" onClick={onClose} className="text-slate-400 hover:text-white p-1">
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-5 space-y-4">
          <div className="p-3 rounded-lg bg-[#070c14] border border-[#142335] text-xs">
            <div className="text-slate-400">
              Par: <span className="font-bold text-slate-100">{order.pair}</span>
            </div>
            <div className="text-slate-400 mt-1">
              TxID: <span className="text-slate-300 break-all">{order.txid}</span>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-slate-400 mb-1 text-xs font-semibold">Nuevo precio</label>
              <input
                type="number"
                step="any"
                value={price}
                onChange={(e) => setPrice(e.target.value)}
                className="w-full bg-[#070c14] border border-[#1b2b3d] rounded-lg px-3 py-2 text-slate-100 focus:outline-none focus:border-[#00f5c4]"
                placeholder="Ej: 104250.00"
              />
            </div>
            <div>
              <label className="block text-slate-400 mb-1 text-xs font-semibold">Nuevo price2</label>
              <input
                type="number"
                step="any"
                value={price2}
                onChange={(e) => setPrice2(e.target.value)}
                className="w-full bg-[#070c14] border border-[#1b2b3d] rounded-lg px-3 py-2 text-slate-100 focus:outline-none focus:border-[#00f5c4]"
                placeholder="Opcional"
              />
            </div>
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-lg bg-[#142335] text-slate-300 text-xs font-semibold hover:bg-[#1b2b3d] transition-colors"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={saving || (price.trim() === "" && price2.trim() === "")}
              className="px-5 py-2 rounded-lg bg-[#00f5c4] text-[#070c14] font-bold text-xs hover:bg-[#33f7d0] transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {saving ? "Guardando…" : "GUARDAR CAMBIOS"}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
