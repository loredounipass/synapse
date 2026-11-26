"use client"

import React from "react"
import { Panel, PanelGroup, PanelResizeHandle } from "react-resizable-panels"
import CodeSandboxPanel from "../sandbox/CodeSandboxPanel"

/**
 * ChatSplitLayout:
 * Permite dividir la pantalla del chat estilo v0 / Qoder:
 * - Lado Izquierdo: Conversación fluida con Woody Agent.
 * - Lado Derecho: Entorno de pruebas de código (Python Sandbox & Terminal).
 */
export default function ChatSplitLayout({
  children,
  isSandboxOpen,
  onToggleSandbox,
  sandbox,
  symbol,
  interval,
}) {
  if (!isSandboxOpen) {
    return <div className="flex flex-col flex-1 overflow-hidden">{children}</div>
  }

  return (
    <PanelGroup direction="horizontal" className="flex-1 overflow-hidden transition-all duration-300 ease-out">
      {/* Panel Izquierdo: Chat Conversacional */}
      <Panel defaultSize={52} minSize={35} className="flex flex-col overflow-hidden transition-[flex-basis] duration-200 ease-out">
        {children}
      </Panel>

      {/* Agarre de Redimensionamiento Cyberpunk */}
      <PanelResizeHandle className="group w-1.5 bg-[#061017] hover:bg-emerald-500/35 active:bg-[#00f5c4]/70 transition-all duration-150 cursor-col-resize flex items-center justify-center relative z-20 border-x border-emerald-500/15">
        <div className="h-8 w-0.5 bg-emerald-500/35 group-hover:bg-[#00f5c4] group-hover:h-12 transition-all duration-150 rounded-full" />
      </PanelResizeHandle>

      {/* Panel Derecho: Code Sandbox & Web Terminal */}
      <Panel defaultSize={48} minSize={30} className="flex flex-col overflow-hidden transition-[flex-basis] duration-200 ease-out">
        <CodeSandboxPanel
          sandbox={sandbox}
          symbol={symbol}
          interval={interval}
          onClose={onToggleSandbox}
        />
      </Panel>
    </PanelGroup>
  )
}
