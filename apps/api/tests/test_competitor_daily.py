"""Furniture/carpet links, daily price history, and per-product price bounds."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from pytest import MonkeyPatch
from sqlalchemy.orm import Session

from app.core.database import get_engine
from app.integrations import competitor_prices as prices
from app.integrations.competitor_prices import FetchedPrice
from app.models import CompetitorPriceObservation, Product
from tests.helpers import login


def _group_product_id(
    client: TestClient,
    group: str,
    *,
    pricing_mode: str = "similar_product",
    name: str | None = None,
) -> int:
    login(client)
    with Session(get_engine()) as session:
        product = Product(
            name=name or f"کالای {group}",
            sku=f"GROUP-{group}",
            price=1_000_000,
            stock=1,
            main_group_name=group,
            # Tracking links (Sofa/DigiFresh) require the similar-product mode;
            # the catalog section alone no longer selects the formula.
            pricing_mode=pricing_mode,
            is_active=True,
        )
        session.add(product)
        session.commit()
        return product.id


def _create_link(client: TestClient, product_id: int, store: str, url: str) -> int:
    response = client.post(
        f"/api/v1/products/{product_id}/competitors",
        json={"store": store, "url": url},
    )
    assert response.status_code == 201, response.text
    return int(response.json()["id"])


@pytest.mark.parametrize(
    ("group", "store", "url"),
    [
        ("مبلمان راحتی", "sofa", "https://sofamobl.com/product/carloos-sofa-manya/"),
        ("فرش ماشینی", "digifresh", "https://digifarsh.com/product/test-carpet/"),
    ],
)
def test_group_specific_links_are_accepted(
    client: TestClient, group: str, store: str, url: str
) -> None:
    product_id = _group_product_id(client, group)
    _create_link(client, product_id, store, url)


@pytest.mark.parametrize(("group", "store"), [("مبلمان راحتی", "digikala"), ("فرش", "sofa")])
def test_links_for_the_wrong_group_are_rejected(client: TestClient, group: str, store: str) -> None:
    login(client)
    product_id = _group_product_id(client, group)
    response = client.post(
        f"/api/v1/products/{product_id}/competitors",
        json={"store": store, "url": "https://www.digikala.com/product/dkp-123456/"},
    )
    assert response.status_code == 422


@pytest.mark.parametrize("mode", ["exact_competitor", "similar_product"])
def test_link_stores_follow_category_not_pricing_mode(client: TestClient, mode: str) -> None:
    """A carpet accepts only DigiFresh in every pricing mode."""
    product_id = _group_product_id(client, "فرش ماشینی", pricing_mode=mode)
    allowed = client.post(
        f"/api/v1/products/{product_id}/competitors",
        json={"store": "digifresh", "url": "https://digifarsh.com/product/test-carpet/"},
    )
    assert allowed.status_code == 201, allowed.text
    for store, url in (
        ("digikala", "https://www.digikala.com/product/dkp-123456/"),
        ("technolife", "https://www.technolife.ir/product/x"),
        ("sofa", "https://sofamobl.com/product/carloos-sofa-manya/"),
        ("other", "https://example.com/product/123"),
    ):
        rejected = client.post(
            f"/api/v1/products/{product_id}/competitors",
            json={"store": store, "url": url},
        )
        assert rejected.status_code == 422
        assert "برای این دسته فقط لینک" in rejected.json()["error"]["message"]


def test_daily_change_compares_with_previous_day(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    product_id = _group_product_id(client, "مبلمان راحتی")
    listing_id = _create_link(
        client,
        product_id,
        "sofa",
        "https://sofamobl.com/product/carloos-sofa-manya/",
    )

    def fake_fetch(_store: str, _url: str, **_kwargs: object) -> FetchedPrice:
        return FetchedPrice(Decimal("100000000"), "IRT", True, datetime.now(UTC))

    monkeypatch.setattr("app.services.competitor_check.fetch_competitor_price", fake_fetch)
    checked = client.post(f"/api/v1/competitors/{listing_id}/check")
    assert checked.status_code == 200, checked.text

    with Session(get_engine()) as session:
        # An extra same-day row must be skipped when finding the previous day.
        session.add(
            CompetitorPriceObservation(
                listing_id=listing_id,
                price=Decimal("90000000"),
                currency="IRT",
                in_stock=True,
                observed_at=datetime.now(UTC) - timedelta(hours=1),
            )
        )
        session.add(
            CompetitorPriceObservation(
                listing_id=listing_id,
                price=Decimal("80000000"),
                currency="IRT",
                in_stock=True,
                observed_at=datetime.now(UTC) - timedelta(days=1),
            )
        )
        session.commit()

    listings = client.get(f"/api/v1/products/{product_id}/competitors").json()
    assert len(listings) == 1
    assert listings[0]["price_change_percent"] == 25.0
    assert listings[0]["previous_price"] == 80000000
    assert listings[0]["previous_currency"] == "IRT"

    products = client.get("/api/v1/products", params={"top_group": "مبلمان"}).json()
    price = products["items"][0]["competitor_prices"][0]
    assert price["price_change_percent"] == 25.0


def test_price_bounds_round_trip_and_validation(client: TestClient) -> None:
    login(client)
    created = client.post(
        "/api/v1/products",
        json={"name": "کالای بازه", "sku": "BOUND-1", "price": 1_000_000},
    )
    product_id = created.json()["id"]

    updated = client.patch(
        f"/api/v1/products/{product_id}/price-bounds",
        json={"allowed_decrease_percent": 5, "allowed_increase_percent": 10},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["allowed_decrease_percent"] == 5
    assert updated.json()["allowed_increase_percent"] == 10

    listed = client.get("/api/v1/products", params={"q": "BOUND-1"}).json()
    assert listed["items"][0]["allowed_decrease_percent"] == 5
    assert listed["items"][0]["allowed_increase_percent"] == 10

    cleared = client.patch(
        f"/api/v1/products/{product_id}/price-bounds",
        json={"allowed_decrease_percent": None, "allowed_increase_percent": None},
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["allowed_decrease_percent"] is None

    invalid = client.patch(
        f"/api/v1/products/{product_id}/price-bounds",
        json={"allowed_decrease_percent": 101},
    )
    assert invalid.status_code == 422

    missing = client.patch(
        "/api/v1/products/999999/price-bounds",
        json={"allowed_decrease_percent": 5},
    )
    assert missing.status_code == 404


def test_digifresh_aggregate_low_price_is_toman() -> None:
    html = (
        '<html><script type="application/ld+json">'
        '{"@type":"Product","offers":{"@type":"AggregateOffer",'
        '"priceCurrency":"IRR","lowPrice":"7615100",'
        '"availability":"https://schema.org/InStock"}}'
        "</script></html>"
    )
    assert prices._parse_digifresh(html) == FetchedPrice(Decimal("7615100"), "IRT", True)


_DIGIFRESH_SIZES_HTML = """
<html><head><script type="application/ld+json">
{"@type":"Product","offers":{"@type":"AggregateOffer","priceCurrency":"IRR",
"lowPrice":"8650000","availability":"https://schema.org/InStock"}}
</script></head><body>
<label class="color " data-club-point="46780000">
<input name="variation_id" type="radio"><span class="color_name">فرش 12 متری</span></label>
<label class="color active" data-club-point="25040000">
<input name="variation_id" type="radio" checked>
<span class="color_name">فرش 6 متری</span></label>
<label class="color " data-club-point="3460000">
<input name="variation_id" type="radio">
<span class="color_name">پادری (0.80 * 0.50)</span></label>
</body></html>
"""


@pytest.mark.parametrize(
    ("hint", "expected"),
    [
        ("12متری لاکی 771010", Decimal("46780000")),
        # Catalog names use Persian digits; the selector uses Latin ones.
        ("۶متری لاکی 771010", Decimal("25040000")),
        ("پادری لاکی 771010", Decimal("3460000")),
        # No recognisable size falls back to the page's selected option.
        (None, Decimal("25040000")),
    ],
)
def test_digifresh_price_follows_product_size(hint: str | None, expected: Decimal) -> None:
    result = prices._parse_digifresh(_DIGIFRESH_SIZES_HTML, hint)
    assert result is not None
    assert (result.amount, result.currency, result.in_stock) == (expected, "IRT", True)
    # Every option is exposed so the panel can offer a size selector.
    assert [option.label for option in result.sizes] == [
        "فرش 12 متری",
        "فرش 6 متری",
        "پادری (0.80 * 0.50)",
    ]


def test_digifresh_discounted_label_returns_discounted_price() -> None:
    # data-club-point is the discounted selling price WooCommerce publishes for
    # the size; data-regular-price is the pre-discount price.
    html = (
        '<label class="color active" data-club-point="25040000" '
        'data-regular-price="27000000">'
        '<input type="radio" checked><span class="color_name">فرش 6 متری</span></label>'
    )
    result = prices._parse_digifresh(html, "۶متری")
    assert result is not None
    assert result.amount == Decimal("25040000")
    assert result.sizes[0].amount == Decimal("25040000")


def test_digifresh_non_discounted_label_keeps_club_point() -> None:
    html = (
        '<label class="color active" data-club-point="25040000">'
        '<input type="radio" checked><span class="color_name">فرش 6 متری</span></label>'
    )
    result = prices._parse_digifresh(html, "۶متری")
    assert result is not None
    assert result.amount == Decimal("25040000")


def test_digifresh_unknown_size_falls_back_to_the_page_default() -> None:
    # A name with a size this page does not offer still exposes every option,
    # so the panel's selector can correct it instead of blocking the link.
    result = prices._parse_digifresh(_DIGIFRESH_SIZES_HTML, "15متری لاکی 771010")
    assert result is not None
    assert result.amount == Decimal("25040000")
    assert len(result.sizes) == 3


def test_digifresh_check_passes_the_product_name_as_size_hint(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    product_id = _group_product_id(client, "فرش ماشینی", name="12متری لاکی 700شانه کد 771010")
    listing_id = _create_link(
        client,
        product_id,
        "digifresh",
        "https://digifarsh.com/product/lacquered-771010/",
    )
    captured: dict[str, str | None] = {}

    def fake_fetch(
        _store: str, _url: str, *, size_hint: str | None = None, **_kwargs: object
    ) -> FetchedPrice:
        captured["size_hint"] = size_hint
        return FetchedPrice(Decimal("46780000"), "IRT", True, datetime.now(UTC))

    monkeypatch.setattr("app.services.competitor_check.fetch_competitor_price", fake_fetch)
    checked = client.post(f"/api/v1/competitors/{listing_id}/check")
    assert checked.status_code == 200, checked.text
    assert captured["size_hint"] == "12متری لاکی 700شانه کد 771010"
    assert checked.json()["fetched_price"] == 46780000


_DIGIFRESH_OPTIONS = (
    prices.DigifreshSize("فرش 12 متری", Decimal("46780000"), False),
    prices.DigifreshSize("فرش 6 متری", Decimal("25040000"), True),
)


def _size_option_fetch(
    _store: str, _url: str, *, size_hint: str | None = None, **_kwargs: object
) -> FetchedPrice:
    token = prices._size_token(size_hint) if size_hint else None
    chosen = next(
        (item for item in _DIGIFRESH_OPTIONS if prices._size_token(item.label) == token),
        _DIGIFRESH_OPTIONS[1],
    )
    return FetchedPrice(
        chosen.amount,
        "IRT",
        True,
        datetime.now(UTC),
        sizes=_DIGIFRESH_OPTIONS,
    )


def test_digifresh_size_selection_controls_the_price(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    product_id = _group_product_id(client, "فرش ماشینی", name="12متری لاکی 700شانه")
    listing_id = _create_link(
        client,
        product_id,
        "digifresh",
        "https://digifarsh.com/product/lacquered-771010/",
    )
    monkeypatch.setattr("app.services.competitor_check.fetch_competitor_price", _size_option_fetch)

    # No stored size: the product name picks the 12-metre option.
    first = client.post(f"/api/v1/competitors/{listing_id}/check").json()
    assert first["fetched_price"] == 46780000
    assert [option["label"] for option in first["size_options"]] == [
        "فرش 12 متری",
        "فرش 6 متری",
    ]

    # The panel's choice wins and resets the previous size's price series.
    saved = client.patch(
        f"/api/v1/competitors/{listing_id}", json={"size_label": "فرش 6 متری"}
    ).json()
    assert saved["size_label"] == "فرش 6 متری"
    assert saved["fetched_price"] is None

    checked = client.post(f"/api/v1/competitors/{listing_id}/check").json()
    assert checked["fetched_price"] == 25040000
    assert checked["size_label"] == "فرش 6 متری"


def test_size_label_is_rejected_for_non_digifresh(client: TestClient) -> None:
    product_id = _group_product_id(client, "مبلمان راحتی")
    listing_id = _create_link(
        client,
        product_id,
        "sofa",
        "https://sofamobl.com/product/carloos-sofa-manya/",
    )
    response = client.patch(f"/api/v1/competitors/{listing_id}", json={"size_label": "فرش 6 متری"})
    assert response.status_code == 422
    assert "دیجی‌فرش" in response.json()["error"]["message"]
