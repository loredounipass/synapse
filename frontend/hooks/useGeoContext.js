"use client"

import { useState, useEffect, useCallback, useRef } from "react"

/**
 * Hook para capturar y mantener el contexto temporal y geográfico del usuario en tiempo real.
 * 
 * - Zona horaria, hora local y offset UTC se obtienen inmediatamente vía `Intl` y `Date` (sin permisos).
 * - Solicita permisos al navegador para geolocalización fina (lat/lon).
 * - Realiza reverse-geocoding ligero no bloqueante para ciudad/país.
 * - Degrada elegantemente si el usuario deniega la ubicación o no hay conexión.
 */
export function useGeoContext() {
  const [geoContext, setGeoContext] = useState(() => getInitialContext())
  const hasRequestedGeoRef = useRef(false)

  // Obtiene datos de zona horaria y hora local del navegador (siempre disponibles)
  function getInitialContext() {
    const now = new Date()
    let timezone = "UTC"
    let timezoneAbbr = ""
    try {
      timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC"
      const parts = Intl.DateTimeFormat("en-US", { timeZoneName: "short" }).formatToParts(now)
      const tzPart = parts.find((p) => p.type === "timeZoneName")
      timezoneAbbr = tzPart ? tzPart.value : ""
    } catch {
      // fallback
    }

    const offsetMinutes = -now.getTimezoneOffset()
    const offsetHours = offsetMinutes / 60
    const sign = offsetHours >= 0 ? "+" : "-"
    const absH = Math.floor(Math.abs(offsetHours)).toString().padStart(2, "0")
    const absM = Math.floor(Math.abs(offsetMinutes % 60)).toString().padStart(2, "0")
    const utcOffsetStr = `UTC${sign}${absH}:${absM}`

    return {
      timestamp_utc: now.toISOString(),
      timestamp_local: formatLocalIso(now, offsetMinutes),
      formatted_local: now.toLocaleString("es-ES", {
        year: "numeric",
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: false,
      }),
      timezone,
      timezone_abbr: timezoneAbbr,
      utc_offset_hours: offsetHours,
      utc_offset_str: utcOffsetStr,
      coordinates: null,
      location: null,
      location_summary: timezone.replace("_", " "),
      permission: "prompt",
    }
  }

  // Actualiza reloj cada 30 segundos
  useEffect(() => {
    const timer = setInterval(() => {
      setGeoContext((prev) => {
        const now = new Date()
        const offsetMinutes = -now.getTimezoneOffset()
        return {
          ...prev,
          timestamp_utc: now.toISOString(),
          timestamp_local: formatLocalIso(now, offsetMinutes),
          formatted_local: now.toLocaleString("es-ES", {
            year: "numeric",
            month: "short",
            day: "numeric",
            hour: "2-digit",
            minute: "2-digit",
            second: "2-digit",
            hour12: false,
          }),
        }
      })
    }, 30000)

    return () => clearInterval(timer)
  }, [])

  // Solicitar geolocalización al navegador al montar
  const requestLocation = useCallback(() => {
    if (typeof window === "undefined" || !navigator.geolocation) {
      setGeoContext((prev) => ({ ...prev, permission: "unsupported" }))
      return
    }

    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        const coords = {
          lat: Number(pos.coords.latitude.toFixed(4)),
          lon: Number(pos.coords.longitude.toFixed(4)),
        }

        let locInfo = null
        let locSummary = geoContext.timezone.replace("_", " ")

        // Intento no bloqueante de reverse geocoding
        try {
          const res = await fetch(
            `https://nominatim.openstreetmap.org/reverse?lat=${coords.lat}&lon=${coords.lon}&format=json&zoom=10`,
            { headers: { Accept: "application/json" }, signal: AbortSignal.timeout(4000) }
          )
          if (res.ok) {
            const data = await res.json()
            const address = data.address || {}
            const city = address.city || address.town || address.municipality || address.village || ""
            const state = address.state || ""
            const country = address.country || ""
            const countryCode = (address.country_code || "").toUpperCase()

            locInfo = {
              city,
              state,
              country,
              country_code: countryCode,
            }

            const parts = [city, countryCode || country].filter(Boolean)
            if (parts.length) {
              locSummary = parts.join(", ")
            }
          }
        } catch {
          // Ignorado en caso de offline, CORS o timeout
        }

        setGeoContext((prev) => ({
          ...prev,
          coordinates: coords,
          location: locInfo,
          location_summary: locSummary,
          permission: "granted",
        }))
      },
      (err) => {
        setGeoContext((prev) => ({
          ...prev,
          permission: err.code === 1 ? "denied" : "unavailable",
        }))
      },
      {
        enableHighAccuracy: false,
        timeout: 8000,
        maximumAge: 600000, // 10 minutos de cache
      }
    )
  }, [geoContext.timezone])

  useEffect(() => {
    if (!hasRequestedGeoRef.current) {
      hasRequestedGeoRef.current = true
      requestLocation()
    }
  }, [requestLocation])

  return geoContext
}

function formatLocalIso(date, offsetMinutes) {
  const pad = (n) => String(Math.floor(Math.abs(n))).padStart(2, "0")
  const sign = offsetMinutes >= 0 ? "+" : "-"
  const offH = pad(offsetMinutes / 60)
  const offM = pad(offsetMinutes % 60)

  const y = date.getFullYear()
  const m = pad(date.getMonth() + 1)
  const d = pad(date.getDate())
  const h = pad(date.getHours())
  const mi = pad(date.getMinutes())
  const s = pad(date.getSeconds())

  return `${y}-${m}-${d}T${h}:${mi}:${s}${sign}${offH}:${offM}`
}

export default useGeoContext
