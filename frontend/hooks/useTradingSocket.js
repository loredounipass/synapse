import { useEffect, useState } from "react"
import { connectTradingRoom } from "@/services/realtime/tradingSocketClient"
import { getStockDataProvider } from "@/services/api/tradingApi"

/**
 * Custom hook (capa de lógica) que expone los datos de trading en tiempo real.
 * El transporte socket.io vive en services/realtime/tradingSocketClient; acá
 * solo se mantiene el estado React y se reacciona a los callbacks.
 *
 * @param {string} symbol   - Par de trading (p.ej. 'BTC').
 * @param {string} interval - Timeframe (p.ej. '15m').
 * @param {string} market   - Tipo de mercado ('crypto' | 'stock').
 * @param {string} provider - Proveedor crypto ('coinbase' | 'binance'); las
 *   acciones usan Alpaca, salvo índices/forex/futuros que usan Yahoo. Si llega vacio la conexion no se abre: esperar
 *   a que el proveedor este resuelto evita un join/leave inutil (en modo Redis
 *   cada join registra un lease y el feeder empieza a calcular esa sala).
 * @returns {{ liveData: Object|null, isConnected: boolean, error: string|null }}
 */
export default function useTradingSocket(
  symbol,
  interval,
  market = "crypto",
  provider = "coinbase",
) {
  const [liveData, setLiveData] = useState(null)
  const [isConnected, setIsConnected] = useState(false)
  const [isReconnecting, setIsReconnecting] = useState(false)
  const [lastOutageMs, setLastOutageMs] = useState(0)
  const [error, setError] = useState(null)

  useEffect(() => {
    const resolvedProvider =
      market === "stock"
        ? getStockDataProvider(symbol)
        : market === "crypto_perp"
        ? "kraken"
        : provider
    if (!symbol || !interval || !resolvedProvider) return
    setLiveData(null)
    setIsConnected(false)
    setIsReconnecting(false)
    setLastOutageMs(0)

    return connectTradingRoom({
      symbol,
      interval,
      market,
      provider: resolvedProvider,
      onConnected: (meta = {}) => {
        setIsConnected(true)
        setIsReconnecting(false)
        setError(null)
        if (meta.reconnected && meta.outageMs > 0) {
          setLastOutageMs(meta.outageMs)
        }
      },
      onReconnecting: () => {
        setIsConnected(false)
        setIsReconnecting(true)
      },
      onConnectError: (msg) => {
        setError(msg)
        setIsConnected(false)
        setIsReconnecting(true)
      },
      onDataUpdate: (data) => setLiveData(data),
      onDisconnected: (reason) => {
        setIsConnected(false)
        if (reason !== "io client disconnect") {
          setIsReconnecting(true)
        }
      },
    })
  }, [symbol, interval, market, provider])

  return { liveData, isConnected, isReconnecting, lastOutageMs, error }
}
