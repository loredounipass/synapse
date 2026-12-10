"use client"

import React, { useEffect, useState } from "react"
import { Panel, PanelGroup, PanelResizeHandle } from "react-resizable-panels"
import CodeSandboxPanel from "../sandbox/CodeSandboxPanel"

/**
 * ChatSplitLayout:
 * Permite dividir la pantalla del chat estilo v0 / Qoder:
 * - Desktop (>=1024px): Lado Izquierdo Chat / Lado Derecho Quant Sandbox.
 * - Mobile / Tablet (<1024px): Apilado verticalmente para evitar compresión horizontal.
 */
export default function ChatSplitLayout({
  children,
  isSandboxOpen,
  onToggleSandbox,
  sandbox,
  symbol,
  interval,
}) {
  const [isCompactViewport, setIsCompactViewport] = useState(false)

  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") return
    const mq = window.matchMedia("(max-width: 1023px)")
    const update = () => setIsCompactViewport(mq.matches)
    update()
    mq.addEventListener("change", update)
    return () => mq.removeEventListener("change", update)
  }, [])

  if (!isSandboxOpen) {
    return <div className="flex flex-col flex-1 min-h-0 min-w-0 overflow-hidden">{children}</div>
  }

  return (
    <PanelGroup
      direction={isCompactViewport ? "vertical" : "horizontal"}
      className="flex-1 min-h-0 min-w-0 overflow-hidden transition-all duration-300 ease-out"
    >
      {/* Panel Izquierdo/Superior: Chat Conversacional */}
      <Panel
        defaultSize={isCompactViewport ? 44 : 50}
        minSize={isCompactViewport ? 25 : 30}
        className="flex flex-col min-h-0 min-w-0 overflow-hidden transition-[flex-basis] duration-200 ease-out"
      >
        {children}
      </Panel>

      {/* Agarre de Redimensionamiento Cyberpunk */}
      <PanelResizeHandle
        className={
          isCompactViewport
            ? "group h-1.5 w-full bg-[#061017] hover:bg-emerald-500/35 active:bg-[#00f5c4]/70 transition-all duration-150 cursor-row-resize flex items-center justify-center relative z-20 border-y border-emerald-500/15"
            : "group w-1.5 bg-[#061017] hover:bg-emerald-500/35 active:bg-[#00f5c4]/70 transition-all duration-150 cursor-col-resize flex items-center justify-center relative z-20 border-x border-emerald-500/15"
        }
      >
        <div
          className={
            isCompactViewport
              ? "w-8 h-0.5 bg-emerald-500/35 group-hover:bg-[#00f5c4] group-hover:w-12 transition-all duration-150 rounded-full"
              : "h-8 w-0.5 bg-emerald-500/35 group-hover:bg-[#00f5c4] group-hover:h-12 transition-all duration-150 rounded-full"
          }
        />
      </PanelResizeHandle>

      {/* Panel Derecho/Inferior: Code Sandbox & Web Terminal */}
      <Panel
        defaultSize={isCompactViewport ? 56 : 50}
        minSize={isCompactViewport ? 30 : 30}
        className="flex flex-col min-h-0 min-w-0 overflow-hidden transition-[flex-basis] duration-200 ease-out"
      >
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
