import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import MetricsVisualizer from "@/components/sandbox/MetricsVisualizer"
import { buildBacktestChartSeries } from "@/components/indicators/indicatorSeries"

Object.defineProperty(globalThis, "IS_REACT_ACT_ENVIRONMENT", {
  configurable: true,
  value: true,
})

function buildSampleBacktest(candleCount = 600, { flatEquity = false } = {}) {
  const baseTs = Date.UTC(2026, 0, 1, 0, 0, 0) / 1000
  const candleTimestamp: number[] = []
  const opens: number[] = []
  const highs: number[] = []
  const lows: number[] = []
  const closes: number[] = []
  const ema50: number[] = []
  const ema100: number[] = []
  const ema200: number[] = []
  const timestamps: number[] = []
  const equity: number[] = []
  const benchmark: number[] = []
  const drawdown: number[] = []

  let peak = 10000
  for (let i = 0; i < candleCount; i += 1) {
    const ts = baseTs + i * 900
    const wave = Math.sin(i / 18) * 18
    const open = 1500 + wave
    const close = open + (i % 2 === 0 ? 4 : -3)
    const high = Math.max(open, close) + 5
    const low = Math.min(open, close) - 5

    candleTimestamp.push(ts)
    opens.push(Number(open.toFixed(2)))
    highs.push(Number(high.toFixed(2)))
    lows.push(Number(low.toFixed(2)))
    closes.push(Number(close.toFixed(2)))
    ema50.push(Number((close - 4).toFixed(2)))
    ema100.push(Number((close - 8).toFixed(2)))
    ema200.push(Number((close - 12).toFixed(2)))

    timestamps.push(ts)
    if (flatEquity) {
      equity.push(10000)
      benchmark.push(10000)
      drawdown.push(0)
    } else {
      const ddDip = i >= 120 && i <= 140 ? -180 : 0
      const eq = Number((10000 + i * 1.2 + ddDip).toFixed(2))
      peak = Math.max(peak, eq)
      equity.push(eq)
      benchmark.push(Number((10000 + Math.sin(i / 25) * 90).toFixed(2)))
      drawdown.push(Number((((eq - peak) / peak) * 100).toFixed(2)))
    }
  }

  // Todos los trades ocurren en velas tempranas (< candleCount - 120) para verificar auto-enfoque
  const trades = [
    {
      entry_timestamp: candleTimestamp[40],
      exit_timestamp: candleTimestamp[52],
      entry_index: 40,
      exit_index: 52,
      entry_price: closes[40],
      exit_price: closes[52],
      direction: "LONG",
      return_pct: 2.45,
    },
    {
      entry_timestamp: candleTimestamp[110],
      exit_timestamp: candleTimestamp[130],
      entry_index: 110,
      exit_index: 130,
      entry_price: closes[110],
      exit_price: closes[130],
      direction: "LONG",
      return_pct: -1.35,
    },
  ]

  return {
    metrics: {
      profit_factor: 1.42,
      total_return_pct: 5.8,
      total_trades: 2,
      win_rate_pct: 50,
    },
    charts: {
      timestamps,
      equity,
      benchmark,
      drawdown,
      initial_capital: 10000,
      currency: "USDT",
      candles: {
        timestamp: candleTimestamp,
        open: opens,
        high: highs,
        low: lows,
        close: closes,
        ema50,
        ema100,
        ema200,
      },
      trades,
    },
  }
}

describe("Backtest charts DOM rendering", () => {
  let container: HTMLDivElement
  let root: Root
  const originalClientWidth = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "clientWidth")
  const originalClientHeight = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "clientHeight")
  const originalOffsetWidth = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "offsetWidth")
  const originalOffsetHeight = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "offsetHeight")
  const originalGetBCR = HTMLElement.prototype.getBoundingClientRect

  beforeEach(() => {
    container = document.createElement("div")
    document.body.append(container)
    root = createRoot(container)

    Object.defineProperty(HTMLElement.prototype, "clientWidth", {
      configurable: true,
      get() {
        return this.tagName === "DIV" ? 640 : 28
      },
    })
    Object.defineProperty(HTMLElement.prototype, "clientHeight", {
      configurable: true,
      get() {
        return this.tagName === "DIV" ? 280 : 12
      },
    })
    Object.defineProperty(HTMLElement.prototype, "offsetWidth", {
      configurable: true,
      get() {
        return this.tagName === "DIV" ? 640 : 28
      },
    })
    Object.defineProperty(HTMLElement.prototype, "offsetHeight", {
      configurable: true,
      get() {
        return this.tagName === "DIV" ? 280 : 12
      },
    })
    HTMLElement.prototype.getBoundingClientRect = function () {
      const isDiv = this.tagName === "DIV"
      const w = isDiv ? 640 : 28
      const h = isDiv ? 280 : 12
      return {
        width: w,
        height: h,
        top: 0,
        left: 0,
        right: w,
        bottom: h,
        x: 0,
        y: 0,
        toJSON: () => ({}),
      }
    }

    vi.stubGlobal(
      "ResizeObserver",
      class {
        callback: ResizeObserverCallback
        constructor(callback: ResizeObserverCallback) {
          this.callback = callback
        }
        observe(target: Element) {
          this.callback(
            [
              {
                target,
                contentRect: {
                  width: 640,
                  height: 280,
                  top: 0,
                  left: 0,
                  bottom: 280,
                  right: 640,
                  x: 0,
                  y: 0,
                  toJSON: () => ({}),
                },
              } as ResizeObserverEntry,
            ],
            this as unknown as ResizeObserver,
          )
        }
        unobserve() {}
        disconnect() {}
      },
    )
  })

  afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
    vi.unstubAllGlobals()
    if (originalClientWidth) Object.defineProperty(HTMLElement.prototype, "clientWidth", originalClientWidth)
    if (originalClientHeight) Object.defineProperty(HTMLElement.prototype, "clientHeight", originalClientHeight)
    if (originalOffsetWidth) Object.defineProperty(HTMLElement.prototype, "offsetWidth", originalOffsetWidth)
    if (originalOffsetHeight) Object.defineProperty(HTMLElement.prototype, "offsetHeight", originalOffsetHeight)
    HTMLElement.prototype.getBoundingClientRect = originalGetBCR
  })

  it("preserves compacted backtest candle series beyond 500 points and builds tradesList and xKey", () => {
    const sample = buildSampleBacktest(1200)
    const series = buildBacktestChartSeries(sample.charts)
    expect(series.candleData).toHaveLength(1200)
    expect(series.equityData).toHaveLength(1200)
    expect(series.equityData[0].xKey).toBe("0")
    expect(series.equityData[1199].xKey).toBe("1199")
    expect(series.tradesList).toHaveLength(2)
    expect(series.markers).toHaveLength(4)
  })

  it("renders Equity Curve paths, Drawdown area, and early buy/sell trade markers on the candle chart", async () => {
    const sample = buildSampleBacktest(300)

    await act(async () => {
      root.render(<MetricsVisualizer metrics={sample.metrics} charts={sample.charts} />)
    })

    // 1) Equity Curve visible con líneas de estrategia + benchmark y eje Y
    const equityCurves = container.querySelectorAll(".recharts-line-curve")
    expect(equityCurves.length).toBeGreaterThanOrEqual(2)
    const equityYTicks = container.querySelectorAll(".recharts-yAxis .recharts-cartesian-axis-tick")
    expect(equityYTicks.length).toBeGreaterThan(0)
    expect(container.textContent).toContain("PROFIT FACTOR")
    expect(container.textContent).toContain("Estrategia")

    // 2) Cambiar a Drawdown y verificar área/curva + eje Y
    const drawdownBtn = Array.from(container.querySelectorAll("button")).find(
      (btn) => btn.textContent?.trim() === "Drawdown",
    )
    expect(drawdownBtn).toBeTruthy()
    await act(async () => {
      drawdownBtn!.click()
    })

    expect(container.querySelectorAll(".recharts-area-area").length).toBeGreaterThanOrEqual(1)
    expect(container.querySelectorAll(".recharts-area-curve").length).toBeGreaterThanOrEqual(1)
    expect(container.querySelectorAll(".recharts-yAxis .recharts-cartesian-axis-tick").length).toBeGreaterThan(0)

    // 3) Cambiar a Precio y trades: auto-enfoca trades tempranos (velas 40..130) y renderiza marcadores
    const priceBtn = Array.from(container.querySelectorAll("button")).find(
      (btn) => btn.textContent?.trim() === "Precio y trades",
    )
    expect(priceBtn).toBeTruthy()
    await act(async () => {
      priceBtn!.click()
    })

    expect(container.querySelector('[data-testid="trade-marker-0-entry"]')).toBeTruthy()
    expect(container.querySelector('[data-testid="trade-marker-0-exit"]')).toBeTruthy()
    expect(container.querySelector('[data-testid="trade-marker-1-entry"]')).toBeTruthy()
    expect(container.querySelector('[data-testid="trade-marker-1-exit"]')).toBeTruthy()
    expect(container.textContent).toContain("4/4 órdenes visibles")

    // 4) Botón "Ver todo" muestra todas las 300 velas y mantiene los 4 marcadores visibles
    const fitAllBtn = Array.from(container.querySelectorAll("button")).find(
      (btn) => btn.textContent?.includes("Ver todo"),
    )
    expect(fitAllBtn).toBeTruthy()
    await act(async () => {
      fitAllBtn!.click()
    })

    expect(container.textContent).toContain("1–300 de 300 velas")
    expect(container.querySelector('[data-testid="trade-marker-0-entry"]')).toBeTruthy()
    expect(container.querySelector('[data-testid="trade-marker-1-exit"]')).toBeTruthy()
  }, 15000)

  it("renders non-collapsed curves and Y ticks even on flat equity and 0% drawdown", async () => {
    const flatSample = buildSampleBacktest(150, { flatEquity: true })

    await act(async () => {
      root.render(<MetricsVisualizer metrics={flatSample.metrics} charts={flatSample.charts} />)
    })

    expect(container.querySelectorAll(".recharts-line-curve").length).toBeGreaterThanOrEqual(1)
    expect(container.querySelectorAll(".recharts-yAxis .recharts-cartesian-axis-tick").length).toBeGreaterThanOrEqual(2)

    const drawdownBtn = Array.from(container.querySelectorAll("button")).find(
      (btn) => btn.textContent?.trim() === "Drawdown",
    )
    await act(async () => {
      drawdownBtn!.click()
    })

    expect(container.querySelectorAll(".recharts-area-area").length).toBeGreaterThanOrEqual(1)
    expect(container.querySelectorAll(".recharts-yAxis .recharts-cartesian-axis-tick").length).toBeGreaterThanOrEqual(2)
  })
})
