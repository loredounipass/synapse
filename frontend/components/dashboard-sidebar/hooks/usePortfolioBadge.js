"use client"

/**
 * Hook ligero para el badge del Portafolio en el sidebar.
 *
 * A diferencia de `usePortfolio` (que carga 9 recursos y vive dentro del modal),
 * este sólo consulta el resumen de la cuenta (1 endpoint: TradeBalance) con
 * polling ligero (60s, se pausa si la pestaña está oculta) + refresco al recibir
 * eventos de saldos por WebSocket. Muestra el equity REAL de la cuenta Kraken
 * en lugar de un número hardcodeado.
 *
 * Tolerante: si Kraken no está configurado o el endpoint falla, `equity` queda
 * en null (el badge muestra "—") y `configured` en false.
 */

import { useState, useEffect, useCallback, useRef } from "react"
import * as portfolioApi from "@/services/api/portfolioApi"
import { connectAccountEvents } from "@/services/realtime/tradingSocketClient"

const BADGE_REFRESH_MS = 60000
const LIVE_RELOAD_DEBOUNCE_MS = 1000

export function usePortfolioBadge({ enabled = true } = {}) {
  const [equity, setEquity] = useState(null)
  const [configured, setConfigured] = useState(false)
  const mountedRef = useRef(true)
  const liveTimerRef = useRef(null)

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      if (liveTimerRef.current) clearTimeout(liveTimerRef.current)
    }
  }, [])

  const load = useCallback(async () => {
    try {
      const res = await portfolioApi.fetchSummary()
      if (!mountedRef.current) return
      setConfigured(Boolean(res?.configured))
      const summary = res?.summary || {}
      const value = summary.equity ?? summary.net_trade_balance ?? summary.trade_balance
      const num = Number(value)
      setEquity(value != null && Number.isFinite(num) ? num : null)
    } catch (err) {
      if (mountedRef.current) setConfigured(false)
    }
  }, [])

  // Carga inicial + polling ligero mientras la pestaña es visible.
  useEffect(() => {
    if (!enabled) return
    load()
    const interval = setInterval(() => {
      if (!document.hidden) load()
    }, BADGE_REFRESH_MS)
    return () => clearInterval(interval)
  }, [enabled, load])

  // Refresco agrupado (debounce) tras eventos de saldos de Kraken (tiempo real).
  useEffect(() => {
    if (!enabled) return
    const cleanup = connectAccountEvents({
      onBalancesUpdate: () => {
        if (liveTimerRef.current) clearTimeout(liveTimerRef.current)
        liveTimerRef.current = setTimeout(() => {
          liveTimerRef.current = null
          if (mountedRef.current) load()
        }, LIVE_RELOAD_DEBOUNCE_MS)
      },
    })
    return () => {
      cleanup()
      if (liveTimerRef.current) {
        clearTimeout(liveTimerRef.current)
        liveTimerRef.current = null
      }
    }
  }, [enabled, load])

  return { equity, configured }
}