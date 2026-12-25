"use client"

import React, { useMemo, useState } from "react"
import {
  SlidersHorizontal,
  X,
  RotateCcw,
  Save,
  Search,
  ShieldCheck,
  Sparkles,
  CheckCircle2,
  AlertTriangle,
} from "lucide-react"
import { Switch } from "@/components/ui/switch"
import IndicatorParamControl from "./IndicatorParamControl"

/**
 * Diálogo Cyber-Quant para editar los parámetros de Setup del usuario:
 * - Reglas globales (R:R mínimo, confluencia mínima, riesgo %, validación estricta)
 * - Matriz completa de los 19 indicadores reales de Synapse con toggle ON/OFF
 *   individual (los desactivados son ignorados completamente por Woody Agent).
 */
export default function SetupParametersDialog({ isOpen, onClose, setupParams }) {
  const [selectedCategory, setSelectedCategory] = useState("ALL")
  const [searchTerm, setSearchTerm] = useState("")
  const [saveNotice, setSaveNotice] = useState(null)

  const {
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
    updatePresetName,
    updateGlobalRule,
    toggleIndicator,
    updateIndicatorField,
    applyBulkToggle,
    saveParameters,
    resetParameters,
    discardChanges,
  } = setupParams

  const globalSchema = catalog?.global_rules_schema || []
  const indicatorsCatalog = catalog?.indicators_catalog || []

  const categories = useMemo(() => {
    const cats = Array.from(new Set(indicatorsCatalog.map((i) => i.category || "General")))
    return ["ALL", ...cats]
  }, [indicatorsCatalog])

  const filteredIndicators = useMemo(() => {
    const q = searchTerm.trim().toLowerCase()
    return indicatorsCatalog.filter((ind) => {
      if (selectedCategory !== "ALL" && ind.category !== selectedCategory) return false
      if (!q) return true
      return (
        ind.name.toLowerCase().includes(q) ||
        ind.id.toLowerCase().includes(q) ||
        (ind.description || "").toLowerCase().includes(q) ||
        (ind.category || "").toLowerCase().includes(q)
      )
    })
  }, [indicatorsCatalog, selectedCategory, searchTerm])

  if (!isOpen) return null

  const handleSave = async () => {
    setSaveNotice(null)
    const res = await saveParameters()
    if (res?.ok) {
      setSaveNotice({ type: "success", text: "Parámetros guardados. Woody usará esta configuración." })
      setTimeout(() => setSaveNotice(null), 3200)
    }
  }

  const handleReset = async () => {
    setSaveNotice(null)
    const res = await resetParameters()
    if (res?.ok) {
      setSaveNotice({ type: "success", text: "Valores predeterminados restaurados." })
      setTimeout(() => setSaveNotice(null), 3200)
    }
  }

  const handleClose = () => {
    if (isDirty) discardChanges()
    setSaveNotice(null)
    onClose()
  }

  return (
    <div
      className="fixed inset-0 z-[110] flex items-center justify-center p-2 sm:p-4 bg-black/75 backdrop-blur-sm animate-in fade-in duration-150"
      role="dialog"
      aria-modal="true"
      aria-label="Configuración de Parámetros de Setup"
    >
      <div className="w-full max-w-5xl xl:max-w-6xl 2xl:max-w-[1400px] h-[92dvh] max-h-[920px] rounded-2xl border border-emerald-500/30 bg-[#071116]/95 backdrop-blur-xl shadow-[0_25px_70px_-15px_rgba(0,0,0,0.9),0_0_35px_rgba(0,245,196,0.12)] flex flex-col overflow-hidden text-slate-200">
        {/* Header */}
        <div className="px-4 py-3.5 sm:px-6 border-b border-emerald-500/20 bg-[#050d11]/90 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-9 h-9 rounded-xl bg-emerald-500/15 border border-emerald-500/40 flex items-center justify-center text-[#00f5c4] shrink-0">
              <SlidersHorizontal className="w-4 h-4" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <h2 className="text-sm sm:text-base font-mono font-bold tracking-wider text-white truncate">
                  PARÁMETROS DE SETUP & INDICADORES
                </h2>
                <span className="px-2 py-0.5 rounded-full text-[10px] font-mono font-bold bg-emerald-500/15 border border-emerald-500/35 text-[#00f5c4]">
                  {activeCount}/{totalCount} ACTIVOS
                </span>
                {isDirty && (
                  <span className="px-2 py-0.5 rounded-full text-[10px] font-mono bg-amber-500/15 border border-amber-500/35 text-amber-300">
                    Sin guardar
                  </span>
                )}
              </div>
              <p className="text-[11px] xl:text-[12.5px] text-slate-400 truncate">
                Woody consulta estos parámetros vía MCP en cada análisis y creación de setup. Los indicadores apagados se ignoran por completo.
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={handleClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800/60 transition-colors"
            title="Cerrar diálogo"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto cyber-scrollbar p-4 sm:p-6 xl:p-8 space-y-5 xl:space-y-6">
          {loading && !indicatorsCatalog.length ? (
            <div className="py-16 text-center text-xs font-mono text-slate-400 animate-pulse">
              Cargando configuración de parámetros desde PostgreSQL...
            </div>
          ) : (
            <>
              {/* Perfil + Reglas Globales */}
              <section className="rounded-xl border border-emerald-500/20 bg-[#09161d]/75 p-4 space-y-4">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-emerald-500/15">
                  <div className="flex items-center gap-2">
                    <ShieldCheck className="w-4 h-4 text-[#00f5c4]" />
                    <span className="text-xs xl:text-sm font-mono font-bold tracking-wider text-white uppercase">
                      Reglas Globales de Riesgo & Estrategia
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="text-[11px] font-mono text-slate-400">Perfil:</span>
                    <input
                      type="text"
                      value={presetName}
                      onChange={(e) => updatePresetName(e.target.value)}
                      maxLength={80}
                      placeholder="Nombre del perfil"
                      className="bg-[#071018] border border-emerald-500/30 rounded-lg px-2.5 py-1 text-xs font-mono text-slate-100 focus:outline-none focus:border-[#00f5c4] w-48 sm:w-56"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                  {globalSchema.map((field) => (
                    <div
                      key={field.key}
                      className="rounded-lg border border-slate-800/80 bg-[#061016]/80 p-3"
                    >
                      <IndicatorParamControl
                        field={field}
                        value={globalRules?.[field.key]}
                        onChange={(val) => updateGlobalRule(field.key, val)}
                      />
                    </div>
                  ))}
                </div>
              </section>

              {/* Toolbar de los 19 indicadores */}
              <section className="space-y-3">
                <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-xs xl:text-sm font-mono font-bold tracking-wider text-white uppercase flex items-center gap-1.5">
                      <Sparkles className="w-3.5 h-3.5 text-[#00f5c4]" />
                      Los {totalCount} Indicadores de Synapse
                    </span>
                    <div className="flex items-center gap-1.5 ml-1">
                      <button
                        type="button"
                        onClick={() => applyBulkToggle("all")}
                        className="px-2 py-0.5 rounded text-[10px] font-mono border border-emerald-500/30 text-emerald-300 hover:bg-emerald-500/15 transition-colors"
                      >
                        Activar todos
                      </button>
                      <button
                        type="button"
                        onClick={() => applyBulkToggle("essentials")}
                        className="px-2 py-0.5 rounded text-[10px] font-mono border border-cyan-500/30 text-cyan-300 hover:bg-cyan-500/15 transition-colors"
                      >
                        Solo esenciales
                      </button>
                      <button
                        type="button"
                        onClick={() => applyBulkToggle("none")}
                        className="px-2 py-0.5 rounded text-[10px] font-mono border border-slate-700 text-slate-400 hover:text-slate-200 hover:bg-slate-800/60 transition-colors"
                      >
                        Apagar todos
                      </button>
                    </div>
                  </div>

                  {/* Buscador */}
                  <div className="relative w-full lg:w-64">
                    <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      value={searchTerm}
                      onChange={(e) => setSearchTerm(e.target.value)}
                      placeholder="Buscar indicador (RSI, VPVR, OB...)"
                      className="w-full bg-[#071018] border border-emerald-500/25 rounded-lg pl-8 pr-3 py-1.5 text-xs font-mono text-slate-200 placeholder:text-slate-500 focus:outline-none focus:border-[#00f5c4]"
                    />
                  </div>
                </div>

                {/* Filtros de categoría */}
                <div className="flex items-center gap-1.5 overflow-x-auto pb-1 cyber-scrollbar">
                  {categories.map((cat) => (
                    <button
                      key={cat}
                      type="button"
                      onClick={() => setSelectedCategory(cat)}
                      className={`px-2.5 py-1 rounded-lg text-[11px] font-mono whitespace-nowrap transition-colors border ${
                        selectedCategory === cat
                          ? "bg-emerald-500/20 text-[#00f5c4] border-emerald-500/45 font-semibold"
                          : "bg-[#08131a] text-slate-400 border-slate-800 hover:text-slate-200 hover:border-slate-700"
                      }`}
                    >
                      {cat === "ALL" ? `Todos (${indicatorsCatalog.length})` : cat}
                    </button>
                  ))}
                </div>

                {/* Grid de tarjetas de indicadores */}
                <div className="grid grid-cols-1 md:grid-cols-2 2xl:grid-cols-3 gap-3.5 xl:gap-4">
                  {filteredIndicators.map((ind) => {
                    const cfg = indicatorsConfig?.[ind.id] || {}
                    const isEnabled = Boolean(cfg.enabled)
                    return (
                      <div
                        key={ind.id}
                        className={`rounded-xl border p-3.5 transition-all ${
                          isEnabled
                            ? "border-emerald-500/35 bg-[#091820]/85 shadow-[0_0_16px_rgba(0,245,196,0.06)]"
                            : "border-slate-800/80 bg-[#060d12]/60 opacity-65"
                        }`}
                      >
                        <div className="flex items-start justify-between gap-3">
                          <div className="min-w-0">
                            <div className="flex items-center gap-2 flex-wrap">
                              <span className="text-xs xl:text-sm font-mono font-bold text-white">
                                {ind.name}
                              </span>
                              <span className="text-[9.5px] font-mono px-1.5 py-0.5 rounded bg-slate-800/90 text-slate-300 border border-slate-700/70">
                                {ind.category}
                              </span>
                              {!isEnabled && (
                                <span
                                  className="text-[9.5px] font-mono px-1.5 py-0.5 rounded bg-slate-900 text-slate-500 border border-slate-800"
                                  title="Woody lo ignora por completo: no participa en análisis, MTF, enjambre ni condiciones de setups"
                                >
                                  IGNORADO
                                </span>
                              )}
                            </div>
                            <p className="text-[11px] xl:text-[12.5px] text-slate-400 mt-1 leading-snug">
                              {ind.description}
                            </p>
                          </div>

                          <div className="flex items-center gap-2 shrink-0">
                            <span
                              className={`text-[10px] font-mono font-bold ${
                                isEnabled ? "text-[#00f5c4]" : "text-slate-500"
                              }`}
                            >
                              {isEnabled ? "ON" : "OFF"}
                            </span>
                            <Switch
                              checked={isEnabled}
                              onCheckedChange={(checked) => toggleIndicator(ind.id, checked)}
                              aria-label={`Activar ${ind.name}`}
                              className="data-[state=checked]:bg-[#00f5c4] data-[state=unchecked]:bg-slate-700/80"
                            />
                          </div>
                        </div>

                        {isEnabled && (
                          <div className="mt-3 pt-3 border-t border-emerald-500/15 space-y-2.5">
                            {(ind.fields || []).map((field) => (
                              <IndicatorParamControl
                                key={field.key}
                                field={field}
                                value={cfg[field.key]}
                                onChange={(val) => updateIndicatorField(ind.id, field.key, val)}
                              />
                            ))}
                          </div>
                        )}
                      </div>
                    )
                  })}
                </div>
              </section>
            </>
          )}
        </div>

        {/* Footer */}
        <div className="px-4 py-3 sm:px-6 border-t border-emerald-500/20 bg-[#050d11]/95 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-[11px] font-mono min-h-[20px]">
            {error && (
              <span className="flex items-center gap-1.5 text-rose-400">
                <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                {error}
              </span>
            )}
            {!error && saveNotice && (
              <span className="flex items-center gap-1.5 text-[#00f5c4]">
                <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                {saveNotice.text}
              </span>
            )}
          </div>

          <div className="flex items-center gap-2 ml-auto">
            <button
              type="button"
              onClick={handleReset}
              disabled={saving || loading}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-mono border border-slate-700 text-slate-300 hover:text-white hover:bg-slate-800/60 transition-colors disabled:opacity-50"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              Restaurar defaults
            </button>
            <button
              type="button"
              onClick={handleClose}
              className="px-3 py-1.5 rounded-lg text-xs font-mono border border-slate-700 text-slate-300 hover:text-white hover:bg-slate-800/60 transition-colors"
            >
              Cerrar
            </button>
            <button
              type="button"
              onClick={handleSave}
              disabled={saving || loading}
              className="flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-xs font-mono font-bold bg-[#00f5c4] text-[#041014] hover:bg-[#22ffd2] shadow-[0_0_16px_rgba(0,245,196,0.28)] transition-all disabled:opacity-50"
            >
              <Save className="w-3.5 h-3.5" />
              {saving ? "Guardando..." : "Guardar parámetros"}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
