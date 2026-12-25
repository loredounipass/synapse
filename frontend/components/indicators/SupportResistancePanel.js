"use client"

import React, { useState } from "react"
import { Shield, Target, Compass } from "lucide-react"
import IndicatorCard from "@/components/indicators/IndicatorCard"
import { formatLevel, levelDistance } from "@/components/indicators/indicatorFormatters"

// Distancia % de un nivel respecto al precio actual: levelDistance(nivel, precio)
// = (nivel - precio)/precio. El signo lo aporta el propio numero (negativo si el
// nivel esta por debajo del precio, positivo si esta por encima), evitando el
// doble signo al cruzar un nivel (antes: "--0.29%" / "+-1.20%").
const signedPct = (v) => {
  const n = Number(v)
  if (!Number.isFinite(n)) return v
  return n > 0 ? `+${v}` : v
}

// Fila de niveles pivote: PIVOT POINT (P) Central, soportes (S1-S3) y resistencias (R1-R3)
// con soporte para selector entre Pivotes Clásicos (Floor) y Fibonacci.
// Convención de color (igual que el resto del terminal y que el panel de
// Bollinger): SOPORTES = verde/cian (demanda, lado de compra) y RESISTENCIAS =
// rojo (oferta, lado de venta). Antes estaba al revés. Los % de distancia se
// colorean por signo: bajo el precio = rojo, sobre el precio = cian.
const SupportResistancePanel = ({ datos = {}, dec = 2 }) => {
  const [pivotMode, setPivotMode] = useState("classic") // "classic" | "fibonacci"

  const spotPrice = Number(datos.precio)
  const pivotData = datos.pivots || {}
  const classicPivots = pivotData.classic || {}
  const fibPivots = pivotData.fibonacci || {}

  // Pivote Central P
  const pVal = datos.pivot ?? classicPivots.p ?? fibPivots.p
  const hasPivot = pVal != null && Number.isFinite(Number(pVal))
  const isAboveP = hasPivot && Number.isFinite(spotPrice) ? spotPrice >= Number(pVal) : null
  const pDistance = hasPivot ? levelDistance(pVal, spotPrice) : null

  // Niveles según el modo seleccionado (Classic o Fibonacci)
  const isFib = pivotMode === "fibonacci"
  const currentLevels = isFib ? fibPivots : classicPivots

  const s1Val = isFib ? (fibPivots.s1 ?? datos.s1) : (classicPivots.s1 ?? datos.s1)
  const s2Val = isFib ? (fibPivots.s2 ?? datos.s2) : (classicPivots.s2 ?? datos.s2)
  const s3Val = isFib ? (fibPivots.s3 ?? datos.s3) : (classicPivots.s3 ?? datos.s3)

  const r1Val = isFib ? (fibPivots.r1 ?? datos.r1) : (classicPivots.r1 ?? datos.r1)
  const r2Val = isFib ? (fibPivots.r2 ?? datos.r2) : (classicPivots.r2 ?? datos.r2)
  const r3Val = isFib ? (fibPivots.r3 ?? datos.r3) : (classicPivots.r3 ?? datos.r3)

  const supports = [
    { level: "S1", label: isFib ? "38.2%" : "STR", value: s1Val, distance: levelDistance(s1Val, spotPrice) },
    { level: "S2", label: isFib ? "61.8%" : "MED", value: s2Val, distance: levelDistance(s2Val, spotPrice) },
    { level: "S3", label: isFib ? "100%" : "WK", value: s3Val, distance: levelDistance(s3Val, spotPrice) },
  ]

  const resistances = [
    { level: "R1", label: isFib ? "38.2%" : "STR", value: r1Val, distance: levelDistance(r1Val, spotPrice) },
    { level: "R2", label: isFib ? "61.8%" : "MED", value: r2Val, distance: levelDistance(r2Val, spotPrice) },
    { level: "R3", label: isFib ? "100%" : "WK", value: r3Val, distance: levelDistance(r3Val, spotPrice) },
  ]

  return (
    <div className="space-y-3">
      {/* Central Pivot Point Header Banner */}
      {hasPivot && (
        <div className="flex flex-wrap items-center justify-between bg-[#0a1420] p-3 rounded-lg border border-[#142335] font-mono text-xs gap-3">
          <div className="flex items-center gap-2.5">
            <div className="w-6 h-6 rounded-md bg-amber-400/10 border border-amber-400/30 flex items-center justify-center text-amber-400">
              <Compass className="w-3.5 h-3.5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="text-white font-bold text-xs uppercase tracking-wider">PIVOT POINT (P)</span>
                <span
                  className={`text-[10px] px-2 py-0.5 rounded-full font-bold tracking-wider ${
                    isAboveP
                      ? "bg-[#00f5c4]/15 text-[#00f5c4] border border-[#00f5c4]/30"
                      : "bg-[#ff3b69]/15 text-[#ff3b69] border border-[#ff3b69]/30"
                  }`}
                >
                  {isAboveP ? "ABOVE P · BULLISH" : "BELOW P · BEARISH"}
                </span>
              </div>
              <span className="text-[10px] text-slate-400">Punto Pivote Diario Central de Referencia</span>
            </div>
          </div>

          <div className="flex items-center gap-4">
            {/* Mode switch */}
            <div className="flex items-center bg-[#070c14] p-0.5 rounded border border-[#142335] text-[10px]">
              <button
                type="button"
                onClick={() => setPivotMode("classic")}
                className={`px-2 py-1 rounded transition-colors ${
                  !isFib ? "bg-amber-400/20 text-amber-300 font-bold" : "text-slate-400 hover:text-white"
                }`}
              >
                CLASSIC
              </button>
              <button
                type="button"
                onClick={() => setPivotMode("fibonacci")}
                className={`px-2 py-1 rounded transition-colors ${
                  isFib ? "bg-[#00f5c4]/20 text-[#00f5c4] font-bold" : "text-slate-400 hover:text-white"
                }`}
              >
                FIBONACCI
              </button>
            </div>

            {/* Price & Distance */}
            <div className="text-right">
              <div className="text-white font-bold text-sm tabular-nums">
                {formatLevel(pVal, dec)}
              </div>
              <div
                className={`text-[10px] tabular-nums ${
                  isAboveP ? "text-[#00f5c4]" : "text-[#ff3b69]"
                }`}
              >
                {signedPct(pDistance)}%
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Support and Resistance Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {/* Support */}
        <IndicatorCard
          title={isFib ? "FIBONACCI SUPPORT LEVELS" : "CLASSIC SUPPORT LEVELS"}
          icon={<Shield className="w-3.5 h-3.5 text-[#00f5c4]" />}
          badge={
            <span className="bg-[#00f5c4]/10 text-[#00f5c4] border border-[#00f5c4]/30 px-2 py-0.5 rounded-full text-[10px] font-mono font-bold">
              {isFib ? "FIBONACCI" : "CLASSIC PIVOT"}
            </span>
          }
        >
          <div className="space-y-1.5 font-mono">
            {supports.map((support) => (
              <div
                key={support.level}
                className="flex items-center justify-between bg-[#00f5c4]/5 hover:bg-[#00f5c4]/10 transition-colors p-2 rounded-md border border-[#00f5c4]/15"
              >
                <div className="flex items-center gap-2">
                  <span className="text-[#00f5c4] font-bold text-xs">{support.level}</span>
                  <span className="text-[9px] text-slate-300 uppercase">[{support.label}]</span>
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-white font-medium text-xs tabular-nums">
                    {formatLevel(support.value, dec)}
                  </span>
                  <span className="text-[10px] text-[#ff3b69] tabular-nums">
                    {signedPct(support.distance)}%
                  </span>
                </div>
              </div>
            ))}
          </div>
        </IndicatorCard>

        {/* Resistance */}
        <IndicatorCard
          title={isFib ? "FIBONACCI RESISTANCE LEVELS" : "CLASSIC RESISTANCE LEVELS"}
          icon={<Target className="w-3.5 h-3.5 text-[#ff3b69]" />}
          badge={
            <span className="bg-[#ff3b69]/10 text-[#ff3b69] border border-[#ff3b69]/30 px-2 py-0.5 rounded-full text-[10px] font-mono font-bold">
              {isFib ? "FIBONACCI" : "CLASSIC PIVOT"}
            </span>
          }
        >
          <div className="space-y-1.5 font-mono">
            {resistances.map((resistance) => (
              <div
                key={resistance.level}
                className="flex items-center justify-between bg-[#ff3b69]/5 hover:bg-[#ff3b69]/10 transition-colors p-2 rounded-md border border-[#ff3b69]/15"
              >
                <div className="flex items-center gap-2">
                  <span className="text-[#ff3b69] font-bold text-xs">{resistance.level}</span>
                  <span className="text-[9px] text-slate-300 uppercase">[{resistance.label}]</span>
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-white font-medium text-xs tabular-nums">
                    {formatLevel(resistance.value, dec)}
                  </span>
                  <span className="text-[10px] text-[#00f5c4] tabular-nums">
                    {signedPct(resistance.distance)}%
                  </span>
                </div>
              </div>
            ))}
          </div>
        </IndicatorCard>
      </div>
    </div>
  )
}

export default React.memo(SupportResistancePanel)
