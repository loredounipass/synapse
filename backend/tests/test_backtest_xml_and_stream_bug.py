"""Tests de regresión desde el núcleo para fallas de backtesting y streaming SSE.

Verifica las correcciones reales en `stream.py`, `completion.py`, `tool_parsing.py`
y `routes_chat.py`:
1. `final_payload` y `cont_payload` conservan `tools` (con `tool_choice='none'`)
   y filtran cualquier XML residual.
2. `<tool_call><function=...><parameter=...>` emitido en `content` (incluso partido
   entre chunks o dividido entre `reasoning_content` y `content`) se recupera,
   ejecuta en el Sandbox y nunca filtra XML al chat.
3. Etiquetas XML huérfanas (`</parameter></function></tool_call>`) se ocultan del
   chat y disparan autorecuperación JSON limpia.
4. Argumentos JSON truncados por límite de tokens rescatan código Python válido o
   entregan un error accionable al modelo para autodepuración.
5. `index=None` en `delta['tool_calls']` no descarta la herramienta.
6. `routes_chat.py` emite `: keepalive` mientras espera al LLM en backtests lentos.
7. Comparaciones matemáticas como `ADX < 25` no se ven afectadas por el filtro XML.
"""

import json
import time
from unittest.mock import patch


class _FakeSSEResp:
    def __init__(self, lines):
        self._lines = list(lines)

    def __iter__(self):
        return iter(self._lines)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _FakeSyncResp:
    def __init__(self, payload_dict):
        self._raw = json.dumps(payload_dict).encode("utf-8")

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_final_payload_keeps_tools_with_none_and_strips_xml_after_max_rounds():
    from services.chat.stream import nvidia_chat_stream, MAX_TOOL_ROUNDS

    captured_payloads = []

    def fake_urlopen(req, timeout=None):
        body = json.loads(req.data.decode("utf-8"))
        captured_payloads.append(body)
        idx = len(captured_payloads)
        if idx <= MAX_TOOL_ROUNDS:
            return _FakeSSEResp([
                b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c_'
                + str(idx).encode()
                + b'","function":{"name":"run_sandbox_code","arguments":"{\\"code\\": \\"print(1)\\"}"}}]},"finish_reason":"tool_calls"}]}\n'
            ])
        leaked_xml = (
            "Resumen final del backtest.\n"
            "<tool_call>\n<function=run_sandbox_code>\n<parameter=code>\n"
            "print('should be stripped')\n"
            "</parameter>\n</function>\n</tool_call>"
        )
        return _FakeSSEResp([
            f'data: {json.dumps({"choices": [{"delta": {"content": leaked_xml}, "finish_reason": "stop"}]})}\n'.encode("utf-8")
        ])

    with patch("services.chat.context.get_api_key", return_value="test-key"), \
         patch("services.chat.stream.urlopen", side_effect=fake_urlopen):
        events = list(nvidia_chat_stream(
            prompt="haz un backtesting en sandbox",
            intent="casual",
            owner_id="u1",
            current_session_id="s1",
        ))

    assert len(captured_payloads) == MAX_TOOL_ROUNDS + 1
    final_body = captured_payloads[-1]
    content_joined = "".join(e.get("chunk", "") for e in events if e.get("type") == "content")

    assert "tools" in final_body and len(final_body["tools"]) > 0
    assert final_body.get("tool_choice") == "none"
    assert "Resumen final del backtest." in content_joined
    assert "</parameter>" not in content_joined
    assert "</function>" not in content_joined
    assert "</tool_call>" not in content_joined
    assert "<tool_call>" not in content_joined


def test_full_xml_tool_call_in_content_is_recovered_and_executed_in_sandbox():
    from services.chat.stream import nvidia_chat_stream

    round_num = {"n": 0}

    def fake_urlopen(req, timeout=None):
        round_num["n"] += 1
        if round_num["n"] == 1:
            # Simula etiquetas partidas en chunks pequeños + XML tool_call en content
            chunks = [
                "Analizando...",
                "<to",
                "ol_call>\n<function=run_sandbox_code>\n<parameter=code>\n",
                "print('[RESULT] Win Rate: 68.0%')\n",
                "</para",
                "meter>\n</func",
                "tion>\n</tool_call>",
            ]
            return _FakeSSEResp([
                f'data: {json.dumps({"choices": [{"delta": {"content": c}, "finish_reason": None}]})}\n'.encode("utf-8")
                for c in chunks
            ] + [b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n'])
        return _FakeSSEResp([
            b'data: {"choices":[{"delta":{"content":"Backtest completado con Win Rate 68.0%."},"finish_reason":"stop"}]}\n'
        ])

    with patch("services.chat.context.get_api_key", return_value="test-key"), \
         patch("services.chat.stream.urlopen", side_effect=fake_urlopen):
        events = list(nvidia_chat_stream(
            prompt="haz backtesting de ETHUSDT",
            intent="casual",
            owner_id="u1",
            current_session_id="s1",
        ))

    content_joined = "".join(e.get("chunk", "") for e in events if e.get("type") == "content")
    sandbox_actions = [e for e in events if e.get("type") == "sandbox_action"]

    assert len(sandbox_actions) == 1
    assert sandbox_actions[0]["output"]["success"] is True
    assert sandbox_actions[0]["output"]["metrics"]["win_rate"] == 68.0
    assert "<tool_call>" not in content_joined
    assert "</parameter>" not in content_joined
    assert "Win Rate 68.0%" in content_joined


def test_partial_orphan_xml_tail_triggers_clean_json_recovery_and_hides_xml():
    from services.chat.stream import nvidia_chat_stream

    round_num = {"n": 0}

    def fake_urlopen(req, timeout=None):
        round_num["n"] += 1
        if round_num["n"] == 1:
            leaked_chunk = (
                "Usaremos el 'signal_long' original como proxy.\n"
                "print(trades_df.nsmallest(5, 'pnl_pct'))\n\n"
                "</parameter>\n\n</function>\n\n</tool_call>"
            )
            return _FakeSSEResp([
                f'data: {json.dumps({"choices": [{"delta": {"content": leaked_chunk}, "finish_reason": "stop"}]})}\n'.encode("utf-8")
            ])
        if round_num["n"] == 2:
            # Tras el mensaje de recuperación, el modelo emite tool_call JSON limpio
            return _FakeSSEResp([
                b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c_rec","function":{"name":"run_sandbox_code","arguments":"{\\"code\\": \\"print(\\\\\\"[RESULT] Trades: 14\\\\\\")\\"}"}}]},"finish_reason":"tool_calls"}]}\n'
            ])
        return _FakeSSEResp([
            b'data: {"choices":[{"delta":{"content":"Recuperado: 14 trades ejecutados."},"finish_reason":"stop"}]}\n'
        ])

    with patch("services.chat.context.get_api_key", return_value="test-key"), \
         patch("services.chat.stream.urlopen", side_effect=fake_urlopen):
        events = list(nvidia_chat_stream(
            prompt="haz backtesting de ETHUSDT",
            intent="casual",
            owner_id="u1",
            current_session_id="s1",
        ))

    content_joined = "".join(e.get("chunk", "") for e in events if e.get("type") == "content")
    sandbox_actions = [e for e in events if e.get("type") == "sandbox_action"]

    assert "</parameter>" not in content_joined
    assert "</function>" not in content_joined
    assert "</tool_call>" not in content_joined
    assert len(sandbox_actions) == 1
    assert sandbox_actions[0]["output"]["metrics"]["trades"] == 14
    assert "14 trades ejecutados" in content_joined


def test_truncated_json_tool_call_recovers_valid_code_or_returns_clear_error():
    from services.chat.stream import nvidia_chat_stream

    # Caso A: código completo válido, solo faltó cerrar comilla/llave del JSON
    recorded_msgs_a = []

    def fake_urlopen_a(req, timeout=None):
        body = json.loads(req.data.decode("utf-8"))
        for msg in body.get("messages", []):
            if msg.get("role") == "tool" and msg not in recorded_msgs_a:
                recorded_msgs_a.append(msg)
        if not recorded_msgs_a:
            truncated_args = '{"code": "print(\'[RESULT] Win Rate: 70%\')'  # falta cierre "}
            chunk = {
                "choices": [{
                    "delta": {"tool_calls": [{"index": 0, "id": "call_a", "function": {"name": "run_sandbox_code", "arguments": truncated_args}}]},
                    "finish_reason": "length",
                }]
            }
            return _FakeSSEResp([f"data: {json.dumps(chunk)}\n".encode("utf-8")])
        return _FakeSSEResp([b'data: {"choices":[{"delta":{"content":"Listo 70%."},"finish_reason":"stop"}]}\n'])

    with patch("services.chat.context.get_api_key", return_value="test-key"), \
         patch("services.chat.stream.urlopen", side_effect=fake_urlopen_a):
        events_a = list(nvidia_chat_stream(
            prompt="haz backtesting en sandbox",
            intent="casual",
            owner_id="u1",
            current_session_id="s1",
        ))

    res_a = json.loads(recorded_msgs_a[0]["content"])
    assert res_a["success"] is True
    assert res_a["metrics"]["win_rate"] == 70
    assert any(e.get("type") == "sandbox_action" for e in events_a)

    # Caso B: código truncado a media sintaxis devuelve error claro sobre truncamiento JSON
    recorded_msgs_b = []

    def fake_urlopen_b(req, timeout=None):
        body = json.loads(req.data.decode("utf-8"))
        for msg in body.get("messages", []):
            if msg.get("role") == "tool" and msg not in recorded_msgs_b:
                recorded_msgs_b.append(msg)
        if not recorded_msgs_b:
            truncated_args = '{"code": "if True:\\n    print(\'cortado'
            chunk = {
                "choices": [{
                    "delta": {"tool_calls": [{"index": 0, "id": "call_b", "function": {"name": "run_sandbox_code", "arguments": truncated_args}}]},
                    "finish_reason": "length",
                }]
            }
            return _FakeSSEResp([f"data: {json.dumps(chunk)}\n".encode("utf-8")])
        return _FakeSSEResp([b'data: {"choices":[{"delta":{"content":"Corregido."},"finish_reason":"stop"}]}\n'])

    with patch("services.chat.context.get_api_key", return_value="test-key"), \
         patch("services.chat.stream.urlopen", side_effect=fake_urlopen_b):
        list(nvidia_chat_stream(
            prompt="haz backtesting en sandbox",
            intent="casual",
            owner_id="u1",
            current_session_id="s1",
        ))

    res_b = json.loads(recorded_msgs_b[0]["content"])
    assert res_b["success"] is False
    assert "truncad" in res_b["error"].lower()


def test_tool_call_index_none_still_executes_tool_call():
    from services.chat.stream import nvidia_chat_stream

    round_n = {"n": 0}

    def fake_urlopen(req, timeout=None):
        round_n["n"] += 1
        if round_n["n"] == 1:
            chunk = {
                "choices": [{
                    "delta": {
                        "tool_calls": [{
                            "index": None,
                            "id": "call_idx_none",
                            "function": {"name": "run_sandbox_code", "arguments": '{"code": "print(\'[RESULT] Edge: 2.1\')"}'},
                        }]
                    },
                    "finish_reason": "tool_calls",
                }]
            }
            return _FakeSSEResp([f"data: {json.dumps(chunk)}\n".encode("utf-8")])
        return _FakeSSEResp([b'data: {"choices":[{"delta":{"content":"OK."},"finish_reason":"stop"}]}\n'])

    with patch("services.chat.context.get_api_key", return_value="test-key"), \
         patch("services.chat.stream.urlopen", side_effect=fake_urlopen):
        events = list(nvidia_chat_stream(
            prompt="ejecuta en sandbox",
            intent="casual",
            owner_id="u1",
            current_session_id="s1",
        ))

    sandbox_actions = [e for e in events if e.get("type") == "sandbox_action"]
    assert len(sandbox_actions) == 1
    assert sandbox_actions[0]["output"]["metrics"]["edge"] == 2.1


def test_routes_chat_sse_emits_keepalive_during_slow_llm_backtest():
    patch("database.chat_store.initialize_database").start()
    patch("common.sockets.init_sockets").start()
    patch("gateways.stream_manager.init_market_streams").start()

    from uuid import uuid4
    from app import app
    from auth.strategies import jwt_strategy

    app.config["TESTING"] = True
    client = app.test_client()
    uid = uuid4()
    sid = str(uuid4())
    token, _, _ = jwt_strategy.encode_access_token(str(uid))

    def slow_stream(**kwargs):
        time.sleep(0.18)
        yield {"type": "content", "chunk": "ok"}
        yield {"type": "done", "model": "nvidia-nemotron", "memory_accessed": []}

    with patch("controllers.routes_chat._SSE_KEEPALIVE_SECONDS", 0.05), \
         patch("auth.strategies.jwt_strategy.is_blacklisted", return_value=False), \
         patch("database.user_store.find_by_id", return_value={"id": uid, "email": "a@b.com", "username": "u", "is_active": True}), \
         patch("database.chat_store.get_state", return_value={
             "selected_model": "nvidia-nemotron",
             "web_search_enabled": False,
             "agent_models": {},
             "sessions": [{"id": sid, "symbol": "BTCUSDT", "title": "T", "messages": []}],
         }), \
         patch("controllers.routes_chat.nvidia_chat_stream", side_effect=slow_stream):
        res = client.post(
            "/api/chat",
            json={"prompt": "hola", "session_id": sid, "stream": True},
            headers={"Authorization": f"Bearer {token}"},
        )
        raw_sse = res.get_data(as_text=True)

    assert ": keepalive" in raw_sse
    assert '"chunk": "ok"' in raw_sse


def test_completion_non_streaming_recovers_xml_tool_call_and_keeps_tools_on_final():
    from services.chat.completion import nvidia_chat

    r1 = _FakeSyncResp({
        "choices": [{
            "message": {
                "role": "assistant",
                "content": (
                    "<tool_call>\n<function=run_sandbox_code>\n<parameter=code>\n"
                    "print('[RESULT] Expectancy: 1.45')\n"
                    "</parameter>\n</function>\n</tool_call>"
                ),
            }
        }]
    })
    r2 = _FakeSyncResp({
        "choices": [{
            "message": {
                "role": "assistant",
                "content": "Listo con expectancy 1.45.",
                "tool_calls": [],
            }
        }]
    })

    with patch("services.chat.context.get_api_key", return_value="test-key"), \
         patch("services.chat.completion.urlopen", side_effect=[r1, r2]):
        content, tools_used = nvidia_chat(
            prompt="ejecuta en sandbox",
            intent="casual",
            owner_id="u1",
            current_session_id="s1",
        )

    assert "1.45" in content
    assert len(tools_used) == 1
    assert tools_used[0]["success"] is True
    assert tools_used[0]["sandbox_action"]["output"]["metrics"]["expectancy"] == 1.45


def test_streaming_xml_tag_filter_preserves_math_comparisons():
    from services.chat.tool_parsing import StreamingXmlTagFilter

    f = StreamingXmlTagFilter()
    chunks = ["Tendencia débil: ADX <", " 25 y RSI <", " 30. Confirmado."]
    out = "".join(f.feed(c) for c in chunks) + f.flush()
    assert out == "Tendencia débil: ADX < 25 y RSI < 30. Confirmado."
