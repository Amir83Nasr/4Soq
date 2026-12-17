"""Parsina integration — client contract, sync rules, endpoints (mocked HTTP)."""

import csv
import json
import logging
from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import ParsinaSettings, get_parsina_settings, get_settings
from app.core.database import get_engine
from app.integrations.parsina import (
    ParsinaAuthError,
    ParsinaClient,
    ParsinaNetworkError,
    ParsinaResponseError,
    field,
    invoice_details_many,
    parse_commodity,
    unit_titles_from_rows,
)
from app.models import Product, SaleType
from app.models.parsina import ParsinaSyncState
from app.repositories import SyncStateRepository
from app.repositories.sync import _acquired_by_us
from app.services.sync import (
    ProductSyncService,
    SyncBusyError,
    SyncNotConfiguredError,
    run_scheduled_sync,
)
from tests.helpers import login, login_as

SETTINGS = ParsinaSettings(
    parsina_base_url="http://parsina.test/Api/V1",
    parsina_username="u",
    parsina_password="p",
    parsina_org_id=1,
    parsina_year=1400,
    parsina_timeout_seconds=2,
)


def _goods(*rows: dict[str, Any], total: int | None = None) -> dict[str, Any]:
    return {
        "isSuccess": True,
        "statusCode": "Success",
        "message": None,
        "data": list(rows),
        "total": len(rows) if total is None else total,
    }


def _good(good_id: int, code: str, name: str, sale: Any = 1000, remain: Any = 3) -> dict[str, Any]:
    return {
        "goodId": good_id,
        "goodCode": code,
        "goodName": name,
        "mainGroup": 1,
        "subGroup": 2,
        "mainGroupName": "گروه اصلی",
        "subGroupName": "زیرگروه",
        "countUnit": 7,
        "weight": 1.5,
        "khas": False,
        "salePackPrice": 0,
        "saleBoxPrice": 0,
        "usePrice": 0,
        "discount": 0,
        "extra": 0,
        "numberInBox": 0,
        "numberInPack": 0,
        "buyPrice": 900,
        "salePrice": sale,
        "remain": remain,
        "wareRemain": None,
    }


class FakeParsina:
    """MockTransport handler with token rotation + request log."""

    def __init__(
        self,
        goods: list[dict[str, Any]] | dict[str, Any],
        *,
        expire_first: bool = False,
        sale_types: list[dict[str, Any]] | None = None,
    ):
        self.goods = goods
        self.expire_first = expire_first
        self.sale_types = sale_types
        self.requests: list[httpx.Request] = []
        self.auth_calls = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path.endswith("/Account"):
            self.auth_calls += 1
            return httpx.Response(
                200,
                json={
                    "access_token": f"token-{self.auth_calls}",
                    "expires_in": 28799,
                    "userName": "admin",
                },
            )
        if self.expire_first and request.headers.get("Authorization") == "Bearer token-1":
            return httpx.Response(401, json={"isSuccess": False, "message": "expired"})
        if request.url.path.endswith("/UnitCount/BaseInfo"):
            return httpx.Response(
                200,
                json={"isSuccess": True, "data": [{"id": 7, "Title": "عدد"}], "total": 1},
            )
        if request.url.path.endswith("/BaseInfo/SaleTypes"):
            rows = self.sale_types or []
            return httpx.Response(
                200,
                json={"isSuccess": True, "data": rows, "total": len(rows)},
            )
        if "LoadByFilter" in request.url.path:
            return httpx.Response(200, json=self.goods)
        return httpx.Response(200, json=self.goods)


def _service(session: Session, fake: FakeParsina) -> ProductSyncService:
    return ProductSyncService(session, settings=SETTINGS, transport=httpx.MockTransport(fake))


@pytest.fixture()
def session(client: TestClient) -> Iterator[Session]:
    """Depends on `client` so the in-memory schema exists before use."""
    with Session(get_engine()) as s:
        yield s


# ── CLIENT ───────────────────────────────────────────────────


def test_client_sends_bearer_and_parses_envelope() -> None:
    fake = FakeParsina(_goods(_good(1, "A-1", "کالا")))
    with ParsinaClient(SETTINGS, transport=httpx.MockTransport(fake)) as client:
        rows, total = client.commodities()
    assert total == 1
    assert rows[0]["goodId"] == 1
    assert fake.auth_calls == 1
    assert fake.requests[-1].headers["Authorization"] == "Bearer token-1"


def test_client_cache_avoids_repeated_get_requests() -> None:
    fake = FakeParsina(_goods(), sale_types=[{"id": 1, "code": 1, "title": "نقدی"}])
    with ParsinaClient(
        SETTINGS,
        transport=httpx.MockTransport(fake),
        cache_ttl_seconds=60,
    ) as client:
        assert client.sale_types()[0].title == "نقدی"
        requests_before = len(fake.requests)
        assert client.sale_types()[0].title == "نقدی"
        assert len(fake.requests) == requests_before


def test_invoice_details_many_preserves_order_and_skips_failures() -> None:
    class Stub:
        def invoice_details(self, *, kind: str, invoice_id: int) -> list[dict[str, Any]]:
            if invoice_id == 2:
                raise ParsinaNetworkError("down")
            return [{"id": invoice_id, "kind": kind}]

    rows = invoice_details_many(
        cast("ParsinaClient", Stub()),
        kind="sale",
        invoice_ids=[1, None, 2, 3],
        max_workers=2,
    )
    assert rows == [
        [{"id": 1, "kind": "sale"}],
        None,
        None,
        [{"id": 3, "kind": "sale"}],
    ]


def test_client_parses_sale_types() -> None:
    fake = FakeParsina(
        _goods(),
        sale_types=[
            {"id": 1, "code": 1, "title": "نقدی"},
            {"id": 7, "code": 3, "title": "9 ماهه"},
        ],
    )
    with ParsinaClient(SETTINGS, transport=httpx.MockTransport(fake)) as client:
        rows = client.sale_types()
    assert [(row.id, row.code, row.title) for row in rows] == [
        (1, 1, "نقدی"),
        (7, 3, "9 ماهه"),
    ]


def test_sync_uses_cash_sale_type_and_stores_reference_rows(session: Session) -> None:
    fake = FakeParsina(
        _goods(_good(1, "A-1", "یک")),
        sale_types=[{"id": 1, "code": 1, "Title": "نقدی"}],
    )
    ProductSyncService(session, settings=SETTINGS, transport=httpx.MockTransport(fake)).run()

    product = session.execute(select(Product).where(Product.external_id == 1)).scalar_one()
    assert product.sale_type_id == 1
    assert any(req.url.params.get("Saletype") == "1" for req in fake.requests)
    stored = session.execute(select(SaleType)).scalars().all()
    assert [(row.id, row.title) for row in stored] == [(1, "نقدی")]


def test_sale_types_endpoint_lists_reference_rows(client: TestClient, session: Session) -> None:
    login(client)
    session.add(
        SaleType(
            id=1,
            code=1,
            title="نقدی",
            prepayment_percent=30,
            installment_count=6,
            synced_at=datetime.now(UTC),
        )
    )
    session.commit()

    response = client.get("/api/v1/sale-types")
    assert response.status_code == 200
    assert response.json() == [
        {
            "id": 1,
            "code": 1,
            "title": "نقدی",
            "prepayment_percent": 30,
            "installment_count": 6,
            "is_active": True,
            "description": None,
        }
    ]


def test_sale_type_plan_update_is_partial_and_admin_only(
    client: TestClient, session: Session
) -> None:
    login(client)
    session.add(SaleType(id=8, code=4, title="6 ماهه", synced_at=datetime.now(UTC)))
    session.commit()

    response = client.patch(
        "/api/v1/sale-types/8",
        json={
            "prepayment_percent": 20,
            "installment_count": 6,
            "is_active": False,
            "description": "طرح ویژه فروش زمستان",
        },
    )
    assert response.status_code == 200
    assert response.json()["prepayment_percent"] == 20
    assert response.json()["installment_count"] == 6
    assert response.json()["is_active"] is False
    assert response.json()["description"] == "طرح ویژه فروش زمستان"

    # Omitted fields keep their current value.
    response = client.patch("/api/v1/sale-types/8", json={"installment_count": 9})
    assert response.status_code == 200
    assert response.json()["prepayment_percent"] == 20
    assert response.json()["installment_count"] == 9
    assert response.json()["is_active"] is False
    assert response.json()["description"] == "طرح ویژه فروش زمستان"

    assert client.patch("/api/v1/sale-types/999", json={"is_active": False}).status_code == 404


def test_sale_type_plan_update_forbidden_for_viewer(client: TestClient, session: Session) -> None:
    login(client)
    created = client.post(
        "/api/v1/users",
        json={"username": "plans-viewer", "password": "viewer-pass-123", "role": "viewer"},
    )
    assert created.status_code == 201, created.text
    session.add(SaleType(id=1, code=1, title="نقدی", synced_at=datetime.now(UTC)))
    session.commit()

    login_as(client, "plans-viewer", "viewer-pass-123")
    assert client.patch("/api/v1/sale-types/1", json={"is_active": False}).status_code == 403


def test_sync_preserves_local_plan_settings(session: Session) -> None:
    session.add(
        SaleType(
            id=1,
            code=1,
            title="نقدی",
            prepayment_percent=25,
            installment_count=4,
            is_active=False,
            description="طرح آزمایشی",
            synced_at=datetime.now(UTC),
        )
    )
    # A stale reference row (e.g. the same plan saved under an older id).
    session.add(SaleType(id=3, code=3, title="۹ ماهه", synced_at=datetime.now(UTC)))
    session.commit()
    fake = FakeParsina(
        _goods(_good(1, "A-1", "یک")),
        sale_types=[{"id": 1, "code": 1, "Title": "نقدی"}],
    )
    ProductSyncService(session, settings=SETTINGS, transport=httpx.MockTransport(fake)).run()

    stored = session.execute(select(SaleType).where(SaleType.id == 1)).scalar_one()
    assert stored.title == "نقدی"
    assert (stored.prepayment_percent, stored.installment_count, stored.is_active) == (25, 4, False)
    assert stored.description == "طرح آزمایشی"
    # The source set is authoritative, so the unreported row is gone.
    assert session.get(SaleType, 3) is None


def test_client_refreshes_token_once_on_401() -> None:
    fake = FakeParsina(_goods(_good(1, "A-1", "کالا")), expire_first=True)
    with ParsinaClient(SETTINGS, transport=httpx.MockTransport(fake)) as client:
        rows, _ = client.commodities()
    assert rows[0]["goodId"] == 1
    assert fake.auth_calls == 2


def test_client_rejects_failed_envelope() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/Account"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 100})
        return httpx.Response(200, json={"isSuccess": False, "message": "خطا"})

    with ParsinaClient(SETTINGS, transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ParsinaResponseError):
            client.commodities()


def test_client_maps_network_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.integrations.parsina.TRANSIENT_REQUEST_BACKOFF_SECONDS", 0)
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        raise httpx.ConnectError("boom", request=request)

    with ParsinaClient(SETTINGS, transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ParsinaNetworkError):
            client.commodities()
    # One auth attempt, retried up to the configured limit — never infinite.
    assert calls["count"] == 3


def test_client_retries_timeout_limited_times(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.integrations.parsina.TRANSIENT_REQUEST_BACKOFF_SECONDS", 0)
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        raise httpx.ReadTimeout("slow", request=request)

    with ParsinaClient(SETTINGS, transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ParsinaNetworkError, match="timeout"):
            client.commodities()
    assert calls["count"] == 3


def test_client_refuses_unconfigured_settings() -> None:
    with pytest.raises(ParsinaAuthError):
        ParsinaClient(ParsinaSettings())


def test_client_maps_unit_ids_to_titles_regardless_of_key_case() -> None:
    """The units endpoint mixes PascalCase and camelCase keys."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/Account"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 100})
        return httpx.Response(
            200,
            json={
                "isSuccess": True,
                "data": [{"Id": 4, "Title": "عدد"}, {"unit_id": "1", "title": "تخته"}],
                "total": 2,
            },
        )

    with ParsinaClient(SETTINGS, transport=httpx.MockTransport(handler)) as client:
        assert client.units() == {4: "عدد", 1: "تخته"}


_UNITS_FIXTURE = Path(__file__).parents[3] / "data" / "units.json"


@pytest.mark.skipif(not _UNITS_FIXTURE.exists(), reason="local Parsina units fixture not present")
def test_units_envelope_from_saved_export_maps_every_id_to_title() -> None:
    """`units.json` is the exact payload Parsina returns in production."""
    envelope = json.loads(_UNITS_FIXTURE.read_text())
    assert envelope["endpoint"] == "/BaseInfo/UnitCount"
    titles = unit_titles_from_rows(envelope["data"])
    assert len(titles) == envelope["total"]
    assert titles[8] == "عدد"
    assert titles[42] == "متر"


def test_client_reads_units_wrapped_in_a_data_object() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/Account"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 100})
        return httpx.Response(
            200,
            json={"isSuccess": True, "data": {"items": [{"id": 2, "Title": "ست"}]}},
        )

    with ParsinaClient(SETTINGS, transport=httpx.MockTransport(handler)) as client:
        assert client.units() == {2: "ست"}


def test_parse_commodity_requires_stable_identity() -> None:
    assert parse_commodity({}) is None
    assert parse_commodity({"goodId": 0, "goodName": "x"}) is None
    assert parse_commodity({"goodId": 5}) is None
    row = parse_commodity(_good(5, "K-5", "کالا"))
    assert row is not None
    assert row.good_id == 5
    assert row.sale_price == Decimal("1000")
    assert row.good_code == "K-5"


# ── SYNC ─────────────────────────────────────────────────────


def test_sync_inserts_then_updates_without_duplicates(session: Session) -> None:
    fake = FakeParsina(_goods(_good(1, "A-1", "کالا یک"), _good(2, "A-2", "کالا دو")))
    first = _service(session, fake).run()
    assert (first.created, first.updated, first.processed) == (2, 0, 2)
    second = _service(session, fake).run()
    assert (second.created, second.updated, second.processed) == (0, 2, 2)
    products = session.execute(select(Product)).scalars().all()
    assert len(products) == 2
    assert {p.external_id for p in products} == {1, 2}
    assert products[0].unit_name in {"عدد", None}
    assert all(p.synced_at is not None for p in products)


def test_sync_converts_all_parsina_prices_from_rials_to_toman(session: Session) -> None:
    good = _good(1, "A-1", "کالا", sale=26316000, remain=3)
    good.update(
        {
            "buyPrice": 21053000,
            "salePackPrice": 26316000,
            "saleBoxPrice": 27455000,
            "usePrice": 28500001,
        }
    )
    _service(session, FakeParsina(_goods(good))).run()

    product = session.execute(select(Product)).scalar_one()
    assert product.price == Decimal("2631600")
    assert product.buy_price == Decimal("2105300")
    assert product.sale_pack_price == Decimal("2631600")
    assert product.sale_box_price == Decimal("2745500")
    assert product.use_price == Decimal("2850000.1")
    # Non-price values must not be rescaled.
    assert product.stock == Decimal("3")
    assert product.weight == Decimal("1.5")


def test_sync_keeps_parsina_percentages_unconverted(session: Session) -> None:
    """Parsina discount/extra are percentages, not Rial amounts.

    `extra` is also the value-added tax, so it scales the stored price while
    remaining stored as the untouched percentage.
    """
    good = _good(1, "A-1", "کالا", sale=26316000)
    good.update({"discount": 12.5, "extra": 3})
    _service(session, FakeParsina(_goods(good))).run()

    product = session.execute(select(Product)).scalar_one()
    assert product.discount == Decimal("12.5")
    assert product.extra == Decimal("3")
    # 26,316,000 Rial × 1.03 ÷ 10 = 2,710,548 Toman.
    assert product.price == Decimal("2710548")
    assert product.price_without_vat == Decimal("2631600")


def test_sync_applies_value_added_percent_to_the_retail_price(session: Session) -> None:
    good = _good(1, "A-1", "کالا", sale=1_000_000)
    good["extra"] = 10
    _service(session, FakeParsina(_goods(good))).run()

    product = session.execute(select(Product)).scalar_one()
    # 1,000,000 Rial × 1.10 ÷ 10 = 110,000 Toman.
    assert product.price == Decimal("110000")
    assert product.price_without_vat == Decimal("100000")
    assert product.vat_percent == Decimal("10")


def test_sync_leaves_price_untouched_without_value_added_percent(session: Session) -> None:
    zero = _good(1, "A-1", "بدون ارزش افزوده", sale=1_000_000)
    zero["extra"] = 0
    missing = _good(2, "A-2", "بدون درصد", sale=2_000_000)
    missing["extra"] = None
    _service(session, FakeParsina(_goods(zero, missing))).run()

    products = {p.external_id: p for p in session.execute(select(Product)).scalars().all()}
    assert products[1].price == Decimal("100000")
    assert products[1].price_without_vat == Decimal("100000")
    assert products[1].vat_percent == Decimal("0")
    assert products[2].price == Decimal("200000")
    assert products[2].price_without_vat == Decimal("200000")
    assert products[2].vat_percent == Decimal("0")


def test_sync_keeps_missing_and_zero_prices_without_rescaling(session: Session) -> None:
    good = _good(1, "A-1", "کالا", sale=0, remain=3)
    good["buyPrice"] = None
    good["usePrice"] = ""
    _service(session, FakeParsina(_goods(good))).run()

    product = session.execute(select(Product)).scalar_one()
    assert product.price == Decimal("0")
    assert product.buy_price is None
    assert product.use_price is None


def test_sync_rejects_short_listing_and_keeps_previous_data(session: Session) -> None:
    good = _good(1, "A-1", "کالا")
    _service(session, FakeParsina(_goods(good))).run()
    broken = FakeParsina(_goods(good, total=5))
    with pytest.raises(ParsinaResponseError):
        _service(session, broken).run()
    products = session.execute(select(Product)).scalars().all()
    assert len(products) == 1 and products[0].is_active
    state = SyncStateRepository(session).get()
    assert state.last_success_at is not None
    assert state.last_error is not None


def test_sync_rejects_payload_without_valid_ids(session: Session) -> None:
    fake = FakeParsina(_goods({"goodName": "بدون شناسه"}, {"goodId": 0, "goodName": "صفر"}))
    with pytest.raises(ParsinaResponseError):
        _service(session, fake).run()
    assert session.execute(select(Product)).scalars().all() == []


def test_sync_failure_leaves_no_partial_db_changes(session: Session) -> None:
    # Establish a successful baseline.
    _service(session, FakeParsina(_goods(_good(1, "A-1", "قدیم", sale=1000)))).run()
    state_before = SyncStateRepository(session).get()
    assert state_before.last_success_at is not None

    class Boom(Exception):
        pass

    calls = {"n": 0}

    def boom_assign(
        self: ProductSyncService, product: Product, row: Any, units: dict[int, str]
    ) -> None:
        calls["n"] += 1
        if calls["n"] == 2:
            raise Boom("mid-apply")
        # apply first row normally to mutate staged state before failure
        ProductSyncService._assign(  # type: ignore[arg-type]  # pyright: ignore[reportPrivateUsage]
            self, product, row, units
        )

    failing = _service(
        session,
        FakeParsina(_goods(_good(1, "A-1", "جدید", sale=9999), _good(2, "A-2", "نو"))),
    )
    original = ProductSyncService._assign  # pyright: ignore[reportPrivateUsage]
    try:
        ProductSyncService._assign = boom_assign  # type: ignore[assignment]  # pyright: ignore[reportPrivateUsage]
        with pytest.raises(Boom):
            failing.run()
    finally:
        ProductSyncService._assign = original  # type: ignore[assignment]  # pyright: ignore[reportPrivateUsage]

    session.expire_all()
    products = session.execute(select(Product).order_by(Product.external_id)).scalars().all()
    assert len(products) == 1
    assert products[0].name == "قدیم"
    assert products[0].price == Decimal("100")  # 1000 rials → 100 toman
    state = SyncStateRepository(session).get()
    assert state.last_success_at == state_before.last_success_at
    assert state.last_error is not None
    assert state.running_since is None


def test_client_does_not_log_sensitive_credentials(
    session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    secret_password = "p@ssw0rd-SUPER-SECRET"
    secret_token = "token-secret-abc123"
    settings = ParsinaSettings(
        parsina_base_url="http://parsina.test/Api/V1",
        parsina_username="u",
        parsina_password=secret_password,
        parsina_org_id=1,
        parsina_year=1400,
        parsina_timeout_seconds=2,
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/Account"):
            return httpx.Response(
                200, json={"access_token": secret_token, "expires_in": 100, "userName": "admin"}
            )
        if request.url.path.endswith("/UnitCount/BaseInfo"):
            return httpx.Response(500, json={"isSuccess": False})
        return httpx.Response(200, json=_goods(_good(1, "A-1", "کالا")))

    with caplog.at_level(logging.WARNING):
        result = ProductSyncService(
            session, settings=settings, transport=httpx.MockTransport(handler)
        ).run()
    assert result.processed == 1
    combined = "\n".join(r.getMessage() for r in caplog.records)
    assert secret_password not in combined
    assert secret_token not in combined
    assert "Bearer" not in combined
    assert "Authorization" not in combined


def test_sync_clears_unit_title_when_units_lookup_fails(session: Session) -> None:
    _service(session, FakeParsina(_goods(_good(1, "A-1", "کالا")))).run()

    def failing_units(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/Account"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 100})
        if request.url.path.endswith("/UnitCount/BaseInfo"):
            return httpx.Response(500, json={"isSuccess": False})
        return httpx.Response(200, json=_goods(_good(1, "A-1", "کالا")))

    ProductSyncService(
        session, settings=SETTINGS, transport=httpx.MockTransport(failing_units)
    ).run()

    session.expire_all()
    product = session.execute(select(Product)).scalars().one()
    # Lookup failed: keep the id but do not keep a (potentially stale) title.
    assert product.unit_id == 7
    assert product.unit_name is None


def test_sync_clears_stale_unit_title_when_count_unit_changes_and_lookup_fails(
    session: Session,
) -> None:
    _service(session, FakeParsina(_goods(_good(1, "A-1", "کالا")))).run()

    changed = _good(1, "A-1", "کالا")
    changed["countUnit"] = 9

    def failing_units(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/Account"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 100})
        if request.url.path.endswith("/UnitCount/BaseInfo"):
            return httpx.Response(500, json={"isSuccess": False})
        return httpx.Response(200, json=_goods(changed))

    ProductSyncService(
        session, settings=SETTINGS, transport=httpx.MockTransport(failing_units)
    ).run()

    session.expire_all()
    product = session.execute(select(Product)).scalars().one()
    assert product.unit_id == 9
    assert product.unit_name is None


def test_sync_deactivates_rows_missing_from_listing(session: Session) -> None:
    _service(session, FakeParsina(_goods(_good(1, "A-1", "یک"), _good(2, "A-2", "دو")))).run()
    result = _service(session, FakeParsina(_goods(_good(1, "A-1", "یک")))).run()
    assert result.deactivated == 1
    session.expire_all()
    rows = {p.external_id: p for p in session.execute(select(Product)).scalars()}
    assert rows[1] is not None and rows[1].is_active
    assert rows[2] is not None and not rows[2].is_active


def test_filtered_parsina_sync_does_not_deactivate_missing_products(session: Session) -> None:
    # Seed full catalog first (both products active).
    _service(session, FakeParsina(_goods(_good(1, "A-1", "یک"), _good(2, "A-2", "دو")))).run()
    filtered = ParsinaSettings(
        parsina_base_url="http://parsina.test/Api/V1",
        parsina_username="u",
        parsina_password="p",
        parsina_org_id=1,
        parsina_year=1400,
        parsina_timeout_seconds=2,
        parsina_ware_id=5,  # scoped/filtered listing
    )
    fake = FakeParsina(_goods(_good(1, "A-1", "یک")))
    result = ProductSyncService(
        session, settings=filtered, transport=httpx.MockTransport(fake)
    ).run()
    assert result.deactivated == 0
    assert any("LoadByFilter" in req.url.path for req in fake.requests)
    session.expire_all()
    rows = {p.external_id: p for p in session.execute(select(Product)).scalars()}
    assert rows[1] is not None and rows[1].is_active
    assert rows[2] is not None and rows[2].is_active


def test_sync_source_wins_over_manual_sku_collision(session: Session) -> None:
    """Exact mirror: the source row is created and the manual row is deactivated."""
    session.add(Product(name="دستی", sku="A-1", price=Decimal(1), stock=Decimal(1)))
    session.commit()
    result = _service(session, FakeParsina(_goods(_good(1, "A-1", "از پارسینا")))).run()
    assert result.skipped == 0
    assert result.created == 1
    assert result.deactivated == 1
    session.expire_all()
    rows = session.execute(select(Product)).scalars().all()
    assert len(rows) == 2
    by_external = {p.external_id: p for p in rows}
    assert by_external[1].is_active
    assert by_external[1].name == "از پارسینا"
    assert by_external[None] is not None and not by_external[None].is_active


def test_sync_deactivates_manual_rows_missing_from_listing(session: Session) -> None:
    """Manual rows are part of the mirror: absent = deactivated."""
    session.add(Product(name="دستی", sku="MANUAL-1", price=Decimal(1), stock=Decimal(1)))
    session.commit()
    result = _service(session, FakeParsina(_goods(_good(1, "A-1", "از پارسینا")))).run()
    assert result.deactivated == 1
    session.expire_all()
    rows = {p.sku: p for p in session.execute(select(Product)).scalars()}
    assert rows["A-1"].is_active
    assert not rows["MANUAL-1"].is_active


def test_sync_lock_guard_and_acquired_run(session: Session) -> None:
    service = _service(session, FakeParsina(_goods(_good(1, "A-1", "کالا"))))
    service.acquire()
    assert SyncStateRepository(session).get().running_since is not None
    with pytest.raises(SyncBusyError):
        # A second worker cannot take the lock while the first holds it.
        _service(session, FakeParsina(_goods(_good(1, "A-1", "کالا")))).acquire()
    assert service.run_acquired().created == 1
    assert SyncStateRepository(session).get().running_since is None


def test_sync_fails_without_settings(session: Session) -> None:
    with pytest.raises(SyncNotConfiguredError):
        ProductSyncService(session, settings=ParsinaSettings()).run()


def test_acquired_by_us_tolerates_naive_datetimes() -> None:
    """SQLite returns tz-naive datetimes; the lock holder must still match."""
    now = datetime.now(UTC)
    assert _acquired_by_us(None, now) is False
    assert _acquired_by_us(ParsinaSyncState(id=1, running_since=None), now) is False
    assert (
        _acquired_by_us(ParsinaSyncState(id=1, running_since=now.replace(tzinfo=None)), now) is True
    )
    other = datetime.now(UTC).replace(year=datetime.now(UTC).year + 1)
    assert _acquired_by_us(ParsinaSyncState(id=1, running_since=other), now) is False


def test_scheduled_sync_noop_when_not_configured() -> None:
    fake = FakeParsina(_goods(_good(1, "A-1", "کالا")))
    result = run_scheduled_sync(
        session_factory=lambda: Session(get_engine()),
        interval_minutes=15,
        transport=httpx.MockTransport(fake),
    )
    assert result is None  # test env never ticks; no Parsina credentials either
    assert fake.auth_calls == 0


@pytest.fixture()
def dev_csv_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Path]:
    """Pretend to be the dev process: APP_ENV=development + a tiny CSV fixture."""
    path = tmp_path / "parsina.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["goodId", "goodCode", "goodName"])
        writer.writerow(["1", "A-1", "کالا یک"])
        writer.writerow(["2", "A-2", "کالا دو"])
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("PRODUCTS_CSV_PATH", str(path))
    get_settings.cache_clear()
    get_parsina_settings.cache_clear()
    yield path
    get_settings.cache_clear()
    get_parsina_settings.cache_clear()


def test_scheduled_sync_runs_csv_and_respects_interval(session: Session, dev_csv_env: Path) -> None:
    assert dev_csv_env.is_file()
    first = run_scheduled_sync(
        session_factory=lambda: Session(get_engine()),
        interval_minutes=60,
    )
    assert first is not None
    assert (first.created, first.updated, first.processed) == (2, 0, 2)
    assert {p.external_id for p in session.execute(select(Product)).scalars()} == {1, 2}
    assert (
        run_scheduled_sync(session_factory=lambda: Session(get_engine()), interval_minutes=60)
        is None
    )


# ── ENDPOINTS ────────────────────────────────────────────────


def test_sync_endpoints_require_auth(client: TestClient) -> None:
    assert client.get("/api/v1/integrations/parsina/status").status_code == 401
    assert client.post("/api/v1/integrations/parsina/sync").status_code == 401


def test_sync_status_reports_unconfigured(client: TestClient) -> None:
    login(client)
    body = client.get("/api/v1/integrations/parsina/status").json()
    assert body["configured"] is False
    assert body["running"] is False
    assert body["interval_minutes"] == 1440  # DEFAULT_SYNC_INTERVAL_MINUTES (24h)


def test_sync_endpoint_reports_missing_configuration(client: TestClient) -> None:
    login(client)
    r = client.post("/api/v1/integrations/parsina/sync")
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "service_unavailable"


def test_sync_endpoint_returns_409_while_another_run_holds_lock(client: TestClient) -> None:
    login(client)
    with Session(get_engine()) as s:
        state = SyncStateRepository(s).get()
        state.lock_until = datetime.now(UTC).replace(year=datetime.now(UTC).year + 1)
        state.running_since = datetime.now(UTC)
        s.commit()
    r = client.post("/api/v1/integrations/parsina/sync")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "conflict"
    body = client.get("/api/v1/integrations/parsina/status").json()
    assert body["running"] is True
    assert body["running_since"] is not None


def test_field_prefers_earlier_names_over_payload_key_order() -> None:
    """Priority arguments win even when a fallback key appears first in JSON."""
    line = {"TotalPrice": 2_600_000_000, "NetPrice": 2_860_000_000}
    assert field(line, "NetPrice", "PriceAfterOff", "TotalPrice") == 2_860_000_000
    assert field(line, "Missing", "TotalPrice", "NetPrice") == 2_600_000_000
    assert field({"GoodId": 7}, "goodid", "GoodId") == 7


def test_products_endpoint_exposes_parsina_fields_and_groups(client: TestClient) -> None:
    login(client)
    session = Session(get_engine())
    fake = FakeParsina(_goods(_good(1, "A-1", "کالا")))
    _service(session, fake).run()
    session.close()
    page = client.get("/api/v1/products", params={"q": "کالا"}).json()
    assert page["total"] == 1
    item = page["items"][0]
    assert item["external_id"] == 1
    assert item["main_group_name"] == "گروه اصلی"
    assert client.get("/api/v1/products", params={"main_group": "گروه اصلی"}).json()["total"] == 1
    assert client.get("/api/v1/products/groups").json() == ["گروه اصلی"]


def test_inactive_products_are_hidden(client: TestClient) -> None:
    login(client)
    session = Session(get_engine())
    _service(session, FakeParsina(_goods(_good(1, "A-1", "یک"), _good(2, "A-2", "دو")))).run()
    _service(session, FakeParsina(_goods(_good(1, "A-1", "یک")))).run()
    session.close()
    page = client.get("/api/v1/products").json()
    assert page["total"] == 1
    assert page["items"][0]["external_id"] == 1
