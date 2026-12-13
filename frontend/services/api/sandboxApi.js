/**
 * Servicio del entorno Quant Sandbox IDE (ejecución Python ilimitada, streaming y archivos DB).
 *
 * Usa httpClient / rawRequest (API_BASE_URL + interceptor JWT + auto-refresh)
 * en lugar de fetch relativo al origen de Next.js.
 */
import { httpRequest, rawRequest } from "./httpClient"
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
 * Ejecuta un script/proyecto Python en el sandbox del backend (modo JSON directo).
 */
export async function runSandboxCode(payload) {
  try {
    return await httpRequest(ENDPOINTS.sandboxRun(), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: payload,
      timeout: 3600000,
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

/**
 * Ejecuta un script/workspace Python transmitiendo stdout/stderr en tiempo real vía SSE.
 */
export async function runSandboxCodeStream(payload, { onStart, onOutput, onResult, signal } = {}) {
  const res = await rawRequest(ENDPOINTS.sandboxRunStream(), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  })

  if (!res.ok) {
    const errJson = await res.json().catch(() => ({}))
    throw new Error(errJson?.error || `Error ${res.status} al ejecutar Sandbox`)
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder("utf-8")
  let buffer = ""
  let finalResult = null

  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const events = buffer.split("\n\n")
    buffer = events.pop() || ""

    for (const evt of events) {
      for (const line of evt.split("\n")) {
        const trimmed = line.trim()
        if (!trimmed.startsWith("data: ")) continue
        const raw = trimmed.slice(6).trim()
        if (!raw || raw === "[DONE]") continue
        let parsed
        try {
          parsed = JSON.parse(raw)
        } catch {
          continue
        }
        if (parsed.type === "start") {
          onStart?.(parsed)
        } else if (parsed.type === "output") {
          onOutput?.(parsed.stream || "stdout", parsed.chunk || "")
        } else if (parsed.type === "result") {
          finalResult = parsed.result
          onResult?.(parsed.result)
        } else if (parsed.type === "error") {
          throw new Error(parsed.error || "Error en ejecución del Sandbox")
        }
      }
    }
  }

  return finalResult
}

/**
 * Detiene manualmente una ejecución activa por run_id.
 */
export async function stopSandboxRun(runId) {
  return httpRequest(ENDPOINTS.sandboxStop(), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: { run_id: runId },
    retries: 0,
  })
}

/**
 * Carga el workspace IDE persistido y todos los archivos del usuario desde PostgreSQL.
 */
export async function fetchSandboxWorkspace() {
  return httpRequest(ENDPOINTS.sandboxWorkspace(), {
    method: "GET",
    retries: 1,
  })
}

/**
 * Persiste metadatos del workspace (pestaña activa, archivo abierto, tabs, is_open).
 */
export async function patchSandboxWorkspace(payload) {
  return httpRequest(ENDPOINTS.sandboxWorkspace(), {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: payload,
    retries: 0,
  })
}

/**
 * Crea o actualiza un archivo en PostgreSQL.
 */
export async function saveSandboxFile(payload) {
  return httpRequest(ENDPOINTS.sandboxFiles(), {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: payload,
    retries: 0,
  })
}

/**
 * Renombra o mueve un archivo en PostgreSQL.
 */
export async function renameSandboxFile(oldPath, newPath) {
  return httpRequest(ENDPOINTS.sandboxFilesRename(), {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: { old_path: oldPath, new_path: newPath },
    retries: 0,
  })
}

/**
 * Elimina un archivo del workspace en PostgreSQL.
 */
export async function deleteSandboxFile(path) {
  return httpRequest(ENDPOINTS.sandboxFiles(), {
    method: "DELETE",
    headers: { "Content-Type": "application/json" },
    body: { path },
    retries: 0,
  })
}
