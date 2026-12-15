"""Dashboard AI analysis context — bounded, privacy-safe aggregates.

The client names only the dashboard window and injects no prompt or data. This
service builds the JSON context from the same aggregates the dashboard shows
plus the previous equal-length window, catalog sections, stock alerts, and the
largest fresh competitor price gaps.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.top_groups import top_group_of
from app.repositories import InventoryAlertRow, ProductRepository
from app.schemas import DashboardActivityOut
from app.services.cardex import TEHRAN_OFFSET, jalali_date
from app.services.competitor import STORE_LABELS
from app.services.dashboard import DashboardService
from app.services.dashboard_activity import DashboardActivityService
from app.services.settings import SettingsService

DEFAULT_ANALYSIS_PERIOD = "7_days"
ALERT_PRODUCTS_LIMIT = 5


def _change_percent(current: int, previous: int) -> float | None:
    if previous <= 0:
        return None
    return round((current - previous) / previous * 100, 1)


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


class DashboardAnalysisService:
    def __init__(self, session: Session) -> None:
        self._session = session

    def build(
        self,
        *,
        period: str = DEFAULT_ANALYSIS_PERIOD,
        from_date: date | None = None,
        to_date: date | None = None,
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

        gaps = dashboard.competitor_gaps(limit=5)
        sections = dashboard.catalog_breakdown()
        low_rows, out_rows = ProductRepository(self._session).inventory_alerts(
            threshold=threshold,
            limit=ALERT_PRODUCTS_LIMIT,
        )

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
        if activity.categories_partial:
            notes.append(
                "اسکن جزئیات فاکتورهای فروش به سقف ۲۰۰ فاکتور رسید؛ ترکیب بخش‌ها "
                "ممکن است کامل نباشد."
            )

        return {
            "context_version": 2,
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
                "reason": comparison_note,
            },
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
                "currency": "Toman",
                "notes": notes,
            },
        }


def app_env_simulated() -> bool:
    app_settings = get_settings()
    return app_settings.app_env == "development" or app_settings.resolved_fixture_dir is not None
