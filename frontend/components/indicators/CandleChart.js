"use client"

import React, { useEffect, useMemo, useRef } from "react"
import {
  ResponsiveContainer,
  ComposedChart,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Bar,
  Line,
  ReferenceLine,
  ReferenceDot,
} from "recharts"
import useChartWindow from "@/components/indicators/useChartWindow"
import ChartNavControls from "@/components/indicators/ChartNavControls"
import { CandlestickChart, Activity } from "lucide-react"

export default function CandleChart({
  data = [],
  decimales = 2,
  timeframe = "15m",
  title = "LIVE MARKET PRICE ACTION",
  markers = [],
  height = 380,
  initialFocus = "latest",
  focusRequest = null,
  selectedTradeIndex = null,
}) {
  const hasData = data.length > 0

  // Format helper
  const fmt = (n) => {
    return Number(n).toLocaleString("en-US", {
      minimumFractionDigits: decimales,
      maximumFractionDigits: decimales,
    })
  }

  // Overlay de EMAs: se usan las series canonicas que llegan del backend
  // (datos.history.ema50/ema100/ema200, adjuntas a cada vela en
  // buildCandleAndVolumeSeries). No se recalculan aqui: una EMA recalculada
  // con seed de primer cierre divergiria de la EMA oficial que muestra el
  // resto de la terminal.
  const chartDataWithEma = useMemo(() => {
    return data.map((d, i) => {
      const isLast = i === data.length - 1
      return {
        ...d,
        _xKey: `c_${i}`,
        timeLabel: isLast ? `${d.time} (NOW)` : d.time,
      }
    })
  }, [data])

  const hasEmaSeries = useMemo(
    () =>
      data.some(
        (d) =>
          Number.isFinite(d.ema50) ||
          Number.isFinite(d.ema100) ||
          Number.isFinite(d.ema200)
      ),
    [data]
  )

  // Ventana visible con espacio a la derecha y pan más allá del último precio.
  const total = chartDataWithEma.length
  const isBacktestView = initialFocus === "trades" || markers.length > 0
  const win = useChartWindow(total, {
    defaultCount: isBacktestView ? Math.min(120, Math.max(60, total || 60)) : 60,
    minCount: 10,
    rightMargin: isBacktestView ? 4 : 12,
    allowRightPan: true,
  })

  const autoFocusedKeyRef = useRef(null)
  const lastFocusNonceRef = useRef(null)
  useEffect(() => {
    if (!total) return
    if (focusRequest && focusRequest.nonce && focusRequest.nonce !== lastFocusNonceRef.current) {
      lastFocusNonceRef.current = focusRequest.nonce
      if (focusRequest.fitAll) {
        win.fitAll()
      } else if (Number.isFinite(focusRequest.start) && Number.isFinite(focusRequest.end)) {
        win.focusRange(focusRequest.start, focusRequest.end)
      }
      return
    }
    if (initialFocus === "trades" && markers.length > 0) {
      const markerKey = `${total}:${markers.length}:${markers[0]?.key}:${markers[markers.length - 1]?.key}`
      if (autoFocusedKeyRef.current === markerKey) return
      autoFocusedKeyRef.current = markerKey
      const indices = markers.map((m) => m.candleIndex).filter((idx) => Number.isFinite(idx))
      if (!indices.length) return
      const minIdx = Math.min(...indices)
      const maxIdx = Math.max(...indices)
      const defaultStart = Math.max(0, total - 60)
      const hasVisibleInDefault = indices.some((idx) => idx >= defaultStart && idx < total)
      if (!hasVisibleInDefault) {
        if (maxIdx - minIdx <= 200) {
          win.focusRange(Math.max(0, minIdx - 8), Math.min(total, maxIdx + 12))
        } else {
          win.focusRange(Math.max(0, maxIdx - 90), Math.min(total, maxIdx + 12))
        }
      }
    }
  }, [total, markers, initialFocus, focusRequest])

  const visibleData = Array.from({ length: win.effCount }, (_, index) => (
    chartDataWithEma[win.start + index] || {
      _xKey: `ph_${index}`,
      timeLabel: "",
      open: null,
      high: null,
      low: null,
      close: null,
      wickRange: null,
      bodyRange: null,
      ema50: null,
      ema100: null,
      ema200: null,
      isPlaceholder: true,
    }
  ))
  const labelByXKey = useMemo(() => {
    const map = {}
    visibleData.forEach((item) => {
      if (item?._xKey) map[item._xKey] = item.timeLabel || ""
    })
    return map
  }, [visibleData])
  const visibleRealEnd = Math.min(win.effEnd, total)
  const visibleRealCount = Math.max(0, visibleRealEnd - win.start)
  const visibleRange = visibleRealCount > 0 ? `${win.start + 1}–${visibleRealEnd}` : "0–0"
  const isLive = win.isLive

  const bodySize = Math.min(Math.max((win.plotWidth / win.effCount) * 0.6, 1.5), 40)
  const wickSize = Math.max(1, bodySize * 0.18)

  // El YAxis con orientation="right" ya reserva su propia banda (60px) dentro
  // del grafico, asi que margin.right es espacio ADDICIONAL a esa banda. En
  // pantallas estrechas los 75px de escritorio se comian una sexta parte del
  // ancho y dejaban la esquina derecha vacia; se reduce segun el contenedor.
  const chartRightMargin = !win.width ? 8 : win.width < 640 ? 4 : win.width < 1024 ? 6 : 8

  // Latest candle values for header stats
  const latestCandle = chartDataWithEma[chartDataWithEma.length - 1] || {}
  const currentPrice = latestCandle.close || 0
  const isLatestBullish = (latestCandle.close || 0) >= (latestCandle.open || 0)

  // Y-axis domain: solo velas VISIBLES (auto-escala al navegar/hacer zoom)
  const visibleMarkers = markers.filter((marker) => (
    marker.candleIndex >= win.start && marker.candleIndex < visibleRealEnd
  ))
  const allValues = [
    ...visibleData.flatMap((d) => [d.high, d.low]),
    ...visibleMarkers.map((marker) => marker.price),
  ].filter((v) => Number.isFinite(v))
  const minVal = allValues.length ? Math.min(...allValues) : 0
  const maxVal = allValues.length ? Math.max(...allValues) : 100
  // Padding RELATIVO al nivel del precio, no absoluto. El viejo piso fijo de
  // 0.001 era ~200x el precio de un micro-cap (SHIB ~0.0000045) y aplastaba
  // las velas a una linea plana con eje Y negativo. Ahora el minimo de padding
  // es 0.1% del precio, que escala con la magnitud (BTC/ETH no cambian; SHIB y
  // otros micro-caps dejan de aplastarse porque el piso ya no es absoluto).
  const pad = Math.max(
    (maxVal - minVal) * (markers.length > 0 ? 0.14 : 0.08),
    Math.abs(maxVal) * 0.001,
    1e-12
  )
  // Un precio jamas es negativo: recorta el borde inferior en 0 cuando el
  // padding empujaria el minimo por debajo de cero (solo afecta a velas muy
  // planas cerca de 0; no cambia BTC/ETH cuyo minimo ya es positivo con holgura).
  const domain = [Math.max(0, minVal - pad), maxVal + pad]

  // Custom high-tech Tooltip
  const CustomTooltip = ({ active, payload }) => {
    if (active && payload && payload.length) {
      const d = payload[0].payload
      if (!d || d.isPlaceholder) return null
      const isBull = d.close >= d.open
      return (
        <div className="bg-[#08121c]/95 border border-[#16283d] p-2.5 rounded-lg shadow-2xl font-mono text-xs backdrop-blur-md">
          <div className="text-slate-300 text-[10px] mb-1.5 border-b border-[#16283d] pb-1 flex justify-between gap-4">
            <span className="text-white font-medium">{d.time}</span>
            <span className={isBull ? "text-[#00f5c4] font-bold" : "text-[#ff3b69] font-bold"}>
              {isBull ? "BULLISH" : "BEARISH"}
            </span>
          </div>
          <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-[11px]">
            <span className="text-slate-300">Open:</span>
            <span className="text-white text-right font-medium">${fmt(d.open)}</span>
            <span className="text-slate-300">High:</span>
            <span className="text-white text-right font-medium">${fmt(d.high)}</span>
            <span className="text-slate-300">Low:</span>
            <span className="text-white text-right font-medium">${fmt(d.low)}</span>
            <span className="text-slate-300">Close:</span>
            <span
              className={`text-right font-bold ${isBull ? "text-[#00f5c4]" : "text-[#ff3b69]"
                }`}
            >
              ${fmt(d.close)}
            </span>
          </div>
        </div>
      )
    }
    return null
  }

  // Shape de vela: una SOLA Bar con dataKey de rango [low, high]. Dibuja la
  // mecha (linea fina centrada) y el cuerpo (rectangulo open-close centrado)
  // en la MISMA posicion X. Usar dos Bars separadas hacia que Recharts las
  // agrupara lado-a-lado y la mecha quedara desplazada a la izquierda.
  const CandleShape = (props) => {
    const { x, y, width, height, payload: d } = props
    if (
      !d ||
      d.isPlaceholder ||
      !Number.isFinite(d.open) ||
      !Number.isFinite(d.close) ||
      !Number.isFinite(d.high) ||
      !Number.isFinite(d.low)
    ) {
      return <g />
    }
    const range = d.high - d.low
    if (range <= 0 || !Number.isFinite(height) || height <= 0) {
      return <g />
    }
    const isBull = d.close >= d.open
    const color = isBull ? "#00f5c4" : "#ff3b69"
    const filter = isBull ? "url(#neonGlowCyan)" : "url(#neonGlowPink)"
    // Mapea precio -> pixel vertical: y corresponde al high, y+height al low.
    const priceToPixel = (p) => y + ((d.high - p) / range) * height
    const cx = x + width / 2
    const bodyTop = priceToPixel(Math.max(d.open, d.close))
    const bodyBottom = priceToPixel(Math.min(d.open, d.close))
    const bodyH = Math.max(1, bodyBottom - bodyTop)
    return (
      <g>
        {/* Mecha: linea vertical centrada de low a high */}
        <rect
          x={cx - wickSize / 2}
          y={y}
          width={wickSize}
          height={height}
          fill={color}
          fillOpacity={0.8}
        />
        {/* Cuerpo: rectangulo centrado de open a close */}
        <rect
          x={cx - bodySize / 2}
          y={bodyTop}
          width={bodySize}
          height={bodyH}
          fill={color}
          filter={filter}
        />
      </g>
    )
  }

  const TradeMarkerShape = ({ cx, cy, marker }) => {
    if (!Number.isFinite(cx) || !Number.isFinite(cy)) return <g />
    // B/S sigue la ACCIÓN real del trade, no su posición en el calendario:
    //  - LONG:  entrada = COMPRA (verde) · salida = VENTA (rojo)
    //  - SHORT: entrada = VENTA (abrir corto) · salida = COMPRA (cerrar)
    const isShort = String(marker.direction || "").toUpperCase() === "SHORT"
    const isBuy = isShort ? marker.kind === "exit" : marker.kind === "entry"
    const color = isBuy ? "#00f5c4" : "#ff3b69"
    const label = isBuy ? "B" : "S"
    const isSelected =
      selectedTradeIndex !== null && marker.tradeIndex === selectedTradeIndex
    const returnLabel = marker.returnPct !== null && marker.kind === "exit"
      ? ` | ${marker.returnPct >= 0 ? "+" : ""}${marker.returnPct.toFixed(2)}%`
      : ""
    const tooltip = `${isBuy ? "Compra" : "Venta"} · ${marker.kind === "entry" ? "entrada" : "salida"} ${marker.direction || "LONG"} @ ${fmt(marker.price)}${returnLabel}`

    // Trades NO seleccionados: punto limpio estilo TradingView. La decoración
    // completa (flecha + chip B/S + halo) queda reservada para el trade
    // seleccionado; con cientos de trades, adornar todos convertía el gráfico
    // en un montón de puntos rojos/verdes que tapaba las velas.
    if (!isSelected) {
      return (
        <g transform={`translate(${cx} ${cy})`} pointerEvents="none" data-testid={`trade-marker-${marker.key}`}>
          <title>{tooltip}</title>
          <circle cx={0} cy={0} r={2.7} fill={color} stroke="#050b0f" strokeWidth={1} />
        </g>
      )
    }

    return (
      <g transform={`translate(${cx} ${cy})`} pointerEvents="none" data-testid={`trade-marker-${marker.key}`}>
        <title>{tooltip}</title>
        {/* Punto exacto sobre el precio real de compra/venta + halo de selección */}
        <circle cx={0} cy={0} r={7.5} fill="none" stroke={color} strokeOpacity={0.45} strokeWidth={1.2} />
        <circle cx={0} cy={0} r={4.4} fill={color} stroke="#050b0f" strokeWidth={1.5} />
        {/* Flecha direccional: Compra (B) apunta arriba desde abajo; Venta (S) apunta abajo desde arriba */}
        <path
          d={isBuy ? "M 0 6 L 5 14 L -5 14 Z" : "M 0 -6 L 5 -14 L -5 -14 Z"}
          fill={color}
          stroke="#050b0f"
          strokeWidth={1}
        />
        <rect
          x={-8}
          y={isBuy ? 15 : -27}
          width={16}
          height={12}
          rx={3}
          fill="#050b0f"
          fillOpacity={0.92}
          stroke={color}
          strokeWidth={0.9}
        />
        <text
          x={0}
          y={isBuy ? 24 : -18}
          fill={color}
          fontSize={8.5}
          fontWeight={700}
          textAnchor="middle"
        >
          {label}
        </text>
      </g>
    )
  }

  if (!hasData) {
    return (
      <div className="h-[380px] flex items-center justify-center text-slate-400 font-mono text-xs" style={{ height }}>
        Awaiting real-time candlestick data...
      </div>
    )
  }

  return (
    <div className="w-full min-w-0">
      {/* Chart Top Sub-header matching the reference design */}
      <div className="flex flex-wrap items-center justify-between gap-y-2 gap-x-3 pb-3 mb-2 border-b border-[#142335] text-xs font-mono min-w-0">
        {/* Left: LIVE MARKET PRICE ACTION + OHLC */}
        <div className="flex flex-wrap items-center gap-2 sm:gap-3 min-w-0">
          <div className="flex items-center gap-2 text-[#00f5c4] font-bold text-xs tracking-wider min-w-0">
            <div className="w-6 h-6 rounded-md bg-[#00f5c4]/10 border border-[#00f5c4]/30 flex items-center justify-center text-[#00f5c4] shadow-[0_0_8px_rgba(0,245,196,0.25)] flex-shrink-0">
              <CandlestickChart className="w-3.5 h-3.5" />
            </div>
            <span className="text-white truncate">{title}</span>
          </div>

          {/* OHLC Badges en blanco y cyan */}
          {latestCandle.open != null && (
            <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[10px] sm:text-[11px] bg-[#09111b] px-2 sm:px-2.5 py-0.5 rounded-md border border-[#16283d] max-w-full">
              <span className="text-slate-300 whitespace-nowrap">
                O: <span className="text-white font-medium">{fmt(latestCandle.open)}</span>
              </span>
              <span className="text-slate-600 hidden min-[420px]:inline">|</span>
              <span className="text-slate-300 whitespace-nowrap">
                H: <span className="text-white font-medium">{fmt(latestCandle.high)}</span>
              </span>
              <span className="text-slate-600 hidden min-[420px]:inline">|</span>
              <span className="text-slate-300 whitespace-nowrap">
                L: <span className="text-white font-medium">{fmt(latestCandle.low)}</span>
              </span>
              <span className="text-slate-600 hidden min-[420px]:inline">|</span>
              <span className="text-slate-300 whitespace-nowrap">
                C:{" "}
                <span
                  className={`font-bold ${isLatestBullish ? "text-[#00f5c4]" : "text-[#ff3b69]"
                    }`}
                >
                  {fmt(latestCandle.close)}
                </span>
              </span>
            </div>
          )}
        </div>

        {/* Right stats: Candles + EMA + Controles de navegación */}
        <div className="flex flex-wrap items-center gap-1.5 sm:gap-2 text-[11px] min-w-0 max-w-full">
          <span className="px-2 py-0.5 rounded bg-[#09111b] border border-[#16283d] text-white font-medium uppercase hidden sm:inline whitespace-nowrap">
            CANDLES {timeframe}
          </span>

          {/* Live EMA values badge row solo cuando hay espacio real en el contenedor */}
          {hasEmaSeries && win.width >= 780 && (
            <div className="flex items-center gap-2 px-2 py-0.5 rounded bg-[#09111b] border border-[#16283d] font-mono text-[10px] whitespace-nowrap">
              <span className="flex items-center gap-1 text-[#f59e0b] whitespace-nowrap">
                <span className="w-1.5 h-1.5 rounded-full bg-[#f59e0b]" />
                <span>EMA 50:</span>
                <span className="text-white font-medium">
                  {latestCandle.ema50 ? `$${fmt(latestCandle.ema50)}` : "—"}
                </span>
              </span>
              <span className="text-slate-600">|</span>
              <span className="flex items-center gap-1 text-[#38bdf8] whitespace-nowrap">
                <span className="w-1.5 h-1.5 rounded-full bg-[#38bdf8]" />
                <span>EMA 100:</span>
                <span className="text-white font-medium">
                  {latestCandle.ema100 ? `$${fmt(latestCandle.ema100)}` : "—"}
                </span>
              </span>
              <span className="text-slate-600">|</span>
              <span className="flex items-center gap-1 text-[#a855f7] whitespace-nowrap">
                <span className="w-1.5 h-1.5 rounded-full bg-[#a855f7]" />
                <span>EMA 200:</span>
                <span className="text-white font-medium">
                  {latestCandle.ema200 ? `$${fmt(latestCandle.ema200)}` : "—"}
                </span>
              </span>
            </div>
          )}

          {/* Compact badge para contenedores estrechos */}
          {hasEmaSeries && win.width < 780 && (
            <span className="px-2 py-0.5 rounded bg-[#00f5c4]/10 border border-[#00f5c4]/30 text-[#00f5c4] font-semibold text-[10px] whitespace-nowrap">
              EMA 50/100/200
            </span>
          )}

          {/* Controles de navegación del gráfico (llevar hasta atrás / zoom / live) */}
          <ChartNavControls
            onGoStart={win.goStart}
            onPanLeftBig={() => win.panBy(-50)}
            onPanLeft={() => win.panBy(-Math.max(1, Math.round(win.effCount / 4)))}
            onPanRight={() => win.panBy(Math.max(1, Math.round(win.effCount / 4)))}
            onPanRightBig={() => win.panBy(50)}
            onZoomIn={() => win.zoomBy(-100, 0.5)}
            onZoomOut={() => win.zoomBy(100, 0.5)}
            isLive={isLive}
            onGoLive={win.goLive}
          />
        </div>
      </div>

      {/* Main Chart Canvas: arrastrar = pan, rueda = zoom */}
      <div
        ref={win.containerRef}
        className="h-[380px] w-full min-w-0 relative select-none cursor-grab active:cursor-grabbing overflow-hidden"
        style={{ touchAction: "pan-y", height }}
        {...win.pointerHandlers}
      >
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart
            data={visibleData}
            margin={{
              top: markers.length > 0 ? 28 : 12,
              right: chartRightMargin,
              left: 0,
              bottom: markers.length > 0 ? 22 : 5,
            }}
          >
            <defs>
              <filter id="neonGlowCyan" x="-20%" y="-20%" width="140%" height="140%">
                <feDropShadow dx="0" dy="0" stdDeviation="2" floodColor="#00f5c4" floodOpacity="0.6" />
              </filter>
              <filter id="neonGlowPink" x="-20%" y="-20%" width="140%" height="140%">
                <feDropShadow dx="0" dy="0" stdDeviation="2" floodColor="#ff3b69" floodOpacity="0.6" />
              </filter>
            </defs>

            <CartesianGrid
              strokeDasharray="2 2"
              stroke="#132235"
              horizontal={true}
              vertical={true}
            />

            <XAxis
              dataKey="_xKey"
              tickFormatter={(key) => labelByXKey[key] ?? ""}
              tick={{ fill: "#94a3b8", fontSize: 10 }}
              minTickGap={45}
              axisLine={{ stroke: "#142335" }}
              tickLine={false}
            />

            <YAxis
              domain={domain}
              orientation="right"
              width={win.width > 0 && win.width < 640 ? 52 : 60}
              tick={{ fill: "#94a3b8", fontSize: 10 }}
              axisLine={{ stroke: "#142335" }}
              tickLine={false}
              tickFormatter={(v) => Number(v).toFixed(decimales)}
            />

            <Tooltip content={<CustomTooltip />} cursor={{ stroke: "#244163", strokeDasharray: "3 3" }} />

            {/* Current Price Reference Line */}
            {currentPrice > 0 && (
              <ReferenceLine
                y={currentPrice}
                ifOverflow="hidden"
                stroke="#00f5c4"
                strokeDasharray="4 3"
                strokeWidth={1.5}
                strokeOpacity={0.8}
                label={{
                  value: `$${fmt(currentPrice)}`,
                  position: "insideTopRight",
                  fill: "#00f5c4",
                  fontSize: 10,
                  fontWeight: 700,
                  fontFamily: "ui-monospace, monospace",
                }}
              />
            )}

            {/* Candlestick: una sola Bar con rango [low, high] y shape propia
                que centra mecha y cuerpo en la misma X. */}
            <Bar
              dataKey="wickRange"
              barSize={bodySize}
              isAnimationActive={false}
              shape={CandleShape}
            />

            {/* Entradas y salidas reales del backtest, alineadas por clave única de vela. */}
            {visibleMarkers.map((marker) => {
              const candle = chartDataWithEma[marker.candleIndex]
              if (!candle) return null
              return (
                <ReferenceDot
                  key={marker.key}
                  x={candle._xKey}
                  y={marker.price}
                  ifOverflow="visible"
                  isFront={true}
                  shape={(props) => <TradeMarkerShape {...props} marker={marker} />}
                />
              )
            })}

            {/* EMA 50 (Amber solid) - serie canonica del backend */}
            <Line
              type="monotone"
              dataKey="ema50"
              stroke="#f59e0b"
              strokeWidth={1.5}
              dot={false}
              connectNulls={true}
              isAnimationActive={false}
            />

            {/* EMA 100 (Sky solid) - serie canonica del backend */}
            <Line
              type="monotone"
              dataKey="ema100"
              stroke="#38bdf8"
              strokeWidth={1.4}
              dot={false}
              connectNulls={true}
              isAnimationActive={false}
            />

            {/* EMA 200 (Purple solid) - serie canonica del backend */}
            <Line
              type="monotone"
              dataKey="ema200"
              stroke="#a855f7"
              strokeWidth={1.4}
              dot={false}
              connectNulls={true}
              isAnimationActive={false}
            />
          </ComposedChart>
        </ResponsiveContainer>

      </div>

      {/* Hint de navegación + rango visible con texto en blanco */}
      <div className="flex flex-wrap items-center justify-between gap-2 pt-2 text-[10px] font-mono text-slate-400 min-w-0">
        <span className="flex items-center gap-1.5 text-slate-300 min-w-0">
          <Activity className="w-3 h-3 text-[#00f5c4] flex-shrink-0" />
          <span className="hidden sm:inline">DRAG: DESPLAZAR · RUEDA: ZOOM · &lt;&lt; LLEVAR HASTA ATRÁS</span>
          <span className="sm:hidden">ARRASTRAR · ZOOM</span>
        </span>
        <div className="flex items-center gap-2.5 text-white font-medium ml-auto">
          {markers.length > 0 && (
            <span className="text-cyan-300">
              {visibleMarkers.length}/{markers.length} órdenes visibles
            </span>
          )}
          <span>
            {visibleRange} de {total} velas
            {!isLive && win.effEnd <= total && (
              <span className="text-amber-400 ml-2 font-bold tracking-wider">· HISTORIAL</span>
            )}
          </span>
        </div>
      </div>
    </div>
  )
}
