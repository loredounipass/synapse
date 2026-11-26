/**
 * Cliente API para los parámetros de Trading Setup configurables por usuario.
 * Usa httpRequest (API_BASE_URL + JWT) para evitar rutas relativas de Next.js.
 */

import { ENDPOINTS } from "./endpoints"
import { httpRequest } from "./httpClient"

const JSON_HEADERS = {
  "Content-Type": "application/json",
}

export async function fetchSetupParameters() {
  return httpRequest(ENDPOINTS.setupParameters(), { method: "GET" })
}

export async function saveSetupParameters(payload) {
  return httpRequest(ENDPOINTS.setupParameters(), {
    method: "PATCH",
    headers: JSON_HEADERS,
    body: payload,
  })
}

export async function resetSetupParameters() {
  return httpRequest(ENDPOINTS.setupParametersReset(), {
    method: "POST",
    headers: JSON_HEADERS,
    body: {},
  })
}
