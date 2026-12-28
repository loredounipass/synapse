"""Pruebas del cliente Kraken Futures (perpetuos).

La firma `Authent` es la parte más crítica y arriesgada (difiere del spot), así
que se verifica contra el GOLDEN VECTOR publicado por el SDK python-kraken-sdk
(btschwertfeger), que a su vez coincide con la receta de CCXT y la doc oficial.
El resto se prueba con el transporte HTTP mockeado (sin red).
"""

import base64
import unittest
from unittest.mock import patch

from services.kraken_execution.kraken_errors import KrakenExecutionError
from services.kraken_execution.kraken_futures_client import (
    build_authent,
    build_nonce,
    cancel_order,
    map_futures_status,
    send_order,
    set_leverage,
)

# Mismo secret sintético que usa el SDK de referencia (base64 válido).
TEST_SECRET = base64.b64encode(b"python-kraken-sdk unit-test secret value").decode()

# Golden vector del SDK python-kraken-sdk (test_signature_matches_golden_value).
GOLDEN_ENDPOINT = "/derivatives/api/v3/sendorder"
GOLDEN_DATA = "orderType=lmt&symbol=PI_XBTUSD"
GOLDEN_NONCE = "1616492376594"
GOLDEN_SIGNATURE = (
    "Txi+gJVXe3EN1brXYQ46FuV6UVtEVSKhc6dYMhPb7a/HXZLGvO6m9UUg+KVKqhLxrbllOPI7qRkHYmPfJZZSGA=="
)


class TestFuturesAuthent(unittest.TestCase):
    def test_matches_golden_vector(self):
        """La firma debe coincidir EXACTAMENTE con el golden vector del SDK."""
        sig = build_authent(GOLDEN_DATA, GOLDEN_NONCE, GOLDEN_ENDPOINT, TEST_SECRET)
        self.assertEqual(sig, GOLDEN_SIGNATURE)

    def test_strips_derivatives_prefix(self):
        """'/derivatives/api/v3/...' y '/api/v3/...' deben firmar igual."""
        with_prefix = build_authent(GOLDEN_DATA, GOLDEN_NONCE, "/derivatives/api/v3/sendorder", TEST_SECRET)
        without_prefix = build_authent(GOLDEN_DATA, GOLDEN_NONCE, "/api/v3/sendorder", TEST_SECRET)
        self.assertEqual(with_prefix, without_prefix)
        self.assertEqual(with_prefix, GOLDEN_SIGNATURE)

    def test_bare_endpoint_normalized(self):
        """Un endpoint a secas ('sendorder') se normaliza a '/api/v3/sendorder'."""
        sig = build_authent(GOLDEN_DATA, GOLDEN_NONCE, "sendorder", TEST_SECRET)
        self.assertEqual(sig, GOLDEN_SIGNATURE)

    def test_signature_changes_with_nonce(self):
        sig1 = build_authent(GOLDEN_DATA, "1", "/api/v3/sendorder", TEST_SECRET)
        sig2 = build_authent(GOLDEN_DATA, "2", "/api/v3/sendorder", TEST_SECRET)
        self.assertNotEqual(sig1, sig2)

    def test_signature_changes_with_data(self):
        sig1 = build_authent("symbol=PI_XBTUSD", GOLDEN_NONCE, "/api/v3/sendorder", TEST_SECRET)
        sig2 = build_authent("symbol=PF_XBTUSD", GOLDEN_NONCE, "/api/v3/sendorder", TEST_SECRET)
        self.assertNotEqual(sig1, sig2)

    def test_nonce_is_numeric_string(self):
        n = build_nonce()
        self.assertIsInstance(n, str)
        self.assertTrue(n.isdigit())


class TestFuturesStatusMapping(unittest.TestCase):
    def test_placed_statuses(self):
        self.assertEqual(map_futures_status("placed"), "OPEN")
        self.assertEqual(map_futures_status("filled"), "FILLED")
        self.assertEqual(map_futures_status("partiallyFilled"), "PARTIALLY_FILLED")

    def test_error_statuses(self):
        self.assertEqual(map_futures_status("insufficientAvailableFunds"), "ERROR")
        self.assertEqual(map_futures_status("invalidSize"), "ERROR")
        self.assertEqual(map_futures_status("wouldCauseLiquidation"), "ERROR")

    def test_unknown_defaults_to_pending(self):
        self.assertEqual(map_futures_status("algo_raro"), "PENDING")


class TestFuturesTrading(unittest.TestCase):
    def test_send_order_limit_normalizes_result(self):
        with patch("services.kraken_execution.kraken_futures_client.kraken_futures_request") as mock_req:
            mock_req.return_value = {
                "result": "success",
                "sendStatus": {"status": "placed", "order_id": "ord-123"},
            }
            result = send_order(
                symbol="PF_XBTUSD", side="buy", size=0.01,
                order_type="lmt", limit_price=104000.0,
            )
        self.assertEqual(result["order_id"], "ord-123")
        self.assertEqual(result["status"], "OPEN")
        self.assertEqual(result["transport"], "futures_rest")
        args, _ = mock_req.call_args
        self.assertEqual(args[0], "/api/v3/sendorder")
        self.assertEqual(args[1]["symbol"], "PF_XBTUSD")
        self.assertEqual(args[1]["orderType"], "lmt")
        self.assertEqual(args[1]["limitPrice"], 104000.0)

    def test_send_order_stop_is_reduce_only(self):
        with patch("services.kraken_execution.kraken_futures_client.kraken_futures_request") as mock_req:
            mock_req.return_value = {"result": "success", "sendStatus": {"status": "placed", "order_id": "o2"}}
            send_order(symbol="PF_XBTUSD", side="sell", size=0.01, order_type="stp", stop_price=102000.0, reduce_only=True)
        args, _ = mock_req.call_args
        self.assertEqual(args[1]["orderType"], "stp")
        self.assertEqual(args[1]["stopPrice"], 102000.0)
        self.assertEqual(args[1]["reduceOnly"], "true")
        self.assertEqual(args[1]["triggerSignal"], "last")

    def test_cancel_order(self):
        with patch("services.kraken_execution.kraken_futures_client.kraken_futures_request") as mock_req:
            mock_req.return_value = {"result": "success", "cancelStatus": {"status": "cancelled"}}
            result = cancel_order("ord-123")
        self.assertEqual(result["order_id"], "ord-123")
        mock_req.assert_called_once()

    def test_set_leverage(self):
        with patch("services.kraken_execution.kraken_futures_client.kraken_futures_request") as mock_req:
            mock_req.return_value = {"result": "success"}
            set_leverage("PF_XBTUSD", 10, "isolated")
        args, kwargs = mock_req.call_args
        self.assertEqual(args[0], "/api/v3/leveragepreferences")
        self.assertEqual(args[1]["maxLeverage"], 10)
        self.assertEqual(args[1]["marginMode"], "isolated")
        self.assertEqual(kwargs.get("method"), "PUT")

    def test_error_result_raises(self):
        with patch("services.kraken_execution.kraken_futures_client.kraken_futures_request") as mock_req:
            mock_req.side_effect = KrakenExecutionError("authenticationError", code="FUTURES_ERROR")
            with self.assertRaises(KrakenExecutionError):
                send_order(symbol="PF_XBTUSD", side="buy", size=0.01)

    def test_missing_credentials_raises(self):
        # Sin patch de credenciales: is_futures_configured() depende del entorno.
        # Forzamos el escenario de credenciales ausentes a nivel de request.
        with patch("services.kraken_execution.kraken_futures_client.is_futures_configured", return_value=False):
            from services.kraken_execution import kraken_futures_client as kfc
            with self.assertRaises(KrakenExecutionError) as ctx:
                kfc.kraken_futures_request("/api/v3/sendorder", {"symbol": "PF_XBTUSD"})
            self.assertEqual(ctx.exception.code, "NO_FUTURES_CREDENTIALS")


if __name__ == "__main__":
    unittest.main()
