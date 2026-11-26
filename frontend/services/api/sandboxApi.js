/**
 * Servicio del entorno Quant Sandbox (ejecución Python y plantillas).
 *
 * Usa httpClient (API_BASE_URL + interceptor JWT + auto-refresh) en lugar de
 * fetch relativo al origen de Next.js, evitando respuestas HTML (<!DOCTYPE...).
 */
import { httpRequest } from "./httpClient"
import { ENDPOINTS } from "./endpoints"

/**
 * Obtiene el catálogo de plantillas cuantitativas del backend.
 */
export async function fetchSandboxTemplates() {
  return httpRequest(ENDPOINTS.sandboxTemplates(), {
    method: "GET",
    retries: 1,
  })
}

/**
 * Obtiene el catálogo dinámico de librerías científicas y de backtesting del Sandbox.
 */
export async function fetchSandboxLibraries() {
  return httpRequest(ENDPOINTS.sandboxLibraries(), {
    method: "GET",
    retries: 1,
  })
}

/**
 * Ejecuta un script Python en el sandbox del backend con contexto del activo.
 * Si el script falla en Python (SyntaxError / RuntimeError), el servidor
 * responde 200 con `success: false` y `error`/`stderr`: devolvemos ese objeto
 * intacto para mostrarlo en la Terminal del Sandbox en vez de reintentar.
 */
export async function runSandboxCode(payload) {
  try {
    return await httpRequest(ENDPOINTS.sandboxRun(), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: payload,
      timeout: 35000,
      retries: 0,
    })
  } catch (err) {
    if (
      err?.body &&
      typeof err.body === "object" &&
      typeof err.body.success === "boolean"
    ) {
      return err.body
    }
    throw err
  }
}
