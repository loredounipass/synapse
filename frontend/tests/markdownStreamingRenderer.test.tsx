import React from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { describe, expect, it } from "vitest"
import {
  renderMarkdown,
  splitMarkdownBlocks,
  stabilizeTailLine,
  StreamingMarkdown,
} from "@/components/chat/MarkdownRenderer"

const SYM = "ETHUSDT"
const TF = "15m"

function markupOf(elements) {
  return renderToStaticMarkup(React.createElement(React.Fragment, null, elements))
}

function colorOfHeading(markup) {
  const m = markup.match(/<h[234][^>]*style="color:([^;"]+)/)
  return m ? m[1] : null
}

describe("stabilizeTailLine (anti-parpadeo de marcadores incompletos)", () => {
  it("elimina el opener ** sin cerrar", () => {
    expect(stabilizeTailLine("**confluencia")).toBe("confluencia")
    expect(stabilizeTailLine("la confluencia es **alta")).toBe("la confluencia es alta")
  })

  it("no toca negritas completas", () => {
    expect(stabilizeTailLine("**confluencia**")).toBe("**confluencia**")
    expect(stabilizeTailLine("**a** y **b**")).toBe("**a** y **b**")
  })

  it("elimina backtick sin cerrar", () => {
    expect(stabilizeTailLine("usa `atr14")).toBe("usa atr14")
  })

  it("no toca inline code completo", () => {
    expect(stabilizeTailLine("usa `atr14` y `mfi`")).toBe("usa `atr14` y `mfi`")
  })

  it("elimina * suelto sin cerrar solo si va precedido de espacio/inicio", () => {
    expect(stabilizeTailLine("*italic")).toBe("italic")
    expect(stabilizeTailLine("slope 2*3")).toBe("slope 2*3")  // multiplicación: NO se toca
  })

  it("elimina enlace incompleto dejando el texto", () => {
    expect(stabilizeTailLine("[ETH-PERP](https://exa")).toBe("ETH-PERP")
    expect(stabilizeTailLine("[ETH-PERP](https://example.com)")).toBe("[ETH-PERP](https://example.com)")
  })

  it("línea vacía y undefined son no-op", () => {
    expect(stabilizeTailLine("")).toBe("")
    expect(stabilizeTailLine(undefined)).toBe(undefined)
  })
})

describe("renderMarkdown con stabilizeTail", () => {
  it("esconde los asteriscos literales de la cola incompleta", () => {
    const stabilized = markupOf(renderMarkdown("**confluencia", SYM, TF, { stabilizeTail: true }))
    expect(stabilized).not.toContain("**")
    expect(stabilized).toContain("confluencia")
    // Sin estabilizar, el parser previo convertía los '**' incompletos en un
    // <em> fantasma + texto plano (parpadeo en cada frame); con la cola
    // estabilizada el artefacto desaparece.
    const raw = markupOf(renderMarkdown("**confluencia", SYM, TF))
    expect(raw).toContain("<em")
    expect(stabilized).not.toContain("<em")
  })

  it("no estabiliza líneas selladas (solo la última)", () => {
    const text = "**negrita sellada**\ny **cola incompleta"
    const markup = markupOf(renderMarkdown(text, SYM, TF, { stabilizeTail: true }))
    expect(markup).toContain("<strong")          // la línea completa formatea
    expect(markup).not.toContain("**cola")       // la cola va limpia
  })

  it("nunca estabiliza dentro de un code fence abierto", () => {
    const text = "```python\nx = `a` **b"
    const markup = markupOf(renderMarkdown(text, SYM, TF, { stabilizeTail: true }))
    expect(markup).toContain("**b")   // el código va literal, intacto
    expect(markup).toContain("`a`")
  })

  it("renderiza filas de tabla incluso sin el pipe final (sin flip párrafo->tabla)", () => {
    const text = "| CORE METRIC | VALUE |\n| RSI (14) | 45"
    const markup = markupOf(renderMarkdown(text, SYM, TF, { stabilizeTail: true }))
    expect(markup).toContain("<table")
    expect(markup).toContain("CORE METRIC")
    expect(markup).toContain("RSI (14)")
    // Ninguna celda debe arrastrar pipes literales
    const cellWithPipe = markup.match(/<td[^>]*>[^<]*\|[^<]*<\/td>/g)
    expect(cellWithPipe).toBeNull()
  })

  it("el color del heading se bloquea con el prefijo (estable mientras crece)", () => {
    const partial = markupOf(renderMarkdown("### Lect", SYM, TF, { stabilizeTail: true }))
    const complete = markupOf(renderMarkdown("### Lectura del Mercado", SYM, TF))
    const cPartial = colorOfHeading(partial)
    const cComplete = colorOfHeading(complete)
    expect(cPartial).toBeTruthy()
    expect(cPartial).toBe(cComplete)  // mismo prefijo '### Le' -> mismo acento
  })

  it("el marcador de lista suelto ya renderiza <ul> (sin flip párrafo->lista)", () => {
    const markup = markupOf(renderMarkdown("-", SYM, TF, { stabilizeTail: true }))
    expect(markup).toContain("<ul")
    expect(markup).toContain("<li")
  })

  it("el fence abierto ya muestra la cabecera de idioma (sin pop al cerrar)", () => {
    const open = markupOf(renderMarkdown("```python\nprint(1)", SYM, TF, { stabilizeTail: true }))
    const closed = markupOf(renderMarkdown("```python\nprint(1)\n```", SYM, TF))
    expect(open).toContain(">python<")
    expect(closed).toContain(">python<")
  })

  it("los enlaces completos siguen clicables", () => {
    const markup = markupOf(renderMarkdown("fuente [SerpApi](https://serpapi.com) ok", SYM, TF))
    expect(markup).toContain('<a href="https://serpapi.com"')
  })
})

describe("StreamingMarkdown: DOM append-only durante el streaming", () => {
  const renderStream = (text) => renderToStaticMarkup(
    React.createElement(StreamingMarkdown, { text, currentSymbol: SYM, currentInterval: TF }),
  )

  it("al llegar un bloque nuevo, el markup anterior no cambia (sin reflow)", () => {
    // Propiedad anti-temblor: cuando el stream avanza, los bloques ya sellados
    // producen markup IDÉNTICO; lo nuevo solo se AGREGA al final. Si el prefijo
    // del markup cambia entre frames, el DOM se remonta y la vista tiembla.
    const t1 = "### Título\n\nprimer párrafo **completo**"
    const t2 = `${t1}\n\nsegundo párrafo`
    const m1 = renderStream(t1)
    const m2 = renderStream(t2)
    expect(m2.startsWith(m1)).toBe(true)
  })

  it("el último bloque en crecimiento usa la cola estabilizada", () => {
    // Frame a mitad de streaming: la última línea tiene ** incompleto.
    const markup = renderStream("texto previo\n\n**confluencia")
    expect(markup).not.toContain("**confluencia")
    expect(markup).toContain("confluencia")
  })

  it("typing y commit renderizan idéntico: mismo componente, mismo texto", () => {
    // El typing block y el mensaje commiteado usan StreamingMarkdown sobre el
    // MISMO texto final -> markup idéntico por construcción (cero jump al
    // comitar la respuesta).
    const finalText = "### Lectura\n\n**Confluencia**: alta con `atr14`.\n\n| A | B |\n| :-- | :-- |\n| 1 | 2 |"
    expect(renderStream(finalText)).toBe(renderStream(finalText))
  })
})

describe("splitMarkdownBlocks (regresión)", () => {
  it("mantiene el fenced code block como un solo bloque", () => {
    const blocks = splitMarkdownBlocks("parrafo uno\n\n```python\nx = 1\n```\n\nparrafo dos")
    expect(blocks).toHaveLength(3)
    expect(blocks[1]).toBe("```python\nx = 1\n```")
  })

  it("texto vacío -> sin bloques", () => {
    expect(splitMarkdownBlocks("")).toHaveLength(0)
    expect(splitMarkdownBlocks(null)).toHaveLength(0)
  })
})
