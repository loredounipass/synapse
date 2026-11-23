"""Tests para la inyección de contexto temporal y geográfico en tiempo real."""

import os
import sys
import pytest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services.chat.prompt import _build_temporal_and_geo_context, get_trading_system_prompt
from services.chat.tools import run_tool_call


class TestGeoTemporalContext:
    def test_build_temporal_context_with_geo(self):
        geo = {
            "timezone": "America/Mexico_City",
            "timezone_abbr": "CST",
            "utc_offset_str": "UTC-06:00",
            "formatted_local": "23 nov 2026, 12:30:00",
            "location_summary": "Guadalajara, Mexico",
            "coordinates": {"lat": 20.6597, "lon": -103.3496},
        }
        res = _build_temporal_and_geo_context(geo)
        assert "Server Real-Time UTC" in res
        assert "User Local Time: 23 nov 2026, 12:30:00" in res
        assert "America/Mexico_City" in res
        assert "Guadalajara, Mexico" in res
        assert "Lat 20.6597, Lon -103.3496" in res
        assert "Market Session Alignment" in res
        assert "Strict Recency Rule" in res

    def test_build_temporal_context_fallback_utc(self):
        res = _build_temporal_and_geo_context(None)
        assert "Server Real-Time UTC" in res
        assert "User Local Timezone: Not shared by browser" in res
        assert "Strict Recency Rule" in res

    def test_system_prompt_includes_geo_context(self):
        geo = {
            "timezone": "Europe/Madrid",
            "timezone_abbr": "CET",
            "utc_offset_str": "UTC+01:00",
            "formatted_local": "23 nov 2026, 19:30:00",
            "location_summary": "Madrid, Spain",
        }
        prompt = get_trading_system_prompt(
            indicator_data={"precio": 2500, "symbol": "ETHUSDT", "market": "crypto", "timeframe": "15m"},
            geo_context=geo,
        )
        assert "Madrid, Spain" in prompt
        assert "Europe/Madrid" in prompt
        assert "Live Ingestion & Sync" in prompt

    def test_tool_get_selected_market_data_returns_geo(self):
        indicator_data = {
            "precio": 3000,
            "symbol": "ETHUSDT",
            "market": "crypto",
            "timeframe": "15m",
            "provider": "binance",
            "geo_context": {
                "formatted_local": "23 nov 2026, 12:45:00",
                "timezone": "America/Bogota",
                "location_summary": "Bogotá, Colombia",
            },
        }
        result, meta = run_tool_call(
            "get_selected_market_data",
            {},
            prompt="analiza",
            owner_id="test",
            current_session_id="00000000-0000-0000-0000-000000000000",
            indicator_data=indicator_data,
        )
        assert "server_time_utc" in result
        assert result["user_local_time"] == "23 nov 2026, 12:45:00"
        assert result["user_timezone"] == "America/Bogota"
        assert result["user_location"] == "Bogotá, Colombia"
