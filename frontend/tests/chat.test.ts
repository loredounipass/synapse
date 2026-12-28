import { describe, it, expect, beforeEach, vi } from "vitest"
import { act, createElement } from "react"
import { createRoot } from "react-dom/client"
import {
  fetchChatModels,
  fetchChatState,
  createChatSession,
  deleteChatSession,
  saveChatMessage,
  updateChatWelcomeMessage,
  updateChatPreferences,
  openChatStream,
} from "@/services/api/chatApi"
import {
  INTERVAL_LABELS,
  isDeepAnalysisPrompt,
  extractSseEventsFromBuffer,
  finalizeStreamContent,
} from "@/components/chat/useChatSession"
import { fetchSandboxTemplates, fetchSandboxLibraries, runSandboxCode } from "@/services/api/sandboxApi"
import { useCodeSandbox } from "@/hooks/useCodeSandbox"
import ChatCommandBar from "@/components/chat/ChatCommandBar"
import {
  fetchSetupParameters,
  saveSetupParameters,
  resetSetupParameters,
} from "@/services/api/setupParametersApi"
import * as tokenManager from "@/services/auth/tokenManager"

describe("AI Chat Agent Services & Telemetry", () => {
  beforeEach(() => {
    localStorage.clear()
    vi.restoreAllMocks()

    // Seed session token
    tokenManager.setSession({
      access_token: "jwt-chat-token-999",
      refresh_token: "jwt-refresh-token-999",
      expires_in: 900,
      user: { id: "user-456", username: "trader_one" },
    })
  })

  it("fetchChatModels requests /models without Authorization (public route)", async () => {
    const mockModels = [
      { key: "nvidia-nemotron", name: "Nemotron 70B", provider: "nvidia", free: true },
    ]

    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => mockModels,
    })
    globalThis.fetch = fetchMock

    const res = await fetchChatModels()

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toContain("/models")
    expect(init.headers["Authorization"]).toBeUndefined()
    expect(res).toEqual(mockModels)
  })

  it("fetchChatState requests /chat/state injecting Bearer token", async () => {
    const mockState = {
      selected_model: "nvidia-nemotron",
      web_search_enabled: false,
      sessions: [{ id: "session-1", title: "BTC Analysis" }],
    }

    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      text: async () => JSON.stringify(mockState),
    })
    globalThis.fetch = fetchMock

    const res = await fetchChatState()

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toContain("/chat/state")
    expect(init.headers["Authorization"]).toBe("Bearer jwt-chat-token-999")
    expect(res).toEqual(mockState)
  })

  it("createChatSession sends POST /chat/sessions with symbol and market", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 201,
      text: async () => JSON.stringify({ id: "new-session-uuid" }),
    })
    globalThis.fetch = fetchMock

    const payload = {
      symbol: "ETHUSDT",
      interval: "15m",
      market: "crypto",
      title: "ETH Analysis",
    }
    const res = await createChatSession(payload)

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toContain("/chat/sessions")
    expect(init.method).toBe("POST")
    expect(JSON.parse(init.body)).toEqual(payload)
    expect(init.headers["Authorization"]).toBe("Bearer jwt-chat-token-999")
    expect(res).toEqual({ id: "new-session-uuid" })
  })

  it("deleteChatSession sends DELETE /chat/sessions/:id", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      text: async () => JSON.stringify({ deleted: true }),
    })
    globalThis.fetch = fetchMock

    const res = await deleteChatSession("session-uuid-to-delete")

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toContain("/chat/sessions/session-uuid-to-delete")
    expect(init.method).toBe("DELETE")
    expect(init.headers["Authorization"]).toBe("Bearer jwt-chat-token-999")
    expect(res).toEqual({ deleted: true })
  })

  it("saveChatMessage sends POST /chat/sessions/:id/messages", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 201,
      text: async () => JSON.stringify({ saved: true }),
    })
    globalThis.fetch = fetchMock

    const msg = { role: "user", content: "What is the RSI trend?" }
    const res = await saveChatMessage("sess-1", msg)

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toContain("/chat/sessions/sess-1/messages")
    expect(init.method).toBe("POST")
    expect(JSON.parse(init.body)).toEqual(msg)
    expect(res).toEqual({ saved: true })
  })

  it("updateChatWelcomeMessage sends PATCH /chat/sessions/:id/welcome", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      text: async () => JSON.stringify({ saved: true }),
    })
    globalThis.fetch = fetchMock

    const welcomeMsg = { role: "assistant", content: "Hola trader, listo para operar." }
    const res = await updateChatWelcomeMessage("sess-1", welcomeMsg)

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toContain("/chat/sessions/sess-1/welcome")
    expect(init.method).toBe("PATCH")
    expect(JSON.parse(init.body)).toEqual(welcomeMsg)
    expect(res).toEqual({ saved: true })
  })

  it("updateChatPreferences sends PATCH /chat/preferences", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      text: async () => JSON.stringify({ updated: true }),
    })
    globalThis.fetch = fetchMock

    const prefs = { selected_model: "nvidia-nemotron", web_search_enabled: true }
    const res = await updateChatPreferences(prefs)

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toContain("/chat/preferences")
    expect(init.method).toBe("PATCH")
    expect(JSON.parse(init.body)).toEqual(prefs)
    expect(res).toEqual({ updated: true })
  })

  it("openChatStream sends POST /chat with Bearer token and SSE request body", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      body: { getReader: () => {} },
    })
    globalThis.fetch = fetchMock

    const controller = new AbortController()
    const payload = {
      prompt: "Analiza el order flow de BTC",
      session_id: "sess-uuid",
      stream: true,
    }

    await openChatStream(payload, controller.signal)

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toContain("/chat")
    expect(init.method).toBe("POST")
    expect(init.headers["Authorization"]).toBe("Bearer jwt-chat-token-999")
    expect(init.signal).toBe(controller.signal)
    expect(JSON.parse(init.body)).toEqual(payload)
  })

  it("INTERVAL_LABELS covers all supported timeframe intervals in Spanish", () => {
    expect(INTERVAL_LABELS["1m"]).toBe("1 minuto")
    expect(INTERVAL_LABELS["5m"]).toBe("5 minutos")
    expect(INTERVAL_LABELS["15m"]).toBe("15 minutos")
    expect(INTERVAL_LABELS["1h"]).toBe("1 hora")
    expect(INTERVAL_LABELS["4h"]).toBe("4 horas")
    expect(INTERVAL_LABELS["6h"]).toBe("6 horas")
    expect(INTERVAL_LABELS["1d"]).toBe("1 día")
  })

  it("isDeepAnalysisPrompt triggers confirmation only for market analysis prompts, not casual or definitional questions", () => {
    expect(isDeepAnalysisPrompt("hola")).toBe(false)
    expect(isDeepAnalysisPrompt("hola como estas")).toBe(false)
    expect(isDeepAnalysisPrompt("gracias")).toBe(false)
    expect(isDeepAnalysisPrompt("qué es un order block?")).toBe(false)
    expect(isDeepAnalysisPrompt("cómo funciona el RSI?")).toBe(false)

    expect(isDeepAnalysisPrompt("analiza el mercado de BTCUSDT")).toBe(true)
    expect(isDeepAnalysisPrompt("vamos a hacer un análisis en paralelo de entradas")).toBe(true)
    expect(isDeepAnalysisPrompt("dame un setup long o short")).toBe(true)
    expect(isDeepAnalysisPrompt("ejecuta el enjambre multiagente")).toBe(true)
    expect(isDeepAnalysisPrompt("Lectura rápida", { category: "Análisis Técnico" })).toBe(true)
    expect(isDeepAnalysisPrompt("abre el sandbox y haz un backtest de RSI")).toBe(false)
  })

  it("sandboxApi calls backend API_BASE_URL with Bearer JWT (never Next.js HTML origin) and preserves execution errors", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        text: async () => JSON.stringify({ templates: [{ id: "kelly_criterion" }] }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        text: async () =>
          JSON.stringify({
            success: false,
            stdout: "",
            stderr: "SyntaxError: invalid syntax",
            execution_time_ms: 4.2,
            metrics: {},
            error: "SyntaxError: invalid syntax",
          }),
      })
    globalThis.fetch = fetchMock

    const tplRes = await fetchSandboxTemplates()
    expect(tplRes.templates[0].id).toBe("kelly_criterion")
    expect(fetchMock.mock.calls[0][0]).toMatch(/^https?:\/\/.+\/sandbox\/templates$/)
    expect(fetchMock.mock.calls[0][1].headers["Authorization"]).toBe("Bearer jwt-chat-token-999")

    const runRes = await runSandboxCode({ code: "def bad(:", symbol: "BTCUSDT" })
    expect(runRes.success).toBe(false)
    expect(runRes.stderr).toContain("SyntaxError")
    expect(fetchMock.mock.calls[1][0]).toMatch(/^https?:\/\/.+\/sandbox\/run$/)
  })

  it("setupParametersApi calls /setups/parameters with JWT Bearer token", async () => {
    const mockProfile = {
      preset_name: "Custom",
      active_count: 14,
      total_count: 19,
      global_rules: { min_rr_ratio: 2.5 },
      indicators_config: { rsi: { enabled: true, oversold: 30, overbought: 70 } },
    }
    const fetchMock = vi.fn()
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        text: async () => JSON.stringify(mockProfile),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        text: async () => JSON.stringify({ ...mockProfile, active_count: 13 }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        text: async () => JSON.stringify(mockProfile),
      })
    globalThis.fetch = fetchMock

    const got = await fetchSetupParameters()
    expect(got.total_count).toBe(19)
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/setups\/parameters$/)
    expect(fetchMock.mock.calls[0][1].headers["Authorization"]).toBe("Bearer jwt-chat-token-999")

    const saved = await saveSetupParameters({ global_rules: { min_rr_ratio: 3.0 } })
    expect(saved.active_count).toBe(13)
    expect(fetchMock.mock.calls[1][1].method).toBe("PATCH")
    expect(fetchMock.mock.calls[1][1].headers["Content-Type"]).toBe("application/json")
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({ global_rules: { min_rr_ratio: 3.0 } })

    const reset = await resetSetupParameters()
    expect(reset.preset_name).toBe("Custom")
    expect(fetchMock.mock.calls[2][0]).toMatch(/\/setups\/parameters\/reset$/)
    expect(fetchMock.mock.calls[2][1].method).toBe("POST")
    expect(fetchMock.mock.calls[2][1].headers["Content-Type"]).toBe("application/json")
    expect(JSON.parse(fetchMock.mock.calls[2][1].body)).toEqual({})
  })

  it("updateChatPreferences persists per-agent swarm models via PATCH /chat/preferences", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      text: async () =>
        JSON.stringify({
          selected_model: "nvidia-nemotron",
          agent_models: { "1d": "nvidia-nemotron", prime: "nvidia-nemotron-super-vl" },
        }),
    })
    globalThis.fetch = fetchMock

    const res = await updateChatPreferences({
      agent_models: { "1d": "nvidia-nemotron", prime: "nvidia-nemotron-super-vl" },
    })
    expect(res.agent_models["1d"]).toBe("nvidia-nemotron")
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toContain("/chat/preferences")
    expect(init.method).toBe("PATCH")
    expect(JSON.parse(init.body).agent_models.prime).toBe("nvidia-nemotron-super-vl")
  })

  it("fetchSandboxLibraries calls GET /sandbox/libraries with Bearer JWT", async () => {
    const mockCatalog = {
      libraries: [{ id: "scipy", name: "SciPy", installed: true }],
      summary: { total_count: 1, installed_count: 1 },
    }
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      text: async () => JSON.stringify(mockCatalog),
    })
    globalThis.fetch = fetchMock

    const res = await fetchSandboxLibraries()
    expect(res.libraries[0].id).toBe("scipy")
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/sandbox\/libraries$/)
    expect(fetchMock.mock.calls[0][1].headers["Authorization"]).toBe("Bearer jwt-chat-token-999")
  })

  it("applies complete agent sandbox code and output without typing delays", async () => {
    let sandbox: ReturnType<typeof useCodeSandbox> | undefined
    function Harness() {
      sandbox = useCodeSandbox({ enabled: false })
      return null
    }

    const container = document.createElement("div")
    document.body.appendChild(container)
    const root = createRoot(container)
    const actEnvironment = globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
    const previousActEnvironment = actEnvironment.IS_REACT_ACT_ENVIRONMENT
    actEnvironment.IS_REACT_ACT_ENVIRONMENT = true

    try {
      await act(async () => {
        root.render(createElement(Harness))
      })
      const output = { success: true, stdout: "42", metrics: { score: 42 } }
      await act(async () => {
        sandbox?.applyAgentAction({ code: "print(42)", output, tab: "terminal" })
      })

      expect(sandbox?.code).toBe("print(42)")
      expect(sandbox?.output).toEqual(output)
      expect(sandbox?.activeTab).toBe("terminal")
      expect(sandbox?.isAgentWriting).toBe(false)
    } finally {
      await act(async () => {
        root.unmount()
      })
      container.remove()
      actEnvironment.IS_REACT_ACT_ENVIRONMENT = previousActEnvironment
    }
  })

  it("supports modular IDE files, live code streaming deltas, and live terminal output deltas", async () => {
    let sandbox: ReturnType<typeof useCodeSandbox> | undefined
    function Harness() {
      sandbox = useCodeSandbox({ enabled: false })
      return null
    }

    const container = document.createElement("div")
    document.body.appendChild(container)
    const root = createRoot(container)
    const actEnvironment = globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
    const previousActEnvironment = actEnvironment.IS_REACT_ACT_ENVIRONMENT
    actEnvironment.IS_REACT_ACT_ENVIRONMENT = true

    try {
      await act(async () => {
        root.render(createElement(Harness))
      })

      // 1. Model streams a new modular file
      await act(async () => {
        sandbox?.applyAgentAction({
          type: "sandbox_code_delta",
          path: "strategies/squeeze.py",
          code: "def run():\n    return 1",
        })
      })
      expect(sandbox?.activeTab).toBe("editor")
      expect(sandbox?.activeFilePath).toBe("strategies/squeeze.py")
      expect(sandbox?.isAgentWriting).toBe(true)
      expect(sandbox?.code).toBe("def run():\n    return 1")
      expect(sandbox?.openTabs).toContain("strategies/squeeze.py")

      // 2. Execution starts and streams stdout chunks live
      await act(async () => {
        sandbox?.applyAgentAction({
          type: "sandbox_exec_start",
          tab: "terminal",
          entrypoint: "main.py",
        })
      })
      expect(sandbox?.activeTab).toBe("terminal")
      expect(sandbox?.isRunning).toBe(true)
      expect(sandbox?.isAgentWriting).toBe(false)

      await act(async () => {
        sandbox?.applyAgentAction({
          type: "sandbox_output_delta",
          stream: "stdout",
          chunk: "Paso 1\n",
        })
      })
      expect(sandbox?.output?.stdout).toBe("Paso 1\n")

      // 3. User creates, renames, sets entrypoint, and deletes modular files
      await act(async () => {
        await sandbox?.createFile("utils/helpers.py", "X = 10")
      })
      expect(sandbox?.files["utils/helpers.py"]?.content).toBe("X = 10")
      await act(async () => {
        await sandbox?.renameFile("utils/helpers.py", "utils/math_helpers.py")
      })
      expect(sandbox?.files["utils/math_helpers.py"]?.content).toBe("X = 10")
      expect(sandbox?.files["utils/helpers.py"]).toBeUndefined()

      await act(async () => {
        sandbox?.setEntrypoint("strategies/squeeze.py")
      })
      expect(sandbox?.entrypointPath).toBe("strategies/squeeze.py")
    } finally {
      await act(async () => {
        root.unmount()
      })
      container.remove()
      actEnvironment.IS_REACT_ACT_ENVIRONMENT = previousActEnvironment
    }
  })

  it("persists typed chat draft across remount/refresh and clears only on submit", async () => {
    const onSend = vi.fn()
    const inputRef = { current: null as HTMLTextAreaElement | null }
    const container = document.createElement("div")
    document.body.appendChild(container)
    let root = createRoot(container)
    const actEnvironment = globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
    const previousActEnvironment = actEnvironment.IS_REACT_ACT_ENVIRONMENT
    actEnvironment.IS_REACT_ACT_ENVIRONMENT = true

    try {
      await act(async () => {
        root.render(
          createElement(ChatCommandBar, {
            inputRef,
            sessionId: "sess-123",
            onSend,
            onStop: () => {},
            loading: false,
            disabled: false,
            isTyping: false,
            ttsEnabled: false,
            onToggleTTS: () => {},
          })
        )
      })

      const textarea = container.querySelector("#ai-chat-input") as HTMLTextAreaElement
      expect(textarea).toBeTruthy()
      await act(async () => {
        const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set
        setter?.call(textarea, "Analiza BTC con backtest modular")
        textarea.dispatchEvent(new Event("input", { bubbles: true }))
        textarea.dispatchEvent(new Event("change", { bubbles: true }))
      })

      expect(localStorage.getItem("synapse_chat_draft_sess-123")).toBe("Analiza BTC con backtest modular")

      // Simulate page refresh (unmount & remount)
      await act(async () => {
        root.unmount()
      })
      root = createRoot(container)
      await act(async () => {
        root.render(
          createElement(ChatCommandBar, {
            inputRef,
            sessionId: "sess-123",
            onSend,
            onStop: () => {},
            loading: false,
            disabled: false,
            isTyping: false,
            ttsEnabled: false,
            onToggleTTS: () => {},
          })
        )
      })

      const restoredTextarea = container.querySelector("#ai-chat-input") as HTMLTextAreaElement
      expect(restoredTextarea.value).toBe("Analiza BTC con backtest modular")

      // Submit clears draft
      const sendBtn = container.querySelector("#ai-chat-send") as HTMLButtonElement
      await act(async () => {
        sendBtn.click()
      })
      expect(onSend).toHaveBeenCalledWith("Analiza BTC con backtest modular")
      expect(localStorage.getItem("synapse_chat_draft_sess-123")).toBeNull()
    } finally {
      await act(async () => {
        root.unmount()
      })
      container.remove()
      actEnvironment.IS_REACT_ACT_ENVIRONMENT = previousActEnvironment
    }
  })

  it("extractSseEventsFromBuffer ignores keepalive comments and flushes trailing event at EOF", () => {
    const chunk1 = ': keepalive\n\ndata: {"type":"content","chunk":"Hola"}\n\ndata: {"type":"done"}'
    const firstPass = extractSseEventsFromBuffer(chunk1, { flush: false })
    expect(firstPass.events).toEqual([{ type: "content", chunk: "Hola" }])
    expect(firstPass.remainder).toBe('data: {"type":"done"}')

    const flushed = extractSseEventsFromBuffer(firstPass.remainder, { flush: true })
    expect(flushed.events).toEqual([{ type: "done" }])
    expect(flushed.remainder).toBe("")
  })

  it("finalizeStreamContent warns on silent close without done without duplicating backend warning", () => {
    expect(finalizeStreamContent("Respuesta completa", true)).toBe("Respuesta completa")
    expect(finalizeStreamContent("Respuesta parcial", false)).toContain(
      "La conexión con el servidor se cerró antes de completar la respuesta.",
    )
    const alreadyWarned =
      "Parcial\n\n> ⚠️ La conexión con el modelo se interrumpió antes de completar la respuesta."
    expect(finalizeStreamContent(alreadyWarned, false)).toBe(alreadyWarned)
  })
})

