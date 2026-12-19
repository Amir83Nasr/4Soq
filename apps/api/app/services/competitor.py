"""Competitor link lifecycle, freshness, and safe fetch orchestration."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from ipaddress import ip_address
from typing import Any, cast
from urllib.parse import urlsplit

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.top_groups import TopGroup
from app.integrations.competitor_prices import store_interval_seconds
from app.models import CompetitorListing
from app.repositories.competitor import CompetitorRepository, DailyPriceChange
from app.schemas.competitor import (
    CompetitorListingCreate,
    CompetitorListingOut,
    CompetitorListingUpdate,
    CompetitorPriceOut,
    CompetitorSizeOptionOut,
)
from app.services.competitor_check import apply_competitor_check

STORE_HOSTS: dict[str, frozenset[str]] = {
    "digikala": frozenset({"digikala.com", "www.digikala.com"}),
    "technolife": frozenset(
        {"technolife.ir", "www.technolife.ir", "technolife.com", "www.technolife.com"}
    ),
    "sofa": frozenset({"sofamobl.com", "www.sofamobl.com"}),
    "digifresh": frozenset({"digifarsh.com", "www.digifarsh.com"}),
}

# Authoritative competitor-link stores per catalog section. Both active pricing
# modes use the same map: stores follow the category, never the formula. Order
# matters — the first entry is the "best" market's preferred link.
CATEGORY_STORES: dict[TopGroup, tuple[str, ...]] = {
    "کالای دیجیتال": ("digikala", "technolife"),
    "لوازم خانگی": ("digikala", "technolife"),
    "فرش": ("digifresh",),
    "مبلمان": ("sofa",),
}
# Products without a catalog section keep the appliance rivals as the default.
DEFAULT_STORES: tuple[str, ...] = CATEGORY_STORES["لوازم خانگی"]
STORE_LABELS = {
    "sofa": "سوفا",
    "digifresh": "دیجی‌فرش",
    "digikala": "دیجی‌کالا",
    "technolife": "تکنولایف",
    "other": "سایر فروشگاه‌ها",
}


class CompetitorNotFoundError(LookupError):
    pass


class InvalidCompetitorProductError(ValueError):
    pass


class CompetitorThrottledError(ValueError):
    """Check attempted before the politeness interval elapsed (HTTP 429)."""


def validate_url(url: str, store: str) -> str:
    raw = url.strip()
    try:
        parts = urlsplit(raw)
        hostname_value = parts.hostname
    except ValueError:
        raise ValueError("آدرس نامعتبر است") from None
    if parts.scheme not in {"http", "https"} or not hostname_value:
        raise ValueError("آدرس باید یک URL با http یا https باشد")
    if parts.username or parts.password:
        raise ValueError("نام کاربری و گذرواژه در آدرس پذیرفته نمی‌شود")
    try:
        port = parts.port
    except ValueError:
        raise ValueError("درگاه آدرس نامعتبر است") from None
    if port not in (None, 80, 443):
        raise ValueError("درگاه سفارشی پذیرفته نمی‌شود")
    hostname = hostname_value.lower().rstrip(".")
    if hostname == "localhost" or hostname.endswith((".localhost", ".local", ".internal")):
        raise ValueError("آدرس شبکهٔ داخلی پذیرفته نمی‌شود")
    try:
        ip_address(hostname)
    except ValueError:
        pass
    else:
        raise ValueError("آدرس IP مستقیم پذیرفته نمی‌شود؛ دامنهٔ فروشگاه را وارد کنید")
    if not hostname or len(hostname) > 253 or ".." in hostname:
        raise ValueError("دامنهٔ آدرس نامعتبر است")
    if not parts.path or parts.path == "/":
        raise ValueError("لینک باید به صفحهٔ یک محصول اشاره کند")
    matching_store = next((key for key, hosts in STORE_HOSTS.items() if hostname in hosts), None)
    if matching_store is not None and matching_store != store:
        raise ValueError("فروشگاه انتخاب‌شده با دامنهٔ لینک هم‌خوانی ندارد")
    if matching_store is None and store != "other":
        raise ValueError("برای این دامنه، گزینهٔ سایر فروشگاه‌ها را انتخاب کنید")
    return raw


def stores_for_top_group(top: str | None) -> tuple[str, ...]:
    """Allowed stores for one catalog section, in preferred ("best") order."""
    if top in CATEGORY_STORES:
        return CATEGORY_STORES[top]
    return DEFAULT_STORES


def _store_error(stores: frozenset[str] | tuple[str, ...]) -> str:
    labels = " یا ".join(STORE_LABELS[store] for store in stores)
    return f"برای این دسته فقط لینک {labels} مجاز است"


def _parse_size_options(raw: str | None) -> list[CompetitorSizeOptionOut]:
    """Decode the size options stored by the last DigiFresh check."""
    if not raw:
        return []
    try:
        items = json.loads(raw)
    except (ValueError, TypeError):
        return []
    if not isinstance(items, list):
        return []
    options: list[CompetitorSizeOptionOut] = []
    for item in cast(list[object], items):
        if not isinstance(item, dict):
            continue
        entry = cast(dict[str, Any], item)
        label = entry.get("label")
        price = entry.get("price")
        if not isinstance(label, str) or not isinstance(price, (int, float)):
            continue
        options.append(
            CompetitorSizeOptionOut(
                label=label,
                price=float(price),
                selected=bool(entry.get("selected")),
            )
        )
    return options


def _normalise_size_label(value: str | None) -> str | None:
    if value is None:
        return None
    label = value.strip()
    return label or None


def _effective_price(
    row: CompetitorListing, *, now: datetime, ttl: timedelta
) -> tuple[Decimal | None, str | None, bool | None, bool, bool]:
    """Resolve the effective price, currency, stock, freshness, and source.

    A fresh fetched price wins over a fresh manual fallback (ADR 045). When
    nothing is fresh, the last known price stays visible with ``fresh=False`` so
    a late refresh marks it stale instead of blanking the UI; the more recent
    source wins.
    """
    fetched_at = _aware(row.last_success_at) if row.last_success_at is not None else None
    manual_at = _aware(row.manual_updated_at) if row.manual_updated_at is not None else None
    fetched_price = row.fetched_price if fetched_at is not None else None
    manual_price = row.manual_price if manual_at is not None else None
    fetched_fresh = fetched_at is not None and now - fetched_at <= ttl
    manual_fresh = manual_at is not None and now - manual_at <= ttl

    price: Decimal | None = None
    currency: str | None = None
    fresh = False
    manual = False
    if fetched_fresh and fetched_price is not None:
        price, currency, fresh, manual = fetched_price, row.fetched_currency, True, False
    elif manual_fresh and manual_price is not None:
        price, currency, fresh, manual = manual_price, row.manual_currency, True, True
    else:
        manual_newer = manual_at is not None and (fetched_at is None or manual_at > fetched_at)
        if manual_price is not None and (fetched_price is None or manual_newer):
            price, currency, manual = manual_price, row.manual_currency, True
        elif fetched_price is not None:
            price, currency, manual = fetched_price, row.fetched_currency, False

    if fetched_fresh:
        in_stock = row.fetched_in_stock
    elif manual_fresh and row.manual_in_stock is not None:
        in_stock = row.manual_in_stock
    elif manual:
        in_stock = row.manual_in_stock
    elif fetched_at is not None:
        in_stock = row.fetched_in_stock
    else:
        in_stock = None
    return price, currency, in_stock, fresh, manual


class CompetitorService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._repo = CompetitorRepository(session)

    def _changes(self, listing_ids: set[int]) -> dict[int, DailyPriceChange]:
        return self._repo.daily_price_changes(listing_ids)

    def _out(
        self,
        row: CompetitorListing,
        change: DailyPriceChange | None = None,
    ) -> CompetitorListingOut:
        now = datetime.now(UTC)
        ttl = timedelta(hours=get_settings().competitor_price_ttl_hours)
        change = change or self._changes({row.id}).get(row.id)
        price, currency, in_stock, fresh, _manual = _effective_price(row, now=now, ttl=ttl)
        return CompetitorListingOut(
            id=row.id,
            product_id=row.product_id,
            store=row.store,  # type: ignore[arg-type]
            url=row.url,
            size_label=row.size_label,
            size_options=_parse_size_options(row.size_options),
            is_active=row.is_active,
            status=row.status,  # type: ignore[arg-type]
            fetched_price=float(row.fetched_price) if row.fetched_price is not None else None,
            fetched_currency=row.fetched_currency,  # type: ignore[arg-type]
            fetched_in_stock=row.fetched_in_stock,
            manual_price=float(row.manual_price) if row.manual_price is not None else None,
            manual_currency=row.manual_currency,  # type: ignore[arg-type]
            manual_in_stock=row.manual_in_stock,
            effective_price=float(price) if price is not None and row.is_active else None,
            effective_currency=currency if row.is_active else None,  # type: ignore[arg-type]
            effective_in_stock=in_stock if row.is_active else None,
            price_is_fresh=fresh and row.is_active,
            last_checked_at=row.last_checked_at,
            last_success_at=row.last_success_at,
            manual_updated_at=row.manual_updated_at,
            last_error=row.last_error,
            price_change_percent=change.price_change_percent if change else None,
            previous_price=(
                float(change.previous_price)
                if change and change.previous_price is not None
                else None
            ),
            previous_currency=(change.previous_currency if change else None),  # type: ignore[arg-type]
            previous_observed_at=change.previous_observed_at if change else None,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def list_product_listings(self, product_id: int) -> list[CompetitorListingOut]:
        if self._repo.product(product_id) is None:
            raise CompetitorNotFoundError
        rows = self._repo.list_for_product(product_id)
        changes = self._changes({row.id for row in rows})
        return [self._out(row, changes.get(row.id)) for row in rows]

    def details_for_listings(self, rows: list[CompetitorListing]) -> list[CompetitorListingOut]:
        """Effective fields for a batch (API detail + Excel export share this).

        Loads daily changes for the whole batch in one query instead of one
        lookup per listing.
        """
        changes = self._changes({row.id for row in rows})
        return [self._out(row, changes.get(row.id)) for row in rows]

    def prices_for_products(self, product_ids: set[int]) -> dict[int, list[CompetitorPriceOut]]:
        rows = self._repo.list_for_products(product_ids)
        changes = self._changes({row.id for row in rows})
        now = datetime.now(UTC)
        ttl = timedelta(hours=get_settings().competitor_price_ttl_hours)
        output: dict[int, list[CompetitorPriceOut]] = {}
        for row in rows:
            change = changes.get(row.id)
            detail = self._out(row, change)
            _, _, _, _, manual = _effective_price(row, now=now, ttl=ttl)
            output.setdefault(row.product_id, []).append(
                CompetitorPriceOut(
                    id=row.id,
                    store=row.store,  # type: ignore[arg-type]
                    url=row.url,
                    status=row.status,  # type: ignore[arg-type]
                    price=detail.effective_price,
                    currency=detail.effective_currency,
                    in_stock=detail.effective_in_stock,
                    is_fresh=detail.price_is_fresh,
                    is_manual=manual,
                    last_checked_at=row.last_checked_at,
                    price_change_percent=detail.price_change_percent,
                    previous_price=detail.previous_price,
                    previous_currency=detail.previous_currency,
                    previous_observed_at=detail.previous_observed_at,
                )
            )
        return output

    def create(self, product_id: int, payload: CompetitorListingCreate) -> CompetitorListingOut:
        product = self._repo.product(product_id)
        if product is None:
            raise CompetitorNotFoundError
        allowed = stores_for_top_group(product.top_group)
        if payload.store not in allowed:
            raise InvalidCompetitorProductError(_store_error(allowed))
        # At most one manual link per store for every group.
        if self._repo.get_by_product_store(product_id, payload.store) is not None:
            raise InvalidCompetitorProductError("برای این فروشگاه قبلاً یک لینک ثبت شده است")
        try:
            url = validate_url(payload.url, payload.store)
        except ValueError as exc:
            raise InvalidCompetitorProductError(str(exc)) from exc
        size_label = _normalise_size_label(payload.size_label)
        if size_label is not None and payload.store != "digifresh":
            raise InvalidCompetitorProductError("انتخاب سایز فقط برای لینک دیجی‌فرش مجاز است")
        row = self._repo.add(
            CompetitorListing(
                product_id=product_id,
                store=payload.store,
                url=url,
                size_label=size_label,
                is_active=True,
                status="pending",
            )
        )
        return self._out(row)

    def update(self, listing_id: int, payload: CompetitorListingUpdate) -> CompetitorListingOut:
        row = self._repo.get(listing_id)
        if row is None:
            raise CompetitorNotFoundError
        values = payload.model_dump(exclude_unset=True)
        target_store = values.get("store") or row.store
        target_url = values.get("url") or row.url
        size_given = "size_label" in values
        size_label = _normalise_size_label(values.get("size_label")) if size_given else None
        if size_label is not None and target_store != "digifresh":
            raise InvalidCompetitorProductError("انتخاب سایز فقط برای لینک دیجی‌فرش مجاز است")
        if "store" in values or "url" in values:
            product = self._repo.product(row.product_id)
            allowed = stores_for_top_group(product.top_group) if product else DEFAULT_STORES
            # Legacy "other" links stay readable and editable only while the
            # store stays "other": no new link may use it and no link may move
            # into or out of it.
            if target_store != "other" and (target_store not in allowed or row.store == "other"):
                raise InvalidCompetitorProductError(_store_error(allowed))
            try:
                target_url = validate_url(target_url, target_store)
            except ValueError as exc:
                raise InvalidCompetitorProductError(str(exc)) from exc
            link_changed = target_store != row.store or target_url != row.url
            if link_changed:
                if (
                    self._repo.get_by_product_store(row.product_id, target_store, exclude_id=row.id)
                    is not None
                ):
                    raise InvalidCompetitorProductError("برای این فروشگاه قبلاً یک لینک ثبت شده است")
                row.store = target_store
                row.url = target_url
                row.size_label = None
                row.size_options = None
                row.status = "pending"
                row.fetched_price = None
                row.fetched_currency = None
                row.fetched_in_stock = None
                row.last_success_at = None
                row.manual_updated_at = None
                # Observations describe the old product; never mix them into
                # the new link's daily change.
                self._repo.clear_observations(row.id)
                self._session.expire(row, ["price_observations"])
        if size_given:
            if size_label != row.size_label:
                row.size_label = size_label
                # The stored price/observations belong to the previous size.
                row.status = "pending"
                row.fetched_price = None
                row.fetched_currency = None
                row.fetched_in_stock = None
                row.last_success_at = None
                row.last_error = None
                # A brand-new selection must be checkable immediately, even if
                # the previous check was just now.
                row.last_checked_at = None
                self._repo.clear_observations(row.id)
                self._session.expire(row, ["price_observations"])
        manual_fields_changed = any(
            key in values for key in ("manual_price", "manual_currency", "manual_in_stock")
        )
        if manual_fields_changed:
            product = self._repo.product(row.product_id)
            if product is None or product.pricing_mode != "exact_competitor":
                raise InvalidCompetitorProductError(
                    "برای این حالت قیمتگذاری ثبت قیمت دستی مجاز نیست"
                )
        if "is_active" in values and values["is_active"] is not None:
            row.is_active = values["is_active"]
        if "manual_price" in values:
            row.manual_price = (
                Decimal(str(values["manual_price"])) if values["manual_price"] is not None else None
            )
        if "manual_currency" in values:
            row.manual_currency = values["manual_currency"]
        if "manual_in_stock" in values:
            row.manual_in_stock = values["manual_in_stock"]
        if row.manual_price is not None and row.manual_currency is None:
            row.manual_currency = "IRT"
        if manual_fields_changed:
            row.manual_updated_at = (
                datetime.now(UTC)
                if row.manual_price is not None or row.manual_in_stock is not None
                else None
            )
            if row.manual_updated_at is not None:
                row.status = "manual"
        self._repo.flush()
        return self._out(row)

    def delete(self, listing_id: int) -> None:
        row = self._repo.get(listing_id)
        if row is None:
            raise CompetitorNotFoundError
        self._repo.delete(row)

    def check(self, listing_id: int) -> CompetitorListingOut:
        row = self._repo.get(listing_id)
        if row is None:
            raise CompetitorNotFoundError
        now = datetime.now(UTC)
        interval = store_interval_seconds(row.store)
        if (
            row.last_checked_at is not None
            and (now - _aware(row.last_checked_at)).total_seconds() < interval
        ):
            raise CompetitorThrottledError(
                "برای جلوگیری از درخواست پرتکرار، کمی بعد دوباره تلاش کنید"
            )
        self._apply_check(row, now)
        self._repo.flush()
        return self._out(row, self._changes({row.id}).get(row.id))

    def check_all(self, product_id: int) -> list[CompetitorListingOut]:
        """Re-check every active link of a product and return the fresh list.

        Per-listing politeness throttling is intentionally bypassed here: the
        user explicitly asked for a bulk refresh and the store-level slot in
        ``fetch_competitor_price`` still spaces external requests.
        """
        if self._repo.product(product_id) is None:
            raise CompetitorNotFoundError
        rows = self._repo.list_for_product(product_id)
        for row in rows:
            if not row.is_active:
                continue
            self._apply_check(row, datetime.now(UTC))
        self._repo.flush()
        changes = self._changes({row.id for row in rows})
        return [self._out(row, changes.get(row.id)) for row in rows]

    def _apply_check(self, row: CompetitorListing, now: datetime) -> None:
        apply_competitor_check(row, now)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
