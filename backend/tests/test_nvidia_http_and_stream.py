"""Tests unitarios para `nvidia_http.py` y detección de truncamiento silencioso en `stream.py`."""

from http.client import IncompleteRead
import json
import os
import sys
from unittest.mock import MagicMock, patch

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)


class _MockResponse:
    def __init__(self, status_code=200, json_data=None, text="", headers=None, lines=None):
        self.status_code = status_code
        self._json_data = json_data
        self.text = text
        self.headers = headers or {}
        self._lines = lines

    def json(self):
        if isinstance(self._json_data, Exception):
            raise self._json_data
        return self._json_data

    def iter_lines(self, decode_unicode=False):
        if callable(self._lines):
            yield from self._lines()
        elif self._lines is not None:
            for line in self._lines:
                yield line

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_resolve_http_timeouts_caps_stream_idle_timeout():
    from services.chat.nvidia_http import (
        CONNECT_TIMEOUT_SECONDS,
        STREAM_CHUNK_IDLE_TIMEOUT_SECONDS,
        SYNC_READ_TIMEOUT_SECONDS,
        resolve_http_timeouts,
    )

    assert resolve_http_timeouts(240, streaming=True) == (
        CONNECT_TIMEOUT_SECONDS,
        STREAM_CHUNK_IDLE_TIMEOUT_SECONDS,
    )
    assert 45.0 <= STREAM_CHUNK_IDLE_TIMEOUT_SECONDS <= 60.0
    assert resolve_http_timeouts(240, streaming=False) == (
        CONNECT_TIMEOUT_SECONDS,
        SYNC_READ_TIMEOUT_SECONDS,
    )
    assert resolve_http_timeouts(30.0, streaming=False) == (CONNECT_TIMEOUT_SECONDS, 30.0)


def test_get_nvidia_session_reuses_keep_alive_singleton():
    from services.chat import nvidia_http

    s1 = nvidia_http.get_nvidia_session()
    s2 = nvidia_http.get_nvidia_session()
    assert s1 is s2
    assert s1.headers.get("Connection") == "keep-alive"


def test_post_chat_json_retries_on_429_503_and_incomplete_read():
    from services.chat.nvidia_http import post_chat_json

    fake_session = MagicMock()
    fake_session.post.side_effect = [
        _MockResponse(status_code=429, text="rate limit", headers={"Retry-After": "1"}),
        _MockResponse(status_code=503, text="upstream busy"),
        IncompleteRead(b'{"partial":'),
        _MockResponse(status_code=200, json_data={"choices": [{"message": {"content": "ok"}}]}),
    ]

    sleeps = []
    with patch("services.chat.nvidia_http.get_nvidia_session", return_value=fake_session), \
         patch("services.chat.nvidia_http.time.sleep", side_effect=lambda s: sleeps.append(s)):
        data = post_chat_json(
            "https://integrate.api.nvidia.com/v1/chat/completions",
            {"model": "x"},
            {"Authorization": "Bearer k"},
            timeout=180,
        )

    assert data["choices"][0]["message"]["content"] == "ok"
    assert fake_session.post.call_count == 4
    assert len(sleeps) == 3


def test_iter_nvidia_sse_chunks_retries_before_first_token_then_streams():
    from services.chat.nvidia_http import iter_nvidia_sse_chunks
    import requests

    fake_session = MagicMock()
    fake_session.post.side_effect = [
        requests.exceptions.ReadTimeout("first token stall"),
        _MockResponse(status_code=502, text="bad gateway"),
        _MockResponse(
            status_code=200,
            lines=[
                b'data: {"choices":[{"delta":{"content":"Hola"}}]}',
                b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}',
                b"data: [DONE]",
            ],
        ),
    ]

    sleeps = []
    with patch("services.chat.nvidia_http.get_nvidia_session", return_value=fake_session), \
         patch("services.chat.nvidia_http.time.sleep", side_effect=lambda s: sleeps.append(s)):
        chunks = list(iter_nvidia_sse_chunks(
            "https://integrate.api.nvidia.com/v1/chat/completions",
            {"model": "x"},
            {"Authorization": "Bearer k"},
            timeout=240,
            streaming=True,
        ))

    assert len(chunks) == 2
    assert chunks[0]["choices"][0]["delta"]["content"] == "Hola"
    assert len(sleeps) == 2


def test_iter_nvidia_sse_chunks_raises_interrupted_if_dropped_mid_stream():
    from services.chat.nvidia_http import (
        NvidiaStreamInterruptedError,
        iter_nvidia_sse_chunks,
    )

    def broken_lines():
        yield b'data: {"choices":[{"delta":{"content":"Parte 1 "}}]}'
        raise IncompleteRead(b"cut")

    fake_session = MagicMock()
    fake_session.post.return_value = _MockResponse(status_code=200, lines=broken_lines)

    emitted = []
    raised = None
    with patch("services.chat.nvidia_http.get_nvidia_session", return_value=fake_session):
        try:
            for ch in iter_nvidia_sse_chunks(
                "https://integrate.api.nvidia.com/v1/chat/completions",
                {"model": "x"},
                {"Authorization": "Bearer k"},
                timeout=240,
                streaming=True,
            ):
                emitted.append(ch)
        except NvidiaStreamInterruptedError as exc:
            raised = exc

    assert len(emitted) == 1
    assert raised is not None
    assert fake_session.post.call_count == 1


def test_stream_resumes_on_silent_truncation_and_completes_cleanly():
    from services.chat.stream import nvidia_chat_stream

    fake_session = MagicMock()
    fake_session.post.side_effect = [
        # Ronda 1: termina sin finish_reason (truncamiento silencioso)
        _MockResponse(
            status_code=200,
            lines=[
                b'data: {"choices":[{"delta":{"content":"Primera mitad del analisis. "},"finish_reason":null}]}',
            ],
        ),
        # Auto-continuación: completa con finish_reason='stop'
        _MockResponse(
            status_code=200,
            lines=[
                b'data: {"choices":[{"delta":{"content":"Segunda mitad completa."},"finish_reason":"stop"}]}',
                b"data: [DONE]",
            ],
        ),
    ]

    with patch("services.chat.context.get_api_key", return_value="test-key"), \
         patch("services.chat.nvidia_http.get_nvidia_session", return_value=fake_session):
        events = list(nvidia_chat_stream(
            prompt="hola",
            intent="casual",
            owner_id="u1",
            current_session_id="s1",
        ))

    content = "".join(e.get("chunk", "") for e in events if e.get("type") == "content")
    assert content == "Primera mitad del analisis. Segunda mitad completa."
    assert any(e.get("type") == "done" for e in events)
    assert not any(e.get("type") == "error" for e in events)


def test_stream_warns_when_silent_truncation_persists_after_continuation():
    from services.chat.stream import nvidia_chat_stream, MAX_CONTINUATIONS

    def broken_after_first():
        yield b'data: {"choices":[{"delta":{"content":"Texto parcial "},"finish_reason":null}]}'
        raise IncompleteRead(b"dropped")

    responses = [_MockResponse(status_code=200, lines=broken_after_first)]
    for _ in range(MAX_CONTINUATIONS):
        responses.append(_MockResponse(
            status_code=200,
            lines=[b'data: {"choices":[{"delta":{},"finish_reason":null}]}'],
        ))

    fake_session = MagicMock()
    fake_session.post.side_effect = responses

    with patch("services.chat.context.get_api_key", return_value="test-key"), \
         patch("services.chat.nvidia_http.get_nvidia_session", return_value=fake_session):
        events = list(nvidia_chat_stream(
            prompt="hola",
            intent="casual",
            owner_id="u1",
            current_session_id="s1",
        ))

    content = "".join(e.get("chunk", "") for e in events if e.get("type") == "content")
    assert "Texto parcial" in content
    assert "se interrumpió antes de completar la respuesta" in content


def test_stream_emits_error_if_closed_silently_with_no_content():
    from services.chat.stream import nvidia_chat_stream

    fake_session = MagicMock()
    fake_session.post.return_value = _MockResponse(
        status_code=200,
        lines=[b'data: {"choices":[{"delta":{"reasoning_content":"solo pensando"},"finish_reason":null}]}'],
    )

    with patch("services.chat.context.get_api_key", return_value="test-key"), \
         patch("services.chat.nvidia_http.get_nvidia_session", return_value=fake_session):
        events = list(nvidia_chat_stream(
            prompt="hola",
            intent="casual",
            owner_id="u1",
            current_session_id="s1",
        ))

    errors = [e for e in events if e.get("type") == "error"]
    assert len(errors) == 1
    assert errors[0]["error_code"] == "STREAM_TRUNCATED"
    assert not any(e.get("type") == "done" for e in events)
