"use client"

import { useState, useEffect, useRef } from "react"
import { useRouter } from "next/navigation"
import { useChatSession } from "./chat/useChatSession"
import ChatHeader from "./chat/ChatHeader"
import AgentSwarmStatusBar from "./chat/AgentSwarmStatusBar"
import ChatMessageList from "./chat/ChatMessageList"
import ChatQuickActions from "./chat/ChatQuickActions"
import ChatCommandBar from "./chat/ChatCommandBar"
import ChatSessionsDrawer from "./chat/ChatSessionsDrawer"
import ChatSplitLayout from "./chat/ChatSplitLayout"
import SetupParametersDialog from "./chat/SetupParametersDialog"
import { useCodeSandbox } from "../hooks/useCodeSandbox"
import { useSetupParameters } from "../hooks/useSetupParameters"
import { getStockDataProvider } from "@/services/api/tradingApi"
import { patchSandboxWorkspace } from "@/services/api/sandboxApi"

// Clave de localStorage para recordar si el sandbox estaba abierto.
const SANDBOX_OPEN_KEY = "trading_sandbox_open"

/**
 * Componente Principal AiChat (Woody Agent Terminal):
 * Vista completa (ruta /chat) que reemplaza al dashboard manteniendo el
 * sidebar. Actúa como orquestador componiendo los submódulos especializados:
 * - useChatSession: Estado, API, sesiones y telemetría
 * - ChatHeader: Encabezado superior y controles
 * - ChatMessageList: Mensajes, diagnósticos y streaming
 * - ChatCommandBar: Entrada de comandos, voz y pie de página
 * - ChatQuickActions: Iconos de acción rápida (dentro de la barra de entrada)
 * - ChatSessionsDrawer: Historial deslizable de sesiones
 * - ChatSplitLayout: División Chat + Code Sandbox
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
  const router = useRouter()
  const [chatHydrated, setChatHydrated] = useState(false)
  const [isSandboxOpen, setIsSandboxOpen] = useState(false)
  const [isSetupParamsOpen, setIsSetupParamsOpen] = useState(false)

  // El terminal ya no es un diálogo: mientras la vista /chat esté montada,
  // el chat siempre está "abierto". Cerrar/minimizar navega de vuelta al
  // dashboard.
  const isOpen = true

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
      if (localStorage.getItem(SANDBOX_OPEN_KEY) === "true") setIsSandboxOpen(true)
    } catch {
      // localStorage no disponible
    }
    setChatHydrated(true)
  }, [])

  useEffect(() => {
    if (!chatHydrated) return
    try {
      localStorage.setItem(SANDBOX_OPEN_KEY, String(isSandboxOpen))
    } catch {
      // localStorage no disponible
    }
  }, [isSandboxOpen, chatHydrated])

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

  // Cerrar/minimizar la vista regresa al dashboard
  const handleBackToDashboard = () => router.push("/dashboard")

  return (
    <>
      {/* Contenedor Principal del Terminal Woody: ocupa todo el área disponible
          entre el navbar y el sidebar, sin apariencia de "cajita" (sin bordes
          redondeados ni sombras). */}
      <div
        className="relative flex flex-col w-full min-w-0 flex-1 min-h-0 overflow-hidden font-sans animate-in fade-in duration-200"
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
          onMinimize={handleBackToDashboard}
          onClose={handleBackToDashboard}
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
            agentDetails={chat.agentDetails}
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

          {/* 4. Barra de Entrada de Comandos — los iconos de acciones rápidas
              (estrategias/análisis, enjambre, búsqueda web y selector de
              modelo) viven DENTRO de esta barra, a la par del micrófono */}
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
          >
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
              swarmEnabled={chat.swarmEnabled}
              onToggleSwarm={chat.toggleSwarm}
              webSearchEnabled={chat.webSearchEnabled}
              onToggleWebSearch={chat.toggleWebSearch}
            />
          </ChatCommandBar>
        </ChatSplitLayout>
      </div>

      {/* Diálogo modular de parámetros configurables de setup (fixed sobre el
          viewport completo, fuera del contenedor con backdrop-blur-xl) */}
      <SetupParametersDialog
        isOpen={isSetupParamsOpen}
        onClose={() => setIsSetupParamsOpen(false)}
        setupParams={setupParams}
      />
    </>
  )
}
