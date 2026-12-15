"""Report endpoints — live parsing, filters, demo data, exports, and AI context."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import ParsinaSettings
from app.core.database import get_engine
from app.integrations.report_demo import demo_report_invoices
from app.models import Product, SaleType
from app.schemas import ReportInvoiceOut, ReportLineOut
from app.services.cardex import TEHRAN_OFFSET, _jalali
from app.services.reports import ReportAnalysisService, ReportService, aggregate_breakdown
from tests.helpers import login, login_as, login_owner

REPORT_SETTINGS = ParsinaSettings(
    parsina_base_url="http://parsina.test/Api/V1",
    parsina_username="u",
    parsina_password="p",
    parsina_org_id=1,
    parsina_year=1404,
    parsina_timeout_seconds=2,
)


def _envelope(data: Any) -> dict[str, Any]:
    return {"isSuccess": True, "statusCode": "Success", "message": None, "data": data}


@pytest.fixture()
def session(client: TestClient) -> Iterator[Session]:
    with Session(get_engine()) as s:
        yield s


class ReportParsina:
    """Two sale invoices today; the first has two product lines."""

    def __init__(self, today: str, *, vat_rial: int = 0) -> None:
        self.today = today
        self.vat_rial = vat_rial

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/Account"):
            return httpx.Response(200, json={"access_token": "token", "expires_in": 7200})
        if request.url.path.endswith("/SaleFactor"):
            return httpx.Response(
                200,
                json=_envelope(
                    [
                        {
                            "id": 1,
                            "Number": 11,
                            "Date": self.today,
                            "BuyerName": "مشتری الف",
                            "SaleTypeId": 1,
                            "SaleTerms": "نقدی",
                            "NetTotal": 200_000 + self.vat_rial,
                            "IsCancel": False,
                        },
                        {
                            "id": 2,
                            "Number": 12,
                            "Date": self.today,
                            "BuyerName": "مشتری ب",
                            "SaleTypeId": 2,
                            "SaleTerms": "۶ ماهه",
                            "NetTotal": 100_000,
                            "IsCancel": False,
                        },
                        {
                            "id": 3,
                            "Number": 13,
                            "Date": self.today,
                            "BuyerName": "باطل",
                            "SaleTypeId": 1,
                            "NetTotal": 999_999,
                            "IsCancel": True,
                        },
                    ]
                ),
            )
        if request.url.path.endswith("/SaleFactor/1"):
            return httpx.Response(
                200,
                json=_envelope(
                    {
                        "id": 1,
                        "Details": [
                            {
                                "goodid": 42,
                                "goodcode": "X-1",
                                "goodname": "فرش",
                                "TotalCount": 2,
                                "NetPrice": 120_000,
                            },
                            {
                                "goodid": 99,
                                "goodcode": "Y-1",
                                "goodname": "یخچال",
                                "TotalCount": 1,
                                "NetPrice": 80_000,
                            },
                        ],
                    }
                ),
            )
        if request.url.path.endswith("/SaleFactor/2"):
            return httpx.Response(
                200,
                json=_envelope(
                    {
                        "id": 2,
                        "Details": [
                            {
                                "goodid": 42,
                                "goodcode": "X-1",
                                "goodname": "فرش",
                                "TotalCount": 1,
                                "NetPrice": 100_000,
                            }
                        ],
                    }
                ),
            )
        return httpx.Response(404, json={"isSuccess": False, "message": "not found"})


def _seed_sale_types(session: Session) -> None:
    now = datetime.now(UTC)
    session.add_all(
        [
            SaleType(id=1, code=1, title="نقدی", synced_at=now),
            SaleType(id=2, code=2, title="۶ ماهه", synced_at=now),
        ]
    )
    session.commit()


def _seed_products(session: Session) -> None:
    session.add_all(
        [
            Product(
                name="فرش",
                sku="X-1",
                price=Decimal(100),
                stock=Decimal(1),
                external_id=42,
                main_group_name="فرش دستباف",
            ),
            Product(
                name="یخچال",
                sku="Y-1",
                price=Decimal(200),
                stock=Decimal(1),
                external_id=99,
                main_group_name="لوازم خانگی سامسونگ",
            ),
        ]
    )
    session.commit()


def test_reports_require_auth(client: TestClient) -> None:
    assert client.get("/api/v1/reports/sale").status_code == 401
    assert client.get("/api/v1/reports/purchase").status_code == 401
    assert client.get("/api/v1/exports/reports/sale.csv").status_code == 401


def test_report_requires_custom_range(client: TestClient) -> None:
    login(client)
    response = client.get("/api/v1/reports/sale", params={"period": "custom"})
    assert response.status_code == 422


def test_report_live_invoices_products_and_filters(client: TestClient, session: Session) -> None:
    _seed_sale_types(session)
    _seed_products(session)
    today = (datetime.now(UTC) + TEHRAN_OFFSET).date()
    service = ReportService(
        session,
        settings=REPORT_SETTINGS,
        transport=httpx.MockTransport(ReportParsina(_jalali(today))),
    )

    report = service.get(kind="sale", period="today", view="invoice")

    assert report.configured is True
    assert report.partial is False
    # 20,000 + 10,000 Toman; the cancelled 99,999 invoice is ignored.
    assert (report.totals.amount, report.totals.quantity) == (30_000, 4)
    assert (report.totals.invoice_count, report.totals.product_count) == (2, 2)
    assert [(item.id, item.title) for item in report.sale_types] == [
        (1, "نقدی"),
        (2, "۶ ماهه"),
    ]
    first = report.invoices[0]
    assert (first.number, first.counterparty, first.sale_type_title) == (11, "مشتری الف", "نقدی")
    assert [(line.name, line.quantity, line.amount) for line in first.lines] == [
        ("فرش", 2, 12_000),
        ("یخچال", 1, 8_000),
    ]
    # The invoice view deliberately leaves the product table empty.
    assert report.products == []
    assert [(row.category, row.model, row.amount) for row in report.breakdown] == [
        ("فرش", "نقدی", 12_000),
        ("فرش", "۶ ماهه", 10_000),
        ("لوازم خانگی", "نقدی", 8_000),
    ]

    products = service.get(kind="sale", period="today", view="product")
    assert [(p.sku, p.quantity, p.amount, p.invoice_count) for p in products.products] == [
        ("X-1", 3, 22_000, 2),
        ("Y-1", 1, 8_000, 1),
    ]
    assert [p.share_percent for p in products.products] == [73.3, 26.7]
    assert products.invoices == []

    only_six_month = service.get(kind="sale", period="today", sale_type_id=2, view="invoice")
    assert only_six_month.totals.amount == 10_000
    assert [invoice.number for invoice in only_six_month.invoices] == [12]

    searched = service.get(kind="sale", period="today", q="یخچال", view="invoice")
    assert [invoice.number for invoice in searched.invoices] == [11]

    carpets = service.get(kind="sale", period="today", top_group="فرش", view="invoice")
    assert [invoice.number for invoice in carpets.invoices] == [11, 12]
    assert carpets.invoices[0].amount == 12_000
    assert [(line.name, line.quantity, line.amount) for line in carpets.invoices[0].lines] == [
        ("فرش", 2, 12_000)
    ]
    assert (carpets.totals.amount, carpets.totals.quantity) == (22_000, 3)
    assert (carpets.totals.invoice_count, carpets.totals.product_count) == (2, 1)
    assert [(row.category, row.model, row.amount) for row in carpets.breakdown] == [
        ("فرش", "نقدی", 12_000),
        ("فرش", "۶ ماهه", 10_000),
    ]

    carpet_products = service.get(kind="sale", period="today", top_group="فرش", view="product")
    assert [(p.sku, p.quantity, p.amount, p.invoice_count) for p in carpet_products.products] == [
        ("X-1", 3, 22_000, 2)
    ]

    furniture = service.get(kind="sale", period="today", top_group="مبلمان", view="invoice")
    assert furniture.invoices == []
    assert furniture.totals.amount == 0


def test_report_applies_invoice_level_vat_to_lines_and_products(
    client: TestClient, session: Session
) -> None:
    """Footer VAT (`NetTotal` above the line sum) reaches every line proportionally."""
    _seed_sale_types(session)
    _seed_products(session)
    today = (datetime.now(UTC) + TEHRAN_OFFSET).date()
    service = ReportService(
        session,
        settings=REPORT_SETTINGS,
        transport=httpx.MockTransport(ReportParsina(_jalali(today), vat_rial=20_000)),
    )

    report = service.get(kind="sale", period="today", view="invoice")
    first = report.invoices[0]
    assert first.amount == 22_000
    assert [(line.name, line.amount) for line in first.lines] == [
        ("فرش", 13_200),
        ("یخچال", 8_800),
    ]
    assert sum(line.amount for line in first.lines) == first.amount
    assert report.totals.amount == 32_000

    products = service.get(kind="sale", period="today", view="product")
    assert [(p.sku, p.amount) for p in products.products] == [
        ("X-1", 23_200),
        ("Y-1", 8_800),
    ]
    assert sum(row.amount for row in report.breakdown) == 32_000


def test_report_demo_invoices_carry_product_vat() -> None:
    product = Product(
        name="کالای دارای ارزش افزوده",
        sku="VAT-1",
        price=Decimal(110),
        stock=Decimal(1),
        extra=Decimal(10),
        external_id=7,
    )
    invoices = demo_report_invoices(
        kind="sale",
        from_date=date(2026, 11, 26),
        to_date=date(2026, 11, 26),
        products=[product],
        sale_types=[],
    )
    assert invoices
    for invoice in invoices:
        line = invoice["Details"][0]
        assert line["AdditionPercent"] == 10.0
        assert line["AdditionPrice"] == round(line["TotalPrice"] * 0.1)
        assert line["NetPrice"] == line["TotalPrice"] + line["AdditionPrice"]
        assert invoice["NetTotal"] == line["NetPrice"]
        assert invoice["TotalLinearAdditions"] == line["AdditionPrice"]


def test_report_breakdown_buckets_unknown_category_and_model() -> None:
    invoice = ReportInvoiceOut(
        id=1,
        quantity=1,
        amount=500,
        lines=[ReportLineOut(name="ناشناس", quantity=1, amount=500)],
    )
    rows = aggregate_breakdown([invoice], external_categories={}, sku_categories={})
    assert [(row.category, row.model, row.amount) for row in rows] == [("سایر", "نامشخص", 500)]


def test_report_unconfigured_is_a_valid_empty_page(client: TestClient, session: Session) -> None:
    report = ReportService(session).get(kind="purchase", period="7_days")
    assert report.configured is False
    assert report.totals.amount == 0
    assert report.invoices == []


def test_report_demo_data_and_csv_export(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_sale_types(session)
    _seed_products(session)
    monkeypatch.setattr(
        "app.services.reports.get_settings",
        lambda: SimpleNamespace(app_env="development", resolved_fixture_dir=None),
    )
    login(client)

    body = client.get("/api/v1/reports/sale", params={"period": "7_days"}).json()
    assert body["configured"] is True
    assert body["partial"] is False
    assert body["totals"]["invoice_count"] > 0
    assert body["totals"]["amount"] > 0
    assert all(invoice["lines"] for invoice in body["invoices"])
    assert {invoice["sale_type_title"] for invoice in body["invoices"]} <= {"نقدی", "۶ ماهه"}

    product_view = client.get(
        "/api/v1/reports/sale",
        params={"period": "7_days", "view": "product"},
    ).json()
    assert product_view["invoices"] == []
    # Invoice totals are authoritative; the product sum can differ by the
    # half-up rounding of each rial line.
    total = sum(product["amount"] for product in product_view["products"])
    assert abs(total - body["totals"]["amount"]) <= 10

    breakdown = body["breakdown"]
    assert breakdown
    assert sum(row["amount"] for row in breakdown) == total
    assert {row["category"] for row in breakdown} <= {"فرش", "لوازم خانگی"}
    assert {row["model"] for row in breakdown} <= {"نقدی", "۶ ماهه"}

    csv = client.get(
        "/api/v1/exports/reports/sale.csv",
        params={"period": "7_days", "view": "product"},
    )
    assert csv.status_code == 200
    assert csv.text.startswith("﻿")
    assert "کالا" in csv.text
    assert "سهم مبلغ" in csv.text


def test_report_analysis_context_uses_filtered_data(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services.ai import AIStream

    _seed_sale_types(session)
    _seed_products(session)
    monkeypatch.setattr(
        "app.services.reports.get_settings",
        lambda: SimpleNamespace(app_env="development", resolved_fixture_dir=None),
    )
    context = ReportAnalysisService(session).build(kind="sale", period="7_days")
    assert context["report"]["kind"] == "sale"
    assert context["report"]["period"]["label"] == "۷ روز گذشته"
    assert context["totals"]["amount"] > 0
    assert context["top_products"]
    assert context["data_quality"]["currency"] == "Toman"

    login_owner(client)
    saved = client.put(
        "/api/v1/ai/settings",
        json={
            "base_url": "https://ai.example/v1",
            "api_key": "sk-test",
            "model_id": "test-model",
        },
    )
    assert saved.status_code == 200, saved.text
    captured: dict[str, str] = {}

    def fake_stream(_self: object, messages: list[dict[str, str]]) -> AIStream:
        captured["content"] = messages[0]["content"]
        return AIStream(model="test-model", chunks=iter(["تحلیل ", "گزارش"]))

    monkeypatch.setattr("app.services.ai.AIService.stream", fake_stream)

    response = client.post(
        "/api/v1/ai/reports/sale/analysis",
        json={"period": "7_days", "view": "invoice"},
    )
    assert response.status_code == 200, response.text
    assert "event: delta" in response.text
    assert '"top_products"' in captured["content"]
    assert '"report"' in captured["content"]


def test_report_analysis_requires_a_management_account(client: TestClient) -> None:
    url = "/api/v1/ai/reports/sale/analysis"
    assert client.post(url, json={}).status_code == 401

    login(client)
    created = client.post(
        "/api/v1/users",
        json={"username": "report-viewer", "password": "viewer-pass-123", "role": "viewer"},
    )
    assert created.status_code == 201, created.text
    login_as(client, "report-viewer", "viewer-pass-123")
    assert client.post(url, json={}).status_code == 403

    # Admin passes the role guard; 503 proves AI is simply unconfigured.
    login(client)
    assert client.post(url, json={}).status_code == 503
