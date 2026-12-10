"use client"

import React from "react"
import { ResponsiveContainer, LineChart, Line, YAxis, CartesianGrid, Tooltip } from "recharts"
import { GitCompare } from "lucide-react"
import useChartCardNav from "@/components/indicators/useChartCardNav"
import { TOOLTIP_STYLE, safeToFixed, ensureMinPoints } from "@/components/indicators/chartCardUtils"

// Moving Averages (EMA 50 / 100 / 200): diseño limpio de 3 curvas de medias móviles
// sobre el fondo oscuro (Fast #f59e0b, Mid #38bdf8, Slow #a855f7), sin velas duplicadas.
const MovingAveragesChart = ({ title, datos = {} }) => {
  const { win, chartInteraction, chartCursor, renderNavControls } = useChartCardNav(datos)

  let maFullData = []
  if (datos.history && Array.isArray(datos.history.closes) && datos.history.closes.length > 0) {
    const h = datos.history
    maFullData = h.closes.map((c, i) => {
      const close = Number(c)
      return {
        name: `${i}`,
        price: Number.isFinite(close) ? close : null,
        ema50: h.ema50?.[i] ?? null,
        ema100: h.ema100?.[i] ?? null,
        ema200: h.ema200?.[i] ?? null,
      }
    })
    // Ultimo punto: refrescar las MAs con el escalar vivo del backend
    if (maFullData.length > 0) {
      const last = maFullData.length - 1
      maFullData[last] = {
        ...maFullData[last],
        ema50: datos.ema50 ?? maFullData[last].ema50,
        ema100: datos.ema100 ?? maFullData[last].ema100,
        ema200: datos.ema200 ?? maFullData[last].ema200,
      }
    }
  }
  const maChartData = ensureMinPoints(maFullData.slice(win.start, win.effEnd))

  // Dominio Y sobre las MAs visibles y precio
  const maValues = maChartData
    .flatMap((d) => [d.price, d.ema50, d.ema100, d.ema200])
    .filter((v) => Number.isFinite(v))
  const minMa = maValues.length > 0 ? Math.min(...maValues) : 0
  const maxMa = maValues.length > 0 ? Math.max(...maValues) : 100
  const padMa = Math.max((maxMa - minMa) * 0.12, Math.abs(maxMa) * 0.001, 1e-12)
  const maDomain = [Math.max(0, minMa - padMa), maxMa + padMa]

  const isBullTrend = datos.precio > datos.ema50 && datos.ema50 > datos.ema200

  // Tooltip con MAs y precio de referencia
  const MaTooltip = ({ active, payload }) => {
    if (!active || !payload || !payload.length) return null
    const d = payload[0].payload
    if (!d) return null
    const money = (v) => (Number.isFinite(Number(v)) ? `$${safeToFixed(v, datos.decimales)}` : "\u2014")
    const row = (label, value, color) => (
      <div className="flex items-center justify-between gap-5">
        <span style={{ color: color || "#94a3b8" }}>{label}</span>
        <span style={{ color: "#ffffff" }}>{value}</span>
      </div>
    )
    return (
      <div style={{ ...TOOLTIP_STYLE, padding: "8px 10px", lineHeight: 1.6 }}>
        <div className="mb-1 pb-1 border-b border-[#16283d] font-bold text-white flex items-center justify-between gap-4">
          <span>Punto #{Number(d.name) + 1}</span>
          <span className="text-[10px] text-slate-400">TREND MAs</span>
        </div>
        {d.price != null && row("Price", money(d.price), "#f1f5f9")}
        {row("EMA 50 (Fast)", money(d.ema50), "#f59e0b")}
        {row("EMA 100 (Mid)", money(d.ema100), "#38bdf8")}
        {row("EMA 200 (Slow)", money(d.ema200), "#a855f7")}
      </div>
    )
  }

  return (
    <div className="synapse-card p-3.5 flex flex-col justify-between">
      <div className="flex items-center justify-between pb-2 mb-2 border-b border-[#142335] text-xs font-mono">
        <div className="flex items-center gap-2 font-bold tracking-wider text-white uppercase text-[11px]">
          <div className="w-6 h-6 rounded-md bg-[#00f5c4]/10 border border-[#00f5c4]/30 flex items-center justify-center text-[#00f5c4] shadow-[0_0_8px_rgba(0,245,196,0.25)] flex-shrink-0">
            <GitCompare className="w-3.5 h-3.5" />
          </div>
          <span>{title || "MOVING AVERAGES (50/100/200)"}</span>
        </div>
        <div
          className={`px-2 py-0.5 rounded-full text-[10px] font-bold font-mono ${
            isBullTrend
              ? "bg-[#00f5c4]/15 border border-[#00f5c4]/40 text-[#00f5c4]"
              : "bg-[#ff3b69]/15 border border-[#ff3b69]/40 text-[#ff3b69]"
          }`}
        >
          {isBullTrend ? "Bullish Trend" : "Bearish / Range"}
        </div>
      </div>

      <div {...chartInteraction} className={`h-[120px] w-full my-1 ${chartCursor}`}>
        {maChartData.length > 0 ? (
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={maChartData} margin={{ top: 5, right: 10, left: 10, bottom: 0 }}>
              <CartesianGrid strokeDasharray="2 2" stroke="#132235" vertical={false} />
              <YAxis domain={maDomain} hide={true} />
              <Tooltip
                content={<MaTooltip />}
                cursor={{ stroke: "#244163", strokeDasharray: "3 3" }}
              />
              {/* Linea tenue de guia de precio */}
              <Line
                type="monotone"
                dataKey="price"
                stroke="#64748b"
                strokeWidth={1}
                strokeDasharray="2 2"
                strokeOpacity={0.4}
                dot={false}
                connectNulls={true}
                isAnimationActive={false}
              />
              {/* EMA 50 (Fast - Amber) */}
              <Line
                type="monotone"
                dataKey="ema50"
                stroke="#f59e0b"
                strokeWidth={1.8}
                dot={false}
                connectNulls={true}
                isAnimationActive={false}
              />
              {/* EMA 100 (Mid - Sky) */}
              <Line
                type="monotone"
                dataKey="ema100"
                stroke="#38bdf8"
                strokeWidth={1.5}
                dot={false}
                connectNulls={true}
                isAnimationActive={false}
              />
              {/* EMA 200 (Slow - Purple) */}
              <Line
                type="monotone"
                dataKey="ema200"
                stroke="#a855f7"
                strokeWidth={1.5}
                dot={false}
                connectNulls={true}
                isAnimationActive={false}
              />
            </LineChart>
          </ResponsiveContainer>
        ) : (
          <div className="h-full flex items-center justify-center text-slate-400 font-mono text-xs">
            No EMA data
          </div>
        )}
      </div>

      {renderNavControls()}

      <div className="flex items-center justify-between gap-2 pt-2 border-t border-[#142335] text-[10px] font-mono tracking-wider text-slate-300">
        {[
          { label: "EMA 50", color: "#f59e0b", value: datos.ema50 },
          { label: "EMA 100", color: "#38bdf8", value: datos.ema100 },
          { label: "EMA 200", color: "#a855f7", value: datos.ema200 },
        ].map((ma) => (
          <span key={ma.label} className="flex items-center gap-1.5 whitespace-nowrap">
            <span
              className="w-1.5 h-1.5 rounded-full flex-shrink-0"
              style={{ backgroundColor: ma.color }}
            />
            <span style={{ color: ma.color }}>{ma.label}:</span>
            <span className="text-white font-medium">
              ${safeToFixed(ma.value, datos.decimales)}
            </span>
          </span>
        ))}
      </div>
    </div>
  )
}

export default React.memo(MovingAveragesChart)
