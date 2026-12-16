"""CSV exports — presentation rows for products and competitor listings.

Exports are user-facing files: Persian headers, Persian digits, Jalali dates.
The JSON API keeps machine values; this module is the deliberate exception
documented in AGENTS.md, section 11.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal

from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.csv_export import EXPORT_MAX_ROWS, csv_response
from app.core.persian_format import (
    format_amount,
    format_bool,
    format_jalali_date,
    format_jalali_datetime,
    format_percent,
    to_persian_digits,
)
from app.core.top_groups import TopGroup
from app.core.top_groups import brand_of as _brand_of
from app.core.top_groups import top_group_of as _top_group
from app.models import CompetitorListing, Product
from app.repositories import (
    CompetitorRepository,
    ProductFilters,
    ProductRepository,
    ProductSort,
)
from app.schemas.competitor import CompetitorListingOut, CompetitorPriceOut
from app.schemas.reports import ReportKind, ReportView
from app.services.competitor import STORE_LABELS, CompetitorService, stores_for_top_group
from app.services.reports import ReportService
from app.services.settings import PRODUCT_TABLE_COLUMNS, SettingsService

MARKET_LABELS = {
    "best": "ارزانترین رقیب",
    "digikala": "دیجی‌کالا",
    "technolife": "تکنولایف",
    "sofa": "سوفا",
    "digifresh": "دیجی‌فرش",
}

COMPETITOR_STATUS_LABELS = {
    "pending": "در انتظار بررسی",
    "success": "قیمت تازه دریافت نشده",
    "not_found": "صفحه پیدا نشد",
    "unavailable": "نیازمند بررسی",
    "blocked": "دسترسی محدود شد",
    "failed": "دریافت ناموفق",
    "manual": "قیمت تازه ثبت نشده",
}

LISTING_STATUS_LABELS = {
    "pending": "در انتظار بررسی",
    "success": "دریافت شد",
    "not_found": "صفحه پیدا نشد",
    "unavailable": "استخراج در دسترس نیست",
    "blocked": "دسترسی محدود شد",
    "failed": "دریافت ناموفق",
    "manual": "ثبت دستی",
}

REPORT_INVOICE_HEADERS = (
    "شماره فاکتور",
    "مبلغ فاکتور (تومان)",
    "نوع فروش",
    "تاریخ",
    "طرف حساب",
)

LISTING_HEADERS = (
    "شناسه محصول",
    "نام محصول",
    "کد کالا",
    "دسته‌بندی",
    "فروشگاه",
    "لینک",
    "وضعیت",
    "فعال",
    "قیمت مؤثر (تومان)",
    "موجود",
    "قیمت تازه",
    "درصد تغییر",
    "قیمت قبلی",
    "تاریخ مشاهده قبلی",
    "آخرین موفقیت",
    "آخرین خطا",
)

EXPORT_TOO_LARGE_MESSAGE = (
    f"خروجی بیش از {format_amount(EXPORT_MAX_ROWS)} ردیف می‌شود؛ فیلترها را محدودتر کنید."
)


class ExportTooLargeError(ValueError):
    """The filtered result exceeds EXPORT_MAX_ROWS; narrow the filters."""


def _filename(kind: str) -> str:
    return f"{kind}-{datetime.now(UTC).date().isoformat()}.csv"


def _has_filters(filters: ProductFilters) -> bool:
    return any(
        (
            bool(filters.query),
            filters.category_id is not None,
            bool(filters.top_groups),
            bool(filters.main_group),
            filters.min_price is not None,
            filters.max_price is not None,
            bool(filters.competitor_store),
            filters.min_competitor_price is not None,
            filters.max_competitor_price is not None,
            bool(filters.pricing_mode),
            filters.pinned is not None,
            filters.min_stock is not None,
            filters.max_stock is not None,
            filters.in_stock is not None,
            filters.price_alert_percent is not None,
        )
    )


def _to_toman(price: float | Decimal | None, currency: str | None) -> Decimal | None:
    if price is None:
        return None
    amount = Decimal(str(price))
    return amount / 10 if currency == "IRR" else amount


def _round_half_up(value: float) -> int:
    """Round money half away from zero, like the browser's `Math.round`.

    Python's built-in `round` is banker's rounding, which made the CSV export
    disagree with the table by one toman for exact .5 amounts.
    """
    return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _cheapest_priced(available: list[CompetitorPriceOut]) -> CompetitorPriceOut | None:
    """Lowest-priced link in toman — the table's `best` rule, reused by the CSV."""
    winner: CompetitorPriceOut | None = None
    winner_amount: Decimal | None = None
    for price in available:
        if price.price is None:
            continue
        amount = _to_toman(price.price, price.currency)
        if amount is None:
            continue
        if winner_amount is None or amount < winner_amount:
            winner, winner_amount = price, amount
    return winner


def _format_percent_magnitude(percent: float) -> str:
    rounded = round(percent * 10) / 10
    if rounded == 0:
        rounded = 0.0
    text = f"{abs(rounded):.1f}".rstrip("0").rstrip(".")
    return f"{to_persian_digits(text)}٪"


def _format_whole_percent_magnitude(percent: float) -> str:
    """Price differences are exported as whole percentages, without decimals."""
    return f"{to_persian_digits(str(round(abs(percent))))}٪"


def _diff_percent(ours: float, theirs: float | None) -> float | None:
    if theirs is None or theirs <= 0 or ours <= 0:
        return None
    return (ours - theirs) / theirs * 100


def _suggested_price_for(
    base_price: float, competitor_price: float | None, weight: float | None
) -> float | None:
    if competitor_price is None or weight is None:
        return None
    if base_price <= 0 or competitor_price <= 0:
        return None
    if weight < 0 or weight > 1:
        return None
    blended = weight * competitor_price + (1 - weight) * base_price
    low = min(base_price, competitor_price)
    high = max(base_price, competitor_price)
    return _round_half_up(min(max(blended, low), high))


def _suggested_price_from_daily_change(
    base_price: float, change_percent: float | None, weight: float | None
) -> float | None:
    if change_percent is None or weight is None:
        return None
    if base_price <= 0 or weight < 0 or weight > 1:
        return None
    value = base_price * (1 + (weight * change_percent) / 100)
    return _round_half_up(max(value, 0))


def _apply_price_bounds(
    base_price: float,
    suggested: float | None,
    allowed_decrease_percent: float | None,
    allowed_increase_percent: float | None,
) -> float | None:
    if suggested is None:
        return None
    if base_price <= 0:
        return suggested
    floor = (
        -float("inf")
        if allowed_decrease_percent is None or allowed_decrease_percent < 0
        else base_price * (1 - allowed_decrease_percent / 100)
    )
    ceiling = (
        float("inf")
        if allowed_increase_percent is None or allowed_increase_percent < 0
        else base_price * (1 + allowed_increase_percent / 100)
    )
    return _round_half_up(min(max(suggested, floor), ceiling))


def _normalize_columns(columns: list[str] | None) -> list[str]:
    if not columns:
        return list(PRODUCT_TABLE_COLUMNS)
    allowed = set(PRODUCT_TABLE_COLUMNS)
    selected = [col for col in columns if col in allowed]
    if not selected:
        selected = list(PRODUCT_TABLE_COLUMNS)
    # Always include row number as the first column in the export.
    if "row" in selected:
        selected = ["row"] + [col for col in selected if col != "row"]
    else:
        selected = ["row"] + selected
    return selected


# Virtual output columns: for the full export, "competitor_price" expands to
# show both appliance markets side by side (the filtered export keeps the
# selected market only).
_ALL_COMPETITOR_COLUMNS = ("competitor_price_digikala", "competitor_price_technolife")


def _output_columns(selected: list[str], *, scope: str | None) -> list[str]:
    out: list[str] = []
    for col in selected:
        if col == "competitor_price" and scope == "all":
            out.extend(_ALL_COMPETITOR_COLUMNS)
        else:
            out.append(col)
    return out


def _header_for(column: str, market: str) -> str:
    market_label = MARKET_LABELS.get(market, MARKET_LABELS["digikala"])
    # "best" picks the cheaper of DigiKala/TechnoLife for the derived columns,
    # while the full export lists both stores separately. Name the picked
    # source explicitly so a gap or daily change cannot be read as "both".
    cheapest = market == "best"
    headers = {
        "row": "ردیف",
        "name": "نام",
        "sku": "کد",
        "category": "دسته‌بندی",
        "brand": "برند",
        "unit": "واحد",
        "price": "قیمت (تومان)",
        "competitor_price": ("قیمت ارزانترین رقیب" if cheapest else f"قیمت رقبا ({market_label})"),
        "competitor_price_digikala": "قیمت رقبا (دیجی‌کالا)",
        "competitor_price_technolife": "قیمت رقبا (تکنولایف)",
        "price_diff": ("اختلاف قیمت با ارزانترین رقیب" if cheapest else "اختلاف قیمت با رقبا"),
        "suggested_price": "قیمت پیشنهادی (تومان)",
        "suggested_price_change": (
            "تغییرات قیمت ارزانترین رقیب" if cheapest else "تغییرات قیمت رقبا"
        ),
        "stock": "موجودی",
    }
    return headers[column]


class ExportService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._products = ProductRepository(session)
        self._listings = CompetitorRepository(session)

    # ── products ────────────────────────────────────────────────────────

    def products_csv(
        self,
        *,
        filters: ProductFilters,
        sort: ProductSort,
        columns: list[str] | None = None,
        market: str | None = None,
        scope: str | None = None,
        excel_sep: bool = False,
    ) -> StreamingResponse:
        if self._products.count(filters=filters) > EXPORT_MAX_ROWS:
            raise ExportTooLargeError
        settings = SettingsService(self._session)
        threshold = settings.get_threshold()
        formulas = settings.get_suggested_price_formulas()
        weights: dict[str, float] = {}
        for item in formulas:
            top_group = item.get("top_group")
            weight = item.get("weight")
            if isinstance(top_group, str) and weight is not None:
                weights[top_group] = float(str(weight))
        # The catalog always defaults to the cheapest available competitor price.
        selected_market = market or "best"
        if selected_market not in MARKET_LABELS:
            selected_market = "digikala"
        selected_columns = _normalize_columns(columns)
        output_columns = _output_columns(selected_columns, scope=scope)
        # Persian output is RTL: columns are emitted right-to-left so the first
        # logical column (ردیف) appears at the visual right edge.
        rtl_columns = list(reversed(output_columns))
        headers = tuple(_header_for(col, selected_market) for col in rtl_columns)
        rows = self._product_rows(
            filters=filters,
            sort=sort,
            threshold=threshold,
            weights=weights,
            market=selected_market,
            columns=rtl_columns,
        )
        if scope == "filtered" or (scope is None and _has_filters(filters)):
            filename_kind = "products-filtered"
        elif scope == "all":
            filename_kind = "products-all"
        else:
            filename_kind = "products"
        return csv_response(_filename(filename_kind), headers, rows, excel_sep=excel_sep)

    def _product_rows(
        self,
        *,
        filters: ProductFilters,
        sort: ProductSort,
        threshold: int,
        weights: dict[str, float],
        market: str,
        columns: list[str],
    ) -> Iterator[Sequence[str]]:
        competitors = CompetitorService(self._session)
        row_number = 0
        for batch in self._products.iter_batches(filters=filters, sort=sort):
            prices = competitors.prices_for_products({product.id for product in batch})
            for product in batch:
                row_number += 1
                yield self._product_row(
                    row_number=row_number,
                    product=product,
                    prices=prices.get(product.id, []),
                    threshold=threshold,
                    weights=weights,
                    market=market,
                    columns=columns,
                )

    def _product_row(
        self,
        *,
        row_number: int,
        product: Product,
        prices: list[CompetitorPriceOut],
        threshold: int,
        weights: dict[str, float],
        market: str,
        columns: list[str],
    ) -> Sequence[str]:
        top = _top_group(product.main_group_name)
        brand = _brand_of(product.main_group_name, top)
        base_price = float(product.price or 0)

        exact_mode = product.pricing_mode == "exact_competitor"
        # Both modes use the same category-scoped store slots; only the formula
        # consuming the picked price differs.
        tracked_stores = stores_for_top_group(top)

        def competitor_text(store: str | None) -> str:
            competitor = next((p for p in prices if p.store == store), None) if store else None
            amount: float | None = None
            if competitor and competitor.price is not None:
                toman = _to_toman(competitor.price, competitor.currency)
                if toman is not None:
                    amount = float(toman)
            fresh = bool(competitor and competitor.is_fresh and amount is not None)
            if fresh and amount is not None:
                return format_amount(amount)
            status = competitor.status if competitor else None
            return COMPETITOR_STATUS_LABELS.get(str(status) if status else "", "لینک ثبت نشده")

        if market == "best":
            # The CSV column is labelled "cheapest rival", so use the same rule
            # as the table: the priced link with the lowest toman amount. When
            # nothing is priced, keep the first link so its status is displayed.
            linked = [
                next((p for p in prices if p.store == store), None) for store in tracked_stores
            ]
            available = [p for p in linked if p is not None]
            competitor = _cheapest_priced(available) or (available[0] if available else None)
        else:
            competitor = (
                next((p for p in prices if p.store == market), None)
                if market in tracked_stores
                else None
            )
        amount: float | None = None
        if competitor and competitor.price is not None:
            toman = _to_toman(competitor.price, competitor.currency)
            if toman is not None:
                amount = float(toman)
        fresh = bool(competitor and competitor.is_fresh and amount is not None)

        if fresh and amount is not None:
            competitor_price_text = format_amount(amount)
        else:
            status = competitor.status if competitor else None
            competitor_price_text = COMPETITOR_STATUS_LABELS.get(
                str(status) if status else "", "لینک ثبت نشده"
            )

        pct = _diff_percent(base_price, amount) if exact_mode and fresh else None
        if not exact_mode or pct is None:
            price_diff_text = "—"
        else:
            rounded = round(pct)
            if rounded == 0:
                price_diff_text = "بدون اختلاف"
            else:
                word = "گران‌تر" if pct > 0 else "ارزان‌تر"
                price_diff_text = f"{_format_whole_percent_magnitude(pct)} {word}"

        weight = weights.get(top) if top is not None else None
        if fresh:
            if exact_mode:
                raw_suggested = _suggested_price_for(base_price, amount, weight)
            else:
                raw_suggested = _suggested_price_from_daily_change(
                    base_price, competitor.price_change_percent if competitor else None, weight
                )
        else:
            raw_suggested = None
        decrease = (
            float(product.allowed_decrease_percent)
            if product.allowed_decrease_percent is not None
            else None
        )
        increase = (
            float(product.allowed_increase_percent)
            if product.allowed_increase_percent is not None
            else None
        )
        suggested = _apply_price_bounds(base_price, raw_suggested, decrease, increase)
        suggested_text = format_amount(suggested) if suggested is not None else "—"

        # Daily change of the selected competitor price, not the suggested-price delta.
        daily_change: float | None = None
        if competitor is not None:
            daily_change = competitor.price_change_percent
        if daily_change is None:
            daily_change_text = "—"
        else:
            rounded_c = round(daily_change * 10) / 10
            if rounded_c == 0:
                daily_change_text = "بدون تغییر"
            else:
                word = "افزایش" if daily_change > 0 else "کاهش"
                daily_change_text = f"{_format_percent_magnitude(daily_change)} {word}"

        brand_parts = [part for part in [brand, product.sub_group_name] if part]
        brand_text = " - ".join(brand_parts) if brand_parts else "—"

        values = {
            "row": format_amount(row_number),
            "name": product.name,
            "sku": product.sku,
            "category": top or "—",
            "brand": brand_text,
            "unit": product.unit_name or "—",
            "price": format_amount(product.price),
            "competitor_price": competitor_price_text,
            "competitor_price_digikala": (competitor_text("digikala") if exact_mode else "—"),
            "competitor_price_technolife": (competitor_text("technolife") if exact_mode else "—"),
            "price_diff": price_diff_text,
            "suggested_price": suggested_text,
            "suggested_price_change": daily_change_text,
            "stock": format_amount(product.stock),
        }
        return [values[col] for col in columns]

    # ── competitor listings ─────────────────────────────────────────────

    def competitor_listings_csv(
        self,
        *,
        filters: ProductFilters,
        store: str | None,
        status: str | None,
        is_active: bool | None,
        excel_sep: bool = False,
    ) -> StreamingResponse:
        total = self._listings.count_export(
            filters=filters,
            store=store,
            status=status,
            is_active=is_active,
        )
        if total > EXPORT_MAX_ROWS:
            raise ExportTooLargeError
        rows = self._listing_rows(
            filters=filters,
            store=store,
            status=status,
            is_active=is_active,
        )
        # RTL CSV: mirror the table order right-to-left like the products export.
        headers = tuple(reversed(LISTING_HEADERS))
        rtl_rows = (list(reversed(row)) for row in rows)
        return csv_response(
            _filename("competitor-listings"),
            headers,
            rtl_rows,
            excel_sep=excel_sep,
        )

    def _listing_rows(
        self,
        *,
        filters: ProductFilters,
        store: str | None,
        status: str | None,
        is_active: bool | None,
    ) -> Iterator[Sequence[str]]:
        competitors = CompetitorService(self._session)
        for batch in self._listings.iter_export_batches(
            filters=filters,
            store=store,
            status=status,
            is_active=is_active,
        ):
            details = {
                detail.id: detail
                for detail in competitors.details_for_listings(
                    [listing for listing, _product in batch]
                )
            }
            for listing, product in batch:
                detail = details.get(listing.id)
                if detail is None:  # pragma: no cover — every row has a detail
                    continue
                yield self._listing_row(listing, product, detail)

    def _listing_row(
        self,
        listing: CompetitorListing,
        product: Product,
        detail: CompetitorListingOut,
    ) -> Sequence[str]:
        effective = _to_toman(detail.effective_price, detail.effective_currency)
        previous = _to_toman(detail.previous_price, detail.previous_currency)
        return [
            format_amount(product.id),
            product.name,
            product.sku,
            _top_group(product.main_group_name) or "",
            STORE_LABELS.get(listing.store, listing.store),
            listing.url,
            LISTING_STATUS_LABELS.get(listing.status, listing.status),
            format_bool(listing.is_active),
            format_amount(effective),
            format_bool(detail.effective_in_stock),
            format_bool(detail.price_is_fresh),
            format_percent(detail.price_change_percent),
            format_amount(previous),
            format_jalali_datetime(detail.previous_observed_at),
            format_jalali_datetime(listing.last_success_at),
            listing.last_error or "",
        ]

    # ── reports ─────────────────────────────────────────────────────────

    def report_csv(
        self,
        *,
        kind: ReportKind,
        period: str,
        from_date: date | None,
        to_date: date | None,
        sale_type_id: int | None,
        top_group: TopGroup | None,
        q: str,
        view: ReportView,
        excel_sep: bool = False,
    ) -> StreamingResponse:
        """CSV for the active report filters, in the same view the page shows."""
        report = ReportService(self._session).get(
            kind=kind,
            period=period,
            from_date=from_date,
            to_date=to_date,
            sale_type_id=sale_type_id,
            top_group=top_group,
            q=q,
            view=view,
        )
        quantity_header = "تعداد فروخته‌شده" if kind == "sale" else "تعداد خریداری‌شده"
        filename = _filename(f"report-{kind}")
        if view == "product":
            product_headers = (
                "کالا",
                "کد کالا",
                quantity_header,
                "مبلغ (تومان)",
                "سهم مبلغ",
            )
            return csv_response(
                filename,
                tuple(reversed(product_headers)),
                (
                    tuple(
                        reversed(
                            (
                                product.name,
                                product.sku or "",
                                format_amount(product.quantity),
                                format_amount(product.amount),
                                f"{format_amount(product.share_percent)}٪",
                            )
                        )
                    )
                    for product in report.products
                ),
                excel_sep=excel_sep,
            )

        def invoice_rows() -> Iterator[Sequence[str]]:
            for invoice in report.invoices:
                yield tuple(
                    reversed(
                        (
                            (format_amount(invoice.number) if invoice.number is not None else ""),
                            format_amount(invoice.amount),
                            to_persian_digits(invoice.sale_type_title or ""),
                            format_jalali_date(invoice.date),
                            invoice.counterparty or "",
                        )
                    )
                )

        return csv_response(
            filename,
            tuple(reversed(REPORT_INVOICE_HEADERS)),
            invoice_rows(),
            excel_sep=excel_sep,
        )
