/**
 * Servicio API del Portafolio (capa de ejecución Kraken).
 * Consume endpoints protegidos bajo /api/portfolio a través del httpClient
 * con JWT automático. Ninguna llamada toca Kraken directamente: todo pasa
 * por el backend (credenciales solo en servidor).
 */

import { httpRequest } from "./httpClient"
import { ENDPOINTS } from "./endpoints"

export async function fetchBalances() {
  return httpRequest(ENDPOINTS.portfolioBalances(), { method: "GET" })
}

export async function fetchSummary() {
  return httpRequest(ENDPOINTS.portfolioSummary(), { method: "GET" })
}

export async function fetchPositions() {
  return httpRequest(ENDPOINTS.portfolioPositions(), { method: "GET", timeout: 30000 })
}

export async function fetchOpenOrders() {
  return httpRequest(ENDPOINTS.portfolioOpenOrders(), { method: "GET" })
}

export async function fetchClosedOrders() {
  return httpRequest(ENDPOINTS.portfolioClosedOrders(), { method: "GET" })
}

export async function editOrder(txid, payload) {
  return httpRequest(ENDPOINTS.portfolioOrder(txid), {
    method: "PATCH",
    body: JSON.stringify(payload),
  })
}

export async function cancelOrder(txid) {
  return httpRequest(ENDPOINTS.portfolioOrder(txid), { method: "DELETE" })
}

export async function fetchTrades() {
  return httpRequest(ENDPOINTS.portfolioTrades(), { method: "GET" })
}

export async function fetchLedger(asset) {
  const query = asset ? `?asset=${encodeURIComponent(asset)}` : ""
  return httpRequest(`${ENDPOINTS.portfolioLedger()}${query}`, { method: "GET" })
}

export async function fetchExecutions(status) {
  return httpRequest(ENDPOINTS.portfolioExecutions(status), { method: "GET" })
}

export async function fetchBots() {
  return httpRequest(ENDPOINTS.portfolioBots(), { method: "GET" })
}

export async function updateBot(botId, status) {
  return httpRequest(ENDPOINTS.portfolioBot(botId), {
    method: "PATCH",
    body: JSON.stringify({ status }),
  })
}
