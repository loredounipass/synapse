"""Pruebas de la capa WebSocket de Kraken (tiempo real + trading).

Cubre: conversión de pares REST↔WS, gestión del token (cache/refresh/invalidate),
despacho de mensajes de canales privados, correlación petición/respuesta de
trading, y el enrutador WS-con-fallback-REST (submit_order / cancel_order_router).
El transporte `websocket` y las llamadas REST se mockean: no hay red.
"""

import json
import threading
import unittest
from unittest.mock import MagicMock, patch

from services.kraken_execution.kraken_errors import KrakenExecutionError
from services.kraken_execution.kraken_pairs import rest_pair_to_ws_pair
from services.kraken_execution.kraken_ws_client import (
    KrakenWsClient,
    KrakenWsTokenManager,
)
from services.kraken_execution.kraken_ws_trading import (
    cancel_order_router,
    submit_order,
    ws_pair_from_symbol,
)
from services.kraken_execution.kraken_ws_bridge import (
    KrakenWsBridge,
    extract_order_updates,
)


class TestWsPairConversion(unittest.TestCase):
    def test_rest_pair_to_ws_pair(self):
        self.assertEqual(rest_pair_to_ws_pair("XBTUSDT"), "XBT/USDT")
        self.assertEqual(rest_pair_to_ws_pair("ETHUSDT"), "ETH/USDT")
        self.assertEqual(rest_pair_to_ws_pair("XDGUSDT"), "XDG/USDT")
        self.assertEqual(rest_pair_to_ws_pair("PEPEUSD"), "PEPE/USD")
        self.assertIsNone(rest_pair_to_ws_pair(""))
        self.assertIsNone(rest_pair_to_ws_pair("NOSLASH"))

    def test_ws_pair_from_symbol(self):
        self.assertEqual(ws_pair_from_symbol("BTCUSDT"), "XBT/USDT")
        self.assertEqual(ws_pair_from_symbol("PEPEUSDT"), "PEPE/USD")
        # Perpetuos no ejecutables -> None
        self.assertIsNone(ws_pair_from_symbol("BTC-PERP", "crypto_perp"))


class TestTokenManager(unittest.TestCase):
    @patch("services.kraken_execution.kraken_ws_client.kraken_private_post")
    def test_get_token_fetches_and_caches(self, mock_post):
        mock_post.return_value = {"token": "TOKEN123", "expires": 900}
        mgr = KrakenWsTokenManager()
        self.assertEqual(mgr.get_token(), "TOKEN123")
        # Segunda llamada usa la caché (no vuelve a pedir el token)
        self.assertEqual(mgr.get_token(), "TOKEN123")
        self.assertEqual(mock_post.call_count, 1)
        mock_post.assert_called_once_with("GetWebSocketsToken", {})

    @patch("services.kraken_execution.kraken_ws_client.kraken_private_post")
    def test_invalidate_forces_refresh(self, mock_post):
        mock_post.side_effect = [{"token": "A"}, {"token": "B"}]
        mgr = KrakenWsTokenManager()
        self.assertEqual(mgr.get_token(), "A")
        mgr.invalidate()
        self.assertEqual(mgr.get_token(), "B")
        self.assertEqual(mock_post.call_count, 2)

    @patch("services.kraken_execution.kraken_ws_client.kraken_private_post")
    def test_missing_token_raises(self, mock_post):
        mock_post.return_value = {}
        mgr = KrakenWsTokenManager()
        with self.assertRaises(KrakenExecutionError):
            mgr.get_token()


class TestWsClientMessageHandling(unittest.TestCase):
    def test_array_message_dispatches_to_channel_handlers(self):
        client = KrakenWsClient()
        received = []
        client.register_handler("openOrders", lambda payload, raw: received.append(payload))
        payload = [{"ORDER-1": {"status": "open", "descr": {"pair": "XBT/USDT"}}}]
        client._handle_message(json.dumps([payload, "openOrders", {"sequence": 1}]))
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0], payload)

    def test_unknown_channel_ignored_without_error(self):
        client = KrakenWsClient()
        # No registered handler: no debe lanzar
        client._handle_message(json.dumps([[{}], "someChannel", {"sequence": 2}]))

    def test_trading_response_resolves_pending_request(self):
        client = KrakenWsClient()
        client._expected_event = "addOrderStatus"
        client._response_event = threading.Event()
        client._last_response = None
        client._handle_message(json.dumps({
            "event": "addOrderStatus", "status": "ok", "txid": "TX-1", "descr": "buy",
        }))
        self.assertTrue(client._response_event.is_set())
        self.assertEqual(client._last_response["txid"], "TX-1")

    def test_subscription_error_invalidates_token(self):
        client = KrakenWsClient()
        client._force_reconnect = MagicMock()
        client._handle_message(json.dumps({
            "event": "subscriptionStatus", "status": "error", "errorMessage": "Token is expired",
        }))
        client._force_reconnect.assert_called_once()
        self.assertIsNone(client.token_manager._token)

    def test_request_trading_requires_connection(self):
        client = KrakenWsClient()
        with self.assertRaises(KrakenExecutionError) as ctx:
            client.request_trading({"event": "addOrder"}, "addOrderStatus")
        self.assertEqual(ctx.exception.code, "WS_NOT_CONNECTED")


class _FakeWsClient:
    """Cliente WS de prueba con control sobre conexión y respuestas."""

    def __init__(self, connected=True, response=None, error=None):
        self.is_connected = connected
        self._response = response
        self._error = error
        self.sent = []

    def get_token(self):
        return "FAKE-TOKEN"

    def request_trading(self, message, expected_event, timeout=10.0):
        self.sent.append(message)
        if self._error:
            raise self._error
        return self._response or {"event": expected_event, "status": "ok", "txid": "TX-WS"}


class TestSubmitOrderRouter(unittest.TestCase):
    def test_ws_success_no_rest(self):
        fake = _FakeWsClient(response={"event": "addOrderStatus", "status": "ok", "txid": "TX-WS", "descr": {}})
        with patch("services.kraken_execution.kraken_ws_trading.get_default_ws_client", return_value=fake), \
             patch("services.kraken_execution.kraken_ws_trading.add_order") as mock_rest:
            result = submit_order(pair="XBTUSDT", order_side="buy", ordertype="limit", volume=0.01, price=104000.0)
        self.assertEqual(result["txid"], "TX-WS")
        self.assertEqual(result["transport"], "websocket")
        mock_rest.assert_not_called()
        # El mensaje WS usa el par con barra y el token
        msg = fake.sent[0]
        self.assertEqual(msg["event"], "addOrder")
        self.assertEqual(msg["pair"], "XBT/USDT")
        self.assertEqual(msg["token"], "FAKE-TOKEN")

    def test_ws_not_connected_falls_back_to_rest(self):
        fake = _FakeWsClient(connected=False)
        with patch("services.kraken_execution.kraken_ws_trading.get_default_ws_client", return_value=fake), \
             patch("services.kraken_execution.kraken_ws_trading.add_order",
                   return_value={"txid": "TX-REST", "txids": ["TX-REST"], "descr": {}, "status": "PENDING"}) as mock_rest:
            result = submit_order(pair="XBTUSDT", order_side="buy", ordertype="limit", volume=0.01, price=104000.0)
        self.assertEqual(result["transport"], "rest")
        mock_rest.assert_called_once()

    def test_ws_transport_error_falls_back_to_rest(self):
        fake = _FakeWsClient(error=KrakenExecutionError("timeout", code="WS_TIMEOUT"))
        with patch("services.kraken_execution.kraken_ws_trading.get_default_ws_client", return_value=fake), \
             patch("services.kraken_execution.kraken_ws_trading.add_order",
                   return_value={"txid": "TX-REST", "txids": ["TX-REST"], "descr": {}, "status": "PENDING"}) as mock_rest:
            result = submit_order(pair="XBTUSDT", order_side="sell", ordertype="market", volume=0.5)
        self.assertEqual(result["transport"], "rest")
        mock_rest.assert_called_once()

    def test_ws_definitive_error_does_not_fall_back(self):
        fake = _FakeWsClient(error=KrakenExecutionError("insufficient funds", code="WS_ORDER_REJECTED"))
        with patch("services.kraken_execution.kraken_ws_trading.get_default_ws_client", return_value=fake), \
             patch("services.kraken_execution.kraken_ws_trading.add_order") as mock_rest:
            with self.assertRaises(KrakenExecutionError) as ctx:
                submit_order(pair="XBTUSDT", order_side="buy", ordertype="limit", volume=0.01, price=104000.0)
        self.assertEqual(ctx.exception.code, "WS_ORDER_REJECTED")
        mock_rest.assert_not_called()

    def test_ws_order_rejected_status_raises(self):
        fake = _FakeWsClient(response={"event": "addOrderStatus", "status": "error", "descr": "EOrder:Invalid request"})
        with patch("services.kraken_execution.kraken_ws_trading.get_default_ws_client", return_value=fake), \
             patch("services.kraken_execution.kraken_ws_trading.add_order") as mock_rest:
            with self.assertRaises(KrakenExecutionError):
                submit_order(pair="XBTUSDT", order_side="buy", ordertype="limit", volume=0.01, price=104000.0)
        mock_rest.assert_not_called()


class TestCancelOrderRouter(unittest.TestCase):
    def test_ws_cancel(self):
        fake = _FakeWsClient(response={"event": "cancelOrderStatus", "status": "ok", "count": 1})
        with patch("services.kraken_execution.kraken_ws_trading.get_default_ws_client", return_value=fake), \
             patch("services.kraken_execution.kraken_ws_trading.cancel_order") as mock_rest:
            result = cancel_order_router("TX-1")
        self.assertEqual(result["transport"], "websocket")
        mock_rest.assert_not_called()
        self.assertEqual(fake.sent[0]["event"], "cancelOrder")
        self.assertEqual(fake.sent[0]["txid"], "TX-1")

    def test_ws_not_connected_falls_back(self):
        fake = _FakeWsClient(connected=False)
        with patch("services.kraken_execution.kraken_ws_trading.get_default_ws_client", return_value=fake), \
             patch("services.kraken_execution.kraken_ws_trading.cancel_order", return_value={"count": 1}) as mock_rest:
            result = cancel_order_router("TX-1")
        self.assertEqual(result["transport"], "rest")
        mock_rest.assert_called_once_with("TX-1")


class TestWsBridge(unittest.TestCase):
    def test_extract_order_updates(self):
        payload = [
            {"ORD-1": {"status": "open", "descr": {"pair": "XBT/USDT", "type": "buy"}, "vol": "0.01"}},
            {"ORD-2": {"status": "closed"}},
        ]
        updates = extract_order_updates(payload)
        self.assertEqual(len(updates), 2)
        self.assertEqual(updates[0]["order_id"], "ORD-1")
        self.assertEqual(updates[0]["status"], "open")
        self.assertEqual(updates[0]["pair"], "XBT/USDT")
        self.assertEqual(updates[1]["status"], "closed")

    def test_extract_order_updates_non_list(self):
        self.assertEqual(extract_order_updates("not a list"), [])

    def test_on_open_orders_emits_and_schedules_balances(self):
        socketio = MagicMock()
        bridge = KrakenWsBridge(socketio=socketio)
        bridge._schedule_balances_refresh = MagicMock()
        bridge._on_open_orders([{"ORD-1": {"status": "open"}}], None)
        socketio.emit.assert_called_once()
        event_name = socketio.emit.call_args[0][0]
        self.assertEqual(event_name, "kr_ws_order_update")
        bridge._schedule_balances_refresh.assert_called_once()

    def test_on_own_trades_emits_fill(self):
        socketio = MagicMock()
        bridge = KrakenWsBridge(socketio=socketio)
        bridge._schedule_balances_refresh = MagicMock()
        bridge._on_own_trades([{"tradeid": "T1"}], None)
        event_name = socketio.emit.call_args[0][0]
        self.assertEqual(event_name, "kr_ws_fill")


if __name__ == "__main__":
    unittest.main()
