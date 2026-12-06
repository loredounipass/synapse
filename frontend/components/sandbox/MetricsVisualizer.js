"use client"

import React, { useMemo, useState } from "react"
import {
  ResponsiveContainer,
  ComposedChart,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Line,
  Area,
  ReferenceLine,
} from "recharts"
import {
  BarChart3,
  TrendingUp,
  ShieldAlert,
  Percent,
  Award,
  Gauge,
  Activity,
  LineChart,
  CandlestickChart,
  ArrowDownUp,
} from "lucide-react"
import CandleChart from "@/components/indicators/CandleChart"
import ChartNavControls from "@/components/indicators/ChartNavControls"
import useChartWindow from "@/components/indicators/useChartWindow"
import { buildBacktestChartSeries } from "@/components/indicators/indicatorSeries"

function BacktestTimeSeriesChart({ data, mode, initialCapital, currency }) {
  const win = useChartWindow(data.length, { defaultCount: 120, minCount: 10 })
  const visibleData = data.slice(win.start, win.effEnd)
  const isDrawdown = mode === "drawdown"
  const dataKey = isDrawdown ? "drawdown" : "equity"
  const hasBenchmark = !isDrawdown && data.some((point) => Number.isFinite(point.benchmark))
  const latest = data[data.length - 1] || {}
  const latestValue = latest[dataKey]
  const color = isDrawdown ? "#ff3b69" : "#00f5c4"
  const fmtValue = (value) => Number.isFinite(value)
    ? `${Number(value).toLocaleString("en-US", { maximumFractionDigits: 2 })}${isDrawdown ? "%" : currency ? ` ${currency}` : ""}`
    : "—"

  return (
    <div className="rounded-lg border border-cyan-500/15 bg-[#061017] p-3">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-2 mb-2 border-b border-[#142335] font-mono">
        <div className="flex items-center gap-2">
          {isDrawdown ? <ArrowDownUp className="w-4 h-4 text-[#ff3b69]" /> : <LineChart className="w-4 h-4 text-[#00f5c4]" />}
          <div>
            <div className="text-white text-[11px] font-bold tracking-wider">
              {isDrawdown ? "DRAWDOWN" : "EQUITY CURVE"}
            </div>
            <div className="text-[10px] text-slate-500">
              {isDrawdown ? "Distancia desde el máximo de capital" : "Capital realizado por la estrategia vs. buy & hold"}
            </div>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <span className="text-xs font-bold" style={{ color }}>{fmtValue(latestValue)}</span>
          <ChartNavControls
            onGoStart={win.goStart}
            onPanLeftBig={() => win.panBy(-50)}
            onPanLeft={() => win.panBy(-Math.max(1, Math.round(win.effCount / 4)))}
            onPanRight={() => win.panBy(Math.max(1, Math.round(win.effCount / 4)))}
            onPanRightBig={() => win.panBy(50)}
            onZoomIn={() => win.zoomBy(-100, 0.5)}
            onZoomOut={() => win.zoomBy(100, 0.5)}
            isLive={win.isLive}
            onGoLive={win.goLive}
          />
        </div>
      </div>
      <div
        ref={win.containerRef}
        className="h-[220px] w-full cursor-grab active:cursor-grabbing"
        style={{ touchAction: "pan-y" }}
        {...win.pointerHandlers}
      >
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={visibleData} margin={{ top: 10, right: 8, left: 0, bottom: 0 }}>
            <defs>
              <linearGradient id="backtestDrawdownFill" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#ff3b69" stopOpacity={0.05} />
                <stop offset="100%" stopColor="#ff3b69" stopOpacity={0.35} />
              </linearGradient>
            </defs>
            <CartesianGrid strokeDasharray="2 2" stroke="#132235" />
            <XAxis
              dataKey="time"
              minTickGap={35}
              tick={{ fill: "#94a3b8", fontSize: 9 }}
              axisLine={{ stroke: "#142335" }}
              tickLine={false}
            />
            <YAxis
              domain={isDrawdown ? ["auto", 0] : ["auto", "auto"]}
              orientation="right"
              width={58}
              tick={{ fill: "#94a3b8", fontSize: 9 }}
              axisLine={{ stroke: "#142335" }}
              tickLine={false}
              tickFormatter={(value) => Number(value).toLocaleString("en-US", { maximumFractionDigits: 1 })}
            />
            <Tooltip
              contentStyle={{ background: "#08121c", border: "1px solid #16283d", borderRadius: 8, fontSize: 11 }}
              labelStyle={{ color: "#fff", marginBottom: 4 }}
              formatter={(value, name) => [fmtValue(value), name === "benchmark" ? "Buy & Hold" : isDrawdown ? "Drawdown" : "Strategy"]}
            />
            {isDrawdown ? (
              <>
                <ReferenceLine y={0} stroke="#475569" strokeDasharray="3 3" />
                <Area
                  type="monotone"
                  dataKey="drawdown"
                  stroke={color}
                  strokeWidth={1.8}
                  fill="url(#backtestDrawdownFill)"
                  dot={false}
                  connectNulls={true}
                  isAnimationActive={false}
                />
              </>
            ) : (
              <>
                {Number.isFinite(initialCapital) && (
                  <ReferenceLine y={initialCapital} stroke="#475569" strokeDasharray="3 3" />
                )}
                <Line
                  type="monotone"
                  dataKey="equity"
                  stroke={color}
                  strokeWidth={2}
                  dot={false}
                  connectNulls={true}
                  isAnimationActive={false}
                />
                {hasBenchmark && (
                  <Line
                    type="monotone"
                    dataKey="benchmark"
                    stroke="#38bdf8"
                    strokeWidth={1.4}
                    strokeDasharray="4 3"
                    dot={false}
                    connectNulls={true}
                    isAnimationActive={false}
                  />
                )}
              </>
            )}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
      <div className="flex justify-between pt-2 text-[9px] font-mono text-slate-500">
        <span>DRAG: DESPLAZAR · RUEDA: ZOOM</span>
        <span>{Math.min(win.start + 1, data.length)}–{Math.min(win.effEnd, data.length)} de {data.length} puntos</span>
      </div>
    </div>
  )
}

function BacktestResults({ series, activeChart, setActiveChart }) {
  const hasEquity = series.equityData.some((point) => Number.isFinite(point.equity))
  const hasDrawdown = series.equityData.some((point) => Number.isFinite(point.drawdown))
  const hasPrice = series.candleData.length > 0
  const views = [
    hasEquity && { id: "equity", label: "Equity" },
    hasDrawdown && { id: "drawdown", label: "Drawdown" },
    hasPrice && { id: "price", label: "Precio y trades" },
  ].filter(Boolean)
  if (views.length === 0) return null
  const resolvedView = views.some((view) => view.id === activeChart) ? activeChart : views[0].id

  return (
    <section className="space-y-3 pt-1">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-cyan-500/15">
        <div className="flex items-center gap-2">
          <CandlestickChart className="w-4 h-4 text-cyan-300" />
          <span className="text-white font-mono font-semibold text-xs tracking-wider">GRÁFICAS DEL BACKTEST</span>
        </div>
        <div className="flex items-center gap-1 rounded-md bg-[#07131a] border border-[#16283d] p-0.5">
          {views.map((view) => (
            <button
              key={view.id}
              onClick={() => setActiveChart(view.id)}
              className={`px-2 py-1 rounded text-[10px] font-mono transition-colors ${
                resolvedView === view.id ? "bg-cyan-400/15 text-cyan-300" : "text-slate-500 hover:text-slate-300"
              }`}
            >
              {view.label}
            </button>
          ))}
        </div>
      </div>
      {resolvedView === "price" ? (
        <div className="rounded-lg border border-cyan-500/15 bg-[#061017] p-3">
          <CandleChart
            data={series.candleData}
            markers={series.markers}
            title="BACKTEST · PRICE & TRADES"
            timeframe="HISTORICAL"
            height={300}
          />
          <div className="flex items-center gap-4 mt-2 pt-2 border-t border-[#142335] text-[10px] font-mono text-slate-400">
            <span><span className="text-[#00f5c4] font-bold">B</span> Entrada</span>
            <span><span className="text-[#ff3b69] font-bold">S</span> Salida</span>
            <span className="ml-auto">{series.markers.length / 2} trades graficados</span>
          </div>
        </div>
      ) : (
        <BacktestTimeSeriesChart
          data={series.equityData}
          mode={resolvedView}
          initialCapital={series.initialCapital}
          currency={series.currency}
        />
      )}
    </section>
  )
}

export default function MetricsVisualizer({ metrics, charts }) {
  const [activeChart, setActiveChart] = useState("equity")
  const series = useMemo(() => buildBacktestChartSeries(charts || {}), [charts])
  const hasMetrics = Boolean(metrics && Object.keys(metrics).length > 0)
  const hasChartData = series.equityData.length > 0 || series.candleData.length > 0

  if (!hasMetrics && !hasChartData) {
    return (
      <div className="flex flex-col items-center justify-center h-full p-6 text-center text-slate-500 bg-[#050b0f] rounded-lg border border-emerald-500/20">
        <BarChart3 className="w-10 h-10 text-emerald-500/30 mb-2" />
        <h4 className="text-slate-300 font-semibold text-sm">Sin resultados registrados aún</h4>
        <p className="text-xs text-slate-500 max-w-xs mt-1">
          Ejecuta un script con <code className="text-[#00f5c4]">[RESULT]</code> para KPIs y una línea JSON{" "}
          <code className="text-cyan-300">[CHART]</code> para visualizar equity, drawdown y operaciones.
        </p>
      </div>
    )
  }

  const entries = Object.entries(metrics || {})

  return (
    <div className="h-full bg-[#050b0f] p-4 overflow-y-auto scrollbar-hidden scroll-smooth rounded-lg border border-emerald-500/20 space-y-4">
      <div className="flex items-center gap-2 pb-2 border-b border-emerald-500/15">
        <Gauge className="w-4 h-4 text-[#00f5c4]" />
        <span className="text-white font-mono font-semibold text-xs tracking-wider">
          MÉTRICAS CUANTITATIVAS (AUDITORÍA EMPÍRICA)
        </span>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-2 gap-3">
        {entries.map(([key, val]) => {
          const title = key
            .replace(/_/g, " ")
            .replace(/pct/g, "%")
            .toUpperCase()

          const isWinRate = key.includes("win_rate") || key.includes("accuracy")
          const isProfit =
            key.includes("profit") ||
            key.includes("return") ||
            key.includes("expectancy") ||
            key.includes("alpha") ||
            key.includes("kelly")
          const isDrawdown =
            key.includes("drawdown") ||
            key.includes("ruin") ||
            key.includes("var") ||
            key.includes("loss")
          const isStatMetric =
            key.includes("sharpe") ||
            key.includes("sortino") ||
            key.includes("calmar") ||
            key.includes("hurst") ||
            key.includes("z_score") ||
            key.includes("p_value") ||
            key.includes("r2") ||
            key.includes("aic")

          let cardBorder = "border-emerald-500/20"
          let textColor = "text-emerald-300"
          let Icon = TrendingUp

          if (isWinRate) {
            Icon = Award
            textColor = "text-[#00f5c4]"
          } else if (isProfit) {
            Icon = Percent
            textColor = "text-cyan-300"
          } else if (isDrawdown) {
            Icon = ShieldAlert
            textColor = "text-rose-400"
            cardBorder = "border-rose-500/30"
          } else if (isStatMetric) {
            Icon = Activity
            textColor = "text-violet-300"
            cardBorder = "border-violet-500/25"
          }

          return (
            <div
              key={key}
              className={`p-3 rounded-lg bg-[#08151c] border ${cardBorder} flex flex-col justify-between`}
            >
              <div className="flex items-center justify-between text-slate-400 text-[10px] font-mono tracking-wider mb-1">
                <span>{title}</span>
                <Icon className={`w-3.5 h-3.5 ${textColor}`} />
              </div>
              <div className={`text-lg font-bold font-mono ${textColor}`}>
                {typeof val === "number" ? val.toLocaleString("en-US") : String(val)}
                {typeof val === "number" && (key.includes("rate") || key.includes("percent") || key.includes("pct")) && !String(val).includes("%") ? "%" : ""}
              </div>
            </div>
          )
        })}
      </div>

      <BacktestResults series={series} activeChart={activeChart} setActiveChart={setActiveChart} />
    </div>
  )
}
