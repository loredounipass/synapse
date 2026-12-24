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
  ChevronLeft,
  ChevronRight,
  Maximize2,
} from "lucide-react"
import CandleChart from "@/components/indicators/CandleChart"
import ChartNavControls from "@/components/indicators/ChartNavControls"
import useChartWindow from "@/components/indicators/useChartWindow"
import { ensureMinPoints } from "@/components/indicators/chartCardUtils"
import { buildBacktestChartSeries } from "@/components/indicators/indicatorSeries"

function computeTimeSeriesDomain(visibleData, { isDrawdown, hasBenchmark, initialCapital }) {
  const values = []
  visibleData.forEach((point) => {
    if (isDrawdown) {
      if (Number.isFinite(point.drawdown)) values.push(point.drawdown)
    } else {
      if (Number.isFinite(point.equity)) values.push(point.equity)
      if (hasBenchmark && Number.isFinite(point.benchmark)) values.push(point.benchmark)
    }
  })

  if (isDrawdown) {
    const minVal = values.length ? Math.min(...values, 0) : -1
    const maxVal = values.length ? Math.max(...values, 0) : 0
    const span = maxVal - minVal
    if (span < 0.2) {
      return [Math.min(minVal - 0.5, -1), Math.max(maxVal, 0)]
    }
    const pad = Math.max(span * 0.1, 0.1)
    return [minVal - pad, maxVal <= 0 ? 0 : maxVal + pad]
  }

  if (Number.isFinite(initialCapital)) values.push(initialCapital)
  if (!values.length) return [0, 100]
  const minVal = Math.min(...values)
  const maxVal = Math.max(...values)
  const span = maxVal - minVal
  const pad = Math.max(span * 0.08, Math.abs(maxVal) * 0.002, 1)
  return [minVal - pad, maxVal + pad]
}

function BacktestTimeSeriesChart({ data, mode, initialCapital, currency }) {
  const win = useChartWindow(data.length, { defaultCount: 120, minCount: 10 })
  const slicedData = data.slice(win.start, win.effEnd)
  const visibleData = useMemo(
    () => (slicedData.length === 1 ? ensureMinPoints([...slicedData]) : slicedData),
    [slicedData]
  )
  const isDrawdown = mode === "drawdown"
  const dataKey = isDrawdown ? "drawdown" : "equity"
  const hasBenchmark = !isDrawdown && data.some((point) => Number.isFinite(point.benchmark))
  const latest = data[data.length - 1] || {}
  const latestValue = latest[dataKey]
  const maxDrawdown = useMemo(() => {
    if (!isDrawdown) return null
    const vals = data.map((p) => p.drawdown).filter((v) => Number.isFinite(v))
    return vals.length ? Math.min(...vals) : null
  }, [data, isDrawdown])

  const color = isDrawdown ? "#ff3b69" : "#00f5c4"
  const fmtValue = (value) => Number.isFinite(value)
    ? `${Number(value).toLocaleString("en-US", { maximumFractionDigits: 2 })}${isDrawdown ? "%" : currency ? ` ${currency}` : ""}`
    : "—"

  const yDomain = useMemo(
    () => computeTimeSeriesDomain(visibleData, { isDrawdown, hasBenchmark, initialCapital }),
    [visibleData, isDrawdown, hasBenchmark, initialCapital]
  )

  const labelByXKey = useMemo(() => {
    const map = {}
    visibleData.forEach((point) => {
      if (point?.xKey != null) map[point.xKey] = point.time
    })
    return map
  }, [visibleData])

  return (
    <div className="rounded-lg border border-cyan-500/15 bg-[#061017] p-2.5 sm:p-3 min-w-0 overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-2 mb-2 border-b border-[#142335] font-mono min-w-0">
        <div className="flex items-center gap-2 min-w-0">
          {isDrawdown ? (
            <ArrowDownUp className="w-4 h-4 text-[#ff3b69] flex-shrink-0" />
          ) : (
            <LineChart className="w-4 h-4 text-[#00f5c4] flex-shrink-0" />
          )}
          <div className="min-w-0">
            <div className="text-white text-[11px] font-bold tracking-wider truncate">
              {isDrawdown ? "DRAWDOWN" : "EQUITY CURVE"}
            </div>
            <div className="text-[10px] text-slate-500 truncate">
              {isDrawdown ? "Distancia desde el máximo de capital" : "Capital realizado por la estrategia vs. buy & hold"}
            </div>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2 min-w-0 max-w-full">
          <div className="flex items-center gap-2">
            <span className="text-xs font-bold tabular-nums" style={{ color }}>{fmtValue(latestValue)}</span>
            {isDrawdown && Number.isFinite(maxDrawdown) && (
              <span className="text-[10px] px-1.5 py-0.5 rounded bg-rose-500/10 border border-rose-500/25 text-rose-300 tabular-nums">
                Máx: {fmtValue(maxDrawdown)}
              </span>
            )}
          </div>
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
        className="h-[220px] w-full min-w-0 cursor-grab active:cursor-grabbing overflow-hidden"
        style={{ touchAction: "pan-y" }}
        {...win.pointerHandlers}
      >
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={visibleData} margin={{ top: 10, right: 6, left: 0, bottom: 0 }}>
            <defs>
              <linearGradient id="backtestDrawdownFill" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#ff3b69" stopOpacity={0.08} />
                <stop offset="100%" stopColor="#ff3b69" stopOpacity={0.38} />
              </linearGradient>
            </defs>
            <CartesianGrid strokeDasharray="2 2" stroke="#132235" />
            <XAxis
              dataKey="xKey"
              tickFormatter={(val) => labelByXKey[val] || ""}
              minTickGap={35}
              tick={{ fill: "#94a3b8", fontSize: 9 }}
              axisLine={{ stroke: "#142335" }}
              tickLine={false}
            />
            <YAxis
              domain={yDomain}
              orientation="right"
              width={win.width > 0 && win.width < 460 ? 50 : 60}
              tick={{ fill: "#94a3b8", fontSize: 9 }}
              axisLine={{ stroke: "#142335" }}
              tickLine={false}
              tickFormatter={(value) => {
                const n = Number(value)
                if (!Number.isFinite(n)) return ""
                return isDrawdown
                  ? `${n.toLocaleString("en-US", { maximumFractionDigits: 2 })}%`
                  : n.toLocaleString("en-US", { maximumFractionDigits: 1 })
              }}
            />
            <Tooltip
              contentStyle={{ background: "#08121c", border: "1px solid #16283d", borderRadius: 8, fontSize: 11 }}
              labelStyle={{ color: "#fff", marginBottom: 4 }}
              labelFormatter={(val) => labelByXKey[val] || val}
              formatter={(value, name) => [
                fmtValue(value),
                name === "benchmark" ? "Buy & Hold" : isDrawdown ? "Drawdown" : "Strategy",
              ]}
            />
            {/* Hijos directos de ComposedChart (sin React.Fragment) para que Recharts registre cada serie */}
            {isDrawdown && <ReferenceLine y={0} stroke="#475569" strokeDasharray="3 3" />}
            {isDrawdown && (
              <Area
                type="monotone"
                dataKey="drawdown"
                baseValue={0}
                stroke={color}
                strokeWidth={1.8}
                fill="url(#backtestDrawdownFill)"
                dot={false}
                connectNulls={true}
                isAnimationActive={false}
              />
            )}
            {!isDrawdown && Number.isFinite(initialCapital) && (
              <ReferenceLine y={initialCapital} stroke="#475569" strokeDasharray="3 3" />
            )}
            {!isDrawdown && (
              <Line
                type="monotone"
                dataKey="equity"
                stroke={color}
                strokeWidth={2}
                dot={false}
                connectNulls={true}
                isAnimationActive={false}
              />
            )}
            {!isDrawdown && hasBenchmark && (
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
          </ComposedChart>
        </ResponsiveContainer>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 pt-2 text-[9px] font-mono text-slate-500 min-w-0">
        <div className="flex flex-wrap items-center gap-3">
          {!isDrawdown && (
            <>
              <span className="flex items-center gap-1 text-slate-300">
                <span className="w-2.5 h-0.5 bg-[#00f5c4] inline-block" />
                Estrategia
              </span>
              {hasBenchmark && (
                <span className="flex items-center gap-1 text-slate-300">
                  <span className="w-2.5 h-0.5 border-t border-dashed border-[#38bdf8] inline-block" />
                  Buy &amp; Hold
                </span>
              )}
            </>
          )}
          <span className="hidden sm:inline">DRAG: DESPLAZAR · RUEDA: ZOOM</span>
        </div>
        <span className="ml-auto text-slate-400">
          {Math.min(win.start + 1, data.length)}–{Math.min(win.effEnd, data.length)} de {data.length} puntos
        </span>
      </div>
    </div>
  )
}

function BacktestResults({ series, activeChart, setActiveChart }) {
  const [selectedTradePos, setSelectedTradePos] = useState(0)
  const [focusRequest, setFocusRequest] = useState(null)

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

  const tradesList = series.tradesList || []
  const totalTrades = tradesList.length
  const totalCandles = series.candleData.length

  const jumpToTrade = (pos) => {
    if (!totalTrades || !totalCandles) return
    const safePos = ((pos % totalTrades) + totalTrades) % totalTrades
    const trade = tradesList[safePos]
    const idxs = [trade.entryCandleIndex, trade.exitCandleIndex].filter((v) => Number.isFinite(v))
    if (!idxs.length) return
    const startIdx = Math.max(0, Math.min(...idxs) - 12)
    const endIdx = Math.min(totalCandles, Math.max(...idxs) + 12)
    setSelectedTradePos(safePos)
    setFocusRequest({ start: startIdx, end: endIdx, nonce: Date.now() + Math.random() })
  }

  const fitAllCandles = () => {
    setFocusRequest({ fitAll: true, nonce: Date.now() + Math.random() })
  }

  return (
    <section className="space-y-3 pt-1 min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-cyan-500/15 min-w-0">
        <div className="flex items-center gap-2 min-w-0">
          <CandlestickChart className="w-4 h-4 text-cyan-300 flex-shrink-0" />
          <span className="text-white font-mono font-semibold text-xs tracking-wider truncate">
            GRÁFICAS DEL BACKTEST
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-1 rounded-md bg-[#07131a] border border-[#16283d] p-0.5 max-w-full">
          {views.map((view) => (
            <button
              key={view.id}
              onClick={() => setActiveChart(view.id)}
              className={`px-2 py-1 rounded text-[10px] font-mono transition-colors whitespace-nowrap ${
                resolvedView === view.id ? "bg-cyan-400/15 text-cyan-300" : "text-slate-500 hover:text-slate-300"
              }`}
            >
              {view.label}
            </button>
          ))}
        </div>
      </div>

      {resolvedView === "price" ? (
        <div className="rounded-lg border border-cyan-500/15 bg-[#061017] p-2.5 sm:p-3 min-w-0 overflow-hidden space-y-2.5">
          <CandleChart
            data={series.candleData}
            markers={series.markers}
            title="BACKTEST · PRICE & TRADES"
            timeframe="HISTORICAL"
            height={280}
            initialFocus="trades"
            focusRequest={focusRequest}
            selectedTradeIndex={tradesList[selectedTradePos]?.index ?? null}
          />
          <div className="flex flex-wrap items-center gap-2 sm:gap-3 pt-2 border-t border-[#142335] text-[10px] font-mono text-slate-400 min-w-0">
            <span className="whitespace-nowrap flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-[#00f5c4] inline-block flex-shrink-0" />
              Compra
            </span>
            <span className="whitespace-nowrap flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-[#ff3b69] inline-block flex-shrink-0" />
              Venta
            </span>
            <span className="whitespace-nowrap text-slate-500">El trade seleccionado muestra B/S · SHORT invierte</span>
            {totalTrades > 0 && (
              <div className="flex flex-wrap items-center gap-1 ml-auto">
                <button
                  type="button"
                  onClick={() => jumpToTrade(selectedTradePos - 1)}
                  className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-[#09151d] hover:bg-cyan-500/15 border border-[#16283d] hover:border-cyan-400/40 text-slate-300 hover:text-cyan-300 transition-colors"
                  title="Ir al trade anterior"
                >
                  <ChevronLeft className="w-3 h-3" />
                  <span>Ant.</span>
                </button>
                <span className="px-1.5 text-slate-300 tabular-nums">
                  Trade {Math.min(selectedTradePos + 1, totalTrades)}/{totalTrades}
                </span>
                <button
                  type="button"
                  onClick={() => jumpToTrade(selectedTradePos + 1)}
                  className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-[#09151d] hover:bg-cyan-500/15 border border-[#16283d] hover:border-cyan-400/40 text-slate-300 hover:text-cyan-300 transition-colors"
                  title="Ir al siguiente trade"
                >
                  <span>Sig.</span>
                  <ChevronRight className="w-3 h-3" />
                </button>
                <button
                  type="button"
                  onClick={fitAllCandles}
                  className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-[#09151d] hover:bg-emerald-500/15 border border-[#16283d] hover:border-[#00f5c4]/40 text-slate-300 hover:text-[#00f5c4] transition-colors"
                  title="Ver todas las velas y todos los trades"
                >
                  <Maximize2 className="w-2.5 h-2.5" />
                  <span>Ver todo</span>
                </button>
              </div>
            )}
          </div>

          {totalTrades > 0 && (
            <div className="max-h-32 overflow-y-auto scrollbar-hidden border-t border-[#142335] pt-2 space-y-1 font-mono text-[10px]">
              {tradesList.map((trade, idx) => {
                const isPos = (trade.returnPct ?? 0) >= 0
                const isSelected = idx === selectedTradePos
                // En un SHORT la entrada es una VENTA (abrir corto) y la salida
                // es una COMPRA (cerrar): los rótulos B/S y sus colores siguen
                // la acción real, no la posición entrada/salida.
                const isShort = String(trade.direction || "").toUpperCase() === "SHORT"
                const entryLabel = isShort ? "S" : "B"
                const exitLabel = isShort ? "B" : "S"
                const entryCls = isShort ? "text-[#ff3b69]" : "text-[#00f5c4]"
                const exitCls = isShort ? "text-[#00f5c4]" : "text-[#ff3b69]"
                return (
                  <button
                    key={`trade-row-${trade.index}`}
                    type="button"
                    onClick={() => jumpToTrade(idx)}
                    className={`w-full flex flex-wrap items-center justify-between gap-2 px-2 py-1 rounded text-left transition-colors ${
                      isSelected
                        ? "bg-cyan-500/10 border border-cyan-500/35"
                        : "bg-[#08131b] hover:bg-[#0c1b26] border border-transparent"
                    }`}
                  >
                    <span className="flex items-center gap-1.5 min-w-0">
                      <span className="text-slate-500">#{idx + 1}</span>
                      <span
                        className={`font-semibold px-1 rounded border text-[9px] ${
                          isShort
                            ? "text-[#ff3b69] bg-[#ff3b69]/10 border-[#ff3b69]/30"
                            : "text-[#00f5c4] bg-[#00f5c4]/10 border-[#00f5c4]/30"
                        }`}
                      >
                        {trade.direction || "LONG"}
                      </span>
                      <span className={`${entryCls} truncate`}>
                        {entryLabel} {trade.entryTime || ""} @ ${Number(trade.entryPrice ?? 0).toLocaleString("en-US", { maximumFractionDigits: 2 })}
                      </span>
                      <span className="text-slate-500">→</span>
                      <span className={`${exitCls} truncate`}>
                        {exitLabel} {trade.exitTime || ""} @ ${Number(trade.exitPrice ?? 0).toLocaleString("en-US", { maximumFractionDigits: 2 })}
                      </span>
                    </span>
                    {trade.returnPct !== null && (
                      <span className={`font-bold tabular-nums ${isPos ? "text-[#00f5c4]" : "text-[#ff3b69]"}`}>
                        {isPos ? "+" : ""}{trade.returnPct.toFixed(2)}%
                      </span>
                    )}
                  </button>
                )
              })}
            </div>
          )}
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
      <div className="flex flex-col items-center justify-center h-full min-h-0 min-w-0 p-6 text-center text-slate-500 bg-[#050b0f] rounded-lg border border-emerald-500/20">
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
    <div className="h-full w-full min-h-0 min-w-0 max-w-full bg-[#050b0f] p-2.5 sm:p-4 overflow-y-auto overflow-x-hidden scrollbar-hidden scroll-smooth rounded-lg border border-emerald-500/20 space-y-3 sm:space-y-4">
      <div className="flex items-center gap-2 pb-2 border-b border-emerald-500/15 min-w-0">
        <Gauge className="w-4 h-4 text-[#00f5c4] flex-shrink-0" />
        <span className="text-white font-mono font-semibold text-xs tracking-wider truncate">
          MÉTRICAS CUANTITATIVAS (AUDITORÍA EMPÍRICA)
        </span>
      </div>

      <div className="grid grid-cols-1 min-[380px]:grid-cols-2 gap-2.5 sm:gap-3 min-w-0">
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
              className={`min-w-0 p-2.5 sm:p-3 rounded-lg bg-[#08151c] border ${cardBorder} flex flex-col justify-between overflow-hidden`}
            >
              <div className="flex items-start justify-between gap-2 text-slate-400 text-[10px] font-mono tracking-wider mb-1 min-w-0">
                <span className="min-w-0 break-words leading-tight">{title}</span>
                <Icon className={`w-3.5 h-3.5 flex-shrink-0 ${textColor}`} />
              </div>
              <div className={`text-base sm:text-lg font-bold font-mono tabular-nums break-words ${textColor}`}>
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
