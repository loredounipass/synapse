"use client"

import React, { useMemo, useState } from "react"
import {
  FileCode2,
  FileText,
  Folder,
  FolderOpen,
  FilePlus2,
  Trash2,
  Pencil,
  PlayCircle,
  Sparkles,
  Check,
  X,
  PanelLeftClose,
} from "lucide-react"

function buildFileTree(fileList) {
  const root = { name: "", path: "", children: {}, files: [] }
  fileList.forEach((file) => {
    const parts = file.path.split("/")
    let cursor = root
    for (let i = 0; i < parts.length - 1; i++) {
      const seg = parts[i]
      const segPath = parts.slice(0, i + 1).join("/")
      if (!cursor.children[seg]) {
        cursor.children[seg] = { name: seg, path: segPath, children: {}, files: [] }
      }
      cursor = cursor.children[seg]
    }
    cursor.files.push(file)
  })
  return root
}

function getFileIcon(path) {
  if (path.endsWith(".py")) {
    return <FileCode2 className="w-3.5 h-3.5 text-[#00f5c4] flex-shrink-0" />
  }
  return <FileText className="w-3.5 h-3.5 text-cyan-300/80 flex-shrink-0" />
}

export default function FileExplorerSidebar({
  fileList = [],
  activeFilePath,
  entrypointPath,
  writingFilePath,
  onSelectFile,
  onCreateFile,
  onRenameFile,
  onDeleteFile,
  onSetEntrypoint,
  onCollapse,
}) {
  const [expandedDirs, setExpandedDirs] = useState(() => new Set())
  const [creatingNew, setCreatingNew] = useState(false)
  const [newPathInput, setNewPathInput] = useState("")
  const [renamingPath, setRenamingPath] = useState(null)
  const [renameInput, setRenameInput] = useState("")

  const tree = useMemo(() => buildFileTree(fileList), [fileList])

  const toggleDir = (dirPath) => {
    setExpandedDirs((prev) => {
      const next = new Set(prev)
      if (next.has(dirPath)) next.delete(dirPath)
      else next.add(dirPath)
      return next
    })
  }

  const handleCreateSubmit = async (e) => {
    e.preventDefault()
    const clean = newPathInput.trim()
    if (!clean) return
    const ok = await onCreateFile?.(clean)
    if (ok) {
      setCreatingNew(false)
      setNewPathInput("")
    }
  }

  const handleRenameSubmit = async (e, oldPath) => {
    e.preventDefault()
    const clean = renameInput.trim()
    if (!clean || clean === oldPath) {
      setRenamingPath(null)
      return
    }
    await onRenameFile?.(oldPath, clean)
    setRenamingPath(null)
  }

  const renderNode = (node, depth = 0) => {
    const dirs = Object.values(node.children).sort((a, b) => a.name.localeCompare(b.name))
    const files = [...node.files].sort((a, b) => a.path.localeCompare(b.path))

    return (
      <>
        {dirs.map((dir) => {
          const isExpanded = !expandedDirs.has(`closed:${dir.path}`)
          return (
            <div key={dir.path}>
              <button
                type="button"
                onClick={() => toggleDir(`closed:${dir.path}`)}
                style={{ paddingLeft: `${8 + depth * 12}px` }}
                className="w-full flex items-center gap-1.5 py-1 pr-2 text-left text-[11px] text-slate-300 hover:bg-emerald-500/10 rounded transition-colors"
              >
                {isExpanded ? (
                  <FolderOpen className="w-3.5 h-3.5 text-amber-300/80 flex-shrink-0" />
                ) : (
                  <Folder className="w-3.5 h-3.5 text-amber-300/80 flex-shrink-0" />
                )}
                <span className="truncate font-mono">{dir.name}</span>
              </button>
              {isExpanded && renderNode(dir, depth + 1)}
            </div>
          )
        })}

        {files.map((file) => {
          const fileName = file.path.split("/").pop()
          const isActive = file.path === activeFilePath
          const isEntry = file.path === entrypointPath
          const isWriting = file.path === writingFilePath
          const isRenaming = renamingPath === file.path

          if (isRenaming) {
            return (
              <form
                key={file.path}
                onSubmit={(e) => handleRenameSubmit(e, file.path)}
                style={{ paddingLeft: `${8 + depth * 12}px` }}
                className="flex items-center gap-1 py-0.5 pr-1"
              >
                <input
                  autoFocus
                  value={renameInput}
                  onChange={(e) => setRenameInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Escape") setRenamingPath(null)
                  }}
                  className="flex-1 min-w-0 bg-[#04090d] border border-emerald-500/50 rounded px-1.5 py-0.5 text-[11px] font-mono text-emerald-100 outline-none"
                />
                <button type="submit" className="p-0.5 text-emerald-400 hover:text-emerald-300">
                  <Check className="w-3 h-3" />
                </button>
                <button type="button" onClick={() => setRenamingPath(null)} className="p-0.5 text-slate-400">
                  <X className="w-3 h-3" />
                </button>
              </form>
            )
          }

          return (
            <div
              key={file.path}
              style={{ paddingLeft: `${8 + depth * 12}px` }}
              className={`group flex items-center justify-between gap-1 py-1 pr-1.5 rounded text-[11px] font-mono cursor-pointer transition-colors ${
                isActive
                  ? "bg-emerald-500/15 text-[#00f5c4] border border-emerald-500/30"
                  : "text-slate-300 hover:bg-emerald-500/10 hover:text-white border border-transparent"
              }`}
              onClick={() => onSelectFile?.(file.path)}
            >
              <div className="flex items-center gap-1.5 min-w-0 flex-1">
                {getFileIcon(file.path)}
                <span className="truncate">{fileName}</span>
                {isWriting && (
                  <Sparkles className="w-2.5 h-2.5 text-[#00f5c4] animate-pulse flex-shrink-0" title="Woody escribiendo..." />
                )}
                {!isWriting && file.last_modified_by === "assistant" && (
                  <span className="w-1.5 h-1.5 rounded-full bg-cyan-400/80 flex-shrink-0" title="Editado por Woody" />
                )}
                {isEntry && (
                  <span className="px-1 py-0 text-[9px] rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/35 flex-shrink-0">
                    MAIN
                  </span>
                )}
              </div>

              <div className="hidden group-hover:flex items-center gap-0.5 flex-shrink-0">
                {!isEntry && file.path.endsWith(".py") && (
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation()
                      onSetEntrypoint?.(file.path)
                    }}
                    className="p-0.5 text-slate-400 hover:text-emerald-300"
                    title="Marcar como archivo principal (Entrypoint)"
                  >
                    <PlayCircle className="w-3 h-3" />
                  </button>
                )}
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation()
                    setRenamingPath(file.path)
                    setRenameInput(file.path)
                  }}
                  className="p-0.5 text-slate-400 hover:text-cyan-300"
                  title="Renombrar"
                >
                  <Pencil className="w-3 h-3" />
                </button>
                {fileList.length > 1 && (
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation()
                      onDeleteFile?.(file.path)
                    }}
                    className="p-0.5 text-slate-400 hover:text-rose-400"
                    title="Eliminar archivo"
                  >
                    <Trash2 className="w-3 h-3" />
                  </button>
                )}
              </div>
            </div>
          )
        })}
      </>
    )
  }

  return (
    <div className="w-48 sm:w-52 flex-shrink-0 border-r border-emerald-500/20 bg-[#060f15] flex flex-col min-h-0 overflow-hidden select-none">
      <div className="px-2.5 py-2 border-b border-emerald-500/15 flex items-center justify-between gap-1">
        <span className="text-[10px] font-mono font-bold tracking-wider text-slate-400 uppercase truncate">
          WORKSPACE ({fileList.length})
        </span>
        <div className="flex items-center gap-0.5 flex-shrink-0">
          <button
            type="button"
            onClick={() => {
              setCreatingNew((prev) => !prev)
              setNewPathInput("")
            }}
            className="p-1 rounded hover:bg-emerald-500/15 text-slate-400 hover:text-[#00f5c4] transition-colors"
            title="Nuevo archivo (ej: strategies/ema.py)"
          >
            <FilePlus2 className="w-3.5 h-3.5" />
          </button>
          {onCollapse && (
            <button
              type="button"
              onClick={onCollapse}
              className="p-1 rounded hover:bg-emerald-500/15 text-slate-400 hover:text-[#00f5c4] transition-colors"
              title="Colapsar explorador (como un IDE)"
            >
              <PanelLeftClose className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      </div>

      {creatingNew && (
        <form onSubmit={handleCreateSubmit} className="p-1.5 border-b border-emerald-500/15 bg-[#040a0e]">
          <input
            autoFocus
            type="text"
            value={newPathInput}
            onChange={(e) => setNewPathInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") setCreatingNew(false)
            }}
            placeholder="strategies/mi_estrategia.py"
            className="w-full bg-[#071118] border border-emerald-500/40 rounded px-2 py-1 text-[11px] font-mono text-emerald-100 placeholder-slate-500 outline-none"
          />
        </form>
      )}

      <div className="flex-1 overflow-y-auto scrollbar-hidden p-1.5 space-y-0.5">
        {renderNode(tree, 0)}
      </div>
    </div>
  )
}
