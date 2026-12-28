"""Pruebas del firmador de peticiones privadas de Kraken (HMAC-SHA512 + nonce).

La prueba clave (`test_signature_matches_official_kraken_reference`) replica el
esquema oficial documentado por Kraken (referencia Python en docs.kraken.com)
y lo contrasta con `build_signed_headers`, verificando además que el `nonce`
viaja dentro del cuerpo POST y coincide con el firmado.
"""

import base64
import hashlib
import hmac
import unittest
from urllib.parse import parse_qsl, urlencode

from services.kraken_execution.kraken_signer import (
    build_nonce,
    build_signed_headers,
    sign_request,
)

# Secret base64 de prueba (32 bytes válidos para HMAC-SHA512)
TEST_SECRET = base64.b64encode(b"synapse-test-secret-key-32b!").decode()


def official_kraken_signature(urlpath: str, data: dict, secret: str) -> str:
    """Implementación de referencia del esquema oficial de Kraken.

    ```
    encoded = str(data["nonce"]) + urlencode(data)
    message = urlpath + SHA256(encoded).digest()      # bytes crudos
    API-Sign = base64(HMAC_SHA512(b64decode(secret), message))
    ```
    """
    encoded = (str(data["nonce"]) + urlencode(data)).encode()
    message = urlpath.encode() + hashlib.sha256(encoded).digest()
    mac = hmac.new(base64.b64decode(secret), message, hashlib.sha512)
    return base64.b64encode(mac.digest()).decode()


class TestKrakenSigner(unittest.TestCase):
    def test_build_nonce_is_monotonic_milliseconds(self):
        n1 = build_nonce()
        n2 = build_nonce()
        self.assertIsInstance(n1, int)
        self.assertGreaterEqual(n2, n1)
        self.assertGreater(n1, 1_000_000_000_000)  # orden de magnitud ms

    def test_signature_is_deterministic_for_same_inputs(self):
        path = "/0/private/Balance"
        postdata = urlencode({"nonce": 1})
        self.assertEqual(
            sign_request(TEST_SECRET, path, postdata, 12345),
            sign_request(TEST_SECRET, path, postdata, 12345),
        )

    def test_signature_changes_with_nonce(self):
        path = "/0/private/Balance"
        self.assertNotEqual(
            sign_request(TEST_SECRET, path, "", 1),
            sign_request(TEST_SECRET, path, "", 2),
        )

    def test_signature_changes_with_path(self):
        self.assertNotEqual(
            sign_request(TEST_SECRET, "/0/private/Balance", "", 1),
            sign_request(TEST_SECRET, "/0/private/OpenOrders", "", 1),
        )

    def test_signature_is_base64_of_64_bytes(self):
        sig = sign_request(TEST_SECRET, "/0/private/Balance", "", 1)
        self.assertEqual(len(base64.b64decode(sig)), 64)  # SHA-512 -> 64 bytes

    def test_signature_matches_official_kraken_reference(self):
        """Contraste con el algoritmo oficial + verificación del nonce en el cuerpo."""
        path = "/0/private/AddOrder"
        caller_fields = {
            "pair": "XBTUSDT", "type": "buy", "ordertype": "limit",
            "volume": "0.001", "price": "104000.0",
        }
        headers, postdata = build_signed_headers(TEST_SECRET and "MYKEY", TEST_SECRET, path, caller_fields)

        # El nonce debe viajar dentro del cuerpo POST (Kraken lo exige).
        body = dict(parse_qsl(postdata))
        self.assertIn("nonce", body)
        for key, val in caller_fields.items():
            self.assertEqual(body[key], val)

        # La firma debe coincidir con la referencia oficial sobre el cuerpo recibido.
        expected = official_kraken_signature(path, body, TEST_SECRET)
        self.assertEqual(headers["API-Sign"], expected)

    def test_get_websockets_token_body_has_only_nonce(self):
        """GetWebSocketsToken se llama sin campos propios: el body solo lleva nonce."""
        path = "/0/private/GetWebSocketsToken"
        headers, postdata = build_signed_headers("MYKEY", TEST_SECRET, path, {})
        body = dict(parse_qsl(postdata))
        self.assertEqual(list(body.keys()), ["nonce"])
        expected = official_kraken_signature(path, body, TEST_SECRET)
        self.assertEqual(headers["API-Sign"], expected)

    def test_build_signed_headers_does_not_mutate_caller_fields(self):
        caller = {"pair": "XBTUSDT"}
        build_signed_headers("MYKEY", TEST_SECRET, "/0/private/AddOrder", caller)
        self.assertEqual(caller, {"pair": "XBTUSDT"})  # sin 'nonce' inyectado

    def test_build_signed_headers_shape(self):
        headers, postdata = build_signed_headers(
            "MYAPIKEY", TEST_SECRET, "/0/private/Balance", {"a": "1"}
        )
        self.assertEqual(headers["API-Key"], "MYAPIKEY")
        self.assertIn("API-Sign", headers)
        self.assertEqual(headers["Content-Type"], "application/x-www-form-urlencoded")
        self.assertEqual(len(base64.b64decode(headers["API-Sign"])), 64)


if __name__ == "__main__":
    unittest.main()
