"use client"

import React from "react"
import {
  BarChart3,
  TrendingUp,
  ShieldAlert,
  Percent,
  Award,
  Gauge,
  Activity,
} from "lucide-react"

export default function MetricsVisualizer({ metrics }) {
  if (!metrics || Object.keys(metrics).length === 0) {
    return (
      <div className="flex flex-col items-center justify-center h-full p-6 text-center text-slate-500 bg-[#050b0f] rounded-lg border border-emerald-500/20">
        <BarChart3 className="w-10 h-10 text-emerald-500/30 mb-2" />
        <h4 className="text-slate-300 font-semibold text-sm">Sin métricas registradas aún</h4>
        <p className="text-xs text-slate-500 max-w-xs mt-1">
          Ejecuta un script en el sandbox que emita líneas con el prefijo{" "}
          <code className="text-[#00f5c4]">[RESULT] Metrica: Valor</code> para visualizar KPIs cuantitativos aquí.
        </p>
      </div>
    )
  }

  const entries = Object.entries(metrics)

  return (
    <div className="h-full bg-[#050b0f] p-4 overflow-y-auto scrollbar-hidden scroll-smooth rounded-lg border border-emerald-500/20 space-y-4">
      <div className="flex items-center gap-2 pb-2 border-b border-emerald-500/15">
        <Gauge className="w-4 h-4 text-[#00f5c4]" />
        <span className="text-white font-mono font-semibold text-xs tracking-wider">
          MÉTRICAS CUANTITATIVAS (AUDITORÍA EMPÍRICA)
        </span>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-2 gap-3">
        {entries.map(([key, val]) => {
          const title = key
            .replace(/_/g, " ")
            .replace(/pct/g, "%")
            .toUpperCase()

          const isWinRate = key.includes("win_rate") || key.includes("accuracy")
          const isProfit =
            key.includes("profit") ||
            key.includes("return") ||
            key.includes("expectancy") ||
            key.includes("alpha") ||
            key.includes("kelly")
          const isDrawdown =
            key.includes("drawdown") ||
            key.includes("ruin") ||
            key.includes("var") ||
            key.includes("loss")
          const isStatMetric =
            key.includes("sharpe") ||
            key.includes("sortino") ||
            key.includes("calmar") ||
            key.includes("hurst") ||
            key.includes("z_score") ||
            key.includes("p_value") ||
            key.includes("r2") ||
            key.includes("aic")

          let cardBorder = "border-emerald-500/20"
          let textColor = "text-emerald-300"
          let Icon = TrendingUp

          if (isWinRate) {
            Icon = Award
            textColor = "text-[#00f5c4]"
          } else if (isProfit) {
            Icon = Percent
            textColor = "text-cyan-300"
          } else if (isDrawdown) {
            Icon = ShieldAlert
            textColor = "text-rose-400"
            cardBorder = "border-rose-500/30"
          } else if (isStatMetric) {
            Icon = Activity
            textColor = "text-violet-300"
            cardBorder = "border-violet-500/25"
          }

          return (
            <div
              key={key}
              className={`p-3 rounded-lg bg-[#08151c] border ${cardBorder} flex flex-col justify-between`}
            >
              <div className="flex items-center justify-between text-slate-400 text-[10px] font-mono tracking-wider mb-1">
                <span>{title}</span>
                <Icon className={`w-3.5 h-3.5 ${textColor}`} />
              </div>
              <div className={`text-lg font-bold font-mono ${textColor}`}>
                {typeof val === "number" ? val.toLocaleString("en-US") : String(val)}
                {typeof val === "number" && (key.includes("rate") || key.includes("percent") || key.includes("pct")) && !String(val).includes("%") ? "%" : ""}
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}
