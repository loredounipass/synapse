"use client"

import Header from "@/components/Header"
import DashboardSidebar from "@/components/DashboardSidebar"
import PriceCard from "@/components/indicators/PriceCard"
import RecommendationCard from "@/components/indicators/RecommendationCard"
import IndicatorGrid from "@/components/indicators/IndicatorGrid"
import AiChat from "@/components/AiChat"
import { getRecommendation } from "@/utils/dataUtils"
import {
  fetchTradingData,
  fetchTradingProviderPreference,
  getStockDataProvider,
  resolveMarketProvider,
  saveTradingProviderPreference,
} from "@/services/api/tradingApi"
import { getApiErrorMessage } from "@/services/api/errorMessages"
import { useState, useEffect, useRef } from "react"
import useTradingSocket from "@/hooks/useTradingSocket"
import useGeoContext from "@/hooks/useGeoContext"

export default function Dashboard({ moneda, market = "crypto", onCambiarMoneda, view = "dashboard" }) {
  const isChatView = view === "chat"
  const [datos, setDatos] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [timeframe, setTimeframe] = useState("15m")
  const [provider, setProvider] = useState("coinbase")
  const [providerReady, setProviderReady] = useState(false)
  const [providerPreferenceError, setProviderPreferenceError] = useState(null)
  const [time, setTime] = useState("")
  const [mounted, setMounted] = useState(false)
  const [woodyScanning, setWoodyScanning] = useState(false)
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false)
  const [sidebarOpenMobile, setSidebarOpenMobile] = useState(false)
  const geoContext = useGeoContext()

  // Restaurar y guardar preferencia de colapso de la barra lateral
  useEffect(() => {
    try {
      const saved = localStorage.getItem("synapse_sidebar_collapsed")
      if (saved !== null) {
        setSidebarCollapsed(saved === "true")
      }
    } catch {
      // ignore
    }
  }, [])

  useEffect(() => {
    try {
      localStorage.setItem("synapse_sidebar_collapsed", String(sidebarCollapsed))
    } catch {
      // ignore
    }
  }, [sidebarCollapsed])

  // Atajo de teclado: Ctrl+B o Cmd+B para alternar barra lateral
  useEffect(() => {
    const handleKeyDown = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "b") {
        e.preventDefault()
        setSidebarCollapsed((prev) => !prev)
      }
    }
    window.addEventListener("keydown", handleKeyDown)
    return () => window.removeEventListener("keydown", handleKeyDown)
  }, [])

  const fetchCounterRef = useRef(0)
  const providerSaveCounterRef = useRef(0)
  // El socket no se abre hasta saber que proveedor mostrar: en modo Redis cada
  // 'join' registra un lease y el feeder empieza a calcular esa sala, asi que
  // conectarse con el default (coinbase) para luego cambiarse a binance costaba
  // un seed y un leave inutil.
  const resolvedProvider = resolveMarketProvider(moneda.symbol, market, provider)
  const activeSocketProvider =
    market === "crypto_perp"
      ? "kraken"
      : market === "stock" || providerReady
      ? resolvedProvider
      : null
  const {
    liveData,
    isConnected: socketConnected,
    isReconnecting: socketReconnecting,
    lastOutageMs,
  } = useTradingSocket(
    moneda.symbol,
    timeframe,
    market,
    activeSocketProvider,
  )

  useEffect(() => {
    setMounted(true)
    const updateTime = () => {
      const now = new Date()
      setTime(now.toLocaleTimeString("en-US", { hour12: false, timeZone: "UTC" }))
    }
    updateTime()
    const interval = setInterval(updateTime, 1000)
    return () => clearInterval(interval)
  }, [])

  useEffect(() => {
    if (market === "crypto_perp") {
      setProvider("kraken")
      setProviderReady(true)
      return
    }
    if (market === "stock") {
      setProvider(getStockDataProvider(moneda.symbol))
      setProviderReady(true)
      return
    }
    let cancelled = false
    fetchTradingProviderPreference()
      .then((preference) => {
        if (!cancelled) {
          setProvider(preference.crypto_provider)
          setProviderPreferenceError(null)
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setProviderPreferenceError(
            `No se pudo cargar el proveedor guardado: ${err.message}`,
          )
        }
      })
      .finally(() => {
        if (!cancelled) setProviderReady(true)
      })
    return () => {
      cancelled = true
    }
  }, [market, moneda.symbol])

  const fetchData = async (
    selectedTimeframe = timeframe,
    selectedProvider = provider,
  ) => {
    const currentFetch = ++fetchCounterRef.current
    try {
      const selectedMarketProvider =
        market === "stock"
          ? undefined
          : market === "crypto_perp"
          ? "kraken"
          : selectedProvider
      const nuevoDatos = await fetchTradingData(
        moneda.symbol,
        selectedTimeframe,
        market,
        selectedMarketProvider,
      )
      if (currentFetch === fetchCounterRef.current) {
        setDatos(nuevoDatos)
        setError(null)
      }
    } catch (err) {
      if (currentFetch === fetchCounterRef.current) {
        console.error("Error:", err)
        setError(getApiErrorMessage(
          err,
          "No se pudo conectar con el servidor de trading. Verifica tu conexión e inténtalo de nuevo.",
        ))
      }
    } finally {
      if (currentFetch === fetchCounterRef.current) {
        setLoading(false)
      }
    }
  }

  const handleTimeframeChange = (newTimeframe) => {
    setTimeframe(newTimeframe)
    setLoading(true)
    fetchData(newTimeframe)
  }

  const handleProviderChange = (event) => {
    const newProvider = event.target.value
    const previousProvider = provider
    const saveRequest = ++providerSaveCounterRef.current
    fetchCounterRef.current++
    setProvider(newProvider)
    setDatos(null)
    setLoading(true)
    setError(null)
    setProviderPreferenceError(null)
    saveTradingProviderPreference(newProvider).catch((err) => {
      if (saveRequest === providerSaveCounterRef.current) {
        setProvider(previousProvider)
        setProviderPreferenceError(
          `No se pudo guardar el proveedor seleccionado: ${err.message}`,
        )
      }
    })
  }

  useEffect(() => {
    if (!providerReady) return
    setLoading(true)
    fetchData(timeframe, provider)
  }, [moneda.symbol, market, provider, providerReady])

  useEffect(() => {
    if (!providerReady || lastOutageMs < 30000) return
    fetchData(timeframe, provider)
  }, [lastOutageMs])

  useEffect(() => {
    if (
      providerReady
      && liveData
      && liveData.provider === (market === "stock"
        ? getStockDataProvider(moneda.symbol)
        : provider)
    ) {
      fetchCounterRef.current++
      setDatos(liveData)
      setLoading(false)
    }
  }, [liveData, market, provider, providerReady])

  // Cyberpunk Loading State
  if (loading) {
    return (
      <div className="min-h-screen relative overflow-hidden flex flex-col items-center justify-center p-4 bg-[#070c14] font-mono">
        <div
          className="absolute inset-0 opacity-[0.03] pointer-events-none"
          style={{
            backgroundImage: `linear-gradient(#00f5c4 1px, transparent 1px), linear-gradient(90deg, #00f5c4 1px, transparent 1px)`,
            backgroundSize: "40px 40px",
          }}
        />
        <div
          className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[600px] h-[600px] rounded-full opacity-15 pointer-events-none"
          style={{ background: "radial-gradient(circle, rgba(0, 245, 196, 0.2) 0%, transparent 70%)" }}
        />
        <div className="relative z-10 flex flex-col items-center justify-center text-center gap-3.5 w-full max-w-xl mx-auto px-4">
          <div className="w-11 h-11 rounded-xl bg-[#00f5c4]/10 border border-[#00f5c4]/40 flex items-center justify-center text-[#00f5c4] animate-pulse shadow-[0_0_25px_rgba(0,245,196,0.35)]">
            <span className="w-3 h-3 rounded-full bg-[#00f5c4] animate-ping" />
          </div>
          <div className="text-white text-xs sm:text-sm font-bold tracking-[0.2em] sm:tracking-[0.25em] animate-pulse text-center w-full flex flex-wrap items-center justify-center gap-x-2.5 gap-y-1">
            <span>SYNAPSE</span>
            <span className="text-[#00f5c4]">•</span>
            <span className="text-[#00f5c4]">LOADING MARKET DATA...</span>
          </div>
        </div>
      </div>
    )
  }

  // Error State
  if (error) {
    return (
      <div className="min-h-screen relative overflow-hidden flex flex-col items-center justify-center p-4 bg-[#070c14] font-mono">
        <div className="text-[#ff3b69] text-base font-bold tracking-wider text-center mb-4">
          {error}
        </div>
        <button
          onClick={onCambiarMoneda}
          className="px-5 py-2 rounded-full text-xs font-bold uppercase tracking-wider text-[#00f5c4] bg-[#00f5c4]/10 border border-[#00f5c4]/40 hover:bg-[#00f5c4]/20 transition-all shadow-[0_0_15px_rgba(0,245,196,0.15)]"
        >
          ⟵ Volver al terminal
        </button>
      </div>
    )
  }

  // No Data State
  if (!datos) {
    return (
      <div className="min-h-screen relative overflow-hidden flex flex-col items-center justify-center p-4 bg-[#070c14] font-mono">
        <div className="text-slate-400 text-sm font-bold tracking-wider mb-4">
          NO DATA AVAILABLE
        </div>
        <button
          onClick={onCambiarMoneda}
          className="px-5 py-2 rounded-full text-xs font-bold uppercase tracking-wider text-[#00f5c4] bg-[#00f5c4]/10 border border-[#00f5c4]/40 hover:bg-[#00f5c4]/20 transition-all"
        >
          ⟵ Volver al terminal
        </button>
      </div>
    )
  }

  const recomendacion = getRecommendation(datos)

  const handleToggleSidebar = () => {
    // En mobile (< lg) abre el drawer; en desktop alterna colapso
    if (typeof window !== "undefined" && window.innerWidth < 1024) {
      setSidebarOpenMobile((prev) => !prev)
    } else {
      setSidebarCollapsed((prev) => !prev)
    }
  }

  return (
    <div className={`${isChatView ? "h-[100dvh] overflow-hidden" : "min-h-screen overflow-x-clip"} relative font-mono bg-[#070c14] text-slate-100 selection:bg-[#00f5c4]/20 selection:text-[#00f5c4] flex`}>
      {/* Precision Grid Background */}
      <div
        className="fixed inset-0 pointer-events-none opacity-[0.025]"
        style={{
          backgroundImage: `
            linear-gradient(rgba(0, 245, 196, 0.4) 1px, transparent 1px),
            linear-gradient(90deg, rgba(0, 245, 196, 0.4) 1px, transparent 1px)
          `,
          backgroundSize: "40px 40px",
        }}
      />

      {/* Deep Space Radial Glow */}
      <div
        className="fixed top-0 left-1/2 -translate-x-1/2 w-[1000px] h-[500px] rounded-full opacity-10 pointer-events-none"
        style={{
          background: "radial-gradient(ellipse at top, rgba(0, 245, 196, 0.25) 0%, transparent 70%)",
        }}
      />

      {/* Dashboard Sidebar */}
      <DashboardSidebar
        moneda={moneda}
        market={market}
        timeframe={timeframe}
        provider={resolvedProvider}
        socketConnected={socketConnected}
        socketReconnecting={socketReconnecting}
        onCambiarMoneda={onCambiarMoneda}
        isOpenMobile={sidebarOpenMobile}
        setIsOpenMobile={setSidebarOpenMobile}
        isCollapsed={sidebarCollapsed}
        setIsCollapsed={setSidebarCollapsed}
        datos={datos}
      />

      {/* Contenido principal: se desplaza suavemente al expandir/colapsar el sidebar */}
      <div className="flex-1 min-w-0 flex flex-col transition-[margin,padding,width] duration-300 ease-[cubic-bezier(0.4,0,0.2,1)]">
        {/* Unified Synapse Top Navigation Header */}
        <Header
          moneda={moneda}
          onCambiarMoneda={onCambiarMoneda}
          timeframe={timeframe}
          onTimeframeChange={handleTimeframeChange}
          market={market}
          provider={resolvedProvider}
          providerReady={providerReady}
          onProviderChange={handleProviderChange}
          providerPreferenceError={providerPreferenceError}
          onToggleSidebar={handleToggleSidebar}
          isSidebarCollapsed={sidebarCollapsed}
        />

        {isChatView ? (
          /* Vista /chat: el terminal Woody Agent (chat + sandbox) reemplaza al
             dashboard como vista completa, manteniendo sidebar y header. */
          <main className="flex-1 min-h-0 w-full relative z-10 flex flex-col">
            <AiChat
              symbol={moneda.symbol}
              datos={datos}
              interval={timeframe}
              market={market}
              provider={resolvedProvider}
              onAnalysisChange={setWoodyScanning}
              geoContext={geoContext}
            />
          </main>
        ) : (
        /* Main Dashboard Layout */
        <main
          className={`max-w-[1600px] mx-auto w-full px-3 sm:px-6 pb-8 relative z-10 transition-all duration-700 ${
            mounted ? "opacity-100 translate-y-0" : "opacity-0 translate-y-4"
          }`}
        >
          {/* Synthetic data warning banner */}
          {datos.synthetic && (
            <div className="mb-4 px-4 py-2.5 rounded-lg bg-amber-500/10 border border-amber-500/40 flex items-center gap-2 font-mono text-xs text-amber-400">
              <span className="text-base">⚠️</span>
              <span className="font-bold tracking-wider uppercase">DATOS SINTÉTICOS</span>
              <span className="text-amber-400/70">— Las APIs de mercado no respondieron. Los indicadores mostrados son aproximaciones, no datos reales.</span>
            </div>
          )}
          {/* Top Row: Current Price Card & Market Signal Card */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mb-4">
            <div>
              <PriceCard
                precio={datos.precio}
                decimales={datos.decimales}
                symbol={moneda.symbol}
                market={market}
                history={datos.history}
                volumen={datos.volumen}
                time={time}
              />
            </div>
            <RecommendationCard
              recomendacion={recomendacion}
              buySignals={datos.buySignals}
              sellSignals={datos.sellSignals}
              neutralSignals={datos.neutralSignals}
            />
          </div>

          {/* Candlestick & Technical Indicators Grid */}
          <div id="indicators-section" className="scroll-mt-20">
            <IndicatorGrid
              key={`${datos.symbol}-${datos.provider}-${datos.timeframe}`}
              datos={datos}
            />
          </div>
        </main>
        )}
      </div>

      {/* Woody scanning animation (solo vista dashboard; en /chat el propio
          terminal muestra su telemetría de agentes en vivo) */}
      {!isChatView && woodyScanning && (
        <div className="fixed inset-0 z-40 pointer-events-none flex items-center justify-center bg-[#070c14]/40 backdrop-blur-[2px]">
          <div className="flex flex-col items-center gap-2 p-4 rounded-xl bg-[#0c1420]/90 border border-[#00f5c4]/30 shadow-[0_0_30px_rgba(0,245,196,0.2)]">
            <div className="flex items-center gap-2">
              <span className="w-2 h-2 bg-[#00f5c4] inline-block animate-ping rounded-full" />
              <span className="text-xs font-mono font-bold text-[#00f5c4] tracking-[0.25em]">
                WOODY AGENT SCANNING
              </span>
              <span className="w-2 h-2 bg-cyan-400 inline-block animate-ping rounded-full" />
            </div>
            <div className="text-[10px] font-mono text-slate-400 tracking-[0.2em]">
              ANALYZING LIVE MARKET SIGNALS...
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
