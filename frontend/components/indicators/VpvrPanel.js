"use client"

import React, { useState } from "react"
import { BarChart3, Layers, Target, Shield } from "lucide-react"
import IndicatorCard from "@/components/indicators/IndicatorCard"
import { formatLevel, formatVolume } from "@/components/indicators/indicatorFormatters"

/**
 * VPVR (Volume Profile Visible Range) con Number of Rows (número de filas).
 * Muestra la distribución horizontal del volumen real negociado por nivel de precio:
 * - POC (Point of Control): Nivel de mayor volumen acumulado.
 * - VAH (Value Area High): Límite superior del área de valor (% del payload).
 * - VAL (Value Area Low): Límite inferior del área de valor (% del payload).
 * - Barras bicolores: volumen partido por DIRECCIÓN DE VELA (Up/Verde vs
 *   Down/Rojo), NO por agresor del tape ejecutado. Rango plano sin dirección
 *   → barra neutral gris (el backend ya no fabrica un split 50/50).
 */
const VpvrPanel = ({ datos = {}, dec = 2 }) => {
  const vpvr = datos.vpvr || {}
  const rows = Array.isArray(vpvr.rows) ? vpvr.rows : []
  const poc = vpvr.poc
  const vah = vpvr.vah
  const val = vpvr.val
  const numRows = vpvr.num_rows || (rows.length > 0 ? rows.length : 24)
  const totalVolume = vpvr.total_volume || 0
  const currentPrice = Number(datos.precio)
  // El % del área de valor viene del payload (default estándar 70%): antes
  // estaba hardcodeado en las etiquetas y mentiría si cambia el parámetro.
  const vaPct = Number.isFinite(Number(vpvr.value_area_percent))
    ? Number(vpvr.value_area_percent)
    : 70

  // Max volume in any row for scaling bar widths
  const maxRowVolume = rows.reduce((max, r) => Math.max(max, r.total_volume || 0), 0) || 1

  return (
    <div className="grid grid-cols-1 gap-4">
      <IndicatorCard
        title="VPVR · VOLUME PROFILE VISIBLE RANGE"
        icon={<BarChart3 className="w-3.5 h-3.5 text-[#00f5c4]" />}
        badge={
          <span className="bg-[#00f5c4]/10 text-[#00f5c4] border border-[#00f5c4]/30 px-2 py-0.5 rounded-full text-[10px] font-mono font-bold">
            {numRows} ROWS · {vaPct}% VA
          </span>
        }
        footerLeft={
          <span className="flex items-center gap-1.5">
            <span className="w-2 h-2 rounded-full bg-[#ff3b69] inline-block shadow-[0_0_6px_#ff3b69]" />
            <strong className="text-white">POC:</strong> Point of Control (Highest Volume Node)
          </span>
        }
        footerRight={
          <span className="flex items-center gap-1.5">
            <span className="w-2 h-2 rounded-sm bg-cyan-400/40 inline-block border border-cyan-400/60" />
            <strong className="text-white">VAH/VAL:</strong> {vaPct}% Value Area Range
          </span>
        }
      >
        {/* Metric summary badges */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-2 mb-3 font-mono text-xs">
          <div className="p-2 rounded-md bg-[#0a1420] border border-[#142335] flex flex-col justify-between">
            <span className="text-[10px] text-slate-400 uppercase tracking-wider">POC (Point of Control)</span>
            <div className="flex items-center justify-between mt-1">
              <span className="text-white font-bold text-xs">{formatLevel(poc, dec)}</span>
              <span className="text-[10px] px-1 rounded bg-[#ff3b69]/15 text-[#ff3b69] font-bold">MAX VOL</span>
            </div>
          </div>

          <div className="p-2 rounded-md bg-[#0a1420] border border-[#142335] flex flex-col justify-between">
            <span className="text-[10px] text-slate-400 uppercase tracking-wider">VAH (Value Area High)</span>
            <div className="flex items-center justify-between mt-1">
              <span className="text-white font-bold text-xs">{formatLevel(vah, dec)}</span>
              <span className="text-[10px] px-1 rounded bg-cyan-400/15 text-cyan-400 font-bold">{vaPct}% TOP</span>
            </div>
          </div>

          <div className="p-2 rounded-md bg-[#0a1420] border border-[#142335] flex flex-col justify-between">
            <span className="text-[10px] text-slate-400 uppercase tracking-wider">VAL (Value Area Low)</span>
            <div className="flex items-center justify-between mt-1">
              <span className="text-white font-bold text-xs">{formatLevel(val, dec)}</span>
              <span className="text-[10px] px-1 rounded bg-cyan-400/15 text-cyan-400 font-bold">{vaPct}% BOT</span>
            </div>
          </div>

          <div className="p-2 rounded-md bg-[#0a1420] border border-[#142335] flex flex-col justify-between">
            <span className="text-[10px] text-slate-400 uppercase tracking-wider">Total Profile Volume</span>
            <div className="flex items-center justify-between mt-1">
              <span className="text-white font-bold text-xs">{formatVolume(totalVolume)}</span>
              <span className="text-[10px] px-1 rounded bg-slate-800 text-slate-300 font-bold">ALL ROWS</span>
            </div>
          </div>
        </div>

        {/* Profile Rows visualization */}
        {rows.length === 0 ? (
          <div className="text-center py-6 text-slate-400 text-xs font-mono">
            Esperando datos de velas para calcular el perfil de volumen visible...
          </div>
        ) : (
          <div className="space-y-1 font-mono text-[11px] max-h-80 overflow-y-auto pr-1">
            {rows.map((row, idx) => {
              const buyPct = maxRowVolume > 0 ? (row.buy_volume / maxRowVolume) * 100 : 0
              const sellPct = maxRowVolume > 0 ? (row.sell_volume / maxRowVolume) * 100 : 0
              const isCurrentPriceNear =
                Number.isFinite(currentPrice) &&
                currentPrice >= row.price_low &&
                currentPrice <= row.price_high

              return (
                <div
                  key={idx}
                  className={`flex items-center justify-between p-1 rounded transition-colors ${
                    row.is_poc
                      ? "bg-[#ff3b69]/10 border border-[#ff3b69]/30 shadow-[0_0_8px_rgba(255,59,105,0.15)]"
                      : row.in_value_area
                      ? "bg-cyan-500/5 hover:bg-cyan-500/10 border border-cyan-500/15"
                      : "bg-[#0b121e]/40 hover:bg-[#0b121e] border border-transparent"
                  }`}
                >
                  {/* Left: Price and markers */}
                  <div className="w-28 flex items-center gap-1.5 flex-shrink-0">
                    {row.is_poc ? (
                      <span className="text-[9px] px-1 rounded bg-[#ff3b69] text-white font-bold tracking-tighter">
                        POC
                      </span>
                    ) : isCurrentPriceNear ? (
                      <span className="text-[9px] px-1 rounded bg-amber-400 text-black font-bold tracking-tighter">
                        SPOT
                      </span>
                    ) : (
                      <span className="w-1.5 h-1.5 rounded-full bg-slate-600 inline-block" />
                    )}
                    <span
                      className={`tabular-nums ${
                        row.is_poc
                          ? "text-[#ff3b69] font-bold"
                          : isCurrentPriceNear
                          ? "text-amber-300 font-bold"
                          : row.in_value_area
                          ? "text-cyan-200"
                          : "text-slate-400"
                      }`}
                    >
                      {formatLevel(row.price, dec)}
                    </span>
                  </div>

                  {/* Center: volumen partido por DIRECCIÓN DE VELA (Up/Down).
                      Rango plano sin dirección: barra neutral gris (el backend
                      ya no fabrica un split 50/50 inexistente). */}
                  <div className="flex-1 mx-3 flex items-center h-3.5 bg-slate-900/60 rounded overflow-hidden">
                    {row.buy_volume + row.sell_volume <= 0 ? (
                      <div
                        style={{ width: `${(row.total_volume / maxRowVolume) * 100}%` }}
                        className="h-full bg-slate-500/50"
                        title="Sin dirección determinable (rango plano): volumen no atribuible a velas up/down"
                      />
                    ) : (
                      <>
                        {/* Volumen de velas alcistas (up) */}
                        <div
                          style={{ width: `${buyPct}%` }}
                          className={`h-full ${
                            row.is_poc
                              ? "bg-[#00f5c4] shadow-[0_0_6px_#00f5c4]"
                              : "bg-[#00f5c4]/80"
                          }`}
                          title={`Up-candle vol: ${formatVolume(row.buy_volume)}`}
                        />
                        {/* Volumen de velas bajistas (down) */}
                        <div
                          style={{ width: `${sellPct}%` }}
                          className={`h-full ${
                            row.is_poc
                              ? "bg-[#ff3b69] shadow-[0_0_6px_#ff3b69]"
                              : "bg-[#ff3b69]/80"
                          }`}
                          title={`Down-candle vol: ${formatVolume(row.sell_volume)}`}
                        />
                      </>
                    )}
                  </div>

                  {/* Right: Total volume & percentage */}
                  <div className="w-24 text-right flex items-center justify-end gap-1.5 flex-shrink-0">
                    <span className="text-white font-medium tabular-nums text-[10px]">
                      {formatVolume(row.total_volume)}
                    </span>
                    <span className="text-[9px] text-slate-400 tabular-nums">
                      ({row.volume_percent}%)
                    </span>
                  </div>
                </div>
              )
            })}
          </div>
        )}

        {/* Nota metodológica: las barras NO son tape ejecutado */}
        <div className="pt-2 mt-2 border-t border-[#142335] text-[9px] text-slate-500 font-mono leading-relaxed">
          Buy/Sell bars = volume split by CANDLE DIRECTION (up/down), not executed taker tape · POC = highest-volume row · VAH/VAL = {vaPct}% value area around POC
        </div>
      </IndicatorCard>
    </div>
  )
}

export default React.memo(VpvrPanel)
