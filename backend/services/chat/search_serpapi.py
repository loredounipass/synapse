"""Cliente SerpApi (Google Search API) — fallback de la busqueda web.

Un solo GET a `search.json?engine=google` que devuelve `organic_results`. Se
usa cuando DuckDuckGo da 0 o esta bloqueado (IP de datacenter/Render), o como
proveedor principal si WEB_SEARCH_PROVIDER=serpapi. Requiere SERPAPI_API_KEY
(free tier 250/mes; se gasta lo minimo).

El modelo construye queries profesionales con operadores avanzados (site:,
terminos exactos, booleanos, exclusiones) que Google/SerpApi soporta nativamente.
"""

import logging
import threading
import time

import requests
from requests.adapters import HTTPAdapter

from services.chat.search_config import (
    _UA,
    _SERPAPI_API_KEY,
    _SERPAPI_ENDPOINT,
    _SERPAPI_TIMEOUT,
)
from services.chat.search_html import _clean, _is_junk

logger = logging.getLogger(__name__)

__all__ = ["_serp_search"]

_SERPAPI_RETRYABLE_STATUS = frozenset({502, 503, 504})
_SERPAPI_SESSION_LOCK = threading.Lock()
_SERPAPI_SESSION = None


def _get_serpapi_session() -> requests.Session:
    global _SERPAPI_SESSION
    if _SERPAPI_SESSION is not None:
        return _SERPAPI_SESSION
    with _SERPAPI_SESSION_LOCK:
        if _SERPAPI_SESSION is None:
            sess = requests.Session()
            sess.verify = True
            sess.headers.update({"Connection": "keep-alive"})
            adapter = HTTPAdapter(pool_connections=4, pool_maxsize=8, max_retries=0)
            sess.mount("https://", adapter)
            _SERPAPI_SESSION = sess
    return _SERPAPI_SESSION


def _serpapi_search(query_text, n, df=None, is_news=False):
    """Un solo GET al Search API de SerpApi (engine=google). Devuelve (results, err).

    results=None -> fallo de red/auth/cuota (caller cae a DDG).
    results=[]   -> SerpApi respondio OK pero sin items utiles.
    """
    params = {"engine": "google", "q": query_text, "num": str(n),
              "api_key": _SERPAPI_API_KEY, "hl": "en"}
    if df:
        params["tbs"] = "qdr:" + df
    if is_news:
        params["tbm"] = "nws"

    session = _get_serpapi_session()
    req_timeout = (5.0, float(_SERPAPI_TIMEOUT))
    headers = {"User-Agent": _UA, "Accept": "application/json"}

    data = None
    for attempt in range(2):
        try:
            resp = session.get(
                _SERPAPI_ENDPOINT,
                params=params,
                headers=headers,
                timeout=req_timeout,
                verify=True,
            )
            if resp.status_code in _SERPAPI_RETRYABLE_STATUS and attempt == 0:
                time.sleep(0.5)
                continue
            if resp.status_code >= 400:
                try:
                    err_body = resp.json()
                    detail = err_body.get("error") or err_body.get("message") or f"HTTP {resp.status_code}"
                except Exception:
                    detail = f"HTTP {resp.status_code}"
                logger.warning(f"[WebSearch/SerpApi] {query_text[:40]!r} -> {detail}")
                return None, str(detail)
            data = resp.json()
            break
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
            if attempt == 0:
                time.sleep(0.5)
                continue
            logger.warning(f"[WebSearch/SerpApi] network error: {e}")
            return None, str(e)
        except ValueError:
            return None, "invalid json"
        except Exception as e:
            logger.warning(f"[WebSearch/SerpApi] network error: {e}")
            return None, str(e)

    if data is None:
        return None, "SerpApi sin respuesta"

    # Para news, los resultados vienen en news_results; para web en organic_results
    results_key = "news_results" if is_news else "organic_results"
    out = []
    for it in (data.get(results_key) or data.get("organic_results") or []):
        title = _clean(it.get("title", ""))
        url_r = it.get("link", "") or ""
        snippet = _clean(it.get("snippet", ""))
        if not title or not url_r or _is_junk(url_r):
            continue
        out.append({"title": title, "url": url_r, "snippet": snippet})
        if len(out) >= n:
            break
    return out, None


def _serp_search(query, n, df, is_news=False):
    """SerpApi simple. Devuelve (results, err).
    err no-None => SerpApi no respondio (red/auth/cuota)."""
    sres, serr = _serpapi_search(query, n, df, is_news)
    if sres is None:
        return [], serr
    return sres, None
