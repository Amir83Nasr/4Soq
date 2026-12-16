"""Dashboard activity — sale/purchase totals, daily trend, and category shares.

Parsina's invoice list already carries `NetTotal` per invoice, so the totals and
the daily trend need only two list requests. Category shares need the product
lines of the sale invoices, which cost one detail request per invoice; that scan
is capped so one dashboard request stays bounded.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from app.core.config import ParsinaSettings, get_parsina_settings, get_settings
from app.core.top_groups import TOP_GROUPS, top_group_of
from app.integrations.activity_demo import demo_activity
from app.integrations.parsina import (
    ParsinaClient,
    ParsinaError,
    field,
    integer,
    invoice_details_many,
    parsina_client,
)
from app.repositories import ProductRepository
from app.schemas import (
    ActivityCategoryOut,
    ActivityPointOut,
    CardexPeriod,
    DashboardActivityOut,
)
from app.services.cardex import (
    TEHRAN_OFFSET,
    available_periods,
    invoice_date,
    jalali_date,
    select_window,
    toman_from_rial,
)
from app.services.parsina_connection import resolve_parsina_settings

if TYPE_CHECKING:
    from httpx import BaseTransport
    from sqlalchemy.orm import Session

log = logging.getLogger("charsooq.dashboard_activity")

# One sale invoice costs one detail request. Cap the category scan; totals and
# the trend still cover every invoice in the window.
# shortcut: category shares cover the first 200 sale invoices, widen by storing
# aggregated invoice lines during sync if larger catalogs need exact shares.
MAX_DETAIL_INVOICES = 200


class DashboardActivityService:
    def __init__(
        self,
        session: Session,
        *,
        settings: ParsinaSettings | None = None,
        transport: BaseTransport | None = None,
    ) -> None:
        self._session = session
        self._products = ProductRepository(session)
        self._settings = settings
        self._transport = transport

    def get(
        self,
        *,
        period: str,
        from_date: date | None = None,
        to_date: date | None = None,
        include_categories: bool = True,
    ) -> DashboardActivityOut:
        today = (datetime.now(UTC) + TEHRAN_OFFSET).date()
        periods = available_periods(today=today)
        window = select_window(
            period,
            periods=periods,
            from_date=from_date,
            to_date=to_date,
        )

        app_settings = get_settings()
        simulated = (
            app_settings.app_env == "development" or app_settings.resolved_fixture_dir is not None
        )
        # The live no-category call (previous-period comparison) needs neither
        # the catalog scan nor the section maps.
        catalog = self._products.activity_catalog() if include_categories or simulated else []
        external_sections: dict[int, str] = {}
        sku_sections: dict[str, str] = {}
        section_weights: dict[str, int] = dict.fromkeys(TOP_GROUPS, 0)
        for row in catalog:
            section = top_group_of(row.main_group_name, row.main_group_id)
            if section is None:
                continue
            if include_categories and row.external_id is not None:
                external_sections[row.external_id] = section
            if include_categories and row.sku:
                sku_sections[row.sku] = section
            section_weights[section] += row.stock_value

        # Both simulations always fabricate the daily trend. The saved invoice
        # dumps cover only a fixed date range, so preferring them whenever a
        # window overlaps (the 30-day window always does) would zero-fill every
        # day the dumps miss, including today.
        if simulated:
            sale_by_day, purchase_by_day, category_totals = demo_activity(
                from_date=window.from_date,
                to_date=window.to_date,
                section_weights=section_weights,
            )
            return self._payload(
                window,
                periods=periods,
                configured=True,
                sale_by_day=sale_by_day,
                purchase_by_day=purchase_by_day,
                categories=(
                    self._categories_from_totals(category_totals) if include_categories else []
                ),
                categories_partial=False,
            )

        if self._settings is not None or self._transport is not None:
            settings = self._settings or get_parsina_settings()
        else:
            settings = resolve_parsina_settings(self._session).settings
        if not settings.is_configured:
            return self._empty(window, periods=periods, configured=False)

        sale_invoices, purchase_invoices, sale_details = self._live_details(
            settings,
            window=window,
            include_categories=include_categories,
        )
        sale_by_day, purchase_by_day = self._daily_totals(sale_invoices, purchase_invoices)
        categories = (
            self._categories_from_details(
                sale_details,
                external_sections=external_sections,
                sku_sections=sku_sections,
            )
            if include_categories
            else []
        )
        return self._payload(
            window,
            periods=periods,
            configured=True,
            sale_by_day=sale_by_day,
            purchase_by_day=purchase_by_day,
            categories=categories,
            categories_partial=(
                include_categories and len(self._active(sale_invoices)) > len(sale_details)
            ),
        )

    # ── SOURCES ──────────────────────────────────────────────

    @staticmethod
    def _active(invoices: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [invoice for invoice in invoices if field(invoice, "IsCancel") is not True]

    def _live_details(
        self,
        settings: ParsinaSettings,
        *,
        window: CardexPeriod,
        include_categories: bool,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[list[dict[str, Any]]]]:
        with parsina_client(settings, transport=self._transport) as client:
            sale_invoices = self._list(client, kind="sale", window=window)
            purchase_invoices = self._list(client, kind="purchase", window=window)
            if not include_categories:
                return sale_invoices, purchase_invoices, []
            active = self._active(sale_invoices)[:MAX_DETAIL_INVOICES]
            invoice_ids = [integer(field(invoice, "id")) for invoice in active]
            fetched = invoice_details_many(client, kind="sale", invoice_ids=invoice_ids)
            details = [rows for rows in fetched if rows is not None]
        return sale_invoices, purchase_invoices, details

    @staticmethod
    def _list(client: ParsinaClient, *, kind: str, window: CardexPeriod) -> list[dict[str, Any]]:
        try:
            return client.invoices(
                kind=kind,
                from_date=jalali_date(window.from_date),
                to_date=jalali_date(window.to_date),
            )
        except ParsinaError:
            # One direction failing must not hide the other.
            log.warning("dashboard %s invoice list unavailable", kind)
            return []

    # ── AGGREGATES ───────────────────────────────────────────

    def _daily_totals(
        self,
        sale_invoices: list[dict[str, Any]],
        purchase_invoices: list[dict[str, Any]],
    ) -> tuple[dict[date, int], dict[date, int]]:
        def collect(invoices: list[dict[str, Any]]) -> dict[date, int]:
            totals: dict[date, int] = {}
            for invoice in invoices:
                if field(invoice, "IsCancel") is True:
                    continue
                day = invoice_date(field(invoice, "Date"))
                if day is None:
                    continue
                totals[day] = totals.get(day, 0) + toman_from_rial(field(invoice, "NetTotal"))
            return totals

        return collect(sale_invoices), collect(purchase_invoices)

    @staticmethod
    def _categories_from_details(
        sale_details: list[list[dict[str, Any]]],
        *,
        external_sections: dict[int, str],
        sku_sections: dict[str, str],
    ) -> list[ActivityCategoryOut]:
        totals: dict[str, int] = {}
        for details in sale_details:
            for line in details:
                line_id = integer(field(line, "goodid", "goodId"))
                section = external_sections.get(line_id) if line_id is not None else None
                if section is None:
                    code = field(line, "goodcode", "goodCode")
                    section = sku_sections.get(str(code).strip()) if code is not None else None
                if section is None:
                    continue
                amount = toman_from_rial(field(line, "NetPrice", "PriceAfterOff", "TotalPrice"))
                totals[section] = totals.get(section, 0) + amount
        return DashboardActivityService._categories_from_totals(totals)

    @staticmethod
    def _categories_from_totals(totals: dict[str, int]) -> list[ActivityCategoryOut]:
        """The four catalog sections, zero-filled so the chart never invents «سایر»."""
        positive = {section: amount for section, amount in totals.items() if amount > 0}
        total = sum(positive.values())
        if total <= 0:
            return []
        return [
            ActivityCategoryOut(
                top_group=section,
                amount=positive.get(section, 0),
                percent=round(positive.get(section, 0) / total * 100, 1),
            )
            for section in TOP_GROUPS
        ]

    # ── RESPONSE ─────────────────────────────────────────────

    def _payload(
        self,
        window: CardexPeriod,
        *,
        periods: list[CardexPeriod],
        configured: bool,
        sale_by_day: dict[date, int],
        purchase_by_day: dict[date, int],
        categories: list[ActivityCategoryOut],
        categories_partial: bool,
    ) -> DashboardActivityOut:
        series: list[ActivityPointOut] = []
        day = window.from_date
        while day <= window.to_date:
            series.append(
                ActivityPointOut(
                    date=day,
                    sale=sale_by_day.get(day, 0),
                    purchase=purchase_by_day.get(day, 0),
                )
            )
            day += timedelta(days=1)
        return DashboardActivityOut(
            period=window.key,
            from_date=window.from_date,
            to_date=window.to_date,
            periods=periods,
            configured=configured,
            sale_total=sum(sale_by_day.values()),
            purchase_total=sum(purchase_by_day.values()),
            series=series,
            categories=categories,
            categories_partial=categories_partial,
        )

    def _empty(
        self, window: CardexPeriod, *, periods: list[CardexPeriod], configured: bool
    ) -> DashboardActivityOut:
        return self._payload(
            window,
            periods=periods,
            configured=configured,
            sale_by_day={},
            purchase_by_day={},
            categories=[],
            categories_partial=False,
        )
