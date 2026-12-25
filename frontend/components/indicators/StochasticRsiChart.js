"use client"

import React from "react"
import { ResponsiveContainer, LineChart, Line, YAxis, CartesianGrid, Tooltip, ReferenceLine } from "recharts"
import { Sparkles } from "lucide-react"
import useChartCardNav from "@/components/indicators/useChartCardNav"
import { TOOLTIP_STYLE, safeToFixed, ensureMinPoints } from "@/components/indicators/chartCardUtils"

// Stochastic RSI (14, 14, 3, 3): RSI(14) -> Estocastico(14) con suavizado K=3,
// D=3 (notacion completa; antes la etiqueta omitia el periodo del RSI). %K y %D
// tomados del historial del backend (history.rsiStoch / history.rsiStochD), con
// zonas 20/80. El frontend ya no recalcula %D: el backend es la unica fuente
// (mismo contrato que Stoch K/D).
const StochasticRsiChart = ({ title, datos = {} }) => {
  const { win, chartInteraction, chartCursor, renderNavControls } = useChartCardNav(datos)

  let stochRsiFullData = []
  if (datos.history && Array.isArray(datos.history.rsiStoch) && datos.history.rsiStoch.length > 0) {
    stochRsiFullData = datos.history.rsiStoch.map((k, i) => ({
      name: `${i}`,
      k: k,
      d: datos.history.rsiStochD?.[i] ?? null,
    }))
    if (datos.rsiStoch !== null && datos.rsiStoch !== undefined && stochRsiFullData.length > 0) {
      const last = stochRsiFullData.length - 1
      stochRsiFullData[last] = {
        name: `${last}`,
        k: datos.rsiStoch,
        d: datos.rsiStochD,
      }
    }
  }
  if (stochRsiFullData.length === 0 && datos.rsiStoch !== null && datos.rsiStoch !== undefined) {
    stochRsiFullData = [
      { name: "0", k: datos.rsiStoch, d: datos.rsiStochD },
      { name: "1", k: datos.rsiStoch, d: datos.rsiStochD },
    ]
  }
  let stochRsiChartData = ensureMinPoints(stochRsiFullData.slice(win.start, win.effEnd))

  const rsiStochVal = Number(datos.rsiStoch)
  const hasK = Number.isFinite(rsiStochVal)
  const stochRsiDVal = Number(datos.rsiStochD)
  const hasD = Number.isFinite(stochRsiDVal)
  const isOB = hasK && rsiStochVal >= 80
  const isOS = hasK && rsiStochVal <= 20
  const statusText = !hasK ? "NO DATA" : isOB ? "Overbought" : isOS ? "Oversold" : "Neutral"
  const badgeColor = !hasK
    ? "bg-slate-500/15 border border-slate-500/40 text-slate-400"
    : isOB
    ? "bg-[#00f5c4]/15 border border-[#00f5c4]/40 text-[#00f5c4]"
    : isOS
    ? "bg-[#ff3b69]/15 border border-[#ff3b69]/40 text-[#ff3b69]"
    : "bg-amber-500/10 border border-amber-500/30 text-amber-400"

  return (
    <div className="synapse-card p-3.5 flex flex-col justify-between">
      {/* Header con squircle icon */}
      <div className="flex items-center justify-between pb-2 mb-2 border-b border-[#142335] text-xs font-mono">
        <div className="flex items-center gap-2 font-bold tracking-wider text-white uppercase text-[11px]">
          <div className="w-6 h-6 rounded-md bg-[#00f5c4]/10 border border-[#00f5c4]/30 flex items-center justify-center text-[#00f5c4] shadow-[0_0_8px_rgba(0,245,196,0.25)] flex-shrink-0">
            <Sparkles className="w-3.5 h-3.5" />
          </div>
          <span>{title || "STOCHASTIC RSI (14, 14, 3, 3)"}</span>
        </div>
        <div className={`px-2.5 py-0.5 rounded-full text-[10px] font-bold font-mono tracking-wider ${badgeColor}`}>
          %K: {hasK ? safeToFixed(rsiStochVal, 2) : "\u2014"} {statusText}
        </div>
      </div>

      {/* Chart */}
      <div {...chartInteraction} className={`h-[120px] w-full my-1 ${chartCursor}`}>
        {stochRsiChartData.length > 0 ? (
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={stochRsiChartData} margin={{ top: 5, right: 10, left: 10, bottom: 0 }}>
              <CartesianGrid strokeDasharray="2 2" stroke="#132235" vertical={false} />
              <YAxis domain={[0, 100]} hide={true} />
              <Tooltip
                contentStyle={TOOLTIP_STYLE}
                formatter={(value, name) => [`${safeToFixed(value, 2)}`, name === "d" ? "%D" : "%K"]}
              />
              <ReferenceLine y={80} stroke="#00f5c4" strokeDasharray="3 3" strokeOpacity={0.35} />
              <ReferenceLine y={20} stroke="#ff3b69" strokeDasharray="3 3" strokeOpacity={0.35} />
              <Line
                type="monotone"
                dataKey="k"
                name="%K"
                stroke="#00f5c4"
                strokeWidth={2}
                dot={false}
                connectNulls={true}
                isAnimationActive={false}
              />
              <Line
                type="monotone"
                dataKey="d"
                name="%D"
                stroke="#ff3b69"
                strokeWidth={1.5}
                strokeDasharray="2 2"
                dot={false}
                connectNulls={true}
                isAnimationActive={false}
              />
            </LineChart>
          </ResponsiveContainer>
        ) : (
          <div className="h-full flex items-center justify-center text-slate-400 font-mono text-xs">
            No historical Stoch RSI data
          </div>
        )}
      </div>

      {renderNavControls()}

      {/* Footer: %K, %D y niveles canonicos 20 (sobreventa) / 80 (sobrecompra) */}
      <div className="flex items-center justify-between pt-2 border-t border-[#142335] text-[10px] font-mono tracking-wider">
        <span className="text-[#00f5c4]">%K: <span className="text-white font-medium">{hasK ? safeToFixed(rsiStochVal, 2) : "\u2014"}</span></span>
        <span className="text-[#ff3b69]">%D: <span className="text-white font-medium">{hasD ? safeToFixed(stochRsiDVal, 2) : "\u2014"}</span></span>
        <span>
          <span className="text-[#ff3b69]">Oversold: 20</span> / <span className="text-[#00f5c4]">Overbought: 80</span>
        </span>
      </div>
    </div>
  )
}

export default React.memo(StochasticRsiChart)
