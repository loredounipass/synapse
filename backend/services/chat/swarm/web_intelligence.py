"""Agente de Inteligencia Web Asimétrica (Web Intelligence Agent).

A diferencia de las búsquedas tradicionales, este agente opera de forma asimétrica:
1. No busca a ciegas al inicio del pipeline.
2. Espera a que los Agentes de Temporalidad emitan su hipótesis técnica consolidada.
3. Recibe la hipótesis (sesgo dominante, compresión de volatilidad, conflictos temporales)
   y genera parámetros y queries de búsqueda altamente focalizados.
4. Consulta fuentes web/noticiosas para verificar si existen catalizadores fundamentales
   que respalden o desmientan la configuración técnica.
"""

import json
import logging
from typing import Any, Callable, Dict, List, Optional
from services.chat.config import DEFAULT_AGENT_MODELS
from services.chat.swarm.llm_runner import run_agent_llm_step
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
    model_name: Optional[str] = None,
    use_llm: bool = True,
    llm_timeout: float = 60.0,
) -> WebIntelReport:
    """Ejecuta la investigación web asimétrica y sintetiza catalizadores con el modelo asignado."""
    resolved_model = model_name or DEFAULT_AGENT_MODELS["web"]
    search_executor = search_fn or web_search
    queries = formulate_targeted_queries(hypothesis)

    executed_queries = []
    failed_queries = 0
    all_findings = []
    macro_catalysts = []
    positive_signals = 0
    negative_signals = 0

    for q in queries:
        try:
            executed_queries.append(q)
            res = search_executor(query=q, max_results=max_results_per_query, search_type="news")
            if not isinstance(res, dict):
                failed_queries += 1
                continue
            if res.get("error"):
                # El proveedor de búsqueda reportó fallo explícito para esta query
                failed_queries += 1
                logger.warning(f"[WebIntelligenceAgent] Query '{q}' devolvió error: {res.get('error')}")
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
            failed_queries += 1
            logger.warning(f"[WebIntelligenceAgent] Error ejecutando query '{q}': {e}")

    # Determinar sesgo de sentimiento general de la web
    if positive_signals > negative_signals + 1:
        sentiment_bias = "POSITIVE"
    elif negative_signals > positive_signals + 1:
        sentiment_bias = "NEGATIVE"
    else:
        sentiment_bias = "NEUTRAL"

    # Si TODAS las búsquedas dirigidas fallaron, el agente web no cumplió su
    # misión: se marca execution_mode='error' para que el orquestador emita el
    # estado FALLO (rojo) en la barra ENJAMBRE de la UI.
    web_failed = bool(queries) and failed_queries >= len(queries)

    summary_parts = []
    if web_failed:
        summary_parts.append(
            f"Fallo del agente web: las {failed_queries} búsquedas dirigidas no pudieron ejecutarse."
        )
    summary_parts.extend([
        f"Se ejecutaron {len(executed_queries)} búsquedas dirigidas.",
        f"Sentimiento web detectado: {sentiment_bias}.",
    ])
    if macro_catalysts:
        summary_parts.append(f"Catalizadores identificados: {'; '.join(macro_catalysts[:2])}.")
    else:
        summary_parts.append("No se observan noticias atípicas de impacto inmediato.")

    llm_synthesis = ""
    execution_mode = "error" if web_failed else "heuristic"
    if not web_failed and use_llm and all_findings:
        web_ctx = {
            "symbol": hypothesis.symbol,
            "technical_bias": hypothesis.dominant_bias,
            "confluence_score": hypothesis.confluence_score,
            "heuristic_sentiment": sentiment_bias,
            "findings": all_findings[:6],
        }
        llm_res = run_agent_llm_step(
            model_key=resolved_model,
            system_prompt=(
                "You are the Asymmetric Web Intelligence Agent inside SYNAPSE. "
                "Synthesize the news findings against the technical hypothesis in 2-3 concise sentences in Spanish. "
                "State whether external catalysts CONFIRM, CONTRADICT, or are NEUTRAL to the technical bias. "
                "Only cite facts present in the findings."
            ),
            user_prompt=json.dumps(web_ctx, ensure_ascii=False),
            timeout=llm_timeout,
            max_tokens=450,
        )
        if llm_res.get("ok") and llm_res.get("text"):
            llm_synthesis = llm_res["text"]
            execution_mode = "llm"

    return WebIntelReport(
        queries_executed=executed_queries,
        findings=all_findings[:6],
        macro_catalysts=macro_catalysts[:3],
        sentiment_bias=sentiment_bias,
        model_used=resolved_model,
        summary=" ".join(summary_parts),
        llm_synthesis=llm_synthesis,
        execution_mode=execution_mode,
    )
