"""Excel exports — headers, filters, Persian formatting, and access rules."""

import io
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pytest import MonkeyPatch

from app.core.persian_format import format_amount, format_jalali_datetime, format_percent
from app.services import exports as export_service
from tests.helpers import login, seed, xlsx_rows


def _rows(response: object) -> list[list[str]]:
    return xlsx_rows(response)


def _sheet(response: Any) -> Any:
    return load_workbook(io.BytesIO(response.content)).active


def _product_id(
    client: TestClient,
    *,
    name: str = "یخچال آزمایشی",
    sku: str = "FR-1",
    main_group_name: str | None = "لوازم خانگی یخچال",
) -> int:
    login(client)
    payload = {"name": name, "sku": sku, "price": 100_000_000, "stock": 3}
    if main_group_name is not None:
        payload["main_group_name"] = main_group_name
    response = client.post("/api/v1/products", json=payload)
    assert response.status_code == 201, response.text
    return int(response.json()["id"])


def _listing_export(client: TestClient, **params: str | bool) -> list[list[str]]:
    return _rows(client.get("/api/v1/exports/competitor-listings.xlsx", params=params))


def _add_manual_listing(
    client: TestClient,
    product_id: int,
    *,
    store: str = "digikala",
    url: str = "https://www.digikala.com/product/dkp-123456/",
    price: int = 25_000_000,
) -> int:
    created = client.post(
        f"/api/v1/products/{product_id}/competitors",
        json={"store": store, "url": url},
    )
    assert created.status_code == 201, created.text
    listing_id = int(created.json()["id"])
    saved = client.patch(
        f"/api/v1/competitors/{listing_id}",
        json={"manual_price": price, "manual_currency": "IRT", "manual_in_stock": True},
    )
    assert saved.status_code == 200, saved.text
    return listing_id


def test_exports_are_rtl_xlsx_workbooks(client: TestClient) -> None:
    seed(client)
    response = client.get("/api/v1/exports/products.xlsx")
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"PK")
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    sheet = _sheet(response)
    assert sheet.sheet_view.rightToLeft is True
    rows = _rows(response)
    assert rows[0][0] == "نام"
    assert "ردیف" not in rows[0]
    assert rows[0][-1] == "واحد"
    for sheet_row in sheet.iter_rows():
        for cell in sheet_row:
            if cell.value is None:
                continue
            assert cell.alignment.horizontal == "center"
            assert cell.alignment.vertical == "center"


def test_products_xlsx_writes_numeric_cells_as_numbers(client: TestClient) -> None:
    seed(client)
    response = client.get("/api/v1/exports/products.xlsx")
    sheet = _sheet(response)
    header_row = next(sheet.iter_rows(max_row=1))
    headers = [cell.value for cell in header_row]
    assert "ردیف" not in headers
    price_col = headers.index("قیمت (تومان)")
    stock_col = headers.index("موجودی")
    rows = list(sheet.iter_rows(min_row=2, values_only=True))
    # Money and stock are real Excel numbers with Latin digits.
    assert all(isinstance(row[price_col], int) for row in rows)
    assert all(isinstance(row[stock_col], int) for row in rows)
    # Price cells keep their numeric value and display three-digit grouping.
    price_cell = sheet.cell(row=2, column=price_col + 1)
    assert price_cell.number_format == "#,##0"
    assert price_cell.alignment.horizontal == "center"
    assert price_cell.font.name == "Tahoma"
    assert price_cell.font.scheme is None


def test_report_and_listing_exports_use_rtl_column_order(client: TestClient) -> None:
    product_id = _product_id(client)
    _add_manual_listing(client, product_id)

    listing_response = client.get("/api/v1/exports/competitor-listings.xlsx")
    listing = _rows(listing_response)
    assert listing[0][0] == "شناسه محصول"
    assert listing[1][0] == "1"
    assert _sheet(listing_response).sheet_view.rightToLeft is True  # type: ignore[attr-defined]

    report_response = client.get("/api/v1/exports/reports/sale.xlsx", params={"period": "30_days"})
    report = _rows(report_response)
    assert report[0][0] == "شماره فاکتور"
    assert _sheet(report_response).sheet_view.rightToLeft is True  # type: ignore[attr-defined]


def test_exports_require_auth(client: TestClient) -> None:
    assert client.get("/api/v1/exports/products.xlsx").status_code == 401
    assert client.get("/api/v1/exports/competitor-listings.xlsx").status_code == 401


def test_products_xlsx_mirrors_visible_table_columns(client: TestClient) -> None:
    seed(client)
    response = client.get("/api/v1/exports/products.xlsx")

    assert response.status_code == 200, response.text
    assert response.headers["content-disposition"].startswith('attachment; filename="products-')
    assert response.headers["content-disposition"].endswith('.xlsx"')

    rows = _rows(response)
    headers = rows[0]
    # The sheet is right-to-left: logical column A (نام) sits at the visual right.
    assert headers[0] == "نام"
    assert "ردیف" not in headers
    assert headers.index("تغییرات قیمت ارزانترین رقیب") < headers.index("قیمت پیشنهادی (تومان)")
    # واحد stays last so it sits immediately to the left of موجودی in RTL.
    assert headers[-2] == "موجودی"
    assert headers[-1] == "واحد"
    assert "قیمت (تومان)" in headers
    assert "موجودی" in headers
    # Database/internal columns must not be exported.
    assert "شناسه" not in headers
    assert "شناسه پارسینا" not in headers
    assert "تاریخ ایجاد" not in headers
    assert "فعال" not in headers
    assert "وضعیت موجودی" not in headers

    assert len(rows) == 4  # header + the three seeded products
    by_sku = {row[headers.index("کد")]: row for row in rows[1:]}
    tea = by_sku["TEA-1"]
    assert tea[headers.index("قیمت (تومان)")] == "100"
    assert tea[headers.index("موجودی")] == "5"


def test_products_xlsx_applies_filters_and_sort(client: TestClient) -> None:
    seed(client)
    response = client.get("/api/v1/exports/products.xlsx", params={"q": "CHE-1"})
    assert response.headers["content-disposition"].startswith('attachment; filename="products-')
    filtered = _rows(response)
    headers = filtered[0]
    assert [row[headers.index("کد")] for row in filtered[1:]] == ["CHE-1"]

    cheapest = _rows(client.get("/api/v1/exports/products.xlsx", params={"sort": "cheapest"}))
    headers = cheapest[0]
    assert cheapest[1][headers.index("کد")] == "TEA-1"


def test_products_xlsx_respects_visible_columns_and_market(client: TestClient) -> None:
    from sqlalchemy.orm import Session

    from app.core.database import get_engine
    from app.models import Product

    product_id = _product_id(client)
    # Appliance group so the selected competitor market is shown (matches table logic).
    with Session(get_engine()) as db:
        product = db.get(Product, product_id)
        assert product is not None
        product.main_group_name = "لوازم خانگی یخچال"
        db.commit()

    _add_manual_listing(client, product_id)

    response = client.get(
        "/api/v1/exports/products.xlsx",
        params={
            "columns": "name,sku,price,price_diff,competitor_price,stock,unit",
            "market": "digikala",
        },
    )
    assert response.status_code == 200, response.text
    rows = _rows(response)
    headers = rows[0]
    assert headers == [
        "نام",
        "کد",
        "قیمت (تومان)",
        "اختلاف قیمت با رقبا",
        "قیمت رقبا (دیجی‌کالا)",
        "موجودی",
        "واحد",
    ]
    row = rows[1]
    assert row[headers.index("نام")] == "یخچال آزمایشی"
    assert row[headers.index("قیمت رقبا (دیجی‌کالا)")] == "25000000"
    # Base price 100m vs 25m market price → 300% more expensive.
    assert row[headers.index("اختلاف قیمت با رقبا")] == "300٪ گران‌تر"


def test_products_xlsx_preserves_special_characters(client: TestClient) -> None:
    tricky = 'هندزفری "سیمی", طرح جدید'
    _product_id(client, name=tricky, sku="HP-9")
    response = client.get("/api/v1/exports/products.xlsx", params={"q": "HP-9"})
    rows = _rows(response)
    assert len(rows) == 2
    assert rows[1][rows[0].index("نام")] == tricky
    # Column width follows the longest cell, not just the short header.
    sheet = _sheet(response)
    assert sheet.column_dimensions["A"].width >= len(tricky) + 2


def test_competitor_listings_xlsx_filters_and_labels(client: TestClient) -> None:
    product_id = _product_id(client)
    _add_manual_listing(client, product_id)

    response = client.get("/api/v1/exports/competitor-listings.xlsx")
    assert response.status_code == 200, response.text
    assert response.headers["content-disposition"].startswith(
        'attachment; filename="competitor-listings-'
    )
    rows = _rows(response)
    headers = rows[0]
    assert len(rows) == 2
    row = rows[1]
    assert row[headers.index("فروشگاه")] == "دیجی‌کالا"
    assert row[headers.index("وضعیت")] == "ثبت دستی"
    assert row[headers.index("فعال")] == "بله"
    assert row[headers.index("قیمت مؤثر (تومان)")] == "25000000"
    assert row[headers.index("قیمت تازه")] == "بله"
    assert row[headers.index("موجود")] == "بله"

    assert len(_listing_export(client, store="sofa")) == 1
    assert len(_listing_export(client, status="success")) == 1
    assert len(_listing_export(client, is_active=False)) == 1


def test_competitor_listings_xlsx_respects_product_filters(client: TestClient) -> None:
    seed(client)
    product_id = _product_id(client)
    _add_manual_listing(client, product_id)

    rows = _listing_export(client, q="CHE-1")
    assert len(rows) == 1  # header only: the seeded catalog has no competitor links


def test_export_rejects_results_above_the_cap(client: TestClient, monkeypatch: MonkeyPatch) -> None:
    seed(client)
    monkeypatch.setattr(export_service, "EXPORT_MAX_ROWS", 1)

    response = client.get("/api/v1/exports/products.xlsx")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "export_too_large"

    listing = client.get("/api/v1/exports/competitor-listings.xlsx")
    assert listing.status_code == 200  # zero listings still exports fine


def test_products_xlsx_best_market_uses_the_cheapest_priced_store(client: TestClient) -> None:
    """The "cheapest rival" column must agree with the table, not the slot order."""
    from sqlalchemy.orm import Session

    from app.core.database import get_engine
    from app.models import Product

    product_id = _product_id(client)
    with Session(get_engine()) as db:
        product = db.get(Product, product_id)
        assert product is not None
        product.main_group_name = "لوازم خانگی یخچال"
        db.commit()

    # DigiKala is the first slot but TechnoLife is cheaper; `best` must pick it.
    _add_manual_listing(client, product_id, store="digikala", price=26_000_000)
    _add_manual_listing(
        client,
        product_id,
        store="technolife",
        url="https://www.technolife.com/product-654321",
        price=25_000_000,
    )

    rows = _rows(
        client.get(
            "/api/v1/exports/products.xlsx",
            params={
                "columns": "name,competitor_price,price_diff",
                "market": "best",
            },
        )
    )
    headers = rows[0]
    row = rows[1]

    assert row[headers.index("قیمت ارزانترین رقیب")] == "25000000"
    assert row[headers.index("اختلاف قیمت با ارزانترین رقیب")] == "300٪ گران‌تر"


def test_suggested_price_rounds_half_up_like_the_table(client: TestClient) -> None:
    """100m vs 100,000,001 with weight 0.5 is 100,000,000.5 → half-up."""
    from sqlalchemy.orm import Session

    from app.core.database import get_engine
    from app.models import Product

    login(client)
    saved = client.put(
        "/api/v1/settings",
        json={"suggested_price_formulas": [{"top_group": "لوازم خانگی", "weight": 0.5}]},
    )
    assert saved.status_code == 200, saved.text

    product_id = _product_id(client)
    with Session(get_engine()) as db:
        product = db.get(Product, product_id)
        assert product is not None
        product.main_group_name = "لوازم خانگی یخچال"
        db.commit()
    _add_manual_listing(client, product_id, price=100_000_001)

    rows = _rows(
        client.get(
            "/api/v1/exports/products.xlsx",
            params={
                "q": "FR-1",
                "columns": "name,suggested_price",
                "market": "digikala",
            },
        )
    )
    headers = rows[0]
    row = rows[1]

    assert row[headers.index("قیمت پیشنهادی (تومان)")] == "100000001", rows


def test_products_xlsx_sorts_by_category(client: TestClient) -> None:
    from sqlalchemy.orm import Session

    from app.core.database import get_engine
    from app.models import Product

    groups = {
        "AP-1": "لوازم خانگی یخچال",
        "FU-1": "مبلمان چوبی",
        "DI-1": "گوشی موبایل",
    }
    for sku in groups:
        _product_id(client, name=sku, sku=sku)
    with Session(get_engine()) as db:
        for product in db.query(Product).all():
            product.main_group_name = groups[product.sku]
        db.commit()

    rows = _rows(
        client.get(
            "/api/v1/exports/products.xlsx",
            params={"columns": "sku,category", "sort": "category"},
        )
    )
    headers = rows[0]
    assert [row[headers.index("کد")] for row in rows[1:]] == ["DI-1", "AP-1", "FU-1"]
    assert [row[headers.index("دسته‌بندی")] for row in rows[1:]] == [
        "کالای دیجیتال",
        "لوازم خانگی",
        "مبلمان",
    ]


def test_products_xlsx_best_market_uses_available_or_cheaper_price(client: TestClient) -> None:
    from sqlalchemy.orm import Session

    from app.core.database import get_engine
    from app.models import Product

    product_id = _product_id(client)
    # Only synced rows carry a group; manual creation ignores main_group_name.
    with Session(get_engine()) as db:
        product = db.get(Product, product_id)
        assert product is not None
        product.main_group_name = "لوازم خانگی یخچال"
        db.commit()

    digikala_id = _add_manual_listing(client, product_id, price=25_000_000)
    _add_manual_listing(
        client,
        product_id,
        store="technolife",
        url="https://www.technolife.com/product-123456",
        price=26_000_000,
    )

    def best_price() -> tuple[list[str], list[str]]:
        response = client.get(
            "/api/v1/exports/products.xlsx",
            params={
                "columns": "name,competitor_price,price_diff,suggested_price_change",
                "market": "best",
                "q": "FR-1",
            },
        )
        assert response.status_code == 200, response.text
        rows = _rows(response)
        return rows[0], rows[1]

    headers, row = best_price()
    label = "قیمت ارزانترین رقیب"
    assert label in headers
    assert row[headers.index(label)] == "25000000"  # cheaper of the two listings
    # Derived columns name the picked store, not both competitors.
    assert "اختلاف قیمت با ارزانترین رقیب" in headers
    assert "تغییرات قیمت ارزانترین رقیب" in headers
    assert row[headers.index("اختلاف قیمت با ارزانترین رقیب")] == "300٪ گران‌تر"

    assert client.delete(f"/api/v1/competitors/{digikala_id}").status_code == 204
    headers, row = best_price()
    assert row[headers.index(label)] == "26000000"  # the only remaining link


def test_products_xlsx_percent_precision_and_daily_change(client: TestClient) -> None:
    from sqlalchemy.orm import Session

    from app.core.database import get_engine
    from app.models import CompetitorPriceObservation, Product

    product_id = _product_id(client)
    with Session(get_engine()) as db:
        product = db.get(Product, product_id)
        assert product is not None
        product.main_group_name = "لوازم خانگی یخچال"
        product.price = Decimal("104300000")
        db.commit()
    listing_id = _add_manual_listing(client, product_id, price=100_000_000)
    with Session(get_engine()) as db:
        db.add_all(
            [
                CompetitorPriceObservation(
                    listing_id=listing_id,
                    price=Decimal("104000000"),
                    currency="IRT",
                    in_stock=True,
                    observed_at=datetime.now(UTC) - timedelta(days=1),
                ),
                CompetitorPriceObservation(
                    listing_id=listing_id,
                    price=Decimal("100000000"),
                    currency="IRT",
                    in_stock=True,
                    observed_at=datetime.now(UTC),
                ),
            ]
        )
        db.commit()

    rows = _rows(client.get("/api/v1/exports/products.xlsx", params={"market": "digikala"}))
    headers = rows[0]
    assert headers.index("تغییرات قیمت رقبا") < headers.index("قیمت پیشنهادی (تومان)")
    assert headers.index("اختلاف قیمت با رقبا") < headers.index("قیمت رقبا (دیجی‌کالا)")
    row = rows[1]
    # 4.3% competitor gap is a whole number; the daily change keeps its decimal.
    assert row[headers.index("اختلاف قیمت با رقبا")].startswith("4٪")
    assert row[headers.index("تغییرات قیمت رقبا")] == "3.8٪ کاهش"


def test_products_xlsx_uses_pricing_mode_and_pinned_filter(
    client: TestClient,
) -> None:
    from sqlalchemy.orm import Session

    from app.core.database import get_engine
    from app.models import CompetitorListing, CompetitorPriceObservation, Product

    login(client)
    saved = client.put(
        "/api/v1/settings",
        json={
            "suggested_price_formulas": [
                {"top_group": "لوازم خانگی", "weight": 0.5},
                {"top_group": "فرش", "weight": 0.5},
            ]
        },
    )
    assert saved.status_code == 200, saved.text

    exact_id = _product_id(client, name="یخچال", sku="MODE-EXACT", main_group_name="لوازم خانگی")
    similar_id = _product_id(client, name="فرش", sku="MODE-SIMILAR", main_group_name="فرش دستباف")
    with Session(get_engine()) as db:
        for product_id in (exact_id, similar_id):
            product = db.get(Product, product_id)
            assert product is not None
            product.price = Decimal("100000000")
        appliance = db.get(Product, exact_id)
        assert appliance is not None
        appliance.main_group_name = "لوازم خانگی یخچال"
        carpet = db.get(Product, similar_id)
        assert carpet is not None
        carpet.main_group_name = "فرش دستباف"
        db.commit()

    switched = client.patch(
        f"/api/v1/products/{similar_id}/pricing-mode",
        json={"pricing_mode": "similar_product"},
    )
    assert switched.status_code == 200, switched.text

    _add_manual_listing(client, exact_id, price=200_000_000)
    created = client.post(
        f"/api/v1/products/{similar_id}/competitors",
        json={"store": "digifresh", "url": "https://www.digifarsh.com/product/demo-1/"},
    )
    assert created.status_code == 201, created.text
    similar_listing = int(created.json()["id"])
    with Session(get_engine()) as db:
        listing = db.get(CompetitorListing, similar_listing)
        assert listing is not None
        listing.fetched_price = Decimal("100000000")
        listing.fetched_currency = "IRT"
        listing.last_success_at = datetime.now(UTC)
        listing.status = "success"
        db.add(
            CompetitorPriceObservation(
                listing_id=similar_listing,
                price=Decimal("125000000"),
                currency="IRT",
                in_stock=True,
                observed_at=datetime.now(UTC) - timedelta(days=1),
            )
        )
        db.add(
            CompetitorPriceObservation(
                listing_id=similar_listing,
                price=Decimal("100000000"),
                currency="IRT",
                in_stock=True,
                observed_at=datetime.now(UTC),
            )
        )
        db.commit()

    def row_for(sku: str) -> tuple[list[str], list[str]]:
        rows = _rows(client.get("/api/v1/exports/products.xlsx", params={"q": sku}))
        return rows[0], rows[1]

    headers, exact_row = row_for("MODE-EXACT")
    # exact_competitor: 0.5 × 200M + 0.5 × 100M = 150M.
    assert exact_row[headers.index("قیمت پیشنهادی (تومان)")] == "150000000"

    headers, similar_row = row_for("MODE-SIMILAR")
    # similar_product: 100M × (1 + 0.5 × (−20%)) = 90M.
    assert similar_row[headers.index("قیمت پیشنهادی (تومان)")] == "90000000"

    # Pinning a product never suppresses its competitor cells; the mode alone
    # selects the suggested-price formula.
    pinned = client.patch(f"/api/v1/products/{similar_id}/pin", json={"pinned": True})
    assert pinned.status_code == 200, pinned.text
    headers, similar_row = row_for("MODE-SIMILAR")
    assert similar_row[headers.index("قیمت پیشنهادی (تومان)")] == "90000000"

    # Export filter accepts the same two modes and pinned flag as the list.
    pinned_only = _rows(
        client.get(
            "/api/v1/exports/products.xlsx",
            params={"pinned": "true", "columns": "sku,category"},
        )
    )
    assert [row[pinned_only[0].index("کد")] for row in pinned_only[1:]] == ["MODE-SIMILAR"]
    similar_only = _rows(
        client.get(
            "/api/v1/exports/products.xlsx",
            params={"pricing_mode": "similar_product", "columns": "sku,category"},
        )
    )
    assert [row[similar_only[0].index("کد")] for row in similar_only[1:]] == ["MODE-SIMILAR"]
    exact_only = _rows(
        client.get(
            "/api/v1/exports/products.xlsx",
            params={"pricing_mode": "exact_competitor", "columns": "sku,category"},
        )
    )
    assert [row[exact_only[0].index("کد")] for row in exact_only[1:]] == ["MODE-EXACT"]
    assert (
        client.get(
            "/api/v1/exports/products.xlsx", params={"pricing_mode": "no_competitor_price"}
        ).status_code
        == 422
    )
    assert (
        client.get("/api/v1/exports/products.xlsx", params={"pricing_mode": "نامعتبر"}).status_code
        == 422
    )


def test_persian_format_helpers() -> None:
    assert format_amount(Decimal("1000000.00")) == "۱۰۰۰۰۰۰"
    assert format_amount(Decimal("12.500")) == "۱۲٫۵"
    assert format_amount(None) == ""
    assert format_percent(Decimal("-5")) == "−۵٪"
    assert format_percent(Decimal("2.5")) == "+۲٫۵٪"
    assert format_percent(Decimal("0")) == "۰٪"
    assert format_percent(None) == ""
    assert format_jalali_datetime(None) == ""
    # UTC 12:30 is 16:00 in Tehran.
    assert format_jalali_datetime(datetime(2026, 11, 12, 12, 30, tzinfo=UTC)) == "۱۴۰۵٫۰۸٫۲۱ ۱۶:۰۰"
