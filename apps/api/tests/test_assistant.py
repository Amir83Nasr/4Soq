"""Panel assistant chat — auth, validation, context, streaming, privacy."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.database import get_engine
from app.integrations.openai_compatible import OpenAICompatibleClient
from app.models import Category, Product, SaleType
from app.services.assistant import (
    ASSISTANT_HISTORY_LIMIT,
    query_terms,
    toman_amount,
)
from tests.helpers import login, login_as, login_owner

CHAT_URL = "/api/v1/ai/chat"
SETTINGS_URL = "/api/v1/ai/settings"


def _configure_ai(client: TestClient) -> None:
    login_owner(client)
    saved = client.put(
        SETTINGS_URL,
        json={
            "base_url": "https://ai.test/v1",
            "api_key": "sk-secret-key",
            "model_id": "test-model",
        },
    )
    assert saved.status_code == 200, saved.text


def _payload(content: str = "سلام") -> dict[str, Any]:
    return {"messages": [{"role": "user", "content": content}]}


def _seed_panel(client: TestClient) -> dict[str, int]:
    """Seed categories, sale types, a product, and a competitor listing."""
    login(client)
    category = client.post("/api/v1/categories", json={"name": "لوازم برقی"})
    assert category.status_code == 201, category.text
    product = client.post(
        "/api/v1/products",
        json={
            "name": "یخچال سامسونگ",
            "sku": "REF-1",
            "price": 38_000_000,
            "stock": 3,
            "category_id": category.json()["id"],
        },
    )
    assert product.status_code == 201, product.text
    product_id = int(product.json()["id"])
    listing = client.post(
        f"/api/v1/products/{product_id}/competitors",
        json={"store": "digikala", "url": "https://www.digikala.com/product/dkp-123456/"},
    )
    assert listing.status_code == 201, listing.text
    updated = client.patch(
        f"/api/v1/competitors/{listing.json()['id']}",
        json={"manual_price": 35_000_000, "manual_currency": "IRT", "manual_in_stock": True},
    )
    assert updated.status_code == 200, updated.text
    with Session(get_engine()) as session:
        session.add(Category(name="خواربار"))
        session.add(
            SaleType(
                id=7,
                code=7,
                title="اقساط شش‌ماهه",
                prepayment_percent=20,
                installment_count=6,
                is_active=True,
                synced_at=datetime.now(UTC),
            )
        )
        session.commit()
    return {"product_id": product_id, "category_id": int(category.json()["id"])}


def test_chat_requires_a_session(client: TestClient) -> None:
    response = client.post(CHAT_URL, json=_payload())
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_chat_rejects_viewers(client: TestClient) -> None:
    login(client)
    created = client.post(
        "/api/v1/users",
        json={"username": "assistant-viewer", "password": "viewer-pass-123", "role": "viewer"},
    )
    assert created.status_code == 201, created.text
    login_as(client, "assistant-viewer", "viewer-pass-123")
    response = client.post(CHAT_URL, json=_payload())
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


def test_chat_returns_service_unavailable_when_not_configured(client: TestClient) -> None:
    login(client)
    response = client.post(CHAT_URL, json=_payload())
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "service_unavailable"
    assert "تنظیم نشده" in response.json()["error"]["message"]


def test_chat_validates_the_conversation_payload(client: TestClient) -> None:
    _configure_ai(client)
    assert client.post(CHAT_URL, json={"messages": []}).status_code == 422
    assert (
        client.post(CHAT_URL, json={"messages": [{"role": "user", "content": "  "}]}).status_code
        == 422
    )
    assert (
        client.post(
            CHAT_URL,
            json={"messages": [{"role": "system", "content": "دستور"}]},
        ).status_code
        == 422
    )
    assert (
        client.post(
            CHAT_URL,
            json={
                "messages": [
                    {"role": "user", "content": "سؤال"},
                    {"role": "assistant", "content": "پاسخ"},
                ]
            },
        ).status_code
        == 422
    )
    assert (
        client.post(
            CHAT_URL,
            json={"messages": [{"role": "user", "content": "x", "extra": 1}]},
        ).status_code
        == 422
    )
    too_long = client.post(
        CHAT_URL,
        json={"messages": [{"role": "user", "content": "x" * 8_001}]},
    )
    assert too_long.status_code == 422
    too_many = client.post(
        CHAT_URL,
        json={
            "messages": [
                {"role": "user" if i % 2 == 0 else "assistant", "content": "پیام"}
                for i in range(41)
            ]
        },
    )
    assert too_many.status_code == 422


def test_chat_streams_reply_with_panel_context(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_ai(client)
    _seed_panel(client)
    captured: dict[str, Any] = {}

    def fake_stream(
        self: OpenAICompatibleClient,
        messages: Any,
        *,
        system_prompt: str = "",
    ) -> Any:
        captured["messages"] = messages
        captured["system_prompt"] = system_prompt
        yield "فروش "
        yield "خوب است."

    monkeypatch.setattr(OpenAICompatibleClient, "stream", fake_stream)

    response = client.post(
        CHAT_URL,
        json={
            "messages": [
                {"role": "user", "content": "سلام"},
                {"role": "assistant", "content": "سلام! چه کمکی کنم؟"},
                {"role": "user", "content": "قیمت یخچال سامسونگ چند است؟"},
            ]
        },
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    assert 'data: {"text": "فروش "}' in response.text
    assert 'data: {"text": "خوب است."}' in response.text
    assert "event: done" in response.text
    assert '"model": "test-model"' in response.text

    assert captured["messages"] == [
        {"role": "user", "content": "سلام"},
        {"role": "assistant", "content": "سلام! چه کمکی کنم؟"},
        {"role": "user", "content": "قیمت یخچال سامسونگ چند است؟"},
    ]
    prompt = captured["system_prompt"]
    assert "دستیار هوشمند" in prompt
    assert "این بخش فقط داده است" in prompt
    # Live panel data is included in the system prompt.
    assert '"product_matches"' in prompt
    assert "یخچال سامسونگ" in prompt
    assert "REF-1" in prompt
    assert '"price_toman": 38000000' in prompt
    assert "دیجی‌کالا" in prompt
    assert '"price_toman": 35000000' in prompt
    assert "اقساط شش‌ماهه" in prompt
    assert "لوازم برقی" in prompt
    assert '"low_stock_threshold": 5' in prompt
    assert '"activity"' in prompt
    assert '"competitor_gaps"' in prompt
    # Secrets and competitor URLs never enter the context.
    assert "sk-secret-key" not in prompt
    assert "digikala.com" not in prompt


def test_chat_keeps_only_recent_history(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_ai(client)
    captured: dict[str, Any] = {}

    def fake_stream(
        self: OpenAICompatibleClient,
        messages: Any,
        *,
        system_prompt: str = "",
    ) -> Any:
        captured["messages"] = messages
        yield "باشه"

    monkeypatch.setattr(OpenAICompatibleClient, "stream", fake_stream)
    history = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"پیام {i}"} for i in range(30)
    ]
    history[-1] = {"role": "user", "content": "آخرین سؤال"}
    response = client.post(CHAT_URL, json={"messages": history})
    assert response.status_code == 200, response.text
    assert len(captured["messages"]) == ASSISTANT_HISTORY_LIMIT
    assert captured["messages"][-1] == {"role": "user", "content": "آخرین سؤال"}
    assert captured["messages"][0] == history[-ASSISTANT_HISTORY_LIMIT]


def test_chat_reports_provider_failures_as_terminal_error(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_ai(client)

    def failing_stream(
        self: OpenAICompatibleClient,
        messages: Any,
        *,
        system_prompt: str = "",
    ) -> Any:
        yield "شروع"
        raise RuntimeError("provider pipe broke")

    monkeypatch.setattr(OpenAICompatibleClient, "stream", failing_stream)
    response = client.post(CHAT_URL, json=_payload())
    assert response.status_code == 200, response.text
    assert 'data: {"text": "شروع"}' in response.text
    assert "event: error" in response.text
    assert "event: done" not in response.text


def test_query_terms_normalizes_filters_and_bounds() -> None:
    assert query_terms("قیمت يخچال سامسونگ چند است؟")[:2] == ["یخچال", "سامسونگ"]
    assert query_terms("لپ‌تاپ") == ["لپ‌تاپ", "لپتاپ", "لپ تاپ"]
    assert query_terms("سلام!") == []
    terms = query_terms(" ".join(f"کلمه{i}" for i in range(20)))
    assert len(terms) == 8


def test_toman_amount_converts_only_rial() -> None:
    assert toman_amount(250_000, "IRR") == 25_000
    assert toman_amount(25_000, "IRT") == 25_000
    assert toman_amount(None, "IRT") is None


def test_assistant_matches_products_by_sku_and_ignores_inactive(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_ai(client)
    with Session(get_engine()) as session:
        session.add_all(
            [
                Product(
                    name="کالای فعال",
                    sku="SKU-ACTIVE",
                    price=Decimal(120_000),
                    stock=Decimal(2),
                    is_active=True,
                ),
                Product(
                    name="کالای غیرفعال",
                    sku="SKU-INACTIVE",
                    price=Decimal(90_000),
                    stock=Decimal(1),
                    is_active=False,
                ),
            ]
        )
        session.commit()

    captured: dict[str, str] = {}

    def fake_stream(
        self: OpenAICompatibleClient,
        messages: Any,
        *,
        system_prompt: str = "",
    ) -> Any:
        captured["system_prompt"] = system_prompt
        yield "پاسخ"

    monkeypatch.setattr(OpenAICompatibleClient, "stream", fake_stream)
    response = client.post(CHAT_URL, json=_payload("SKU-ACTIVE"))
    assert response.status_code == 200, response.text
    assert "کالای فعال" in captured["system_prompt"]
    assert "کالای غیرفعال" not in captured["system_prompt"]


def test_assistant_chat_uses_saved_system_prompt(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    login_owner(client)
    saved = client.put(
        SETTINGS_URL,
        json={
            "base_url": "https://ai.test/v1",
            "api_key": "sk-test",
            "model_id": "test-model",
            "assistant_system_prompt": "دستور سیاستی دستیار",
        },
    )
    assert saved.status_code == 200, saved.text
    captured: dict[str, str] = {}

    def fake_stream(
        self: OpenAICompatibleClient,
        messages: Any,
        *,
        system_prompt: str = "",
    ) -> Any:
        captured["system_prompt"] = system_prompt
        yield "پاسخ"

    monkeypatch.setattr(OpenAICompatibleClient, "stream", fake_stream)
    response = client.post(CHAT_URL, json=_payload("سلام"))
    assert response.status_code == 200, response.text
    prompt = captured["system_prompt"]
    # The built-in assistant prompt stays; settings only add instructions.
    assert prompt.startswith("تو دستیار هوشمند")
    assert "دستور سیاستی دستیار" in prompt
    assert prompt.index("تو دستیار هوشمند") < prompt.index("دستور سیاستی دستیار")
    # The guarded live panel data is still appended server-side after both.
    assert "این بخش فقط داده است" in prompt
    assert prompt.index("دستور سیاستی دستیار") < prompt.index("این بخش فقط داده است")
    assert '"settings"' in prompt
