"use client"

import React from "react"

// Paleta de acentos para diferenciar títulos y etiquetas por color. Se rota
// según el orden de aparición, de modo que cada sección/encabezado recibe un
// tono distinto y el informe se escanea de un vistazo.
const HEADING_COLORS = [
  "#00f5c4", // cyan terminal
  "#7dd3fc", // sky
  "#c4b5fd", // violet
  "#fca5a5", // rose
  "#fdba74", // amber
  "#86efac", // green
  "#f0abfc", // fuchsia
]

// Color de acento DETERMINISTA segun el texto: la misma cadena siempre recibe
// el mismo tono, sin importar el orden ni desde donde se re-parsea. Esto evita
// que los encabezados "salten" de color durante el streaming (render por bloques)
// y que el formato cambie al sellar un bloque (previene el 'temblor' visual).
function accentFor(str) {
  const s = str || ""
  let h = 0
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0
  return HEADING_COLORS[h % HEADING_COLORS.length]
}

/**
 * ESTABILIZACIÓN DE LA COLA (anti-parpadeo en streaming):
 * La ÚLTIMA línea de un bloque activo puede contener marcadores AÚN INCOMPLETOS
 * (`**negrita` sin cerrar, `` `código `` sin cerrar, `[link](url` sin paréntesis).
 * Sin esta limpieza, el renderer muestra los asteriscos/backticks LITERALES y al
 * completarse el marcador los formatea: asteriscos que aparecen/desaparecen y
 * saltos de ancho en cada frame del pacer (60fps) = parpadeo y temblor.
 *
 * Aquí se eliminan SOLO los openers colgantes de la cola: el texto se lee limpio
 * mientras se escribe y el formato entra de forma natural cuando el marcador se
 * completa (transición sin reflow). Las líneas SELLADAS nunca se tocan.
 *
 * Reglas de paridad (conteo no superposto):
 *  - backticks impares  -> se elimina el último backtick (opener sin cerrar)
 *  - '**' impares       -> se eliminan las dos asteriscas del último opener
 *  - enlaces '[txt](url' sin ')' final -> se deja solo el texto del enlace
 *  - '*' sueltos impares (siempre que el carácter anterior sea inicio/espacio,
 *    para no romper multiplicaciones tipo "2*3") -> se elimina el último
 */
export function stabilizeTailLine(line) {
  if (!line) return line
  let out = line

  // Inline code: paridad de backticks.
  const btCount = (out.match(/`/g) || []).length
  if (btCount % 2 === 1) {
    const idx = out.lastIndexOf("`")
    out = out.slice(0, idx) + out.slice(idx + 1)
  }

  // Enlace incompleto al final: [texto](url sin paréntesis de cierre.
  const linkTail = out.match(/\[([^\]\[]*)\]\([^)\s]*$/)
  if (linkTail) {
    out = out.slice(0, linkTail.index) + linkTail[1]
  }

  // Negrita '**': paridad de ocurrencias no superpuestas.
  const boldMatches = out.match(/\*\*/g)
  if (boldMatches && boldMatches.length % 2 === 1) {
    const idx = out.lastIndexOf("**")
    out = out.slice(0, idx) + out.slice(idx + 2)
  }

  // Italics '*' sueltos: solo si el opener va precedido de inicio/espacio
  // (regla de enumeración de Markdown; protege "2*3" y similares).
  const starCount = (out.match(/\*/g) || []).length
  if (starCount % 2 === 1) {
    const idx = out.lastIndexOf("*")
    if (idx === 0 || /\s/.test(out[idx - 1])) {
      out = out.slice(0, idx) + out.slice(idx + 1)
    }
  }
  return out
}

// Convierte enlaces markdown [texto](http...) en <a> clicables (nueva pestana).
const LINK_RE = /\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g

function withLinks(str, key) {
  if (!str || str.indexOf("](") === -1) return [str]
  const out = []
  let last = 0
  let k = 0
  let m
  LINK_RE.lastIndex = 0
  while ((m = LINK_RE.exec(str)) !== null) {
    if (m.index > last) out.push(str.slice(last, m.index))
    out.push(
      <a
        key={`${key}-link-${k++}`}
        href={m[2]}
        target="_blank"
        rel="noopener noreferrer"
        className="text-[#7dd3fc] underline decoration-[#7dd3fc]/40 underline-offset-2 hover:text-[#bae6fd] break-words"
      >
        {m[1]}
      </a>,
    )
    last = m.index + m[0].length
  }
  if (last < str.length) out.push(str.slice(last))
  return out
}

/**
 * Renderizador de Markdown adaptado a la estética Anthropic / Synapse Terminal.
 * Procesa encabezados, tablas, bloques de código, listas y citas con tipografía
 * de alta legibilidad, espaciado refinado y acentos cyan neón.
 */
export function renderMarkdown(text, currentSymbol, currentInterval, options = {}) {
  if (!text) return null
  const lines = text.split("\n")

  // Estabilización de cola SOLO para el bloque activo del streaming: la última
  // línea puede traer marcadores incompletos que parpadearían en cada frame.
  // Nunca se aplica dentro de un code fence abierto (el código va literal).
  if (options.stabilizeTail && lines.length > 0) {
    let fences = 0
    for (const ln of lines) {
      if (ln.trim().startsWith("```")) fences++
    }
    if (fences % 2 === 0) {
      lines[lines.length - 1] = stabilizeTailLine(lines[lines.length - 1])
    }
  }

  const elements = []
  let listItems = []
  let tableRows = []
  let inTable = false
  let inCodeBlock = false
  let codeBlockLines = []
  let codeBlockLang = ""
  let codeBlockKey = "code"

  const flushList = () => {
    if (listItems.length > 0) {
      elements.push(
        <ul
          key={`ul-${elements.length}`}
          className="my-2.5 ml-5 space-y-1.5 list-disc marker:text-[#00f5c4] text-slate-300 text-[15px] sm:text-[16px] leading-[1.7] font-sans"
        >
          {listItems}
        </ul>
      )
      listItems = []
    }
  }

  const flushTable = () => {
    if (tableRows.length > 0) {
      elements.push(
        <div
          key={`table-${elements.length}`}
          className="my-3 overflow-x-auto border border-[#16283d] rounded-lg bg-[#050c14] shadow-sm"
        >
          <table className="w-full text-left border-collapse text-[11.5px] font-mono">
            <tbody>
              {tableRows.map((row, rIdx) => {
                const isHeader = rIdx === 0
                const isSeparator = row.every((cell) => cell.includes("---"))
                if (isSeparator) return null
                return (
                  <tr
                    key={rIdx}
                    className={
                      isHeader
                        ? "bg-[#0b1622] border-b border-[#16283d] text-[#00f5c4] font-semibold"
                        : "border-b border-[#132235]/60 hover:bg-[#091522]/50 transition-colors"
                    }
                  >
                    {row.map((cell, cIdx) => (
                      <td
                        key={cIdx}
                        className={`px-3 py-2 ${
                          isHeader ? "text-[#00f5c4] font-bold" : "text-slate-300"
                        }`}
                      >
                        {formatInline(cell.trim(), `${rIdx}-${cIdx}`)}
                      </td>
                    ))}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )
      tableRows = []
      inTable = false
    }
  }

  const formatInline = (line, keyPrefix) => {
    let result = []
    let keyIdx = 0

    // Inline code (`text`)
    const partsCode = line.split(/(`.*?`)/)
    partsCode.forEach((part) => {
      if (part.startsWith("`") && part.endsWith("`") && part.length >= 2) {
        result.push(
          <code
            key={`${keyPrefix}-c-${keyIdx++}`}
            className="px-1.5 py-0.5 rounded bg-[#0b1622] text-[#00f5c4] border border-[#16283d] font-mono text-[11px]"
          >
            {part.slice(1, -1)}
          </code>
        )
      } else {
        // Bold (**text**)
        const partsBold = part.split(/(\*\*.*?\*\*)/)
        partsBold.forEach((bPart) => {
          if (bPart.startsWith("**") && bPart.endsWith("**") && bPart.length >= 4) {
            const rawBold = bPart.slice(2, -2)
            if (rawBold.endsWith(":")) {
              const accent = accentFor(rawBold)
              result.push(
                <strong key={`${keyPrefix}-label-${keyIdx++}`} style={{ color: accent }} className="font-semibold tracking-wide">
                  {rawBold}
                </strong>
              )
            } else if (rawBold === currentSymbol || rawBold.includes("USDT") || rawBold.includes("/")) {
              result.push(
                <strong key={`${keyPrefix}-b-${keyIdx++}`} className="text-white font-semibold tracking-wide">
                  {rawBold}
                </strong>
              )
            } else if (
              rawBold.toLowerCase().includes("minuto") ||
              rawBold.toLowerCase().includes("hora") ||
              rawBold === currentInterval
            ) {
              result.push(
                <span
                  key={`${keyPrefix}-badge-${keyIdx++}`}
                  className="inline-flex mx-1 px-1.5 py-0.5 rounded bg-[#00f5c4]/10 text-[#00f5c4] border border-[#00f5c4]/20 font-mono text-[11px] font-semibold"
                >
                  {rawBold}
                </span>
              )
            } else {
              result.push(
                <strong key={`${keyPrefix}-b-${keyIdx++}`} className="font-semibold text-white">
                  {rawBold}
                </strong>
              )
            }
          } else {
            // Italics (*text*)
            const partsItalic = bPart.split(/(\*.*?\*)/)
            partsItalic.forEach((iPart) => {
              if (iPart.startsWith("*") && iPart.endsWith("*") && iPart.length >= 2) {
                result.push(
                  <em key={`${keyPrefix}-i-${keyIdx++}`} className="italic text-slate-400">
                    {iPart.slice(1, -1)}
                  </em>
                )
              } else if (iPart) {
                result.push(...withLinks(iPart, `${keyPrefix}-t-${keyIdx++}`))
              }
            })
          }
        })
      }
    })
    return result.length > 0 ? result : line
  }

  lines.forEach((line, i) => {
    const trimmed = line.trim()

    // Code blocks. La key es la del APERTURA (estable entre frames): al cerrarse
    // el fence el elemento se actualiza en su sitio en vez de remontarse (sin
    // flash). La cabecera de idioma se renderiza también en el fence ABIERTO
    // para que no "aparezca" de golpe al cerrarse (salto de altura).
    if (trimmed.startsWith("```")) {
      if (inCodeBlock) {
        elements.push(
          <div key={codeBlockKey} className="my-3 rounded-lg bg-[#04080c] border border-[#16283d] overflow-hidden">
            {codeBlockLang && (
              <div className="px-3 py-1 bg-[#0b1622] border-b border-[#16283d] text-[10px] text-[#00f5c4] font-mono uppercase tracking-wider">
                {codeBlockLang}
              </div>
            )}
            <pre className="p-3 overflow-x-auto text-[12px] text-slate-200 font-mono leading-relaxed">
              <code>{codeBlockLines.join("\n")}</code>
            </pre>
          </div>
        )
        inCodeBlock = false
        codeBlockLines = []
        codeBlockLang = ""
      } else {
        flushList()
        flushTable()
        inCodeBlock = true
        codeBlockKey = `code-open-${i}`
        codeBlockLang = trimmed.slice(3).trim()
      }
      return
    }

    if (inCodeBlock) {
      codeBlockLines.push(line)
      return
    }

    // Table parsing: una línea que EMPIEZA por '|' pertenece a la tabla aunque
    // aún esté streameando (falta el pipe final). Antes exigía ambos pipes y la
    // fila parpadeaba como párrafo hasta que llegaba el pipe de cierre y
    // saltaba de golpe a tabla (el temblor más grande en informes tabulares).
    if (trimmed.startsWith("|")) {
      flushList()
      inTable = true
      let cells = trimmed.split("|")
      if (cells.length && cells[0].trim() === "") cells.shift()
      if (cells.length && cells[cells.length - 1].trim() === "") cells.pop()
      tableRows.push(cells)
      return
    } else if (inTable) {
      flushTable()
    }

    // Headings. El acento se hashea sobre un PREFIJO FIJO (primeros 6 chars) en
    // vez del texto completo: mientras el heading se escribe, el prefijo se
    // estabiliza a los ~3 tokens y el color queda LOCKED hasta el sellado del
    // bloque (hashear el texto creciente hacía cambiar el color en cada frame).
    if (trimmed.startsWith("### ")) {
      flushList()
      elements.push(
        <h4 key={i} style={{ color: accentFor(trimmed.slice(0, 6)) }} className="font-semibold text-[16px] mt-4 mb-2 flex items-center gap-2 font-sans tracking-tight">
          <span className="inline-block w-1 h-3.5 rounded-sm bg-current opacity-70" />
          {formatInline(trimmed.slice(4), i)}
        </h4>
      )
    } else if (trimmed.startsWith("## ")) {
      flushList()
      elements.push(
        <h3 key={i} style={{ color: accentFor(trimmed.slice(0, 6)) }} className="font-bold text-[17px] mt-5 mb-2.5 border-b border-[#16283d] pb-1.5 tracking-tight font-sans">
          {formatInline(trimmed.slice(3), i)}
        </h3>
      )
    } else if (trimmed.startsWith("# ")) {
      flushList()
      elements.push(
        <h2 key={i} style={{ color: accentFor(trimmed.slice(0, 6)) }} className="font-bold text-[19px] mt-6 mb-3 tracking-tight font-sans">
          {formatInline(trimmed.slice(2), i)}
        </h2>
      )
    } else if (/^[-*•](\s|$)/.test(trimmed)) {
      // El marcador solo ("-" a medio escribir) ya cuenta como ítem de lista:
      // antes parpadeaba párrafo->lista cuando llegaba el espacio.
      listItems.push(
        <li key={i} className="text-slate-300">
          {formatInline(trimmed.replace(/^[-*•]\s*/, ""), i)}
        </li>
      )
    } else if (/^\d+\.\s/.test(trimmed)) {
      flushList()
      elements.push(
        <div key={i} className="my-1.5 flex gap-2 text-[15px] sm:text-[16px] leading-[1.7] font-sans">
          <span className="text-[#00f5c4] font-mono font-bold flex-shrink-0 mt-0.5">{trimmed.match(/^\d+\./)[0]}</span>
          <span className="text-slate-300">{formatInline(trimmed.replace(/^\d+\.\s/, ""), i)}</span>
        </div>
      )
    } else if (trimmed.startsWith("> ")) {
      flushList()
      elements.push(
        <blockquote key={i} className="pl-3 border-l-2 border-[#00f5c4] my-2.5 text-slate-300 italic bg-[#00f5c4]/5 py-2 pr-3 rounded-r text-[15px] sm:text-[16px] leading-[1.7] font-sans">
          {formatInline(trimmed.slice(2), i)}
        </blockquote>
      )
    } else if (trimmed === "") {
      flushList()
      elements.push(<div key={i} className="h-2" />)
    } else {
      flushList()
      elements.push(
        <p key={i} className="text-slate-200 my-1.5 leading-[1.7] text-[15px] sm:text-[16px] font-sans">
          {formatInline(trimmed, i)}
        </p>
      )
    }
  })

  if (inCodeBlock) {
    elements.push(
      <div key={codeBlockKey} className="my-3 rounded-lg bg-[#04080c] border border-[#16283d] overflow-hidden">
        {codeBlockLang && (
          <div className="px-3 py-1 bg-[#0b1622] border-b border-[#16283d] text-[10px] text-[#00f5c4] font-mono uppercase tracking-wider">
            {codeBlockLang}
          </div>
        )}
        <pre className="p-3 overflow-x-auto text-[12px] text-slate-200 font-mono leading-relaxed">
          <code>{codeBlockLines.join("\n")}</code>
        </pre>
      </div>
    )
  }

  flushList()
  flushTable()
  return elements
}

/**
 * Divide el texto en BLOQUES de markdown de alto nivel (separados por linea en
 * blanco), manteniendo un fenced code block (``` ... ```) como UN solo bloque.
 * El ultimo bloque es el 'activo' (el que aun crece durante el stream); los
 * demas quedan 'sellados' y su contenido ya no cambia.
 */
export function splitMarkdownBlocks(text) {
  if (!text) return []
  const lines = text.split("\n")
  const blocks = []
  let cur = []
  let inFence = false
  for (const line of lines) {
    const t = line.trim()
    if (t.startsWith("```")) {
      inFence = !inFence
      cur.push(line)
      continue
    }
    if (!inFence && t === "") {
      if (cur.length) {
        blocks.push(cur.join("\n"))
        cur = []
      }
      continue
    }
    cur.push(line)
  }
  if (cur.length) blocks.push(cur.join("\n"))
  return blocks
}

// Un bloque ya sellado: React.memo evita re-parsearlo/re-renderizarlo cuando
// cambia solo el bloque activo, de modo que el DOM dibujado queda estable y no
// 'tiembla'. El costo por frame pasa a ser O(bloque activo), no O(documento).
// `stabilizeTail` limpia los marcadores incompletos de la última línea: se pasa
// SOLO al bloque activo (el último), y también al último bloque de mensajes ya
// completos para que la transición typing->commit sea idéntica píxel a píxel.
const MemoBlock = React.memo(function MemoBlock({ text, currentSymbol, currentInterval, stabilizeTail }) {
  return <>{renderMarkdown(text, currentSymbol, currentInterval, { stabilizeTail })}</>
})

/**
 * Renderizador INCREMENTAL para streaming con formato EN VIVO (estilo ChatGPT):
 * parsea por bloques, memoiza los sellados y solo re-renderiza el ultimo. Da
 * markdown formateado mientras escriben, con bajo CPU y sin saltos de layout.
 */
export const StreamingMarkdown = React.memo(function StreamingMarkdown({ text, currentSymbol, currentInterval }) {
  const blocks = React.useMemo(() => splitMarkdownBlocks(text), [text])
  return (
    <>
      {blocks.map((block, i) => (
        <MemoBlock
          key={i}
          text={block}
          currentSymbol={currentSymbol}
          currentInterval={currentInterval}
          stabilizeTail={i === blocks.length - 1}
        />
      ))}
    </>
  )
})
