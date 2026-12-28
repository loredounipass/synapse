"""Firmador de peticiones privadas de Kraken (HMAC-SHA512 + nonce).

Esquema oficial de Kraken:
  API-Sign = base64( HMAC_SHA512(
      base64_decode(api_secret),
      path + SHA256( str(nonce) + postdata )
  ) )
donde `path` es la ruta de la petición (ej: '/0/private/Balance') y
`postdata` el cuerpo urlencoded. El nonce debe ser monotónico creciente.
"""

import base64
import hashlib
import hmac
import time
from urllib.parse import urlencode


def build_nonce() -> int:
    """Nonce monotónico basado en milisegundos de época (Kraken lo exige)."""
    return int(time.time() * 1000)


def sign_request(api_secret: str, path: str, postdata: str, nonce: int) -> str:
    """Calcula el header API-Sign para una petición privada.

    Esquema oficial Kraken (ver referencia Python en docs.kraken.com):
      message = urlpath_bytes + SHA256(nonce + postdata).digest()   # bytes crudos
      API-Sign = base64(HMAC_SHA512(base64_decode(secret), message))

    OJO: el SHA256 se concatena como `.digest()` (32 bytes crudos), NO como
    `.hexdigest()` (cadena hex). Usar hex produce una firma inválida.
    """
    encoded = f"{nonce}{postdata}".encode("utf-8")
    message = path.encode("utf-8") + hashlib.sha256(encoded).digest()
    key = base64.b64decode(api_secret)
    return base64.b64encode(
        hmac.new(key, message, hashlib.sha512).digest()
    ).decode("utf-8")


def build_signed_headers(api_key: str, api_secret: str, path: str, form_fields: dict):
    """Devuelve `(headers, postdata)` listos para POST /0/private/<endpoint>.

    El `nonce` DEBE formar parte del cuerpo POST (Kraken lo exige como parámetro
    obligatorio en todas las llamadas privadas) y coincidir con el usado en la
    firma. Se genera aquí y se inyecta en los campos del caller (sin mutarlos).
    """
    fields = dict(form_fields or {})
    nonce = build_nonce()
    fields["nonce"] = str(nonce)
    postdata = urlencode(fields)
    headers = {
        "API-Key": api_key,
        "API-Sign": sign_request(api_secret, path, postdata, nonce),
        "Content-Type": "application/x-www-form-urlencoded",
        "User-Agent": "Synapse-Execution/1.0",
    }
    return headers, postdata
