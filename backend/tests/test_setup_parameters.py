"""Tests unitarios y de integración para parámetros de setup configurables por usuario."""

import os
import sys
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from uuid import uuid4

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

patch("database.chat_store.initialize_database").start()
patch("common.sockets.init_sockets").start()
patch("gateways.stream_manager.init_market_streams").start()
patch("services.setups.start_sentinel_daemon").start()

from app import app
from auth.strategies import jwt_strategy
from services.setups.parameters_catalog import (
    INDICATORS_CATALOG,
    get_default_setup_parameters,
    validate_and_normalize_parameters,
)
from services.setups.parameters_service import (
    build_active_setup_policy,
    validate_setup_against_user_policy,
)
from services.chat.config import CHAT_TOOLS
from services.chat.tools import run_tool_call
from services.chat.prompt import get_trading_system_prompt
from services.chat.mtf_orchestrator import _evaluate_timeframe_quant
from services.chat.swarm.timeframe_agent import evaluate_timeframe_indicators


class TestSetupParametersCatalogAndPolicy(unittest.TestCase):
    def test_catalog_has_exact_19_indicators(self):
        self.assertEqual(len(INDICATORS_CATALOG), 19)
        ids = [item["id"] for item in INDICATORS_CATALOG]
        self.assertEqual(len(set(ids)), 19)

    def test_validate_and_normalize_clamps_bounds_and_invalid_options(self):
        _, g_rules, inds = validate_and_normalize_parameters(
            {
                "preset_name": "Scalper Pro",
                "global_rules": {
                    "min_rr_ratio": 99.0,  # max 10.0
                    "min_confluence_score": -50,  # min 0
                    "enforce_strict_validation": "true",
                },
                "indicators_config": {
                    "rsi": {"enabled": False, "oversold": 2, "overbought": 999},
                    "macd": {"enabled": True, "mode": "invalid_mode"},
                },
            }
        )
        self.assertEqual(g_rules["min_rr_ratio"], 10.0)
        self.assertEqual(g_rules["min_confluence_score"], 0)
        self.assertIs(g_rules["enforce_strict_validation"], True)
        self.assertIs(inds["rsi"]["enabled"], False)
        self.assertEqual(inds["rsi"]["oversold"], 10)
        self.assertEqual(inds["rsi"]["overbought"], 90)
        self.assertEqual(inds["macd"]["mode"], "both")

    def test_build_active_setup_policy_excludes_disabled_indicators(self):
        defaults = get_default_setup_parameters()
        defaults["indicators_config"]["rsi"]["enabled"] = False
        defaults["indicators_config"]["vpvr"]["enabled"] = False
        profile = {
            "preset_name": "Solo Tendencia",
            "user_configured": True,
            **defaults,
        }
        policy = build_active_setup_policy(profile=profile)
        active_ids = {item["id"] for item in policy["active_indicators"]}
        disabled_ids = {item["id"] for item in policy["disabled_indicators"]}

        self.assertNotIn("rsi", active_ids)
        self.assertNotIn("vpvr", active_ids)
        self.assertIn("rsi", disabled_ids)
        self.assertIn("vpvr", disabled_ids)
        self.assertEqual(len(active_ids) + len(disabled_ids), 19)

    def test_validation_flexible_vs_strict_mode(self):
        defaults = get_default_setup_parameters()
        defaults["global_rules"]["min_rr_ratio"] = 3.0
        defaults["indicators_config"]["rsi"]["enabled"] = False
        profile = {"preset_name": "Custom", "user_configured": True, **defaults}

        # Modo flexible (default False): advierte pero no bloquea
        profile["global_rules"]["enforce_strict_validation"] = False
        flex_policy = build_active_setup_policy(profile=profile)
        ok_flex, err_flex, warns_flex = validate_setup_against_user_policy(
            owner_id=uuid4(),
            rr_ratio=1.8,
            conditions=[{"indicator": "rsi", "operator": "<=", "value": 30}],
            policy=flex_policy,
        )
        self.assertTrue(ok_flex)
        self.assertIsNone(err_flex)
        self.assertEqual(len(warns_flex), 2)

        # Modo estricto (True): bloquea R:R bajo e indicador desactivado
        profile["global_rules"]["enforce_strict_validation"] = True
        strict_policy = build_active_setup_policy(profile=profile)
        ok_strict, err_strict, _ = validate_setup_against_user_policy(
            owner_id=uuid4(),
            rr_ratio=1.8,
            conditions=[{"indicator": "rsi", "operator": "<=", "value": 30}],
            policy=strict_policy,
        )
        self.assertFalse(ok_strict)
        self.assertIn("3.00", err_strict)
        self.assertIn("DESACTIVADO", err_strict)


class TestSetupParametersMCPAndPrompts(unittest.TestCase):
    def test_mcp_tool_registered_and_executes(self):
        tool_names = {t["function"]["name"] for t in CHAT_TOOLS}
        self.assertIn("get_user_setup_parameters", tool_names)

        defaults = get_default_setup_parameters()
        defaults["global_rules"]["min_rr_ratio"] = 3.5
        defaults["indicators_config"]["cci"]["enabled"] = True
        defaults["indicators_config"]["rsi"]["enabled"] = False
        stored = {**defaults, "preset_name": "Sniper 3.5R", "user_configured": True}

        with patch(
            "services.setups.parameters_service.setup_parameters_store.get_setup_parameters",
            return_value=stored,
        ):
            res, meta = run_tool_call(
                "get_user_setup_parameters",
                {},
                prompt="analiza btc y crea setup",
                owner_id=uuid4(),
                current_session_id=str(uuid4()),
            )

        self.assertTrue(res["success"])
        self.assertEqual(res["preset_name"], "Sniper 3.5R")
        self.assertEqual(res["global_rules"]["min_rr_ratio"], 3.5)
        active_ids = {x["id"] for x in res["active_indicators"]}
        self.assertIn("cci", active_ids)
        self.assertNotIn("rsi", active_ids)
        self.assertIn("rsi", res["disabled_indicators"])
        self.assertEqual(meta["tool"], "get_user_setup_parameters")

    def test_update_user_setup_parameters_mcp_toggles_values_and_stream_sync(self):
        from services.chat.stream import nvidia_chat_stream

        tool_names = {t["function"]["name"] for t in CHAT_TOOLS}
        self.assertIn("update_user_setup_parameters", tool_names)

        defaults = get_default_setup_parameters()
        state_box = {**defaults, "preset_name": "Personalizado", "user_configured": True}

        def fake_save(owner_id, payload):
            _, g_rules, inds = validate_and_normalize_parameters(payload, base_payload=state_box)
            state_box["preset_name"] = payload.get("preset_name", state_box["preset_name"])
            state_box["global_rules"] = g_rules
            state_box["indicators_config"] = inds
            return dict(state_box)

        def fake_reset(owner_id):
            d = get_default_setup_parameters()
            state_box.update({**d, "user_configured": True})
            return dict(state_box)

        uid = uuid4()
        with patch("services.setups.parameters_service.setup_parameters_store.save_setup_parameters", side_effect=fake_save), \
             patch("services.setups.parameters_service.setup_parameters_store.reset_setup_parameters", side_effect=fake_reset):
            res, meta = run_tool_call(
                "update_user_setup_parameters",
                {
                    "disable_indicators": ["rsi", "macd"],
                    "enable_indicators": ["cci"],
                    "global_rules": {"min_rr_ratio": 3.0, "enforce_strict_validation": True},
                    "indicators_config": {"cci": {"oversold": -150, "overbought": 150}},
                },
                prompt="desactiva rsi y macd, activa cci en -150/150 y pon R:R 3",
                owner_id=uid,
                current_session_id=str(uuid4()),
            )
            self.assertTrue(res["success"])
            self.assertEqual(res["global_rules"]["min_rr_ratio"], 3.0)
            self.assertIs(res["global_rules"]["enforce_strict_validation"], True)
            self.assertIn("rsi", res["disabled_indicators"])
            self.assertIn("macd", res["disabled_indicators"])
            active_by_id = {x["id"]: x["parameters"] for x in res["active_indicators"]}
            self.assertIn("cci", active_by_id)
            self.assertEqual(active_by_id["cci"]["oversold"], -150)
            self.assertTrue(meta["setup_params_updated"])

            # Error limpio si el modelo inventa un ID inexistente
            bad_res, bad_meta = run_tool_call(
                "update_user_setup_parameters",
                {"disable_indicators": ["indicador_falso"]},
                prompt="desactiva indicador_falso",
                owner_id=uid,
                current_session_id=str(uuid4()),
            )
            self.assertFalse(bad_res["success"])
            self.assertFalse(bad_meta["success"])

            # Stream SSE debe emitir setup_params_updated para sincronizar el frontend
            r1 = [b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c_upd","function":{"name":"update_user_setup_parameters","arguments":"{\\"disable_indicators\\": [\\"vpvr\\"], \\"global_rules\\": {\\"min_rr_ratio\\": 2.8}}"}}]},"finish_reason":"tool_calls"}]}\n']
            r2 = [b'data: {"choices":[{"delta":{"content":"Parametros actualizados."},"finish_reason":"stop"}]}\n']

            class _FakeResp:
                def __init__(self, lines):
                    self._lines = iter(lines)
                def __iter__(self):
                    return self._lines
                def __enter__(self):
                    return self
                def __exit__(self, *a):
                    return False

            with patch("services.chat.context.get_api_key", return_value="test-key"), \
                 patch("services.chat.stream.urlopen", side_effect=[_FakeResp(r1), _FakeResp(r2)]):
                events = list(nvidia_chat_stream(
                    prompt="desactiva vpvr y pon rr 2.8",
                    intent="casual",
                    owner_id=uid,
                    current_session_id=str(uuid4()),
                ))

            sync_events = [e for e in events if e.get("type") == "setup_params_updated"]
            self.assertEqual(len(sync_events), 1)
            self.assertEqual(sync_events[0]["profile"]["global_rules"]["min_rr_ratio"], 2.8)
            self.assertFalse(sync_events[0]["profile"]["indicators_config"]["vpvr"]["enabled"])

    def test_model_can_persist_backtest_tuned_setup_parameters(self):
        defaults = get_default_setup_parameters()
        state_box = {**defaults, "preset_name": "Baseline", "user_configured": True}

        def fake_save(owner_id, payload):
            _, g_rules, inds = validate_and_normalize_parameters(payload, base_payload=state_box)
            state_box["preset_name"] = payload.get("preset_name", state_box["preset_name"])
            state_box["global_rules"] = g_rules
            state_box["indicators_config"] = inds
            return dict(state_box)

        with patch("services.setups.parameters_service.setup_parameters_store.save_setup_parameters", side_effect=fake_save):
            res, meta = run_tool_call(
                "update_user_setup_parameters",
                {
                    "preset_name": "Backtest OOS Winner",
                    "global_rules": {"min_confluence_score": 72},
                    "indicators_config": {
                        "rsi": {"oversold": 26},
                        "adx": {"min_adx": 24.5},
                    },
                },
                prompt="guarda los parámetros que mejoraron el winrate tras validar OOS",
                owner_id=uuid4(),
                current_session_id=str(uuid4()),
            )

        self.assertTrue(res["success"])
        self.assertEqual(res["preset_name"], "Backtest OOS Winner")
        self.assertEqual(res["global_rules"]["min_confluence_score"], 72)
        active_by_id = {item["id"]: item["parameters"] for item in res["active_indicators"]}
        self.assertEqual(active_by_id["rsi"]["oversold"], 26)
        self.assertEqual(active_by_id["adx"]["min_adx"], 24.5)
        self.assertTrue(meta["setup_params_updated"])

    def test_create_setup_mcp_blocks_in_strict_mode(self):
        defaults = get_default_setup_parameters()
        defaults["global_rules"]["min_rr_ratio"] = 3.0
        defaults["global_rules"]["enforce_strict_validation"] = True
        stored = {"preset_name": "Strict 3R", "user_configured": True, **defaults}

        with patch(
            "services.setups.parameters_service.setup_parameters_store.get_setup_parameters",
            return_value=stored,
        ):
            res, meta = run_tool_call(
                "create_trading_setup",
                {
                    "symbol": "BTCUSDT",
                    "direction": "LONG",
                    "entry_price": 100.0,
                    "stop_loss": 95.0,
                    "take_profit": 105.0,  # R:R = 1.0 < 3.0
                },
                prompt="crea setup",
                owner_id=uuid4(),
                current_session_id=str(uuid4()),
            )
        self.assertFalse(res["success"])
        self.assertTrue(res.get("policy_violation"))
        self.assertFalse(meta["success"])

    def test_prompt_uses_dynamic_user_rules_and_disabled_list(self):
        defaults = get_default_setup_parameters()
        defaults["global_rules"]["min_rr_ratio"] = 3.2
        defaults["global_rules"]["min_confluence_score"] = 75
        defaults["indicators_config"]["rsi"]["enabled"] = False
        policy = build_active_setup_policy(
            profile={**defaults, "preset_name": "Alta Convicción", "user_configured": True}
        )
        prompt = get_trading_system_prompt(
            indicator_data={"symbol": "BTCUSDT", "precio": 90000.0, "market": "crypto", "timeframe": "15m", "provider": "coinbase"},
            intent="analysis",
            setup_policy=policy,
        )
        self.assertIn("USER-CONFIGURED TRADING SETUP PROFILE", prompt)
        self.assertIn("Alta Convicción", prompt)
        self.assertIn(">= 3.2", prompt)
        self.assertIn("+75/100", prompt)
        self.assertIn("DISABLED INDICATORS (IGNORED COMPLETELY", prompt)
        self.assertIn("`rsi`", prompt)

    def test_prompt_requires_oos_validated_setup_parameter_optimization(self):
        prompt = get_trading_system_prompt(
            indicator_data={"symbol": "BTCUSDT", "precio": 90000.0, "market": "crypto", "timeframe": "15m", "provider": "coinbase"},
            intent="analysis",
        )
        self.assertIn("SETUP PARAMETER OPTIMIZATION", prompt)
        self.assertIn("training 80%", prompt)
        self.assertIn("never save each trial", prompt)
        self.assertIn("OOS winrate is at least baseline minus 5 percentage points", prompt)

        casual_prompt = get_trading_system_prompt(intent="casual")
        self.assertIn("improve backtest winrate by editing setup parameters", casual_prompt)
        self.assertIn("validate once on OOS before persisting", casual_prompt)

        update_tool = next(tool for tool in CHAT_TOOLS if tool["function"]["name"] == "update_user_setup_parameters")
        self.assertIn("nunca guardes cada prueba ni optimices sobre OOS", update_tool["function"]["description"])

    def test_mtf_and_swarm_respect_disabled_indicators(self):
        snapshot = {
            "timeframe": "1h",
            "precio": 1700.0,
            "ema50": 1650.0,
            "ema200": 1600.0,
            "rsi": 62.0,
            "macdHistogram": 2.0,
            "adx": 30.0,
            "plusDi": 28.0,
            "minusDi": 12.0,
            "buySignals": 8,
            "sellSignals": 1,
        }
        defaults = get_default_setup_parameters()
        # Apagar medias móviles, rsi y macd: el puntaje debe bajar drásticamente
        defaults["indicators_config"]["moving_averages"]["enabled"] = False
        defaults["indicators_config"]["rsi"]["enabled"] = False
        defaults["indicators_config"]["macd"]["enabled"] = False
        policy_off = build_active_setup_policy(profile={"preset_name": "SinTend", "user_configured": True, **defaults})

        full_mtf = _evaluate_timeframe_quant(snapshot)
        reduced_mtf = _evaluate_timeframe_quant(snapshot, setup_policy=policy_off)
        self.assertGreater(full_mtf["score"], reduced_mtf["score"])

        full_swarm = evaluate_timeframe_indicators(snapshot)
        reduced_swarm = evaluate_timeframe_indicators(snapshot, setup_policy=policy_off)
        self.assertGreater(full_swarm["score"], reduced_swarm["score"])


class TestSetupParametersRoutes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.config["TESTING"] = True
        cls.client = app.test_client()
        cls.user_id = uuid4()
        cls.user = {
            "id": cls.user_id,
            "email": "trader@synapse.com",
            "username": "trader",
            "is_active": True,
            "created_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc),
        }
        cls.token, _, _ = jwt_strategy.encode_access_token(str(cls.user_id))

    def test_get_patch_reset_setup_parameters_endpoints(self):
        defaults = get_default_setup_parameters()
        stored = {
            "owner_id": str(self.user_id),
            "preset_name": "Estándar Institucional",
            "user_configured": True,
            **defaults,
        }
        updated_stored = {
            **stored,
            "preset_name": "Mi Estrategia",
            "global_rules": {**defaults["global_rules"], "min_rr_ratio": 2.8},
        }

        with (
            patch("app.user_store.find_by_id", return_value=self.user),
            patch("services.setups.parameters_service.setup_parameters_store.get_setup_parameters", return_value=stored),
            patch("services.setups.parameters_service.setup_parameters_store.save_setup_parameters", return_value=updated_stored),
            patch("services.setups.parameters_service.setup_parameters_store.reset_setup_parameters", return_value=stored),
        ):
            headers = {"Authorization": f"Bearer {self.token}"}

            r_get = self.client.get("/api/setups/parameters", headers=headers)
            self.assertEqual(r_get.status_code, 200)
            body_get = r_get.get_json()
            self.assertEqual(body_get["total_count"], 19)
            self.assertEqual(len(body_get["catalog"]["indicators_catalog"]), 19)

            r_patch = self.client.patch(
                "/api/setups/parameters",
                headers=headers,
                json={"preset_name": "Mi Estrategia", "global_rules": {"min_rr_ratio": 2.8}},
            )
            self.assertEqual(r_patch.status_code, 200)
            self.assertEqual(r_patch.get_json()["global_rules"]["min_rr_ratio"], 2.8)

            r_put = self.client.put(
                "/api/setups/parameters",
                headers=headers,
                json={"preset_name": "Mi Estrategia"},
            )
            self.assertEqual(r_put.status_code, 200)

            r_reset = self.client.post("/api/setups/parameters/reset", headers=headers, json={})
            self.assertEqual(r_reset.status_code, 200)
            self.assertEqual(r_reset.get_json()["preset_name"], "Estándar Institucional")


if __name__ == "__main__":
    unittest.main()
