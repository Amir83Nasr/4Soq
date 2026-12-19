"""AI settings, completion service, and chat-completions client (mocked HTTP)."""

import json
import socket
import time
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.database import get_engine
from app.integrations.openai_compatible import (
    AIAuthError,
    AICompletion,
    AIError,
    AINetworkError,
    AIResponseError,
    OpenAICompatibleClient,
)
from app.services.ai import AIProviderError, AIService
from tests.helpers import login, login_as, login_owner

SETTINGS_URL = "/api/v1/ai/settings"
TEST_URL = "/api/v1/ai/test"
STREAM_URL = "/api/v1/ai/stream"
DEFAULT_BASE_URL = "https://api.gapgpt.ir/v1"
DEFAULT_MODEL_ID = "gapgpt-deepseek-v4.1-flash"


def _client(handler: Any) -> OpenAICompatibleClient:
    return OpenAICompatibleClient(
        base_url="https://ai.test/v1/",
        api_key="sk-test",
        model_id="test-model",
        transport=httpx.MockTransport(handler),
    )


def _completion(content: Any) -> dict[str, Any]:
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "model": "test-model",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}}],
    }


# ── Client contract ─────────────────────────────────────────


def test_client_posts_chat_completions_with_system_prompt() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = request.read().decode()
        return httpx.Response(200, json=_completion("سلام"))

    completion = _client(handler).complete(
        [{"role": "user", "content": "سلام!"}],
        system_prompt="دستیار فروشگاه باش.",
    )

    assert completion == AICompletion(text="سلام", model="test-model")
    assert captured["url"] == "https://ai.test/v1/chat/completions"
    assert captured["auth"] == "Bearer sk-test"
    assert '"role":"system"' in str(captured["body"])
    assert '"role":"user"' in str(captured["body"])
    assert "دستیار فروشگاه باش." in str(captured["body"])


def test_client_accepts_typed_content_parts() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": [
                                {"type": "text", "text": "سلام "},
                                {"type": "text", "text": "دنیا"},
                            ]
                        }
                    }
                ]
            },
        )

    assert _client(handler).complete([]).text == "سلام دنیا"


def test_client_rejects_bad_credentials() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "bad key"}})

    with pytest.raises(AIAuthError):
        _client(handler).complete([])


def test_client_maps_provider_errors_without_leaking_the_key() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": {"message": "model not found"}})

    with pytest.raises(AIResponseError) as excinfo:
        _client(handler).complete([])
    assert excinfo.value.status_code == 404
    assert "model not found" in str(excinfo.value)
    assert "sk-test" not in str(excinfo.value)


def test_client_maps_network_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    with pytest.raises(AINetworkError):
        _client(handler).complete([])


def test_client_rejects_non_json_and_empty_responses() -> None:
    def non_json(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>oops</html>")

    with pytest.raises(AIResponseError):
        _client(non_json).complete([])

    def empty(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_completion("   "))

    with pytest.raises(AIResponseError):
        _client(empty).complete([])


def test_client_requires_complete_configuration() -> None:
    client = OpenAICompatibleClient(base_url="", api_key="", model_id="")
    with pytest.raises(AIError):
        client.complete([])


def test_client_streams_sse_deltas_and_skips_reasoning() -> None:
    frames = [
        {"choices": [{"delta": {"reasoning_content": "فکر"}}]},
        {"choices": [{"delta": {"content": "سلام"}}]},
        {"choices": [{"delta": {"content": " دنیا"}}]},
    ]
    body = (
        "".join(f"data: {json.dumps(frame, ensure_ascii=False)}\n\n" for frame in frames)
        + "data: [DONE]\n\n"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.read())["stream"] is True
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=body.encode(),
        )

    chunks = list(
        _client(handler).stream(
            [{"role": "user", "content": "سلام"}],
            system_prompt="فارسی پاسخ بده.",
        )
    )
    assert chunks == ["سلام", " دنیا"]


def test_client_stream_falls_back_to_a_full_json_body() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            json=_completion("سلام"),
        )

    assert list(_client(handler).stream([])) == ["سلام"]


def test_client_stream_rejects_oversized_lines_and_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def long_line(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=b"data: " + b"x" * 70_000 + b"\n\n",
        )

    with pytest.raises(AIResponseError):
        list(_client(long_line).stream([]))

    def oversize_output(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=b'data: {"choices":[{"delta":{"content":"123456"}}]}\n\ndata: [DONE]\n\n',
        )

    monkeypatch.setattr(
        "app.integrations.openai_compatible.MAX_STREAM_OUTPUT_CHARS",
        5,
    )
    with pytest.raises(AIResponseError):
        list(_client(oversize_output).stream([]))


def test_client_stream_enforces_a_total_duration(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content='data: {"choices":[{"delta":{"content":"سلام"}}]}\n\ndata: [DONE]\n\n'.encode(),
        )

    monkeypatch.setattr("app.integrations.openai_compatible.MAX_STREAM_DURATION_SECONDS", -1.0)
    with pytest.raises(AIResponseError):
        list(_client(handler).stream([]))


def test_client_stream_maps_auth_and_provider_errors() -> None:
    def unauthorized(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "bad key"}})

    with pytest.raises(AIAuthError):
        list(_client(unauthorized).stream([]))

    def server_error(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": {"message": "boom"}})

    with pytest.raises(AIResponseError) as excinfo:
        list(_client(server_error).stream([]))
    assert excinfo.value.status_code == 500


def test_client_stream_rejects_empty_streams_and_error_frames() -> None:
    def empty(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=b"data: [DONE]\n\n",
        )

    with pytest.raises(AIResponseError):
        list(_client(empty).stream([]))

    def stream_error(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=b'data: {"error": {"message": "quota exceeded"}}\n\n',
        )

    with pytest.raises(AIResponseError) as excinfo:
        list(_client(stream_error).stream([]))
    assert "quota exceeded" in str(excinfo.value)


# ── Owner-only settings ─────────────────────────────────────


def test_ai_settings_require_the_owner(client: TestClient) -> None:
    assert client.get(SETTINGS_URL).status_code == 401
    assert client.put(SETTINGS_URL, json={"model_id": "x"}).status_code == 401
    assert client.post(TEST_URL, json={"prompt": "سلام"}).status_code == 401

    # Admins cannot read, save, or test the shared connection.
    login(client)
    assert client.get(SETTINGS_URL).status_code == 403
    assert client.put(SETTINGS_URL, json={"model_id": "admin-model"}).status_code == 403
    assert client.post(TEST_URL, json={"prompt": "سلام"}).status_code == 403

    # Viewers stay read-only.
    created = client.post(
        "/api/v1/users",
        json={"username": "ai-viewer", "password": "viewer-pass-123", "role": "viewer"},
    )
    assert created.status_code == 201, created.text
    login_as(client, "ai-viewer", "viewer-pass-123")
    assert client.get(SETTINGS_URL).status_code == 403
    assert client.put(SETTINGS_URL, json={"model_id": "x"}).status_code == 403
    assert client.post(TEST_URL, json={"prompt": "سلام"}).status_code == 403


def test_ai_stream_remains_owner_only(client: TestClient) -> None:
    assert client.post(STREAM_URL, json={"prompt": "سلام"}).status_code == 401
    login(client)
    assert client.post(STREAM_URL, json={"prompt": "سلام"}).status_code == 403


def test_ai_settings_defaults(client: TestClient) -> None:
    login_owner(client)
    r = client.get(SETTINGS_URL)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["base_url"] == DEFAULT_BASE_URL
    assert data["model_id"] == DEFAULT_MODEL_ID
    assert data["api_key_set"] is False
    assert data["configured"] is False
    assert "system_prompt" not in data
    # Built-in prompts are always sent by the server; the settings fields hold
    # only additional instructions and start empty.
    assert data["product_system_prompt"] == ""
    assert data["dashboard_system_prompt"] == ""
    assert data["report_system_prompt"] == ""
    assert data["purchase_report_system_prompt"] == ""
    assert data["assistant_system_prompt"] == ""


def test_ai_settings_update_never_returns_the_key(client: TestClient) -> None:
    login_owner(client)
    r = client.put(
        SETTINGS_URL,
        json={
            "base_url": "https://ai.example/v1/",
            "api_key": "sk-owner-secret",
            "model_id": "own-model",
            "product_system_prompt": "دستور دلخواه کالا",
            "dashboard_system_prompt": "دستور دلخواه داشبورد",
            "report_system_prompt": "دستور دلخواه گزارش",
            "purchase_report_system_prompt": "دستور دلخواه گزارش خرید",
            "assistant_system_prompt": "دستور دلخواه دستیار",
        },
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["base_url"] == "https://ai.example/v1"
    assert data["model_id"] == "own-model"
    assert data["product_system_prompt"] == "دستور دلخواه کالا"
    assert data["dashboard_system_prompt"] == "دستور دلخواه داشبورد"
    assert data["report_system_prompt"] == "دستور دلخواه گزارش"
    assert data["purchase_report_system_prompt"] == "دستور دلخواه گزارش خرید"
    assert data["assistant_system_prompt"] == "دستور دلخواه دستیار"
    assert "system_prompt" not in data
    assert data["api_key_set"] is True
    assert data["configured"] is True
    assert "api_key" not in data
    assert "sk-owner-secret" not in r.text

    # A GET exposes the same state, never the secret.
    fetched = client.get(SETTINGS_URL)
    assert fetched.json()["api_key_set"] is True
    assert "sk-owner-secret" not in fetched.text

    # An empty key keeps the stored one.
    kept = client.put(SETTINGS_URL, json={"api_key": ""})
    assert kept.status_code == 200, kept.text
    assert kept.json()["api_key_set"] is True
    assert kept.json()["configured"] is True
    assert kept.json()["dashboard_system_prompt"] == "دستور دلخواه داشبورد"

    # An empty prompt clears the additional instructions.
    reset = client.put(SETTINGS_URL, json={"dashboard_system_prompt": "  "})
    assert reset.status_code == 200, reset.text
    assert reset.json()["dashboard_system_prompt"] == ""
    assert reset.json()["product_system_prompt"] == "دستور دلخواه کالا"
    assert reset.json()["assistant_system_prompt"] == "دستور دلخواه دستیار"

    reset_assistant = client.put(SETTINGS_URL, json={"assistant_system_prompt": ""})
    assert reset_assistant.status_code == 200, reset_assistant.text
    assert reset_assistant.json()["assistant_system_prompt"] == ""

    reset_purchase = client.put(SETTINGS_URL, json={"purchase_report_system_prompt": ""})
    assert reset_purchase.status_code == 200, reset_purchase.text
    assert reset_purchase.json()["purchase_report_system_prompt"] == ""
    assert reset_purchase.json()["report_system_prompt"] == "دستور دلخواه گزارش"


def test_ai_settings_ignore_stored_legacy_default_prompts(client: TestClient) -> None:
    from app.services.analysis_prompts import (
        LEGACY_DASHBOARD_SYSTEM_PROMPTS,
        LEGACY_PURCHASE_REPORT_SYSTEM_PROMPTS,
        LEGACY_REPORT_SYSTEM_PROMPTS,
    )

    legacy_report = LEGACY_REPORT_SYSTEM_PROMPTS[0]
    legacy_dashboard = LEGACY_DASHBOARD_SYSTEM_PROMPTS[0]
    assert "## روند زمانی" in legacy_report
    assert "## قیمت رقبا" in legacy_dashboard

    login_owner(client)
    saved = client.put(
        SETTINGS_URL,
        json={
            "dashboard_system_prompt": legacy_dashboard.replace("\n", "\r\n"),
            "report_system_prompt": legacy_report,
            "purchase_report_system_prompt": LEGACY_PURCHASE_REPORT_SYSTEM_PROMPTS[0],
        },
    )
    assert saved.status_code == 200, saved.text
    data = saved.json()
    # Stored copies of built-in prompts are ignored as additional instructions.
    assert data["dashboard_system_prompt"] == ""
    assert data["report_system_prompt"] == ""
    assert data["purchase_report_system_prompt"] == ""

    custom = client.put(SETTINGS_URL, json={"report_system_prompt": "دستور سفارشی فروش"})
    assert custom.status_code == 200, custom.text
    assert custom.json()["report_system_prompt"] == "دستور سفارشی فروش"


def test_ai_settings_empty_endpoint_fields_fall_back_to_defaults(client: TestClient) -> None:
    login_owner(client)
    client.put(
        SETTINGS_URL,
        json={
            "base_url": "https://ai.example/v1",
            "api_key": "sk-test",
            "model_id": "own-model",
        },
    )
    cleared = client.put(
        SETTINGS_URL,
        json={"base_url": "", "model_id": "", "api_key": ""},
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["base_url"] == DEFAULT_BASE_URL
    assert cleared.json()["model_id"] == DEFAULT_MODEL_ID
    # Changing the base URL clears the stored key instead of reusing it.
    assert cleared.json()["api_key_set"] is False


def test_ai_settings_change_base_url_clears_stored_key(client: TestClient) -> None:
    login_owner(client)
    client.put(
        SETTINGS_URL,
        json={
            "base_url": "https://ai.example/v1",
            "api_key": "sk-secret",
            "model_id": "test-model",
        },
    )
    changed = client.put(SETTINGS_URL, json={"base_url": "https://other.example/v1"})
    assert changed.status_code == 200, changed.text
    assert changed.json()["base_url"] == "https://other.example/v1"
    assert changed.json()["api_key_set"] is False
    assert changed.json()["configured"] is False

    # Supplying a new key together with a new URL keeps the new pair.
    rotated = client.put(
        SETTINGS_URL,
        json={"base_url": "https://third.example/v1", "api_key": "sk-new"},
    )
    assert rotated.status_code == 200, rotated.text
    assert rotated.json()["api_key_set"] is True
    assert rotated.json()["configured"] is True


def test_ai_settings_reject_invalid_values(client: TestClient) -> None:
    login_owner(client)
    assert client.put(SETTINGS_URL, json={"base_url": "not-a-url"}).status_code == 422
    assert client.put(SETTINGS_URL, json={"base_url": "ftp://ai.test/v1"}).status_code == 422
    assert client.put(SETTINGS_URL, json={"product_system_prompt": "x" * 20_001}).status_code == 422
    assert (
        client.put(SETTINGS_URL, json={"assistant_system_prompt": "x" * 20_001}).status_code == 422
    )
    assert (
        client.put(SETTINGS_URL, json={"purchase_report_system_prompt": "x" * 20_001}).status_code
        == 422
    )


def test_ai_base_url_validation_production_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core import ai_endpoint

    monkeypatch.setattr(ai_endpoint, "get_settings", lambda: SimpleNamespace(is_production=True))
    monkeypatch.setattr(ai_endpoint, "is_production_deployment", lambda: False)

    with pytest.raises(ValueError):
        ai_endpoint.validate_ai_base_url("http://ai.example/v1")

    monkeypatch.setattr(
        ai_endpoint.socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 443))],
    )
    with pytest.raises(ValueError):
        ai_endpoint.validate_ai_base_url("https://ai.example/v1")

    monkeypatch.setattr(
        ai_endpoint.socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ],
    )
    assert ai_endpoint.validate_ai_base_url("https://ai.example/v1") == "https://ai.example/v1"


def test_ai_request_refuses_stored_private_base_url(client: TestClient) -> None:
    login_owner(client)
    with Session(get_engine()) as session:
        from app.repositories import AIConfigRepository

        row = AIConfigRepository(session).ensure()
        row.base_url = "http://127.0.0.1/v1"
        row.api_key = "sk-test"
        row.model_id = "test-model"
        session.commit()

    response = client.post(TEST_URL, json={"prompt": "سلام"})
    assert response.status_code == 503
    assert "عمومی" in response.json()["error"]["message"]


def test_ai_settings_reject_private_and_credentialed_urls(client: TestClient) -> None:
    login_owner(client)
    for bad_url in (
        "http://127.0.0.1/v1",
        "http://localhost:8000/v1",
        "http://10.0.0.5/v1",
        "http://192.168.1.10/v1",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/v1",
        "http://[::ffff:127.0.0.1]/v1",
        "https://user:pass@ai.example/v1",
    ):
        response = client.put(SETTINGS_URL, json={"base_url": bad_url})
        assert response.status_code == 422, f"{bad_url} -> {response.status_code}"


# ── Connection test ─────────────────────────────────────────


def test_ai_test_requires_configuration(client: TestClient) -> None:
    login_owner(client)
    r = client.post(TEST_URL, json={"prompt": "سلام"})
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "service_unavailable"
    assert "تنظیم نشده" in r.json()["error"]["message"]


def test_ai_test_rejects_blank_prompt(client: TestClient) -> None:
    login_owner(client)
    assert client.post(TEST_URL, json={"prompt": "   "}).status_code == 422
    assert client.post(TEST_URL, json={}).status_code == 422


def test_ai_test_returns_model_reply(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    login_owner(client)
    client.put(
        SETTINGS_URL,
        json={
            "base_url": "https://ai.example/v1",
            "api_key": "sk-test",
            "model_id": "test-model",
        },
    )
    captured: dict[str, Any] = {}

    def fake_complete(
        self: OpenAICompatibleClient,
        messages: Any,
        *,
        system_prompt: str = "",
    ) -> AICompletion:
        captured["messages"] = messages
        captured["system_prompt"] = system_prompt
        return AICompletion(text="سلام، آماده‌ام.", model="test-model")

    monkeypatch.setattr(OpenAICompatibleClient, "complete", fake_complete)

    r = client.post(TEST_URL, json={"prompt": "سلام"})
    assert r.status_code == 200, r.text
    assert r.json()["reply"] == "سلام، آماده‌ام."
    assert r.json()["model"] == "test-model"
    assert r.json()["latency_ms"] >= 0
    assert captured["system_prompt"] == ""
    assert captured["messages"] == [{"role": "user", "content": "سلام"}]


def test_ai_test_maps_provider_failures_to_bad_gateway(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    login_owner(client)
    client.put(
        SETTINGS_URL,
        json={"base_url": "https://ai.example/v1", "api_key": "sk-test", "model_id": "m"},
    )

    def fake_complete(
        self: OpenAICompatibleClient,
        messages: Any,
        *,
        system_prompt: str = "",
    ) -> AICompletion:
        raise AIAuthError("rejected")

    monkeypatch.setattr(OpenAICompatibleClient, "complete", fake_complete)

    r = client.post(TEST_URL, json={"prompt": "سلام"})
    assert r.status_code == 502
    assert r.json()["error"]["code"] == "bad_gateway"
    assert "کلید API" in r.json()["error"]["message"]


# ── Streaming endpoint ──────────────────────────────────────


def test_ai_stream_requires_configuration(client: TestClient) -> None:
    login_owner(client)
    r = client.post(STREAM_URL, json={"prompt": "سلام"})
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "service_unavailable"
    assert "تنظیم نشده" in r.json()["error"]["message"]


def test_ai_stream_rejects_blank_prompt(client: TestClient) -> None:
    login_owner(client)
    assert client.post(STREAM_URL, json={"prompt": "   "}).status_code == 422


def test_ai_stream_emits_delta_and_done_events(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    login_owner(client)
    client.put(
        SETTINGS_URL,
        json={
            "base_url": "https://ai.example/v1",
            "api_key": "sk-test",
            "model_id": "test-model",
        },
    )
    captured: dict[str, Any] = {}

    def fake_stream(
        self: OpenAICompatibleClient,
        messages: Any,
        *,
        system_prompt: str = "",
    ) -> Any:
        captured["messages"] = messages
        captured["system_prompt"] = system_prompt
        yield "سلام"
        yield "، آماده‌ام."

    monkeypatch.setattr(OpenAICompatibleClient, "stream", fake_stream)

    r = client.post(STREAM_URL, json={"prompt": "سلام"})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/event-stream")
    assert "event: delta" in r.text
    assert 'data: {"text": "سلام"}' in r.text
    assert 'data: {"text": "، آماده‌ام."}' in r.text
    assert "event: done" in r.text
    assert '"model": "test-model"' in r.text
    assert '"latency_ms"' in r.text
    assert captured["system_prompt"] == ""
    assert captured["messages"] == [{"role": "user", "content": "سلام"}]


def test_ai_stream_reports_provider_failure_as_an_error_event(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    login_owner(client)
    client.put(
        SETTINGS_URL,
        json={"base_url": "https://ai.example/v1", "api_key": "sk-test", "model_id": "m"},
    )

    def failing_stream(
        self: OpenAICompatibleClient,
        messages: Any,
        *,
        system_prompt: str = "",
    ) -> Any:
        yield "نیمه"
        raise AIAuthError("rejected")

    monkeypatch.setattr(OpenAICompatibleClient, "stream", failing_stream)

    r = client.post(STREAM_URL, json={"prompt": "سلام"})
    assert r.status_code == 200, r.text
    assert 'data: {"text": "نیمه"}' in r.text
    assert "event: error" in r.text
    assert "کلید API" in r.text


# ── SSE keepalive ─────────────────────────────────────────────────────


def test_stream_events_emits_keepalives_while_the_model_is_silent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import time

    from app.api.routes.ai import _stream_events
    from app.services.ai import AIStream

    monkeypatch.setattr("app.api.routes.ai.SSE_HEARTBEAT_SECONDS", 0.01)

    def chunks() -> Any:
        time.sleep(0.05)
        yield "سلام"

    frames = list(_stream_events(AIStream(model="test-model", chunks=chunks())))
    assert ": ping\n\n" in frames
    assert frames[-1].startswith("event: done")


def test_stream_events_turns_an_unexpected_failure_into_a_terminal_error() -> None:
    from app.api.routes.ai import _stream_events
    from app.services.ai import AIStream

    def chunks() -> Any:
        yield "یک"
        raise RuntimeError("provider pipe broke")

    frames = list(_stream_events(AIStream(model="test-model", chunks=chunks())))
    assert any(frame.startswith("event: error") for frame in frames)
    assert not any(frame.startswith("event: done") for frame in frames)


def test_stream_events_closes_upstream_when_the_consumer_disconnects() -> None:
    import threading

    from app.api.routes.ai import _stream_events
    from app.services.ai import AIStream

    closed = threading.Event()

    def chunks() -> Any:
        try:
            yield "یک"
            while True:
                time.sleep(0.01)
                yield "ب"
        finally:
            closed.set()

    stream = AIStream(model="test-model", chunks=chunks())
    events = _stream_events(stream)
    assert next(events) == ": connected\n\n"
    # Closing the SSE generator simulates a client disconnect.
    events.close()
    assert stream.cancel.is_set()
    assert closed.wait(2.0)


# ── Empty-stream retry ──────────────────────────────────────


def _configure_ai(client: TestClient) -> None:
    login_owner(client)
    saved = client.put(
        SETTINGS_URL,
        json={
            "base_url": "https://ai.test/v1",
            "api_key": "sk-test",
            "model_id": "test-model",
        },
    )
    assert saved.status_code == 200, saved.text


def test_ai_stream_retries_an_empty_provider_stream(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import ai as ai_service

    _configure_ai(client)
    monkeypatch.setattr(ai_service, "AI_STREAM_RETRY_DELAY_SECONDS", 0.0)
    attempts: list[int] = []

    def fake_stream(_self: object, _messages: object, *, system_prompt: str = "") -> Any:
        attempts.append(1)
        if len(attempts) < 3:
            raise AIResponseError("AI provider returned an empty stream")
        yield "پاسخ سالم"

    monkeypatch.setattr(OpenAICompatibleClient, "stream", fake_stream)

    with Session(get_engine()) as session:
        stream = AIService(session).stream([{"role": "user", "content": "سلام"}])
        assert list(stream.chunks) == ["پاسخ سالم"]
    assert len(attempts) == 3


def test_ai_stream_does_not_retry_after_partial_content(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import ai as ai_service

    _configure_ai(client)
    monkeypatch.setattr(ai_service, "AI_STREAM_RETRY_DELAY_SECONDS", 0.0)
    attempts: list[int] = []

    def fake_stream(_self: object, _messages: object, *, system_prompt: str = "") -> Any:
        attempts.append(1)
        yield "بخش اول"
        raise AIResponseError("AI provider returned an empty stream")

    monkeypatch.setattr(OpenAICompatibleClient, "stream", fake_stream)

    with Session(get_engine()) as session:
        with pytest.raises(AIProviderError):
            list(AIService(session).stream([{"role": "user", "content": "سلام"}]).chunks)
    # A partial answer must not be duplicated by a retry.
    assert len(attempts) == 1


def test_analysis_route_uses_saved_system_prompt(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services.ai import AIStream

    login_owner(client)
    saved = client.put(
        SETTINGS_URL,
        json={
            "base_url": "https://ai.test/v1",
            "api_key": "sk-test",
            "model_id": "test-model",
            "dashboard_system_prompt": "دستور سیاستی داشبورد",
        },
    )
    assert saved.status_code == 200, saved.text
    captured: dict[str, str] = {}

    def fake_stream(
        _self: object, messages: list[dict[str, str]], *, system_prompt: str = ""
    ) -> AIStream:
        captured["system_prompt"] = system_prompt
        return AIStream(model="test-model", chunks=iter(["پاسخ"]))

    monkeypatch.setattr("app.services.ai.AIService.stream", fake_stream)

    response = client.post("/api/v1/ai/dashboard/analysis")
    assert response.status_code == 200, response.text
    system_prompt = captured["system_prompt"]
    assert "داشبورد مدیریتی" in system_prompt
    assert "## خلاصه مدیریتی" in system_prompt
    assert system_prompt.endswith("دستور سیاستی داشبورد")
