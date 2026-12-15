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
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any, cast

from app.core.config import ParsinaSettings, get_parsina_settings, get_settings
from app.core.top_groups import TopGroup, top_group_of
from app.integrations.parsina import ParsinaClient, ParsinaError, field, integer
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
    allocate_invoice_line_amounts,
    invoice_net_total_rial,
    line_net_rial,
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

        sale_type_rows = self._sale_types.list() if kind == "sale" else []
        titles = {row.id: row.title for row in sale_type_rows}
        configured, invoices, partial = self._invoices(
            kind=kind,
            window=window,
            titles=titles,
            sale_type_id=sale_type_id if kind == "sale" else None,
        )

        if top_group is not None:
            invoices = self._filter_top_group(invoices, top_group)

        needle = q.strip()
        filtered = [invoice for invoice in invoices if self._matches(invoice, needle)]
        products = aggregate_products(filtered)
        breakdown: list[ReportBreakdownOut] = []
        if any(invoice.lines for invoice in filtered):
            external_categories, sku_categories = self._category_lookup()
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
            invoices = [
                self._invoice(invoice, _details(invoice), kind=kind, titles=titles)
                for invoice in raw
            ]
            if sale_type_id is not None:
                invoices = [row for row in invoices if row.sale_type_id == sale_type_id]
            return True, invoices, False

        if self._settings is not None or self._transport is not None:
            settings = self._settings or get_parsina_settings()
        else:
            settings = resolve_parsina_settings(self._session).settings
        if not settings.is_configured:
            return False, [], False

        headers: list[dict[str, Any]] = []
        with ParsinaClient(settings, transport=self._transport) as client:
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
            invoices = [
                self._invoice(
                    header,
                    self._details_for(client, kind=kind, header=header),
                    kind=kind,
                    titles=titles,
                )
                for header in scanned
            ]
        return True, invoices, len(active) > len(scanned)

    def _details_for(
        self,
        client: ParsinaClient,
        *,
        kind: str,
        header: dict[str, Any],
    ) -> list[dict[str, Any]]:
        invoice_id = integer(field(header, "id"))
        if invoice_id is None:
            return []
        try:
            return client.invoice_details(kind=kind, invoice_id=invoice_id)
        except ParsinaError:
            log.warning("report %s invoice %s details unavailable", kind, invoice_id)
            return []

    def _invoice(
        self,
        invoice: dict[str, Any],
        details: list[dict[str, Any]],
        *,
        kind: str,
        titles: dict[int, str],
    ) -> ReportInvoiceOut:
        net_total = invoice_net_total_rial(invoice)
        line_amounts = allocate_invoice_line_amounts(
            [line_net_rial(line) for line in details],
            net_total_rial=net_total,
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
        self, invoices: list[ReportInvoiceOut], top_group: TopGroup
    ) -> list[ReportInvoiceOut]:
        """Keep only lines whose catalog section matches; drop empty invoices."""
        external_sections, sku_sections = self._category_lookup()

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
            q=q,
            view="invoice",
        )
        products = aggregate_products(report.invoices)
        sale_totals: dict[str, int] = {}
        for invoice in report.invoices:
            title = invoice.sale_type_title or "نامشخص"
            sale_totals[title] = sale_totals.get(title, 0) + invoice.amount
        sale_type_title = next(
            (option.title for option in report.sale_types if option.id == sale_type_id),
            None,
        )
        return {
            "context_version": 1,
            "generated_at": datetime.now(UTC).isoformat(),
            "report": {
                "kind": kind,
                "label": "گزارش فروش" if kind == "sale" else "گزارش خرید",
                "period": {
                    "from": jalali_date(report.from_date),
                    "to": jalali_date(report.to_date),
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
                "query": q.strip() or None,
            },
            "totals": {
                "amount": report.totals.amount,
                "quantity": report.totals.quantity,
                "invoice_count": report.totals.invoice_count,
                "product_count": report.totals.product_count,
            },
            "sale_types": [
                {"title": title, "amount": amount}
                for title, amount in sorted(
                    sale_totals.items(), key=lambda item: item[1], reverse=True
                )
            ],
            "top_products": [
                {
                    "name": product.name,
                    "sku": product.sku,
                    "quantity": product.quantity,
                    "amount": product.amount,
                    "share_percent": product.share_percent,
                }
                for product in products[:10]
            ],
            "data_quality": {
                "currency": "Toman",
                "detail_scan_partial": report.partial,
            },
        }
