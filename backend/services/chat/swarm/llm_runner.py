"""Cliente ligero non-streaming para invocar modelos LLM por agente del Enjambre."""

import logging
import os
import random
import threading
from typing import Any, Dict

from services.chat.config import (
    AVAILABLE_MODELS,
    NVIDIA_API_BASE,
    get_api_key,
)
from services.chat.nvidia_http import NvidiaHttpError, post_chat_json

logger = logging.getLogger(__name__)

# Limita llamadas LLM concurrentes del enjambre contra el tier gratuito de NVIDIA
# para evitar ráfagas simultáneas de HTTP 429.
MAX_CONCURRENT_SWARM_LLM_CALLS = max(1, int(os.getenv("SWARM_MAX_CONCURRENT_LLM", "3")))
_LLM_SEMAPHORE = threading.BoundedSemaphore(MAX_CONCURRENT_SWARM_LLM_CALLS)


def run_agent_llm_step(
    *,
    model_key: str,
    system_prompt: str,
    user_prompt: str,
    timeout: float = 60.0,
    max_tokens: int = 700,
) -> Dict[str, Any]:
    """Ejecuta una inferencia corta non-streaming para un especialista o agente web.

    Retorna dict con `ok`, `text`, `model_key`, `model_id`, `mode` y `reason`.
    Nunca lanza excepciones: si no hay API key o falla la red, degrada con elegancia
    para permitir fallback determinista sin bloquear el enjambre.
    """
    resolved_key = model_key if model_key in AVAILABLE_MODELS else "nvidia-nemotron"
    model_cfg = AVAILABLE_MODELS[resolved_key]
    model_id = model_cfg["id"]

    api_key = get_api_key()
    if not api_key:
        return {
            "ok": False,
            "text": "",
            "model_key": resolved_key,
            "model_id": model_id,
            "mode": "quant_fallback",
            "reason": "NO_API_KEY",
        }

    url = f"{NVIDIA_API_BASE}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    effective_max = max(300, int(max_tokens))
    # Modelos razonadores consumen presupuesto en reasoning_content antes del content final
    if model_cfg.get("reasoning"):
        effective_max = max(effective_max, 1800)

    payload: Dict[str, Any] = {
        "model": model_id,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": float(model_cfg.get("temperature", 1.0)),
        "max_tokens": effective_max,
        "stream": False,
    }
    if model_cfg.get("top_p") is not None:
        payload["top_p"] = float(model_cfg["top_p"])
    if isinstance(model_cfg.get("request_options"), dict):
        payload.update(model_cfg["request_options"])

    try:
        with _LLM_SEMAPHORE:
            if float(timeout) > 5.0:
                import time as _time
                _time.sleep(random.uniform(0.03, 0.18))
            raw = post_chat_json(
                url,
                payload,
                headers,
                timeout=float(timeout),
            )
        choices = raw.get("choices") or []
        msg = choices[0].get("message", {}) if choices else {}
        content = (msg.get("content") or "").strip()
        if not content:
            reasoning = (msg.get("reasoning_content") or "").strip()
            content = reasoning[-500:].strip() if reasoning else ""
        if not content:
            return {
                "ok": False,
                "text": "",
                "model_key": resolved_key,
                "model_id": model_id,
                "mode": "quant_fallback",
                "reason": "EMPTY_RESPONSE",
            }
        return {
            "ok": True,
            "text": content,
            "model_key": resolved_key,
            "model_id": model_id,
            "mode": "llm",
            "reason": None,
        }
    except (NvidiaHttpError, TimeoutError, Exception) as exc:
        logger.warning("[SwarmLLM] Fallback para %s (%s): %s", resolved_key, model_id, exc)
        return {
            "ok": False,
            "text": "",
            "model_key": resolved_key,
            "model_id": model_id,
            "mode": "quant_fallback",
            "reason": str(exc),
        }
