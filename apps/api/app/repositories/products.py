"""Product repository — filters, paging, summary aggregate."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal, NamedTuple, cast

from sqlalchemy import (
    ColumnElement,
    and_,
    case,
    exists,
    false,
    func,
    literal,
    not_,
    or_,
    select,
    update,
)
from sqlalchemy.orm import Session, joinedload
from sqlalchemy.sql import Select
from sqlalchemy.sql.elements import Case

from app.core.top_groups import DIGITAL_MAIN_GROUP_IDS, DIGITAL_NAME_PATTERNS
from app.models import Category, CompetitorListing, Product

if TYPE_CHECKING:
    from sqlalchemy.engine import CursorResult

ProductSort = Literal["newest", "cheapest", "most_expensive", "alphabetical", "category"]


class ProductFilters(NamedTuple):
    """Every product filter, shared by the paged list and the Excel export."""

    query: str
    category_id: int | None
    top_groups: tuple[str, ...]
    main_group: str | None
    min_price: int | None
    max_price: int | None
    competitor_store: str | None
    min_competitor_price: int | None
    max_competitor_price: int | None
    pricing_mode: str | None
    pinned: bool | None
    competitor_price_since: datetime
    min_stock: int | None
    max_stock: int | None
    in_stock: bool | None
    price_alert_percent: int | None = None


# Safety cap for the "show all" path (page_size=0): never serialize an
# unbounded result set — the UI windows rows but the API still builds them.
SHOW_ALL_MAX = 3000


class CompetitorGapRow(NamedTuple):
    product_id: int
    name: str
    our_price: float
    store: str
    competitor_price: float


class ActivityCatalogRow(NamedTuple):
    external_id: int | None
    sku: str
    main_group_name: str | None
    main_group_id: int | None
    stock_value: int


class InventorySnapshotRow(NamedTuple):
    external_id: int | None
    sku: str
    name: str
    stock: float
    price: float
    main_group_name: str | None
    main_group_id: int | None


class InventoryAlertRow(NamedTuple):
    name: str
    sku: str
    stock: float
    price: float
    main_group_name: str | None
    main_group_id: int | None


class PurchaseCatalogRow(NamedTuple):
    """Active product facts for purchase and inventory AI analysis."""

    id: int
    external_id: int | None
    sku: str
    name: str
    unit_name: str | None
    stock: float
    price: float
    buy_price: float | None
    main_group_name: str | None
    main_group_id: int | None


def effective_competitor_price(since: datetime) -> Case:
    """One fresh competitor price in toman, or NULL.

    Manual prices win over fetched ones; IRR values are converted to toman.
    A price only counts while its observation is newer than `since`.
    """
    manual_fresh = and_(
        CompetitorListing.manual_price.is_not(None),
        CompetitorListing.manual_updated_at >= since,
    )
    fetched_fresh = and_(
        CompetitorListing.fetched_price.is_not(None),
        CompetitorListing.last_success_at >= since,
    )
    manual_toman = case(
        (CompetitorListing.manual_currency == "IRR", CompetitorListing.manual_price / 10),
        else_=CompetitorListing.manual_price,
    )
    fetched_toman = case(
        (CompetitorListing.fetched_currency == "IRR", CompetitorListing.fetched_price / 10),
        else_=CompetitorListing.fetched_price,
    )
    return case(
        (manual_fresh, manual_toman),
        (fetched_fresh, fetched_toman),
        else_=None,
    )


def price_alert_criterion(*, since: datetime, percent: int) -> ColumnElement[bool]:
    """Exact-competitor products whose fresh price gap reaches `percent`.

    Shared by the dashboard alert count and the `price_alert` list filter so
    the card and the filtered table always show the same products.
    """
    price = effective_competitor_price(since)
    return and_(
        Product.pricing_mode == "exact_competitor",
        exists(
            select(1).where(
                CompetitorListing.product_id == Product.id,
                CompetitorListing.is_active.is_(True),
                price.is_not(None),
                price > 0,
                func.abs(Product.price - price) * 100 >= price * percent,
            )
        ),
    )


def _digital_criterion() -> ColumnElement[bool]:
    """SQL mirror of `is_digital_group` — name wins, id only without a name.

    Parsina renumbers group ids between exports, so an id-only match would mark
    appliance groups as digital (and sort them into the digital section).
    Patterns are derived from `DIGITAL_TOKENS` in `app.core.top_groups`, so
    extending the Python rule extends the SQL filter too.
    """
    return or_(
        # `NULL IN (...)` is NULL, which would make the negated appliance
        # criterion NULL too; guard it so name-only rows stay visible there.
        and_(
            Product.main_group_name.is_(None),
            Product.main_group_id.in_(DIGITAL_MAIN_GROUP_IDS),
        ),
        *(Product.main_group_name.ilike(f"%{pattern}%") for pattern in DIGITAL_NAME_PATTERNS),
    )


def _section_criterion(top_group: str) -> ColumnElement[bool]:
    """SQL for one catalog section (تقسیم‌بندی); mirrors `top_group_of`."""
    name = Product.main_group_name
    if top_group == "فرش":
        return name.ilike("فرش%")
    if top_group == "مبلمان":
        return name.ilike("مبلمان%")
    if top_group == "کالای دیجیتال":
        return _digital_criterion()
    if top_group == "لوازم خانگی":
        return and_(
            name.is_not(None),
            not_(name.ilike("فرش%")),
            not_(name.ilike("مبلمان%")),
            not_(_digital_criterion()),
        )
    # Routes validate against TopGroup; unknown values must not widen the list.
    return false()


def product_base_criteria(filters: ProductFilters) -> list[ColumnElement[bool]]:
    """Product WHERE clauses without competitor-price EXISTS checks.

    Competitor export joins `competitor_listings` itself, so a correlated
    price EXISTS would resolve against the wrong table there.
    """
    criteria: list[ColumnElement[bool]] = [Product.is_active.is_(True)]
    if filters.query:
        like = f"%{filters.query}%"
        criteria.append(
            or_(
                Product.name.ilike(like),
                Product.sku.ilike(like),
                Product.main_group_name.ilike(like),
                Product.sub_group_name.ilike(like),
            )
        )
    if filters.category_id is not None:
        criteria.append(Product.category_id == filters.category_id)
    if filters.main_group:
        criteria.append(Product.main_group_name == filters.main_group)
    if filters.top_groups:
        criteria.append(or_(*(_section_criterion(group) for group in filters.top_groups)))
    if filters.min_price is not None:
        criteria.append(Product.price >= filters.min_price)
    if filters.max_price is not None:
        criteria.append(Product.price <= filters.max_price)
    if filters.in_stock is True:
        criteria.append(Product.stock > 0)
    elif filters.in_stock is False:
        criteria.append(Product.stock <= 0)
    if filters.min_stock is not None:
        criteria.append(Product.stock >= filters.min_stock)
    if filters.max_stock is not None:
        criteria.append(Product.stock <= filters.max_stock)
    return criteria


def product_criteria(filters: ProductFilters) -> list[ColumnElement[bool]]:
    """WHERE clauses for one product list query (list + export share these)."""
    criteria = product_base_criteria(filters)
    if filters.pricing_mode:
        criteria.append(Product.pricing_mode == filters.pricing_mode)
    if filters.pinned is not None:
        criteria.append(Product.pinned.is_(filters.pinned))
    if (
        filters.competitor_store
        or filters.min_competitor_price is not None
        or filters.max_competitor_price is not None
    ):
        current_price = effective_competitor_price(filters.competitor_price_since)
        price_criteria: list[ColumnElement[bool]] = [
            CompetitorListing.product_id == Product.id,
            CompetitorListing.is_active.is_(True),
            current_price.is_not(None),
        ]
        if filters.competitor_store:
            price_criteria.append(CompetitorListing.store == filters.competitor_store)
        if filters.min_competitor_price is not None:
            price_criteria.append(current_price >= filters.min_competitor_price)
        if filters.max_competitor_price is not None:
            price_criteria.append(current_price <= filters.max_competitor_price)
        criteria.append(exists(select(1).where(*price_criteria)))
    if filters.price_alert_percent is not None:
        criteria.append(
            price_alert_criterion(
                since=filters.competitor_price_since,
                percent=filters.price_alert_percent,
            )
        )
    return criteria


_CATEGORY_RANK = case(
    (_digital_criterion(), 0),
    (Product.main_group_name.ilike("فرش%"), 2),
    (Product.main_group_name.ilike("مبلمان%"), 3),
    else_=1,
)


def product_order(sort: ProductSort) -> tuple[ColumnElement[Any], ...]:
    return {
        "newest": (Product.id.desc(),),
        "cheapest": (Product.price.asc(), Product.id.desc()),
        "most_expensive": (Product.price.desc(), Product.id.desc()),
        "alphabetical": (Product.name.asc(), Product.id.asc()),
        "category": (_CATEGORY_RANK.asc(), Product.name.asc(), Product.id.asc()),
    }[sort]


class ProductRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def by_external_ids(self, external_ids: set[int]) -> dict[int, Product]:
        """Existing mirror rows for one sync batch, keyed by Parsina goodId."""
        if not external_ids:
            return {}
        rows = self._session.execute(
            select(Product).where(Product.external_id.in_(external_ids))
        ).scalars()
        return {p.external_id: p for p in rows if p.external_id is not None}

    def stock_lookup(
        self, *, external_ids: set[int], skus: set[str]
    ) -> tuple[dict[int, float], dict[str, float]]:
        """Current catalog stock by Parsina goodId and by SKU for AI analysis."""
        if not external_ids and not skus:
            return {}, {}
        criteria: list[ColumnElement[bool]] = []
        if external_ids:
            criteria.append(Product.external_id.in_(external_ids))
        if skus:
            criteria.append(Product.sku.in_(skus))
        rows = self._session.execute(
            select(Product.external_id, Product.sku, Product.stock).where(or_(*criteria))
        ).all()
        by_id: dict[int, float] = {}
        by_sku: dict[str, float] = {}
        for external_id, sku, stock in rows:
            value = round(float(stock or 0), 3)
            if external_id is not None:
                by_id[int(external_id)] = value
            if sku:
                by_sku[str(sku).strip()] = value
        return by_id, by_sku

    def vat_rates(
        self, *, external_ids: set[int], skus: set[str]
    ) -> tuple[dict[int, Decimal], dict[str, Decimal]]:
        """VAT percent (Parsina `extra`) by goodId and by SKU for invoice lines."""
        if not external_ids and not skus:
            return {}, {}
        criteria: list[ColumnElement[bool]] = []
        if external_ids:
            criteria.append(Product.external_id.in_(external_ids))
        if skus:
            criteria.append(Product.sku.in_(skus))
        rows = self._session.execute(
            select(Product.external_id, Product.sku, Product.extra).where(or_(*criteria))
        ).all()
        by_id: dict[int, Decimal] = {}
        by_sku: dict[str, Decimal] = {}
        for external_id, sku, extra in rows:
            rate = extra if extra is not None else Decimal("0")
            if external_id is not None:
                by_id[int(external_id)] = rate
            if sku:
                by_sku[str(sku).strip()] = rate
        return by_id, by_sku

    def search_active_terms(self, terms: Sequence[str], *, limit: int) -> list[Product]:
        """Active products matching any search term, best matches first.

        Each term is matched case-insensitively against the name, SKU, main
        group, sub group, and category name. Products matching more distinct
        terms rank first, then alphabetically.
        """
        cleaned = [term.strip() for term in terms if term.strip()][:8]
        if not cleaned:
            return []
        clauses = [
            or_(
                Product.name.ilike(f"%{term}%"),
                Product.sku.ilike(f"%{term}%"),
                Product.main_group_name.ilike(f"%{term}%"),
                Product.sub_group_name.ilike(f"%{term}%"),
                Category.name.ilike(f"%{term}%"),
            )
            for term in cleaned
        ]
        match_score = literal(0)
        for clause in clauses:
            match_score = match_score + case((clause, 1), else_=0)
        stmt = (
            select(Product)
            .outerjoin(Category, Product.category_id == Category.id)
            .options(joinedload(Product.category))
            .where(Product.is_active.is_(True), or_(*clauses))
            .order_by(match_score.desc(), Product.name.asc(), Product.id.asc())
            .limit(max(limit, 1))
        )
        return list(self._session.execute(stmt).unique().scalars().all())

    def list_active_by_scope(
        self,
        *,
        group_names: Sequence[str] = (),
        category_ids: Sequence[int] = (),
        limit: int = 500,
    ) -> list[Product]:
        """Active products belonging to any matched main group or category."""
        clauses: list[ColumnElement[bool]] = []
        cleaned_groups = [name.strip() for name in group_names if name.strip()]
        if cleaned_groups:
            clauses.append(Product.main_group_name.in_(cleaned_groups))
        if category_ids:
            clauses.append(Product.category_id.in_(category_ids))
        if not clauses:
            return []
        stmt = (
            select(Product)
            .options(joinedload(Product.category))
            .where(Product.is_active.is_(True), or_(*clauses))
            .order_by(Product.main_group_name.asc(), Product.name.asc(), Product.id.asc())
            .limit(max(limit, 1))
        )
        return list(self._session.execute(stmt).unique().scalars().all())

    def list_groups(self) -> list[str]:
        rows = self._session.execute(
            select(Product.main_group_name)
            .where(Product.main_group_name.is_not(None))
            .distinct()
            .order_by(Product.main_group_name)
        ).scalars()
        return [name for name in rows if name]

    def deactivate_missing(self, keep_external_ids: set[int]) -> int:
        """Soft-delete every active mirror row absent from a *complete* source listing.

        The catalog is an exact mirror of the source (CSV in development,
        Parsina in production): manual rows (`external_id IS NULL`) are also
        deactivated when they are not in the listing, otherwise the table
        can never shrink back to the source.

        Bulk UPDATE (no ORM object load) — one round-trip even for 10k rows.
        """
        criteria: list[ColumnElement[bool]] = [Product.is_active.is_(True)]
        if keep_external_ids:
            # NULL never matches NOT IN (three-valued logic), so manual rows
            # need an explicit IS NULL branch — otherwise they survive forever.
            criteria.append(
                or_(
                    Product.external_id.is_(None),
                    Product.external_id.not_in(keep_external_ids),
                )
            )
        result = self._session.execute(update(Product).where(*criteria).values(is_active=False))
        # UPDATE rowcount is reliable on PostgreSQL and SQLite (unlike SELECT,
        # which reports -1 on SQLite) — same cast pattern as SyncStateRepository.
        return cast("CursorResult[Any]", result).rowcount or 0

    def summary(self, *, low_stock_threshold: int) -> dict[str, int]:
        threshold = max(low_stock_threshold, 0)
        active = Product.is_active.is_(True)
        # One aggregate round-trip instead of five count queries; CASE keeps
        # the buckets consistent on PostgreSQL and SQLite alike.
        row = self._session.execute(
            select(
                func.sum(case((active, 1), else_=0)).label("total"),
                func.sum(case((and_(active, Product.stock <= 0), 1), else_=0)).label("out"),
                func.sum(
                    case(
                        (
                            and_(
                                active,
                                Product.stock > 0,
                                Product.stock <= threshold,
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ).label("low"),
                func.coalesce(
                    func.sum(case((active, Product.stock * Product.price), else_=0)),
                    0,
                ).label("stock_value"),
            )
        ).one()
        total = int(row.total or 0)
        out_of_stock = int(row.out or 0)
        low = int(row.low or 0)
        in_stock = total - out_of_stock - low
        return {
            "total": total,
            "in_stock": in_stock,
            "low": low,
            "out": out_of_stock,
            "stock_value": int(row.stock_value or 0),
        }

    def inventory_alerts(
        self, *, threshold: int, limit: int
    ) -> tuple[list[InventoryAlertRow], list[InventoryAlertRow]]:
        """Low-stock and out-of-stock active products for the dashboard analysis."""
        threshold = max(threshold, 0)
        limit = max(limit, 1)
        columns = (
            Product.name,
            Product.sku,
            Product.stock,
            Product.price,
            Product.main_group_name,
            Product.main_group_id,
        )
        low_rows = self._session.execute(
            select(*columns)
            .where(
                Product.is_active.is_(True),
                Product.stock > 0,
                Product.stock <= threshold,
            )
            .order_by((Product.stock * Product.price).desc(), Product.name.asc())
            .limit(limit)
        ).all()
        out_rows = self._session.execute(
            select(*columns)
            .where(Product.is_active.is_(True), Product.stock <= 0)
            .order_by(Product.price.desc(), Product.name.asc())
            .limit(limit)
        ).all()

        def convert(rows: Sequence[Any]) -> list[InventoryAlertRow]:
            return [
                InventoryAlertRow(
                    name=str(row.name),
                    sku=str(row.sku or ""),
                    stock=float(row.stock or 0),
                    price=float(row.price or 0),
                    main_group_name=row.main_group_name,
                    main_group_id=row.main_group_id,
                )
                for row in rows
            ]

        return convert(low_rows), convert(out_rows)

    def stock_by_group(self, *, limit: int) -> list[tuple[str, int, int]]:
        """Top groups by stock value — one row per display group.

        Blank/`NULL` group names collapse to "سایر" so the chart always
        has a label. Only active products count.
        """
        group_name = func.coalesce(func.nullif(Product.main_group_name, ""), "سایر").label(
            "group_name"
        )
        group_value = func.coalesce(func.sum(Product.stock * Product.price), 0)
        rows = self._session.execute(
            select(
                group_name,
                func.count().label("item_count"),
                group_value.label("stock_value"),
            )
            .where(Product.is_active.is_(True))
            .group_by(group_name)
            .order_by(group_value.desc())
            .limit(max(limit, 1))
        ).all()
        return [(str(name), int(count), int(value)) for name, count, value in rows]

    def catalog_breakdown(self) -> list[tuple[str | None, int, int]]:
        """One row per raw `main_group_name` — the service maps rows to
        top groups (بخش) and brands. Only active products count."""
        group_value = func.coalesce(func.sum(Product.stock * Product.price), 0)
        rows = self._session.execute(
            select(
                Product.main_group_name,
                func.count().label("item_count"),
                group_value.label("stock_value"),
            )
            .where(Product.is_active.is_(True))
            .group_by(Product.main_group_name)
            .order_by(func.count().desc(), Product.main_group_name)
        ).all()
        return [
            (str(name) if name else None, int(count), int(value)) for name, count, value in rows
        ]

    def activity_catalog(self) -> list[ActivityCatalogRow]:
        """Every product's id/SKU, raw group, and stock value.

        Inactive rows stay in the result: invoices from an archived product still
        belong to its section on the dashboard. Section mapping is the service's
        job (`top_group_of`); this method only reads columns.
        """
        rows = self._session.execute(
            select(
                Product.external_id,
                Product.sku,
                Product.main_group_name,
                Product.main_group_id,
                func.coalesce(Product.stock * Product.price, 0),
            )
        ).all()
        return [
            ActivityCatalogRow(
                external_id=int(external_id) if external_id is not None else None,
                sku=str(sku or ""),
                main_group_name=str(name) if name else None,
                main_group_id=int(group_id) if group_id is not None else None,
                stock_value=int(stock_value or 0),
            )
            for external_id, sku, name, group_id, stock_value in rows
        ]

    def inventory_snapshot(self) -> list[InventorySnapshotRow]:
        """Active products' stock and price for the dashboard AI analysis."""
        rows = self._session.execute(
            select(
                Product.external_id,
                Product.sku,
                Product.name,
                Product.stock,
                Product.price,
                Product.main_group_name,
                Product.main_group_id,
            )
            .where(Product.is_active.is_(True))
            .order_by(Product.id)
        ).all()
        return [
            InventorySnapshotRow(
                external_id=int(external_id) if external_id is not None else None,
                sku=str(sku or ""),
                name=str(name),
                stock=float(stock or 0),
                price=float(price or 0),
                main_group_name=str(group_name) if group_name else None,
                main_group_id=int(group_id) if group_id is not None else None,
            )
            for external_id, sku, name, stock, price, group_name, group_id in rows
        ]

    def purchase_catalog(self) -> list[PurchaseCatalogRow]:
        """Active catalog rows with stock, price, and buy cost for analysis."""
        rows = self._session.execute(
            select(
                Product.id,
                Product.external_id,
                Product.sku,
                Product.name,
                Product.unit_name,
                Product.stock,
                Product.price,
                Product.buy_price,
                Product.main_group_name,
                Product.main_group_id,
            )
            .where(Product.is_active.is_(True))
            .order_by(Product.id)
        ).all()
        return [
            PurchaseCatalogRow(
                id=int(product_id),
                external_id=int(external_id) if external_id is not None else None,
                sku=str(sku or ""),
                name=str(name),
                unit_name=str(unit_name) if unit_name else None,
                stock=float(stock or 0),
                price=float(price or 0),
                buy_price=float(buy_price) if buy_price is not None else None,
                main_group_name=str(group_name) if group_name else None,
                main_group_id=int(group_id) if group_id is not None else None,
            )
            for (
                product_id,
                external_id,
                sku,
                name,
                unit_name,
                stock,
                price,
                buy_price,
                group_name,
                group_id,
            ) in rows
        ]

    def report_catalog(self, *, limit: int = 200) -> list[Product]:
        """Priced active rows for the Development/Staging report simulation.

        Round-robin across catalog groups so every section (including carpet
        and furniture) is represented instead of the first `limit` ids.
        """
        ranked = (
            select(
                Product.id.label("product_id"),
                func.row_number()
                .over(
                    partition_by=Product.main_group_name,
                    order_by=(Product.id,),
                )
                .label("group_rank"),
            )
            .where(Product.is_active.is_(True), Product.price > 0)
            .subquery()
        )
        return list(
            self._session.execute(
                select(Product)
                .join(ranked, ranked.c.product_id == Product.id)
                .order_by(ranked.c.group_rank, Product.main_group_name, Product.id)
                .limit(limit)
            ).scalars()
        )

    def competitor_gap_rows(self, *, since: datetime) -> list[CompetitorGapRow]:
        """One row per fresh (product, listing) pair — the service picks
        the best price per product and ranks the gaps."""
        price = effective_competitor_price(since)
        rows = self._session.execute(
            select(
                Product.id,
                Product.name,
                Product.price,
                CompetitorListing.store,
                price.label("comp_price"),
            )
            .join(CompetitorListing, CompetitorListing.product_id == Product.id)
            .where(
                Product.is_active.is_(True),
                CompetitorListing.is_active.is_(True),
                price.is_not(None),
            )
            .order_by(Product.id)
        ).all()
        return [
            CompetitorGapRow(
                product_id=int(product_id),
                name=str(name),
                our_price=float(our_price),
                store=str(store),
                competitor_price=float(comp_price),
            )
            for product_id, name, our_price, store, comp_price in rows
        ]

    def competitor_price_alert_count(self, *, since: datetime, percent: int) -> int:
        """Count exact-competitor products whose fresh price gap reaches `percent`.

        The alert is deliberately limited to `exact_competitor` products (the
        ones priced directly against a competitor), and the gap can be in either
        direction: `abs(ours − theirs) / theirs × 100 >= percent`.
        """
        stmt = (
            select(func.count())
            .select_from(Product)
            .where(Product.is_active.is_(True), price_alert_criterion(since=since, percent=percent))
        )
        return int(self._session.execute(stmt).scalar_one())

    def coverage_and_appliance_total(self, *, since: datetime) -> tuple[int, int]:
        """Competitor coverage + direct-competitor denominator in ONE round-trip.

        Replaces the two former single-purpose COUNT helpers
        (`competitor_coverage`, `appliance_total`): two scalar subqueries
        instead of two round-trips, so the dashboard overview costs 3
        (summary, groups, this) not 4.

        Both sides share the same filter: carpet/furniture track the linked
        product's daily change instead of a direct competitor price, so
        counting them in the numerator would push the KPI past 100%. Appliance
        and digital rows both compare against Digikala/Technolife.
        """
        appliance_criteria: tuple[ColumnElement[bool], ...] = (
            Product.is_active.is_(True),
            Product.main_group_name.is_not(None),
            not_(Product.main_group_name.ilike("فرش%")),
            not_(Product.main_group_name.ilike("مبلمان%")),
        )
        price = effective_competitor_price(since)
        coverage_sq = (
            select(func.count(func.distinct(Product.id)))
            .select_from(Product)
            .join(CompetitorListing, CompetitorListing.product_id == Product.id)
            .where(
                *appliance_criteria,
                CompetitorListing.is_active.is_(True),
                price.is_not(None),
            )
            .scalar_subquery()
        )
        appliance_sq = (
            select(func.count()).select_from(Product).where(*appliance_criteria).scalar_subquery()
        )
        row = self._session.execute(select(coverage_sq, appliance_sq)).one()
        return int(row[0] or 0), int(row[1] or 0)

    def _filtered(self, filters: ProductFilters) -> tuple[Select[Product], Select[int]]:
        base = select(Product).options(joinedload(Product.category))
        count_stmt = select(func.count()).select_from(Product)
        for criterion in product_criteria(filters):
            base = base.where(criterion)
            count_stmt = count_stmt.where(criterion)
        return base, count_stmt

    def count(self, *, filters: ProductFilters) -> int:
        _, count_stmt = self._filtered(filters)
        return int(self._session.execute(count_stmt).scalar_one())

    def list(
        self,
        *,
        filters: ProductFilters,
        sort: ProductSort,
        page: int,
        page_size: int,
    ) -> tuple[list[Product], int]:
        base, count_stmt = self._filtered(filters)
        total = int(self._session.execute(count_stmt).scalar_one())
        stmt = base.order_by(*product_order(sort))
        # `page_size=0` means "show all": capped (never unbounded) with no
        # offset so the table truly shows the whole filtered list up to the cap.
        if page_size and page_size > 0:
            stmt = stmt.offset((page - 1) * page_size).limit(page_size)
        else:
            stmt = stmt.limit(SHOW_ALL_MAX)
        rows = self._session.execute(stmt).unique().scalars().all()
        return list(rows), total

    def iter_batches(
        self,
        *,
        filters: ProductFilters,
        sort: ProductSort,
        batch_size: int = 500,
    ) -> Iterator[list[Product]]:
        """Stream every matching product for Excel export (no show-all cap).

        The caller applies the export ceiling; batching keeps competitor-price
        lookups and workbook row buffers bounded for a large catalog.
        """
        stmt = (
            self._filtered(filters)[0]
            .order_by(*product_order(sort))
            .execution_options(yield_per=batch_size)
        )
        batch: list[Product] = []
        for product in self._session.scalars(stmt):
            batch.append(product)
            if len(batch) >= batch_size:
                yield batch
                batch = []
        if batch:
            yield batch

    def add(self, product: Product) -> Product:
        self._session.add(product)
        self._session.flush()
        return product

    def get(self, product_id: int) -> Product | None:
        return self._session.get(Product, product_id)

    def update_price_bounds(
        self,
        product: Product,
        *,
        allowed_decrease_percent: Decimal | None,
        allowed_increase_percent: Decimal | None,
    ) -> None:
        product.allowed_decrease_percent = allowed_decrease_percent
        product.allowed_increase_percent = allowed_increase_percent
        self._session.flush()

    def set_pricing_mode(self, product: Product, *, value: str) -> None:
        product.pricing_mode = value
        self._session.flush()

    def set_pinned(self, product: Product, *, value: bool) -> None:
        product.pinned = value
        self._session.flush()

    def stage(self, product: Product) -> Product:
        """Attach a new row without flushing — caller flushes in bulk."""
        self._session.add(product)
        return product
