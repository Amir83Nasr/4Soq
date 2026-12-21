"""Persisted per-user assistant conversations — CRUD, ownership, and resume."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_engine
from app.integrations.openai_compatible import OpenAICompatibleClient
from app.models import AssistantConversation, AssistantMessage
from app.services.ai import AIProviderError
from tests.helpers import login, login_as, login_owner

CONVERSATIONS_URL = "/api/v1/ai/assistant/conversations"
CHAT_URL = "/api/v1/ai/chat"
SETTINGS_URL = "/api/v1/ai/settings"


def _configure_ai(client: TestClient, *, model_id: str = "test-model") -> None:
    login_owner(client)
    saved = client.put(
        SETTINGS_URL,
        json={
            "base_url": "https://ai.test/v1",
            "api_key": "sk-secret-key",
            "model_id": model_id,
        },
    )
    assert saved.status_code == 200, saved.text


def _create_user(client: TestClient, username: str, password: str, role: str) -> int:
    login_owner(client)
    created = client.post(
        "/api/v1/users",
        json={"username": username, "password": password, "role": role},
    )
    assert created.status_code == 201, created.text
    return int(created.json()["id"])


def _payload(**overrides: object) -> dict[str, object]:
    return {
        "messages": [
            {"role": "user", "content": "پرفروش‌ترین کالاهای این هفته کدام‌ها هستند؟"},
            {
                "role": "assistant",
                "content": "بر اساس داده‌ها، یخچال سامسونگ بیشترین فروش را داشته است.",
                "status": "done",
                "model_id": "test-model",
            },
        ],
        **overrides,
    }


def _sse_events(body: str) -> list[tuple[str, str]]:
    events: list[tuple[str, str]] = []
    event = ""
    for line in body.splitlines():
        if line.startswith("event: "):
            event = line[7:]
        elif line.startswith("data: "):
            events.append((event, line[6:]))
    return events


def test_conversations_crud_search_and_auto_title(client: TestClient) -> None:
    assert client.get(CONVERSATIONS_URL).status_code == 401
    assert client.post(CONVERSATIONS_URL, json=_payload()).status_code == 401

    login(client)
    created = client.post(CONVERSATIONS_URL, json=_payload())
    assert created.status_code == 201, created.text
    first = created.json()
    assert first["id"] > 0
    assert first["title"] == "پرفروش‌ترین کالاهای این هفته کدام‌ها هستند؟"
    assert first["model_id"] == "test-model"
    assert first["message_count"] == 2
    assert len(first["messages"]) == 2
    assert first["messages"][0]["role"] == "user"
    assert first["messages"][0]["model_id"] is None
    assert first["messages"][1]["role"] == "assistant"
    assert first["messages"][1]["model_id"] == "test-model"

    long_prompt = "بررسی وضعیت " + ("فروش و موجودی " * 15)
    second_res = client.post(
        CONVERSATIONS_URL,
        json=_payload(
            title="  گزارش هفتگی دوو  ",
            messages=[{"role": "user", "content": long_prompt}],
        ),
    )
    assert second_res.status_code == 201, second_res.text
    second = second_res.json()
    assert second["title"] == "گزارش هفتگی دوو"
    assert second["message_count"] == 1
    assert second["model_id"] is None

    # List returns metadata only, newest updated_at first.
    listed = client.get(CONVERSATIONS_URL)
    assert listed.status_code == 200, listed.text
    items = listed.json()
    assert [item["id"] for item in items] == [second["id"], first["id"]]
    assert all("messages" not in item for item in items)

    # Search filters by title substring and escapes LIKE wildcards.
    filtered = client.get(CONVERSATIONS_URL, params={"q": "دوو"})
    assert filtered.status_code == 200
    assert [item["id"] for item in filtered.json()] == [second["id"]]
    assert client.get(CONVERSATIONS_URL, params={"q": "%"}).json() == []

    # Rename bumps title and updated_at ordering.
    renamed = client.patch(f"{CONVERSATIONS_URL}/{first['id']}", json={"title": "  نام جدید  "})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["title"] == "نام جدید"
    assert [item["id"] for item in client.get(CONVERSATIONS_URL).json()] == [
        first["id"],
        second["id"],
    ]

    # Auto-title truncation when omitted on long prompt.
    auto = client.post(
        CONVERSATIONS_URL,
        json=_payload(messages=[{"role": "user", "content": long_prompt}]),
    )
    assert auto.status_code == 201
    assert auto.json()["title"].endswith("…")
    assert len(auto.json()["title"]) <= 80

    # Detail returns full ordered messages.
    detail = client.get(f"{CONVERSATIONS_URL}/{first['id']}")
    assert detail.status_code == 200
    assert [m["role"] for m in detail.json()["messages"]] == ["user", "assistant"]

    # Delete is idempotent.
    assert client.delete(f"{CONVERSATIONS_URL}/{first['id']}").status_code == 204
    assert client.get(f"{CONVERSATIONS_URL}/{first['id']}").status_code == 404
    assert client.delete(f"{CONVERSATIONS_URL}/{first['id']}").status_code == 204


def test_conversations_validation(client: TestClient) -> None:
    login(client)
    assert client.post(CONVERSATIONS_URL, json=_payload(title="   ")).status_code == 422
    assert client.post(CONVERSATIONS_URL, json={"messages": []}).status_code == 422
    assert (
        client.post(
            CONVERSATIONS_URL,
            json={"messages": [{"role": "user", "content": "   "}]},
        ).status_code
        == 422
    )
    assert (
        client.post(
            CONVERSATIONS_URL,
            json={**_payload(), "extra_field": True},
        ).status_code
        == 422
    )
    created = client.post(CONVERSATIONS_URL, json=_payload()).json()
    assert (
        client.patch(f"{CONVERSATIONS_URL}/{created['id']}", json={"title": "  "}).status_code
        == 422
    )
    assert (
        client.patch(
            f"{CONVERSATIONS_URL}/{created['id']}", json={"title": "ok", "extra": 1}
        ).status_code
        == 422
    )
    assert client.patch(f"{CONVERSATIONS_URL}/999999", json={"title": "ok"}).status_code == 404


def test_conversations_are_strictly_per_user_and_reject_viewers(client: TestClient) -> None:
    _create_user(client, "admin-a", "admin-pass-123", "admin")
    _create_user(client, "admin-b", "admin-pass-123", "admin")
    _create_user(client, "viewer-x", "viewer-pass-123", "viewer")

    login_as(client, "admin-a", "admin-pass-123")
    saved_a = client.post(CONVERSATIONS_URL, json=_payload(title="چت الف")).json()

    login_as(client, "admin-b", "admin-pass-123")
    # Admin B cannot list, read, rename, continue, or delete Admin A's thread.
    assert client.get(CONVERSATIONS_URL).json() == []
    assert client.get(f"{CONVERSATIONS_URL}/{saved_a['id']}").status_code == 404
    assert (
        client.patch(f"{CONVERSATIONS_URL}/{saved_a['id']}", json={"title": "سرقت"}).status_code
        == 404
    )
    # Delete stays idempotent 204 but must not touch Admin A's row.
    assert client.delete(f"{CONVERSATIONS_URL}/{saved_a['id']}").status_code == 204

    login_as(client, "admin-a", "admin-pass-123")
    assert client.get(f"{CONVERSATIONS_URL}/{saved_a['id']}").status_code == 200
    assert client.get(f"{CONVERSATIONS_URL}/{saved_a['id']}").json()["title"] == "چت الف"

    # Viewer gets 403 on all endpoints.
    login_as(client, "viewer-x", "viewer-pass-123")
    assert client.get(CONVERSATIONS_URL).status_code == 403
    assert client.get(f"{CONVERSATIONS_URL}/{saved_a['id']}").status_code == 403
    assert client.post(CONVERSATIONS_URL, json=_payload()).status_code == 403
    assert (
        client.patch(f"{CONVERSATIONS_URL}/{saved_a['id']}", json={"title": "x"}).status_code == 403
    )
    assert client.delete(f"{CONVERSATIONS_URL}/{saved_a['id']}").status_code == 403


def test_chat_resume_appends_turns_deduplicates_retry_and_skips_errors(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _create_user(client, "chat-owner-a", "admin-pass-123", "admin")
    _create_user(client, "chat-owner-b", "admin-pass-123", "admin")

    # Unconfigured AI returns 503 without mutating the saved conversation.
    login_as(client, "chat-owner-a", "admin-pass-123")
    saved = client.post(CONVERSATIONS_URL, json=_payload(title="ادامه گفتگو")).json()
    conv_id = int(saved["id"])

    unconfigured = client.post(
        CHAT_URL,
        json={
            "conversation_id": conv_id,
            "messages": [{"role": "user", "content": "سؤال بعدی"}],
        },
    )
    assert unconfigured.status_code == 503
    assert client.get(f"{CONVERSATIONS_URL}/{conv_id}").json()["message_count"] == 2

    _configure_ai(client, model_id="resume-model")

    # Foreign conversation id returns 404.
    login_as(client, "chat-owner-b", "admin-pass-123")
    foreign = client.post(
        CHAT_URL,
        json={
            "conversation_id": conv_id,
            "messages": [{"role": "user", "content": "تلاش غیرمجاز"}],
        },
    )
    assert foreign.status_code == 404

    login_as(client, "chat-owner-a", "admin-pass-123")

    # 1) Provider error keeps the user turn but does NOT save an error assistant message.
    def failing_stream(
        self: OpenAICompatibleClient,
        messages: Any,
        *,
        system_prompt: str = "",
    ) -> Iterator[str]:
        raise AIProviderError("خطای موقت")
        yield ""  # pragma: no cover

    monkeypatch.setattr(OpenAICompatibleClient, "stream", failing_stream)
    failed = client.post(
        CHAT_URL,
        json={
            "conversation_id": conv_id,
            "messages": [
                {"role": "user", "content": "پرفروش‌ترین کالاهای این هفته کدام‌ها هستند؟"},
                {"role": "assistant", "content": "پاسخ اول"},
                {"role": "user", "content": "موجودی همین کالا چقدر است؟"},
            ],
        },
    )
    assert failed.status_code == 200
    assert any(event == "error" for event, _ in _sse_events(failed.text))

    after_fail = client.get(f"{CONVERSATIONS_URL}/{conv_id}").json()
    assert after_fail["message_count"] == 3
    assert after_fail["messages"][-1]["role"] == "user"
    assert after_fail["messages"][-1]["content"] == "موجودی همین کالا چقدر است؟"

    # 2) Retrying the exact same user turn does NOT duplicate the user message.
    def ok_stream(
        self: OpenAICompatibleClient,
        messages: Any,
        *,
        system_prompt: str = "",
    ) -> Iterator[str]:
        yield "موجودی فعلی "
        yield "۱۲ عدد است."

    monkeypatch.setattr(OpenAICompatibleClient, "stream", ok_stream)
    retried = client.post(
        CHAT_URL,
        json={
            "conversation_id": conv_id,
            "messages": [
                {"role": "user", "content": "پرفروش‌ترین کالاهای این هفته کدام‌ها هستند؟"},
                {"role": "assistant", "content": "پاسخ اول"},
                {"role": "user", "content": "موجودی همین کالا چقدر است؟"},
            ],
        },
    )
    assert retried.status_code == 200
    assert any(event == "done" for event, _ in _sse_events(retried.text))

    after_retry = client.get(f"{CONVERSATIONS_URL}/{conv_id}").json()
    assert after_retry["message_count"] == 4
    assert after_retry["model_id"] == "resume-model"
    assert [m["role"] for m in after_retry["messages"]] == [
        "user",
        "assistant",
        "user",
        "assistant",
    ]
    assert after_retry["messages"][-1]["content"] == "موجودی فعلی ۱۲ عدد است."
    assert after_retry["messages"][-1]["model_id"] == "resume-model"


def test_deleting_admin_cascades_conversations(client: TestClient) -> None:
    admin_id = _create_user(client, "temp-admin", "admin-pass-123", "admin")
    login_as(client, "temp-admin", "admin-pass-123")
    saved = client.post(CONVERSATIONS_URL, json=_payload(title="گفتگوی موقت")).json()
    conv_id = int(saved["id"])

    login_owner(client)
    deleted = client.delete(f"/api/v1/users/{admin_id}")
    assert deleted.status_code == 204

    with Session(get_engine()) as session:
        assert session.get(AssistantConversation, conv_id) is None
        assert (
            session.execute(
                select(AssistantMessage).where(AssistantMessage.conversation_id == conv_id)
            ).all()
            == []
        )
