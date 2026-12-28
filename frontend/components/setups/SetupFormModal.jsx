"use client"

import React, { useState, useEffect } from "react"
import { X, TrendingUp, TrendingDown, Calculator, ShieldCheck, Bot } from "lucide-react"
import { SetupConditionBuilder } from "./SetupConditionBuilder"
import { calculateRiskReward } from "./setupUtils"
import { inferMarketFromSymbol, resolveMarketProvider } from "@/services/api/tradingApi"

const MARKET_OPTIONS = [
  { value: "crypto", label: "Cripto Spot" },
  { value: "crypto_perp", label: "Cripto Perps" },
  { value: "stock", label: "Acciones / Índices" },
]

const PROVIDERS_BY_MARKET = {
  crypto: [
    { value: "coinbase", label: "COINBASE" },
    { value: "binance", label: "BINANCE" },
    { value: "kraken", label: "KRAKEN" },
  ],
  crypto_perp: [{ value: "kraken", label: "KRAKEN" }],
  stock: [
    { value: "alpaca", label: "ALPACA" },
    { value: "yahoo", label: "YAHOO" },
  ],
}

const TIMEFRAME_OPTIONS = ["1m", "5m", "15m", "1h", "4h", "6h", "1d"]

export function SetupFormModal({
  isOpen,
  onClose,
  onSubmit,
  initialData = null,
  activeSymbol = "BTCUSDT",
  activeMarket = "crypto",
  activeProvider = "coinbase",
  activeTimeframe = "15m",
  currentPrice = null,
}) {
  const [symbol, setSymbol] = useState(activeSymbol)
  const [market, setMarket] = useState(activeMarket)
  const [provider, setProvider] = useState(activeProvider)
  const [timeframe, setTimeframe] = useState(activeTimeframe)
  const [direction, setDirection] = useState("LONG")
  const [entryPrice, setEntryPrice] = useState("")
  const [stopLoss, setStopLoss] = useState("")
  const [takeProfit, setTakeProfit] = useState("")
  const [riskAmount, setRiskAmount] = useState("100")
  const [riskPercent, setRiskPercent] = useState("1.0")
  const [conditions, setConditions] = useState([])
  const [notes, setNotes] = useState("")
  const [calcMetrics, setCalcMetrics] = useState(null)
  // Capa de ejecución Kraken (solo mercados cripto)
  const [orderType, setOrderType] = useState("limit")
  const [quantity, setQuantity] = useState("")
  const [executionEnabled, setExecutionEnabled] = useState(false)
  const [leverage, setLeverage] = useState("")
  const [marginUsd, setMarginUsd] = useState("")

  useEffect(() => {
    if (initialData) {
      const nextSymbol = initialData.symbol || activeSymbol
      const nextMarket = initialData.market || inferMarketFromSymbol(nextSymbol, activeMarket)
      const nextProvider = resolveMarketProvider(
        nextSymbol,
        nextMarket,
        initialData.provider || activeProvider,
      )
      setSymbol(nextSymbol)
      setMarket(nextMarket)
      setProvider(nextProvider)
      setTimeframe(initialData.timeframe || activeTimeframe)
      setDirection(initialData.direction || "LONG")
      setEntryPrice(String(initialData.entry_price || ""))
      setStopLoss(String(initialData.stop_loss || ""))
      setTakeProfit(String(initialData.take_profit || ""))
      setRiskAmount(String(initialData.risk_amount || "100"))
      setRiskPercent(String(initialData.risk_percent || "1.0"))
      setConditions(initialData.conditions || [])
      setNotes(initialData.notes || "")
      setOrderType(initialData.order_type || "limit")
      setQuantity(initialData.quantity != null ? String(initialData.quantity) : "")
      setExecutionEnabled(Boolean(initialData.execution_enabled))
      setLeverage(initialData.leverage != null ? String(initialData.leverage) : "")
      setMarginUsd(initialData.margin_usd != null ? String(initialData.margin_usd) : "")
    } else {
      const nextMarket = inferMarketFromSymbol(activeSymbol, activeMarket)
      const nextProvider = resolveMarketProvider(activeSymbol, nextMarket, activeProvider)
      setSymbol(activeSymbol)
      setMarket(nextMarket)
      setProvider(nextProvider)
      setTimeframe(activeTimeframe)
      setDirection("LONG")
      const curr = currentPrice ? String(currentPrice) : ""
      setEntryPrice(curr)
      setStopLoss("")
      setTakeProfit("")
      setRiskAmount("100")
      setRiskPercent("1.0")
      setConditions([])
      setNotes("")
      setOrderType("limit")
      setQuantity("")
      setExecutionEnabled(false)
      setLeverage("")
      setMarginUsd("")
    }
  }, [initialData, activeSymbol, activeMarket, activeProvider, activeTimeframe, currentPrice, isOpen])

  const handleSymbolChange = (rawValue) => {
    setSymbol(rawValue)
    if (!initialData) {
      const inferredMarket = inferMarketFromSymbol(rawValue, market)
      if (inferredMarket !== market) {
        setMarket(inferredMarket)
      }
      setProvider((prev) => resolveMarketProvider(rawValue, inferredMarket, prev))
    }
  }

  const handleMarketChange = (nextMarket) => {
    setMarket(nextMarket)
    setProvider((prev) => resolveMarketProvider(symbol, nextMarket, prev))
  }

  const availableProviders = PROVIDERS_BY_MARKET[market] || PROVIDERS_BY_MARKET.crypto

  // Recalcular métricas de riesgo en vivo
  useEffect(() => {
    const res = calculateRiskReward({
      direction,
      entryPrice: Number(entryPrice),
      stopLoss: Number(stopLoss),
      takeProfit: Number(takeProfit),
      riskAmount: Number(riskAmount),
    })
    setCalcMetrics(res)
  }, [direction, entryPrice, stopLoss, takeProfit, riskAmount])

  if (!isOpen) return null

  const handleSubmit = (e) => {
    e.preventDefault()
    if (!calcMetrics || !calcMetrics.isValid) return

    const isCryptoMarket = market === "crypto" || market === "crypto_perp"
    const payload = {
      symbol: symbol.trim().toUpperCase(),
      market,
      provider,
      timeframe,
      direction,
      entry_price: Number(entryPrice),
      stop_loss: Number(stopLoss),
      take_profit: Number(takeProfit),
      risk_amount: Number(riskAmount) || 0,
      risk_percent: Number(riskPercent) || calcMetrics.riskPercent,
      conditions,
      notes: notes.trim(),
      // Capa de ejecución Kraken (solo mercados cripto)
      order_type: isCryptoMarket ? orderType : "limit",
      quantity: isCryptoMarket && quantity.trim() !== "" ? Number(quantity) : null,
      execution_enabled: isCryptoMarket ? executionEnabled : false,
      leverage: isCryptoMarket && leverage.trim() !== "" ? Number(leverage) : null,
      margin_usd: isCryptoMarket && marginUsd.trim() !== "" ? Number(marginUsd) : null,
    }

    onSubmit(payload)
  }

  const isFormValid =
    calcMetrics && calcMetrics.isValid && Number(entryPrice) > 0 && Number(stopLoss) > 0 && Number(takeProfit) > 0

  return (
    <div className="fixed inset-0 z-[120] flex items-center justify-center p-2 sm:p-4 bg-black/80 backdrop-blur-sm animate-in fade-in duration-200">
      <div className="w-full sm:max-w-xl md:max-w-2xl lg:max-w-3xl xl:max-w-4xl 2xl:max-w-5xl h-[88dvh] max-h-[94dvh] bg-[#0c1420] border border-[#1b2b3d] rounded-2xl shadow-2xl overflow-hidden font-mono text-slate-200 flex flex-col">
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-[#142335] bg-[#070c14]">
          <div className="flex items-center gap-2 text-[#00f5c4] font-bold text-sm">
            <Calculator className="w-4 h-4" />
            <span>{initialData ? "EDITAR TRADING SETUP" : "CONFIGURAR NUEVO SETUP"}</span>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="text-slate-400 hover:text-white p-1 rounded hover:bg-slate-800 transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Formulario scrollable */}
        <form onSubmit={handleSubmit} className="flex-1 overflow-y-auto p-4 sm:p-6 space-y-4">
          {/* Fila 1: Activo, Mercado, Dirección, Temporalidad, Feed de Datos */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 text-xs">
            <div>
              <label className="block text-slate-400 mb-1 font-semibold">Activo</label>
              <input
                type="text"
                value={symbol}
                onChange={(e) => handleSymbolChange(e.target.value)}
                className="w-full bg-[#070c14] border border-[#1b2b3d] rounded-lg px-3 py-2 text-slate-100 uppercase focus:outline-none focus:border-[#00f5c4]"
                required
              />
            </div>

            <div>
              <label className="block text-slate-400 mb-1 font-semibold">Mercado</label>
              <select
                aria-label="Mercado"
                value={market}
                onChange={(e) => handleMarketChange(e.target.value)}
                className="w-full bg-[#070c14] border border-[#1b2b3d] rounded-lg px-3 py-2 text-slate-100 focus:outline-none focus:border-[#00f5c4]"
              >
                {MARKET_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-slate-400 mb-1 font-semibold">Dirección</label>
              <div className="grid grid-cols-2 gap-1 p-0.5 bg-[#070c14] border border-[#1b2b3d] rounded-lg">
                <button
                  type="button"
                  onClick={() => setDirection("LONG")}
                  className={`py-1.5 rounded text-[11px] font-bold flex items-center justify-center gap-1 transition-colors ${
                    direction === "LONG"
                      ? "bg-emerald-500/20 text-emerald-400 border border-emerald-500/40"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  <TrendingUp className="w-3 h-3" />
                  <span>LONG</span>
                </button>
                <button
                  type="button"
                  onClick={() => setDirection("SHORT")}
                  className={`py-1.5 rounded text-[11px] font-bold flex items-center justify-center gap-1 transition-colors ${
                    direction === "SHORT"
                      ? "bg-rose-500/20 text-rose-400 border border-rose-500/40"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  <TrendingDown className="w-3 h-3" />
                  <span>SHORT</span>
                </button>
              </div>
            </div>

            <div>
              <label className="block text-slate-400 mb-1 font-semibold">Temporalidad</label>
              <select
                aria-label="Temporalidad"
                value={timeframe}
                onChange={(e) => setTimeframe(e.target.value)}
                className="w-full bg-[#070c14] border border-[#1b2b3d] rounded-lg px-3 py-2 text-slate-100 focus:outline-none focus:border-[#00f5c4]"
              >
                {TIMEFRAME_OPTIONS.map((tf) => (
                  <option key={tf} value={tf}>
                    {tf}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-slate-400 mb-1 font-semibold">Feed de Datos</label>
              <select
                aria-label="Feed de Datos"
                value={provider}
                onChange={(e) => setProvider(e.target.value)}
                className="w-full bg-[#070c14] border border-[#1b2b3d] rounded-lg px-3 py-2 text-slate-100 uppercase focus:outline-none focus:border-[#00f5c4]"
              >
                {availableProviders.map((prov) => (
                  <option key={prov.value} value={prov.value}>
                    {prov.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {/* Fila 2: Precios de Entrada, Stop Loss, Take Profit */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
            <div>
              <div className="flex justify-between items-center mb-1">
                <label className="text-slate-400 font-semibold">Precio de Entrada</label>
                {currentPrice && (
                  <button
                    type="button"
                    onClick={() => setEntryPrice(String(currentPrice))}
                    className="text-[10px] text-[#00f5c4] hover:underline"
                  >
                    Usar actual
                  </button>
                )}
              </div>
              <input
                type="number"
                step="any"
                placeholder="Ej: 104250.00"
                value={entryPrice}
                onChange={(e) => setEntryPrice(e.target.value)}
                className="w-full bg-[#070c14] border border-[#1b2b3d] rounded-lg px-3 py-2 text-slate-100 focus:outline-none focus:border-[#00f5c4]"
                required
              />
            </div>

            <div>
              <label className="block text-slate-400 mb-1 font-semibold text-rose-400">
                Stop Loss (Invalidación)
              </label>
              <input
                type="number"
                step="any"
                placeholder="Ej: 103200.00"
                value={stopLoss}
                onChange={(e) => setStopLoss(e.target.value)}
                className="w-full bg-[#070c14] border border-[#1b2b3d] rounded-lg px-3 py-2 text-rose-300 focus:outline-none focus:border-rose-500"
                required
              />
            </div>

            <div>
              <label className="block text-slate-400 mb-1 font-semibold text-emerald-400">
                Take Profit (Target)
              </label>
              <input
                type="number"
                step="any"
                placeholder="Ej: 107500.00"
                value={takeProfit}
                onChange={(e) => setTakeProfit(e.target.value)}
                className="w-full bg-[#070c14] border border-[#1b2b3d] rounded-lg px-3 py-2 text-emerald-300 focus:outline-none focus:border-emerald-500"
                required
              />
            </div>
          </div>

          {/* Panel de Cálculo de Riesgo y Ganancia en Vivo */}
          <div className="p-3.5 rounded-xl bg-[#070c14] border border-[#142335] text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2 mb-2 pb-2 border-b border-[#142335]">
              <span className="font-bold text-slate-300 flex items-center gap-1.5 min-w-0">
                <ShieldCheck className="w-4 h-4 text-[#00f5c4] flex-shrink-0" />
                <span>Gestión de Riesgo Cuantitativa</span>
              </span>
              <div className="flex items-center gap-2">
                <span className="text-[11px] text-slate-400">Riesgo en $:</span>
                <input
                  type="number"
                  value={riskAmount}
                  onChange={(e) => setRiskAmount(e.target.value)}
                  className="w-20 bg-[#0c1420] border border-[#1b2b3d] rounded px-2 py-0.5 text-right text-slate-200 text-xs focus:outline-none focus:border-[#00f5c4]"
                />
              </div>
            </div>

            {calcMetrics && calcMetrics.isValid ? (
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-center">
                <div className="p-2 rounded bg-[#0c1420]">
                  <div className="text-[10px] text-slate-500 uppercase">Riesgo (%)</div>
                  <div className="font-bold text-rose-400 text-sm">-{calcMetrics.riskPercent}%</div>
                </div>
                <div className="p-2 rounded bg-[#0c1420]">
                  <div className="text-[10px] text-slate-500 uppercase">Ganancia (%)</div>
                  <div className="font-bold text-emerald-400 text-sm">+{calcMetrics.rewardPercent}%</div>
                </div>
                <div className="p-2 rounded bg-[#0c1420]">
                  <div className="text-[10px] text-slate-500 uppercase">Ratio R:R</div>
                  <div className="font-extrabold text-[#00f5c4] text-sm">1:{calcMetrics.rrRatio}</div>
                </div>
                <div className="p-2 rounded bg-[#0c1420]">
                  <div className="text-[10px] text-slate-500 uppercase">Ganancia Estimada</div>
                  <div className="font-bold text-slate-100 text-sm">${calcMetrics.potentialReward}</div>
                </div>
              </div>
            ) : (
              <div className="text-[11px] text-rose-400/90 py-1 flex items-center gap-1">
                <span>⚠️ {calcMetrics?.error || "Ingresa precios válidos para calcular el R:R."}</span>
              </div>
            )}
          </div>

          {/* Capa de Ejecución Kraken (solo mercados cripto) */}
          {(market === "crypto" || market === "crypto_perp") && (
            <div className="p-3.5 rounded-xl bg-[#070c14] border border-[#142335] text-xs space-y-3">
              <div className="flex items-center justify-between gap-2 pb-2 border-b border-[#142335]">
                <span className="font-bold text-slate-300 flex items-center gap-1.5 min-w-0">
                  <Bot className="w-4 h-4 text-violet-400 flex-shrink-0" />
                  <span>Ejecución en Kraken</span>
                </span>
                <label className="flex items-center gap-2 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={executionEnabled}
                    onChange={(e) => setExecutionEnabled(e.target.checked)}
                    className="rounded bg-[#0c1420] border-slate-700 text-[#00f5c4] focus:ring-0"
                  />
                  <span className={`font-bold ${executionEnabled ? "text-[#00f5c4]" : "text-slate-400"}`}>
                    {executionEnabled ? "AUTO-EJECUTAR AL ACTIVARSE" : "SOLO ALERTA"}
                  </span>
                </label>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-400 mb-1 font-semibold">Tipo de Orden</label>
                  <select
                    aria-label="Tipo de Orden"
                    value={orderType}
                    onChange={(e) => setOrderType(e.target.value)}
                    disabled={!executionEnabled}
                    className="w-full bg-[#0c1420] border border-[#1b2b3d] rounded-lg px-3 py-2 text-slate-100 focus:outline-none focus:border-[#00f5c4] disabled:opacity-50"
                  >
                    <option value="limit">Límite (entrada + SL + TP)</option>
                    <option value="market">Mercado (entrada inmediata)</option>
                  </select>
                </div>
                <div>
                  <label className="block text-slate-400 mb-1 font-semibold">
                    Cantidad del Trade {market === "crypto_perp" ? "(contratos)" : "(unidades base)"}
                  </label>
                  <input
                    type="number"
                    step="any"
                    min="0"
                    placeholder={market === "crypto_perp" ? "Vacío = margen × apalancamiento" : "Vacío = sizing por Riesgo en $"}
                    value={quantity}
                    onChange={(e) => setQuantity(e.target.value)}
                    disabled={!executionEnabled}
                    className="w-full bg-[#0c1420] border border-[#1b2b3d] rounded-lg px-3 py-2 text-slate-100 focus:outline-none focus:border-[#00f5c4] disabled:opacity-50"
                  />
                </div>
              </div>

              {/* Margen + apalancamiento: solo perpetuos (Kraken Futures) */}
              {market === "crypto_perp" && (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-slate-400 mb-1 font-semibold">
                      Margen (USD)
                    </label>
                    <input
                      type="number"
                      step="any"
                      min="0"
                      placeholder="Ej: 100"
                      value={marginUsd}
                      onChange={(e) => setMarginUsd(e.target.value)}
                      disabled={!executionEnabled}
                      className="w-full bg-[#0c1420] border border-[#1b2b3d] rounded-lg px-3 py-2 text-slate-100 focus:outline-none focus:border-[#00f5c4] disabled:opacity-50"
                    />
                  </div>
                  <div>
                    <label className="block text-slate-400 mb-1 font-semibold">
                      Apalancamiento (x)
                    </label>
                    <input
                      type="number"
                      step="any"
                      min="1"
                      placeholder="Ej: 10"
                      value={leverage}
                      onChange={(e) => setLeverage(e.target.value)}
                      disabled={!executionEnabled}
                      className="w-full bg-[#0c1420] border border-[#1b2b3d] rounded-lg px-3 py-2 text-slate-100 focus:outline-none focus:border-[#00f5c4] disabled:opacity-50"
                    />
                  </div>
                </div>
              )}

              <div className="text-[10px] text-slate-500 leading-relaxed">
                {executionEnabled ? (
                  market === "crypto_perp" ? (
                    <span>
                      🤖 Al <b className="text-emerald-400">ACTIVARSE</b> el setup, la orden se envía a{" "}
                      <b className="text-slate-300">Kraken Futures</b> (requiere clave de Derivatives
                      aparte: <code className="text-violet-300">KRAKENAPIPFUTUROS</code>). El tamaño se
                      calcula como <b>margen × apalancamiento / entrada</b> (o la cantidad explícita).
                      Se colocan además SL/TP como órdenes <i>reduce-only</i>. Si el setup se{" "}
                      <b className="text-rose-400">INVALIDA</b>, no se envía nada.
                    </span>
                  ) : (
                    <span>
                      🤖 Al <b className="text-emerald-400">ACTIVARSE</b> el setup (precio en zona de
                      entrada + condiciones cumplidas), la orden se envía automáticamente a{" "}
                      <b className="text-slate-300">Kraken Spot</b>
                      {orderType === "limit" ? " (límite + protecciones SL/TP)" : " (a mercado + protecciones SL/TP)"}.
                      Si el setup se <b className="text-rose-400">INVALIDA</b>, no se envía nada.
                      Con <code className="text-violet-300">KRAKEN_EXECUTION_ENABLED=false</code> la
                      ejecución queda en pausa (no se envía nada). Todo aparece en{" "}
                      <b className="text-slate-300">Portafolio</b>.
                    </span>
                  )
                ) : (
                  <span>
                    Activa la auto-ejecución para enviar la orden a Kraken cuando el setup se active.
                    Solo se ejecutan activos de la whitelist de la app.
                  </span>
                )}
              </div>
            </div>
          )}

          {/* Constructor Dinámico de Condiciones Multi-Indicador */}
          <SetupConditionBuilder conditions={conditions} onChange={setConditions} />

          {/* Notas / Análisis del Setup */}
          <div>
            <label className="block text-slate-400 mb-1 text-xs font-semibold">Tesis / Notas del Análisis</label>
            <textarea
              rows={2}
              placeholder="Ej: Entrada tras barrido de liquidez en soporte 4H con divergencia alcista en RSI..."
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              className="w-full bg-[#070c14] border border-[#1b2b3d] rounded-lg px-3 py-2 text-xs text-slate-100 placeholder:text-slate-600 focus:outline-none focus:border-[#00f5c4]"
            />
          </div>

          {/* Footer del Formulario */}
          <div className="pt-3 border-t border-[#142335] flex flex-wrap items-center justify-end gap-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-lg bg-[#142335] text-slate-300 text-xs font-semibold hover:bg-[#1b2b3d] transition-colors"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={!isFormValid}
              className={`px-5 py-2 rounded-lg font-bold text-xs transition-colors shadow-lg ${
                isFormValid
                  ? "bg-[#00f5c4] text-[#070c14] hover:bg-[#33f7d0] shadow-[#00f5c4]/10 cursor-pointer"
                  : "bg-slate-800 text-slate-500 border border-slate-700 cursor-not-allowed"
              }`}
            >
              {initialData ? "GUARDAR CAMBIOS" : "+ CREAR SETUP"}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}

