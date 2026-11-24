"""Agente de Inteligencia Web Asimétrica (Web Intelligence Agent).

A diferencia de las búsquedas tradicionales, este agente opera de forma asimétrica:
1. No busca a ciegas al inicio del pipeline.
2. Espera a que los Agentes de Temporalidad emitan su hipótesis técnica consolidada.
3. Recibe la hipótesis (sesgo dominante, compresión de volatilidad, conflictos temporales)
   y genera parámetros y queries de búsqueda altamente focalizados.
4. Consulta fuentes web/noticiosas para verificar si existen catalizadores fundamentales
   que respalden o desmientan la configuración técnica.
"""

import logging
from typing import Any, Callable, Dict, List, Optional
from services.chat.swarm.protocols import AsymmetricHypothesis, WebIntelReport
from services.chat.web_search import web_search

logger = logging.getLogger(__name__)


def formulate_targeted_queries(hypothesis: AsymmetricHypothesis) -> List[str]:
    """Genera consultas de búsqueda web precisas basadas en la hipótesis técnica previa."""
    symbol = hypothesis.symbol.upper()
    # Limpiar sufijos como /USDT, /USD, -PERP o USDT pegado (ej. ETHUSDT -> ETH)
    clean_symbol = symbol.split("/")[0].split("-")[0]
    if clean_symbol.endswith("USDT") and len(clean_symbol) > 4:
        clean_symbol = clean_symbol[:-4]
    elif clean_symbol.endswith("USD") and len(clean_symbol) > 3:
        clean_symbol = clean_symbol[:-3]
    bias = hypothesis.dominant_bias
    
    queries = []
    
    # 1. Búsqueda principal sobre catalizadores del activo y sesgo detectado
    if bias == "BULLISH":
        queries.append(f"{clean_symbol} crypto price catalyst breakout news today")
        if hypothesis.coiled_squeezes:
            queries.append(f"{clean_symbol} volume spike ETF institutional inflow")
    elif bias == "BEARISH":
        queries.append(f"{clean_symbol} crypto selloff drop liquidation news today")
        if hypothesis.conflicts:
            queries.append(f"{clean_symbol} market regulatory resistance pressure")
    else:
        queries.append(f"{clean_symbol} crypto market consolidation key levels news")

    # 2. Si hay conflictos técnicos marcados (ej. macro alcista pero micro bajista)
    if hypothesis.conflicts and len(queries) < 3:
        queries.append(f"{clean_symbol} funding rates liquidations sentiment")

    return queries[:2]  # Mantener 2 queries de alto impacto para optimizar tiempo y cuota


def run_web_intelligence(
    hypothesis: AsymmetricHypothesis,
    search_fn: Optional[Callable[..., Any]] = None,
    max_results_per_query: int = 3,
    model_name: str = "nvidia-nemotron-ultra",
) -> WebIntelReport:
    """Ejecuta la investigación web asimétrica en base a la hipótesis técnica de los especialistas."""
    search_executor = search_fn or web_search
    queries = formulate_targeted_queries(hypothesis)

    executed_queries = []
    all_findings = []
    macro_catalysts = []
    positive_signals = 0
    negative_signals = 0

    for q in queries:
        try:
            executed_queries.append(q)
            res = search_executor(query=q, max_results=max_results_per_query, search_type="news")
            if not isinstance(res, dict):
                continue
            
            results = res.get("results") or []
            for item in results:
                title = item.get("title", "")
                snippet = item.get("snippet", "")
                url = item.get("url", "")
                combined_text = f"{title} {snippet}".lower()

                # Análisis heurístico rápido de sentimiento en noticias
                pos_words = ("surge", "inflow", "rally", "bull", "breakout", "approval", "gain", "high", "upgrade")
                neg_words = ("crash", "drop", "hack", "ban", "lawsuit", "dump", "bear", "liquidation", "low", "sec")

                for w in pos_words:
                    if w in combined_text:
                        positive_signals += 1
                for w in neg_words:
                    if w in combined_text:
                        negative_signals += 1

                all_findings.append({
                    "title": title,
                    "url": url,
                    "snippet": snippet,
                    "source": item.get("source", "web"),
                })
                
                # Identificar posibles catalizadores
                if any(w in combined_text for w in ("sec", "etf", "fed", "cpi", "upgrade", "halving", "inflow", "whale")):
                    macro_catalysts.append(title[:80])

        except Exception as e:
            logger.warning(f"[WebIntelligenceAgent] Error ejecutando query '{q}': {e}")

    # Determinar sesgo de sentimiento general de la web
    if positive_signals > negative_signals + 1:
        sentiment_bias = "POSITIVE"
    elif negative_signals > positive_signals + 1:
        sentiment_bias = "NEGATIVE"
    else:
        sentiment_bias = "NEUTRAL"

    summary_parts = []
    summary_parts.append(f"Se ejecutaron {len(executed_queries)} búsquedas dirigidas.")
    summary_parts.append(f"Sentimiento web detectado: {sentiment_bias}.")
    if macro_catalysts:
        summary_parts.append(f"Catalizadores identificados: {'; '.join(macro_catalysts[:2])}.")
    else:
        summary_parts.append("No se observan noticias atípicas de impacto inmediato.")

    return WebIntelReport(
        queries_executed=executed_queries,
        findings=all_findings[:6],
        macro_catalysts=macro_catalysts[:3],
        sentiment_bias=sentiment_bias,
        model_used=model_name,
        summary=" ".join(summary_parts),
    )
