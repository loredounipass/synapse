"use client"

import { useState, useEffect, useRef } from "react"
import { useChatSession } from "./chat/useChatSession"
import ChatHeader from "./chat/ChatHeader"
import AgentSwarmStatusBar from "./chat/AgentSwarmStatusBar"
import ChatMessageList from "./chat/ChatMessageList"
import ChatQuickActions from "./chat/ChatQuickActions"
import ChatCommandBar from "./chat/ChatCommandBar"
import ChatSessionsDrawer from "./chat/ChatSessionsDrawer"
import ChatLauncherButton from "./chat/ChatLauncherButton"
import ChatSplitLayout from "./chat/ChatSplitLayout"
import SetupParametersDialog from "./chat/SetupParametersDialog"
import { useCodeSandbox } from "../hooks/useCodeSandbox"
import { useSetupParameters } from "../hooks/useSetupParameters"
import { getStockDataProvider } from "@/services/api/tradingApi"
import { patchSandboxWorkspace } from "@/services/api/sandboxApi"

// Clave de localStorage para recordar si el terminal y el sandbox estaban abiertos.
const CHAT_OPEN_KEY = "trading_terminal_open"
const SANDBOX_OPEN_KEY = "trading_sandbox_open"

/**
 * Componente Principal AiChat (Woody Agent Terminal):
 * Actúa como orquestador componiendo los submódulos especializados:
 * - useChatSession: Estado, API, sesiones y telemetría
 * - ChatHeader: Encabezado superior y controles
 * - ChatMessageList: Mensajes, diagnósticos y streaming
 * - ChatQuickActions: Barra de píldoras de acción rápida
 * - ChatCommandBar: Entrada de comandos, voz y pie de página
 * - ChatSessionsDrawer: Historial deslizable de sesiones
 * - ChatLauncherButton: Botón de reapertura cuando está minimizado
 */
export default function AiChat({
  symbol,
  datos,
  interval = "15m",
  market = "crypto",
  provider = "coinbase",
  onAnalysisChange,
  geoContext,
}) {
  // Estado de apertura persistido: el chat debe seguir abierto tras un refresh
  // y cerrarse SOLO cuando el usuario lo cierra desde la X. Se restaura en
  // cliente (no en el render inicial de SSR) para evitar un mismatch de
  // hidratación, ya que el subárbol cambia (lanzador flotante vs ventana).
  const [isOpen, setIsOpen] = useState(false)
  const [chatHydrated, setChatHydrated] = useState(false)
  const [isSandboxOpen, setIsSandboxOpen] = useState(false)
  const [isSetupParamsOpen, setIsSetupParamsOpen] = useState(false)

  const setupParams = useSetupParameters({ enabled: isOpen || isSetupParamsOpen })

  const resolvedSandboxProvider =
    market === "stock"
      ? getStockDataProvider(symbol)
      : market === "crypto_perp"
        ? "kraken"
        : provider

  const handleHydrateSandboxOpen = (dbOpen) => {
    try {
      const localPref = localStorage.getItem(SANDBOX_OPEN_KEY)
      if (localPref === null && typeof dbOpen === "boolean") {
        setIsSandboxOpen(dbOpen)
      }
    } catch {
      if (typeof dbOpen === "boolean") setIsSandboxOpen(dbOpen)
    }
  }

  const sandbox = useCodeSandbox({
    symbol,
    interval,
    market,
    provider: resolvedSandboxProvider,
    enabled: isOpen || isSandboxOpen,
    onHydrateOpenState: handleHydrateSandboxOpen,
  })

  const sandboxStateRef = useRef(null)
  const filesContentMap = {}
  Object.entries(sandbox.files || {}).forEach(([p, f]) => {
    filesContentMap[p] = f?.content ?? ""
  })
  sandboxStateRef.current = {
    is_open: isSandboxOpen,
    active_tab: sandbox.activeTab,
    active_file_path: sandbox.activeFilePath,
    entrypoint_path: sandbox.entrypointPath,
    files: filesContentMap,
    code: sandbox.code,
    last_output: sandbox.output,
    backtest_dataset_id: sandbox.backtestDataset?.dataset_id || null,
    backtest_dataset: sandbox.backtestDataset || null,
  }

  const isSandboxOpenRef = useRef(isSandboxOpen)
  isSandboxOpenRef.current = isSandboxOpen

  const handleAgentSandboxAction = (action) => {
    if (!action || typeof action !== "object") return
    const wasPanelClosed = !isSandboxOpenRef.current
    if (typeof action.open_sandbox === "boolean") {
      setIsSandboxOpen(action.open_sandbox)
    } else if (
      action.type === "sandbox_agent_start" ||
      action.type === "sandbox_focus_file" ||
      action.type === "sandbox_code_delta" ||
      action.type === "sandbox_exec_start"
    ) {
      setIsSandboxOpen(true)
    }
    sandbox.applyAgentAction(action, { wasPanelClosed })
  }

  useEffect(() => {
    try {
      if (localStorage.getItem(CHAT_OPEN_KEY) === "true") setIsOpen(true)
      if (localStorage.getItem(SANDBOX_OPEN_KEY) === "true") setIsSandboxOpen(true)
    } catch {
      // localStorage no disponible
    }
    setChatHydrated(true)

    const handleOpenChat = () => setIsOpen(true)
    window.addEventListener("open-woody-chat", handleOpenChat)
    return () => window.removeEventListener("open-woody-chat", handleOpenChat)
  }, [])

  useEffect(() => {
    if (!chatHydrated) return
    try {
      localStorage.setItem(CHAT_OPEN_KEY, String(isOpen))
      localStorage.setItem(SANDBOX_OPEN_KEY, String(isSandboxOpen))
    } catch {
      // localStorage no disponible
    }
  }, [isOpen, isSandboxOpen, chatHydrated])

  const toggleSandboxOpen = (nextVal) => {
    setIsSandboxOpen((prev) => {
      const resolved = typeof nextVal === "boolean" ? nextVal : !prev
      if (sandbox.workspaceLoaded) {
        patchSandboxWorkspace({ is_open: resolved }).catch(() => {})
      }
      return resolved
    })
  }

  const chat = useChatSession({
    symbol,
    datos,
    interval,
    market,
    provider,
    onAnalysisChange,
    isOpen,
    geoContext,
    sandboxStateRef,
    onSandboxAction: handleAgentSandboxAction,
    onSetupParamsUpdated: setupParams.applyProfile,
  })

  // Si el terminal está minimizado, mostrar solo el botón lanzador flotante
  if (!isOpen) {
    return (
      <ChatLauncherButton
        onOpen={() => setIsOpen(true)}
        symbol={symbol}
        interval={interval}
      />
    )
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-1.5 sm:p-3 md:p-4 bg-black/35 backdrop-blur-[2px] animate-in fade-in duration-200">
      {/* Contenedor Principal de la Ventana del Chat (Translúcido / Glassmorphism) */}
      <div
        className={`relative flex flex-col w-full min-w-0 min-h-0 ${isSandboxOpen ? "max-w-[1560px]" : "max-w-[1080px]"
          } h-[95dvh] sm:h-[92dvh] max-h-[960px] rounded-2xl overflow-hidden shadow-[0_25px_60px_-15px_rgba(0,0,0,0.85),0_0_35px_rgba(0,255,178,0.12)] border border-emerald-500/30 font-sans backdrop-blur-xl transition-[max-width] duration-300`}
        style={{
          background: "linear-gradient(180deg, rgba(8, 18, 25, 0.52) 0%, rgba(5, 12, 17, 0.58) 100%)",
        }}
      >
        {/* Scanline sutil para ambiente cyber */}
        <div
          className="absolute inset-0 pointer-events-none z-40 opacity-[0.02]"
          style={{
            backgroundImage:
              "repeating-linear-gradient(0deg, transparent, transparent 2px, rgba(0, 0, 0, 0.6) 2px, rgba(0, 0, 0, 0.6) 4px)",
          }}
        />

        {/* Panel lateral deslizable de sesiones previas */}
        <ChatSessionsDrawer
          isOpen={chat.isSidebarOpen}
          onClose={() => chat.setIsSidebarOpen(false)}
          sessions={chat.sessions}
          activeSessionId={chat.activeSessionId}
          onSwitchSession={chat.switchSession}
          onDeleteSession={chat.deleteSession}
          onCreateNewSession={chat.createNewSession}
        />

        {/* 1. Encabezado de la Ventana */}
        <ChatHeader
          price={datos?.precio}
          decimals={datos?.decimales}
          onOpenSidebar={() => chat.setIsSidebarOpen(true)}
          onNewChat={chat.createNewSession}
          onClearChat={chat.clearChat}
          onMinimize={() => setIsOpen(false)}
          onClose={() => setIsOpen(false)}
          isSandboxOpen={isSandboxOpen}
          onToggleSandbox={() => toggleSandboxOpen()}
          onOpenSetupParams={() => setIsSetupParamsOpen(true)}
          setupParamsActiveCount={setupParams.activeCount}
          setupParamsTotalCount={setupParams.totalCount}
          setupParamsDirty={setupParams.isDirty}
        />

        {/* Layout Dividido (Chat + Code Sandbox estilo v0 / Qoder) */}
        <ChatSplitLayout
          isSandboxOpen={isSandboxOpen}
          onToggleSandbox={() => toggleSandboxOpen(false)}
          sandbox={sandbox}
          symbol={symbol}
          interval={interval}
        >
          {/* Barra compacta de estado en tiempo real de los agentes */}
          <AgentSwarmStatusBar
            agentStatuses={chat.agentStatuses}
            agentModels={chat.agentModels}
            models={chat.models}
          />

          {/* 3. Área de Mensajes del Chat */}
          <ChatMessageList
            chatContainerRef={chat.chatContainerRef}
            onScroll={chat.handleScroll}
            messages={chat.messages}
            symbol={symbol}
            interval={interval}
            market={market}
            provider={chat.activeProvider || provider}
            models={chat.models}
            selectedModel={chat.selectedModel}
            isTyping={chat.isTyping}
            typingText={chat.typingText}
            loading={chat.loading}
            streamingThought={chat.streamingThought}
            isThinking={chat.isThinking}
            subagentsRunning={chat.subagentsRunning}
            geoContext={chat.geoContext || geoContext}
            onConfirmSwarm={chat.confirmSwarm}
            onDeclineSwarm={chat.declineSwarm}
          />

          {/* 4. Barra de Acciones Rápidas */}
          <ChatQuickActions
            symbol={symbol}
            interval={interval}
            onSendQuickAction={chat.sendMessage}
            disabled={chat.loading || !chat.chatReady}
            models={chat.models}
            selectedModel={chat.selectedModel}
            setSelectedModel={chat.setSelectedModel}
            agentModels={chat.agentModels}
            setAgentModels={chat.setAgentModels}
            currentModelName={chat.currentModelName}
            webSearchEnabled={chat.webSearchEnabled}
            onToggleWebSearch={chat.toggleWebSearch}
          />

          {/* 5. Barra de Entrada de Comandos */}
          <ChatCommandBar
            inputRef={chat.inputRef}
            sessionId={chat.activeSessionId}
            serverDraft={chat.activeSessionDraft}
            onSend={chat.sendMessage}
            onStop={chat.stopGeneration}
            loading={chat.loading}
            disabled={!chat.chatReady}
            isTyping={chat.isTyping}
            ttsEnabled={chat.ttsEnabled}
            onToggleTTS={chat.toggleTTS}
          />
        </ChatSplitLayout>
      </div>

      {/* Diálogo modular de parámetros configurables de setup (fuera de backdrop-blur-xl para ocupar el viewport completo) */}
      <SetupParametersDialog
        isOpen={isSetupParamsOpen}
        onClose={() => setIsSetupParamsOpen(false)}
        setupParams={setupParams}
      />
    </div>
  )
}
