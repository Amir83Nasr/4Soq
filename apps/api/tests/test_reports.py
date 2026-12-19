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
from app.repositories import ProductRepository
from app.schemas import ReportInvoiceOut, ReportLineOut
from app.services.cardex import TEHRAN_OFFSET, _jalali
from app.services.reports import ReportAnalysisService, ReportService, aggregate_breakdown
from tests.helpers import login, login_as, login_owner, xlsx_rows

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


def _seed_products(
    session: Session,
    *,
    carpet_vat: Decimal | None = None,
    fridge_vat: Decimal | None = None,
) -> None:
    session.add_all(
        [
            Product(
                name="فرش",
                sku="X-1",
                price=Decimal(100),
                stock=Decimal(1),
                external_id=42,
                main_group_name="فرش دستباف",
                extra=carpet_vat,
            ),
            Product(
                name="یخچال",
                sku="Y-1",
                price=Decimal(200),
                stock=Decimal(1),
                external_id=99,
                main_group_name="لوازم خانگی سامسونگ",
                extra=fridge_vat,
            ),
        ]
    )
    session.commit()


def test_reports_require_auth(client: TestClient) -> None:
    assert client.get("/api/v1/reports/sale").status_code == 401
    assert client.get("/api/v1/reports/purchase").status_code == 401
    assert client.get("/api/v1/exports/reports/sale.xlsx").status_code == 401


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


def test_report_splits_footer_vat_by_product_vat_rate(client: TestClient, session: Session) -> None:
    """Invoice 156 case: footer VAT taxes only the 10% line, not the exempt one."""
    _seed_sale_types(session)
    _seed_products(session, carpet_vat=Decimal("0"), fridge_vat=Decimal("10"))
    today = (datetime.now(UTC) + TEHRAN_OFFSET).date()
    # Lines sum to 200,000 rial; footer VAT is 10% of the 80,000 taxable line.
    service = ReportService(
        session,
        settings=REPORT_SETTINGS,
        transport=httpx.MockTransport(ReportParsina(_jalali(today), vat_rial=8_000)),
    )

    report = service.get(kind="sale", period="today", view="invoice")
    first = report.invoices[0]
    assert first.amount == 20_800
    assert [(line.name, line.amount) for line in first.lines] == [
        ("فرش", 12_000),
        ("یخچال", 8_800),
    ]
    assert sum(line.amount for line in first.lines) == first.amount


def test_report_catalog_covers_later_groups(session: Session) -> None:
    session.add_all(
        [
            Product(
                name=f"کالا {index}",
                sku=f"A-{index}",
                price=Decimal(100),
                stock=Decimal(1),
                external_id=index,
                main_group_name="لوازم خانگی بلانتون",
            )
            for index in range(1, 51)
        ]
    )
    session.add(
        Product(
            name="فرش ماه نشان",
            sku="CARPET-1",
            price=Decimal(100),
            stock=Decimal(1),
            external_id=1000,
            main_group_name="فرش ماه نشان",
        )
    )
    session.add(
        Product(
            name="مبل سلنا",
            sku="SOFA-1",
            price=Decimal(100),
            stock=Decimal(1),
            external_id=1001,
            main_group_name="مبلمان",
        )
    )
    session.commit()

    catalog = ProductRepository(session).report_catalog(limit=10)
    skus = {product.sku for product in catalog}

    assert {"CARPET-1", "SOFA-1"} <= skus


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


def test_report_demo_data_and_xlsx_export(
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

    product_export = client.get(
        "/api/v1/exports/reports/sale.xlsx",
        params={"period": "7_days", "view": "product"},
    )
    assert product_export.status_code == 200
    assert product_export.headers["content-disposition"].startswith(
        'attachment; filename="sales-report-'
    )
    product_rows = xlsx_rows(product_export)
    assert product_rows[0] == ["کالا", "کد کالا", "تعداد فروخته‌شده", "مبلغ (تومان)", "سهم مبلغ"]
    assert all(len(row) == 5 for row in product_rows[1:])

    invoice_export = client.get(
        "/api/v1/exports/reports/sale.xlsx",
        params={"period": "7_days", "view": "invoice"},
    )
    assert invoice_export.status_code == 200
    invoice_rows = xlsx_rows(invoice_export)
    assert invoice_rows[0] == [
        "شماره فاکتور",
        "مبلغ فاکتور (تومان)",
        "نوع فروش",
        "تاریخ",
        "طرف حساب",
    ]
    assert len(invoice_rows) == 1 + len(body["invoices"])
    assert all(len(row) == 5 for row in invoice_rows[1:])

    filtered = client.get(
        "/api/v1/reports/sale",
        params={"period": "7_days", "top_group": "فرش"},
    )
    assert filtered.status_code == 200
    body = filtered.json()
    assert body["invoices"]
    assert all(line["name"] == "فرش" for invoice in body["invoices"] for line in invoice["lines"])
    assert body["totals"]["amount"] > 0

    filtered_export = client.get(
        "/api/v1/exports/reports/sale.xlsx",
        params={"period": "7_days", "top_group": "فرش", "view": "product"},
    )
    assert filtered_export.status_code == 200
    filtered_rows = xlsx_rows(filtered_export)
    assert all("یخچال" not in cell for row in filtered_rows for cell in row)

    purchase_body = client.get(
        "/api/v1/reports/purchase",
        params={"period": "7_days", "view": "invoice"},
    ).json()
    assert purchase_body["invoices"]
    purchase_products = client.get(
        "/api/v1/reports/purchase",
        params={"period": "7_days", "view": "product"},
    ).json()["products"]
    assert purchase_products

    purchase_invoice_export = client.get(
        "/api/v1/exports/reports/purchase.xlsx",
        params={"period": "7_days", "view": "invoice"},
    )
    assert purchase_invoice_export.status_code == 200
    assert purchase_invoice_export.headers["content-disposition"].startswith(
        'attachment; filename="purchase-report-'
    )
    purchase_invoice_rows = xlsx_rows(purchase_invoice_export)
    assert purchase_invoice_rows[0] == [
        "شماره فاکتور",
        "مبلغ فاکتور (تومان)",
        "نوع فروش",
        "تاریخ",
        "طرف حساب",
    ]
    assert len(purchase_invoice_rows) == 1 + len(purchase_body["invoices"])
    assert all(len(row) == 5 for row in purchase_invoice_rows[1:])

    purchase_product_export = client.get(
        "/api/v1/exports/reports/purchase.xlsx",
        params={"period": "7_days", "view": "product"},
    )
    assert purchase_product_export.status_code == 200
    purchase_product_rows = xlsx_rows(purchase_product_export)
    assert purchase_product_rows[0] == [
        "کالا",
        "کد کالا",
        "تعداد خریداری‌شده",
        "مبلغ (تومان)",
        "سهم مبلغ",
    ]
    assert len(purchase_product_rows) == 1 + len(purchase_products)
    assert all(len(row) == 5 for row in purchase_product_rows[1:])

    invalid_group = client.get(
        "/api/v1/reports/sale",
        params={"period": "7_days", "top_group": "نامعتبر"},
    )
    assert invalid_group.status_code == 422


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

    filtered_context = ReportAnalysisService(session).build(
        kind="sale", period="7_days", top_group="فرش"
    )
    assert filtered_context["filters"]["top_group"] == "فرش"
    assert filtered_context["top_products"]
    assert all(product["name"] == "فرش" for product in filtered_context["top_products"])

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
    chunks = ["تحلیل ", "گزارش"]

    def fake_stream(
        _self: object, messages: list[dict[str, str]], *, system_prompt: str = ""
    ) -> AIStream:
        captured["content"] = messages[0]["content"]
        captured["system_prompt"] = system_prompt
        return AIStream(model="test-model", chunks=iter(chunks))

    monkeypatch.setattr("app.services.ai.AIService.stream", fake_stream)

    report_url = "/api/v1/ai/reports/sale/analysis/report"
    assert client.get(report_url, params={"period": "7_days"}).status_code == 404
    response = client.post(
        "/api/v1/ai/reports/sale/analysis",
        json={"period": "7_days", "view": "invoice"},
    )
    assert response.status_code == 200, response.text
    assert "event: delta" in response.text
    assert '"generated_at"' in response.text
    assert "تحلیل‌گر گزارش فروش" in captured["system_prompt"]
    assert "تو دستیار هوشمند تحلیل فروش" in captured["system_prompt"]
    assert "# تحلیل <report.label> — فروشگاه چهارسوق" in captured["system_prompt"]
    assert "## خلاصه مدیریتی" in captured["system_prompt"]
    assert "## کالاهای دارای افت فروش" in captured["system_prompt"]
    assert "## تحلیل فروش در کنار موجودی" in captured["system_prompt"]
    assert "## پیشنهادهای عملیاتی AI" in captured["system_prompt"]
    assert '"top_products"' in captured["content"]
    assert '"top_quantity_products"' in captured["content"]
    assert '"declining_products"' in captured["content"]
    assert '"growing_products"' in captured["content"]
    assert '"report"' in captured["content"]

    saved_report = client.get(report_url, params={"period": "7_days"})
    assert saved_report.status_code == 200, saved_report.text
    body = saved_report.json()
    assert body["content"] == "تحلیل گزارش"
    assert body["model_id"] == "test-model"
    assert body["generated_at"]

    # The page view does not change the context, so the report is shared.
    same_context = client.get(report_url, params={"period": "7_days", "view": "product"})
    assert same_context.status_code == 200
    assert same_context.json()["content"] == "تحلیل گزارش"

    # Different filters, window, or report kind are separate saved contexts.
    assert (
        client.get(report_url, params={"period": "7_days", "top_group": "فرش"}).status_code == 404
    )
    assert client.get(report_url, params={"period": "30_days"}).status_code == 404
    assert (
        client.get(
            "/api/v1/ai/reports/purchase/analysis/report",
            params={"period": "7_days"},
        ).status_code
        == 404
    )

    # Regenerating replaces only the saved report for the same context.
    chunks[:] = ["نسخه", " دوم"]
    assert (
        client.post(
            "/api/v1/ai/reports/sale/analysis",
            json={"period": "7_days", "view": "invoice"},
        ).status_code
        == 200
    )
    replaced = client.get(report_url, params={"period": "7_days"})
    assert replaced.status_code == 200
    assert replaced.json()["content"] == "نسخه دوم"

    # Deleting the saved report uses the same filter context and is idempotent.
    assert client.delete(report_url, params={"period": "7_days"}).status_code == 204
    assert client.get(report_url, params={"period": "7_days"}).status_code == 404
    assert client.delete(report_url, params={"period": "7_days"}).status_code == 204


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


def test_report_analysis_saved_report_access(client: TestClient) -> None:
    url = "/api/v1/ai/reports/sale/analysis/report"
    assert client.get(url).status_code == 401

    login(client)
    created = client.post(
        "/api/v1/users",
        json={"username": "report-reader", "password": "viewer-pass-123", "role": "viewer"},
    )
    assert created.status_code == 201, created.text
    login_as(client, "report-reader", "viewer-pass-123")
    # Viewers may read the saved report; 404 proves the auth guard passed.
    assert client.get(url).status_code == 404


def test_report_analysis_includes_comparison_trend_and_breakdown(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_sale_types(session)
    _seed_products(session)
    monkeypatch.setattr(
        "app.services.reports.get_settings",
        lambda: SimpleNamespace(app_env="development", resolved_fixture_dir=None),
    )

    context = ReportAnalysisService(session).build(kind="sale", period="7_days")

    assert context["context_version"] == 3
    assert context["comparison"]["available"] is True
    assert context["comparison"]["previous_amount"] > 0
    assert context["comparison"]["previous_invoice_count"] > 0
    assert context["comparison"]["previous_quantity"] > 0
    assert context["comparison"]["amount_change_percent"] is not None
    assert "quantity_change_percent" in context["comparison"]
    assert context["comparison"]["reason"] is None
    assert context["trend"]["granularity"] == "day"
    assert len(context["trend"]["points"]) == 7
    points = context["trend"]["points"]
    assert all("invoice_count" in point and "amount" in point for point in points)
    assert context["models"]
    assert abs(sum(model["share_percent"] for model in context["models"]) - 100) <= 0.5
    assert context["categories"]
    first_category = context["categories"][0]
    assert "quantity" in first_category
    assert "previous_quantity" in first_category
    assert "amount_change_percent" in first_category
    assert context["breakdown_cells"]
    concentration = context["product_concentration"]
    assert concentration["product_count"] > 0
    assert concentration["top_1_share_percent"] > 0
    assert context["totals"]["average_invoice"] is not None
    assert context["totals"]["average_per_day"] is not None
    top = context["top_products"][0]
    assert top["rank"] == 1
    assert top["stock"] is not None
    assert "previous_quantity" in top
    assert context["top_quantity_products"]
    assert isinstance(context["declining_products"], list)
    assert isinstance(context["growing_products"], list)
    assert "شبیه‌سازی‌شده" in " ".join(context["data_quality"]["notes"])

    filtered = ReportAnalysisService(session).build(kind="sale", period="7_days", top_group="فرش")
    assert filtered["comparison"]["available"] is True
    assert filtered["comparison"]["reason"] is None
    assert filtered["comparison"]["previous_amount"] is not None
    assert filtered["comparison"]["previous_quantity"] is not None
    assert all(product["name"] == "فرش" for product in filtered["top_products"])


def test_report_analysis_long_window_uses_weekly_trend(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_sale_types(session)
    _seed_products(session)
    monkeypatch.setattr(
        "app.services.reports.get_settings",
        lambda: SimpleNamespace(app_env="development", resolved_fixture_dir=None),
    )

    context = ReportAnalysisService(session).build(kind="sale", period="30_days")

    assert context["trend"]["granularity"] == "day"
    assert len(context["trend"]["points"]) == 30

    custom = ReportAnalysisService(session).build(
        kind="sale",
        period="custom",
        from_date=date(2026, 10, 1),
        to_date=date(2026, 11, 30),
    )
    assert custom["trend"]["granularity"] == "week"
    assert len(custom["trend"]["points"]) == 9


def test_report_service_header_totals_from_invoice_list(
    client: TestClient, session: Session
) -> None:
    _seed_sale_types(session)
    _seed_products(session)
    today = (datetime.now(UTC) + TEHRAN_OFFSET).date()
    service = ReportService(
        session,
        settings=REPORT_SETTINGS,
        transport=httpx.MockTransport(ReportParsina(_jalali(today))),
    )

    configured, amount, count = service.header_totals(kind="sale", from_date=today, to_date=today)
    assert (configured, amount, count) == (True, 30_000, 2)

    configured, amount, count = service.header_totals(
        kind="sale", from_date=today, to_date=today, sale_type_id=2
    )
    assert (configured, amount, count) == (True, 10_000, 1)


def test_report_analysis_disabled_without_parsina(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "app.services.reports.get_settings",
        lambda: SimpleNamespace(app_env="production", resolved_fixture_dir=None),
    )
    context = ReportAnalysisService(session).build(kind="sale", period="7_days")

    assert context["report"]["configured"] is False
    assert context["comparison"]["available"] is False
    notes = " ".join(context["data_quality"]["notes"])
    assert "اتصال پارسینا تنظیم نشده است" in notes


def test_purchase_report_analysis_builds_inventory_plan(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_sale_types(session)
    _seed_products(session)
    monkeypatch.setattr(
        "app.services.reports.get_settings",
        lambda: SimpleNamespace(app_env="development", resolved_fixture_dir=None),
    )

    context = ReportAnalysisService(session).build(kind="purchase", period="7_days")
    plan = context["purchase_plan"]

    assert plan["policy"]["target_cover_days"] == 20
    assert plan["policy"]["low_cover_days"] == 7
    assert "زمان تأمین کالا" in plan["policy"]["unavailable_inputs"]
    assert plan["summary"]["products_analyzed"] == 2
    assert plan["summary"]["products_included"] == len(plan["products"])
    assert plan["summary"]["with_sales"] is not None
    assert "excess_stock" in plan["summary"]
    assert plan["sections"]
    assert plan["products"]
    entry = plan["products"][0]
    for key in (
        "product_id",
        "name",
        "stock",
        "sales_quantity",
        "sales_avg_daily",
        "previous_sales_quantity",
        "purchase_quantity",
        "stock_cover_days",
        "suggested_purchase_quantity",
        "purchase_priority",
        "excess_stock",
    ):
        assert key in entry
    assert entry["stock"] is not None
    assert entry["purchase_priority"] in ("urgent", "planned", "none", "unknown")
    assert context["data_quality"]["purchase_sales_available"] is True
    assert "purchase_sales_available" in context["data_quality"]
    notes = " ".join(context["data_quality"]["notes"])
    assert "پوشش هدف ۲۰ روزه" in notes


def test_purchase_report_analysis_uses_purchase_prompt(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services.ai import AIStream

    _seed_sale_types(session)
    _seed_products(session)
    monkeypatch.setattr(
        "app.services.reports.get_settings",
        lambda: SimpleNamespace(app_env="development", resolved_fixture_dir=None),
    )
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

    def fake_stream(
        _self: object, messages: list[dict[str, str]], *, system_prompt: str = ""
    ) -> AIStream:
        captured["content"] = messages[0]["content"]
        captured["system_prompt"] = system_prompt
        return AIStream(model="test-model", chunks=iter(["تحلیل خرید"]))

    monkeypatch.setattr("app.services.ai.AIService.stream", fake_stream)
    response = client.post(
        "/api/v1/ai/reports/purchase/analysis",
        json={"period": "7_days"},
    )
    assert response.status_code == 200, response.text
    assert "تحلیل‌گر ارشد بازرگانی" in captured["system_prompt"]
    assert "## پیشنهاد خرید فوری" in captured["system_prompt"]
    assert "## کالاهای دارای موجودی مازاد و فروش کم" in captured["system_prompt"]
    assert "## پیشنهادهای افزایش فروش" in captured["system_prompt"]
    assert '"purchase_plan"' in captured["content"]
    assert '"stock_cover_days"' in captured["content"]
    assert '"suggested_purchase_quantity"' in captured["content"]

    custom = client.put(
        "/api/v1/ai/settings",
        json={"purchase_report_system_prompt": "دستور خرید سفارشی"},
    )
    assert custom.status_code == 200, custom.text
    assert (
        client.post(
            "/api/v1/ai/reports/purchase/analysis",
            json={"period": "7_days"},
        ).status_code
        == 200
    )
    assert "تحلیل‌گر ارشد بازرگانی" in captured["system_prompt"]
    assert "## پیشنهاد خرید فوری" in captured["system_prompt"]
    assert captured["system_prompt"].endswith("دستور خرید سفارشی")
    assert '"purchase_plan"' in captured["content"]
