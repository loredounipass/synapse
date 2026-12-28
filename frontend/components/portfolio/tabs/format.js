/**
 * Formateadores compartidos de las pestañas del Portafolio.
 */

export function fmtPrice(value, decimals = 2) {
  const num = Number(value)
  if (!Number.isFinite(num)) return "—"
  return `$${num.toLocaleString("en-US", { minimumFractionDigits: decimals, maximumFractionDigits: decimals })}`
}

export function fmtNum(value, decimals = 4) {
  const num = Number(value)
  if (!Number.isFinite(num)) return "—"
  return num.toLocaleString("en-US", { maximumFractionDigits: decimals })
}

export function fmtPct(value) {
  const num = Number(value)
  if (!Number.isFinite(num)) return "—"
  return `${num >= 0 ? "+" : ""}${num.toFixed(2)}%`
}

export function fmtUsd(value) {
  const num = Number(value)
  if (!Number.isFinite(num)) return "—"
  const sign = num >= 0 ? "+" : ""
  return `${sign}$${num.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

export function fmtTime(iso) {
  if (!iso) return "—"
  try {
    return new Date(iso).toLocaleString("es", { dateStyle: "short", timeStyle: "short" })
  } catch {
    return String(iso)
  }
}

export const STATUS_STYLES = {
  PENDING: "bg-yellow-500/15 text-yellow-300 border-yellow-500/30",
  OPEN: "bg-sky-500/15 text-sky-300 border-sky-500/30",
  PARTIALLY_FILLED: "bg-sky-500/15 text-sky-300 border-sky-500/30",
  FILLED: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  CANCELED: "bg-slate-500/15 text-slate-300 border-slate-500/30",
  EXPIRED: "bg-slate-500/15 text-slate-300 border-slate-500/30",
  ERROR: "bg-rose-500/15 text-rose-300 border-rose-500/30",
  ACTIVE: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  PAUSED: "bg-yellow-500/15 text-yellow-300 border-yellow-500/30",
  STOPPED: "bg-slate-500/15 text-slate-300 border-slate-500/30",
}

export function StatusBadge({ status }) {
  const style = STATUS_STYLES[status] || "bg-slate-500/15 text-slate-300 border-slate-500/30"
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[9px] font-bold border ${style}`}>
      {status || "—"}
    </span>
  )
}

export function TabError({ message }) {
  if (!message) return null
  return (
    <div className="p-3 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs">
      {message}
    </div>
  )
}

export function EmptyState({ title, hint }) {
  return (
    <div className="min-h-[180px] flex flex-col items-center justify-center p-6 rounded-xl bg-[#070c14] border border-[#142335] text-center space-y-2">
      <div className="text-sm font-bold text-slate-300 tracking-wide">{title}</div>
      {hint && <p className="text-xs text-slate-500 max-w-md leading-relaxed">{hint}</p>}
    </div>
  )
}
