/**
 * Cliente de tiempo real (capa de transporte socket.io).
 *
 * Aísla la creación de la conexión y el protocolo de salas (`join`/`leave` y
 * los nombres de eventos) del hook React. El hook solo mantiene estado y
 * reacciona a los callbacks; aquí vive TODO lo relativo al transporte.
 *
 * Room: `${market}:${provider}:${symbol}:${interval}`.
 * Devuelve la función de limpieza para cerrarla conexión.
 */
import { io } from "socket.io-client"
import { SOCKET_URL } from "../api/httpClient"

export function connectTradingRoom({
  symbol,
  interval,
  market,
  provider,
  onConnected,
  onReconnecting,
  onDataUpdate,
  onConnectError,
  onDisconnected,
}) {
  const socket = io(SOCKET_URL, {
    reconnection: true,
    reconnectionAttempts: Infinity,
    reconnectionDelay: 1000,
    reconnectionDelayMax: 15000,
    randomizationFactor: 0.5,
    timeout: 15000,
  })

  const room = `${market}:${provider}:${symbol}:${interval}`
  let hasConnectedOnce = false
  let disconnectedAt = null

  socket.on("connect", () => {
    const reconnected = hasConnectedOnce
    const outageMs = reconnected && disconnectedAt ? Date.now() - disconnectedAt : 0
    hasConnectedOnce = true
    disconnectedAt = null
    console.log(`[Socket] Connected${reconnected ? " (reconnected)" : ""}. Joining room: ${room}`)
    onConnected?.({ reconnected, outageMs })
    socket.emit("join", { room })
  })

  if (socket.io && typeof socket.io.on === "function") {
    socket.io.on("reconnect_attempt", (attempt) => {
      onReconnecting?.(attempt)
    })
  }

  socket.on("connect_error", (err) => {
    console.error("[Socket] Connection Error:", err?.message || err)
    if (disconnectedAt === null && hasConnectedOnce) {
      disconnectedAt = Date.now()
    }
    onConnectError?.("Fallo de conexión en tiempo real")
  })

  socket.on("trading_data_update", (data) => {
    console.log(`[Socket] Data update for ${data.symbol}`)
    onDataUpdate?.(data)
  })

  socket.on("disconnect", (reason) => {
    console.log("[Socket] Disconnected:", reason)
    if (disconnectedAt === null) {
      disconnectedAt = Date.now()
    }
    onDisconnected?.(reason)
  })

  return () => {
    console.log(`[Socket] Cleaning up connection for ${room}`)
    socket.emit("leave", { room })
    socket.disconnect()
  }
}
