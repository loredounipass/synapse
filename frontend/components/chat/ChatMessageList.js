"use client"

import React, { useEffect, useMemo, useState, useRef } from "react"
import { User, CheckCircle2, Circle, Bot, ChevronDown, ChevronUp, Brain, Globe, ExternalLink, BookOpen, Target, TrendingUp, TrendingDown, Layers, Clock, MapPin, Terminal, SlidersHorizontal } from "lucide-react"
import { renderMarkdown, StreamingMarkdown } from "./MarkdownRenderer"
import DiagnosticCard from "./DiagnosticCard"
import SwarmConfirmationCard from "./SwarmConfirmationCard"
import { INTERVAL_LABELS } from "./useChatSession"

function formatTime(timestamp) {
  if (!timestamp) return ""
  const d = new Date(timestamp)
  return d.toTimeString().split(" ")[0]
}

function getHost(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, "")
  } catch {
    return url
  }
}

// Etapas del pipeline real del agente. El punto avanza segun el estado
// efectivo de la consulta en curso (ver buildSteps), no por rotacion de timer.
const STEP_LABELS = ["DATOS MERCADO", "INDICADORES", "INFERENCIA", "INFORME"]

/**
 * Deriva el progreso del pipeline del estado real de la consulta:
 * 0 = request enviado (datos de mercado en ingestion)
 * 1 = esperando el modelo (matriz de indicadores computandose)
 * 2 = razonamiento/pensamiento en vivo del modelo (inferencia)
 * 3 = texto final transmitiendose (redaccion del informe)
 */
function buildSteps({ loading, streamingThought, isTyping }) {
  if (!loading && !isTyping) return null
  const activeIdx = isTyping ? 3 : streamingThought ? 2 : loading ? 1 : 0
  return STEP_LABELS.map((label, i) => ({
    label,
    done: i < activeIdx,
    active: i === activeIdx,
  }))
}

/**
 * Mensaje de estado profesional que rota mientras el agente procesa
 * la consulta: describe cada fase del análisis en curso.
 */
function ProcessingStatus({ symbol, subagentsRunning = false }) {
  const phases = useMemo(
    () =>
      subagentsRunning
        ? [
          `Ingestando telemetría de mercado y libro de órdenes L2 [${symbol}]...`,
          `Orquestando especialistas del enjambre (1d, 4h, 1h, 15m, 1m)...`,
          `Consolidando hipótesis técnica y verificación web asimétrica...`,
          `Transfiriendo handoff verificado hacia Woody Prime...`,
        ]
        : [
          `Ingestando telemetría de mercado y libro de órdenes L2 [${symbol}]...`,
          `Computando matriz técnica cuantitativa (EMAs, RSI, MACD, ADX)...`,
          `Detectando Order Blocks, Fair Value Gaps (FVG) y Swings de liquidez...`,
          // "Delta acumulativo" sugería CVD de sesión; el backend calcula el delta
          // de la MUESTRA y dice explícitamente que no es CVD de sesión.
          `Decodificando microestructura de Order Flow y Delta de volumen...`,
          `Sintetizando inferencia neuronal directa para el timeframe activo...`,
        ],
    [symbol, subagentsRunning]
  )

  const [phase, setPhase] = useState(0)

  useEffect(() => {
    const timer = setInterval(() => {
      setPhase((p) => (p + 1) % phases.length)
    }, 1600)
    return () => clearInterval(timer)
  }, [phases.length])

  return (
    <div className="flex items-center gap-2 min-w-0 text-xs sm:text-[13px] font-mono tracking-wide text-slate-300">
      <span className="text-[#00f5c4] font-bold select-none animate-pulse">›</span>
      <span className="truncate">{phases[phase]}</span>
    </div>
  )
}

/**
 * Panel de estado del agente mientras se procesa la consulta: muestra la
 * fase del analisis en curso. Se renderiza PLANO (sin caja/borde/fondo),
 * integrado en el flujo del chat, igual que las respuestas finales.
 */
function AgentPanel({ statusLabel, statusPulse, subagentsRunning, steps, geoContext, children }) {
  return (
    <div className="w-full my-2 space-y-2.5">
      {/* Chip de estado + pipeline de ejecucion (sin contenedor encajado) */}
      {(statusLabel || steps) && (
        <div className="flex items-center gap-2.5 sm:gap-3 flex-wrap">
          {statusLabel && (
            <span className="text-[9px] font-mono text-emerald-400 px-1.5 py-0.5 rounded-full font-semibold flex items-center gap-1">
              {statusPulse && (
                <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 inline-block animate-pulse" />
              )}
              {statusLabel}
            </span>
          )}

          {/* Contexto Temporal y Ubicación en Tiempo Real (renderizado plano sin caja) */}
          {geoContext && (
            <span className="text-[9px] font-mono text-slate-400 flex items-center gap-1.5 flex-shrink-0">
              <Clock className="w-2.5 h-2.5 text-[#00f5c4]" />
              <span className="text-slate-300">
                {geoContext.formatted_local ? (geoContext.formatted_local.split(",")[1] || geoContext.formatted_local).trim() : (geoContext.timestamp_local ? geoContext.timestamp_local.slice(11, 16) : "")} {geoContext.timezone_abbr || geoContext.utc_offset_str}
              </span>
              <span className="text-slate-600">·</span>
              <MapPin className="w-2.5 h-2.5 text-cyan-400" />
              <span className="text-slate-400 truncate max-w-[130px] sm:max-w-[180px]">
                {geoContext.location_summary || geoContext.timezone}
              </span>
            </span>
          )}

          {steps && (
            <div className="flex items-center gap-4 text-[9px] font-mono tracking-wider overflow-x-auto cyber-scrollbar whitespace-nowrap">
              {steps.map((s, i) => (
                <span key={i} className="flex items-center gap-1.5 flex-shrink-0">
                  {s.done ? (
                    <CheckCircle2 className="w-3 h-3 text-emerald-400" />
                  ) : s.active ? (
                    <span className="w-3 h-3 grid place-items-center">
                      <span className="w-3 h-3 rounded-full border border-[#00f5c4] border-t-transparent animate-spin" />
                    </span>
                  ) : (
                    <Circle className="w-3 h-3 text-slate-600" />
                  )}
                  <span
                    className={
                      s.done
                        ? "text-slate-300"
                        : s.active
                          ? "text-[#00f5c4] font-bold animate-pulse"
                          : "text-slate-600"
                    }
                  >
                    {s.label}
                  </span>
                </span>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Contenido del panel (loader skynet / texto), plano sin caja */}
      <div className="space-y-3.5">{children}</div>
    </div>
  )
}

/**
 * Contenedor de la conversación:
 * Renderiza los mensajes del usuario, las respuestas de Woody Agent como
 * texto plano (sin tarjeta), y los estados de streaming/espera.
 */
export default function ChatMessageList({
  chatContainerRef,
  onScroll,
  messages,
  symbol,
  interval,
  market = "crypto",
  provider = "coinbase",
  isTyping,
  typingText,
  loading,
  streamingThought,
  isThinking,
  subagentsRunning,
  models = [],
  selectedModel,
  geoContext,
  onConfirmSwarm,
  onDeclineSwarm,
}) {
  const intervalLabel = INTERVAL_LABELS[interval] || interval
  const thoughtBoxRef = useRef(null)
  const currentModelReasons = models.find((m) => m.key === selectedModel)?.reasoning ?? true
  const pipelineSteps = buildSteps({ loading, streamingThought, isTyping })

  // Auto-scroll SOLO de la caja interna de razonamiento. El scroll del
  // contenedor de la conversacion lo gobierna en exclusiva useChatSession
  // (un unico efecto), para que dos escritores no peleen y la vista tiemble.
  useEffect(() => {
    if (streamingThought && thoughtBoxRef.current) {
      thoughtBoxRef.current.scrollTop = thoughtBoxRef.current.scrollHeight
    }
  }, [streamingThought])

  return (
    <div
      ref={chatContainerRef}
      onScroll={onScroll}
      className="flex-1 overflow-y-auto overscroll-contain px-4 py-4 sm:px-6 sm:py-5 space-y-5 cyber-scrollbar relative z-10"
      style={{ background: "rgba(4, 9, 14, 0.25)" }}
    >
      {/* Lista de Mensajes: memoizada para que los mensajes ya completados no
          se re-rendericen ni re-analicen (renderMarkdown) en cada frame del
          streaming; solo se recalcula cuando cambia el historico o el simbolo. */}
      {useMemo(() => messages.map((msg, idx) => {
        if (msg.role === "user") {
          const meta = msg.meta
          /* Mensaje del Usuario */
          return (
            <div key={idx} className="w-full">
              <div className="flex flex-col items-end gap-1.5 my-2">
                <div className="relative group max-w-[95%] sm:max-w-[85%] md:max-w-[78%] xl:max-w-[88%]">
                  {/* Punto verde de acento en la esquina superior derecha */}
                  <span className="absolute -top-1 -right-1 w-2.5 h-2.5 rounded-full bg-emerald-400 shadow-[0_0_8px_#10b981] z-10" />

                  {meta ? (
                    /* Tarjeta Estructurada Paso a Paso para Acciones Rápidas */
                    <div className="bg-[#07171d]/90 backdrop-blur-md border border-emerald-500/40 text-white p-4 sm:p-5 rounded-2xl rounded-tr-sm shadow-[0_10px_30px_rgba(0,0,0,0.5),0_0_20px_rgba(16,185,129,0.12)]">
                      {/* Cabecera de la Acción */}
                      <div className="flex items-center justify-between gap-3 border-b border-emerald-500/20 pb-3 mb-3.5">
                        <div className="flex items-center gap-2.5 min-w-0">
                          <div className="w-8 h-8 rounded-lg bg-emerald-950/70 border border-emerald-500/40 flex items-center justify-center flex-shrink-0 text-emerald-400 shadow-[0_0_10px_rgba(16,185,129,0.2)]">
                            <Bot className="w-4 h-4 text-cyan-300" />
                          </div>
                          <div className="min-w-0">
                            <div className="text-xs sm:text-[13px] font-mono font-bold text-white tracking-wide truncate">
                              {meta.title}
                            </div>
                            <div className="text-[10px] font-mono text-slate-400 flex items-center gap-1.5 mt-0.5">
                              <span className="text-cyan-400 font-semibold">{symbol}</span>
                              <span className="text-slate-600">•</span>
                              <span>Timeframe {intervalLabel}</span>
                            </div>
                          </div>
                        </div>
                        <span className="text-[9px] font-mono px-2.5 py-0.5 rounded-full bg-emerald-500/15 border border-emerald-500/30 text-emerald-300 uppercase tracking-wider font-semibold whitespace-nowrap">
                          {meta.category || "COMANDO RÁPIDO"}
                        </span>
                      </div>

                      {/* Guía Paso a Paso */}
                      {meta.steps && meta.steps.length > 0 && (
                        <div className="space-y-2">
                          <div className="text-[10.5px] font-mono font-bold text-slate-300 uppercase tracking-wider flex items-center gap-2 mb-2">
                            <span className="w-1.5 h-1.5 rounded-full bg-cyan-400 shadow-[0_0_6px_#00f5c4]" />
                            <span>Estructura de Análisis Paso a Paso:</span>
                          </div>
                          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                            {meta.steps.map((st, sIdx) => (
                              <div
                                key={sIdx}
                                className="bg-[#050f14]/80 border border-slate-700/60 rounded-xl p-2.5 hover:border-emerald-500/40 transition-colors"
                              >
                                <div className="text-[11px] font-mono font-bold text-cyan-300 flex items-center gap-1.5">
                                  <span className="text-[9.5px] font-semibold text-emerald-400/80">0{sIdx + 1} ·</span>
                                  <span>{st.title}</span>
                                </div>
                                <div className="text-[10px] font-sans text-slate-400 mt-1 leading-snug">
                                  {st.desc}
                                </div>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  ) : (
                    /* Mensaje de Usuario Estándar con Markdown y Espaciado Limpio */
                    <div className="bg-[#092222]/80 backdrop-blur-sm border border-emerald-500/40 text-white px-4 py-2.5 rounded-2xl rounded-tr-sm text-[15.5px] sm:text-[17px] font-sans shadow-lg leading-relaxed whitespace-pre-wrap break-words">
                      {renderMarkdown(msg.content, symbol, intervalLabel)}
                    </div>
                  )}
                </div>
                {/* Timestamp + TÚ + Avatar */}
                <div className="flex items-center gap-2 text-[10px] font-mono text-slate-400 pr-1">
                  <span>{formatTime(msg.timestamp)}</span>
                  <span>•</span>
                  <span className="text-slate-300 font-bold">TÚ</span>
                  <span>•</span>
                  <div className="w-5 h-5 rounded-full border border-cyan-500/40 bg-cyan-950/40 flex items-center justify-center text-cyan-300">
                    <User className="w-3 h-3" />
                  </div>
                </div>
              </div>
            </div>
          )
        }

        if (msg.type === "swarm_confirmation") {
          return (
            <SwarmConfirmationCard
              key={idx}
              symbol={symbol}
              provider={provider}
              market={market}
              interval={interval}
              onConfirm={onConfirmSwarm}
              onDecline={onDeclineSwarm}
              disabled={loading || isTyping}
            />
          )
        }

        /* Respuesta del Agente: texto plano sin tarjeta */
        return (
          <div key={idx} className="w-full my-2">
            {/* Herramientas usadas por el agente: memoria + fuentes web */}
            {(() => {
              const tools = Array.isArray(msg.memoryAccessed) ? msg.memoryAccessed : []
              const mem = tools.filter((m) => !m.tool || m.tool === "search_chat_history")
              const web = tools.filter((m) => m.tool === "web_search" || m.name === "web_search")
              const pages = tools.filter((m) => m.tool === "fetch_web_page" || m.name === "fetch_web_page")
              const setups = tools.filter((m) => (m.tool === "create_trading_setup" || m.name === "create_trading_setup") && m.setup)
              const setupParamsTools = tools.filter((m) =>
                ["get_user_setup_parameters", "update_user_setup_parameters"].includes(m.tool || m.name)
              )
              const swarmHandoffTool = tools.find((m) => (m.tool === "swarm_handoff" || m.name === "swarm_handoff" || m.tool === "woody_swarm"))
              const mtfTool = tools.find((m) => m.tool === "mtf_analysis" || m.name === "mtf_analysis")
              const sandboxTools = tools.filter((m) =>
                ["control_sandbox_ui", "get_sandbox_state", "list_sandbox_templates", "list_sandbox_libraries", "prepare_backtest_dataset", "run_sandbox_code"].includes(m.tool || m.name)
              )
              const seen = new Set()
              const sources = []
              web.forEach((w) =>
                (w.results || []).forEach((r) => {
                  if (r && r.url && !seen.has(r.url)) {
                    seen.add(r.url)
                    sources.push(r)
                  }
                })
              )
              const lastWeb = web.length ? web[web.length - 1] : null
              const lastWebQuery = lastWeb ? lastWeb.query : ""
              const isNews = lastWeb && (lastWeb.search_type === "news" || lastWeb.source === "news")
              const typeLabel = isNews ? "Noticias" : ""
              const PROV_LABELS = { serpapi: "SerpApi", duckduckgo: "DuckDuckGo" }
              const lastProvider = lastWeb && lastWeb.provider ? PROV_LABELS[lastWeb.provider] || "" : ""
              return (
                <>
                  {mem.length > 0 && (
                    <div className="mb-2.5 flex flex-wrap gap-2">
                      {mem.map((m, mIdx) => (
                        <div
                          key={mIdx}
                          className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-[#00f5c4]/10 border border-[#00f5c4]/30 text-[#00f5c4] text-[10.5px] font-mono shadow-[0_0_8px_rgba(0,245,196,0.1)]"
                        >
                          <Brain className="w-3.5 h-3.5 text-[#00f5c4] animate-pulse" />
                          <span>
                            MCP Memory Tool: Accedió al historial ({m.found} resultado{m.found === 1 ? "" : "s"} para "{m.query}")
                          </span>
                        </div>
                      ))}
                    </div>
                  )}

                  {swarmHandoffTool && (
                    <div className="mb-2.5 flex flex-wrap gap-2">
                      <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-cyan-500/10 border border-cyan-500/35 text-cyan-300 text-[10.5px] font-mono shadow-[0_0_8px_rgba(6,182,212,0.12)]">
                        <Layers className="w-3.5 h-3.5 text-[#00f5c4]" />
                        <span>
                          Handoff Verificado → Prime ({swarmHandoffTool.prime_model || "Orquestador"}): {(swarmHandoffTool.specialists_completed?.length ?? swarmHandoffTool.specialists_count ?? 5)}/5 especialistas{swarmHandoffTool.web_completed ? ` + Web (${swarmHandoffTool.web_findings_count ?? 0})` : ""}
                        </span>
                      </div>
                    </div>
                  )}

                  {setupParamsTools.length > 0 && (
                    <div className="mb-2.5 flex flex-wrap gap-2">
                      {setupParamsTools.map((sp, spIdx) => {
                        const isUpdate = (sp.tool || sp.name) === "update_user_setup_parameters"
                        return (
                          <div
                            key={spIdx}
                            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 text-[10.5px] font-mono shadow-[0_0_8px_rgba(16,185,129,0.1)]"
                          >
                            <SlidersHorizontal className="w-3.5 h-3.5 text-[#00f5c4]" />
                            <span>
                              {isUpdate
                                ? `MCP Setup Profile: Actualizó parámetros (${sp.active_count ?? 0}/${sp.total_count ?? 19} indicadores activos)`
                                : `MCP Setup Profile: ${sp.preset_name || "Personalizado"} (${sp.active_count ?? 0}/${sp.total_count ?? 19} indicadores activos)`}
                            </span>
                          </div>
                        )
                      })}
                    </div>
                  )}

                  {sandboxTools.length > 0 && (
                    <div className="mb-2.5 flex flex-wrap gap-2">
                      {sandboxTools.map((sb, sbIdx) => {
                        const toolName = sb.tool || sb.name
                        const label =
                          toolName === "run_sandbox_code"
                            ? `MCP Sandbox: Ejecutó script Python${sb.execution_time_ms ? ` (${sb.execution_time_ms}ms)` : ""}`
                            : toolName === "control_sandbox_ui"
                              ? "MCP Sandbox: Actualizó panel UI"
                              : toolName === "list_sandbox_templates"
                                ? "MCP Sandbox: Consultó plantillas"
                                : toolName === "list_sandbox_libraries"
                                  ? `MCP Sandbox: Abrió menú de librerías${sb.installed_count !== undefined ? ` (${sb.installed_count}/${sb.total_count})` : ""}`
                                  : toolName === "prepare_backtest_dataset"
                                    ? `MCP Backtest Data: ${sb.candles_count ? `${Number(sb.candles_count).toLocaleString()} velas` : "Dataset preparado"}${sb.days_covered ? ` (${sb.days_covered}d · ${String(sb.provider || "").toUpperCase()} · ${sb.symbol || ""} ${sb.interval || ""})` : ""}`
                                    : "MCP Sandbox: Inspeccionó estado"
                        return (
                          <div
                            key={sbIdx}
                            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 text-[10.5px] font-mono shadow-[0_0_8px_rgba(16,185,129,0.1)]"
                          >
                            <Terminal className="w-3.5 h-3.5 text-[#00f5c4]" />
                            <span>{label}</span>
                          </div>
                        )
                      })}
                    </div>
                  )}

                  {sources.length > 0 && (
                    <div className="mb-2.5 rounded-lg border border-cyan-500/25 bg-[#071218]/70 p-2.5 shadow-[0_0_10px_rgba(34,211,238,0.08)]">
                      <div className="flex items-center gap-1.5 mb-2 text-[10px] font-mono font-bold uppercase tracking-wider text-cyan-300">
                        <Globe className="w-3.5 h-3.5" />
                        <span>
                          Fuentes{typeLabel ? ` · ${typeLabel}` : " de la web"}{lastWebQuery ? ` · ${lastWebQuery}` : ""}
                        </span>
                        {lastProvider && (
                          <span className="ml-auto shrink-0 text-[9px] font-mono font-normal normal-case tracking-normal text-cyan-500/60">
                            vía {lastProvider}
                          </span>
                        )}
                      </div>
                      <div className="flex flex-col gap-1">
                        {sources.map((s, i) => (
                          <a
                            key={i}
                            href={s.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="group flex items-center gap-2 text-[11px] font-sans px-1.5 py-1 rounded-md hover:bg-cyan-500/10 transition-colors"
                          >
                            <span className="flex-shrink-0 w-4 h-4 grid place-items-center rounded bg-cyan-500/15 border border-cyan-500/30 text-cyan-300 text-[9px] font-mono font-bold">
                              {i + 1}
                            </span>
                            <span className="truncate text-slate-200 group-hover:text-cyan-200 max-w-[62%]">
                              {s.title || getHost(s.url)}
                            </span>
                            <span className="text-slate-500 truncate">{getHost(s.url)}</span>
                            <ExternalLink className="w-3 h-3 ml-auto text-slate-500 group-hover:text-cyan-300 flex-shrink-0" />
                          </a>
                        ))}
                      </div>
                    </div>
                  )}

                  {pages.length > 0 && (
                    <div className="mb-2.5 rounded-lg border border-emerald-500/25 bg-[#061510]/80 p-2.5 shadow-[0_0_10px_rgba(16,185,129,0.08)]">
                      <div className="flex items-center gap-1.5 mb-2 text-[10px] font-mono font-bold uppercase tracking-wider text-emerald-300">
                        <BookOpen className="w-3.5 h-3.5" />
                        <span>
                          Lectura profunda · {pages.length} {pages.length === 1 ? "página inspeccionada" : "páginas inspeccionadas"}
                        </span>
                      </div>
                      <div className="flex flex-col gap-1.5">
                        {pages.map((p, i) => (
                          <a
                            key={i}
                            href={p.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="group flex items-center gap-2 text-[11px] font-sans px-2 py-1.5 rounded-md hover:bg-emerald-500/10 transition-colors border border-emerald-500/15 bg-black/25"
                          >
                            <span className="flex-shrink-0 w-4 h-4 grid place-items-center rounded bg-emerald-500/15 border border-emerald-500/30 text-emerald-300 text-[9px] font-mono font-bold">
                              {i + 1}
                            </span>
                            <div className="flex flex-col min-w-0 max-w-[70%]">
                              <span className="truncate text-slate-100 group-hover:text-emerald-200 font-medium text-[11.5px]">
                                {p.title || getHost(p.url)}
                              </span>
                              <div className="flex items-center gap-1.5 text-[10px] font-mono text-slate-400">
                                <span className="text-emerald-400/80">{getHost(p.url)}</span>
                                {p.subpath && (
                                  <>
                                    <span className="text-slate-600">→</span>
                                    <span className="text-cyan-300 px-1 py-0.5 rounded bg-cyan-950/60 border border-cyan-800/40">
                                      {p.subpath}
                                    </span>
                                  </>
                                )}
                              </div>
                            </div>
                            <div className="ml-auto flex items-center gap-2 flex-shrink-0">
                              {p.word_count > 0 && (
                                <span className="text-[9.5px] font-mono px-1.5 py-0.5 rounded bg-emerald-950/50 text-emerald-400 border border-emerald-800/30">
                                  {p.word_count.toLocaleString()} palabras
                                </span>
                              )}
                              <ExternalLink className="w-3 h-3 text-slate-500 group-hover:text-emerald-300" />
                            </div>
                          </a>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Tarjetas Cuantitativas de Trading Setup (Woody Agent v3.0) */}
                  {setups.length > 0 && (
                    <div className="mb-3 flex flex-col gap-2.5">
                      {setups.map((st, i) => {
                        const s = st.setup || {}
                        const isLong = String(s.direction || "").toUpperCase() === "LONG"
                        const entry = Number(s.entry_price || 0)
                        const sl = Number(s.stop_loss || 0)
                        const tp = Number(s.take_profit || 0)
                        const risk = Math.abs(entry - sl)
                        const reward = Math.abs(tp - entry)
                        const rr = risk > 0 ? (reward / risk).toFixed(2) : "N/A"
                        const riskPct = entry > 0 ? ((risk / entry) * 100).toFixed(2) : "0"
                        const rewardPct = entry > 0 ? ((reward / entry) * 100).toFixed(2) : "0"
                        const marketLabel = s.market === "crypto_perp" ? "PERP" : s.market === "stock" ? "STOCK" : "SPOT"

                        return (
                          <div
                            key={i}
                            className={`rounded-xl border p-3.5 backdrop-blur-md transition-all shadow-lg ${isLong
                              ? "bg-[#061914]/85 border-emerald-500/40 shadow-[0_0_20px_rgba(16,185,129,0.12)]"
                              : "bg-[#1f0a0c]/85 border-rose-500/40 shadow-[0_0_20px_rgba(244,63,94,0.12)]"
                              }`}
                          >
                            {/* Header del Setup */}
                            <div className="flex items-center justify-between pb-2 mb-2.5 border-b border-slate-700/40">
                              <div className="flex items-center gap-2">
                                <span
                                  className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full font-mono text-[10.5px] font-bold tracking-wider ${isLong
                                    ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/50 shadow-[0_0_8px_rgba(16,185,129,0.3)]"
                                    : "bg-rose-500/20 text-rose-300 border border-rose-500/50 shadow-[0_0_8px_rgba(244,63,94,0.3)]"
                                    }`}
                                >
                                  {isLong ? <TrendingUp className="w-3.5 h-3.5" /> : <TrendingDown className="w-3.5 h-3.5" />}
                                  SETUP {s.direction || "TRADE"}
                                </span>
                                <span className="font-mono text-xs font-bold text-slate-100">{s.symbol}</span>
                                <span className="font-mono text-[9.5px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">
                                  {marketLabel} · {s.timeframe || "15m"}
                                </span>
                              </div>
                              <div className="flex items-center gap-1.5">
                                <span className="text-[10px] font-mono text-slate-400">R:R</span>
                                <span
                                  className={`text-xs font-mono font-bold px-2 py-0.5 rounded ${Number(rr) >= 2.0
                                    ? "bg-[#00f5c4]/15 text-[#00f5c4] border border-[#00f5c4]/40"
                                    : "bg-amber-500/15 text-amber-300 border border-amber-500/30"
                                    }`}
                                >
                                  1 : {rr}
                                </span>
                              </div>
                            </div>

                            {/* Grid de Métricas Cuantitativas */}
                            <div className="grid grid-cols-3 gap-2 py-1">
                              <div className="flex flex-col p-2 rounded-lg bg-black/30 border border-slate-800/80">
                                <span className="text-[9.5px] font-mono uppercase text-slate-400 tracking-wider">Entrada Ref</span>
                                <span className="text-[13px] font-mono font-bold text-slate-100 mt-0.5">${entry.toLocaleString()}</span>
                                <span className="text-[9px] font-mono text-slate-500">Nivel de Ejecución</span>
                              </div>
                              <div className="flex flex-col p-2 rounded-lg bg-rose-950/20 border border-rose-800/30">
                                <span className="text-[9.5px] font-mono uppercase text-rose-300 tracking-wider">Stop Loss (Inv)</span>
                                <span className="text-[13px] font-mono font-bold text-rose-400 mt-0.5">${sl.toLocaleString()}</span>
                                <span className="text-[9px] font-mono text-rose-400/70">-{riskPct}% de riesgo</span>
                              </div>
                              <div className="flex flex-col p-2 rounded-lg bg-emerald-950/20 border border-emerald-800/30">
                                <span className="text-[9.5px] font-mono uppercase text-emerald-300 tracking-wider">Take Profit</span>
                                <span className="text-[13px] font-mono font-bold text-emerald-400 mt-0.5">${tp.toLocaleString()}</span>
                                <span className="text-[9px] font-mono text-emerald-400/70">+{rewardPct}% objetivo</span>
                              </div>
                            </div>

                            {/* Notas de confirmación técnica */}
                            {s.notes && (
                              <div className="mt-2 pt-2 border-t border-slate-800/60 text-[10.5px] font-sans text-slate-300 flex items-start gap-1.5">
                                <Target className="w-3.5 h-3.5 text-cyan-400 flex-shrink-0 mt-0.5" />
                                <span className="line-clamp-2">{s.notes}</span>
                              </div>
                            )}
                          </div>
                        )
                      })}
                    </div>
                  )}

                  {/* Matriz Visual de Subagentes MTF Concurrentes */}
                  {mtfTool && (
                    <div className="mb-3 rounded-xl border border-cyan-500/30 bg-[#06131c]/85 p-3 shadow-[0_0_15px_rgba(6,182,212,0.12)]">
                      <div className="flex items-center justify-between pb-2 mb-2 border-b border-cyan-500/20">
                        <div className="flex items-center gap-2">
                          <Layers className="w-3.5 h-3.5 text-cyan-400" />
                          <span className="text-[11px] font-mono font-bold uppercase tracking-wider text-cyan-300">
                            Subagentes MTF Concurrentes ({mtfTool.symbol} · {mtfTool.market?.toUpperCase()})
                          </span>
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="text-[10px] font-mono text-slate-400">Score Confluencia:</span>
                          <span
                            className={`text-xs font-mono font-bold px-2 py-0.5 rounded ${mtfTool.confluence_score >= 60
                              ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/40"
                              : mtfTool.confluence_score <= -30
                                ? "bg-rose-500/20 text-rose-300 border border-rose-500/40"
                                : "bg-amber-500/20 text-amber-300 border border-amber-500/40"
                              }`}
                          >
                            {mtfTool.confluence_score > 0 ? `+${mtfTool.confluence_score}` : mtfTool.confluence_score} / 100
                          </span>
                        </div>
                      </div>

                      {/* Badges de cada subagente por temporalidad */}
                      <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-6 gap-1.5 py-1">
                        {(mtfTool.evaluations || []).map((ev, i) => {
                          const isBull = ev.bias === "BULLISH"
                          const isBear = ev.bias === "BEARISH"
                          const isSqz = ev.squeezeState === "on"
                          const tfLabel = ev.timeframe === "1d" ? "Macro 1D" : ev.timeframe === "4h" ? "Estructura 4H" : ev.timeframe === "1h" ? "Filtro 1H" : ev.timeframe === "15m" ? "Táctico 15M" : ev.timeframe === "5m" ? "Micro 5M" : "Tape 1M"

                          return (
                            <div
                              key={i}
                              className={`flex flex-col p-1.5 rounded-lg border text-center transition-all ${isBull
                                ? "bg-emerald-950/25 border-emerald-500/30 text-emerald-300"
                                : isBear
                                  ? "bg-rose-950/25 border-rose-500/30 text-rose-300"
                                  : "bg-slate-900/40 border-slate-700/50 text-slate-300"
                                }`}
                            >
                              <div className="flex items-center justify-between text-[9px] font-mono text-slate-400 mb-0.5">
                                <span>{tfLabel}</span>
                                {isSqz && <span className="w-1.5 h-1.5 rounded-full bg-amber-400" title="Squeeze ON" />}
                              </div>
                              <span className="text-[11px] font-mono font-bold tracking-tight">
                                {ev.bias || "NEUTRAL"}
                              </span>
                              <span className="text-[9px] font-mono text-slate-400/80 mt-0.5">
                                Score: {ev.score > 0 ? `+${ev.score}` : ev.score}
                              </span>
                            </div>
                          )
                        })}
                      </div>

                      {/* Resumen / Alerta de divergencia */}
                      {mtfTool.conflicts && mtfTool.conflicts !== "Sin divergencias graves" && (
                        <div className="mt-2 pt-1.5 border-t border-cyan-500/15 flex items-center gap-1.5 text-[10px] font-mono text-amber-300/90">
                          <span className="w-1.5 h-1.5 rounded-full bg-amber-400" />
                          <span>Alerta de Divergencia: {mtfTool.conflicts}</span>
                        </div>
                      )}
                    </div>
                  )}
                </>
              )
            })()}

            {/* Pensamiento / Razonamiento interno desplegable */}
            {msg.thought && (
              <details className="mb-2.5 group">
                <summary className="cursor-pointer select-none text-[11px] font-mono text-slate-400 hover:text-[#00f5c4] flex items-center gap-2 py-1 px-2.5 rounded-lg bg-[#071218]/60 border border-slate-800/60 hover:border-emerald-500/30 transition-all w-fit">
                  <span className="text-[#00f5c4] text-[9px] group-open:rotate-90 transition-transform">▶</span>
                  <span className="font-semibold tracking-wide">Razonamiento del modelo</span>
                  <span className="text-[10px] text-slate-500">({msg.thought.length} chars)</span>
                </summary>
                <div className="mt-2 p-3.5 rounded-xl bg-[#040a0f]/80 border border-slate-800/80 text-slate-300 font-mono text-[11px] leading-relaxed max-h-56 overflow-y-auto overscroll-contain cyber-scrollbar whitespace-pre-wrap break-words">
                  {msg.thought}
                </div>
              </details>
            )}

            <div className="text-[15px] sm:text-[16px] font-sans leading-[1.7] text-slate-100 break-words tracking-[-0.01em]">
              <StreamingMarkdown text={msg.content} currentSymbol={symbol} currentInterval={intervalLabel} />
            </div>

            {/* Diagnóstico Cuantitativo con datos reales */}
            {msg.diagnostic && (
              <div className="mt-3.5">
                <DiagnosticCard diagnostic={msg.diagnostic} symbol={symbol} interval={interval} />
              </div>
            )}
          </div>
        )
      }), [messages, symbol, interval, intervalLabel, market, provider, loading, isTyping, onConfirmSwarm, onDeclineSwarm])}

      {/* Efecto de Escritura en Vivo: tipografía 100% idéntica al mensaje final
          para evitar cualquier salto de layout o temblor al completar la respuesta. */}
      {isTyping && typingText && (
        <div className="w-full my-2">
          <div className="flex items-center gap-2 mb-2 text-[10px] font-mono text-emerald-400 font-semibold tracking-wider">
            <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
            <span>WOODY ESTRATEGA · REDACTANDO</span>
          </div>
          <div className="text-[15px] sm:text-[16px] font-sans leading-[1.7] text-slate-100 break-words tracking-[-0.01em]">
            <StreamingMarkdown text={typingText} currentSymbol={symbol} currentInterval={intervalLabel} />
            <span className="inline-block w-1.5 h-4 ml-1.5 bg-[#00f5c4] rounded-sm animate-pulse align-middle select-none pointer-events-none" />
          </div>
        </div>
      )}

      {/* Indicador de Carga / Razonamiento en vivo */}
      {loading && !isTyping && (
        <AgentPanel
          statusLabel={streamingThought ? "PENSAMIENTO EN VIVO" : currentModelReasons ? "RAZONANDO" : "ANALIZANDO"}
          statusPulse
          subagentsRunning={subagentsRunning !== undefined ? subagentsRunning : (loading && !isTyping)}
          steps={pipelineSteps}
          geoContext={geoContext}
        >
          <div className="flex items-center gap-4">
            <div className="skynet-ring flex-shrink-0">
              <div className="ring ring-1" />
              <div className="ring ring-2" />
              <div className="ring ring-3" />
              <div className="core" />
              <div className="scan-line" />
            </div>
            <div className="flex-1 min-w-0">
              {streamingThought ? (
                <div
                  ref={thoughtBoxRef}
                  className="text-xs sm:text-[13px] font-mono leading-relaxed text-slate-200 max-h-48 sm:max-h-56 overflow-y-auto overscroll-contain cyber-scrollbar pr-2 whitespace-pre-wrap break-words"
                >
                  <span className="text-[#00f5c4] font-bold mr-2 select-none animate-pulse">›</span>
                  <span>{streamingThought}</span>
                  <span className="inline-block w-1.5 h-3.5 ml-1 bg-[#00f5c4] animate-pulse align-middle" />
                </div>
              ) : (
                <ProcessingStatus symbol={symbol} subagentsRunning={subagentsRunning} />
              )}
            </div>
          </div>
        </AgentPanel>
      )}
    </div>
  )
}
