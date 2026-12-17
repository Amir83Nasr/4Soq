"""Report services — sales and purchase invoice reports.

Parsina's invoice list carries the header fields (date, counterparty, sale
type, net total); the product lines live in each invoice's detail endpoint.
A report scans details for at most `MAX_DETAIL_INVOICES` invoices and marks
the payload partial beyond that, mirroring the dashboard activity chart.

Development and the Staging simulation read deterministic demo invoices
(`app.integrations.report_demo`) so the pages work without Parsina credentials;
every other environment reads the live API.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any, cast

from app.core.config import ParsinaSettings, get_parsina_settings, get_settings
from app.core.top_groups import TopGroup, top_group_of
from app.integrations.parsina import (
    ParsinaError,
    field,
    integer,
    invoice_details_many,
    parsina_client,
)
from app.integrations.report_demo import demo_report_invoices
from app.repositories import ProductRepository, SaleTypeRepository
from app.schemas import (
    CardexPeriod,
    ReportBreakdownOut,
    ReportInvoiceOut,
    ReportKind,
    ReportLineOut,
    ReportOut,
    ReportProductOut,
    ReportSaleTypeOut,
    ReportTotalsOut,
    ReportView,
)
from app.services.cardex import (
    TEHRAN_OFFSET,
    available_periods,
    invoice_date,
    jalali_date,
    select_window,
    toman_from_rial,
)
from app.services.invoice_amounts import (
    VatLookup,
    allocate_invoice_line_amounts,
    invoice_net_total_rial,
    line_net_rial,
    vat_lookup_keys,
    vat_rates_for_lines,
)
from app.services.parsina_connection import resolve_parsina_settings

if TYPE_CHECKING:
    from httpx import BaseTransport
    from sqlalchemy.orm import Session

log = logging.getLogger("charsooq.reports")

# One detail request per invoice; cap the scan so one report stays bounded.
# shortcut: product rows cover the first 200 invoices of the window, widen by
# storing aggregated invoice lines during sync if larger windows need exact rows.
MAX_DETAIL_INVOICES = 200
OTHER_CATEGORY = "سایر"
UNKNOWN_MODEL = "نامشخص"


def _quantity(raw: Any) -> float:
    try:
        return max(float(raw), 0.0)
    except (TypeError, ValueError):
        return 0.0


def _details(invoice: dict[str, Any]) -> list[dict[str, Any]]:
    rows = invoice.get("Details")
    if not isinstance(rows, list):
        return []
    typed = cast("list[Any]", rows)
    return [row for row in typed if isinstance(row, dict)]


def _title(raw: Any) -> str | None:
    text = str(raw).strip() if raw is not None else ""
    return text or None


def aggregate_products(invoices: list[ReportInvoiceOut]) -> list[ReportProductOut]:
    """Aggregate scanned invoice lines per product, highest amount first."""
    grouped: dict[tuple[int | None, str | None, str], dict[str, Any]] = {}
    for invoice in invoices:
        for line in invoice.lines:
            # Name is part of the key so two unidentified lines never merge.
            key = (line.good_id, line.sku, line.name)
            row = grouped.setdefault(
                key,
                {
                    "name": line.name,
                    "quantity": 0.0,
                    "amount": 0,
                    "invoices": set(),
                },
            )
            row["quantity"] += line.quantity
            row["amount"] += line.amount
            row["invoices"].add(invoice.id)
    total = sum(row["amount"] for row in grouped.values())
    return [
        ReportProductOut(
            good_id=good_id,
            sku=sku,
            name=row["name"],
            quantity=row["quantity"],
            amount=row["amount"],
            invoice_count=len(row["invoices"]),
            share_percent=round(row["amount"] / total * 100, 1) if total else 0.0,
        )
        for (good_id, sku, _name), row in sorted(
            grouped.items(), key=lambda item: item[1]["amount"], reverse=True
        )
    ]


def aggregate_breakdown(
    invoices: list[ReportInvoiceOut],
    *,
    external_categories: dict[int, str],
    sku_categories: dict[str, str],
) -> list[ReportBreakdownOut]:
    """Split scanned line amounts by catalog category and sale/purchase model.

    Categories and models are ordered by their report amount, highest first, so
    the chart's legend and axis stay stable for the same filtered report.
    """
    grouped: dict[tuple[str, str], int] = {}
    category_totals: dict[str, int] = {}
    model_totals: dict[str, int] = {}
    for invoice in invoices:
        model = invoice.sale_type_title or UNKNOWN_MODEL
        for line in invoice.lines:
            category = (
                (external_categories.get(line.good_id) if line.good_id is not None else None)
                or (sku_categories.get(line.sku) if line.sku else None)
                or OTHER_CATEGORY
            )
            amount = line.amount
            if amount <= 0:
                continue
            grouped[(category, model)] = grouped.get((category, model), 0) + amount
            category_totals[category] = category_totals.get(category, 0) + amount
            model_totals[model] = model_totals.get(model, 0) + amount
    categories = sorted(category_totals, key=lambda item: (-category_totals[item], item))
    models = sorted(model_totals, key=lambda item: (-model_totals[item], item))
    rows: list[ReportBreakdownOut] = []
    for category in categories:
        for model in models:
            amount = grouped.get((category, model), 0)
            if amount > 0:
                rows.append(ReportBreakdownOut(category=category, model=model, amount=amount))
    return rows


class ReportService:
    def __init__(
        self,
        session: Session,
        *,
        settings: ParsinaSettings | None = None,
        transport: BaseTransport | None = None,
    ) -> None:
        self._session = session
        self._products = ProductRepository(session)
        self._sale_types = SaleTypeRepository(session)
        self._settings = settings
        self._transport = transport

    def get(
        self,
        *,
        kind: ReportKind,
        period: str = "30_days",
        from_date: date | None = None,
        to_date: date | None = None,
        sale_type_id: int | None = None,
        top_group: TopGroup | None = None,
        q: str = "",
        view: ReportView = "invoice",
    ) -> ReportOut:
        today = (datetime.now(UTC) + TEHRAN_OFFSET).date()
        periods = available_periods(today=today)
        window = select_window(
            period,
            periods=periods,
            from_date=from_date,
            to_date=to_date,
        )

        # Sale types also label purchase invoices (their SaleTypeId), so both
        # reports break down by the same model titles.
        sale_type_rows = self._sale_types.list()
        titles = {row.id: row.title for row in sale_type_rows}
        configured, invoices, partial = self._invoices(
            kind=kind,
            window=window,
            titles=titles,
            sale_type_id=sale_type_id if kind == "sale" else None,
        )

        category_lookup: tuple[dict[int, str], dict[str, str]] | None = None
        if top_group is not None:
            category_lookup = self._category_lookup()
            invoices = self._filter_top_group(invoices, top_group, lookup=category_lookup)

        needle = q.strip()
        filtered = [invoice for invoice in invoices if self._matches(invoice, needle)]
        products = aggregate_products(filtered)
        breakdown: list[ReportBreakdownOut] = []
        if any(invoice.lines for invoice in filtered):
            if category_lookup is None:
                category_lookup = self._category_lookup()
            external_categories, sku_categories = category_lookup
            breakdown = aggregate_breakdown(
                filtered,
                external_categories=external_categories,
                sku_categories=sku_categories,
            )
        options = self._sale_type_options(kind, titles, invoices)
        totals = ReportTotalsOut(
            amount=sum(invoice.amount for invoice in filtered),
            quantity=sum(invoice.quantity for invoice in filtered),
            invoice_count=len(filtered),
            product_count=len(products),
        )
        return ReportOut(
            kind=kind,
            view=view,
            period=window.key,
            from_date=window.from_date,
            to_date=window.to_date,
            periods=periods,
            configured=configured,
            partial=partial,
            sale_types=options,
            totals=totals,
            invoices=filtered if view == "invoice" else [],
            products=products if view == "product" else [],
            breakdown=breakdown,
        )

    # ── SOURCES ──────────────────────────────────────────────

    def _effective_settings(self) -> ParsinaSettings:
        if self._settings is not None or self._transport is not None:
            return self._settings or get_parsina_settings()
        return resolve_parsina_settings(self._session).settings

    def header_totals(
        self,
        *,
        kind: ReportKind,
        from_date: date,
        to_date: date,
        sale_type_id: int | None = None,
    ) -> tuple[bool, int | None, int | None]:
        """Header-only totals for one window: (configured, amount, invoice count).

        Used for the AI previous-period comparison: one invoice-list request,
        no detail scan. `None` totals mean the list was unavailable.
        """
        app_settings = get_settings()
        if app_settings.app_env == "development" or app_settings.resolved_fixture_dir is not None:
            window = CardexPeriod(
                key="custom",
                label="بازه مقایسه",
                from_date=from_date,
                to_date=to_date,
            )
            _, invoices, _ = self._invoices(
                kind=kind,
                window=window,
                titles={},
                sale_type_id=sale_type_id,
            )
            return True, sum(invoice.amount for invoice in invoices), len(invoices)

        settings = self._effective_settings()
        if not settings.is_configured:
            return False, None, None
        try:
            with parsina_client(settings, transport=self._transport) as client:
                headers = client.invoices(
                    kind=kind,
                    from_date=jalali_date(from_date),
                    to_date=jalali_date(to_date),
                )
        except ParsinaError:
            log.warning("report %s comparison invoice list unavailable", kind)
            return True, None, None
        active = [header for header in headers if field(header, "IsCancel") is not True]
        if sale_type_id is not None:
            active = [
                header for header in active if integer(field(header, "SaleTypeId")) == sale_type_id
            ]
        amount = sum(toman_from_rial(field(header, "NetTotal")) for header in active)
        return True, amount, len(active)

    def _invoices(
        self,
        *,
        kind: str,
        window: CardexPeriod,
        titles: dict[int, str],
        sale_type_id: int | None,
    ) -> tuple[bool, list[ReportInvoiceOut], bool]:
        app_settings = get_settings()
        if app_settings.app_env == "development" or app_settings.resolved_fixture_dir is not None:
            raw = demo_report_invoices(
                kind=kind,
                from_date=window.from_date,
                to_date=window.to_date,
                products=self._products.report_catalog(),
                sale_types=self._sale_types.list(),
            )
            details_list = [_details(invoice) for invoice in raw]
            vat_lookup = self._vat_lookup(details_list)
            invoices = [
                self._invoice(
                    invoice,
                    details,
                    kind=kind,
                    titles=titles,
                    vat_lookup=vat_lookup,
                )
                for invoice, details in zip(raw, details_list, strict=True)
            ]
            if sale_type_id is not None:
                invoices = [row for row in invoices if row.sale_type_id == sale_type_id]
            return True, invoices, False

        settings = self._effective_settings()
        if not settings.is_configured:
            return False, [], False

        headers: list[dict[str, Any]] = []
        with parsina_client(settings, transport=self._transport) as client:
            try:
                headers = client.invoices(
                    kind=kind,
                    from_date=jalali_date(window.from_date),
                    to_date=jalali_date(window.to_date),
                )
            except ParsinaError:
                log.warning("report %s invoice list unavailable", kind)

            active = [header for header in headers if field(header, "IsCancel") is not True]
            if sale_type_id is not None:
                active = [
                    header
                    for header in active
                    if integer(field(header, "SaleTypeId")) == sale_type_id
                ]
            scanned = active[:MAX_DETAIL_INVOICES]
            invoice_ids = [integer(field(header, "id")) for header in scanned]
            details_list = invoice_details_many(client, kind=kind, invoice_ids=invoice_ids)
            resolved_details = [details or [] for details in details_list]
            vat_lookup = self._vat_lookup(resolved_details)
            invoices = [
                self._invoice(
                    header,
                    details,
                    kind=kind,
                    titles=titles,
                    vat_lookup=vat_lookup,
                )
                for header, details in zip(scanned, resolved_details, strict=True)
            ]
        return True, invoices, len(active) > len(scanned)

    def _vat_lookup(self, details_list: list[list[dict[str, Any]]]) -> VatLookup:
        lines = [line for details in details_list for line in details]
        external_ids, skus = vat_lookup_keys(lines)
        return self._products.vat_rates(external_ids=external_ids, skus=skus)

    def _invoice(
        self,
        invoice: dict[str, Any],
        details: list[dict[str, Any]],
        *,
        kind: str,
        titles: dict[int, str],
        vat_lookup: VatLookup | None = None,
    ) -> ReportInvoiceOut:
        net_total = invoice_net_total_rial(invoice)
        line_amounts = allocate_invoice_line_amounts(
            [line_net_rial(line) for line in details],
            net_total_rial=net_total,
            vat_rates=vat_rates_for_lines(details, lookup=vat_lookup),
        )
        lines = [
            self._line(line, amount=amount)
            for line, amount in zip(details, line_amounts, strict=True)
        ]
        sale_type_id = integer(field(invoice, "SaleTypeId"))
        sale_type_title = titles.get(sale_type_id) if sale_type_id is not None else None
        counterparty = (
            field(invoice, "BuyerName") if kind == "sale" else field(invoice, "SellerName")
        )
        amount = toman_from_rial(field(invoice, "NetTotal"))
        return ReportInvoiceOut(
            id=integer(field(invoice, "id")) or 0,
            number=integer(field(invoice, "Number")),
            date=invoice_date(field(invoice, "Date")),
            counterparty=_title(counterparty),
            sale_type_id=sale_type_id,
            sale_type_title=sale_type_title or _title(field(invoice, "SaleTerms")),
            quantity=sum(line.quantity for line in lines),
            amount=amount or sum(line.amount for line in lines),
            lines=lines,
        )

    @staticmethod
    def _line(line: dict[str, Any], *, amount: int) -> ReportLineOut:
        sku = _title(field(line, "goodcode", "goodCode"))
        return ReportLineOut(
            good_id=integer(field(line, "goodid", "goodId")),
            sku=sku,
            name=_title(field(line, "goodname", "goodName")) or sku or "—",
            quantity=_quantity(field(line, "TotalCount", "Count")),
            amount=amount,
        )

    # ── HELPERS ──────────────────────────────────────────────

    def _category_lookup(self) -> tuple[dict[int, str], dict[str, str]]:
        """Product external id and SKU → catalog category (دسته‌بندی)."""
        external: dict[int, str] = {}
        sku: dict[str, str] = {}
        for row in self._products.activity_catalog():
            section = top_group_of(row.main_group_name, row.main_group_id)
            if section is None:
                continue
            if row.external_id is not None:
                external[row.external_id] = section
            if row.sku:
                sku[row.sku] = section
        return external, sku

    def _filter_top_group(
        self,
        invoices: list[ReportInvoiceOut],
        top_group: TopGroup,
        *,
        lookup: tuple[dict[int, str], dict[str, str]] | None = None,
    ) -> list[ReportInvoiceOut]:
        """Keep only lines whose catalog section matches; drop empty invoices."""
        external_sections, sku_sections = lookup if lookup is not None else self._category_lookup()

        filtered: list[ReportInvoiceOut] = []
        for invoice in invoices:
            lines = [
                line
                for line in invoice.lines
                if self._line_section(line, external_sections, sku_sections) == top_group
            ]
            if not lines:
                continue
            filtered.append(
                invoice.model_copy(
                    update={
                        "lines": lines,
                        "quantity": sum(line.quantity for line in lines),
                        "amount": sum(line.amount for line in lines),
                    }
                )
            )
        return filtered

    @staticmethod
    def _line_section(
        line: ReportLineOut,
        external_sections: dict[int, str],
        sku_sections: dict[str, str],
    ) -> str | None:
        if line.good_id is not None:
            section = external_sections.get(line.good_id)
            if section is not None:
                return section
        if line.sku:
            return sku_sections.get(line.sku.strip())
        return None

    @staticmethod
    def _matches(invoice: ReportInvoiceOut, needle: str) -> bool:
        if not needle:
            return True
        lowered = needle.casefold()
        if invoice.number is not None and lowered in str(invoice.number):
            return True
        if invoice.counterparty and lowered in invoice.counterparty.casefold():
            return True
        if invoice.sale_type_title and lowered in invoice.sale_type_title.casefold():
            return True
        return any(
            lowered in line.name.casefold() or bool(line.sku and lowered in line.sku.casefold())
            for line in invoice.lines
        )

    @staticmethod
    def _sale_type_options(
        kind: str,
        titles: dict[int, str],
        invoices: list[ReportInvoiceOut],
    ) -> list[ReportSaleTypeOut]:
        if kind != "sale":
            return []
        merged = dict(titles)
        for invoice in invoices:
            if invoice.sale_type_id is not None and invoice.sale_type_title:
                merged.setdefault(invoice.sale_type_id, invoice.sale_type_title)
        return [
            ReportSaleTypeOut(id=sale_type_id, title=title)
            for sale_type_id, title in sorted(merged.items())
        ]


def _percent_change(current: float, previous: float) -> float | None:
    if previous <= 0:
        return None
    return round((current - previous) / previous * 100, 1)


def _share_percent(amount: int, total: int) -> float:
    return round(amount / total * 100, 1) if total > 0 else 0.0


def _report_trend(
    invoices: list[ReportInvoiceOut], *, from_date: date, to_date: date
) -> dict[str, object]:
    """Bounded trend: zero-filled days for short windows, weeks for long ones."""
    days = (to_date - from_date).days + 1
    if days <= 31:
        by_day: dict[date, list[int]] = {}
        for invoice in invoices:
            if invoice.date is None or invoice.date < from_date or invoice.date > to_date:
                continue
            bucket = by_day.setdefault(invoice.date, [0, 0])
            bucket[0] += invoice.amount
            bucket[1] += 1
        points: list[dict[str, object]] = []
        day = from_date
        while day <= to_date:
            amount, count = by_day.get(day, [0, 0])
            points.append(
                {
                    "date": jalali_date(day),
                    "amount": amount,
                    "invoice_count": count,
                }
            )
            day += timedelta(days=1)
        return {"granularity": "day", "points": points}

    weekly: list[dict[str, object]] = []
    start = from_date
    while start <= to_date:
        end = min(start + timedelta(days=6), to_date)
        amount = 0
        count = 0
        for invoice in invoices:
            if invoice.date is None or invoice.date < start or invoice.date > end:
                continue
            amount += invoice.amount
            count += 1
        weekly.append(
            {
                "from": jalali_date(start),
                "to": jalali_date(end),
                "amount": amount,
                "invoice_count": count,
            }
        )
        start = end + timedelta(days=1)
    return {"granularity": "week", "points": weekly}


class ReportAnalysisService:
    """Bounded, privacy-safe context for the report AI analysis."""

    def __init__(self, session: Session) -> None:
        self._reports = ReportService(session)

    def build(
        self,
        *,
        kind: ReportKind,
        period: str = "30_days",
        from_date: date | None = None,
        to_date: date | None = None,
        sale_type_id: int | None = None,
        top_group: TopGroup | None = None,
        q: str = "",
    ) -> dict[str, Any]:
        # The analysis needs the product lines, which only the invoice view
        # returns; the requested page view does not change the context.
        report = self._reports.get(
            kind=kind,
            period=period,
            from_date=from_date,
            to_date=to_date,
            sale_type_id=sale_type_id,
            top_group=top_group,
            q=q,
            view="invoice",
        )
        products = aggregate_products(report.invoices)
        totals = report.totals
        days = (report.to_date - report.from_date).days + 1

        model_totals: dict[str, int] = {}
        model_invoices: dict[str, int] = {}
        for invoice in report.invoices:
            title = invoice.sale_type_title or UNKNOWN_MODEL
            model_totals[title] = model_totals.get(title, 0) + invoice.amount
            model_invoices[title] = model_invoices.get(title, 0) + 1
        models = [
            {
                "title": title,
                "amount": amount,
                "invoice_count": model_invoices[title],
                "share_percent": _share_percent(amount, totals.amount),
            }
            for title, amount in sorted(model_totals.items(), key=lambda item: (-item[1], item[0]))
        ]

        category_totals: dict[str, int] = {}
        breakdown_total = 0
        for row in report.breakdown:
            category_totals[row.category] = category_totals.get(row.category, 0) + row.amount
            breakdown_total += row.amount
        categories = [
            {
                "category": category,
                "amount": amount,
                "share_percent": _share_percent(amount, breakdown_total),
            }
            for category, amount in sorted(
                category_totals.items(), key=lambda item: (-item[1], item[0])
            )
        ]
        breakdown_cells = [
            {
                "category": row.category,
                "model": row.model,
                "amount": row.amount,
                "share_percent": _share_percent(row.amount, breakdown_total),
            }
            for row in sorted(report.breakdown, key=lambda item: -item.amount)[:15]
        ]

        current_days = days
        previous_to = report.from_date - timedelta(days=1)
        previous_from = previous_to - timedelta(days=current_days - 1)
        comparison: dict[str, Any] = {
            "available": False,
            "previous_period": {
                "from": jalali_date(previous_from),
                "to": jalali_date(previous_to),
            },
            "previous_amount": None,
            "previous_invoice_count": None,
            "amount_change_percent": None,
            "invoice_count_change_percent": None,
            "reason": None,
        }
        previous_amount: int | None = None
        if top_group is not None or q.strip():
            comparison["reason"] = (
                "مقایسه با دوره قبل برای گزارش‌های فیلترشده با دسته‌بندی یا جست‌وجو ممکن نیست."
            )
        elif not report.configured:
            comparison["reason"] = "اتصال پارسینا تنظیم نشده است؛ مقایسه با دوره قبل ممکن نیست."
        else:
            configured_previous, previous_amount, previous_count = self._reports.header_totals(
                kind=kind,
                from_date=previous_from,
                to_date=previous_to,
                sale_type_id=sale_type_id,
            )
            if not configured_previous or previous_amount is None or previous_count is None:
                comparison["reason"] = "داده دوره قبل در دسترس نیست؛ مقایسه ممکن نیست."
            else:
                comparison.update(
                    {
                        "available": True,
                        "previous_amount": previous_amount,
                        "previous_invoice_count": previous_count,
                        "amount_change_percent": _percent_change(totals.amount, previous_amount),
                        "invoice_count_change_percent": _percent_change(
                            totals.invoice_count, previous_count
                        ),
                    }
                )

        notes: list[str] = []
        if not report.configured:
            notes.append("اتصال پارسینا تنظیم نشده است؛ داده‌ای برای تحلیل در دسترس نیست.")
        if report.partial:
            notes.append(
                "اسکن جزئیات فاکتورها به سقف ۲۰۰ فاکتور رسید؛ محصولات، دسته‌بندی‌ها و "
                "مدل‌ها ممکن است کامل نباشند."
            )
        if report.configured and report.invoices and not report.breakdown:
            notes.append("جزئیات اقلام فاکتورها در دسترس نیست؛ تفکیک دسته‌بندی و مدل ممکن نیست.")
        if comparison["reason"]:
            notes.append(str(comparison["reason"]))
        elif previous_amount == 0:
            notes.append("در دوره قبل مبلغی ثبت نشده است؛ درصد تغییر مبلغ قابل محاسبه نیست.")
        app_settings = get_settings()
        if app_settings.app_env == "development" or app_settings.resolved_fixture_dir is not None:
            notes.append("داده گزارش شبیه‌سازی‌شده است و ممکن است نمایشی باشد.")

        sale_type_title = next(
            (option.title for option in report.sale_types if option.id == sale_type_id),
            None,
        )
        top_products = products[:10]
        top_product_share = sum(product.share_percent for product in top_products)
        return {
            "context_version": 2,
            "generated_at": jalali_date((datetime.now(UTC) + TEHRAN_OFFSET).date()),
            "report": {
                "kind": kind,
                "label": "گزارش فروش" if kind == "sale" else "گزارش خرید",
                "period": {
                    "from": jalali_date(report.from_date),
                    "to": jalali_date(report.to_date),
                    "days": days,
                    "label": next(
                        (item.label for item in report.periods if item.key == report.period),
                        report.period,
                    ),
                },
                "configured": report.configured,
                "partial": report.partial,
            },
            "filters": {
                "sale_type": sale_type_title,
                "top_group": top_group,
                "query": q.strip() or None,
            },
            "totals": {
                "amount": totals.amount,
                "quantity": round(totals.quantity, 3),
                "invoice_count": totals.invoice_count,
                "product_count": totals.product_count,
                "average_invoice": (
                    round(totals.amount / totals.invoice_count)
                    if totals.invoice_count > 0
                    else None
                ),
                "average_per_day": round(totals.amount / days) if days > 0 else None,
            },
            "comparison": comparison,
            "models": models,
            "categories": categories,
            "breakdown_cells": breakdown_cells,
            "top_products": [
                {
                    "name": product.name,
                    "sku": product.sku,
                    "quantity": product.quantity,
                    "amount": product.amount,
                    "invoice_count": product.invoice_count,
                    "share_percent": product.share_percent,
                }
                for product in top_products
            ],
            "product_concentration": {
                "product_count": totals.product_count,
                "top_1_share_percent": round(products[0].share_percent if products else 0.0, 1),
                "top_5_share_percent": round(
                    sum(product.share_percent for product in products[:5]), 1
                ),
                "top_10_share_percent": round(top_product_share, 1),
            },
            "trend": _report_trend(
                report.invoices, from_date=report.from_date, to_date=report.to_date
            ),
            "data_quality": {
                "currency": "Toman",
                "detail_scan_partial": report.partial,
                "comparison_available": bool(comparison["available"]),
                "notes": notes,
            },
        }
