"use client"

import React from "react"
import ChartCard from "@/components/indicators/ChartCard"
import CandleChart from "@/components/indicators/CandleChart"
import LiquidityBubbleMap from "@/components/indicators/LiquidityBubbleMap"
import VolumeAdxPanel from "@/components/indicators/VolumeAdxPanel"
import PriceActionZonesPanel from "@/components/indicators/PriceActionZonesPanel"
import MomentumOscillatorsPanel from "@/components/indicators/MomentumOscillatorsPanel"
import OrderFlowSwingsPanel from "@/components/indicators/OrderFlowSwingsPanel"
import SupportResistancePanel from "@/components/indicators/SupportResistancePanel"
import VpvrPanel from "@/components/indicators/VpvrPanel"
import { buildCandleAndVolumeSeries } from "@/components/indicators/indicatorSeries"
import { Gauge, Crosshair, Waves, GitCompare } from "lucide-react"

// Orquestador del grid de indicadores: prepara las series compartidas y
// compone cada bloque de análisis en su panel dedicado (sub-archivos).
const IndicatorGrid = ({ datos = {} }) => {
  const dec = datos.decimales ?? 2

  // Series compartidas: velas para el gráfico principal y volumen para la
  // tarjeta 24H Volume & ADX.
  const { candleData, volumeChartData } = buildCandleAndVolumeSeries(datos)

  return (
    <div className="space-y-4">
      {/* 1. Main Middle Card: Candlestick Chart */}
      <div id="candle-chart-section" className="synapse-card p-4 scroll-mt-20">
        <CandleChart
          key={`${datos.symbol}-${datos.timeframe}`}
          data={candleData}
          decimales={dec}
          timeframe={datos.timeframe || "15m"}
          bestBid={datos.bestBid}
          bestAsk={datos.bestAsk}
        />
      </div>

      {/* 2. Primary Indicator Row (3 Cards matching user design) */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {/* Card 1: RSI Oscillator */}
        <ChartCard
          title="RSI OSCILLATOR (14)"
          icon={<Gauge className="h-4 w-4 mr-1 text-[#00f5c4]" />}
          type="rsi"
          datos={datos}
        />

        {/* Card 2: MACD Indicator */}
        <ChartCard
          title="MACD (12, 26, 9)"
          icon={<Crosshair className="h-4 w-4 mr-1 text-[#00f5c4]" />}
          type="macd"
          datos={datos}
        />

        {/* Card 3: 24H Volume */}
        <VolumeAdxPanel datos={datos} volumeChartData={volumeChartData} />
      </div>

      {/* 2b. Trend Strength & Volatility Squeeze (par: ADX + Squeeze Momentum) */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <ChartCard
          title="ADX (14) TREND STRENGTH"
          icon={<Gauge className="h-4 w-4 mr-1 text-amber-400" />}
          type="adx"
          datos={datos}
        />
        <ChartCard
          title="SQUEEZE MOMENTUM (20, 2, 1.5)"
          icon={<Waves className="h-4 w-4 mr-1 text-[#00f5c4]" />}
          type="squeeze"
          datos={datos}
        />
      </div>

      {/* 3. Secondary Indicators Row (Bollinger Bands & Moving Averages with dynamic Y-axis scaling) */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <ChartCard
          title="BOLLINGER BANDS (20, 2σ)"
          icon={<Waves className="h-4 w-4 mr-1 text-cyan-400" />}
          type="bollinger"
          datos={datos}
        />
        <ChartCard
          title="MOVING AVERAGES (50/100/200)"
          icon={<GitCompare className="h-4 w-4 mr-1 text-[#00f5c4]" />}
          type="ema"
          datos={datos}
        />
      </div>

      {/* 4. Oscillators: Stochastic Oscillator (ChartCard) + Stochastic RSI (ChartCard) */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <ChartCard
          title="STOCHASTIC OSCILLATOR (14, 3, 3)"
          type="stoch"
          datos={datos}
        />
        <ChartCard
          title="STOCHASTIC RSI (14, 14, 3, 3)"
          type="stochRsi"
          datos={datos}
        />
      </div>

      {/* 5. Price Action: Order Blocks & Fair Value Gaps from endpoint OHLC data */}
      <PriceActionZonesPanel datos={datos} dec={dec} />

      {/* 6. Momentum osciladores: CCI + MFI */}
      <MomentumOscillatorsPanel datos={datos} />

      {/* 7. Order Flow (Executed Trades) & Liquidity Swings */}
      <OrderFlowSwingsPanel datos={datos} dec={dec} />

      {/* 8. Liquidity Bubble Map (Order Book Depth) */}
      <div className="grid grid-cols-1 gap-4">
        <LiquidityBubbleMap
          depthRaw={datos.depthRaw}
          precio={datos.precio}
          decimales={dec}
          buyerPercent={datos.buyerPercent}
          bookAgeSeconds={datos.bookAgeSeconds}
          orderBookBandPercent={datos.orderBookBandPercent}
          orderBookSource={datos.orderBookSource}
        />
      </div>

      {/* 8b. VPVR: Volume Profile Visible Range (Number of Rows) */}
      <VpvrPanel datos={datos} dec={dec} />

      {/* 9. Support and Resistance Levels (Pivot Points) */}
      <SupportResistancePanel datos={datos} dec={dec} />
    </div>
  )
}

export default React.memo(IndicatorGrid, (prev, next) => {
  const p = prev.datos || {}
  const n = next.datos || {}
  if (p.precio !== n.precio) return false
  if (p.symbol !== n.symbol || p.timeframe !== n.timeframe) return false
  if (p.orderBlocks !== n.orderBlocks || p.fairValueGaps !== n.fairValueGaps) return false
  if (p.orderFlow !== n.orderFlow || p.liquiditySwings !== n.liquiditySwings) return false
  if (p.vpvr !== n.vpvr || p.pivot !== n.pivot) return false
  // El snapshot del order book se renueva en su propio ciclo (~12 s de TTL),
  // independiente de los ticks de precio: sin estos campos en el comparador,
  // el BubbleMap quedaba congelado con libro, dominancia y edad del libro
  // viejos mientras el resto del dashboard (PriceCard) seguía en vivo.
  if (p.depthRaw !== n.depthRaw || p.buyerPercent !== n.buyerPercent) return false
  if (p.bookAgeSeconds !== n.bookAgeSeconds) return false
  if (p.orderBookBandPercent !== n.orderBookBandPercent) return false
  if (p.orderBookSource !== n.orderBookSource) return false
  const pTime = p.history?.times?.[p.history.times.length - 1]
  const nTime = n.history?.times?.[n.history.times.length - 1]
  if (pTime !== nTime) return false
  return true
})
