"use client"

import React from "react"
import { Slider } from "@/components/ui/slider"
import { Switch } from "@/components/ui/switch"

/**
 * Renderiza dinámicamente un control de parámetro (barrita slider + número sincronizado,
 * toggle o selector) a partir del esquema SSOT servido por el backend.
 */
export default function IndicatorParamControl({ field, value, disabled = false, onChange }) {
  const effectiveVal = value !== undefined && value !== null ? value : field.default

  if (field.control === "toggle" || field.type === "bool") {
    return (
      <div className="flex items-center justify-between gap-3 py-1">
        <div className="min-w-0">
          <div className="text-[11px] xl:text-[12.5px] font-mono text-slate-300 leading-snug">{field.label}</div>
          {field.description && (
            <div className="text-[10px] xl:text-[11px] text-slate-500 leading-tight mt-0.5">{field.description}</div>
          )}
        </div>
        <Switch
          checked={Boolean(effectiveVal)}
          disabled={disabled}
          onCheckedChange={(checked) => onChange(Boolean(checked))}
          className="data-[state=checked]:bg-[#00f5c4] data-[state=unchecked]:bg-slate-700/80 shrink-0"
        />
      </div>
    )
  }

  if (field.control === "select") {
    return (
      <div className="space-y-1">
        <label className="block text-[11px] xl:text-[12.5px] font-mono text-slate-300">{field.label}</label>
        <select
          value={String(effectiveVal)}
          disabled={disabled}
          onChange={(e) => onChange(e.target.value)}
          className="w-full bg-[#071018] border border-emerald-500/25 rounded-lg px-2.5 py-1.5 text-[11px] xl:text-[12.5px] font-mono text-slate-100 focus:outline-none focus:border-[#00f5c4] disabled:opacity-50"
        >
          {(field.options || []).map((opt) => (
            <option key={opt.value} value={opt.value} className="bg-[#071018] text-slate-100">
              {opt.label}
            </option>
          ))}
        </select>
      </div>
    )
  }

  // Control mixto: barrita Slider + caja numérica sincronizada
  const min = Number(field.min ?? 0)
  const max = Number(field.max ?? 100)
  const step = Number(field.step ?? 1)
  const numVal = Number.isFinite(Number(effectiveVal)) ? Number(effectiveVal) : Number(field.default ?? min)

  const handleNumericChange = (raw) => {
    if (raw === "" || raw === "-") return
    const parsed = Number(raw)
    if (!Number.isFinite(parsed)) return
    const clamped = Math.max(min, Math.min(max, parsed))
    onChange(field.type === "int" ? Math.round(clamped) : clamped)
  }

  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2">
        <div className="min-w-0">
          <span className="text-[11px] xl:text-[12.5px] font-mono text-slate-300 block truncate" title={field.label}>
            {field.label}
          </span>
          {field.description && (
            <span className="text-[10px] xl:text-[11px] text-slate-500 block truncate" title={field.description}>
              {field.description}
            </span>
          )}
        </div>
        <div className="flex items-center gap-1 shrink-0">
          <input
            type="number"
            min={min}
            max={max}
            step={step}
            disabled={disabled}
            value={numVal}
            onChange={(e) => handleNumericChange(e.target.value)}
            className="w-20 xl:w-24 bg-[#071018] border border-emerald-500/30 rounded-md px-2 py-0.5 text-right text-[11px] xl:text-[12.5px] font-mono font-semibold text-[#00f5c4] focus:outline-none focus:border-[#00f5c4] disabled:opacity-50"
          />
          {field.unit && (
            <span className="text-[10px] font-mono text-slate-400">{field.unit}</span>
          )}
        </div>
      </div>

      <Slider
        min={min}
        max={max}
        step={step}
        disabled={disabled}
        value={[numVal]}
        onValueChange={([val]) => {
          if (Number.isFinite(val)) {
            onChange(field.type === "int" ? Math.round(val) : Number(val.toFixed(4)))
          }
        }}
        className="py-1 [&_[role=slider]]:h-3.5 [&_[role=slider]]:w-3.5 [&_[role=slider]]:border-[#00f5c4] [&_[role=slider]]:bg-[#061217] [&_.bg-primary]:bg-[#00f5c4] [&_.bg-secondary]:bg-slate-800"
      />
    </div>
  )
}
