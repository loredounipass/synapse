/**
 * Servicio de síntesis de voz (TTS). POST /api/tts.
 *
 * Devuelve el Blob de audio listo para reproducir, o `null` si el endpoint
 * responde con error (hoy /api/tts no está implementado en el backend, por lo
 * que el flujo termina en el aviso y no reproduce, igual que antes). Los
 * fallos de red se dejan lanzar para que el hook los capture.
 */
import { rawRequest } from "./httpClient"
import { ENDPOINTS } from "./endpoints"

const TTS_TIMEOUT_MS = 15000
const RETRYABLE_TTS_STATUS = new Set([502, 503, 504])

export async function fetchTtsAudioBlob(text, { timeoutMs = TTS_TIMEOUT_MS, retries = 1 } = {}) {
  for (let attempt = 0; attempt <= retries; attempt++) {
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), timeoutMs)
    try {
      const resp = await rawRequest(ENDPOINTS.tts(), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: controller.signal,
        body: JSON.stringify({ text }),
      })
      if (!resp.ok) {
        if (RETRYABLE_TTS_STATUS.has(resp.status) && attempt < retries) {
          await new Promise((r) => setTimeout(r, 400 * (attempt + 1)))
          continue
        }
        console.warn("[VoiceTTS] TTS API error:", resp.status)
        return null
      }
      return await resp.blob()
    } catch (err) {
      if (attempt < retries) {
        await new Promise((r) => setTimeout(r, 400 * (attempt + 1)))
        continue
      }
      throw err
    } finally {
      clearTimeout(timer)
    }
  }
  return null
}
