// Construcción de series OHLC/volumen a partir de `datos.history`.
// Se extrae de IndicatorGrid para que el orquestador solo mapee y renderice.

// Prepara velas (hasta 500 por defecto en vivo, o todas las compactadas en backtest)
// y barras de volumen alineadas con el mismo eje temporal.
export function buildCandleAndVolumeSeries(datos, { maxCandles = 500 } = {}) {
  const candleData = []
  const volumeChartData = []

  if (datos.history && Array.isArray(datos.history.opens)) {
    const len = datos.history.closes.length
    const limit = Number.isFinite(maxCandles) && maxCandles > 0 ? maxCandles : 500
    const startIdx = Math.max(0, len - limit)

    for (let i = startIdx; i < len; i++) {
      const o = Number(datos.history.opens[i])
      const h = Number(datos.history.highs[i])
      const l = Number(datos.history.lows[i])
      const c = Number(datos.history.closes[i])
      // Volumen de la vela SOLO del dato del backend (history.volumes). Si la
      // serie no viene, se usa 0 (ausencia veraz): antes se inventaba una altura
      // con Math.abs(c - o) * 100, un dato generico que no proviene de la API.
      const vol = datos.history.volumes ? Number(datos.history.volumes[i]) : 0
      const isBull = c >= o

      const t = new Date(datos.history.times[i]).toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit",
        timeZone: "UTC",
      })

      candleData.push({
        time: t,
        open: o,
        high: h,
        low: l,
        close: c,
        wickRange: [l, h],
        bodyRange: [o, c],
        // EMAs canonicas del backend (compute_ema_series, sembradas con SMA),
        // alineadas por indice con closes. Se usan como overlay del grafico de
        // velas en lugar de recalcularlas aqui con un seed ingenuo.
        ema50: datos.history.ema50?.[i] ?? null,
        ema100: datos.history.ema100?.[i] ?? null,
        ema200: datos.history.ema200?.[i] ?? null,
      })

      volumeChartData.push({
        time: t,
        // Volumen real de la vela (quote USDT). Si una vela no tuvo volumen, se
        // muestra 0 (ausencia veraz) en lugar de inventar una altura.
        volume: Number.isFinite(vol) ? vol : 0,
        isBull,
      })
    }
  }

  return { candleData, volumeChartData }
}

const finiteOrNull = (value) => {
  if (value === null || value === undefined || value === "") return null
  const number = Number(value)
  return Number.isFinite(number) ? number : null
}

const timestampMillis = (value) => {
  if (typeof value === "string" && value.trim() && !Number.isFinite(Number(value))) {
    const parsed = Date.parse(value)
    return Number.isFinite(parsed) ? parsed : null
  }
  const number = finiteOrNull(value)
  if (number === null) return null
  return Math.abs(number) < 1e11 ? number * 1000 : number
}

export function formatBacktestTimestamp(value, index = 0) {
  const millis = timestampMillis(value)
  // Los scripts sin timestamps reales emiten índices 0..N; no mostrarlos como 1970.
  if (millis === null || (finiteOrNull(value) !== null && Math.abs(Number(value)) < 100000)) {
    return `#${index + 1}`
  }
  const date = new Date(millis)
  if (Number.isNaN(date.getTime())) return `#${index + 1}`
  const month = String(date.getUTCMonth() + 1).padStart(2, "0")
  const day = String(date.getUTCDate()).padStart(2, "0")
  const hour = String(date.getUTCHours()).padStart(2, "0")
  const minute = String(date.getUTCMinutes()).padStart(2, "0")
  return `${month}-${day} ${hour}:${minute}`
}

// Adapta el contrato [CHART] del sandbox a las series que ya consumen los
// gráficos de la terminal. No recalcula equity ni operaciones: solo formatea.
export function buildBacktestChartSeries(charts = {}) {
  const timestamps = Array.isArray(charts?.timestamps) ? charts.timestamps : []
  const equity = Array.isArray(charts?.equity) ? charts.equity : []
  const benchmark = Array.isArray(charts?.benchmark) ? charts.benchmark : []
  const drawdown = Array.isArray(charts?.drawdown) ? charts.drawdown : []
  const pointCount = Math.max(timestamps.length, equity.length, benchmark.length, drawdown.length)
  const equityData = Array.from({ length: pointCount }, (_, index) => {
    const timestamp = timestamps[index] ?? index
    return {
      xKey: String(index),
      index,
      timestamp,
      time: formatBacktestTimestamp(timestamp, index),
      equity: finiteOrNull(equity[index]),
      benchmark: finiteOrNull(benchmark[index]),
      drawdown: finiteOrNull(drawdown[index]),
    }
  })

  const candles = charts?.candles || {}
  const closes = Array.isArray(candles.close) ? candles.close : []
  const candleTimes = Array.isArray(candles.timestamp) ? candles.timestamp : timestamps
  const validCandles = closes.map((close, index) => ({
    timestamp: candleTimes[index] ?? index,
    open: finiteOrNull(candles.open?.[index]),
    high: finiteOrNull(candles.high?.[index]),
    low: finiteOrNull(candles.low?.[index]),
    close: finiteOrNull(close),
    volume: finiteOrNull(candles.volume?.[index]) ?? 0,
    ema50: finiteOrNull(candles.ema50?.[index]),
    ema100: finiteOrNull(candles.ema100?.[index]),
    ema200: finiteOrNull(candles.ema200?.[index]),
  })).filter((candle) => (
    candle.open !== null && candle.high !== null && candle.low !== null && candle.close !== null
  ))

  const candleInput = {
    history: {
      times: validCandles.map((candle) => timestampMillis(candle.timestamp)),
      opens: validCandles.map((candle) => candle.open),
      highs: validCandles.map((candle) => candle.high),
      lows: validCandles.map((candle) => candle.low),
      closes: validCandles.map((candle) => candle.close),
      volumes: validCandles.map((candle) => candle.volume),
      ema50: validCandles.map((candle) => candle.ema50),
      ema100: validCandles.map((candle) => candle.ema100),
      ema200: validCandles.map((candle) => candle.ema200),
    },
  }
  const built = validCandles.length
    ? buildCandleAndVolumeSeries(candleInput, { maxCandles: validCandles.length })
    : { candleData: [], volumeChartData: [] }
  const hiddenCandleCount = validCandles.length - built.candleData.length
  const candleData = built.candleData.map((candle, index) => {
    const source = validCandles[hiddenCandleCount + index]
    return {
      ...candle,
      timestamp: source.timestamp,
      time: formatBacktestTimestamp(source.timestamp, hiddenCandleCount + index),
    }
  })
  const volumeChartData = built.volumeChartData.map((volume, index) => ({
    ...volume,
    time: candleData[index]?.time || volume.time,
  }))

  const nearestCandleIndex = (timestamp, fallbackIndex = null) => {
    const target = timestampMillis(timestamp)
    if (target === null || candleData.length === 0) {
      if (
        typeof fallbackIndex === "number" &&
        Number.isInteger(fallbackIndex) &&
        fallbackIndex >= 0 &&
        fallbackIndex < candleData.length
      ) {
        return fallbackIndex
      }
      return null
    }
    let nearest = 0
    let distance = Infinity
    candleData.forEach((candle, index) => {
      const current = timestampMillis(candle.timestamp)
      if (current === null) return
      const nextDistance = Math.abs(current - target)
      if (nextDistance < distance) {
        nearest = index
        distance = nextDistance
      }
    })
    if (distance === Infinity) {
      if (
        typeof fallbackIndex === "number" &&
        Number.isInteger(fallbackIndex) &&
        fallbackIndex >= 0 &&
        fallbackIndex < candleData.length
      ) {
        return fallbackIndex
      }
      return null
    }
    return nearest
  }

  const markers = []
  const tradesList = []
  const trades = Array.isArray(charts?.trades) ? charts.trades : []
  trades.forEach((trade, tradeIndex) => {
    const entryPrice = finiteOrNull(trade.entry_price)
    const exitPrice = finiteOrNull(trade.exit_price)
    const returnPct = finiteOrNull(trade.return_pct)
    const direction = trade.direction || "LONG"
    const entryIdx = nearestCandleIndex(trade.entry_timestamp, trade.entry_index)
    const exitIdx = nearestCandleIndex(trade.exit_timestamp, trade.exit_index)

    if (entryIdx !== null && entryPrice !== null) {
      markers.push({
        kind: "entry",
        timestamp: trade.entry_timestamp ?? candleData[entryIdx]?.timestamp,
        price: entryPrice,
        candleIndex: entryIdx,
        tradeIndex,
        direction,
        returnPct,
        key: `${tradeIndex}-entry`,
      })
    }
    if (exitIdx !== null && exitPrice !== null) {
      markers.push({
        kind: "exit",
        timestamp: trade.exit_timestamp ?? candleData[exitIdx]?.timestamp,
        price: exitPrice,
        candleIndex: exitIdx,
        tradeIndex,
        direction,
        returnPct,
        key: `${tradeIndex}-exit`,
      })
    }
    if ((entryIdx !== null && entryPrice !== null) || (exitIdx !== null && exitPrice !== null)) {
      tradesList.push({
        index: tradeIndex,
        direction,
        entryCandleIndex: entryIdx,
        exitCandleIndex: exitIdx,
        entryTime: entryIdx !== null ? candleData[entryIdx]?.time : null,
        exitTime: exitIdx !== null ? candleData[exitIdx]?.time : null,
        entryPrice,
        exitPrice,
        returnPct,
      })
    }
  })

  return {
    equityData,
    candleData,
    volumeChartData,
    markers,
    tradesList,
    initialCapital: finiteOrNull(charts?.initial_capital),
    currency: charts?.currency || "",
  }
}
