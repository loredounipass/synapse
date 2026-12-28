"""Motor de Scraping y Extracción Web para el agente de chat.

Permite al agente entrar a URLs descubiertas o provistas, extraer el contenido
legible estructurado en Markdown (descartando scripts, navegación, estilos y banners),
navegar entre subpáginas / rutas internas del mismo sitio y paginar contenidos extensos.
"""

import html
import logging
import re
import threading
import time
from urllib.parse import urljoin, urlparse

import requests
from requests.adapters import HTTPAdapter

from services.chat.search_config import _TIMEOUT
from services.chat.search_ddg import _rotate_ua
from services.chat.search_html import _clean, _is_junk

logger = logging.getLogger(__name__)

__all__ = ["fetch_web_page"]

# Límite máximo de descarga para no saturar memoria (2.5 MB)
_MAX_DOWNLOAD_BYTES = 2_500_000
_SCRAPER_MAX_REDIRECTS = 5
_SCRAPER_RETRYABLE_STATUS = frozenset({502, 503, 504})
# Extensiones no navegables que se filtran al extraer enlaces internos
_IGNORED_EXTENSIONS = (
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".ico",
    ".css", ".js", ".json", ".xml", ".zip", ".tar", ".gz",
    ".mp3", ".mp4", ".wav", ".avi", ".mov", ".woff", ".woff2", ".ttf",
)

_SCRAPER_SESSION_LOCK = threading.Lock()
_SCRAPER_SESSION = None


def _get_scraper_session() -> requests.Session:
    """Devuelve una sesión HTTP con keep-alive y verificación TLS estricta."""
    global _SCRAPER_SESSION
    if _SCRAPER_SESSION is not None:
        return _SCRAPER_SESSION
    with _SCRAPER_SESSION_LOCK:
        if _SCRAPER_SESSION is None:
            sess = requests.Session()
            sess.verify = True
            sess.max_redirects = _SCRAPER_MAX_REDIRECTS
            sess.headers.update({"Connection": "keep-alive"})
            adapter = HTTPAdapter(pool_connections=8, pool_maxsize=16, max_retries=0)
            sess.mount("https://", adapter)
            sess.mount("http://", adapter)
            _SCRAPER_SESSION = sess
    return _SCRAPER_SESSION


def _extract_title(html_raw: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", html_raw, re.IGNORECASE | re.DOTALL)
    if m:
        return _clean(m.group(1))
    # Fallback a og:title o h1
    m_og = re.search(r'<meta[^>]*property=["\']og:title["\'][^>]*content=["\'](.*?)["\']', html_raw, re.IGNORECASE)
    if m_og:
        return _clean(m_og.group(1))
    m_h1 = re.search(r"<h1[^>]*>(.*?)</h1>", html_raw, re.IGNORECASE | re.DOTALL)
    if m_h1:
        return _clean(m_h1.group(1))
    return ""


def _extract_internal_links(html_raw: str, base_url: str) -> list[dict]:
    """Extrae hasta 20 enlaces internos relevantes para que el modelo navegue."""
    parsed_base = urlparse(base_url)
    base_netloc = parsed_base.netloc.lower()
    seen_paths = set()
    links = []

    for m in re.finditer(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', html_raw, re.IGNORECASE | re.DOTALL):
        href = m.group(1).strip()
        link_text = _clean(m.group(2))
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue

        resolved = urljoin(base_url, href)
        parsed_target = urlparse(resolved)

        # Solo enlaces del mismo host o subdominios inmediatos
        target_netloc = parsed_target.netloc.lower()
        if target_netloc != base_netloc and not target_netloc.endswith("." + base_netloc):
            continue

        path = parsed_target.path
        if not path or path == "/" or path in seen_paths:
            continue

        # Evitar archivos binarios / estáticos
        if any(path.lower().endswith(ext) for ext in _IGNORED_EXTENSIONS):
            continue

        seen_paths.add(path)
        title = link_text if (link_text and len(link_text) > 2) else path
        links.append({"path": path, "title": title[:80], "url": resolved})

        if len(links) >= 20:
            break

    return links


def _html_to_clean_markdown(html_raw: str) -> str:
    """Convierte HTML a Markdown legible y estructurado sin ruido."""
    # 1. Remover etiquetas que no aportan contenido de texto
    cleaned = re.sub(r"<(script|style|noscript|svg|iframe|header|footer|nav|aside|form)[^>]*>.*?</\1>", "", html_raw, flags=re.IGNORECASE | re.DOTALL)
    # Remover comentarios HTML
    cleaned = re.sub(r"<!--.*?-->", "", cleaned, flags=re.DOTALL)

    # 2. Convertir encabezados
    for lvl in range(6, 0, -1):
        cleaned = re.sub(
            rf"<h{lvl}[^>]*>(.*?)</h{lvl}>",
            lambda m: f"\n\n{'#' * lvl} {_clean(m.group(1))}\n\n",
            cleaned,
            flags=re.IGNORECASE | re.DOTALL,
        )

    # 3. Convertir items de lista
    cleaned = re.sub(r"<li[^>]*>(.*?)</li>", lambda m: f"\n- {_clean(m.group(1))}", cleaned, flags=re.IGNORECASE | re.DOTALL)

    # 4. Convertir saltos y párrafos
    cleaned = re.sub(r"<br\s*/?>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"</p>", "\n\n", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"</div>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"</tr>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"</t[dh]>", " | ", cleaned, flags=re.IGNORECASE)

    # 5. Descartar cualquier tag remanente y decodificar entidades HTML
    text = re.sub(r"<[^>]+>", "", cleaned)
    text = html.unescape(text)

    # 6. Normalizar espaciado y saltos de línea repetidos
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    compact_lines = []
    blank_run = 0
    for line in lines:
        if not line:
            blank_run += 1
            if blank_run <= 2:
                compact_lines.append("")
        else:
            blank_run = 0
            compact_lines.append(line)

    return "\n".join(compact_lines).strip()


def _chunk_text(text: str, chunk_size: int = 4000) -> list[str]:
    """Divide el texto en fragmentos respetando párrafos dobles."""
    if not text:
        return [""]
    if len(text) <= chunk_size:
        return [text]

    chunks = []
    paragraphs = text.split("\n\n")
    current = []
    current_len = 0

    for p in paragraphs:
        p_len = len(p) + 2
        if current_len + p_len > chunk_size and current:
            chunks.append("\n\n".join(current).strip())
            current = [p]
            current_len = p_len
        else:
            current.append(p)
            current_len += p_len

    if current:
        chunks.append("\n\n".join(current).strip())

    return chunks if chunks else [text[:chunk_size]]


def fetch_web_page(url: str, subpath: str = None, chunk_index: int = 0, max_chars: int = 4000) -> dict:
    """Entra a una URL y extrae contenido limpio en Markdown con enlaces de navegación.

    url: URL base o completa.
    subpath: Subruta relativa opcional (ej: '/tokenomics', '/docs/architecture', '/page/2').
    chunk_index: Índice del fragmento paginado a devolver (base 0).
    max_chars: Tamaño aproximado de cada fragmento.
    """
    raw_url = (url or "").strip()
    if not raw_url:
        return {"error": "URL vacía", "url": "", "content": "", "word_count": 0}

    # Resolver subpath si fue provisto
    target_url = urljoin(raw_url, subpath.strip()) if subpath and subpath.strip() else raw_url
    parsed = urlparse(target_url)

    if parsed.scheme not in ("http", "https"):
        return {"error": f"Esquema de URL no válido: '{parsed.scheme}'. Use http o https.", "url": target_url, "content": ""}

    if _is_junk(target_url):
        return {"error": "URL identificada como recurso no navegable o anuncio", "url": target_url, "content": ""}

    _rotate_ua()
    from services.chat.search_ddg import _ACTIVE_UA

    headers = {
        "User-Agent": _ACTIVE_UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9,es;q=0.8",
        "Accept-Encoding": "gzip, deflate",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
    }

    session = _get_scraper_session()
    req_timeout = (5.0, float(_TIMEOUT + 4))
    html_text = ""

    for attempt in range(2):
        try:
            with session.get(
                target_url,
                headers=headers,
                timeout=req_timeout,
                stream=True,
                verify=True,
                allow_redirects=True,
            ) as resp:
                if resp.status_code in _SCRAPER_RETRYABLE_STATUS and attempt == 0:
                    time.sleep(0.5)
                    continue
                if resp.status_code >= 400:
                    logger.warning(f"[WebScraper] HTTP {resp.status_code} en {target_url[:50]}")
                    return {
                        "error": f"HTTP {resp.status_code}: No se pudo acceder a la página",
                        "url": target_url,
                        "content": "",
                    }

                content_type = (resp.headers.get("Content-Type") or "").lower()
                if (
                    "text/html" not in content_type
                    and "application/xhtml" not in content_type
                    and "text/plain" not in content_type
                ):
                    return {
                        "error": f"El tipo de contenido no es HTML o texto ({content_type})",
                        "url": target_url,
                        "content": "",
                    }

                chunks_raw = []
                total_read = 0
                for chunk in resp.iter_content(chunk_size=16384):
                    if not chunk:
                        continue
                    remaining = _MAX_DOWNLOAD_BYTES - total_read
                    if remaining <= 0:
                        break
                    chunks_raw.append(chunk[:remaining])
                    total_read += min(len(chunk), remaining)
                    if total_read >= _MAX_DOWNLOAD_BYTES:
                        break

                raw_bytes = b"".join(chunks_raw)
                charset = "utf-8"
                if "charset=" in content_type:
                    charset = content_type.split("charset=")[-1].split(";")[0].strip() or "utf-8"
                elif getattr(resp, "encoding", None):
                    charset = resp.encoding

                try:
                    html_text = raw_bytes.decode(charset, errors="replace")
                except Exception:
                    html_text = raw_bytes.decode("utf-8", errors="replace")
                break
        except requests.exceptions.SSLError as ssl_err:
            logger.warning(f"[WebScraper] Error TLS estricto en {target_url[:50]}: {ssl_err}")
            return {"error": f"Error de verificación TLS/SSL: {ssl_err}", "url": target_url, "content": ""}
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as net_err:
            if attempt == 0:
                time.sleep(0.5)
                continue
            logger.warning(f"[WebScraper] Error de red en {target_url[:50]}: {net_err}")
            return {"error": f"Error de conexión: {net_err}", "url": target_url, "content": ""}
        except Exception as e:
            logger.warning(f"[WebScraper] Excepción en {target_url[:50]}: {e}")
            return {"error": f"Fallo al leer la página: {str(e)}", "url": target_url, "content": ""}

    title = _extract_title(html_text)
    internal_links = _extract_internal_links(html_text, target_url)
    clean_markdown = _html_to_clean_markdown(html_text)

    # Fragmentación / paginación del contenido
    chunks = _chunk_text(clean_markdown, chunk_size=max(1000, max_chars))
    total_chunks = len(chunks)
    safe_index = max(0, min(chunk_index, total_chunks - 1))
    chunk_content = chunks[safe_index] if chunks else ""
    has_more = safe_index < (total_chunks - 1)

    words = len(clean_markdown.split())
    logger.info(f"[WebScraper] '{title[:35]}' ({words} words) -> chunk {safe_index + 1}/{total_chunks} en {target_url[:40]}")

    return {
        "url": target_url,
        "title": title or target_url,
        "content": chunk_content,
        "chunk_index": safe_index,
        "total_chunks": total_chunks,
        "has_more": has_more,
        "word_count": words,
        "internal_links": internal_links,
        "subpath_navigated": bool(subpath),
    }
