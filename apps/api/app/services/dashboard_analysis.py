"""Dashboard AI analysis context — bounded, privacy-safe aggregates.

The client names only the dashboard window and injects no prompt or data. This
service builds the JSON context from the same aggregates the dashboard shows
plus the previous equal-length window, sales/purchase KPI details, catalog
sections, inventory groups, stock alerts, product highlights, and the largest
fresh competitor price gaps.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.top_groups import TOP_GROUPS, top_group_of
from app.repositories import InventoryAlertRow, InventorySnapshotRow, ProductRepository
from app.schemas import CatalogSectionOut, DashboardActivityOut
from app.schemas.reports import ReportBreakdownOut, ReportOut, ReportProductOut
from app.services.cardex import TEHRAN_OFFSET, jalali_date
from app.services.competitor import STORE_LABELS
from app.services.dashboard import DashboardService
from app.services.dashboard_activity import DashboardActivityService
from app.services.reports import ReportService
from app.services.settings import SettingsService

DEFAULT_ANALYSIS_PERIOD = "7_days"
ALERT_PRODUCTS_LIMIT = 5
PRODUCT_LIST_LIMIT = 5
OTHER_CATEGORY = "سایر"


def _change_percent(current: float | None, previous: float | None) -> float | None:
    if current is None or previous is None or previous <= 0:
        return None
    return round((current - previous) / previous * 100, 1)


def _round_qty(value: float) -> float:
    return round(value, 3)


def _period_label(activity: DashboardActivityOut) -> str:
    label = next(
        (period.label for period in activity.periods if period.key == activity.period),
        None,
    )
    if label is not None:
        return str(label)
    return "بازه دلخواه" if activity.period == "custom" else str(activity.period)


def _alert(row: InventoryAlertRow) -> dict[str, object]:
    return {
        "name": row.name,
        "sku": row.sku,
        "stock": round(row.stock, 3),
        "price_toman": int(round(row.price)),
        "section": top_group_of(row.main_group_name, row.main_group_id),
        "group": row.main_group_name,
    }


def _breakdown_totals(rows: Sequence[ReportBreakdownOut]) -> dict[str, int]:
    totals: dict[str, int] = {}
    for row in rows:
        totals[row.category] = totals.get(row.category, 0) + row.amount
    return totals


def _product_key(product: ReportProductOut) -> str:
    if product.good_id is not None:
        return f"id:{product.good_id}"
    if product.sku:
        return f"sku:{product.sku}"
    return f"name:{product.name}"


def _report_available(report: ReportOut | None) -> bool:
    return report is not None and report.configured


def _category_totals(report: ReportOut | None) -> dict[str, int] | None:
    if report is None or not report.configured:
        return None
    return _breakdown_totals(report.breakdown)


def _metrics(report: ReportOut | None, *, amount: int | None) -> dict[str, Any]:
    if report is None or not report.configured:
        return {
            "available": False,
            "amount": amount,
            "invoice_count": None,
            "quantity": None,
            "product_count": None,
            "partial": False,
        }
    return {
        "available": True,
        "amount": amount,
        "invoice_count": report.totals.invoice_count,
        "quantity": _round_qty(report.totals.quantity),
        "product_count": report.totals.product_count,
        "partial": report.partial,
    }


class DashboardAnalysisService:
    def __init__(self, session: Session, *, reports: ReportService | None = None) -> None:
        self._session = session
        self._reports = reports

    def _category_analysis(
        self,
        *,
        sale_current: ReportOut | None,
        sale_previous: ReportOut | None,
        purchase_current: ReportOut | None,
        purchase_previous: ReportOut | None,
        catalog_sections: Sequence[CatalogSectionOut],
    ) -> list[dict[str, object]]:
        current_sale = _category_totals(sale_current)
        previous_sale = _category_totals(sale_previous)
        current_purchase = _category_totals(purchase_current)
        previous_purchase = _category_totals(purchase_previous)
        catalog = {section.top_group: section for section in catalog_sections if section.items > 0}
        totals = [
            dict_ if dict_ is not None else {}
            for dict_ in (current_sale, previous_sale, current_purchase, previous_purchase)
        ]
        names = [
            name
            for name in (*TOP_GROUPS, OTHER_CATEGORY)
            if name in catalog or any(name in totals_ for totals_ in totals)
        ]
        total_sale = sum(current_sale.values()) if current_sale is not None else 0
        rows: list[dict[str, object]] = []
        for name in names:
            sale_amount = current_sale.get(name, 0) if current_sale is not None else None
            previous_sale_amount = previous_sale.get(name, 0) if previous_sale is not None else None
            purchase_amount = (
                current_purchase.get(name, 0) if current_purchase is not None else None
            )
            previous_purchase_amount = (
                previous_purchase.get(name, 0) if previous_purchase is not None else None
            )
            section = catalog.get(name)
            rows.append(
                {
                    "section": name,
                    "sale_amount": sale_amount,
                    "previous_sale_amount": previous_sale_amount,
                    "sale_change_percent": _change_percent(sale_amount, previous_sale_amount),
                    "sale_share_percent": (
                        round(sale_amount / total_sale * 100, 1)
                        if sale_amount is not None and total_sale > 0
                        else None
                    ),
                    "purchase_amount": purchase_amount,
                    "previous_purchase_amount": previous_purchase_amount,
                    "purchase_change_percent": _change_percent(
                        purchase_amount, previous_purchase_amount
                    ),
                    "items": section.items if section is not None else 0,
                    "stock_value": section.stock_value if section is not None else 0,
                }
            )
        return rows

    def _product_lists(
        self,
        *,
        snapshot: Sequence[InventorySnapshotRow],
        threshold: int,
        sale_current: ReportOut | None,
        sale_previous: ReportOut | None,
        purchase_current: ReportOut | None,
    ) -> tuple[dict[str, object], dict[str, object]]:
        by_external = {row.external_id: row for row in snapshot if row.external_id is not None}
        by_sku = {row.sku: row for row in snapshot if row.sku}

        def match(row_external: int | None, row_sku: str | None) -> InventorySnapshotRow | None:
            if row_external is not None and row_external in by_external:
                return by_external[row_external]
            if row_sku and row_sku in by_sku:
                return by_sku[row_sku]
            return None

        def stock_fields(product: ReportProductOut) -> dict[str, object]:
            row = match(product.good_id, product.sku)
            if row is None:
                return {"stock": None, "section": None}
            return {
                "stock": _round_qty(row.stock),
                "section": top_group_of(row.main_group_name, row.main_group_id),
            }

        sale_products = (
            sale_current.products if sale_current is not None and sale_current.configured else []
        )
        sale_by_product = {_product_key(product): product for product in sale_products}

        def sold_product(row: InventorySnapshotRow) -> ReportProductOut | None:
            for key in (
                f"id:{row.external_id}" if row.external_id is not None else "",
                f"sku:{row.sku}" if row.sku else "",
            ):
                if key and key in sale_by_product:
                    return sale_by_product[key]
            return None

        groups: dict[str, list[tuple[InventorySnapshotRow, ReportProductOut | None]]] = {
            "out_of_stock_with_sales": [],
            "high_stock_low_sales": [],
            "low_stock_good_sales": [],
            "no_sales_in_period": [],
        }
        inventory_available = _report_available(sale_current)
        for row in snapshot:
            sold = sold_product(row)
            sold_quantity = sold.quantity if sold is not None else 0.0
            if sold_quantity <= 0:
                groups["no_sales_in_period"].append((row, None))
                continue
            if row.stock <= 0:
                groups["out_of_stock_with_sales"].append((row, sold))
            elif row.stock <= threshold:
                groups["low_stock_good_sales"].append((row, sold))
            elif sold_quantity <= row.stock:
                groups["high_stock_low_sales"].append((row, sold))

        def inventory_entry(
            row: InventorySnapshotRow, sold: ReportProductOut | None
        ) -> dict[str, object]:
            return {
                "name": row.name,
                "sku": row.sku,
                "stock": _round_qty(row.stock),
                "sold_quantity": _round_qty(sold.quantity if sold is not None else 0.0),
                "price_toman": int(round(row.price)),
                "section": top_group_of(row.main_group_name, row.main_group_id),
            }

        def stock_value(item: tuple[InventorySnapshotRow, ReportProductOut | None]) -> float:
            row = item[0]
            return row.stock * row.price

        def sold_amount(item: tuple[InventorySnapshotRow, ReportProductOut | None]) -> int:
            sold = item[1]
            return sold.amount if sold is not None else 0

        ordered = {
            "out_of_stock_with_sales": sorted(
                groups["out_of_stock_with_sales"],
                key=lambda item: (-sold_amount(item), item[0].name),
            ),
            "high_stock_low_sales": sorted(
                groups["high_stock_low_sales"],
                key=lambda item: (-stock_value(item), item[0].name),
            ),
            "low_stock_good_sales": sorted(
                groups["low_stock_good_sales"],
                key=lambda item: (-sold_amount(item), item[0].name),
            ),
            "no_sales_in_period": sorted(
                groups["no_sales_in_period"],
                key=lambda item: (-stock_value(item), item[0].name),
            ),
        }
        inventory_status: dict[str, object] = {"available": inventory_available}
        for name, items in ordered.items():
            inventory_status[name] = {
                "count": len(items) if inventory_available else None,
                "products": (
                    [inventory_entry(row, sold) for row, sold in items[:PRODUCT_LIST_LIMIT]]
                    if inventory_available
                    else []
                ),
            }

        def product_entry(product: ReportProductOut) -> dict[str, object]:
            return {
                "name": product.name,
                "sku": product.sku,
                "quantity": _round_qty(product.quantity),
                "amount": product.amount,
                "share_percent": product.share_percent,
                **stock_fields(product),
            }

        top_selling = [
            product_entry(product)
            for product in (sale_products[:PRODUCT_LIST_LIMIT] if inventory_available else [])
        ]
        purchase_products = (
            purchase_current.products
            if purchase_current is not None and purchase_current.configured
            else []
        )
        top_purchased = [
            product_entry(product) for product in purchase_products[:PRODUCT_LIST_LIMIT]
        ]

        change_entries: list[tuple[int, dict[str, object]]] = []
        if (
            sale_current is not None
            and sale_current.configured
            and sale_previous is not None
            and sale_previous.configured
        ):
            previous_by_product = {
                _product_key(product): product for product in sale_previous.products
            }
            current_by_product = sale_by_product
            for key in set(current_by_product) | set(previous_by_product):
                current = current_by_product.get(key)
                previous = previous_by_product.get(key)
                current_amount = current.amount if current is not None else 0
                previous_amount = previous.amount if previous is not None else 0
                delta = current_amount - previous_amount
                if delta == 0:
                    continue
                base = current if current is not None else previous
                if base is None:
                    continue
                change_entries.append(
                    (
                        delta,
                        {
                            "name": base.name,
                            "sku": base.sku,
                            "current_quantity": (
                                _round_qty(current.quantity) if current is not None else 0.0
                            ),
                            "current_amount": current_amount,
                            "previous_quantity": (
                                _round_qty(previous.quantity) if previous is not None else 0.0
                            ),
                            "previous_amount": previous_amount,
                            "amount_change_percent": _change_percent(
                                current_amount, previous_amount
                            ),
                            **stock_fields(base),
                        },
                    )
                )
        declining = [
            entry
            for _delta, entry in sorted(
                (item for item in change_entries if item[0] < 0),
                key=lambda item: (item[0], str(item[1]["name"])),
            )[:PRODUCT_LIST_LIMIT]
        ]
        rising = [
            entry
            for _delta, entry in sorted(
                (item for item in change_entries if item[0] > 0),
                key=lambda item: (-item[0], str(item[1]["name"])),
            )[:PRODUCT_LIST_LIMIT]
        ]

        purchased_low_sales: list[dict[str, object]] = []
        if _report_available(purchase_current) and inventory_available:
            candidates: list[tuple[float, dict[str, object]]] = []
            for product in purchase_products:
                sold = sale_by_product.get(_product_key(product))
                sold_quantity = sold.quantity if sold is not None else 0.0
                if sold_quantity >= product.quantity:
                    continue
                row = match(product.good_id, product.sku)
                stock = row.stock if row is not None else 0.0
                price = row.price if row is not None else 0.0
                candidates.append(
                    (
                        stock * price,
                        {
                            "name": product.name,
                            "sku": product.sku,
                            "purchased_quantity": _round_qty(product.quantity),
                            "sold_quantity": _round_qty(sold_quantity),
                            "stock": _round_qty(stock) if row is not None else None,
                            "section": (
                                top_group_of(row.main_group_name, row.main_group_id)
                                if row is not None
                                else None
                            ),
                        },
                    )
                )
            purchased_low_sales = [
                entry
                for _value, entry in sorted(
                    candidates,
                    key=lambda item: (-item[0], str(item[1]["name"])),
                )[:PRODUCT_LIST_LIMIT]
            ]

        return inventory_status, {
            "top_selling": top_selling,
            "top_purchased": top_purchased,
            "declining": declining,
            "rising": rising,
            "purchased_low_sales": purchased_low_sales,
        }

    def build(
        self,
        *,
        period: str = DEFAULT_ANALYSIS_PERIOD,
        from_date: date | None = None,
        to_date: date | None = None,
        include_details: bool = True,
    ) -> dict[str, Any]:
        settings = SettingsService(self._session)
        dashboard = DashboardService(self._session)
        threshold = settings.get_threshold()
        overview = dashboard.overview(low_stock_threshold=threshold)
        activity_service = DashboardActivityService(self._session)
        activity = activity_service.get(
            period=period,
            from_date=from_date,
            to_date=to_date,
        )

        days = (activity.to_date - activity.from_date).days + 1
        previous_to = activity.from_date - timedelta(days=1)
        previous_from = previous_to - timedelta(days=days - 1)
        previous = activity_service.get(
            period="custom",
            from_date=previous_from,
            to_date=previous_to,
            include_categories=False,
        )
        previous_available = activity.configured and previous.configured

        reports = self._reports if self._reports is not None else ReportService(self._session)
        sale_current: ReportOut | None = None
        purchase_current: ReportOut | None = None
        if include_details and activity.configured:
            sale_current = reports.get(
                kind="sale",
                period="custom",
                from_date=activity.from_date,
                to_date=activity.to_date,
                view="product",
            )
            purchase_current = reports.get(
                kind="purchase",
                period="custom",
                from_date=activity.from_date,
                to_date=activity.to_date,
                view="product",
            )
        sale_previous: ReportOut | None = None
        purchase_previous: ReportOut | None = None
        if include_details and previous_available:
            sale_previous = reports.get(
                kind="sale",
                period="custom",
                from_date=previous_from,
                to_date=previous_to,
                view="product",
            )
            purchase_previous = reports.get(
                kind="purchase",
                period="custom",
                from_date=previous_from,
                to_date=previous_to,
                view="product",
            )

        gaps = dashboard.competitor_gaps(limit=5)
        sections = dashboard.catalog_breakdown()
        low_rows, out_rows = ProductRepository(self._session).inventory_alerts(
            threshold=threshold,
            limit=ALERT_PRODUCTS_LIMIT,
        )
        snapshot = ProductRepository(self._session).inventory_snapshot()

        comparison_note: str | None = None
        if not previous_available:
            comparison_note = "اتصال پارسینا تنظیم نشده است؛ داده دوره قبل در دسترس نیست."
        sale_change = (
            _change_percent(activity.sale_total, previous.sale_total)
            if previous_available
            else None
        )
        purchase_change = (
            _change_percent(activity.purchase_total, previous.purchase_total)
            if previous_available
            else None
        )
        sales_metrics = _metrics(sale_current, amount=activity.sale_total)
        purchases_metrics = _metrics(purchase_current, amount=activity.purchase_total)
        previous_sales = _metrics(
            sale_previous, amount=previous.sale_total if previous_available else None
        )
        previous_purchases = _metrics(
            purchase_previous, amount=previous.purchase_total if previous_available else None
        )

        inventory_status, product_lists = self._product_lists(
            snapshot=snapshot,
            threshold=threshold,
            sale_current=sale_current,
            sale_previous=sale_previous,
            purchase_current=purchase_current,
        )

        notes: list[str] = []
        if not activity.configured:
            notes.append("اتصال پارسینا تنظیم نشده است؛ داده فروش و خرید در دسترس نیست.")
        if comparison_note is not None:
            notes.append(comparison_note)
        elif previous.sale_total <= 0:
            notes.append("در دوره قبل فروشی ثبت نشده است؛ درصد تغییر فروش قابل محاسبه نیست.")
        if previous_available and previous.purchase_total <= 0:
            notes.append("در دوره قبل خریدی ثبت نشده است؛ درصد تغییر خرید قابل محاسبه نیست.")
        if app_env_simulated():
            notes.append("داده فروش و خرید شبیه‌سازی‌شده است و ممکن است نمایشی باشد.")
        details_partial = activity.categories_partial or (
            include_details
            and any(
                report is not None and report.partial
                for report in (sale_current, purchase_current, sale_previous, purchase_previous)
            )
        )
        if details_partial:
            notes.append(
                "اسکن جزئیات فاکتورها به سقف ۲۰۰ فاکتور رسید؛ ترکیب بخش‌ها، شاخص‌های اقلام "
                "و فهرست کالاها ممکن است کامل نباشد."
            )
        if include_details and activity.configured and not _report_available(sale_current):
            notes.append("جزئیات فاکتورهای فروش در دسترس نیست؛ آمار اقلام و تحلیل کالاها ناقص است.")
        if include_details and activity.configured and not _report_available(purchase_current):
            notes.append("جزئیات فاکتورهای خرید در دسترس نیست؛ آمار اقلام خرید ناقص است.")

        return {
            "context_version": 3,
            "generated_at": jalali_date((datetime.now(UTC) + TEHRAN_OFFSET).date()),
            "activity": {
                "period": {
                    "from": jalali_date(activity.from_date),
                    "to": jalali_date(activity.to_date),
                    "days": days,
                    "label": _period_label(activity),
                },
                "configured": activity.configured,
                "sale_total": activity.sale_total,
                "purchase_total": activity.purchase_total,
                "net_cash_toman": activity.sale_total - activity.purchase_total,
                "daily": [
                    {
                        "date": jalali_date(point.date),
                        "sale": point.sale,
                        "purchase": point.purchase,
                    }
                    for point in activity.series
                ],
                "categories": [
                    {
                        "section": item.top_group,
                        "amount": item.amount,
                        "percent": item.percent,
                    }
                    for item in activity.categories
                ],
                "categories_partial": activity.categories_partial,
            },
            "sales": sales_metrics,
            "purchases": purchases_metrics,
            "comparison": {
                "available": previous_available,
                "previous_period": {
                    "from": jalali_date(previous_from),
                    "to": jalali_date(previous_to),
                    "days": days,
                },
                "previous_sale_total": (previous.sale_total if previous_available else None),
                "previous_purchase_total": (
                    previous.purchase_total if previous_available else None
                ),
                "sale_change_percent": sale_change,
                "purchase_change_percent": purchase_change,
                "sales": {
                    "available": previous_sales["available"],
                    "previous_amount": previous_sales["amount"],
                    "amount_change_percent": sale_change,
                    "previous_invoice_count": previous_sales["invoice_count"],
                    "invoice_count_change_percent": _change_percent(
                        sales_metrics["invoice_count"], previous_sales["invoice_count"]
                    ),
                    "previous_quantity": previous_sales["quantity"],
                    "quantity_change_percent": _change_percent(
                        sales_metrics["quantity"], previous_sales["quantity"]
                    ),
                    "previous_product_count": previous_sales["product_count"],
                    "product_count_change_percent": _change_percent(
                        sales_metrics["product_count"], previous_sales["product_count"]
                    ),
                },
                "purchases": {
                    "available": previous_purchases["available"],
                    "previous_amount": previous_purchases["amount"],
                    "amount_change_percent": purchase_change,
                    "previous_invoice_count": previous_purchases["invoice_count"],
                    "invoice_count_change_percent": _change_percent(
                        purchases_metrics["invoice_count"],
                        previous_purchases["invoice_count"],
                    ),
                    "previous_quantity": previous_purchases["quantity"],
                    "quantity_change_percent": _change_percent(
                        purchases_metrics["quantity"], previous_purchases["quantity"]
                    ),
                    "previous_product_count": previous_purchases["product_count"],
                    "product_count_change_percent": _change_percent(
                        purchases_metrics["product_count"],
                        previous_purchases["product_count"],
                    ),
                },
                "reason": comparison_note,
            },
            "category_analysis": self._category_analysis(
                sale_current=sale_current,
                sale_previous=sale_previous,
                purchase_current=purchase_current,
                purchase_previous=purchase_previous,
                catalog_sections=sections,
            ),
            "inventory_status": inventory_status,
            "products": product_lists,
            "catalog": {
                "total": overview.total,
                "in_stock": overview.in_stock,
                "low_stock": overview.low,
                "out_of_stock": overview.out,
                "stock_value": overview.stock_value,
                "low_stock_threshold": threshold,
                "competitor_coverage": overview.competitor_coverage,
                "price_alerts": overview.price_alerts,
                "price_alert_percent": overview.price_alert_percent,
                "sections": [
                    {
                        "section": section.top_group,
                        "items": section.items,
                        "group_count": section.group_count,
                        "brand_count": section.brand_count,
                        "stock_value": section.stock_value,
                    }
                    for section in sections
                    if section.items > 0
                ],
                "low_stock_products": [_alert(row) for row in low_rows],
                "out_of_stock_products": [_alert(row) for row in out_rows],
            },
            "competitor_gaps": [
                {
                    "name": gap.name,
                    "our_price": gap.our_price,
                    "competitor_price": gap.competitor_price,
                    "competitor_store": gap.competitor_store,
                    "competitor_store_label": STORE_LABELS.get(
                        gap.competitor_store, gap.competitor_store
                    ),
                    "diff_percent": gap.diff_percent,
                }
                for gap in gaps
            ],
            "data_quality": {
                "activity_configured": activity.configured,
                "activity_categories_partial": activity.categories_partial,
                "comparison_available": previous_available,
                "sales_details_available": _report_available(sale_current),
                "purchase_details_available": _report_available(purchase_current),
                "currency": "Toman",
                "notes": notes,
            },
        }


def app_env_simulated() -> bool:
    app_settings = get_settings()
    return app_settings.app_env == "development" or app_settings.resolved_fixture_dir is not None
