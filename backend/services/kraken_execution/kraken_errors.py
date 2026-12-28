"""Normalización de errores de la API privada de Kraken.

Kraken responde siempre con un envelope `{"error": [...], "result": {...}}`.
Cuando `error` trae códigos (EAPI:*, EGS:*, ...), se lanzan
KrakenExecutionError con el primer código como `code` para que los callers
(MCP tools, rutas REST, reconciler) puedan discriminar fallos.
"""


class KrakenExecutionError(Exception):
    """Error de la capa de ejecución Kraken (red, credenciales o EAPI:*)."""

    def __init__(self, message: str, code=None, result=None):
        super().__init__(message)
        self.code = code
        self.result = result


def normalize_kraken_response(payload):
    """Extrae `result` del envelope Kraken; lanza si `error` trae códigos."""
    if not isinstance(payload, dict):
        raise KrakenExecutionError(
            "Respuesta inválida de Kraken (no es un objeto JSON).",
            code="BAD_RESPONSE",
        )
    errors = payload.get("error") or []
    if errors:
        raise KrakenExecutionError(
            "; ".join(str(e) for e in errors),
            code=str(errors[0]),
            result=payload,
        )
    result = payload.get("result")
    return result if isinstance(result, dict) else {}
