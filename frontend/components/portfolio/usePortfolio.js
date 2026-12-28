"use client"

/**
 * Hook de datos del Portafolio (capa de ejecución Kraken).
 *
 * Carga inicial + polling ligero mientras el modal está abierto (mismo patrón
 * que useSetups). Cada recurso se carga de forma independiente y tolerante:
 * si Kraken no está configurado o un endpoint falla, solo esa pestaña muestra
 * el error; el resto del portafolio sigue funcionando.
 */

import { useState, useEffect, useCallback, useRef } from "react"
import { toast } from "sonner"
import * as portfolioApi from "@/services/api/portfolioApi"
import { connectAccountEvents } from "@/services/realtime/tradingSocketClient"

const REFRESH_MS = 10000
// Debounce de recarga tras un evento WebSocket (agrupa ráfagas de fills/updates).
const LIVE_RELOAD_DEBOUNCE_MS = 800

const EMPTY_STATE = {
  balances: null,
  summary: null,
  positions: [],
  openOrders: [],
  closedOrders: [],
  trades: [],
  ledger: [],
  executions: [],
  bots: [],
}

export function usePortfolio({ enabled = true } = {}) {
  const [data, setData] = useState(EMPTY_STATE)
  const [errors, setErrors] = useState({})
  const [loading, setLoading] = useState(false)
  const [activeTab, setActiveTab] = useState("balances")
  const [configured, setConfigured] = useState(true)
  const [executionEnabled, setExecutionEnabled] = useState(false)
  const [liveConnected, setLiveConnected] = useState(false)
  const mountedRef = useRef(true)
  const liveReloadTimerRef = useRef(null)

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])

  const setTabError = useCallback((tab, message) => {
    setErrors((prev) => {
      if (message) return { ...prev, [tab]: message }
      const next = { ...prev }
      delete next[tab]
      return next
    })
  }, [])

  const loadAll = useCallback(async (quiet = true) => {
    if (!quiet) setLoading(true)
    const results = await Promise.allSettled([
      portfolioApi.fetchBalances(),
      portfolioApi.fetchSummary(),
      portfolioApi.fetchPositions(),
      portfolioApi.fetchOpenOrders(),
      portfolioApi.fetchClosedOrders(),
      portfolioApi.fetchTrades(),
      portfolioApi.fetchLedger(),
      portfolioApi.fetchExecutions(),
      portfolioApi.fetchBots(),
    ])

    if (!mountedRef.current) return

    const [
      balancesRes, summaryRes, positionsRes, openOrdersRes, closedOrdersRes,
      tradesRes, ledgerRes, executionsRes, botsRes,
    ] = results

    const next = { ...EMPTY_STATE }

    if (balancesRes.status === "fulfilled") {
      next.balances = balancesRes.value?.balances || null
      if (typeof balancesRes.value?.configured === "boolean") setConfigured(balancesRes.value.configured)
      if (typeof balancesRes.value?.execution_enabled === "boolean") setExecutionEnabled(balancesRes.value.execution_enabled)
      setTabError("balances", null)
    } else {
      setTabError("balances", balancesRes.reason?.message || "Error cargando saldos")
    }

    if (summaryRes.status === "fulfilled") {
      next.summary = summaryRes.value?.summary || null
      next.executions = summaryRes.value?.executions || []
      if (typeof summaryRes.value?.open_orders_count === "number") {
        // count informativo; el detalle viene de orders/open
      }
      setTabError("summary", null)
    } else {
      setTabError("summary", summaryRes.reason?.message || "Error cargando cartera")
    }

    if (positionsRes.status === "fulfilled") {
      next.positions = positionsRes.value?.positions || []
      setTabError("positions", null)
    } else {
      setTabError("positions", positionsRes.reason?.message || "Error cargando posiciones")
    }

    if (openOrdersRes.status === "fulfilled") {
      next.openOrders = openOrdersRes.value?.orders || []
      setTabError("openOrders", null)
    } else {
      setTabError("openOrders", openOrdersRes.reason?.message || "Error cargando órdenes abiertas")
    }

    if (closedOrdersRes.status === "fulfilled") {
      next.closedOrders = closedOrdersRes.value?.orders || []
      setTabError("closedOrders", null)
    } else {
      setTabError("closedOrders", closedOrdersRes.reason?.message || "Error cargando órdenes cerradas")
    }

    if (tradesRes.status === "fulfilled") {
      next.trades = tradesRes.value?.trades || []
      setTabError("trades", null)
    } else {
      setTabError("trades", tradesRes.reason?.message || "Error cargando operaciones")
    }

    if (ledgerRes.status === "fulfilled") {
      next.ledger = ledgerRes.value?.ledger || []
      setTabError("ledger", null)
    } else {
      setTabError("ledger", ledgerRes.reason?.message || "Error cargando ledger")
    }

    if (executionsRes.status === "fulfilled") {
      next.executions = executionsRes.value?.executions || next.executions
      setTabError("executions", null)
    } else {
      setTabError("executions", executionsRes.reason?.message || "Error cargando ejecuciones")
    }

    if (botsRes.status === "fulfilled") {
      next.bots = botsRes.value?.bots || []
      setTabError("bots", null)
    } else {
      setTabError("bots", botsRes.reason?.message || "Error cargando bots")
    }

    setData(next)
    if (!quiet) setLoading(false)
  }, [setTabError])

  // Carga inicial + polling mientras el modal está abierto
  useEffect(() => {
    if (!enabled) return
    loadAll(false)
    const interval = setInterval(() => {
      if (document.hidden) return
      loadAll(true)
    }, REFRESH_MS)
    return () => clearInterval(interval)
  }, [enabled, loadAll])

  // Recarga agrupada (debounce) tras eventos WebSocket de tiempo real.
  const scheduleReload = useCallback(() => {
    if (liveReloadTimerRef.current) clearTimeout(liveReloadTimerRef.current)
    liveReloadTimerRef.current = setTimeout(() => {
      liveReloadTimerRef.current = null
      if (mountedRef.current) loadAll(true)
    }, LIVE_RELOAD_DEBOUNCE_MS)
  }, [loadAll])

  // Suscripción GLOBAL a eventos de la capa de ejecución Kraken (tiempo real).
  // El bridge del backend retransmite openOrders/ownTrades/saldos vía Socket.IO;
  // al recibir cualquiera, refrescamos el portafolio sin esperar al polling.
  useEffect(() => {
    if (!enabled) return
    const cleanup = connectAccountEvents({
      onStatusChange: setLiveConnected,
      onOrderUpdate: scheduleReload,
      onFill: scheduleReload,
      onBalancesUpdate: scheduleReload,
    })
    return () => {
      cleanup()
      if (liveReloadTimerRef.current) {
        clearTimeout(liveReloadTimerRef.current)
        liveReloadTimerRef.current = null
      }
    }
  }, [enabled, scheduleReload])

  const cancelOrder = useCallback(async (txid) => {
    try {
      await portfolioApi.cancelOrder(txid)
      toast.success("Orden cancelada en Kraken", { description: txid })
      await loadAll(true)
      return true
    } catch (err) {
      toast.error("Error cancelando orden", { description: err.message })
      return false
    }
  }, [loadAll])

  const editOrder = useCallback(async (txid, payload) => {
    try {
      await portfolioApi.editOrder(txid, payload)
      toast.success("Orden modificada en Kraken", { description: txid })
      await loadAll(true)
      return true
    } catch (err) {
      toast.error("Error modificando orden", { description: err.message })
      return false
    }
  }, [loadAll])

  const updateBotStatus = useCallback(async (botId, status) => {
    try {
      await portfolioApi.updateBot(botId, status)
      toast.success(`Bot ${status.toLowerCase()}`)
      await loadAll(true)
      return true
    } catch (err) {
      toast.error("Error actualizando bot", { description: err.message })
      return false
    }
  }, [loadAll])

  return {
    ...data,
    errors,
    loading,
    activeTab,
    setActiveTab,
    configured,
    executionEnabled,
    liveConnected,
    refresh: () => loadAll(false),
    cancelOrder,
    editOrder,
    updateBotStatus,
  }
}
