"use client"

import React, { useMemo, useState } from "react"
import { BookOpen, Check, Plus, Search, X, AlertTriangle, CheckCircle2 } from "lucide-react"

const CATEGORY_FILTERS = [
  { id: "all", label: "Todas" },
  { id: "Matemática", label: "Matemáticas" },
  { id: "Estadística", label: "Estadísticas" },
  { id: "Física", label: "Física & Cálculo" },
  { id: "Predicción", label: "Predicción & ML" },
  { id: "Backtesting", label: "Backtesting" },
]

export default function SandboxLibrariesMenu({
  libraries = [],
  summary = null,
  isOpen = false,
  onClose,
  onInsertSnippet,
}) {
  const [query, setQuery] = useState("")
  const [categoryFilter, setCategoryFilter] = useState("all")
  const [insertedId, setInsertedId] = useState(null)

  const filteredLibraries = useMemo(() => {
    const q = query.trim().toLowerCase()
    return libraries.filter((lib) => {
      const cat = String(lib.category || "")
      const matchesCategory =
        categoryFilter === "all" ||
        cat.toLowerCase().includes(categoryFilter.toLowerCase()) ||
        (categoryFilter === "Física" && (cat.toLowerCase().includes("cálculo") || cat.toLowerCase().includes("física")))

      if (!matchesCategory) return false
      if (!q) return true

      const haystack = [
        lib.name,
        lib.id,
        lib.category,
        lib.description,
        ...(Array.isArray(lib.use_cases) ? lib.use_cases : []),
      ]
        .join(" ")
        .toLowerCase()

      return haystack.includes(q)
    })
  }, [libraries, query, categoryFilter])

  if (!isOpen) return null

  const installedCount = summary?.installed_count ?? libraries.filter((l) => l.installed).length
  const totalCount = summary?.total_count ?? libraries.length

  const handleInsert = (lib) => {
    if (!onInsertSnippet || !lib?.import_snippet) return
    onInsertSnippet(lib.import_snippet, lib.id)
    setInsertedId(lib.id)
    setTimeout(() => {
      setInsertedId((prev) => (prev === lib.id ? null : prev))
    }, 1600)
  }

  return (
    <div className="border-b border-emerald-500/25 bg-[#07131a]/95 backdrop-blur-md px-3 py-2.5 space-y-2.5 shadow-[0_8px_24px_rgba(0,0,0,0.45)] z-20">
      {/* Cabecera */}
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <BookOpen className="w-3.5 h-3.5 text-[#00f5c4] flex-shrink-0" />
          <span className="text-[11px] font-mono font-bold tracking-wider text-white truncate">
            MENÚ DE LIBRERÍAS CUANTITATIVAS
          </span>
          <span className="px-1.5 py-0.5 rounded bg-emerald-500/15 border border-emerald-500/30 text-[#00f5c4] text-[10px] font-mono flex-shrink-0">
            {installedCount}/{totalCount} activas
          </span>
        </div>

        <button
          type="button"
          onClick={onClose}
          className="p-1 rounded hover:bg-emerald-500/10 text-slate-400 hover:text-slate-200 transition-colors"
          title="Cerrar menú de librerías"
        >
          <X className="w-3.5 h-3.5" />
        </button>
      </div>

      {/* Buscador y filtros */}
      <div className="flex flex-col gap-2">
        <div className="relative">
          <Search className="w-3 h-3 text-slate-500 absolute left-2.5 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Buscar librería, método o caso de uso (ARIMA, FFT, Kelly, TA)..."
            className="w-full pl-7 pr-2.5 py-1 rounded bg-[#050b0f] border border-emerald-500/20 focus:border-[#00f5c4]/50 outline-none text-[11px] font-mono text-slate-200 placeholder:text-slate-600"
          />
        </div>

        <div className="flex items-center gap-1 overflow-x-auto scrollbar-hidden pb-0.5">
          {CATEGORY_FILTERS.map((cat) => (
            <button
              key={cat.id}
              type="button"
              onClick={() => setCategoryFilter(cat.id)}
              className={`px-2 py-0.5 rounded text-[10px] font-mono whitespace-nowrap transition-colors border ${
                categoryFilter === cat.id
                  ? "bg-emerald-500/20 text-[#00f5c4] border-emerald-500/45 font-semibold"
                  : "bg-[#050b0f]/70 text-slate-400 border-emerald-500/15 hover:text-slate-200 hover:border-emerald-500/30"
              }`}
            >
              {cat.label}
            </button>
          ))}
        </div>
      </div>

      {/* Lista de librerías */}
      <div className="max-h-56 overflow-y-auto scrollbar-hidden space-y-1.5 pr-0.5">
        {filteredLibraries.length === 0 ? (
          <div className="py-4 text-center text-[11px] font-mono text-slate-500">
            No se encontraron librerías para ese filtro.
          </div>
        ) : (
          filteredLibraries.map((lib) => {
            const isInserted = insertedId === lib.id
            return (
              <div
                key={lib.id}
                className="p-2 rounded-md bg-[#050b0f]/90 border border-emerald-500/15 hover:border-emerald-500/35 transition-colors flex items-start justify-between gap-2.5"
              >
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex items-center gap-1.5 flex-wrap">
                    <span className="text-[11px] font-mono font-bold text-slate-100">
                      {lib.name}
                    </span>
                    <span className="px-1.5 py-0.2 rounded bg-cyan-500/10 border border-cyan-500/25 text-cyan-300 text-[9px] font-mono">
                      {lib.category}
                    </span>
                    {lib.installed ? (
                      <span className="inline-flex items-center gap-1 px-1.5 py-0.2 rounded bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 text-[9px] font-mono">
                        <CheckCircle2 className="w-2.5 h-2.5" />
                        {lib.version ? `v${lib.version}` : "Lista"}
                      </span>
                    ) : (
                      <span
                        className="inline-flex items-center gap-1 px-1.5 py-0.2 rounded bg-amber-500/10 border border-amber-500/30 text-amber-300 text-[9px] font-mono"
                        title={`Instalar en entorno Python: pip install ${lib.pip_name || lib.pip_package || lib.id}`}
                      >
                        <AlertTriangle className="w-2.5 h-2.5" />
                        No instalada
                      </span>
                    )}
                  </div>

                  <p className="text-[10.5px] font-sans text-slate-400 leading-snug">
                    {lib.description}
                  </p>

                  {Array.isArray(lib.use_cases) && lib.use_cases.length > 0 && (
                    <div className="flex flex-wrap gap-1 pt-0.5">
                      {lib.use_cases.map((uc, idx) => (
                        <span
                          key={idx}
                          className="px-1.5 py-0.2 rounded bg-[#09151c] border border-slate-700/60 text-slate-300 text-[9px] font-mono"
                        >
                          {uc}
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                <button
                  type="button"
                  onClick={() => handleInsert(lib)}
                  className={`flex items-center gap-1 px-2 py-1 rounded text-[10px] font-mono font-semibold border transition-colors flex-shrink-0 ${
                    isInserted
                      ? "bg-emerald-500/25 text-[#00f5c4] border-[#00f5c4]/60"
                      : "bg-emerald-500/10 hover:bg-emerald-500/20 text-emerald-300 border-emerald-500/35"
                  }`}
                  title={`Insertar snippet: ${lib.import_snippet}`}
                >
                  {isInserted ? (
                    <>
                      <Check className="w-3 h-3" />
                      <span>Insertado</span>
                    </>
                  ) : (
                    <>
                      <Plus className="w-3 h-3" />
                      <span>Importar</span>
                    </>
                  )}
                </button>
              </div>
            )
          })
        )}
      </div>
    </div>
  )
}
