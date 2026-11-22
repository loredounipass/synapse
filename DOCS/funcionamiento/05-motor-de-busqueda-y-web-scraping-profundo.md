# Motor de Búsqueda y Web Scraping Profundo

## 1. Visión y Capacidades del Sistema de Búsqueda y Lectura

El Agente Woody no está restringido a los datos numéricos en pantalla ni a información histórica congelada. Cuenta con dos capacidades agénticas avanzadas para interactuar con la web:

1. **Búsqueda Web Genuina (`web_search.py`)**: Ejecuta consultas booleanas con operadores avanzados sobre DuckDuckGo y SerpAPI sin restricciones artificiales ni sesgos a redes sociales.
2. **Navegación y Web Scraping Profesional (`web_scraper.py`)**: Permite al agente entrar dentro de cualquier sitio web, leer artículos completos, documentación o reportes financieros, extraer su contenido en Markdown limpio, navegar entre subpáginas (`/paginas`) e inspeccionar enlaces internos.

```mermaid
flowchart LR
    subgraph WOODY ["Agente Woody (LLM)"]
        DECISION{"¿Requiere contexto externo?"}
    end

    subgraph DISCOVERY ["Fase de Descubrimiento"]
        SEARCH_TOOL["Tool: web_search(query, search_type)"]
        ENGINES["DuckDuckGo API / SerpAPI"]
        SEARCH_RESULTS["Lista de Enlaces Relevantes"]
    end

    subgraph DEEP_READ ["Fase de Lectura Profunda & Scraping"]
        SCRAPE_TOOL["Tool: fetch_web_page(url, subpath, chunk_index)"]
        ENGINE_SCRAPE["Web Scraper Engine (web_scraper.py)"]
        CLEAN_MD["Markdown Estructurado + Enlaces Internos"]
    end

    WOODY --> DECISION
    DECISION -- "Buscar noticias / macro" --> SEARCH_TOOL
    SEARCH_TOOL --> ENGINES --> SEARCH_RESULTS
    SEARCH_RESULTS -. Proporciona URLs .-> SCRAPE_TOOL

    DECISION -- "Inspeccionar URL específica" --> SCRAPE_TOOL
    SCRAPE_TOOL --> ENGINE_SCRAPE --> CLEAN_MD
    CLEAN_MD --> WOODY
```

---

## 2. Motor de Búsqueda Web (`services/chat/web_search.py`)

### Operadores Avanzados Soportados
El modelo está capacitado para formular búsquedas con sintaxis profesional de motores de búsqueda:
- **`site:dominio.com`**: Restringe la búsqueda exclusivamente a una fuente institucional (ej: `site:coindesk.com ethereum upgrade`, `site:sec.gov binance settlement`).
- **`"comillas exactas"`**: Exige la aparición literal de frases o términos técnicos.
- **`-término`**: Excluye palabras no deseadas o ruido de la búsqueda.
- **`OR / AND`**: Lógica booleana para combinar activos correlacionados (ej: `bitcoin ETF inflow OR outflow`).

### Tipos de Búsqueda (`search_type`)
- **`news`**: Prioriza noticias recientes con fecha y actualidad inmediata (últimas horas o días).
- **`web`**: Busca documentación técnica, informes fundamentales, análisis macroeconómicos y artículos en profundidad.

---

## 3. Motor de Web Scraping Resiliente (`services/chat/web_scraper.py`)

El archivo [`backend/services/chat/web_scraper.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/chat/web_scraper.py) implementa un motor de extracción web diseñado específicamente para alimentar a modelos LLM sin desperdiciar tokens de contexto.

### 3.1. Resiliencia de Conexión y Anti-Bloqueo
Para garantizar que las peticiones no sean bloqueadas por cortafuegos o servidores web estándar:
- **SSL Context Resiliente**: Crea un contexto SSL con verificación flexible (`CERT_NONE`) para evitar errores en certificados corporativos o sitios con configuraciones TLS no estándar.
- **Rotación de User-Agents**: Emula navegadores reales (Chrome en Windows 11, macOS Safari, Linux Firefox) junto con cabeceras `Accept-Language: en-US,en;q=0.9,es;q=0.8` y `Sec-Ch-Ua`.
- **Descompresión Transparente**: Soporta nativamente respuestas comprimidas en `gzip` y `deflate`.

### 3.2. Limpieza de Ruido y Extracción Semántica (BeautifulSoup)
Las páginas web contienen miles de líneas irrelevantes (menús de navegación, scripts de analíticas, publicidad, popups de cookies y pies de página). El scraper remueve automáticamente:
```python
STRIP_TAGS = ['script', 'style', 'nav', 'header', 'footer', 'aside', 
              'noscript', 'iframe', 'svg', 'button', 'form']
```
Posteriormente, prioriza las etiquetas de contenido semántico principal (`<article>`, `<main>`, `[role="main"]`, `#content`) para extraer únicamente la sustancia del artículo.

### 3.3. Transformación a Markdown Estructurado
El contenido purificado se convierte a Markdown estándar:
- Encabezados (`<h1>` a `<h6>`) transformados a `#`, `##`, `###`.
- Párrafos limpios con espaciado uniforme.
- Tablas HTML completas convertidas a tablas Markdown legibles (`| Columna | ... |`).
- Listas ordenadas y viñetas conservadas.
- Bloques de código con triple comilla invertida.

### 3.4. Descubrimiento de Enlaces Internos (`internal_links`)
Uno de los mayores diferenciales de Synapse es que el scraper extrae los hipervínculos internos del sitio web inspeccionado, resolviendo URLs relativas a absolutas:
```json
"internal_links": [
    {"text": "Financial Statements Q3", "url": "https://company.com/investors/q3-report"},
    {"text": "Tokenomics and Vesting", "url": "https://protocol.io/docs/tokenomics"}
]
```
Esto permite al Agente Woody **navegar dentro del sitio web**, descubriendo rutas secundarias (`subpaths`) y profundizando en la documentación de manera autónoma.

### 3.5. Sistema de Chunking Inteligente
Para no saturar la ventana de contexto del LLM con artículos o libros blancos extensos:
- El contenido se divide en **chunks de 1200 palabras** preservando los límites de los párrafos.
- La herramienta `fetch_web_page` admite el parámetro `chunk_index` (0, 1, 2...).
- Si el documento tiene más de 1200 palabras, el scraper notifica:
  `"has_more_chunks": true, "total_chunks": 4, "current_chunk": 0`
  El agente puede solicitar la siguiente parte si requiere leer el documento completo.

---

## 4. Definición de la Tool para el LLM (`fetch_web_page`)

Inyectada en [`services/chat/tools.py`](file:///c:/Users/erick/Downloads/synapse/backend/services/chat/tools.py), la herramienta se describe al modelo de la siguiente forma:

```json
{
  "type": "function",
  "function": {
    "name": "fetch_web_page",
    "description": "Fetch, extract and read clean full text content from any web page URL. Supports navigating to subpaths, pagination chunks, and returns categorized internal links.",
    "parameters": {
      "type": "object",
      "properties": {
        "url": {
          "type": "string",
          "description": "The target website URL (e.g. 'https://coindesk.com/...')"
        },
        "subpath": {
          "type": "string",
          "description": "Optional subpath to navigate within the same site (e.g. '/whitepaper')"
        },
        "chunk_index": {
          "type": "integer",
          "description": "Page chunk to read (0-indexed). Defaults to 0."
        }
      },
      "required": ["url"]
    }
  }
}
```

---

## 5. Visualización Interactiva en el Frontend

Cuando el agente ejecuta una acción de scraping web:
1. El backend emite un evento SSE:
   ```json
   {
     "type": "tool",
     "tool": "fetch_web_page",
     "target_url": "https://ethereum.org/en/roadmap/",
     "subpath": "/scaling",
     "title": "Scaling Ethereum Roadmap",
     "word_count": 2840,
     "chunks_count": 3
   }
   ```
2. El componente [`frontend/components/chat/ChatMessageList.js`](file:///c:/Users/erick/Downloads/synapse/frontend/components/chat/ChatMessageList.js) intercepta el evento y renderiza una tarjeta interactiva con temática Glassmorphism:
   - Icono distintivo de navegación web (`Globe` / `Compass`).
   - Título y dominio de la página inspeccionada.
   - Píldoras de metadatos (Total de palabras leídas, número de partes).
   - Enlace externo con clic directo para que el usuario pueda abrir la fuente original en su navegador.
