"use client"

import { useState, useEffect, useCallback, useMemo } from "react"
import {
  fetchSetupParameters,
  saveSetupParameters,
  resetSetupParameters,
} from "@/services/api/setupParametersApi"

// Fallback de compatibilidad: la fuente de verdad del botón "Solo esenciales"
// es el flag `essential` que el catálogo SSOT del backend inyecta en cada item
// (parameters_catalog.ESSENTIAL_INDICATOR_IDS). Esta lista solo se usa si el
// backend aún no manda el flag.
const ESSENTIAL_IDS = new Set([
  "rsi",
  "macd",
  "adx",
  "moving_averages",
  "order_flow",
  "order_blocks",
  "liquidity_swings",
  "vpvr",
])

const isEssentialItem = (item) =>
  item && typeof item.essential === "boolean"
    ? item.essential
    : ESSENTIAL_IDS.has(item?.id)

/**
 * Hook de gestión de parámetros cuantitativos de setup por usuario.
 * Mantiene el estado sincronizado con PostgreSQL (/api/setups/parameters)
 * y expone mutadores limpios para toggles, sliders y valores numéricos.
 */
export function useSetupParameters({ enabled = true } = {}) {
  const [serverProfile, setServerProfile] = useState(null)
  const [presetName, setPresetName] = useState("Estándar Institucional")
  const [globalRules, setGlobalRules] = useState({})
  const [indicatorsConfig, setIndicatorsConfig] = useState({})
  const [catalog, setCatalog] = useState({
    global_rules_schema: [],
    indicators_catalog: [],
    total_indicators: 19,
  })
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState(null)
  const [isDirty, setIsDirty] = useState(false)

  const applyProfile = useCallback((profile) => {
    if (!profile || typeof profile !== "object") return
    setServerProfile(profile)
    setPresetName(profile.preset_name || "Estándar Institucional")
    setGlobalRules(profile.global_rules || {})
    setIndicatorsConfig(profile.indicators_config || {})
    if (profile.catalog) {
      setCatalog(profile.catalog)
    }
    setIsDirty(false)
  }, [])

  const loadParameters = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const data = await fetchSetupParameters()
      applyProfile(data)
      return data
    } catch (err) {
      setError(err?.message || "No se pudieron cargar los parámetros de setup.")
      return null
    } finally {
      setLoading(false)
    }
  }, [applyProfile])

  useEffect(() => {
    if (!enabled) return
    if (serverProfile) return
    loadParameters()
  }, [enabled, serverProfile, loadParameters])

  const updatePresetName = useCallback((value) => {
    setPresetName(value)
    setIsDirty(true)
  }, [])

  const updateGlobalRule = useCallback((key, value) => {
    setGlobalRules((prev) => ({ ...prev, [key]: value }))
    setIsDirty(true)
  }, [])

  const toggleIndicator = useCallback((indicatorId, nextEnabled) => {
    setIndicatorsConfig((prev) => ({
      ...prev,
      [indicatorId]: {
        ...(prev[indicatorId] || {}),
        enabled: Boolean(nextEnabled),
      },
    }))
    setIsDirty(true)
  }, [])

  const updateIndicatorField = useCallback((indicatorId, fieldKey, value) => {
    setIndicatorsConfig((prev) => ({
      ...prev,
      [indicatorId]: {
        ...(prev[indicatorId] || {}),
        [fieldKey]: value,
      },
    }))
    setIsDirty(true)
  }, [])

  const applyBulkToggle = useCallback(
    (mode) => {
      setIndicatorsConfig((prev) => {
        const next = { ...prev }
        const list = catalog?.indicators_catalog || []
        for (const item of list) {
          const cur = next[item.id] || {}
          let nextEnabled = cur.enabled
          if (mode === "all") nextEnabled = true
          else if (mode === "none") nextEnabled = false
          else if (mode === "essentials") nextEnabled = isEssentialItem(item)
          next[item.id] = { ...cur, enabled: Boolean(nextEnabled) }
        }
        return next
      })
      setIsDirty(true)
    },
    [catalog]
  )

  const saveParameters = useCallback(async () => {
    setSaving(true)
    setError(null)
    try {
      const saved = await saveSetupParameters({
        preset_name: presetName,
        global_rules: globalRules,
        indicators_config: indicatorsConfig,
      })
      applyProfile(saved)
      return { ok: true, profile: saved }
    } catch (err) {
      const msg = err?.message || "Error al guardar parámetros de setup."
      setError(msg)
      return { ok: false, error: msg }
    } finally {
      setSaving(false)
    }
  }, [presetName, globalRules, indicatorsConfig, applyProfile])

  const resetParameters = useCallback(async () => {
    setSaving(true)
    setError(null)
    try {
      const reset = await resetSetupParameters()
      applyProfile(reset)
      return { ok: true, profile: reset }
    } catch (err) {
      const msg = err?.message || "No se pudieron restaurar los valores por defecto."
      setError(msg)
      return { ok: false, error: msg }
    } finally {
      setSaving(false)
    }
  }, [applyProfile])

  const discardChanges = useCallback(() => {
    if (serverProfile) {
      applyProfile(serverProfile)
    }
  }, [serverProfile, applyProfile])

  const { activeCount, totalCount } = useMemo(() => {
    const list = catalog?.indicators_catalog || []
    const total = list.length || catalog?.total_indicators || 19
    if (!list.length) {
      const vals = Object.values(indicatorsConfig || {})
      const active = vals.filter((v) => v && v.enabled).length
      return { activeCount: active, totalCount: vals.length || total }
    }
    const active = list.filter((item) => Boolean(indicatorsConfig?.[item.id]?.enabled)).length
    return { activeCount: active, totalCount: total }
  }, [catalog, indicatorsConfig])

  return {
    presetName,
    globalRules,
    indicatorsConfig,
    catalog,
    activeCount,
    totalCount,
    loading,
    saving,
    error,
    isDirty,
    loadParameters,
    updatePresetName,
    updateGlobalRule,
    toggleIndicator,
    updateIndicatorField,
    applyBulkToggle,
    saveParameters,
    resetParameters,
    discardChanges,
    applyProfile,
  }
}
