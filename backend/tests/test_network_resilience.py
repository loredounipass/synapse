"""Tests unitarios de resiliencia de red (Fases 1-5):
- Pool HTTP + backoff + Circuit Breaker en `data_fetchers/http_client.py`
- Concurrencia/timeout del Enjambre (`llm_runner`, `orchestrator`, `routes_chat`)
- TLS estricto y streaming acotado en `web_scraper.py` y `search_serpapi.py`
- Healthcheck `/api/health/ready` en `routes_health.py`
"""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)


class _FakeHttpResp:
    def __init__(self, status_code=200, json_data=None, headers=None, content_chunks=None, encoding="utf-8"):
        self.status_code = status_code
        self._json_data = json_data
        self.headers = headers or {}
        self._chunks = content_chunks or []
        self.encoding = encoding

    def json(self):
        return self._json_data

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            err = requests.exceptions.HTTPError(f"HTTP {self.status_code}")
            err.response = self
            raise err

    def iter_content(self, chunk_size=16384):
        for c in self._chunks:
            yield c

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class TestMarketHttpAndCircuitBreaker(unittest.TestCase):
    def setUp(self):
        from services.data_fetchers.http_client import reset_circuit_breakers
        reset_circuit_breakers()

    def test_market_http_get_retries_429_and_503_with_session(self):
        from services.data_fetchers.http_client import market_http_get

        fake_sess = MagicMock()
        fake_sess.get.side_effect = [
            _FakeHttpResp(status_code=429, headers={"Retry-After": "0.3"}),
            _FakeHttpResp(status_code=503),
            _FakeHttpResp(status_code=200, json_data={"price": "100.5"}),
        ]

        with patch("services.data_fetchers.http_client.get_market_session", return_value=fake_sess), \
             patch("services.data_fetchers.http_client.time.sleep"):
            resp = market_http_get("binance", "https://data-api.binance.vision/api/v3/ticker/price")

        self.assertEqual(resp.json()["price"], "100.5")
        self.assertEqual(fake_sess.get.call_count, 3)

    def test_circuit_breaker_opens_after_repeated_failures_and_recovers(self):
        from services.data_fetchers.http_client import (
            CIRCUIT_FAILURE_THRESHOLD,
            CircuitBreakerOpenError,
            get_circuit_breaker_status,
            market_http_get,
        )
        import requests

        fake_sess = MagicMock()
        fake_sess.get.side_effect = requests.exceptions.ReadTimeout("timeout")

        with patch("services.data_fetchers.http_client.get_market_session", return_value=fake_sess), \
             patch("services.data_fetchers.http_client.time.sleep"):
            for _ in range(CIRCUIT_FAILURE_THRESHOLD):
                with self.assertRaises(requests.exceptions.ReadTimeout):
                    market_http_get(
                        "coinbase",
                        "https://api.exchange.coinbase.com/products/BTC-USD/ticker",
                        max_retries=0,
                    )

        status = get_circuit_breaker_status()
        self.assertEqual(status["coinbase"]["state"], "OPEN")

        with self.assertRaises(CircuitBreakerOpenError):
            market_http_get(
                "coinbase",
                "https://api.exchange.coinbase.com/products/BTC-USD/ticker",
            )


class TestWebScraperAndSerpApiTLS(unittest.TestCase):
    def test_web_scraper_rejects_ssl_error_without_disabling_verification(self):
        import requests
        from services.chat.web_scraper import fetch_web_page

        fake_sess = MagicMock()
        fake_sess.get.side_effect = requests.exceptions.SSLError("certificate verify failed")

        with patch("services.chat.web_scraper._get_scraper_session", return_value=fake_sess):
            res = fetch_web_page("https://self-signed.example.com/article")

        self.assertIn("TLS/SSL", res["error"])
        _, kwargs = fake_sess.get.call_args
        self.assertTrue(kwargs["verify"])

    def test_web_scraper_retries_503_and_extracts_clean_markdown(self):
        from services.chat.web_scraper import fetch_web_page

        fake_sess = MagicMock()
        fake_sess.get.side_effect = [
            _FakeHttpResp(status_code=503),
            _FakeHttpResp(
                status_code=200,
                headers={"Content-Type": "text/html; charset=utf-8"},
                content_chunks=[b"<html><head><title>Resilient</title></head><body><h1>Hola</h1><p>Contenido limpio</p></body></html>"],
            ),
        ]

        with patch("services.chat.web_scraper._get_scraper_session", return_value=fake_sess), \
             patch("services.chat.web_scraper.time.sleep"):
            res = fetch_web_page("https://example.com/docs")

        self.assertEqual(res["title"], "Resilient")
        self.assertIn("Contenido limpio", res["content"])
        self.assertEqual(fake_sess.get.call_count, 2)

    def test_serpapi_uses_strict_tls_session_and_retries_502(self):
        from services.chat.search_serpapi import _serpapi_search

        fake_sess = MagicMock()
        fake_sess.get.side_effect = [
            _FakeHttpResp(status_code=502),
            _FakeHttpResp(
                status_code=200,
                json_data={"organic_results": [{"title": "BTC News", "link": "https://example.com/btc", "snippet": "ok"}]},
            ),
        ]

        with patch("services.chat.search_serpapi._get_serpapi_session", return_value=fake_sess), \
             patch("services.chat.search_serpapi.time.sleep"):
            results, err = _serpapi_search("bitcoin", 3)

        self.assertIsNone(err)
        self.assertEqual(len(results), 1)
        _, kwargs = fake_sess.get.call_args
        self.assertTrue(kwargs["verify"])


class TestSwarmConcurrencyAndReadiness(unittest.TestCase):
    def test_swarm_llm_semaphore_configured(self):
        from services.chat.swarm import llm_runner
        self.assertGreaterEqual(llm_runner.MAX_CONCURRENT_SWARM_LLM_CALLS, 1)

    def test_health_ready_returns_503_when_postgres_fails(self):
        patch("database.chat_store.initialize_database").start()
        patch("common.sockets.init_sockets").start()
        patch("gateways.stream_manager.init_market_streams").start()

        from app import app
        app.config["TESTING"] = True
        client = app.test_client()

        with patch("controllers.routes_health.chat_store.get_connection", side_effect=RuntimeError("pg down")), \
             patch("controllers.routes_health.market_backend", return_value="memory"):
            res = client.get("/api/health/ready")

        self.assertEqual(res.status_code, 503)
        data = res.get_json()
        self.assertEqual(data["status"], "unhealthy")
        self.assertFalse(data["checks"]["postgres"]["ok"])

    def test_health_ready_returns_200_ready_when_dependencies_healthy(self):
        patch("database.chat_store.initialize_database").start()
        patch("common.sockets.init_sockets").start()
        patch("gateways.stream_manager.init_market_streams").start()

        from app import app
        app.config["TESTING"] = True
        client = app.test_client()

        fake_conn = MagicMock()
        fake_cur = MagicMock()
        fake_conn.__enter__.return_value = fake_conn
        fake_conn.cursor.return_value = fake_cur
        fake_cur.__enter__.return_value = fake_cur
        fake_redis = MagicMock()
        fake_redis.ping.return_value = True

        with patch("controllers.routes_health.chat_store.get_connection", return_value=fake_conn), \
             patch("controllers.routes_health.market_backend", return_value="redis"), \
             patch("controllers.routes_health.get_redis", return_value=fake_redis), \
             patch("controllers.routes_health.market_store.read_feeder_heartbeat", return_value={"available": True, "alive": True, "age_seconds": 3.0}):
            res = client.get("/api/health/ready")

        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data["status"], "ready")
        self.assertTrue(data["checks"]["postgres"]["ok"])
        self.assertTrue(data["checks"]["redis"]["ok"])
        self.assertTrue(data["checks"]["feeder"]["ok"])


if __name__ == "__main__":
    unittest.main()
