"use client"

import { useState, useEffect, useRef, useMemo } from "react"
import { useVoiceTTS } from "../VoiceTTS"
import {
  createChatSession,
  deleteChatSession,
  fetchChatModels,
  fetchChatState,
  importLegacyChatState,
  openChatStream,
  saveChatMessage,
  updateChatPreferences,
  updateChatWelcomeMessage,
} from "@/services/api/chatApi"
import { getStockDataProvider } from "@/services/api/tradingApi"

const ACTIVE_SESSION_STORAGE_KEY = "trading_active_session_id"

export const INTERVAL_LABELS = {
  "1m": "1 minuto",
  "5m": "5 minutos",
  "15m": "15 minutos",
  "1h": "1 hora",
  "6h": "6 horas",
  "4h": "4 horas",
  "1d": "1 día",
}

export const DEFAULT_AGENT_STATUSES = {
  "1d": "idle",
  "4h": "idle",
  "1h": "idle",
  "15m": "idle",
  "1m": "idle",
  web: "idle",
  prime: "idle",
}

export const DEFAULT_AGENT_MODELS = {
  "1d": "nvidia-nemotron-super-vl",
  "4h": "nvidia-nemotron-super-vl",
  "1h": "nvidia-nemotron-super-vl",
  "15m": "nvidia-nemotron",
  "1m": "nvidia-nemotron",
  web: "nvidia-nemotron-super-vl",
  prime: "nvidia-nemotron-super-vl",
}

const DEFINITIONAL_QUESTION_RE =
  /^(qu[eé]\s+es|c[oó]mo\s+funciona|c[oó]mo\s+se\s+(calcula|usa|lee)|what\s+is|how\s+does|explain|expl[ií]came)\b/i

const EXPLICIT_SWARM_RE =
  /\b(enjambre|swarm|subagentes?|multiagente|multitemporal|mtf|en\s+paralelo|paralelo|an[aá]lisis\s+profundo|analisis\s+profundo|deep\s+analysis|audita|auditor[ií]a|backtest(?:ing)?)\b/i

const MARKET_ANALYSIS_RE =
  /\b(anali[zs](?:a|ar|is)?|an[aá]lisis|analy[sz](?:e|is)|evalua|eval[uú]a|escenario|setup|trade|opera(?:r|ci[oó]n)?|entradas?|salidas?|stop\s*loss|take\s*profit|acumulaci[oó]n(?:es)?|order\s*blocks?|fvgs?|fair\s*value\s*gaps?|liquidez|order\s*flow|squeeze|confluencia|reporte|predicci[oó]n|pron[oó]stico|comprar\s+o\s+vender|long\s+o\s+short|qu[eé]\s+ves\s+en|c[oó]mo\s+ves\s+(?:el|la|al))\b/i

/**
 * Determina si un mensaje solicita un análisis de mercado que amerita pedir
 * confirmación antes de activar el enjambre multiagente asimétrico.
 */
export function isDeepAnalysisPrompt(prompt, meta = null) {
  const cleaned = typeof prompt === "string" ? prompt.trim() : ""
  if (cleaned.length < 4 && !meta) return false

  if (EXPLICIT_SWARM_RE.test(cleaned)) {
    // Si pide explícitamente usar el sandbox sin pedir el enjambre, dejar pasar directo al MCP Sandbox
    if (/\bsandbox\b/i.test(cleaned) && !/\b(enjambre|swarm|subagentes?|multiagente|en\s+paralelo|paralelo)\b/i.test(cleaned)) {
      return false
    }
    return true
  }

  // Preguntas puramente conceptuales ("qué es un order block?") no requieren enjambre
  if (DEFINITIONAL_QUESTION_RE.test(cleaned)) return false

  if (meta && typeof meta === "object" && meta.category) {
    return true
  }

  // Peticiones directas para manipular el sandbox van directo al agente sin gate de enjambre
  if (/\bsandbox\b/i.test(cleaned)) return false

  return MARKET_ANALYSIS_RE.test(cleaned)
}

const STREAM_TRUNCATION_WARNING_RE =
  /(l[ií]mite de tokens del modelo|interrumpi[oó] antes de completar la respuesta|cerr[oó] antes de completar la respuesta)/i

/**
 * Extrae eventos SSE `data: {...}` de un buffer acumulado.
 * Con `flush: true` procesa también el bloque residual al cerrarse el stream.
 */
export function extractSseEventsFromBuffer(buffer, { flush = false } = {}) {
  const raw = typeof buffer === "string" ? buffer : ""
  const blocks = raw.split("\n\n")
  const remainder = flush ? "" : (blocks.pop() || "")
  const events = []

  for (const block of blocks) {
    if (!block) continue
    const lines = block.split("\n")
    for (const line of lines) {
      const trimmedLine = line.trim()
      if (!trimmedLine.startsWith("data: ")) continue
      const jsonStr = trimmedLine.slice(6).trim()
      if (!jsonStr || jsonStr === "[DONE]") continue
      try {
        events.push(JSON.parse(jsonStr))
      } catch {
        // Ignorar JSON parcial o malformado
      }
    }
  }

  return { events, remainder }
}

/**
 * Si el stream SSE terminó sin evento `done`, añade un aviso explícito al
 * contenido parcial salvo que el backend ya haya emitido una advertencia de corte.
 */
export function finalizeStreamContent(content, sawDone) {
  const text = typeof content === "string" ? content : ""
  if (!text || sawDone || STREAM_TRUNCATION_WARNING_RE.test(text)) {
    return text
  }
  return `${text}\n\n> ⚠️ La conexión con el servidor se cerró antes de completar la respuesta.`
}

/**
 * Custom hook que centraliza toda la lógica de estado, sesiones,
 * streaming, telemetría y llamadas al backend para el agente Woody.
 */
export function useChatSession({
  symbol,
  datos,
  interval = "15m",
  market = "crypto",
  provider = "coinbase",
  onAnalysisChange,
  isOpen,
  geoContext,
  sandboxStateRef,
  onSandboxAction,
  onSetupParamsUpdated,
}) {
  const [sessions, setSessions] = useState([])
  const [activeSessionId, setActiveSessionId] = useState(null)
  const [messages, setMessages] = useState([])
  // NOTA: el texto del campo de entrada vive LOCALMENTE en ChatCommandBar (no
  // aqui) para que cada tecla NO re-renderice toda la ventana del chat. Solo se
  // recibe ya el texto completo cuando sendMessage es invocado al enviar.
  const [loading, setLoading] = useState(false)
  const [models, setModels] = useState([])
  const [selectedModel, setSelectedModelState] = useState("nvidia-nemotron")
  const [agentModels, setAgentModelsState] = useState(DEFAULT_AGENT_MODELS)
  const [chatReady, setChatReady] = useState(false)
  const [isSidebarOpen, setIsSidebarOpen] = useState(false)
  // Habilidad de busqueda web (DuckDuckGo). Persistente entre sesiones; solo
  // afecta el payload y el estado del boton (no la estructura renderizada).
  const [webSearchEnabled, setWebSearchEnabledState] = useState(false)
  // Enjambre multiagente (5 especialistas MTF + WEB). Persistente entre
  // sesiones: cuando está ACTIVO, los prompts de análisis profundo ejecutan el
  // enjambre automáticamente (swarm_decision=confirmed) sin tarjeta de
  // confirmación; cuando está INACTIVO se envían como declinados y el enjambre
  // nunca se lanza.
  const [swarmEnabled, setSwarmEnabledState] = useState(false)
  const [typingText, setTypingText] = useState("")
  const [isTyping, setIsTyping] = useState(false)
  const [streamingThought, setStreamingThought] = useState("")
  const [subagentsRunning, setSubagentsRunning] = useState(false)
  const [isThinking, setIsThinking] = useState(false)
  const [agentStatuses, setAgentStatuses] = useState(DEFAULT_AGENT_STATUSES)
  // Último detalle de error por agente (ej. "Sin datos disponibles", "timeout"):
  // se muestra en el tooltip de la barra ENJAMBRE para explicar el fallo.
  const [agentDetails, setAgentDetails] = useState({})

  const transitionRunningAgents = (nextStatus, { forcePrime = false } = {}) => {
    setAgentStatuses((prev) => {
      const next = { ...prev }
      Object.keys(next).forEach((k) => {
        if (next[k] === "running") next[k] = nextStatus
      })
      if (forcePrime && next.prime !== "done") next.prime = nextStatus
      return next
    })
  }

  // ── Swarm Confirmation Gate ──
  // Cuando el usuario envía un prompt que parece requerir análisis profundo,
  // se pausa el envío y se muestra una tarjeta de confirmación en el chat.
  // Solo si el usuario confirma se re-envía con confirmed_swarm: true.
  const [pendingSwarmPrompt, setPendingSwarmPrompt] = useState(null)
  const [pendingSwarmMeta, setPendingSwarmMeta] = useState(null)
  const pendingSwarmSaveRef = useRef(null)

  const typingRef = useRef(null)
  const abortRef = useRef(null)
  const streamRafRef = useRef(null)
  const activeModelRef = useRef(null)
  const inputRef = useRef(null)
  const chatContainerRef = useRef(null)
  const isAutoScrollPausedRef = useRef(false)
  const { ttsEnabled, toggle: toggleTTS, playResponse } = useVoiceTTS()

  // Telemetría en vivo del libro de órdenes y diagnóstico cuantitativo
  // Se alimenta directamente de los indicadores de `datos`
  const marketTelemetry = useMemo(() => {
    const buy = datos?.buySignals || 0
    const sell = datos?.sellSignals || 0
    const neutral = datos?.neutralSignals || 0
    const emDash = "\u2014"
    const num = (v) => (v != null && Number.isFinite(Number(v)) ? Number(v) : null)

    // VOLUMEN COMPRADOR REAL: proviene del backend (profundidad del libro de
    // ordenes de Coinbase/Binance, o proxy de volumen de velas). Si no llega un
    // numero real se muestra "---"; nunca se inventa un porcentaje ni se vende
    // un conteo de senales como si fuera volumen.
    const realBuyerPercent = datos?.buyerPercent
    const hasBuyerPercent = realBuyerPercent != null && Number.isFinite(Number(realBuyerPercent))
    const buyerPercent = hasBuyerPercent
      ? Number(realBuyerPercent).toFixed(1) + "%"
      : emDash

    // Tendencia derivada honestamente del conteo de senales reales del backend.
    let trendLabel = "RANGO NEUTRAL"
    if (buy > sell + 2) {
      trendLabel = "ALCISTA FUERTE"
    } else if (buy > sell) {
      trendLabel = "ALCISTA LEVE"
    } else if (sell > buy + 2) {
      trendLabel = "BAJISTA FUERTE"
    } else if (sell > buy) {
      trendLabel = "BAJISTA LEVE"
    }

    // RSI (14): solo valor real. Sin dato no se inventa numero ni se clasifica.
    const rsiNum = num(datos?.rsi)
    const rsiVal = rsiNum != null ? rsiNum.toFixed(2) : emDash
    let rsiBadge = "SIN DATO"
    let rsiSubtitle = "\u25CF Sin RSI"
    if (rsiNum != null) {
      if (rsiNum < 30) {
        rsiBadge = "SOBREVENTA"
        rsiSubtitle = "\u25B2 Sobreventa"
      } else if (rsiNum < 40) {
        rsiBadge = "ZONA BAJA"
        rsiSubtitle = "\u25CF Zona baja"
      } else if (rsiNum > 70) {
        rsiBadge = "SOBRECOMPRA"
        rsiSubtitle = "\u25BC Sobrecompra"
      } else if (rsiNum > 60) {
        rsiBadge = "ZONA ALTA"
        rsiSubtitle = "\u25CF Zona alta"
      } else {
        rsiBadge = "EQUILIBRIO"
        rsiSubtitle = "\u25CF Neutral"
      }
    }

    // SOPORTE CLAVE: usa el nivel pivote S1 REAL del backend. No se fabrica un
    // soporte restando un porcentaje al precio (eso era un valor inventado).
    const s1Num = num(datos?.s1)
    const supportValue = s1Num != null
      ? "$" + (s1Num < 1
        ? s1Num.toFixed(4)
        : s1Num.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }))
      : emDash
    const supportBadge = s1Num != null ? "S1 PIVOTE" : "SIN DATO"
    const supportSubtitle = s1Num != null ? "Nivel pivote real" : emDash

    // ADX: solo valor real; la fortaleza se clasifica a partir de el.
    const adxNum = num(datos?.adx)
    const adxVal = adxNum != null ? adxNum.toFixed(2) : emDash
    const adxBadge = adxNum == null ? "SIN DATO" : adxNum >= 25 ? "DEFINIDA" : "CONSOLIDACIÓN"
    const adxSubtitle = adxNum == null ? emDash : adxNum >= 25 ? "Tendencia definida" : "Lateral"

    // MACD histograma: solo valor real; el signo define expansion/contraccion.
    const macdNum = num(datos?.macdHistogram)
    const macdVal = macdNum != null ? macdNum.toFixed(2) : emDash
    const macdBadge = macdNum == null ? "SIN DATO" : macdNum < 0 ? "CONTRACCIÓN" : "EXPANSIÓN"
    const macdSubtitle = macdNum == null ? emDash : "Histograma"

    // Resumen: narracion acotada a lo que los datos realmente muestran. Sin
    // datos suficientes se declara la ausencia en lugar de inventar una tesis.
    let summary
    if (!datos || (rsiNum == null && !hasBuyerPercent && buy + sell + neutral === 0)) {
      summary = "Sin datos de mercado suficientes para un diagnóstico."
    } else if (buy > sell) {
      summary = `Flujo comprador predominante entre las señales activas${hasBuyerPercent ? ` (volumen comprador ${buyerPercent})` : ""}. RSI ${rsiVal}, ADX ${adxVal}.`
    } else if (sell > buy) {
      summary = `Presión vendedora predominante entre las señales activas. RSI ${rsiVal}, histograma MACD ${macdVal}.`
    } else {
      summary = `Equilibrio entre oferta y demanda en las señales. RSI ${rsiVal}, ADX ${adxVal}.`
    }

    return {
      buyerPercent,
      trendLabel,
      // Estado real del libro de órdenes: solo 'order_book' = vinculado al libro
      // real (Coinbase/Binance). volume_proxy/volume_profile/synthetic_profile
      // son proxies de volumen de velas, NO el libro real.
      orderBookLinked: datos?.orderBookSource === "order_book",
      orderBookSource: datos?.orderBookSource || null,
      diagnostic: {
        rsiValue: rsiVal,
        rsiBadge,
        rsiSubtitle,
        supportValue,
        supportBadge,
        supportSubtitle,
        adxValue: adxVal,
        adxBadge,
        adxSubtitle,
        macdValue: macdVal,
        macdBadge,
        macdSubtitle,
        summary,
      },
    }
  }, [datos])

  // Detección de scroll para pausar auto-scroll si el usuario sube a leer
  const handleScroll = () => {
    const container = chatContainerRef.current
    if (!container) return
    const isNearBottom = container.scrollHeight - container.scrollTop - container.clientHeight < 80
    isAutoScrollPausedRef.current = !isNearBottom
  }

  // Modelos disponibles
  useEffect(() => {
    async function fetchModels() {
      try {
        const data = await fetchChatModels()
        if (data) {
          setModels(data)
          if (!data.some((m) => m.key === selectedModel)) {
            setSelectedModelState("nvidia-nemotron")
          }
        }
      } catch (e) {
        setModels([
          { key: "nvidia-nemotron", name: "Nemotron 3 Nano Omni", provider: "NVIDIA", free: true, reasoning: true },
          { key: "nvidia-nemotron-super-vl", name: "Nemotron 3.5 Super VL 120B A12B", provider: "NVIDIA", free: true, reasoning: true },
          { key: "qwen4-35b-a3b", name: "Qwen4 35B A3B", provider: "Qwen", free: true, reasoning: false },
        ])
      }
    }
    fetchModels()
  }, [])

  const scrollChatToBottom = (behavior = "smooth") => {
    const container = chatContainerRef.current
    if (!container) return
    container.scrollTo({ top: container.scrollHeight, behavior })
  }

  // Anclaje directo al scrollHeight sin relanzar animaciones repetidas que provoquen vibración
  useEffect(() => {
    const container = chatContainerRef.current
    if (!container || isAutoScrollPausedRef.current) return
    container.scrollTop = container.scrollHeight
  }, [messages, typingText, streamingThought])

  useEffect(() => {
    return () => {
      if (typingRef.current) clearInterval(typingRef.current)
      // Aborta el stream SSE en vuelo al desmontar (navegar fuera del chat,
      // cerrar el terminal): sin esto el fetch sigue corriendo hasta terminar,
      // gastando cuota de NVIDIA/SerpApi y dejando lecturas sobre un componente
      // ya desmontado. El catch de sendMessage trata AbortError de forma limpia.
      abortRef.current?.abort()
    }
  }, [])

  // Al abrir el chat (o cambiar de sesión): enfocar el input, reactivar el
  // auto-scroll y posicionar la conversación siempre hasta abajo.
  useEffect(() => {
    if (isOpen && !isSidebarOpen) {
      isAutoScrollPausedRef.current = false
      setTimeout(() => {
        inputRef.current?.focus()
        scrollChatToBottom("auto")
      }, 250)
    }
  }, [isOpen, activeSessionId, isSidebarOpen])

  // Devolver el foco al input cuando termina la respuesta: el usuario debe
  // poder escribir el siguiente mensaje sin volver a clicar en el campo. Se
  // dispara solo en la transición loading true -> false, para no robarle el
  // foco a un diálogo o a la barra lateral que estén abiertos en ese momento.
  const wasLoadingRef = useRef(false)
  useEffect(() => {
    const justFinished = wasLoadingRef.current && !loading
    wasLoadingRef.current = loading
    if (justFinished && isOpen && !isSidebarOpen) {
      inputRef.current?.focus()
    }
  }, [loading, isOpen, isSidebarOpen])

  // Load persisted chat state, importing legacy browser data once when present.
  useEffect(() => {
    let cancelled = false
    async function loadChatState() {
      try {
        let state = await fetchChatState()
        const savedSessions = localStorage.getItem("trading_terminal_sessions")
        const savedModel = localStorage.getItem("trading_terminal_model")
        const savedWebSearch = localStorage.getItem("trading_terminal_web_search")
        if (savedSessions || savedModel || savedWebSearch) {
          let legacySessions = []
          if (savedSessions) {
            try {
              const parsed = JSON.parse(savedSessions)
              if (Array.isArray(parsed)) legacySessions = parsed
            } catch (error) {
              console.error("Could not parse legacy chat history.", error)
            }
          }
          state = await importLegacyChatState({
            sessions: legacySessions,
            selected_model: savedModel,
            web_search_enabled: savedWebSearch === null ? undefined : savedWebSearch === "true",
          })
          localStorage.removeItem("trading_terminal_sessions")
          localStorage.removeItem("trading_terminal_model")
          localStorage.removeItem("trading_terminal_web_search")
        }

        if (state.sessions.length === 0) {
          const intervalLabel = INTERVAL_LABELS[interval] || interval
          const welcomeMessage = {
            role: "assistant",
            content: `¡Hola! ¿En qué puedo asistirte con el análisis del mercado de **${symbol}** en el timeframe de **${intervalLabel}**?`,
            timestamp: Date.now(),
            model: state.selected_model,
            diagnostic: marketTelemetry.diagnostic,
          }
          await createChatSession({
            symbol,
            market,
            interval,
            initial_message: welcomeMessage,
            only_if_empty: true,
          })
          state = await fetchChatState()
        }

        if (cancelled) return
        setSelectedModelState(state.selected_model || "nvidia-nemotron")
        setAgentModelsState({ ...DEFAULT_AGENT_MODELS, ...(state.agent_models || {}) })
        setWebSearchEnabledState(Boolean(state.web_search_enabled))
        setSwarmEnabledState(Boolean(state.swarm_enabled))
        setSessions(state.sessions)
        let savedSessionId = null
        try {
          savedSessionId = localStorage.getItem(ACTIVE_SESSION_STORAGE_KEY)
        } catch {
          // localStorage no disponible
        }
        const matchedSession =
          state.sessions.find((s) => s.id === savedSessionId) || state.sessions[0]
        setActiveSessionId(matchedSession.id)
        setMessages(matchedSession.messages || [])
        setChatReady(true)
      } catch (error) {
        console.error("Failed to load chat state from the API.", error)
        if (!cancelled) {
          setMessages([{
            role: "assistant",
            content: `! ERROR: No se pudo cargar el historial del chat desde el servidor. ${error.message}`,
            timestamp: Date.now(),
            isError: true,
          }])
        }
      }
    }
    loadChatState()
    return () => { cancelled = true }
  }, [])

  // Sincronizar el diagnostico y el modelo en el mensaje de bienvenida cuando
  // cambian el simbolo / timeframe / modelo. Deliberadamente NO depende de
  // `datos`: el socket emite cada ~1.5s y cada emision crearia un array nuevo
  // de `messages`, lo que (a) invalida la memoizacion de ChatMessageList y
  // re-parsea el markdown de TODA la conversacion y (b) reserializa la sesión.
  // Esa cascada de fondo es la que hace que tipear se
  // "pegue". El greeting muestra el diagnostico real del ultimo cambio de
  // contexto (snapshot valido, no un dato inventado).
  useEffect(() => {
    setMessages((prev) => {
      if (prev.length === 0) return prev
      const first = prev[0]
      if (first.role === "assistant" && first.diagnostic) {
        const intervalLabel = INTERVAL_LABELS[interval] || interval
        const updatedFirst = {
          ...first,
          content: `¡Hola! ¿En qué puedo asistirte con el análisis del mercado de **${symbol}** en el timeframe de **${intervalLabel}**?`,
          model: selectedModel,
          diagnostic: marketTelemetry.diagnostic,
        }
        return [updatedFirst, ...prev.slice(1)]
      }
      return prev
    })
    if (activeSessionId) {
      const welcome = messages[0]
      if (welcome?.role === "assistant" && welcome.diagnostic) {
        updateChatWelcomeMessage(activeSessionId, {
          ...welcome,
          content: `¡Hola! ¿En qué puedo asistirte con el análisis del mercado de **${symbol}** en el timeframe de **${INTERVAL_LABELS[interval] || interval}**?`,
          model: selectedModel,
          diagnostic: marketTelemetry.diagnostic,
        }).catch((error) => {
          console.error("Could not save updated chat welcome message.", error)
          setMessages((prev) => [...prev, {
            role: "assistant",
            content: `! ERROR: No se pudo guardar el contexto de bienvenida. ${error.message}`,
            timestamp: Date.now(),
            isError: true,
          }])
        })
      }
    }
  }, [symbol, interval, selectedModel])

  useEffect(() => {
    if (!activeSessionId) return
    try {
      localStorage.setItem(ACTIVE_SESSION_STORAGE_KEY, String(activeSessionId))
    } catch {
      // localStorage no disponible
    }
  }, [activeSessionId])

  useEffect(() => {
    if (activeSessionId) {
      setSessions((prev) =>
        prev.map((s) => (s.id === activeSessionId ? { ...s, messages: messages } : s))
      )
    }
  }, [messages])

  useEffect(() => {
    onAnalysisChange?.(loading || isTyping)
  }, [loading, isTyping, onAnalysisChange])

  // Cancela cualquier stream en vuelo y limpia el estado de generación, para que
  // al crear/cambiar de sesión la respuesta pendiente no se anexee a la nueva
  // (sendMessage agrega el mensaje final al estado actual al terminar) y no
  // siga consumiendo cuota. El catch de AbortError no agrega nada si no hubo stall.
  const cancelInFlight = () => {
    if (streamRafRef.current != null) {
      cancelAnimationFrame(streamRafRef.current)
      streamRafRef.current = null
    }
    abortRef.current?.abort()
    abortRef.current = null
    setLoading(false)
    setIsThinking(false)
    setIsTyping(false)
    setTypingText("")
    setStreamingThought("")
    setSubagentsRunning(false)
    setAgentStatuses(DEFAULT_AGENT_STATUSES)
    setPendingSwarmPrompt(null)
    setPendingSwarmMeta(null)
    pendingSwarmSaveRef.current = null
  }

  // Crear nueva sesión con el saludo inicial estilizado y datos actualizados
  const createNewSession = async () => {
    if (!chatReady) return
    cancelInFlight()
    const intervalLabel = INTERVAL_LABELS[interval] || interval

    const initialWelcomeMessage = {
      role: "assistant",
      content: `¡Hola! ¿En qué puedo asistirte con el análisis del mercado de **${symbol}** en el timeframe de **${intervalLabel}**?`,
      timestamp: Date.now(),
      model: selectedModel,
      diagnostic: marketTelemetry.diagnostic,
    }

    let created
    try {
      created = await createChatSession({
        title: `${symbol} Analysis`,
        symbol,
        market,
        interval,
        initial_message: initialWelcomeMessage,
      })
    } catch (error) {
      setMessages((prev) => [...prev, {
        role: "assistant",
        content: `! ERROR: No se pudo crear la sesión. ${error.message}`,
        timestamp: Date.now(),
        isError: true,
      }])
      return
    }
    const newSession = {
      id: created.id,
      title: `${symbol} Analysis`,
      messages: [initialWelcomeMessage],
      symbol,
      timestamp: Date.now(),
    }
    setSessions((prev) => [newSession, ...prev])
    setActiveSessionId(created.id)
    setMessages([initialWelcomeMessage])
    setIsSidebarOpen(false)
  }

  const switchSession = (id) => {
    cancelInFlight()
    const session = sessions.find((s) => s.id === id)
    if (session) {
      setActiveSessionId(id)
      setMessages(session.messages || [])
      setIsSidebarOpen(false)
    }
  }

  const deleteSession = async (e, id) => {
    e?.stopPropagation?.()
    try {
      await deleteChatSession(id)
    } catch (error) {
      setMessages((prev) => [...prev, {
        role: "assistant",
        content: `! ERROR: No se pudo eliminar la sesión. ${error.message}`,
        timestamp: Date.now(),
        isError: true,
      }])
      return
    }
    const filtered = sessions.filter((s) => s.id !== id)
    setSessions(filtered)
    if (activeSessionId === id) {
      if (filtered.length > 0) {
        switchSession(filtered[0].id)
      } else {
        await createNewSession()
      }
      // switchSession/createNewSession cierran el panel, pero al eliminar desde
      // el drawer el usuario espera seguir viendo la lista: lo reabrimos.
      setIsSidebarOpen(true)
    }
  }

  const deleteCurrentSession = async () => {
    if (!activeSessionId) return
    cancelInFlight()
    const idToDelete = activeSessionId
    try {
      await deleteChatSession(idToDelete)
    } catch (error) {
      setMessages((prev) => [...prev, {
        role: "assistant",
        content: `! ERROR: No se pudo eliminar la sesión. ${error.message}`,
        timestamp: Date.now(),
        isError: true,
      }])
      return
    }
    const filtered = sessions.filter((s) => s.id !== idToDelete)
    setSessions(filtered)
    if (filtered.length > 0) {
      const nextSession = filtered[0]
      setActiveSessionId(nextSession.id)
      setMessages(nextSession.messages || [])
    } else {
      await createNewSession()
    }
    setIsSidebarOpen(false)
  }

  const setSelectedModel = (model) => {
    const previousModel = selectedModel
    setSelectedModelState(model)
    updateChatPreferences({ selected_model: model }).catch((error) => {
      setSelectedModelState(previousModel)
      setMessages((prev) => [...prev, {
        role: "assistant",
        content: `! ERROR: No se pudo guardar el modelo seleccionado. ${error.message}`,
        timestamp: Date.now(),
        isError: true,
      }])
    })
  }

  const setAgentModels = (nextAgentModels) => {
    const previous = agentModels
    const merged = { ...DEFAULT_AGENT_MODELS, ...nextAgentModels }
    setAgentModelsState(merged)
    updateChatPreferences({ agent_models: merged }).catch((error) => {
      setAgentModelsState(previous)
      setMessages((prev) => [...prev, {
        role: "assistant",
        content: `! ERROR: No se pudieron guardar los modelos del enjambre. ${error.message}`,
        timestamp: Date.now(),
        isError: true,
      }])
    })
  }

  // Identidad del feed que se le envia al backend en cada request. Se guarda como
  // metadata de la respuesta para que al reconstruir el historial el agente sepa
  // de QUE exchange salio cada analisis previo: sin esa etiqueta, un numero tomado
  // de Coinbase se relanza como texto suelto y, tras cambiar a Binance, el modelo
  // lo presenta como si fuera el feed activo (mezcla de exchanges en la sesion).
  const activeFeed = {
    provider: market === "stock" ? getStockDataProvider(symbol) : provider,
    symbol,
    timeframe: interval,
  }

  const executeChatStream = async (trimmed, meta = null, { confirmedSwarm = false, skipUserAppend = false } = {}) => {
    const userMsg = {
      role: "user",
      content: trimmed,
      timestamp: Date.now(),
      meta: typeof meta === "object" && meta ? meta : null,
    }
    if (!skipUserAppend) {
      setMessages((prev) => [
        ...prev.filter((m) => m.type !== "swarm_confirmation"),
        userMsg,
      ])
    }
    setLoading(true)
    // Marca el modelo de la respuesta en curso: si el usuario interrumpe el
    // stream (stopGeneration), el mensaje parcial queda etiquetado correctamente.
    activeModelRef.current = selectedModel
    isAutoScrollPausedRef.current = false
    setTimeout(() => scrollChatToBottom(), 50)

    const controller = new AbortController()
    abortRef.current = controller

    // Watchdog de dos niveles:
    // 1) STALL_MS (90s): aborta si no llega ni un byte (red/servidor congelado).
    // 2) DATA_PROGRESS_STALL_MS (180s): aborta si solo llegan `: keepalive` sin
    //    ningún evento `data:` real (evita giro infinito si NVIDIA agota reintentos).
    let stalled = false
    let stallTimer = null
    let dataProgressTimer = null
    const STALL_MS = 90000
    const DATA_PROGRESS_STALL_MS = 180000
    const triggerStallAbort = () => {
      stalled = true
      controller.abort()
    }
    const resetStall = ({ hasDataEvent = false } = {}) => {
      if (stallTimer) clearTimeout(stallTimer)
      stallTimer = setTimeout(triggerStallAbort, STALL_MS)
      if (hasDataEvent || !dataProgressTimer) {
        if (dataProgressTimer) clearTimeout(dataProgressTimer)
        dataProgressTimer = setTimeout(triggerStallAbort, DATA_PROGRESS_STALL_MS)
      }
    }
    const clearStall = () => {
      if (stallTimer) {
        clearTimeout(stallTimer)
        stallTimer = null
      }
      if (dataProgressTimer) {
        clearTimeout(dataProgressTimer)
        dataProgressTimer = null
      }
    }
    let pacerActive = false
    let resolvePacerDrained = null

    setStreamingThought("")
    setIsThinking(true)
    setSubagentsRunning(confirmedSwarm)
    setAgentStatuses({
      "1d": confirmedSwarm ? "running" : "idle",
      "4h": confirmedSwarm ? "running" : "idle",
      "1h": confirmedSwarm ? "running" : "idle",
      "15m": confirmedSwarm ? "running" : "idle",
      "1m": confirmedSwarm ? "running" : "idle",
      web: "idle",
      prime: confirmedSwarm ? "idle" : "running",
    })
    setAgentDetails({})

    try {
      // Armamos el watchdog ANTES del fetch: sin esto, un backend colgado que
      // nunca devuelve cabeceras dejaría el `await` trabado indefinidamente
      // (el reader y su resetStall solo existen una vez recibida la Response).
      resetStall()
      if (!skipUserAppend) {
        await saveChatMessage(activeSessionId, userMsg)
      }
      const res = await openChatStream(
        {
          prompt: trimmed,
          session_id: activeSessionId,
          model: selectedModel,
          agent_models: agentModels,
          symbol: symbol,
          interval: interval,
          market: market,
          provider: activeFeed.provider,
          indicator_data: datos,
          geo_context: geoContext,
          sandbox_state: sandboxStateRef?.current || null,
          swarm_decision: confirmedSwarm ? "confirmed" : "declined",
          confirmed_swarm: confirmedSwarm,
          skip_swarm: !confirmedSwarm,
          enforce_backend_swarm_gate: true,
          meta: typeof meta === "object" && meta ? meta : null,
          stream: true,
        },
        controller.signal
      )

      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}))
        const errMsg = errJson.error || `Error ${res.status}`
        const errorMessage = {
          role: "assistant",
          content: `! ERROR: ${errMsg}`,
          timestamp: Date.now(),
          isError: true,
        }
        await saveChatMessage(activeSessionId, errorMessage)
        setMessages((prev) => [...prev, errorMessage])
        transitionRunningAgents("error", { forcePrime: true })
        setLoading(false)
        setIsThinking(false)
        return
      }

      // Procesar flujo Server-Sent Events (SSE) en tiempo real
      const reader = res.body.getReader()
      const decoder = new TextDecoder("utf-8")
      let buffer = ""
      let accumulatedThought = ""
      let accumulatedContent = ""
      let memoryMeta = []
      let clearedThinking = false
      let sawDone = false

      // Smooth Token Delivery Pacer:
      // Dosifica la revelación del texto a velocidad natural de lectura (estilo Claude / ChatGPT).
      // Evita explosiones de paquetes de red que se imprimen de golpe y previene temblores visuales.
      let targetContent = ""
      let displayedChars = 0
      let streamFinished = false
      pacerActive = true

      const pacerCompletionPromise = new Promise((resolve) => {
        resolvePacerDrained = resolve
      })

      const pacerTick = () => {
        if (!pacerActive) {
          resolvePacerDrained?.()
          return
        }

        const backlog = targetContent.length - displayedChars

        if (backlog > 0) {
          // - Si el backlog es pequeño (< 20 chars): 1 a 2 caracteres por frame (~60-120 cps, súper fluido)
          // - Si el backlog es mediano (20 a 60 chars): 2 a 3 caracteres por frame
          // - Si el backlog es grande (> 100 chars): acelera gradualmente sin dar brincos bruscos
          let step = 2
          if (backlog < 20) {
            step = 1
          } else if (backlog < 60) {
            step = 2
          } else if (backlog < 120) {
            step = Math.min(4, Math.ceil(backlog / 25))
          } else {
            step = Math.min(10, Math.ceil(backlog / 18))
          }

          if (streamFinished && backlog <= 25) {
            step = backlog // drena con elegancia los últimos caracteres al cerrar el stream
          }

          displayedChars = Math.min(targetContent.length, displayedChars + step)
          setTypingText(targetContent.slice(0, displayedChars))
        }

        if (streamFinished && displayedChars >= targetContent.length) {
          pacerActive = false
          resolvePacerDrained?.()
          return
        }

        streamRafRef.current = requestAnimationFrame(pacerTick)
      }

      // Arranca el loop del pacer de streaming suave
      streamRafRef.current = requestAnimationFrame(pacerTick)

      const processParsedEvent = (parsed) => {
        if (!parsed || typeof parsed !== "object") return false
        if (parsed.type === "thought" && parsed.chunk) {
          accumulatedThought += parsed.chunk
          setStreamingThought(accumulatedThought)
        } else if (parsed.type === "content" && parsed.chunk) {
          if (!clearedThinking) {
            clearedThinking = true
            setIsThinking(false)
          }
          setSubagentsRunning(false)
          setIsTyping(true)
          targetContent += parsed.chunk
          accumulatedContent += parsed.chunk
        } else if (parsed.type === "agent_status" && parsed.agent && parsed.status) {
          const key = String(parsed.agent).toLowerCase()
          setAgentStatuses((prev) => ({
            ...prev,
            [key]: parsed.status,
          }))
          if (parsed.detail) {
            setAgentDetails((prev) => ({ ...prev, [key]: String(parsed.detail) }))
          } else {
            setAgentDetails((prev) => {
              if (!(key in prev)) return prev
              const next = { ...prev }
              delete next[key]
              return next
            })
          }
        } else if (parsed.type === "swarm_handoff") {
          memoryMeta.push({ ...parsed, tool: "swarm_handoff", name: "swarm_handoff" })
          setAgentStatuses((prev) => {
            const next = { ...prev }
            ;(parsed.specialists_failed || []).forEach((tf) => {
              const k = String(tf).toLowerCase()
              if (k in next) next[k] = "error"
            })
            ;(parsed.specialists_completed || []).forEach((tf) => {
              const k = String(tf).toLowerCase()
              if (k in next && next[k] !== "error") next[k] = "done"
            })
            if (parsed.web_enabled) {
              if (parsed.web_error) next.web = "error"
              else if (parsed.web_completed) next.web = "done"
            }
            return next
          })
          if (parsed.web_error) {
            setAgentDetails((prev) => ({ ...prev, web: String(parsed.web_error) }))
          }
        } else if (parsed.type === "swarm_confirmation_required") {
          streamFinished = true
          sawDone = true
          setPendingSwarmPrompt(trimmed)
          setPendingSwarmMeta(meta)
          setMessages((prev) => [
            ...prev.filter((m) => m.type !== "swarm_confirmation"),
            {
              role: "assistant",
              type: "swarm_confirmation",
              content: "",
              timestamp: Date.now(),
            },
          ])
          setLoading(false)
          setIsThinking(false)
          setSubagentsRunning(false)
          setAgentStatuses(DEFAULT_AGENT_STATUSES)
          setAgentDetails({})
          return true
        } else if (parsed.type === "tool") {
          memoryMeta.push(parsed)
        } else if (
          parsed.type === "sandbox_action" ||
          parsed.type === "sandbox_agent_start" ||
          parsed.type === "sandbox_focus_file" ||
          parsed.type === "sandbox_code_delta" ||
          parsed.type === "sandbox_exec_start" ||
          parsed.type === "sandbox_output_delta"
        ) {
          onSandboxAction?.(parsed)
        } else if (parsed.type === "setup_params_updated") {
          if (parsed.profile) {
            onSetupParamsUpdated?.(parsed.profile)
          }
        } else if (parsed.type === "session_renamed") {
          setSessions((prev) => prev.map((session) =>
            session.id === parsed.session_id
              ? { ...session, title: parsed.title }
              : session
          ))
        } else if (parsed.type === "done") {
          sawDone = true
          setSubagentsRunning(false)
          if (parsed.memory_accessed) {
            memoryMeta = parsed.memory_accessed
          }
        } else if (parsed.type === "error") {
          setSubagentsRunning(false)
          throw new Error(parsed.error || "Error en streaming")
        }
        return false
      }

      resetStall()
      while (true) {
        const { done, value } = await reader.read()
        if (done) {
          buffer += decoder.decode()
          const flushed = extractSseEventsFromBuffer(buffer, { flush: true })
          buffer = flushed.remainder
          for (const parsed of flushed.events) {
            if (processParsedEvent(parsed)) return
          }
          break
        }
        buffer += decoder.decode(value, { stream: true })
        const extracted = extractSseEventsFromBuffer(buffer, { flush: false })
        buffer = extracted.remainder
        resetStall({ hasDataEvent: extracted.events.length > 0 })
        for (const parsed of extracted.events) {
          if (processParsedEvent(parsed)) return
        }
      }

      // La red finalizó; notificamos al pacer para que drene con suavidad antes de sellar
      streamFinished = true
      await pacerCompletionPromise

      if (streamRafRef.current != null) {
        cancelAnimationFrame(streamRafRef.current)
        streamRafRef.current = null
      }

      // Finalizar mensaje con el pensamiento y respuesta completas
      const hasMeta = Array.isArray(memoryMeta) && memoryMeta.length > 0
      if (accumulatedContent) {
        const finalContent = finalizeStreamContent(accumulatedContent, sawDone)
        const responseMessage = {
          role: "assistant",
          content: finalContent,
          thought: accumulatedThought || null,
          timestamp: Date.now(),
          model: selectedModel,
          memoryAccessed: hasMeta ? memoryMeta : null,
          ...activeFeed,
        }
        await saveChatMessage(activeSessionId, responseMessage)
        setMessages((prev) => [
          ...prev,
          responseMessage,
        ])
        playResponse(finalContent)
      } else if (!sawDone) {
        const errorMessage = {
          role: "assistant",
          content: "! ERROR DE CONEXIÓN: La conexión SSE se cerró antes de completar la respuesta.",
          thought: accumulatedThought || null,
          timestamp: Date.now(),
          isError: true,
        }
        await saveChatMessage(activeSessionId, errorMessage)
        setMessages((prev) => [...prev, errorMessage])
      } else if (hasMeta || accumulatedThought) {
        // El stream termino sin una respuesta final (p. ej. se agotaron las
        // rondas de herramientas o la busqueda no devolvio nada). Mostramos un
        // aviso amigable en vez de dejar la conversacion sin respuesta.
        const webUsed = memoryMeta.some((m) => m.tool === "web_search" || m.tool === "fetch_web_page" || m.name === "web_search" || m.name === "fetch_web_page")
        const fallback = webUsed
          ? "Busqué información actualizada pero no obtuve resultados concluyentes en este momento. Probá reformular la pregunta o intentá de nuevo en unos segundos."
          : "No pude generar una respuesta en esta ocasión. Intentá nuevamente."
        const responseMessage = {
          role: "assistant",
          content: fallback,
          thought: accumulatedThought || null,
          timestamp: Date.now(),
          model: selectedModel,
          memoryAccessed: hasMeta ? memoryMeta : null,
          ...activeFeed,
        }
        await saveChatMessage(activeSessionId, responseMessage)
        setMessages((prev) => [
          ...prev,
          responseMessage,
        ])
      }
      setTypingText("")
      setIsTyping(false)
      setStreamingThought("")
      setIsThinking(false)
      transitionRunningAgents(sawDone ? "done" : "error", { forcePrime: true })
    } catch (err) {
      pacerActive = false
      if (streamRafRef.current != null) {
        cancelAnimationFrame(streamRafRef.current)
        streamRafRef.current = null
      }
      resolvePacerDrained?.()
      if (err?.name === "AbortError") {
        if (stalled) {
          const errorMessage = {
            role: "assistant",
            content: "La búsqueda tardó demasiado y se interrumpió. Intentá de nuevo en unos segundos.",
            timestamp: Date.now(),
            isError: true,
          }
          saveChatMessage(activeSessionId, errorMessage).catch((saveError) => {
            console.error("Could not save chat timeout message.", saveError)
          })
          setMessages((prev) => [...prev, errorMessage])
          // El watchdog abortó el stream: los agentes que quedaron corriendo
          // nunca completaron, así que se marcan en ROJO en vez de dejarlos
          // en verde colgado.
          transitionRunningAgents("error", { forcePrime: true })
        }
        return
      }
      const errorMessage = {
        role: "assistant",
        content: `! ERROR DE CONEXIÓN: ${err?.message || "Servicio AI offline o no disponible."}`,
        timestamp: Date.now(),
        isError: true,
      }
      saveChatMessage(activeSessionId, errorMessage).catch((saveError) => {
        console.error("Could not save chat error message.", saveError)
      })
      setMessages((prev) => [...prev, errorMessage])
      transitionRunningAgents("error", { forcePrime: true })
    } finally {
      clearStall()
      if (abortRef.current === controller) abortRef.current = null
      setLoading(false)
      setIsThinking(false)
      setSubagentsRunning(false)
    }
  }

  const resolvePendingSwarm = async (confirmedSwarm) => {
    if (!pendingSwarmPrompt || loading || !chatReady || !activeSessionId) return
    const promptToRun = pendingSwarmPrompt
    const metaToRun = pendingSwarmMeta
    const savePromise = pendingSwarmSaveRef.current
    pendingSwarmSaveRef.current = null
    setPendingSwarmPrompt(null)
    setPendingSwarmMeta(null)
    setMessages((prev) => prev.filter((m) => m.type !== "swarm_confirmation"))
    if (savePromise) {
      await savePromise.catch(() => {})
    }
    await executeChatStream(promptToRun, metaToRun, {
      confirmedSwarm,
      skipUserAppend: true,
    })
  }

  const confirmSwarm = () => resolvePendingSwarm(true)

  const declineSwarm = () => resolvePendingSwarm(false)

  const sendMessage = async (customPrompt, meta = null) => {
    const textToSend = typeof customPrompt === "string" ? customPrompt : ""
    const trimmed = textToSend.trim()
    if (!trimmed || loading || !chatReady || !activeSessionId) return

    // Permitir responder yes/no por texto cuando hay una confirmación pendiente
    if (pendingSwarmPrompt && !meta) {
      if (/^(s[ií]|yes|dale|confirmo|ok|ejecuta|adelante)[!.]*$/i.test(trimmed)) {
        await confirmSwarm()
        return
      }
      if (/^(no|nel|cancelar|cancela|normal|sin\s+enjambre)[!.]*$/i.test(trimmed)) {
        await declineSwarm()
        return
      }
    }

    if (isDeepAnalysisPrompt(trimmed, meta)) {
      // El toggle ENJAMBRE (Quick Actions) es el control de activación:
      //  - ACTIVO: el enjambre se auto-confirma y se ejecuta al instante
      //    (swarm_decision=confirmed) sin tarjeta de confirmación.
      //  - INACTIVO: el mensaje se envía como declinado (swarm_decision=declined)
      //    para que el backend no pida confirmación ni lance especialistas.
      await executeChatStream(trimmed, meta, {
        confirmedSwarm: swarmEnabled,
        skipUserAppend: false,
      })
      return
    }

    pendingSwarmSaveRef.current = null
    setPendingSwarmPrompt(null)
    setPendingSwarmMeta(null)
    await executeChatStream(trimmed, meta, {
      confirmedSwarm: false,
      skipUserAppend: false,
    })
  }

  const stopGeneration = () => {
    if (streamRafRef.current != null) {
      cancelAnimationFrame(streamRafRef.current)
      streamRafRef.current = null
    }
    abortRef.current?.abort()
    abortRef.current = null
    if (typingRef.current) {
      clearInterval(typingRef.current)
      typingRef.current = null
    }
    const partial = typingText.trim()
    setIsTyping(false)
    setTypingText("")
    setLoading(false)
    setSubagentsRunning(false)
    transitionRunningAgents("stopped", { forcePrime: true })
    if (partial) {
      const partialMessage = {
        role: "assistant",
        content: partial,
        timestamp: Date.now(),
        model: activeModelRef.current,
        interrupted: true,
        ...activeFeed,
      }
      setMessages((prev) => [...prev, partialMessage])
      if (activeSessionId) {
        saveChatMessage(activeSessionId, partialMessage).catch((error) => {
          setMessages((prev) => [...prev, {
            role: "assistant",
            content: `! ERROR: No se pudo guardar la respuesta interrumpida. ${error.message}`,
            timestamp: Date.now(),
            isError: true,
          }])
        })
      }
    }
  }

  const currentModelName =
    models.find((m) => m.key === selectedModel)?.name || "Nemotron 3 Nano Omni"

  const activeSessionDraft = useMemo(() => {
    const cur = sessions.find((s) => s.id === activeSessionId)
    return typeof cur?.draft_text === "string" ? cur.draft_text : ""
  }, [sessions, activeSessionId])

  const toggleWebSearch = () => {
    const nextValue = !webSearchEnabled
    setWebSearchEnabledState(nextValue)
    updateChatPreferences({ web_search_enabled: nextValue }).catch((error) => {
      setWebSearchEnabledState(!nextValue)
      setMessages((prev) => [...prev, {
        role: "assistant",
        content: `! ERROR: No se pudo guardar la preferencia de búsqueda web. ${error.message}`,
        timestamp: Date.now(),
        isError: true,
      }])
    })
  }

  // Activa/desactiva el Enjambre Multiagente desde la barra de Quick Actions.
  // Persistente entre sesiones (mismo patrón optimista + rollback que Web Search).
  const toggleSwarm = () => {
    const nextValue = !swarmEnabled
    setSwarmEnabledState(nextValue)
    updateChatPreferences({ swarm_enabled: nextValue }).catch((error) => {
      setSwarmEnabledState(!nextValue)
      setMessages((prev) => [...prev, {
        role: "assistant",
        content: `! ERROR: No se pudo guardar la preferencia del enjambre. ${error.message}`,
        timestamp: Date.now(),
        isError: true,
      }])
    })
  }

  return {
    sessions,
    activeSessionId,
    activeSessionDraft,
    messages,
    chatReady,
    loading,
    models,
    selectedModel,
    setSelectedModel,
    agentModels,
    setAgentModels,
    currentModelName,
    isSidebarOpen,
    setIsSidebarOpen,
    typingText,
    isTyping,
    streamingThought,
    isThinking,
    subagentsRunning,
    agentStatuses,
    agentDetails,
    marketTelemetry,
    inputRef,
    chatContainerRef,
    ttsEnabled,
    toggleTTS,
    webSearchEnabled,
    toggleWebSearch,
    swarmEnabled,
    toggleSwarm,
    createNewSession,
    switchSession,
    deleteSession,
    deleteCurrentSession,
    clearChat: deleteCurrentSession,
    sendMessage,
    confirmSwarm,
    declineSwarm,
    pendingSwarmPrompt,
    activeProvider: activeFeed.provider,
    stopGeneration,
    handleScroll,
    geoContext,
  }
}
