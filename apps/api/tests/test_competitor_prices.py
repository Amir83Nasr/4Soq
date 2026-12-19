"""Manual competitor link management and safe page parsing."""

import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pytest import MonkeyPatch
from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import Base, get_engine
from app.integrations import competitor_prices as prices
from app.integrations.competitor_prices import FetchedPrice, PriceFetchError, _price_from_html
from app.models import CompetitorListing, CompetitorPriceObservation, Product
from app.models.competitor import CompetitorSyncState
from app.repositories.competitor_sync import CompetitorSyncStateRepository
from app.services.competitor_sync import (
    CompetitorSyncBusyError,
    CompetitorSyncService,
    run_scheduled_competitor_sync,
)
from tests.helpers import login


@pytest.fixture()
def db_session(client: TestClient) -> Iterator[Session]:
    """Depends on `client` so the in-memory schema exists before use."""
    with Session(get_engine()) as s:
        yield s


def _product_id(client: TestClient) -> int:
    login(client)
    response = client.post(
        "/api/v1/products",
        json={"name": "یخچال آزمایشی", "sku": "FRIDGE-1", "price": 100000000},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_manual_link_and_price_are_preserved_after_failed_check(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    product_id = _product_id(client)
    created = client.post(
        f"/api/v1/products/{product_id}/competitors",
        json={"store": "digikala", "url": "https://www.digikala.com/product/dkp-123456/"},
    )
    assert created.status_code == 201, created.text
    listing_id = created.json()["id"]

    saved = client.patch(
        f"/api/v1/competitors/{listing_id}",
        json={"manual_price": 25000000, "manual_currency": "IRT", "manual_in_stock": True},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["effective_price"] == 25000000
    assert saved.json()["price_is_fresh"] is True

    def fail_fetch(_store: str, _url: str, **_kwargs: object) -> FetchedPrice:
        raise PriceFetchError("blocked", "تست محدودیت")

    monkeypatch.setattr("app.services.competitor_check.fetch_competitor_price", fail_fetch)
    checked = client.post(f"/api/v1/competitors/{listing_id}/check")
    assert checked.status_code == 200, checked.text
    body = checked.json()
    assert body["status"] == "blocked"
    assert body["manual_price"] == 25000000
    assert body["effective_price"] == 25000000
    assert body["last_error"] == "تست محدودیت"


def test_fresh_fetched_price_wins_over_manual_fallback(
    client: TestClient, db_session: Session, monkeypatch: MonkeyPatch
) -> None:
    product_id = _product_id(client)
    created = client.post(
        f"/api/v1/products/{product_id}/competitors",
        json={"store": "digikala", "url": "https://www.digikala.com/product/dkp-123456/"},
    )
    assert created.status_code == 201, created.text
    listing_id = created.json()["id"]

    monkeypatch.setattr(
        "app.services.competitor_check.fetch_competitor_price",
        lambda _store, _url, **_kwargs: FetchedPrice(
            Decimal("20000000"), "IRT", True, datetime.now(UTC)
        ),
    )
    checked = client.post(f"/api/v1/competitors/{listing_id}/check")
    assert checked.status_code == 200, checked.text

    saved = client.patch(
        f"/api/v1/competitors/{listing_id}",
        json={"manual_price": 25000000, "manual_currency": "IRT"},
    )
    assert saved.status_code == 200, saved.text
    # Automatic data has priority; the manual value is only a fallback.
    assert saved.json()["effective_price"] == 20000000

    row = db_session.get(CompetitorListing, listing_id)
    assert row is not None
    row.last_success_at = datetime.now(UTC) - timedelta(hours=25)
    db_session.commit()

    listed = client.get(f"/api/v1/products/{product_id}/competitors").json()
    assert listed[0]["effective_price"] == 25000000


def test_stale_fetched_price_stays_visible_marked_stale(
    client: TestClient, db_session: Session, monkeypatch: MonkeyPatch
) -> None:
    """Past the TTL the last price stays on screen instead of disappearing."""
    product_id = _product_id(client)
    created = client.post(
        f"/api/v1/products/{product_id}/competitors",
        json={"store": "digikala", "url": "https://www.digikala.com/product/dkp-123456/"},
    )
    assert created.status_code == 201, created.text
    listing_id = created.json()["id"]

    monkeypatch.setattr(
        "app.services.competitor_check.fetch_competitor_price",
        lambda _store, _url, **_kwargs: FetchedPrice(
            Decimal("20000000"), "IRT", True, datetime.now(UTC)
        ),
    )
    checked = client.post(f"/api/v1/competitors/{listing_id}/check")
    assert checked.status_code == 200, checked.text

    row = db_session.get(CompetitorListing, listing_id)
    assert row is not None
    row.last_success_at = datetime.now(UTC) - timedelta(hours=25)
    db_session.commit()

    listed = client.get(f"/api/v1/products/{product_id}/competitors").json()
    assert listed[0]["effective_price"] == 20000000
    assert listed[0]["price_is_fresh"] is False

    page = client.get("/api/v1/products", params={"q": "یخچال آزمایشی"}).json()
    price = page["items"][0]["competitor_prices"][0]
    assert price["price"] == 20000000
    assert price["is_fresh"] is False


def test_product_delete_is_blocked_while_a_competitor_link_exists(client: TestClient) -> None:
    product_id = _product_id(client)
    created = client.post(
        f"/api/v1/products/{product_id}/competitors",
        json={"store": "digikala", "url": "https://www.digikala.com/product/dkp-123456/"},
    )
    assert created.status_code == 201, created.text

    with Session(get_engine()) as session:
        # SQLite (local test runs) does not enforce foreign keys unless asked;
        # CI uses PostgreSQL where RESTRICT is always active.
        if session.bind is not None and session.bind.dialect.name == "sqlite":
            session.execute(text("PRAGMA foreign_keys=ON"))
        with pytest.raises(IntegrityError):
            session.execute(delete(Product).where(Product.id == product_id))
            session.commit()


def test_bulk_check_refreshes_all_active_listings(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    product_id = _product_id(client)
    first = client.post(
        f"/api/v1/products/{product_id}/competitors",
        json={"store": "digikala", "url": "https://www.digikala.com/product/dkp-123456/"},
    )
    second = client.post(
        f"/api/v1/products/{product_id}/competitors",
        json={"store": "technolife", "url": "https://www.technolife.ir/product-122293/"},
    )
    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text

    def ok_fetch(_store: str, _url: str, **_kwargs: object) -> FetchedPrice:
        return FetchedPrice(Decimal("27000000"), "IRR", True, datetime.now(UTC))

    monkeypatch.setattr("app.services.competitor_check.fetch_competitor_price", ok_fetch)
    bulk = client.post(f"/api/v1/products/{product_id}/competitors/check")
    assert bulk.status_code == 200, bulk.text
    body = bulk.json()
    assert len(body) == 2
    assert {item["store"] for item in body} == {"digikala", "technolife"}
    assert all(item["status"] == "success" for item in body)
    assert all(item["effective_price"] == 27000000 for item in body)


def test_bulk_check_unknown_product_is_not_found(client: TestClient) -> None:
    login(client)
    response = client.post("/api/v1/products/999999/competitors/check")
    assert response.status_code == 404


def test_internal_and_direct_ip_urls_are_rejected(client: TestClient) -> None:
    product_id = _product_id(client)
    for url in (
        "http://127.0.0.1/admin",
        "http://localhost/admin",
        "https://www.digikala.com/",
    ):
        response = client.post(
            f"/api/v1/products/{product_id}/competitors",
            json={"store": "digikala", "url": url},
        )
        assert response.status_code == 422


def test_unknown_public_store_is_legacy_readonly(client: TestClient) -> None:
    product_id = _product_id(client)
    rejected = client.post(
        f"/api/v1/products/{product_id}/competitors",
        json={"store": "other", "url": "https://example.com/product/123"},
    )
    assert rejected.status_code == 422
    assert "برای این دسته فقط لینک" in rejected.json()["error"]["message"]

    # Links written before the category-only rule stay readable and checkable.
    with Session(get_engine()) as session:
        listing = CompetitorListing(
            product_id=product_id,
            store="other",
            url="https://example.com/product/123",
            is_active=True,
            status="pending",
        )
        session.add(listing)
        session.commit()
        listing_id = listing.id

    listed = client.get(f"/api/v1/products/{product_id}/competitors").json()
    assert [item["store"] for item in listed] == ["other"]
    checked = client.post(f"/api/v1/competitors/{listing_id}/check")
    assert checked.status_code == 200, checked.text
    assert checked.json()["status"] == "unavailable"
    assert "پشتیبانی" in checked.json()["last_error"]

    # The store may not be switched to another one, but unchanged stays valid.
    unchanged = client.patch(
        f"/api/v1/competitors/{listing_id}",
        json={"manual_price": 25000000, "manual_currency": "IRT"},
    )
    assert unchanged.status_code == 200, unchanged.text
    assert unchanged.json()["effective_price"] == 25000000
    switched = client.patch(
        f"/api/v1/competitors/{listing_id}",
        json={"store": "digikala", "url": "https://www.digikala.com/product/dkp-1/"},
    )
    assert switched.status_code == 422  # cannot move a legacy "other" link to another store


def test_link_edit_keeps_manual_values_but_marks_them_stale(client: TestClient) -> None:
    product_id = _product_id(client)
    created = client.post(
        f"/api/v1/products/{product_id}/competitors",
        json={"store": "digikala", "url": "https://www.digikala.com/product/dkp-123456/"},
    )
    listing_id = created.json()["id"]
    client.patch(
        f"/api/v1/competitors/{listing_id}",
        json={"manual_price": 25000000, "manual_currency": "IRT"},
    )

    edited = client.patch(
        f"/api/v1/competitors/{listing_id}",
        json={"store": "technolife", "url": "https://www.technolife.ir/product/122293/"},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["store"] == "technolife"
    assert edited.json()["url"] == "https://www.technolife.ir/product/122293/"
    assert edited.json()["manual_price"] == 25000000
    assert edited.json()["effective_price"] is None
    assert edited.json()["price_is_fresh"] is False


def test_competitor_store_and_pinned_filters(client: TestClient) -> None:
    """Store choice filters by that store; pinned selects owner-marked rows.

    "Best" is display-only and must never restrict the rows.
    """
    technolife_id = _product_id(client)
    digikala_id = client.post(
        "/api/v1/products",
        json={"name": "یخچال دیجی", "sku": "FRIDGE-DIGI", "price": 100000000},
    ).json()["id"]
    pinned_id = client.post(
        "/api/v1/products",
        json={"name": "کالای پین‌شده", "sku": "FRIDGE-PIN", "price": 100000000},
    ).json()["id"]

    for product_id, store, url in (
        (technolife_id, "technolife", "https://www.technolife.com/product/x"),
        (digikala_id, "digikala", "https://www.digikala.com/product/dkp-1/"),
    ):
        listing = client.post(
            f"/api/v1/products/{product_id}/competitors",
            json={"store": store, "url": url},
        ).json()
        client.patch(
            f"/api/v1/competitors/{listing['id']}",
            json={"manual_price": 30000000, "manual_currency": "IRT", "manual_in_stock": True},
        )

    changed = client.patch(
        f"/api/v1/products/{pinned_id}/pin",
        json={"pinned": True},
    )
    assert changed.status_code == 200, changed.text

    # Specific store: only products with a fresh price from that store.
    by_technolife = client.get("/api/v1/products", params={"competitor_store": "technolife"}).json()
    assert [item["id"] for item in by_technolife["items"]] == [technolife_id]
    by_digikala = client.get("/api/v1/products", params={"competitor_store": "digikala"}).json()
    assert [item["id"] for item in by_digikala["items"]] == [digikala_id]

    # Pin: only the owner-marked product, not merely products without prices.
    pinned = client.get("/api/v1/products", params={"pinned": True}).json()
    assert [item["id"] for item in pinned["items"]] == [pinned_id]
    similar = client.get("/api/v1/products", params={"pricing_mode": "similar_product"}).json()
    assert [item["id"] for item in similar["items"]] == []

    # No filter: every active product stays visible.
    all_items = client.get("/api/v1/products").json()
    assert {item["id"] for item in all_items["items"]} == {
        technolife_id,
        digikala_id,
        pinned_id,
    }


def test_only_fresh_prices_appear_and_can_filter(client: TestClient) -> None:
    product_id = _product_id(client)
    created = client.post(
        f"/api/v1/products/{product_id}/competitors",
        json={"store": "technolife", "url": "https://www.technolife.com/product/fridge"},
    )
    listing_id = created.json()["id"]
    client.patch(
        f"/api/v1/competitors/{listing_id}",
        json={"manual_price": 30000000, "manual_currency": "IRT", "manual_in_stock": True},
    )

    fresh = client.get(
        "/api/v1/products",
        params={"competitor_store": "technolife", "min_competitor_price": 20000000},
    ).json()
    assert [item["id"] for item in fresh["items"]] == [product_id]
    assert fresh["items"][0]["competitor_prices"][0]["price"] == 30000000

    with Session(get_engine()) as session:
        row = session.get(CompetitorListing, listing_id)
        assert row is not None
        row.manual_updated_at = datetime.now(UTC) - timedelta(days=4)
        session.commit()

    stale = client.get(
        "/api/v1/products",
        params={"competitor_store": "technolife", "min_competitor_price": 1},
    ).json()
    assert stale["total"] == 0
    assert stale["items"] == []


def _page(price: str, currency: str, availability: str, *, aggregate: bool = False) -> str:
    offers = (
        f'{{"@type":"AggregateOffer","priceCurrency":"{currency}",'
        f'"lowPrice":{price},"highPrice":{price},"offerCount":1,'
        f'"offers":[{{"price":{price},"priceCurrency":"{currency}",'
        f'"availability":"https://schema.org/{availability}"}}]}}'
        if aggregate
        else f'{{"price":"{price}","priceCurrency":"{currency}",'
        f'"availability":"https://schema.org/{availability}"}}'
    )
    return (
        '<html><script type="application/ld+json">'
        f'{{"@type":"Product","offers":{offers}}}'
        "</script></html>"
    )


@pytest.mark.parametrize(
    ("page_kwargs", "expected"),
    [
        (
            {"price": "42500000", "currency": "IRT", "availability": "InStock"},
            FetchedPrice(Decimal("42500000"), "IRT", True),
        ),
        (
            {
                "price": "2329000",
                "currency": "IRR",
                "availability": "InStock",
                "aggregate": True,
            },
            FetchedPrice(Decimal("2329000"), "IRR", True),
        ),
        (
            {
                "price": "112900000",
                "currency": "IRR",
                "availability": "OutOfStock",
                "aggregate": True,
            },
            FetchedPrice(Decimal("112900000"), "IRR", False),
        ),
    ],
)
def test_json_ld_offer_shapes_are_parsed(
    page_kwargs: dict[str, object], expected: FetchedPrice
) -> None:
    assert _price_from_html(_page(**page_kwargs)) == expected  # type: ignore[arg-type]


def test_technolife_out_of_stock_without_offer_is_not_a_price_error() -> None:
    """Real out-of-stock pages have JSON-LD Product with no offers at all.

    The page's __NEXT_DATA__ explicitly marks the product unavailable; it must
    be reported as an out-of-stock fetch (amount=None, in_stock=False), never
    as an extraction failure.
    """
    page = (
        '<html><script type="application/ld+json">'
        '{"@type":"Product","name":"آبسردکن بلانتون","sku":"278781"}'
        "</script>"
        '<script id="__NEXT_DATA__" type="application/json">'
        '{"props":{"pageProps":{"dehydratedState":{"queries":['
        '{"state":{"data":{"product_info":{"code":"TLP-278781",'
        '"is_available":false}}}}]}}}}'
        "</script></html>"
    )
    assert prices._parse_technolife(page) == FetchedPrice(None, None, False)


def test_technolife_missing_availability_stays_unresolved() -> None:
    # No offer, no availability signal: still an extraction problem.
    page = (
        '<html><script type="application/ld+json">'
        '{"@type":"Product","name":"محصول"}</script></html>'
    )
    assert prices._parse_technolife(page) is None


def test_technolife_available_page_keeps_parsed_offer() -> None:
    page = _page("112900000", "IRR", "InStock")
    assert prices._parse_technolife(page) == FetchedPrice(Decimal("112900000"), "IRT", True)


def test_technolife_discounted_page_returns_discounted_price() -> None:
    """Reported case: JSON-LD 51,500,000 (discounted) vs __NEXT_DATA__ 55,900,000."""
    page = (
        '<html><script type="application/ld+json">'
        '{"@type":"Product","offers":{"@type":"AggregateOffer","priceCurrency":"IRR",'
        '"lowPrice":51500000,"offers":[{"price":51500000,"priceCurrency":"IRR",'
        '"availability":"https://schema.org/InStock"}]}}'
        "</script>"
        '<script id="__NEXT_DATA__" type="application/json">'
        '{"props":{"pageProps":{"dehydratedState":{"queries":['
        '{"state":{"data":{"product_info":{"is_available":true,'
        '"color_items":[{"price":55900000,"discounted_price":51500000,'
        '"discount":"8%","available":1}]},'
        '"seller_items_component":[{"seller_items":['
        '{"price":55900000,"discounted_price":51500000,"available":1}]}]'
        "}}}]}}}}"
        "</script></html>"
    )
    assert prices._parse_technolife(page) == FetchedPrice(Decimal("51500000"), "IRT", True)


def test_technolife_non_discounted_page_returns_single_price() -> None:
    page = (
        '<html><script type="application/ld+json">'
        '{"@type":"Product","offers":{"price":51500000,"priceCurrency":"IRR",'
        '"availability":"https://schema.org/InStock"}}'
        "</script>"
        '<script id="__NEXT_DATA__" type="application/json">'
        '{"props":{"pageProps":{"dehydratedState":{"queries":['
        '{"state":{"data":{"product_info":{"is_available":true,'
        '"color_items":[{"price":51500000,"discounted_price":null,'
        '"discount":null,"available":1}]}}}}]}}}}'
        "</script></html>"
    )
    assert prices._parse_technolife(page) == FetchedPrice(Decimal("51500000"), "IRT", True)


def test_json_ld_offer_prefers_discounted_price_over_original() -> None:
    page = (
        '<html><script type="application/ld+json">'
        '{"@type":"Product","offers":{"price":"27000000","rrp_price":"30000000",'
        '"priceCurrency":"IRR","availability":"https://schema.org/InStock"}}'
        "</script></html>"
    )
    assert _price_from_html(page) == FetchedPrice(Decimal("27000000"), "IRR", True)
    # No discount: rrp absent, the single selling price is used as-is.
    assert _price_from_html(_page("42500000", "IRT", "InStock")) == FetchedPrice(
        Decimal("42500000"), "IRT", True
    )


def test_sofa_discounted_page_returns_discounted_price() -> None:
    page = _page("64000000", "IRR", "InStock")[: -len("</html>")]
    page += (
        "<span data-sofacat-regular-price>95,000,000</span>"
        "<h5 data-sofacat-price>64,000,000</h5></html>"
    )
    assert prices._parse_sofa(page) == FetchedPrice(Decimal("64000000"), "IRT", True)


def test_sofa_non_discounted_page_keeps_offer_price() -> None:
    page = _page("64000000", "IRR", "InStock")
    assert prices._parse_sofa(page) == FetchedPrice(Decimal("64000000"), "IRT", True)


def test_sofa_variable_product_uses_default_variation_discounted_price() -> None:
    """Variable products leave the regular-price span empty; their payload wins."""
    page = _page("402400000", "IRR", "InStock")[: -len("</html>")]
    page += (
        "<script>window.sofacatProductData = "
        '{"variations":['
        '{"id":"v1","price":"576,100,000","sale_price":"402,400,000",'
        '"is_on_sale":true,"stock":"in_stock","is_default":true},'
        '{"id":"v2","price":"771,600,000","sale_price":"538,200,000",'
        '"is_on_sale":true,"stock":"in_stock","is_default":false}'
        "]};</script></html>"
    )
    assert prices._parse_sofa(page) == FetchedPrice(Decimal("402400000"), "IRT", True)


def test_sofa_fetch_reads_past_the_head_for_variation_prices(monkeypatch: MonkeyPatch) -> None:
    """The variation payload sits in the body; a head-only early exit misses it."""
    _stub_settings(monkeypatch)
    prices._page_cache.clear()
    prices._host_blocked_until.clear()
    prices._host_last_request.clear()
    monkeypatch.setattr(prices, "_robots_allows", lambda _url, **_kwargs: None)
    page = _page("402400000", "IRR", "InStock")[: -len("</html>")]
    page += (
        "<script>window.sofacatProductData = "
        '{"variations":[{"price":"576,100,000","sale_price":"402,400,000",'
        '"is_on_sale":true,"stock":"in_stock","is_default":true}]};</script></html>'
    )
    seen: dict[str, Any] = {}

    def fake_request(url: str, **kwargs: Any) -> tuple[int, str, str]:
        seen.update(kwargs)
        return 200, page, url

    monkeypatch.setattr(prices, "_request", fake_request)
    result = prices.fetch_competitor_price(
        "sofa", "https://sofamobl.com/product/mbl-klasyk-mdl-ampryal-asl-10-nfrh/"
    )
    assert seen["early_exit"] is False
    assert result.amount == Decimal("402400000")


def _stub_settings(monkeypatch: MonkeyPatch, interval: float = 0.0) -> None:
    monkeypatch.setattr(
        prices,
        "get_settings",
        lambda: SimpleNamespace(
            competitor_request_interval_seconds=interval, competitor_price_ttl_hours=24
        ),
    )


class _FakeApiResponse:
    def __init__(self, status_code: int, payload: Any = None) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> Any:
        if self._payload is None:
            raise ValueError("no JSON body")
        return self._payload


class _FakeApiClient:
    response: _FakeApiResponse = _FakeApiResponse(404)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    def __enter__(self) -> "_FakeApiClient":
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def close(self) -> None:
        return None

    def get(self, url: str, headers: Any = None, **kwargs: Any) -> _FakeApiResponse:
        assert url.startswith("https://api.digikala.com/product/v1/products/")
        return _FakeApiClient.response


def _stub_digikala_api(monkeypatch: MonkeyPatch, response: _FakeApiResponse) -> None:
    _FakeApiClient.response = response
    monkeypatch.setattr(prices.httpx, "Client", _FakeApiClient)


def _marketable_payload(price: int = 27000000) -> dict[str, Any]:
    return {
        "status": 200,
        "data": {
            "product": {
                "id": 16621422,
                "status": "marketable",
                "default_variant": {
                    "id": 57647981,
                    "status": "marketable",
                    "price": {"selling_price": price, "rrp_price": 30000000},
                },
            }
        },
    }


def test_digikala_product_id_is_extracted_from_url() -> None:
    assert (
        prices._digikala_product_id("https://www.digikala.com/product/dkp-16621422/") == "16621422"
    )
    assert (
        prices._digikala_product_id("https://www.digikala.com/product/dkp-16621422/some-title")
        == "16621422"
    )
    assert prices._digikala_product_id("https://www.digikala.com/mag/") is None


def test_digikala_api_marketable_and_out_of_stock(monkeypatch: MonkeyPatch) -> None:
    _stub_settings(monkeypatch)
    _stub_digikala_api(monkeypatch, _FakeApiResponse(200, _marketable_payload()))
    # selling_price (27,000,000) is the discounted price; rrp_price (30,000,000)
    # is the pre-discount price and must not be stored.
    assert prices._fetch_digikala_api("16621422") == FetchedPrice(Decimal("27000000"), "IRR", True)
    out_of_stock = {
        "status": 200,
        "data": {"product": {"id": 111111, "status": "out_of_stock", "default_variant": []}},
    }
    _stub_digikala_api(monkeypatch, _FakeApiResponse(200, out_of_stock))
    assert prices._fetch_digikala_api("111111") == FetchedPrice(None, None, False)


def test_digikala_api_falls_back_to_variant_list(monkeypatch: MonkeyPatch) -> None:
    _stub_settings(monkeypatch)
    payload = {
        "status": 200,
        "data": {
            "product": {
                "id": 16621422,
                "status": "marketable",
                "default_variant": {"id": 1, "status": "unmarketable", "price": {}},
                "variants": [
                    {"id": 1, "status": "unmarketable", "price": {}},
                    {"id": 2, "status": "marketable", "price": {"selling_price": 15000000}},
                ],
            }
        },
    }
    _stub_digikala_api(monkeypatch, _FakeApiResponse(200, payload))
    assert prices._fetch_digikala_api("16621422") == FetchedPrice(Decimal("15000000"), "IRR", True)


def test_digikala_api_prefers_marketable_variant(monkeypatch: MonkeyPatch) -> None:
    _stub_settings(monkeypatch)
    payload = {
        "status": 200,
        "data": {
            "product": {
                "id": 16621422,
                "status": "marketable",
                "default_variant": None,
                "variants": [
                    {"id": 1, "status": "unmarketable", "price": {"selling_price": 10000000}},
                    {"id": 2, "status": "marketable", "price": {"selling_price": 12000000}},
                ],
            }
        },
    }
    _stub_digikala_api(monkeypatch, _FakeApiResponse(200, payload))
    assert prices._fetch_digikala_api("16621422") == FetchedPrice(Decimal("12000000"), "IRR", True)


@pytest.mark.parametrize(
    ("status_code", "expected_status"),
    [(404, "not_found"), (403, "blocked")],
)
def test_digikala_api_errors_are_mapped(
    monkeypatch: MonkeyPatch, status_code: int, expected_status: str
) -> None:
    _stub_settings(monkeypatch)
    _stub_digikala_api(monkeypatch, _FakeApiResponse(status_code, {"status": status_code}))
    prices._host_blocked_until.pop("digikala", None)
    with pytest.raises(PriceFetchError) as exc_info:
        prices._fetch_digikala_api("16621422")
    assert exc_info.value.status == expected_status
    if expected_status == "blocked":
        assert prices._host_blocked_until.get("digikala", 0) > 0


def test_fetch_falls_back_to_digikala_api_when_page_has_no_json_ld(
    monkeypatch: MonkeyPatch,
) -> None:
    _stub_settings(monkeypatch)
    prices._page_cache.clear()
    prices._host_blocked_until.clear()
    prices._host_last_request.clear()
    monkeypatch.setattr(prices, "_robots_allows", lambda _url, **_kwargs: None)
    monkeypatch.setattr(
        prices, "_request", lambda _url, **_kwargs: (200, "<html><body>shell</body></html>", _url)
    )
    monkeypatch.setattr(
        prices,
        "_fetch_digikala_api",
        lambda _pid, **_kwargs: FetchedPrice(Decimal("27000000"), "IRR", True),
    )
    result = prices.fetch_competitor_price(
        "digikala", "https://www.digikala.com/product/dkp-16621422/"
    )
    assert result.amount == Decimal("27000000")
    assert result.currency == "IRR"
    assert result.in_stock is True
    assert result.observed_at is not None


def test_fetch_digikala_without_product_id_stays_unavailable(monkeypatch: MonkeyPatch) -> None:
    _stub_settings(monkeypatch)
    prices._page_cache.clear()
    prices._host_blocked_until.clear()
    prices._host_last_request.clear()
    monkeypatch.setattr(prices, "_robots_allows", lambda _url, **_kwargs: None)
    monkeypatch.setattr(
        prices, "_request", lambda _url, **_kwargs: (200, "<html><body>shell</body></html>", _url)
    )
    try:
        prices.fetch_competitor_price("digikala", "https://www.digikala.com/mag/")
    except PriceFetchError as exc:
        assert exc.status == "unavailable"
    else:
        raise AssertionError("expected PriceFetchError")


class _FakeStreamResponse:
    def __init__(self, status_code: int, location: str | None, body: bytes) -> None:
        self.status_code = status_code
        self.headers = {"location": location or "", "content-type": "text/html"}
        self._body = body

    @property
    def is_redirect(self) -> bool:
        return self.status_code in (301, 302, 303, 307, 308) and bool(self.headers["location"])

    def iter_bytes(self) -> Any:
        yield self._body


class _FakeStreamContext:
    def __init__(self, response: _FakeStreamResponse) -> None:
        self._response = response

    def __enter__(self) -> _FakeStreamResponse:
        return self._response

    def __exit__(self, *args: Any) -> None:
        return None


class _FakeStreamClient:
    routes: dict[str, _FakeStreamResponse] = {}

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    def __enter__(self) -> "_FakeStreamClient":
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def close(self) -> None:
        return None

    def get(self, url: str, headers: Any = None, **kwargs: Any) -> Any:
        raise AssertionError("stream client should not be used for API GET in this test")

    def stream(
        self, method: str, url: str, headers: Any = None, **kwargs: Any
    ) -> _FakeStreamContext:
        assert method == "GET"
        return _FakeStreamContext(_FakeStreamClient.routes[url])


def test_request_follows_redirect_chain_with_single_rate_slot(monkeypatch: MonkeyPatch) -> None:
    _stub_settings(monkeypatch)
    monkeypatch.setattr(prices, "_assert_public_dns", lambda _host: None)
    body = (
        b'<html><script type="application/ld+json">'
        b'{"@type":"Product","offers":{"price":112900000,"priceCurrency":"IRR",'
        b'"availability":"https://schema.org/InStock"}}</script></html>'
    )
    slug = "https://www.technolife.com/product-122293/title"
    _FakeStreamClient.routes = {
        "https://www.technolife.ir/product-122293/": _FakeStreamResponse(
            301, "https://www.technolife.com/product-122293/", b""
        ),
        "https://www.technolife.com/product-122293/": _FakeStreamResponse(
            308, "/product-122293", b""
        ),
        "https://www.technolife.com/product-122293": _FakeStreamResponse(
            301, "https://www.technolife.com/product-122293/a", b""
        ),
        "https://www.technolife.com/product-122293/a": _FakeStreamResponse(307, slug, b""),
        slug: _FakeStreamResponse(200, None, body),
    }
    monkeypatch.setattr(prices.httpx, "Client", _FakeStreamClient)
    calls: list[str] = []
    real_acquire = prices._acquire_slot

    def counting_acquire(rate_key: str, **kwargs: Any) -> None:
        calls.append(rate_key)
        real_acquire(rate_key, **kwargs)

    monkeypatch.setattr(prices, "_acquire_slot", counting_acquire)
    prices._page_cache.clear()
    prices._host_last_request.clear()
    prices._host_blocked_until.clear()
    monkeypatch.setattr(prices, "_robots_allows", lambda _url, **_kwargs: None)
    result = prices.fetch_competitor_price(
        "technolife", "https://www.technolife.ir/product-122293/"
    )
    assert result.amount == Decimal("112900000")
    # Technolife labels Toman values as IRR; the adapter normalises to IRT.
    assert result.currency == "IRT"
    assert result.in_stock is True
    # Four HTTP hops, but only one interval wait: redirects must not each sleep.
    assert calls == ["technolife"]


def test_technolife_out_of_stock_page_is_a_successful_check(
    monkeypatch: MonkeyPatch,
) -> None:
    """The reported URL: no price, but explicitly out of stock on the site."""
    _stub_settings(monkeypatch)
    monkeypatch.setattr(prices, "_assert_public_dns", lambda _host: None)
    out_of_stock_page = (
        b'<html><script type="application/ld+json">'
        b'{"@type":"Product","name":"out of stock product"}'
        b"</script>"
        b'<script id="__NEXT_DATA__" type="application/json">'
        b'{"props":{"pageProps":{"dehydratedState":{"queries":['
        b'{"state":{"data":{"product_info":{"is_available":false}}}}]}}}}'
        b"</script></html>"
    )
    url = (
        "https://www.technolife.com/product-278781/"
        "%D8%A2%D8%A8%D8%B3%D8%B1%D8%AF%DA%A9%D9%86-%D8%A8%D9%84%D8%A7%D9%86%D8%AA%D9%88%D9%86-"
        "%D9%85%D8%AF%D9%84-bak-wd1201"
    )
    _FakeStreamClient.routes = {url: _FakeStreamResponse(200, None, out_of_stock_page)}
    monkeypatch.setattr(prices.httpx, "Client", _FakeStreamClient)
    prices._page_cache.clear()
    prices._host_last_request.clear()
    prices._host_blocked_until.clear()
    monkeypatch.setattr(prices, "_robots_allows", lambda _url, **_kwargs: None)

    result = prices.fetch_competitor_price("technolife", url)
    assert result.amount is None
    assert result.currency is None
    assert result.in_stock is False
    assert result.observed_at is not None


def test_technolife_out_of_stock_row_is_not_an_extraction_error(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    product_id = _product_id(client)
    created = client.post(
        f"/api/v1/products/{product_id}/competitors",
        json={
            "store": "technolife",
            "url": "https://www.technolife.com/product-278781/out-of-stock",
        },
    )
    assert created.status_code == 201, created.text
    listing_id = created.json()["id"]

    monkeypatch.setattr(
        "app.services.competitor_check.fetch_competitor_price",
        lambda _store, _url, **_kwargs: FetchedPrice(None, None, False, datetime.now(UTC)),
    )
    checked = client.post(f"/api/v1/competitors/{listing_id}/check")
    assert checked.status_code == 200, checked.text
    body = checked.json()
    assert body["status"] == "success"
    assert body["last_error"] is None
    assert body["effective_in_stock"] is False
    assert body["effective_price"] is None


def _seed_two_products_with_links(client: TestClient) -> tuple[int, int]:
    login(client)
    first = client.post(
        "/api/v1/products",
        json={"name": "یخچال یک", "sku": "FRIDGE-A", "price": 100000000},
    )
    second = client.post(
        "/api/v1/products",
        json={"name": "یخچال دو", "sku": "FRIDGE-B", "price": 90000000},
    )
    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    first_id = first.json()["id"]
    second_id = second.json()["id"]
    created = client.post(
        f"/api/v1/products/{first_id}/competitors",
        json={"store": "digikala", "url": "https://www.digikala.com/product/dkp-123456/"},
    )
    assert created.status_code == 201, created.text
    created = client.post(
        f"/api/v1/products/{second_id}/competitors",
        json={"store": "technolife", "url": "https://www.technolife.ir/product-122293/"},
    )
    assert created.status_code == 201, created.text
    return first_id, second_id


def _thread_safe_engine(tmp_path: Path) -> Engine:
    """A file-backed copy of the seeded database for the threaded sync tests.

    The shared in-memory StaticPool exposes one DBAPI connection, so worker
    sessions and the progress heartbeat would use it concurrently. A file
    database gives each Session its own connection, like PostgreSQL.
    """
    engine = create_engine(
        f"sqlite+pysqlite:///{tmp_path / 'sync.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    with get_engine().connect() as source, engine.begin() as target:
        for table in Base.metadata.sorted_tables:
            rows = [dict(row._mapping) for row in source.execute(select(table))]
            if rows:
                target.execute(table.insert(), rows)
    return engine


def test_global_sync_refreshes_every_active_link(
    client: TestClient, db_session: Session, monkeypatch: MonkeyPatch
) -> None:
    _seed_two_products_with_links(client)

    def ok_fetch(_store: str, _url: str, **_kwargs: object) -> FetchedPrice:
        return FetchedPrice(Decimal("27000000"), "IRR", True, datetime.now(UTC))

    monkeypatch.setattr("app.services.competitor_check.fetch_competitor_price", ok_fetch)
    result = CompetitorSyncService(db_session).run()
    assert (result.checked, result.updated, result.failed, result.skipped) == (2, 2, 0, 0)

    state = db_session.get(CompetitorSyncState, 1)
    assert state is not None
    assert state.last_checked == 2
    assert state.last_updated == 2
    assert state.last_failed == 0
    assert state.last_success_at is not None
    assert state.last_error is None

    rows = db_session.query(CompetitorListing).all()
    assert len(rows) == 2
    assert all(row.status == "success" for row in rows)
    assert all(row.last_success_at is not None for row in rows)


def test_global_sync_counts_failures_without_aborting(
    client: TestClient, db_session: Session, monkeypatch: MonkeyPatch
) -> None:
    _seed_two_products_with_links(client)

    def flaky_fetch(store: str, _url: str, **_kwargs: object) -> FetchedPrice:
        if store == "digikala":
            return FetchedPrice(Decimal("27000000"), "IRR", True, datetime.now(UTC))
        raise PriceFetchError("blocked", "تست محدودیت")

    monkeypatch.setattr("app.services.competitor_check.fetch_competitor_price", flaky_fetch)
    result = CompetitorSyncService(db_session).run()
    assert (result.checked, result.updated, result.failed) == (2, 1, 1)
    assert result.blocked == 1


def test_global_sync_skips_inactive_links(
    client: TestClient, db_session: Session, monkeypatch: MonkeyPatch
) -> None:
    first_id, _second_id = _seed_two_products_with_links(client)
    listings = client.get(f"/api/v1/products/{first_id}/competitors").json()
    assert len(listings) == 1
    disabled = client.patch(f"/api/v1/competitors/{listings[0]['id']}", json={"is_active": False})
    assert disabled.status_code == 200, disabled.text

    def ok_fetch(_store: str, _url: str, **_kwargs: object) -> FetchedPrice:
        return FetchedPrice(Decimal("27000000"), "IRR", True, datetime.now(UTC))

    monkeypatch.setattr("app.services.competitor_check.fetch_competitor_price", ok_fetch)
    result = CompetitorSyncService(db_session).run()
    assert (result.checked, result.updated, result.skipped) == (1, 1, 1)


def test_global_sync_second_run_while_locked_raises_busy(
    client: TestClient, db_session: Session
) -> None:
    login(client)
    CompetitorSyncService(db_session).acquire()
    with Session(get_engine()) as other:
        with pytest.raises(CompetitorSyncBusyError):
            CompetitorSyncService(other).acquire()


def test_global_sync_endpoints_require_auth(client: TestClient) -> None:
    assert client.get("/api/v1/integrations/competitors/status").status_code == 401
    assert client.post("/api/v1/integrations/competitors/sync").status_code == 401


def test_global_sync_status_reports_idle_counters(client: TestClient) -> None:
    login(client)
    body = client.get("/api/v1/integrations/competitors/status").json()
    assert body["running"] is False
    assert body["last_checked"] == 0
    assert body["last_updated"] == 0


def test_global_sync_endpoint_returns_409_while_locked(client: TestClient) -> None:
    login(client)
    with Session(get_engine()) as s:
        state = s.get(CompetitorSyncState, 1)
        if state is None:
            state = CompetitorSyncState(id=1)
            s.add(state)
        state.lock_until = datetime.now(UTC).replace(year=datetime.now(UTC).year + 1)
        state.running_since = datetime.now(UTC)
        s.commit()
    response = client.post("/api/v1/integrations/competitors/sync")
    assert response.status_code == 409
    body = client.get("/api/v1/integrations/competitors/status").json()
    assert body["running"] is True


def test_scheduled_competitor_sync_runs_when_due(client: TestClient, db_session: Session) -> None:
    result = run_scheduled_competitor_sync(
        session_factory=lambda: Session(get_engine()), interval_minutes=360
    )
    assert result is not None
    assert (result.checked, result.updated, result.failed, result.skipped) == (0, 0, 0, 0)


def test_scheduled_competitor_sync_skips_before_interval_elapses(
    client: TestClient, db_session: Session
) -> None:
    factory = lambda: Session(get_engine())  # noqa: E731
    assert run_scheduled_competitor_sync(session_factory=factory, interval_minutes=360) is not None
    assert run_scheduled_competitor_sync(session_factory=factory, interval_minutes=360) is None


def test_scheduled_competitor_sync_skips_while_locked(
    client: TestClient, db_session: Session
) -> None:
    CompetitorSyncService(db_session).acquire()
    assert (
        run_scheduled_competitor_sync(
            session_factory=lambda: Session(get_engine()), interval_minutes=360
        )
        is None
    )


def test_global_sync_runs_different_stores_concurrently(
    client: TestClient, monkeypatch: MonkeyPatch, tmp_path: Path
) -> None:
    """Workers must overlap across stores, each with its own Session."""
    _seed_two_products_with_links(client)
    engine = _thread_safe_engine(tmp_path)
    # Another test may have left a long-held lock in the shared state row.
    with Session(engine) as state_session:
        state = state_session.get(CompetitorSyncState, 1)
        if state is not None:
            state.lock_until = None
            state.running_since = None
            state_session.commit()
    barrier = threading.Barrier(2, timeout=15)
    seen: list[str] = []

    def blocking_fetch(store: str, _url: str, **_kwargs: object) -> FetchedPrice:
        seen.append(store)
        barrier.wait()  # deadlocks if the two links are checked sequentially
        return FetchedPrice(Decimal("27000000"), "IRR", True, datetime.now(UTC))

    monkeypatch.setattr("app.services.competitor_check.fetch_competitor_price", blocking_fetch)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        result = CompetitorSyncService(session, session_factory=factory).run()
    assert (result.checked, result.updated, result.failed) == (2, 2, 0)
    assert sorted(seen) == ["digikala", "technolife"]

    with Session(engine) as session:
        rows = session.query(CompetitorListing).all()
        assert len(rows) == 2
        assert all(row.status == "success" for row in rows)


def test_blocked_fetch_does_not_throttle_the_next_check(
    client: TestClient, db_session: Session, monkeypatch: MonkeyPatch
) -> None:
    """A local cooldown sends no request, so no check timestamp is recorded."""
    first_id, _second_id = _seed_two_products_with_links(client)
    listing = client.get(f"/api/v1/products/{first_id}/competitors").json()[0]
    listing_id = listing["id"]

    from app.services.competitor import CompetitorService

    monkeypatch.setattr(
        "app.services.competitor_check.fetch_competitor_price",
        lambda _store, _url, **_kwargs: (_ for _ in ()).throw(
            PriceFetchError("blocked", "محدودیت موقت فروشگاه")
        ),
    )
    CompetitorService(db_session).check(listing_id)
    db_session.expire_all()
    row = db_session.get(CompetitorListing, listing_id)
    assert row is not None
    assert row.last_checked_at is None
    assert row.status == "blocked"

    # The next check is allowed immediately because nothing was actually sent.
    monkeypatch.setattr(
        "app.services.competitor_check.fetch_competitor_price",
        lambda _store, _url, **_kwargs: FetchedPrice(
            Decimal("27000000"), "IRR", True, datetime.now(UTC)
        ),
    )
    result = CompetitorService(db_session).check(listing_id)
    assert result.status == "success"


def test_global_sync_runs_two_workers_per_store(
    client: TestClient, monkeypatch: MonkeyPatch, tmp_path: Path
) -> None:
    """Two links of one store run in parallel chunks; other stores too."""
    first_id, second_id = _seed_two_products_with_links(client)
    # Add a second digikala link so that store has two chunks to overlap.
    third = client.post(
        "/api/v1/products",
        json={"name": "یخچال سه", "sku": "FRIDGE-C", "price": 95000000},
    )
    assert third.status_code == 201, third.text
    created = client.post(
        f"/api/v1/products/{third.json()['id']}/competitors",
        json={"store": "digikala", "url": "https://www.digikala.com/product/dkp-654321/"},
    )
    assert created.status_code == 201, created.text
    engine = _thread_safe_engine(tmp_path)

    barrier = threading.Barrier(2, timeout=15)
    seen: list[str] = []
    seen_lock = threading.Lock()

    def tracking_fetch(store: str, _url: str, **_kwargs: object) -> FetchedPrice:
        with seen_lock:
            seen.append(store)
        if store == "digikala":
            # Both digikala chunks must be in flight at the same time.
            barrier.wait()
        return FetchedPrice(Decimal("27000000"), "IRR", True, datetime.now(UTC))

    monkeypatch.setattr("app.services.competitor_check.fetch_competitor_price", tracking_fetch)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        result = CompetitorSyncService(session, session_factory=factory).run()
    assert (result.checked, result.updated, result.failed) == (3, 3, 0)
    assert sorted(seen) == ["digikala", "digikala", "technolife"]


def test_global_sync_skips_links_with_fresh_price(
    client: TestClient, db_session: Session, monkeypatch: MonkeyPatch
) -> None:
    """A repeated bulk refresh must not re-spend slots on fresh prices."""
    first_id, second_id = _seed_two_products_with_links(client)
    first_listing = client.get(f"/api/v1/products/{first_id}/competitors").json()[0]
    fresh_row = db_session.get(CompetitorListing, first_listing["id"])
    assert fresh_row is not None
    fresh_row.last_success_at = datetime.now(UTC)
    fresh_row.status = "success"
    db_session.commit()

    fetched: list[tuple[str, bool]] = []

    def tracking_fetch(
        store: str, _url: str, *, use_cache: bool = True, client: object | None = None
    ) -> FetchedPrice:
        fetched.append((store, use_cache))
        return FetchedPrice(Decimal("27000000"), "IRR", True, datetime.now(UTC))

    monkeypatch.setattr("app.services.competitor_check.fetch_competitor_price", tracking_fetch)
    result = CompetitorSyncService(db_session).run()
    assert (result.checked, result.updated, result.failed, result.skipped) == (1, 1, 0, 1)
    assert fetched == [("technolife", True)]

    # The manual button forces a re-check and skips the short-lived page cache,
    # so the fresh link is fetched again from the store.
    fetched.clear()
    result = CompetitorSyncService(db_session).run(force=True)
    assert (result.checked, result.updated, result.failed, result.skipped) == (2, 2, 0, 0)
    assert sorted(fetched) == [("digikala", False), ("technolife", False)]


def test_scheduled_sync_refreshes_links_older_than_the_interval(
    client: TestClient, db_session: Session, monkeypatch: MonkeyPatch
) -> None:
    """A short configured interval refreshes before the TTL makes prices stale."""
    _seed_two_products_with_links(client)
    old = datetime.now(UTC) - timedelta(hours=2)
    for row in db_session.query(CompetitorListing).all():
        row.last_success_at = old
        row.status = "success"
    db_session.commit()

    fetched: list[str] = []

    def tracking_fetch(store: str, _url: str, **_kwargs: object) -> FetchedPrice:
        fetched.append(store)
        return FetchedPrice(Decimal("27000000"), "IRR", True, datetime.now(UTC))

    monkeypatch.setattr("app.services.competitor_check.fetch_competitor_price", tracking_fetch)
    # Within the 24h TTL but older than the 60-minute sync interval.
    result = CompetitorSyncService(db_session).run(max_age=timedelta(minutes=60))
    assert (result.checked, result.updated, result.failed, result.skipped) == (2, 2, 0, 0)
    assert sorted(fetched) == ["digikala", "technolife"]


def test_sync_status_reports_live_progress(client: TestClient, db_session: Session) -> None:
    login(client)
    service = CompetitorSyncService(db_session)
    acquired_at = service.acquire()
    repo = CompetitorSyncStateRepository(db_session)
    assert repo.heartbeat(
        acquired_at=acquired_at,
        lock_seconds=60,
        total=10,
        done=3,
        updated=2,
        failed=1,
        blocked=1,
    )

    body = client.get("/api/v1/integrations/competitors/status").json()
    assert body["running"] is True
    assert body["running_total"] == 10
    assert body["running_done"] == 3
    assert body["running_updated"] == 2
    assert body["running_failed"] == 1
    assert body["running_blocked"] == 1
    assert body["last_blocked"] == 0
    assert body["last_partial"] is False

    assert repo.release(acquired_at=acquired_at, success=True)
    body = client.get("/api/v1/integrations/competitors/status").json()
    assert body["running"] is False
    assert body["running_total"] is None
    assert body["running_done"] is None
    assert body["running_updated"] is None
    assert body["running_failed"] is None
    assert body["running_blocked"] is None


def test_run_mutations_from_a_lost_lock_are_ignored(
    client: TestClient, db_session: Session
) -> None:
    """A run that outlived its lock must not clobber the next run's state."""
    login(client)
    repo = CompetitorSyncStateRepository(db_session)
    now = datetime.now(UTC)
    assert repo.try_acquire(now=now, lock_seconds=60)
    stranger = now + timedelta(seconds=1)
    assert repo.heartbeat(acquired_at=stranger, lock_seconds=60, done=1) is False
    assert (
        repo.record_result(
            acquired_at=stranger,
            attempted_at=now,
            success_at=now,
            checked=1,
            updated=1,
            failed=0,
            skipped=0,
        )
        is False
    )
    assert repo.release(acquired_at=stranger, success=True) is False

    db_session.expire_all()
    state = repo.get()
    assert state.lock_until is not None
    assert state.running_since is not None

    assert repo.release(acquired_at=now, success=True) is True
    db_session.expire_all()
    assert repo.get().lock_until is None


def test_force_sync_updates_the_same_daily_observation(
    client: TestClient, db_session: Session, monkeypatch: MonkeyPatch
) -> None:
    """Repeated checks on one UTC day update today's row, not the whole history."""
    _seed_two_products_with_links(client)

    def fixed_fetch(_store: str, _url: str, **_kwargs: object) -> FetchedPrice:
        return FetchedPrice(Decimal("27000000"), "IRR", True, datetime.now(UTC))

    monkeypatch.setattr("app.services.competitor_check.fetch_competitor_price", fixed_fetch)
    CompetitorSyncService(db_session).run(force=True)
    CompetitorSyncService(db_session).run(force=True)

    rows = db_session.query(CompetitorPriceObservation).all()
    assert len(rows) == 2  # one per listing, not one per run
    assert {row.price for row in rows} == {Decimal("27000000")}


def test_manual_refresh_checks_the_oldest_links_first(
    client: TestClient, db_session: Session, monkeypatch: MonkeyPatch
) -> None:
    """The most outdated link is fetched first, so a budget stop favours it."""
    _seed_two_products_with_links(client)
    rows = db_session.query(CompetitorListing).all()
    assert {row.store for row in rows} == {"digikala", "technolife"}
    now = datetime.now(UTC)
    for row in rows:
        # The technolife link is a day older than the digikala one.
        row.last_success_at = now - timedelta(days=2 if row.store == "technolife" else 1)
    db_session.commit()

    order: list[str] = []

    def tracking_fetch(store: str, _url: str, **_kwargs: object) -> FetchedPrice:
        order.append(store)
        return FetchedPrice(Decimal("27000000"), "IRR", True, datetime.now(UTC))

    monkeypatch.setattr("app.services.competitor_check.fetch_competitor_price", tracking_fetch)
    CompetitorSyncService(db_session).run(force=True)
    assert order == ["technolife", "digikala"]


def test_manual_time_budget_stops_with_links_left(
    client: TestClient, db_session: Session, monkeypatch: MonkeyPatch
) -> None:
    """A positive budget stops store workers before their next queued link."""
    import queue

    login(client)
    service = CompetitorSyncService(db_session, session_factory=lambda: db_session)
    acquired_at = service.acquire()

    def fake_check_store(
        pending_ids: queue.Queue[int],
        *,
        use_cache: bool,
        on_done: Any,
        stop: Any,
        run_cache: Any = None,
    ) -> dict[int, str]:
        results: dict[int, str] = {}
        while True:
            if stop is not None and stop.is_set():
                break
            try:
                listing_id = pending_ids.get_nowait()
            except queue.Empty:
                break
            time.sleep(0.05)
            results[listing_id] = "success"
            on_done("success")
        return results

    monkeypatch.setattr(service, "_check_store", fake_check_store)
    monkeypatch.setattr("app.services.competitor_sync.PROGRESS_FLUSH_SECONDS", 0.01)
    rows: list[Any] = [SimpleNamespace(id=index, store="digikala") for index in range(8)]
    results, partial = service._check_many(
        rows,
        force=True,
        acquired_at=acquired_at,
        deadline=time.monotonic() + 0.01,
    )
    assert partial is True
    assert 0 < len(results) < len(rows)

    service._state.record_result(
        acquired_at=acquired_at,
        attempted_at=acquired_at,
        success_at=datetime.now(UTC),
        checked=len(results),
        updated=len(results),
        failed=0,
        skipped=len(rows) - len(results),
        partial=partial,
        blocked=0,
    )
    body = client.get("/api/v1/integrations/competitors/status").json()
    assert body["last_partial"] is True
    assert body["last_blocked"] == 0
    service._state.release(acquired_at=acquired_at, success=True)


def test_manual_refresh_has_no_cutoff_when_budget_is_zero(
    client: TestClient, db_session: Session, monkeypatch: MonkeyPatch
) -> None:
    """Budget=0 disables the manual-run deadline so all links finish."""
    _seed_two_products_with_links(client)
    monkeypatch.setattr(
        "app.services.competitor_sync.get_settings",
        lambda: SimpleNamespace(
            competitor_price_ttl_hours=24,
            competitor_manual_budget_seconds=0,
        ),
    )
    seen_deadlines: list[float | None] = []
    service = CompetitorSyncService(db_session)
    original_check_many = service._check_many

    def spy_check_many(
        rows: Any,
        *,
        force: bool = False,
        acquired_at: datetime,
        deadline: float | None = None,
    ) -> Any:
        seen_deadlines.append(deadline)
        return original_check_many(rows, force=force, acquired_at=acquired_at, deadline=deadline)

    monkeypatch.setattr(service, "_check_many", spy_check_many)
    monkeypatch.setattr(
        "app.services.competitor_check.fetch_competitor_price",
        lambda _store, _url, **_kwargs: FetchedPrice(Decimal("27000000"), "IRR", True),
    )
    result = service.run(force=True)
    assert seen_deadlines == [None]
    assert result.checked == 2
    assert service.state().last_partial is False


def test_manual_refresh_deduplicates_digifresh_urls_within_one_run(
    client: TestClient, db_session: Session, monkeypatch: MonkeyPatch
) -> None:
    """Two DigiFresh sizes on the same URL share one fetch per manual run."""
    from app.models.catalog import Product

    login(client)
    p1 = client.post(
        "/api/v1/products",
        json={"name": "فرش 6متری طرح نگین", "sku": "RUG-6", "price": 10000000},
    ).json()
    p2 = client.post(
        "/api/v1/products",
        json={"name": "فرش 12متری طرح نگین", "sku": "RUG-12", "price": 20000000},
    ).json()
    for pid in (p1["id"], p2["id"]):
        product = db_session.get(Product, pid)
        assert product is not None
        product.main_group_name = "فرش ماشینی"
    db_session.commit()
    shared_url = "https://www.digifarsh.com/product/negin-carpet/"
    assert (
        client.post(
            f"/api/v1/products/{p1['id']}/competitors",
            json={"store": "digifresh", "url": shared_url},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/products/{p2['id']}/competitors",
            json={"store": "digifresh", "url": shared_url},
        ).status_code
        == 201
    )

    calls: list[str | None] = []
    sizes = (
        prices.DigifreshSize("فرش 6 متری", Decimal("9000000"), True),
        prices.DigifreshSize("فرش 12 متری", Decimal("18000000"), False),
    )

    def tracking_fetch(
        store: str,
        url: str,
        *,
        size_hint: str | None = None,
        use_cache: bool = True,
        client: object | None = None,
    ) -> FetchedPrice:
        assert store == "digifresh"
        assert url == shared_url
        assert use_cache is False
        calls.append(size_hint)
        return prices.pick_digifresh_price(sizes, size_hint, observed_at=datetime.now(UTC))

    monkeypatch.setattr("app.services.competitor_check.fetch_competitor_price", tracking_fetch)
    result = CompetitorSyncService(db_session).run(force=True)
    assert (result.checked, result.updated, result.failed) == (2, 2, 0)
    assert len(calls) == 1

    first_row = (
        db_session.query(CompetitorListing).filter(CompetitorListing.product_id == p1["id"]).one()
    )
    second_row = (
        db_session.query(CompetitorListing).filter(CompetitorListing.product_id == p2["id"]).one()
    )
    assert first_row.fetched_price == Decimal("9000000")
    assert second_row.fetched_price == Decimal("18000000")

    # A second manual run starts with a fresh RunFetchCache and hits the network again.
    CompetitorSyncService(db_session).run(force=True)
    assert len(calls) == 2


def test_detached_worker_releases_session_during_fetch(
    client: TestClient, monkeypatch: MonkeyPatch, tmp_path: Path
) -> None:
    """Each worker closes its DB session before calling the store."""
    _seed_two_products_with_links(client)
    engine = _thread_safe_engine(tmp_path)
    base_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    thread_local = threading.local()
    observed_during_fetch: list[int] = []
    observed_lock = threading.Lock()

    class TrackingSession:
        def __init__(self) -> None:
            self._inner = base_factory()

        def __enter__(self) -> Session:
            thread_local.open = getattr(thread_local, "open", 0) + 1
            return self._inner.__enter__()

        def __exit__(self, *args: object) -> Any:
            thread_local.open = getattr(thread_local, "open", 0) - 1
            return self._inner.__exit__(*args)  # type: ignore[arg-type]

    def tracking_fetch(_store: str, _url: str, **_kwargs: object) -> FetchedPrice:
        with observed_lock:
            observed_during_fetch.append(getattr(thread_local, "open", 0))
        return FetchedPrice(Decimal("27000000"), "IRR", True, datetime.now(UTC))

    monkeypatch.setattr("app.services.competitor_check.fetch_competitor_price", tracking_fetch)
    with base_factory() as session:
        result = CompetitorSyncService(
            session,
            session_factory=TrackingSession,  # type: ignore[arg-type]
        ).run(force=True)
    assert (result.checked, result.updated, result.failed) == (2, 2, 0)
    assert observed_during_fetch == [0, 0]


def test_redirect_cache_skips_hops_and_invalidates_on_404(monkeypatch: MonkeyPatch) -> None:
    """A resolved canonical URL is reused on the next check and dropped on 404."""
    _stub_settings(monkeypatch)
    monkeypatch.setattr(prices, "_assert_public_dns", lambda _host: None)
    monkeypatch.setattr(prices, "_robots_allows", lambda _url, **_kwargs: None)
    monkeypatch.setattr(prices, "_acquire_slot", lambda _key: None)
    prices._redirect_cache.clear()
    prices._page_cache.clear()

    origin = "https://www.technolife.ir/product-999/"
    slug = "https://www.technolife.com/product-999/slug"
    body = (
        b'<html><script type="application/ld+json">'
        b'{"@type":"Product","offers":{"price":50000000,"priceCurrency":"IRR",'
        b'"availability":"https://schema.org/InStock"}}</script></html>'
    )
    requested: list[str] = []

    class RecordingClient(_FakeStreamClient):
        def stream(
            self, method: str, url: str, headers: Any = None, **kwargs: Any
        ) -> _FakeStreamContext:
            requested.append(url)
            return super().stream(method, url, headers=headers, **kwargs)

    _FakeStreamClient.routes = {
        origin: _FakeStreamResponse(301, slug, b""),
        slug: _FakeStreamResponse(200, None, body),
    }
    monkeypatch.setattr(prices.httpx, "Client", RecordingClient)
    try:
        prices.fetch_competitor_price("technolife", origin, use_cache=False)
        assert requested == [origin, slug]

        requested.clear()
        prices.fetch_competitor_price("technolife", origin, use_cache=False)
        assert requested == [slug]

        # If the cached canonical URL disappears, invalidate it and retry origin.
        new_slug = "https://www.technolife.com/product-999/new-slug"
        _FakeStreamClient.routes = {
            origin: _FakeStreamResponse(301, new_slug, b""),
            slug: _FakeStreamResponse(404, None, b""),
            new_slug: _FakeStreamResponse(200, None, body),
        }
        requested.clear()
        prices.fetch_competitor_price("technolife", origin, use_cache=False)
        assert requested == [slug, origin, new_slug]
        assert prices._redirect_get(origin) == new_slug
    finally:
        prices._redirect_cache.clear()


def test_robots_fetch_is_single_flight_per_host(monkeypatch: MonkeyPatch) -> None:
    """Concurrent workers on a cold cache share one robots.txt fetch."""
    prices._robot_cache.clear()
    prices._robot_locks.clear()
    calls = 0
    calls_lock = threading.Lock()

    def slow_request(_url: str, **_kwargs: Any) -> tuple[int, str, str]:
        nonlocal calls
        with calls_lock:
            calls += 1
        time.sleep(0.05)
        return 200, "User-agent: *\nAllow: /\n", "https://www.technolife.com/robots.txt"

    monkeypatch.setattr(prices, "_request", slow_request)
    threads = [
        threading.Thread(
            target=prices._robots_allows,
            args=("https://www.technolife.com/product-1/",),
        )
        for _ in range(4)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
    try:
        assert calls == 1
    finally:
        prices._robot_cache.clear()
        prices._robot_locks.clear()


def test_run_fetch_cache_is_single_flight_under_concurrency(monkeypatch: MonkeyPatch) -> None:
    """Two simultaneous requests for one URL wait and share one fetch."""
    from app.services.competitor_check import CheckTarget, RunFetchCache, execute_competitor_fetch

    calls = 0
    calls_lock = threading.Lock()

    def slow_fetch(_store: str, _url: str, **_kwargs: Any) -> FetchedPrice:
        nonlocal calls
        with calls_lock:
            calls += 1
        time.sleep(0.05)
        return FetchedPrice(Decimal("123456"), "IRT", True, datetime.now(UTC))

    monkeypatch.setattr("app.services.competitor_check.fetch_competitor_price", slow_fetch)
    cache = RunFetchCache()
    target = CheckTarget(
        store="sofa",
        url="https://sofamobl.com/product/chair/",
        size_hint=None,
        original_size_label=None,
        was_blocked=False,
    )
    outcomes: list[Any] = []
    outcomes_lock = threading.Lock()

    def worker() -> None:
        outcome = execute_competitor_fetch(target, use_cache=False, run_cache=cache)
        with outcomes_lock:
            outcomes.append(outcome)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
    assert calls == 1
    assert len(outcomes) == 4
    assert all(
        isinstance(item, FetchedPrice) and item.amount == Decimal("123456") for item in outcomes
    )


def test_store_interval_scales_from_the_base_setting(monkeypatch: MonkeyPatch) -> None:
    """Digikala is paced faster; the heavy-page stores are paced slower."""
    _stub_settings(monkeypatch, interval=3.0)
    assert prices.store_interval_seconds("digikala") == pytest.approx(2.0)
    assert prices.store_interval_seconds("technolife") == pytest.approx(3.0)
    assert prices.store_interval_seconds("sofa") == pytest.approx(4.0)
    assert prices.store_interval_seconds("digifresh") == pytest.approx(4.0)
    assert prices.store_interval_seconds("other") == pytest.approx(3.0)


def test_store_cooldown_skips_the_fetch_and_sets_blocked(
    client: TestClient, db_session: Session, monkeypatch: MonkeyPatch
) -> None:
    """A cooldown row written by one worker parks the store everywhere."""
    from app.repositories.competitor import CompetitorRepository
    from app.services.competitor import CompetitorService

    first_id, _second_id = _seed_two_products_with_links(client)
    listing = client.get(f"/api/v1/products/{first_id}/competitors").json()[0]
    listing_id = listing["id"]
    CompetitorRepository(db_session).set_store_cooldown(
        "digikala", datetime.now(UTC) + timedelta(hours=1)
    )
    db_session.commit()

    calls: list[str] = []

    def unexpected_fetch(store: str, _url: str, **_kwargs: object) -> FetchedPrice:
        calls.append(store)
        return FetchedPrice(Decimal("27000000"), "IRR", True, datetime.now(UTC))

    monkeypatch.setattr("app.services.competitor_check.fetch_competitor_price", unexpected_fetch)
    result = CompetitorService(db_session).check(listing_id)
    assert result.status == "blocked"
    assert calls == []


def test_triggered_store_block_is_persisted_for_other_workers(
    client: TestClient, db_session: Session, monkeypatch: MonkeyPatch
) -> None:
    """The call that sees 429/403 writes the shared cooldown row."""
    from app.integrations import competitor_prices as prices
    from app.repositories.competitor import CompetitorRepository
    from app.services.competitor import CompetitorService

    prices._host_blocked_until.clear()
    prices._host_last_request.clear()
    first_id, _second_id = _seed_two_products_with_links(client)
    listing = client.get(f"/api/v1/products/{first_id}/competitors").json()[0]
    listing_id = listing["id"]

    def rate_limited(_store: str, _url: str, **_kwargs: object) -> FetchedPrice:
        prices._mark_blocked("digikala")
        raise PriceFetchError("blocked", "فروشگاه درخواست را محدود کرد (HTTP 429)")

    monkeypatch.setattr("app.services.competitor_check.fetch_competitor_price", rate_limited)
    try:
        result = CompetitorService(db_session).check(listing_id)
        assert result.status == "blocked"
        db_session.expire_all()
        until = CompetitorRepository(db_session).store_cooldown("digikala")
        assert until is not None
        if until.tzinfo is None:
            until = until.replace(tzinfo=UTC)
        assert until > datetime.now(UTC) + timedelta(hours=5)
    finally:
        prices._host_blocked_until.clear()
