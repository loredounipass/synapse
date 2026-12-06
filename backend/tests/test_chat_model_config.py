import os
import sys
import unittest
from unittest.mock import patch

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services.chat.config import AVAILABLE_MODELS
from services.chat.context import build_tool_request_options, resolve_request_context


class TestNemotronSuperVLConfig(unittest.TestCase):
    def test_model_uses_reasoning_and_expected_token_limit(self):
        model = AVAILABLE_MODELS["nvidia-nemotron-super-vl"]

        self.assertEqual(model["id"], "nvidia/nemotron-3.5-super-vl-120b-a12b")
        self.assertTrue(model["reasoning"])
        self.assertEqual(model["max_tokens"], 49152)
        self.assertTrue(model["stream"])

    @patch("services.chat.context.get_trading_system_prompt", return_value="system prompt")
    @patch("services.chat.context.get_api_key", return_value="test-api-key")
    def test_request_context_includes_model_specific_options(self, _get_api_key, _get_system_prompt):
        context = resolve_request_context(
            prompt="hola",
            model_key="nvidia-nemotron-super-vl",
            temperature=None,
            max_tokens=None,
            history=None,
            global_context=None,
            indicator_data=None,
            intent="analysis",
            web_search_enabled=False,
            streaming=True,
        )

        self.assertEqual(context["sampling"], {"temperature": 1.0, "top_p": 0.95})
        self.assertEqual(context["effective_max_tokens"], 49152)
        self.assertTrue(context["stream"])
        self.assertEqual(context["headers"]["Accept"], "text/event-stream")
        self.assertEqual(
            context["request_options"],
            {
                "seed": 42,
                "chat_template_kwargs": {"enable_thinking": True},
            },
        )

    @patch("services.chat.context.get_trading_system_prompt", return_value="system prompt")
    @patch("services.chat.context.get_api_key", return_value="test-api-key")
    def test_non_streaming_context_disables_stream_header(self, _get_api_key, _get_system_prompt):
        context = resolve_request_context(
            prompt="hola",
            model_key="nvidia-nemotron-super-vl",
            temperature=None,
            max_tokens=None,
            history=None,
            global_context=None,
            indicator_data=None,
            intent="analysis",
            web_search_enabled=False,
            streaming=False,
        )

        self.assertFalse(context["stream"])
        self.assertNotIn("Accept", context["headers"])


class TestMiniMaxM31FlashConfig(unittest.TestCase):
    def test_model_uses_tested_inference_parameters(self):
        model = AVAILABLE_MODELS["minimax-m3-1-flash"]

        self.assertEqual(model["id"], "minimaxai/minimax-m3.1-flash")
        self.assertTrue(model["reasoning"])
        self.assertEqual(model["temperature"], 1.0)
        self.assertEqual(model["top_p"], 0.95)
        self.assertEqual(model["max_tokens"], 262144)
        self.assertEqual(model["casual_max_tokens"], 262144)
        self.assertTrue(model["stream"])
        self.assertEqual(model["request_options"], {"seed": 0})

    @patch("services.chat.context.get_trading_system_prompt", return_value="system prompt")
    @patch("services.chat.context.get_api_key", return_value="test-api-key")
    def test_request_context_includes_seed_and_streaming(self, _get_api_key, _get_system_prompt):
        context = resolve_request_context(
            prompt="Hola",
            model_key="minimax-m3-1-flash",
            temperature=None,
            max_tokens=None,
            history=None,
            global_context=None,
            indicator_data=None,
            intent="analysis",
            web_search_enabled=False,
            streaming=True,
        )

        self.assertEqual(context["model_id"], "minimaxai/minimax-m3.1-flash")
        self.assertEqual(context["sampling"], {"temperature": 1.0, "top_p": 0.95})
        self.assertEqual(context["effective_max_tokens"], 262144)
        self.assertTrue(context["stream"])
        self.assertEqual(context["request_options"], {"seed": 0})

    @patch("services.chat.context.get_trading_system_prompt", return_value="system prompt")
    @patch("services.chat.context.get_api_key", return_value="test-api-key")
    def test_casual_request_uses_increased_token_limit(self, _get_api_key, _get_system_prompt):
        context = resolve_request_context(
            prompt="Hola",
            model_key="minimax-m3-1-flash",
            temperature=None,
            max_tokens=None,
            history=None,
            global_context=None,
            indicator_data=None,
            intent="casual",
            web_search_enabled=False,
            streaming=True,
        )

        self.assertEqual(context["effective_max_tokens"], 262144)


class TestKimiK31ProConfig(unittest.TestCase):
    def test_model_uses_supported_inference_parameters(self):
        model = AVAILABLE_MODELS["moonshotai-kimi-k3.1-pro"]

        self.assertEqual(model["id"], "moonshotai/kimi-k3.1-pro")
        self.assertEqual(model["provider"], "Moonshot AI")
        self.assertTrue(model["reasoning"])
        self.assertEqual(model["temperature"], 1.0)
        self.assertNotIn("top_p", model)
        self.assertEqual(model["max_tokens"], 16384)
        self.assertEqual(model["casual_max_tokens"], 16384)
        self.assertTrue(model["stream"])
        self.assertFalse(model["supports_tool_choice"])
        self.assertEqual(model["request_options"], {"seed": 0, "reasoning_effort": "low"})

    @patch("services.chat.context.get_trading_system_prompt", return_value="system prompt")
    @patch("services.chat.context.get_api_key", return_value="test-api-key")
    def test_request_context_uses_only_supported_options(self, _get_api_key, _get_system_prompt):
        context = resolve_request_context(
            prompt="Analiza BTC",
            model_key="moonshotai-kimi-k3.1-pro",
            temperature=None,
            max_tokens=None,
            history=None,
            global_context=None,
            indicator_data={"provider": "coinbase"},
            intent="analysis",
            web_search_enabled=False,
            streaming=True,
        )

        self.assertEqual(context["model_id"], "moonshotai/kimi-k3.1-pro")
        self.assertEqual(context["sampling"], {"temperature": 1.0})
        self.assertEqual(context["effective_max_tokens"], 16384)
        self.assertEqual(context["request_options"], {"seed": 0, "reasoning_effort": "low"})
        self.assertTrue(context["stream"])
        self.assertEqual(context["headers"]["Accept"], "text/event-stream")
        self.assertIsNone(context["required_initial_tool"])

    @patch("services.chat.context.get_trading_system_prompt", return_value="system prompt")
    @patch("services.chat.context.get_api_key", return_value="test-api-key")
    def test_casual_request_keeps_supported_token_limit(self, _get_api_key, _get_system_prompt):
        context = resolve_request_context(
            prompt="Hola",
            model_key="moonshotai-kimi-k3.1-pro",
            temperature=None,
            max_tokens=None,
            history=None,
            global_context=None,
            indicator_data=None,
            intent="casual",
            web_search_enabled=False,
            streaming=False,
        )

        self.assertEqual(context["effective_max_tokens"], 16384)
        self.assertFalse(context["stream"])
        self.assertNotIn("Accept", context["headers"])

    def test_tool_options_omit_unsupported_tool_choice(self):
        model = AVAILABLE_MODELS["moonshotai-kimi-k3.1-pro"]
        tools = [{"type": "function", "function": {"name": "lookup", "parameters": {}}}]

        self.assertEqual(build_tool_request_options(model, tools, "auto"), {"tools": tools})
        self.assertEqual(build_tool_request_options(model, tools, "none"), {})


class TestMistralLarge4Config(unittest.TestCase):
    def test_model_uses_vendor_recommended_parameters_and_requested_token_limit(self):
        model = AVAILABLE_MODELS["mistralai-mistral-large-4"]

        self.assertEqual(model["id"], "mistralai/mistral-large-4-1t-a52b")
        self.assertEqual(model["provider"], "Mistral AI")
        self.assertTrue(model["reasoning"])
        self.assertEqual(model["temperature"], 1.0)
        self.assertEqual(model["top_p"], 0.95)
        self.assertEqual(model["max_tokens"], 16384)
        self.assertEqual(model["casual_max_tokens"], 16384)
        self.assertTrue(model["stream"])
        self.assertEqual(model["request_options"], {"seed": 0, "reasoning_effort": "high"})

    @patch("services.chat.context.get_trading_system_prompt", return_value="system prompt")
    @patch("services.chat.context.get_api_key", return_value="test-api-key")
    def test_request_context_includes_supported_sampling_and_reasoning(self, _get_api_key, _get_system_prompt):
        context = resolve_request_context(
            prompt="Hola",
            model_key="mistralai-mistral-large-4",
            temperature=None,
            max_tokens=None,
            history=None,
            global_context=None,
            indicator_data=None,
            intent="casual",
            web_search_enabled=False,
            streaming=True,
        )

        self.assertEqual(context["sampling"], {"temperature": 1.0, "top_p": 0.95})
        self.assertEqual(context["effective_max_tokens"], 16384)
        self.assertEqual(context["request_options"], {"seed": 0, "reasoning_effort": "high"})
        self.assertTrue(context["stream"])

    def test_tool_choice_remains_enabled(self):
        model = AVAILABLE_MODELS["mistralai-mistral-large-4"]
        tools = [{"type": "function", "function": {"name": "lookup", "parameters": {}}}]

        self.assertEqual(
            build_tool_request_options(model, tools, "auto"),
            {"tools": tools, "tool_choice": "auto"},
        )


class TestStreamModelConfig(unittest.TestCase):
    def test_each_model_defines_streaming_preference(self):
        self.assertTrue(AVAILABLE_MODELS)
        self.assertTrue(all(isinstance(model.get("stream"), bool) for model in AVAILABLE_MODELS.values()))

    def test_deprecated_models_are_removed(self):
        self.assertNotIn("meta-muse", AVAILABLE_MODELS)
        self.assertNotIn("google-diffusiongemma", AVAILABLE_MODELS)


if __name__ == "__main__":
    unittest.main()
