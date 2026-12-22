"""Panel chat assistant — full live panel context plus streamed replies.

The assistant answers business and operational questions across the panel. The
client sends only its conversation messages; the server builds one bounded,
secret-free JSON snapshot from live panel services (activity, sales/purchase
totals and comparisons, category analysis, inventory groups, top/declining/
rising products, sales-report breakdown, deterministic purchase plan, catalog
details, competitor gaps, multi-turn query-matched products with cost/margin/
stock/competitor/period-activity details, sale plans, categories, settings, sync
status, saved analysis summaries, backup status, user counts, panel routes, and
explicit data coverage) and appends it behind the data-only guard.

No AI API keys, Parsina passwords, user password hashes, session tokens, backup
file paths, or raw competitor URLs ever enter the context.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from urllib.parse import quote

from sqlalchemy.orm import Session

from app.core.top_groups import TopGroup, brand_of, normalize_group_name
from app.integrations.openai_compatible import AIMessage
from app.models import Category, Product
from app.repositories import (
    AdminRepository,
    AnalysisHistoryRepository,
    AnalysisReportRepository,
    BackupRepository,
    CategoryRepository,
    CompetitorSyncStateRepository,
    ParsinaHistoryRepository,
    ParsinaHistorySyncStateRepository,
    ProductAnalysisReportRepository,
    ProductRepository,
    SaleTypeRepository,
    SyncStateRepository,
)
from app.schemas.ai import AssistantChatMessageIn
from app.schemas.competitor import CompetitorPriceOut
from app.schemas.dashboard import CatalogSectionOut
from app.schemas.reports import ReportKind, ReportOut, ReportProductOut, ReportView
from app.services.ai import AIService, AIStream
from app.services.analysis_prompts import assistant_system_prompt
from app.services.cardex import (
    MAX_CUSTOM_RANGE_DAYS,
    TEHRAN_OFFSET,
    available_periods,
    jalali_date,
    select_window,
)
from app.services.competitor import STORE_LABELS, CompetitorService
from app.services.dashboard import DashboardService
from app.services.dashboard_analysis import DashboardAnalysisService
from app.services.parsina_history import ParsinaHistorySyncService
from app.services.reports import (
    PURCHASE_EXCESS_COVER_DAYS,
    PURCHASE_LOW_COVER_DAYS,
    PURCHASE_TARGET_COVER_DAYS,
    ReportAnalysisService,
    ReportService,
    aggregate_breakdown,
    aggregate_products,
)
from app.services.settings import SettingsService

# Recent turns sent to the provider; older history is dropped to bound tokens.
ASSISTANT_HISTORY_LIMIT = 24
MAX_PRODUCT_TERMS = 8
MAX_PRODUCT_MATCHES = 12
MAX_SCOPED_PRODUCTS = 500
MAX_SCOPED_OOS = 40
MAX_SCOPED_LOW = 30
MAX_SCOPED_SLOW = 30
MAX_SCOPED_NEW = 20
MAX_SCOPED_ORDER_PLAN = 60
NEW_PRODUCT_DAYS = 90
MAX_CONTEXT_USER_MESSAGES = 3
MAX_SECTION_GROUPS = 8
MAX_PURCHASE_PLAN_PRODUCTS = 20
ACTIVITY_PERIOD = "30_days"

_TRANSLATION = str.maketrans({"ي": "ی", "ك": "ک", "ة": "ه"})
_LATIN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_TOKEN_PATTERN = re.compile(r"[\u0600-\u06FFA-Za-z0-9\u200c]+")
_SKU_PATTERN = re.compile(r"\b[A-Za-z0-9][A-Za-z0-9_-]{2,}\b")
_DAYS_PATTERN = re.compile(r"(\d{1,3})\s*روز")
_MONTHS_PATTERN = re.compile(r"(\d{1,2})\s*ماه")
_STOPWORDS = frozenset(
    {
        "از",
        "به",
        "با",
        "برای",
        "که",
        "این",
        "آن",
        "یک",
        "تا",
        "در",
        "را",
        "است",
        "هست",
        "هستند",
        "بود",
        "شود",
        "شد",
        "کرد",
        "کن",
        "دارم",
        "داریم",
        "دارد",
        "دارند",
        "میخوام",
        "می‌خوام",
        "می‌خواهم",
        "میخواهم",
        "بگو",
        "بگویید",
        "بده",
        "بدهید",
        "نشان",
        "لطفا",
        "لطفاً",
        "سلام",
        "ممنون",
        "مرسی",
        "چی",
        "چیه",
        "چند",
        "چقدر",
        "چنده",
        "کدام",
        "کدوم",
        "کدامند",
        "چه",
        "کجا",
        "کی",
        "آیا",
        "و",
        "یا",
        "اما",
        "ولی",
        "هم",
        "قیمت",
        "موجودی",
        "فروش",
        "خرید",
        "گزارش",
        "محصول",
        "کالا",
        "پنل",
        "وضعیت",
        "لیست",
        "تعداد",
        "مقدار",
        "امروز",
        "دیروز",
        "ماه",
        "هفته",
        "سال",
        "اخیر",
        "گذشته",
        "درباره",
        "مورد",
    }
)
# Extra analytical/request prose words ignored ONLY by entity extraction so
# long prompts (e.g. Omid's planning prompt) never crowd out brand/SKU names.
_REQUEST_PROSE_STOPWORDS = frozenset(
    {
        "بررسی",
        "اطلاعات",
        "انبار",
        "سوابق",
        "سابقه",
        "کارتن",
        "بسته",
        "محصولات",
        "برند",
        "برندها",
        "برندهای",
        "تحلیل",
        "جامع",
        "برنامه",
        "برنامه‌ریزی",
        "برنامهریزی",
        "سفارش",
        "سفارشات",
        "آینده",
        "ماه‌ها",
        "ماه‌های",
        "ماهانه",
        "میانگین",
        "روند",
        "تغییرات",
        "تغییر",
        "فعلی",
        "میزان",
        "پوشش",
        "پیش‌بینی",
        "پیشبینی",
        "پیش‌بینی‌شده",
        "تقاضا",
        "شناسایی",
        "پرفروش",
        "پرفروش‌ترین",
        "کم‌فروش",
        "کمفروش",
        "راکد",
        "مازاد",
        "جدید",
        "مقایسه",
        "مشابه",
        "موجود",
        "ناموجود",
        "نهایت",
        "جدول",
        "پیشنهاد",
        "پیشنهادی",
        "پیشنهادها",
        "شامل",
        "نام",
        "اولویت",
        "اولویت‌بندی",
        "اولویتبندی",
        "ضرورت",
        "بالا",
        "پایین",
        "محدود",
        "اصلا",
        "اصلاً",
        "نشود",
        "نشوند",
        "داده",
        "داده‌ها",
        "داده‌های",
        "واقعی",
        "فایل",
        "تخمین",
        "تخمین‌های",
        "بدون",
        "پشتوانه",
        "خودداری",
        "اقتصادی",
        "هدف",
        "نهایی",
        "ارائه",
        "دقیق",
        "تمرکز",
        "تأمین",
        "تامین",
        "جلوگیری",
        "کمبود",
        "کاهش",
        "خواب",
        "سرمایه",
        "تمام",
        "مبتنی",
        "باید",
        "کدام‌یک",
        "دو",
        "سه",
        "چهار",
        "پنج",
        "شش",
        "هفت",
        "هشت",
        "نه",
        "ده",
        "فروردین",
        "اردیبهشت",
        "خرداد",
        "تیر",
        "مرداد",
        "شهریور",
        "مهر",
        "آبان",
        "آذر",
        "دی",
        "بهمن",
        "اسفند",
        "فصل",
        "آتی",
        "مجدد",
        "انجام",
        "مشخص",
        "موارد",
        "زیر",
        "را",
        "بر",
        "اساس",
    }
)

PANEL_ROUTES: dict[str, str] = {
    "داشبورد": "/dashboard",
    "محصولات": "/products",
    "گزارش فروش": "/reports/sales",
    "گزارش خرید": "/reports/purchases",
    "پلن‌های فروش": "/sales-plans",
    "قیمت‌گذاری": "/pricing",
    "پشتیبان‌گیری": "/backup",
    "کاربران": "/users",
    "تنظیمات موجودی": "/settings/inventory",
    "تنظیمات همگام‌سازی": "/settings/sync",
    "تنظیمات هوش مصنوعی": "/settings/ai",
}

DATA_COVERAGE: dict[str, list[str]] = {
    "available": [
        "خلاصه و روند روزانه/ماهانه فروش و خرید تا سقف ۹۰ روز اخیر (در محیط توسعه شبیه‌سازی‌شده)",
        "مقایسه هم‌طول با دوره قبل شامل مبلغ، تعداد فاکتور، تعداد اقلام و تعداد کالاها",
        "تحلیل دسته‌بندی‌ها و بخش‌ها (کالای دیجیتال، لوازم خانگی، فرش، مبلمان، سایر)",
        (
            "تحلیل کامل برند/گروه/دسته درخواستی (scoped_analysis): تعداد دقیق موجود، کم‌موجودی و "
            "ناموجود، سهم واقعی از کل فروش، فروش و خرید ماه‌به‌ماه، مقایسه هر برند، کالاهای جدید، "
            "موجودی مازاد/کم‌فروش و جدول برنامه سفارش با پیش‌بینی خطی سه ماه آینده"
        ),
        "گروه‌های موجودی در کنار فروش، کالاهای پرفروش، پرخرید، افت‌کرده، رشدکرده و کم‌فروش",
        "تحلیل تأمین مجدد و موجودی مازاد (purchase_plan) با پوشش هدف ۲۰ روز",
        (
            "جزئیات کالاهای منطبق شامل قیمت با و بدون ارزش افزوده، قیمت خرید، سود ناخالص "
            "تقریبی واحد (در صورت وجود قیمت خرید)، تخفیف، وزن، بسته/کارتن، موجودی کل و "
            "انبار، و قیمت رقبا"
        ),
        "پلن‌های فروش و شرایط اقساط، دسته‌بندی‌ها، تنظیمات پنل و فرمول‌های قیمت پیشنهادی",
        (
            "وضعیت همگام‌سازی پارسینا و رقبا، خلاصه گزارش‌های تحلیلی ذخیره‌شده، وضعیت "
            "زمان‌بندی پشتیبان و تعداد کاربران به تفکیک نقش"
        ),
    ],
    "unavailable": [
        "موجودی رزروشده و موجودی قابل فروش مجزا (فقط موجودی کل و انبار همگام‌سازی‌شده در دسترس است)",
        "سفارش‌های خرید باز یا در راه (در قرارداد فعلی پارسینا موجود نیست)",
        "تاریخچه موجودی روزانه در طول دوره گذشته",
        (
            "فهرست اختصاصی فاکتورهای مرجوعی (فقط در اسناد رسید و حواله انبار پارسینا "
            "ثبت می‌شود و هنوز ذخیره نمی‌شود)"
        ),
        "نام مشتریان، تأمین‌کنندگان، دریافت و پرداخت نقدی، چک‌ها و اسناد حسابداری/هزینه‌های عملیاتی",
        "کمپین‌های فروش و سود خالص واقعی پس از کسر هزینه‌ها",
    ],
}

_PERIOD_LABELS: dict[str, str] = {
    "today": "امروز",
    "3_days": "۳ روز گذشته",
    "7_days": "۷ روز گذشته",
    "30_days": "۳۰ روز گذشته",
}


def query_terms(text: str) -> list[str]:
    """Search terms from a user message, normalized and bounded."""
    normalized = text.translate(_TRANSLATION).lower()
    terms: list[str] = []
    for token in _TOKEN_PATTERN.findall(normalized):
        candidates = [token]
        if "\u200c" in token:
            candidates.extend([token.replace("\u200c", ""), token.replace("\u200c", " ")])
        for candidate in candidates:
            cleaned = candidate.strip()
            if len(cleaned) < 2 or cleaned in _STOPWORDS or cleaned in terms:
                continue
            terms.append(cleaned)
            if len(terms) >= MAX_PRODUCT_TERMS:
                return terms
    return terms


def conversation_query_terms(user_messages: Sequence[str]) -> list[str]:
    """Search terms across the latest user turns, newest turn prioritized.

    Keeps follow-up questions («موجودی همین کالاها چقدر است؟») anchored to the
    products discussed in the immediately preceding turns.
    """
    terms: list[str] = []
    for text in reversed(user_messages[-MAX_CONTEXT_USER_MESSAGES:]):
        for term in query_terms(text):
            if term not in terms:
                terms.append(term)
                if len(terms) >= MAX_PRODUCT_TERMS:
                    return terms
    return terms


def detect_requested_period(
    text: str, *, today: date
) -> tuple[str, date | None, date | None, str | None]:
    """Infer a supported live reporting period from the latest user message.

    Returns ``(period, from_date, to_date, note)``; defaults to ``30_days``.
    """
    normalized = text.translate(_TRANSLATION).translate(_LATIN_DIGITS)
    if "امروز" in normalized:
        return "today", None, None, None
    if "دیروز" in normalized:
        yesterday = today - timedelta(days=1)
        return "custom", yesterday, yesterday, None
    if "سه روز" in normalized:
        return "3_days", None, None, None
    if "هفت روز" in normalized or "هفته" in normalized:
        return "7_days", None, None, None
    if "سی روز" in normalized:
        return "30_days", None, None, None
    if "دو ماه" in normalized:
        return "custom", today - timedelta(days=59), today, None
    if "سه ماه" in normalized or "فصل" in normalized:
        return "custom", today - timedelta(days=89), today, None
    if any(phrase in normalized for phrase in ("چهار ماه", "شش ماه", "یک سال", "امسال")):
        return (
            "custom",
            today - timedelta(days=MAX_CUSTOM_RANGE_DAYS - 1),
            today,
            "داده زنده به ۹۰ روز اخیر محدود است؛ بازه به ۹۰ روز گذشته تنظیم شد.",
        )

    days_match = _DAYS_PATTERN.search(normalized)
    if days_match is not None:
        raw_days = int(days_match.group(1))
        if raw_days == 1:
            return "today", None, None, None
        if raw_days == 3:
            return "3_days", None, None, None
        if raw_days == 7:
            return "7_days", None, None, None
        if raw_days == 30:
            return "30_days", None, None, None
        if 1 < raw_days <= MAX_CUSTOM_RANGE_DAYS:
            return "custom", today - timedelta(days=raw_days - 1), today, None
        if raw_days > MAX_CUSTOM_RANGE_DAYS:
            return (
                "custom",
                today - timedelta(days=MAX_CUSTOM_RANGE_DAYS - 1),
                today,
                "داده زنده به ۹۰ روز اخیر محدود است؛ بازه به ۹۰ روز گذشته تنظیم شد.",
            )

    months_match = _MONTHS_PATTERN.search(normalized)
    if months_match is not None:
        months = int(months_match.group(1))
        if months == 1:
            return "30_days", None, None, None
        if months == 2:
            return "custom", today - timedelta(days=59), today, None
        if months == 3:
            return "custom", today - timedelta(days=89), today, None
        if months > 3:
            return (
                "custom",
                today - timedelta(days=MAX_CUSTOM_RANGE_DAYS - 1),
                today,
                "داده زنده به ۹۰ روز اخیر محدود است؛ بازه به ۹۰ روز گذشته تنظیم شد.",
            )

    return ACTIVITY_PERIOD, None, None, None


def toman_amount(value: float | None, currency: str | None) -> int | None:
    """Competitor price in Toman; only IRR values are divided by ten."""
    if value is None:
        return None
    amount = value / 10 if currency == "IRR" else value
    return int(round(amount))


def _jalali_datetime(value: datetime | None) -> str | None:
    if value is None:
        return None
    aware = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    local = aware.astimezone(UTC) + TEHRAN_OFFSET
    return f"{jalali_date(local.date())} {local.strftime('%H:%M')}"


def _opt_toman(value: object) -> int | None:
    if value is None:
        return None
    amount = float(str(value))
    return int(round(amount))


def _opt_float(value: object, *, ndigits: int = 3) -> float | None:
    if value is None:
        return None
    return round(float(str(value)), ndigits)


def _match_report_product(
    product: Product,
    *,
    by_id: dict[int, ReportProductOut],
    by_sku: dict[str, ReportProductOut],
) -> ReportProductOut | None:
    if product.external_id is not None and product.external_id in by_id:
        return by_id[product.external_id]
    sku = (product.sku or "").strip()
    if sku and sku in by_sku:
        return by_sku[sku]
    return None


def _report_lookup(
    report: ReportOut | None,
) -> tuple[dict[int, ReportProductOut], dict[str, ReportProductOut]]:
    if report is None or not report.configured:
        return {}, {}
    by_id: dict[int, ReportProductOut] = {}
    by_sku: dict[str, ReportProductOut] = {}
    for row in report.products:
        if row.good_id is not None:
            by_id.setdefault(row.good_id, row)
        sku = (row.sku or "").strip()
        if sku:
            by_sku.setdefault(sku, row)
    return by_id, by_sku


def _product_brand(product: Product) -> str:
    return (
        brand_of(product.main_group_name, product.top_group)
        or (product.main_group_name or "").strip()
        or "سایر"
    )


_WORD_CHAR_CLASS = r"A-Za-z0-9\u0621-\u064A\u0660-\u0669\u0671-\u06D3\u06F0-\u06F9"
_WORD_TOKEN_RE = re.compile(rf"[{_WORD_CHAR_CLASS}]+")


def _normalize_match_text(text: str) -> str:
    """Normalized space-separated word tokens (punctuation like «،؛؟» stripped)."""
    cleaned = normalize_group_name(text.translate(_LATIN_DIGITS))
    return " ".join(_WORD_TOKEN_RE.findall(cleaned))


def _contains_phrase(haystack: str, needle: str) -> bool:
    """Word-boundary match for normalized Persian/Latin phrases."""
    if not haystack or not needle or len(needle) < 2:
        return False
    return f" {needle} " in f" {haystack} "


def _entity_terms(text: str) -> list[str]:
    """Filtered search tokens for long prose prompts (brands/SKUs survive)."""
    normalized = text.translate(_TRANSLATION).lower()
    terms: list[str] = []
    for sku in _SKU_PATTERN.findall(text):
        cleaned = sku.strip().lower()
        if len(cleaned) >= 3 and cleaned not in terms:
            terms.append(cleaned)
    for token in _TOKEN_PATTERN.findall(normalized):
        cleaned = token.strip()
        if (
            len(cleaned) < 2
            or cleaned in _STOPWORDS
            or cleaned in _REQUEST_PROSE_STOPWORDS
            or cleaned in terms
        ):
            continue
        terms.append(cleaned)
    return terms


def match_catalog_entities(
    user_messages: Sequence[str],
    *,
    sections: Sequence[CatalogSectionOut],
    categories: Sequence[Category],
) -> tuple[list[str], list[str], list[int], list[str]]:
    """Match real catalog brands, main groups, and categories in user turns.

    Returns ``(matched_brands, matched_groups, matched_category_ids, fallback_terms)``.
    Scans the latest user messages (newest first) so multi-turn follow-ups keep
    the active brand/group scope while ignoring generic analytical prose words.
    """
    recent = list(reversed(user_messages[-MAX_CONTEXT_USER_MESSAGES:]))
    combined_raw = " ".join(recent)
    combined_norm = _normalize_match_text(combined_raw)

    # Collect brand -> [group_names] from the active catalog breakdown.
    brand_groups: dict[str, list[str]] = {}
    all_groups: list[str] = []
    for section in sections:
        for item in section.brands:
            group_name = item.group_name.strip()
            if group_name and group_name != "سایر":
                all_groups.append(group_name)
                label = item.brand.strip()
                if label and label != "سایر":
                    brand_groups.setdefault(label, []).append(group_name)

    matched_brands: list[str] = []
    matched_groups: list[str] = []
    matched_category_ids: list[int] = []

    # Exact group name match first (longest first so specific groups win).
    for group_name in sorted(set(all_groups), key=len, reverse=True):
        norm_group = _normalize_match_text(group_name)
        if norm_group and _contains_phrase(combined_norm, norm_group):
            if group_name not in matched_groups:
                matched_groups.append(group_name)

    # Brand match against real catalog brands (e.g. «دوو»، «اسنوا»، «ال جی»).
    for brand_name in sorted(brand_groups, key=len, reverse=True):
        norm_brand = _normalize_match_text(brand_name)
        if not norm_brand or len(norm_brand) < 2:
            continue
        if _contains_phrase(combined_norm, norm_brand):
            if brand_name not in matched_brands:
                matched_brands.append(brand_name)
            for group_name in brand_groups[brand_name]:
                if group_name not in matched_groups:
                    matched_groups.append(group_name)

    # Category match.
    for category in categories:
        norm_cat = _normalize_match_text(category.name)
        if norm_cat and _contains_phrase(combined_norm, norm_cat):
            if category.id not in matched_category_ids:
                matched_category_ids.append(category.id)

    # Fallback terms prioritize matched brands, then filtered non-prose tokens.
    fallback_terms: list[str] = []
    for brand_name in matched_brands:
        if brand_name not in fallback_terms:
            fallback_terms.append(brand_name)
    for text in recent:
        for term in _entity_terms(text):
            if term not in fallback_terms:
                fallback_terms.append(term)
            if len(fallback_terms) >= MAX_PRODUCT_TERMS:
                break
        if len(fallback_terms) >= MAX_PRODUCT_TERMS:
            break

    return matched_brands, matched_groups, matched_category_ids, fallback_terms


def _jalali_month_key(day: date) -> str:
    return jalali_date(day)[:7]


def _invoice_stats_by_product(
    report: ReportOut | None,
) -> tuple[
    dict[int, dict[str, Any]],
    dict[str, dict[str, Any]],
    dict[str, tuple[float, int]],
]:
    """Per-product line totals, last date/qty, and monthly buckets from a report."""
    by_id: dict[int, dict[str, Any]] = {}
    by_sku: dict[str, dict[str, Any]] = {}
    by_month: dict[str, tuple[float, int]] = {}
    if report is None or not report.configured:
        return by_id, by_sku, by_month

    def record(
        bucket: dict[str, Any], qty: float, amount: int, inv_id: int, day: date | None
    ) -> None:
        bucket["quantity"] += qty
        bucket["amount"] += amount
        bucket["invoice_ids"].add(inv_id)
        if day is not None:
            month_key = _jalali_month_key(day)
            m_qty, m_amt = bucket["by_month"].get(month_key, (0.0, 0))
            bucket["by_month"][month_key] = (m_qty + qty, m_amt + amount)
            prev_date: date | None = bucket["last_date"]
            if prev_date is None or day >= prev_date:
                bucket["last_date"] = day
                bucket["last_qty"] = qty

    def empty_bucket() -> dict[str, Any]:
        return {
            "quantity": 0.0,
            "amount": 0,
            "invoice_ids": set(),
            "last_date": None,
            "last_qty": 0.0,
            "by_month": {},
        }

    for invoice in report.invoices:
        day = invoice.date
        for line in invoice.lines:
            if day is not None:
                m_key = _jalali_month_key(day)
                total_q, total_a = by_month.get(m_key, (0.0, 0))
                by_month[m_key] = (total_q + line.quantity, total_a + line.amount)
            if line.good_id is not None:
                record(
                    by_id.setdefault(line.good_id, empty_bucket()),
                    line.quantity,
                    line.amount,
                    invoice.id,
                    day,
                )
            sku = (line.sku or "").strip()
            if sku:
                record(
                    by_sku.setdefault(sku, empty_bucket()),
                    line.quantity,
                    line.amount,
                    invoice.id,
                    day,
                )
    return by_id, by_sku, by_month


def _pick_product_stat(
    product: Product,
    by_id: dict[int, dict[str, Any]],
    by_sku: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    if product.external_id is not None and product.external_id in by_id:
        return by_id[product.external_id]
    sku = (product.sku or "").strip()
    if sku and sku in by_sku:
        return by_sku[sku]
    return None


def _change_pct(current: float, previous: float) -> float | None:
    if previous <= 0:
        return None
    return round((current - previous) / previous * 100, 1)


def _fresh_min_competitor_price(prices: Sequence[CompetitorPriceOut]) -> int | None:
    amounts: list[int] = []
    for price in prices:
        if not price.is_fresh or price.price is None:
            continue
        amount = toman_amount(price.price, price.currency)
        if amount is not None and amount > 0:
            amounts.append(amount)
    return min(amounts) if amounts else None


def _compact_row(row: dict[str, Any], keys: tuple[str, ...] | None = None) -> dict[str, Any]:
    """Drop None values (and optionally project keys) to keep context prompts lean."""
    if keys is None:
        return {key: value for key, value in row.items() if value is not None}
    return {key: row[key] for key in keys if row.get(key) is not None}


_OOS_KEYS: tuple[str, ...] = (
    "name",
    "sku",
    "brand",
    "group",
    "stock",
    "price_toman",
    "buy_price_toman",
    "period_sold_qty",
    "monthly_avg_sales_qty",
    "last_purchase_date",
    "last_purchase_qty",
    "priority",
    "suggested_order_qty_90d",
)
_LOW_STOCK_KEYS: tuple[str, ...] = (
    "name",
    "sku",
    "brand",
    "group",
    "stock",
    "stock_cover_days",
    "price_toman",
    "period_sold_qty",
    "monthly_avg_sales_qty",
    "last_purchase_date",
    "priority",
    "suggested_order_qty_90d",
)
_SLOW_KEYS: tuple[str, ...] = (
    "name",
    "sku",
    "brand",
    "group",
    "stock",
    "stock_value_toman",
    "stock_cover_days",
    "period_sold_qty",
    "last_purchase_date",
    "last_purchase_qty",
    "priority",
)
_NEW_KEYS: tuple[str, ...] = (
    "name",
    "sku",
    "brand",
    "group",
    "stock",
    "price_toman",
    "created_at",
    "period_sold_qty",
    "group_avg_sold_qty",
    "priority",
)


def _build_scoped_analysis(
    *,
    products: Sequence[Product],
    prices: dict[int, list[CompetitorPriceOut]],
    matched_brands: Sequence[str],
    matched_groups: Sequence[str],
    matched_categories: Sequence[str],
    sale_report: ReportOut | None,
    sale_prev_report: ReportOut | None,
    purchase_report: ReportOut | None,
    low_stock_threshold: int,
    today: date,
    days: int,
) -> dict[str, Any]:
    """Full portfolio analytics for the matched brands/groups/categories."""
    sales_available = bool(sale_report is not None and sale_report.configured)
    purchases_available = bool(purchase_report is not None and purchase_report.configured)
    comparison_available = bool(sale_prev_report is not None and sale_prev_report.configured)

    s_id, s_sku, _ = _invoice_stats_by_product(sale_report)
    sp_id, sp_sku, _ = _invoice_stats_by_product(sale_prev_report)
    p_id, p_sku, _ = _invoice_stats_by_product(purchase_report)
    total_store_sales = (
        sale_report.totals.amount if sale_report is not None and sale_report.configured else 0
    )

    months_factor = days / 30.0 if days > 0 else 1.0
    scoped_months: dict[str, dict[str, Any]] = {}

    def add_month(
        month_key: str, *, s_qty: float = 0.0, s_amt: int = 0, p_qty: float = 0.0, p_amt: int = 0
    ) -> None:
        bucket = scoped_months.setdefault(
            month_key,
            {
                "month": month_key,
                "sale_qty": 0.0,
                "sale_amount_toman": 0,
                "purchase_qty": 0.0,
                "purchase_amount_toman": 0,
            },
        )
        bucket["sale_qty"] = round(bucket["sale_qty"] + s_qty, 3)
        bucket["sale_amount_toman"] += s_amt
        bucket["purchase_qty"] = round(bucket["purchase_qty"] + p_qty, 3)
        bucket["purchase_amount_toman"] += p_amt

    in_stock = 0
    low_stock = 0
    out_of_stock = 0
    total_stock_qty = 0.0
    total_stock_value = 0
    total_sold_qty = 0.0
    total_sold_amount = 0
    total_prev_sold_qty = 0.0
    total_prev_sold_amount = 0
    total_purchased_qty = 0.0
    total_purchased_amount = 0

    brand_buckets: dict[str, dict[str, Any]] = {}
    group_sales_totals: dict[str, list[float]] = {}
    rows: list[dict[str, Any]] = []

    for product in products:
        stock = round(float(product.stock), 3)
        price_toman = int(round(float(product.price)))
        buy_price_toman = (
            int(round(float(product.buy_price)))
            if product.buy_price is not None and product.buy_price > 0
            else None
        )
        brand = _product_brand(product)
        group_name = (product.main_group_name or "سایر").strip()
        stock_value = int(round(max(stock, 0.0) * max(price_toman, 0)))

        if stock <= 0:
            out_of_stock += 1
        elif stock <= low_stock_threshold:
            low_stock += 1
        else:
            in_stock += 1
        total_stock_qty += max(stock, 0.0)
        total_stock_value += stock_value

        b_stat = brand_buckets.setdefault(
            brand,
            {
                "brand": brand,
                "total_products": 0,
                "in_stock": 0,
                "low_stock": 0,
                "out_of_stock": 0,
                "stock_qty": 0.0,
                "stock_value_toman": 0,
                "sold_qty": 0.0,
                "sold_amount_toman": 0,
                "previous_sold_qty": 0.0,
                "previous_sold_amount_toman": 0,
                "purchased_qty": 0.0,
                "purchased_amount_toman": 0,
            },
        )
        b_stat["total_products"] += 1
        if stock <= 0:
            b_stat["out_of_stock"] += 1
        elif stock <= low_stock_threshold:
            b_stat["low_stock"] += 1
        else:
            b_stat["in_stock"] += 1
        b_stat["stock_qty"] = round(b_stat["stock_qty"] + max(stock, 0.0), 3)
        b_stat["stock_value_toman"] += stock_value

        sale_stat = _pick_product_stat(product, s_id, s_sku) if sales_available else None
        prev_stat = _pick_product_stat(product, sp_id, sp_sku) if comparison_available else None
        purch_stat = _pick_product_stat(product, p_id, p_sku) if purchases_available else None

        sold_qty = round(float(sale_stat["quantity"]), 3) if sale_stat else 0.0
        sold_amt = int(sale_stat["amount"]) if sale_stat else 0
        prev_qty = round(float(prev_stat["quantity"]), 3) if prev_stat else 0.0
        prev_amt = int(prev_stat["amount"]) if prev_stat else 0
        purch_qty = round(float(purch_stat["quantity"]), 3) if purch_stat else 0.0
        purch_amt = int(purch_stat["amount"]) if purch_stat else 0
        last_purch_date = (
            jalali_date(purch_stat["last_date"])
            if purch_stat is not None and purch_stat["last_date"] is not None
            else None
        )
        last_purch_qty = round(float(purch_stat["last_qty"]), 3) if purch_stat else None

        if sale_stat:
            for mk, (mq, ma) in sale_stat["by_month"].items():
                add_month(mk, s_qty=mq, s_amt=ma)
        if purch_stat:
            for mk, (mq, ma) in purch_stat["by_month"].items():
                add_month(mk, p_qty=mq, p_amt=ma)

        if sales_available:
            total_sold_qty += sold_qty
            total_sold_amount += sold_amt
            b_stat["sold_qty"] = round(b_stat["sold_qty"] + sold_qty, 3)
            b_stat["sold_amount_toman"] += sold_amt
            group_sales_totals.setdefault(group_name, []).append(sold_qty)
        if comparison_available:
            total_prev_sold_qty += prev_qty
            total_prev_sold_amount += prev_amt
            b_stat["previous_sold_qty"] = round(b_stat["previous_sold_qty"] + prev_qty, 3)
            b_stat["previous_sold_amount_toman"] += prev_amt
        if purchases_available:
            total_purchased_qty += purch_qty
            total_purchased_amount += purch_amt
            b_stat["purchased_qty"] = round(b_stat["purchased_qty"] + purch_qty, 3)
            b_stat["purchased_amount_toman"] += purch_amt

        daily_avg = round(sold_qty / days, 3) if sales_available and days > 0 else None
        monthly_avg = (
            round(sold_qty / months_factor, 2) if sales_available and months_factor > 0 else None
        )
        cover_days: float | None = None
        cover_months: float | None = None
        forecast_3m: float | None = None
        order_90d: int | None = None
        order_20d: int | None = None
        priority = "review"
        if sales_available and daily_avg is not None:
            forecast_3m = round(daily_avg * 90, 1)
            if daily_avg <= 0:
                order_90d = 0
                order_20d = 0
                priority = "no_order"
            else:
                cover_days = round(max(stock, 0.0) / daily_avg, 1)
                cover_months = round(cover_days / 30.0, 2)
                order_90d = max(0, math.ceil(forecast_3m - max(stock, 0.0)))
                order_20d = max(
                    0, math.ceil(daily_avg * PURCHASE_TARGET_COVER_DAYS - max(stock, 0.0))
                )
                if stock <= 0 or cover_days < PURCHASE_LOW_COVER_DAYS:
                    priority = "high_order"
                elif cover_days < 45:
                    priority = "limited_order"
                else:
                    priority = "no_order"

        created_date = (
            (product.created_at.astimezone(UTC) + TEHRAN_OFFSET).date()
            if product.created_at.tzinfo is not None
            else product.created_at.date()
        )
        age_days = (today - created_date).days
        is_new = 0 <= age_days <= NEW_PRODUCT_DAYS

        rows.append(
            {
                "name": product.name,
                "sku": product.sku,
                "brand": brand,
                "group": group_name,
                "stock": stock,
                "ware_remain": _opt_float(product.ware_remain),
                "stock_value_toman": stock_value,
                "price_toman": price_toman,
                "buy_price_toman": buy_price_toman,
                "number_in_box": _opt_float(product.number_in_box),
                "number_in_pack": _opt_float(product.number_in_pack),
                "is_new": is_new,
                "created_at": jalali_date(created_date),
                "period_sold_qty": sold_qty if sales_available else None,
                "period_sold_amount_toman": sold_amt if sales_available else None,
                "monthly_avg_sales_qty": monthly_avg,
                "daily_avg_sales_qty": daily_avg,
                "previous_sold_qty": prev_qty if comparison_available else None,
                "sales_change_percent": (
                    _change_pct(sold_qty, prev_qty)
                    if sales_available and comparison_available
                    else None
                ),
                "period_purchased_qty": purch_qty if purchases_available else None,
                "period_purchased_amount_toman": purch_amt if purchases_available else None,
                "last_purchase_date": last_purch_date,
                "last_purchase_qty": last_purch_qty,
                "stock_cover_days": cover_days,
                "stock_cover_months": cover_months,
                "forecast_next_3_months_qty": forecast_3m,
                "suggested_order_qty_90d": order_90d,
                "suggested_order_qty_20d": order_20d,
                "priority": priority,
                "fresh_competitor_min_toman": _fresh_min_competitor_price(
                    prices.get(product.id, [])
                ),
            }
        )

    out_of_stock_list = sorted(
        (r for r in rows if r["stock"] <= 0),
        key=lambda r: (-(r["period_sold_qty"] or 0.0), -r["price_toman"], r["name"]),
    )[:MAX_SCOPED_OOS]
    low_stock_list = sorted(
        (r for r in rows if 0 < r["stock"] <= low_stock_threshold),
        key=lambda r: (-(r["period_sold_qty"] or 0.0), r["stock"], r["name"]),
    )[:MAX_SCOPED_LOW]
    slow_or_excess_list = sorted(
        (
            r
            for r in rows
            if r["stock"] > 0
            and (
                (r["period_sold_qty"] or 0.0) <= 0
                or (
                    r["stock_cover_days"] is not None
                    and r["stock_cover_days"] >= PURCHASE_EXCESS_COVER_DAYS
                )
            )
        ),
        key=lambda r: (-r["stock_value_toman"], r["period_sold_qty"] or 0.0, r["name"]),
    )[:MAX_SCOPED_SLOW]

    new_products: list[dict[str, Any]] = []
    for r in sorted(
        (r for r in rows if r["is_new"]),
        key=lambda r: (r["created_at"] or "", -(r["period_sold_qty"] or 0.0)),
        reverse=True,
    )[:MAX_SCOPED_NEW]:
        grp_vals = group_sales_totals.get(r["group"], [])
        grp_avg = round(sum(grp_vals) / len(grp_vals), 2) if grp_vals else None
        new_products.append({**r, "group_avg_sold_qty": grp_avg})

    priority_rank = {"high_order": 0, "limited_order": 1, "review": 2, "no_order": 3}
    order_plan = sorted(
        rows,
        key=lambda r: (
            priority_rank.get(str(r["priority"]), 4),
            -(r["period_sold_qty"] or 0.0),
            -(r["stock_value_toman"] or 0),
            r["name"],
        ),
    )[:MAX_SCOPED_ORDER_PLAN]

    by_brand: list[dict[str, Any]] = []
    for b_stat in sorted(
        brand_buckets.values(),
        key=lambda b: (-b["sold_amount_toman"], -b["total_products"], b["brand"]),
    ):
        share_pct = (
            round(b_stat["sold_amount_toman"] / total_store_sales * 100, 1)
            if sales_available and total_store_sales > 0
            else None
        )
        by_brand.append(
            {
                **b_stat,
                "sale_change_percent": (
                    _change_pct(b_stat["sold_amount_toman"], b_stat["previous_sold_amount_toman"])
                    if sales_available and comparison_available
                    else None
                ),
                "share_of_total_sales_percent": share_pct,
            }
        )

    labels: list[str] = []
    if matched_brands:
        labels.append("برندهای " + "، ".join(matched_brands))
    elif matched_groups:
        labels.append("گروه‌های " + "، ".join(matched_groups))
    if matched_categories:
        labels.append("دسته‌های " + "، ".join(matched_categories))

    return {
        "scope_label": " · ".join(labels) or "کالاهای منطبق با پرسش",
        "matched_brands": list(matched_brands),
        "matched_groups": list(matched_groups),
        "matched_categories": list(matched_categories),
        "summary": {
            "total_products": len(rows),
            "in_stock": in_stock,
            "low_stock": low_stock,
            "out_of_stock": out_of_stock,
            "total_stock_qty": round(total_stock_qty, 3),
            "total_stock_value_toman": total_stock_value,
            "sales_available": sales_available,
            "purchases_available": purchases_available,
            "comparison_available": comparison_available,
            "sold_qty": round(total_sold_qty, 3) if sales_available else None,
            "sold_amount_toman": total_sold_amount if sales_available else None,
            "previous_sold_qty": round(total_prev_sold_qty, 3) if comparison_available else None,
            "previous_sold_amount_toman": total_prev_sold_amount if comparison_available else None,
            "sale_change_percent": (
                _change_pct(total_sold_amount, total_prev_sold_amount)
                if sales_available and comparison_available
                else None
            ),
            "purchased_qty": round(total_purchased_qty, 3) if purchases_available else None,
            "purchased_amount_toman": total_purchased_amount if purchases_available else None,
            "share_of_total_sales_percent": (
                round(total_sold_amount / total_store_sales * 100, 1)
                if sales_available and total_store_sales > 0
                else None
            ),
        },
        "monthly_breakdown": [scoped_months[k] for k in sorted(scoped_months)],
        "by_brand": by_brand,
        "out_of_stock_products": [_compact_row(r, _OOS_KEYS) for r in out_of_stock_list],
        "low_stock_products": [_compact_row(r, _LOW_STOCK_KEYS) for r in low_stock_list],
        "slow_or_excess_products": [_compact_row(r, _SLOW_KEYS) for r in slow_or_excess_list],
        "new_products": [_compact_row(r, _NEW_KEYS) for r in new_products],
        "order_plan": [_compact_row(r) for r in order_plan],
        "forecast_note": (
            f"پیش‌بینی تقاضای ۳ ماه آینده بر پایه نرخ فروش خطی {days} روز اخیر محاسبه شده و "
            "شامل فصلی‌بودن (مثل شب عید) یا سفارش‌های خرید باز نیست."
        ),
    }


def _product_entry(
    product: Product,
    prices: Sequence[CompetitorPriceOut],
    *,
    sale_row: ReportProductOut | None = None,
    purchase_row: ReportProductOut | None = None,
) -> dict[str, object]:
    competitors: list[dict[str, object]] = []
    for price in prices:
        if price.price is None:
            continue
        amount = toman_amount(price.price, price.currency)
        if amount is None:
            continue
        competitors.append(
            {
                "store": STORE_LABELS.get(price.store, price.store),
                "price_toman": amount,
                "in_stock": price.in_stock,
                "is_fresh": price.is_fresh,
                "is_manual": price.is_manual,
                "change_percent": price.price_change_percent,
                "checked_at": _jalali_datetime(price.last_checked_at),
            }
        )
    price_toman = int(round(float(product.price)))
    price_without_vat_toman = int(round(float(product.price_without_vat)))
    buy_price_toman = (
        int(round(float(product.buy_price)))
        if product.buy_price is not None and product.buy_price > 0
        else None
    )
    gross_profit: int | None = None
    gross_margin_percent: float | None = None
    if buy_price_toman is not None and price_without_vat_toman > 0:
        gross_profit = price_without_vat_toman - buy_price_toman
        gross_margin_percent = round(gross_profit / price_without_vat_toman * 100, 1)

    search_key = (product.sku or product.name).strip()
    entry: dict[str, object] = {
        "id": product.id,
        "external_id": product.external_id,
        "name": product.name,
        "sku": product.sku,
        "section": product.top_group,
        "group": product.main_group_name,
        "sub_group": product.sub_group_name,
        "category": product.category.name if product.category is not None else None,
        "unit": product.unit_name,
        "price_toman": price_toman,
        "price_without_vat_toman": price_without_vat_toman,
        "buy_price_toman": buy_price_toman,
        "estimated_unit_gross_profit_toman": gross_profit,
        "estimated_gross_margin_percent": gross_margin_percent,
        "vat_percent": float(product.extra) if product.extra is not None else 0.0,
        "discount_percent": _opt_float(product.discount, ndigits=2),
        "sale_pack_price_toman": _opt_toman(product.sale_pack_price),
        "sale_box_price_toman": _opt_toman(product.sale_box_price),
        "use_price_toman": _opt_toman(product.use_price),
        "number_in_pack": _opt_float(product.number_in_pack),
        "number_in_box": _opt_float(product.number_in_box),
        "weight": _opt_float(product.weight),
        "stock": round(float(product.stock), 3),
        "ware_remain": _opt_float(product.ware_remain),
        "is_special": product.is_special,
        "pricing_mode": product.pricing_mode,
        "pinned": product.pinned,
        "sale_type_id": product.sale_type_id,
        "allowed_decrease_percent": _opt_float(product.allowed_decrease_percent, ndigits=2),
        "allowed_increase_percent": _opt_float(product.allowed_increase_percent, ndigits=2),
        "synced_at": _jalali_datetime(product.synced_at),
        "competitor_prices": competitors,
        "panel_path": f"/products?q={quote(search_key)}" if search_key else "/products",
    }
    if sale_row is not None:
        entry["period_sales"] = {
            "quantity": round(sale_row.quantity, 3),
            "amount_toman": sale_row.amount,
            "invoice_count": sale_row.invoice_count,
            "share_percent": sale_row.share_percent,
        }
    if purchase_row is not None:
        entry["period_purchases"] = {
            "quantity": round(purchase_row.quantity, 3),
            "amount_toman": purchase_row.amount,
            "invoice_count": purchase_row.invoice_count,
            "share_percent": purchase_row.share_percent,
        }
    return entry


def _catalog_sections_detail(sections: Sequence[CatalogSectionOut]) -> list[dict[str, object]]:
    detail: list[dict[str, object]] = []
    for section in sections:
        if section.items <= 0:
            continue
        detail.append(
            {
                "section": section.top_group,
                "items": section.items,
                "group_count": section.group_count,
                "brand_count": section.brand_count,
                "stock_value_toman": section.stock_value,
                "top_groups": [
                    {
                        "group": brand.group_name,
                        "brand": brand.brand,
                        "count": brand.count,
                        "stock_value_toman": brand.stock_value,
                    }
                    for brand in section.brands[:MAX_SECTION_GROUPS]
                ],
            }
        )
    return detail


def _compact_purchase_plan(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    if raw is None:
        return None
    products = raw.get("products")
    bounded: list[Any] = (
        cast("list[Any]", products)[:MAX_PURCHASE_PLAN_PRODUCTS]
        if isinstance(products, list)
        else []
    )
    return {
        "policy": raw.get("policy"),
        "summary": raw.get("summary"),
        "sections": raw.get("sections"),
        "products": bounded,
    }


def _compact_sales_report(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "totals": raw.get("totals"),
        "comparison": raw.get("comparison"),
        "models": raw.get("models"),
        "categories": raw.get("categories"),
        "top_products": raw.get("top_products"),
        "top_quantity_products": raw.get("top_quantity_products"),
        "declining_products": raw.get("declining_products"),
        "growing_products": raw.get("growing_products"),
        "product_concentration": raw.get("product_concentration"),
    }


class _RequestReportCache(ReportService):
    """Request-scoped memoized ReportService that prefers persisted PostgreSQL history.

    One assistant turn touches the same sale/purchase/previous windows across
    DashboardAnalysisService, ReportAnalysisService, the purchase plan, and
    scoped brand analytics. Reusing each window once avoids repeated Parsina
    detail scans (and prevents thrashing the 512-entry shared HTTP cache).
    """

    def __init__(self, session: Session) -> None:
        super().__init__(session)
        self._cache: dict[tuple[ReportKind, date, date], ReportOut] = {}
        self._category_map: tuple[dict[int, str], dict[str, str]] | None = None

    def _with_breakdown(self, report: ReportOut) -> ReportOut:
        if report.breakdown or not any(invoice.lines for invoice in report.invoices):
            return report
        if self._category_map is None:
            self._category_map = self.category_lookup()
        external_categories, sku_categories = self._category_map
        breakdown = aggregate_breakdown(
            report.invoices,
            external_categories=external_categories,
            sku_categories=sku_categories,
        )
        return report.model_copy(update={"breakdown": breakdown})

    def seed(self, report: ReportOut) -> ReportOut:
        enriched = self._with_breakdown(report)
        self._cache[(report.kind, report.from_date, report.to_date)] = enriched
        return enriched

    @staticmethod
    def _project(base: ReportOut, *, period: str, view: ReportView) -> ReportOut:
        return base.model_copy(
            update={
                "period": period,
                "view": view,
                "invoices": base.invoices if view == "invoice" else [],
                "products": base.products if view == "product" else [],
            }
        )

    def get_full(
        self,
        *,
        kind: ReportKind,
        period: str = "30_days",
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> ReportOut:
        """Return a cached ReportOut with both `invoices` and `products` populated."""
        today = (datetime.now(UTC) + TEHRAN_OFFSET).date()
        window = select_window(
            period,
            periods=available_periods(today=today),
            from_date=from_date,
            to_date=to_date,
        )
        key = (kind, window.from_date, window.to_date)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        fetched = super().get(
            kind=kind,
            period="custom",
            from_date=window.from_date,
            to_date=window.to_date,
            view="invoice",
        )
        enriched = fetched.model_copy(update={"products": aggregate_products(fetched.invoices)})
        self._cache[key] = enriched
        return enriched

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
        if sale_type_id is not None or top_group is not None or q.strip():
            return super().get(
                kind=kind,
                period=period,
                from_date=from_date,
                to_date=to_date,
                sale_type_id=sale_type_id,
                top_group=top_group,
                q=q,
                view=view,
            )
        today = (datetime.now(UTC) + TEHRAN_OFFSET).date()
        window = select_window(
            period,
            periods=available_periods(today=today),
            from_date=from_date,
            to_date=to_date,
        )
        enriched = self.get_full(
            kind=kind,
            period=window.key,
            from_date=window.from_date,
            to_date=window.to_date,
        )
        return self._project(enriched, period=window.key, view=view)

    def header_totals(
        self,
        *,
        kind: ReportKind,
        from_date: date,
        to_date: date,
        sale_type_id: int | None = None,
    ) -> tuple[bool, int | None, int | None]:
        if sale_type_id is None:
            cached = self._cache.get((kind, from_date, to_date))
            if cached is not None:
                if not cached.configured:
                    return False, None, None
                return True, cached.totals.amount, cached.totals.invoice_count
        return super().header_totals(
            kind=kind,
            from_date=from_date,
            to_date=to_date,
            sale_type_id=sale_type_id,
        )


class AssistantService:
    """Builds the live panel context and starts one streamed chat reply."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def _sync_status(self) -> dict[str, object]:
        parsina = SyncStateRepository(self._session).get()
        competitors = CompetitorSyncStateRepository(self._session).get()
        return {
            "parsina": {
                "last_attempt_at": _jalali_datetime(parsina.last_attempt_at),
                "last_success_at": _jalali_datetime(parsina.last_success_at),
                "last_error": parsina.last_error,
                "last_processed": parsina.last_processed,
                "last_created": parsina.last_created,
                "last_updated": parsina.last_updated,
                "last_deactivated": parsina.last_deactivated,
                "last_skipped": parsina.last_skipped,
                "is_running": parsina.running_since is not None,
            },
            "competitors": {
                "last_attempt_at": _jalali_datetime(competitors.last_attempt_at),
                "last_success_at": _jalali_datetime(competitors.last_success_at),
                "last_error": competitors.last_error,
                "last_checked": competitors.last_checked,
                "last_updated": competitors.last_updated,
                "last_failed": competitors.last_failed,
                "last_blocked": competitors.last_blocked,
                "last_skipped": competitors.last_skipped,
                "last_partial": competitors.last_partial,
                "is_running": competitors.running_since is not None,
            },
        }

    def _saved_analyses_summary(self) -> dict[str, object]:
        reports = AnalysisReportRepository(self._session).list_latest_summaries(limit=6)
        product_count = ProductAnalysisReportRepository(self._session).count()
        history_counts = AnalysisHistoryRepository(self._session).count_by_scope()
        return {
            "latest_reports": [
                {
                    "scope": row.scope,
                    "model_id": row.model_id,
                    "generated_at": _jalali_datetime(row.generated_at),
                }
                for row in reports
            ],
            "product_reports_count": product_count,
            "history_counts": history_counts,
        }

    def _backup_status(self) -> dict[str, object]:
        settings = SettingsService(self._session)
        backups = BackupRepository(self._session)
        last_completed = backups.last_completed()
        last_attempt = backups.last_attempt(("manual", "scheduled"))
        return {
            "enabled": settings.get_backup_enabled(),
            "interval_minutes": settings.get_backup_interval_minutes(),
            "last_completed_at": (
                _jalali_datetime(last_completed.created_at) if last_completed is not None else None
            ),
            "last_attempt_at": (
                _jalali_datetime(last_attempt.created_at) if last_attempt is not None else None
            ),
            "last_attempt_status": last_attempt.status if last_attempt is not None else None,
        }

    def _users_summary(self) -> dict[str, object]:
        admins = AdminRepository(self._session).list_all()
        counts = Counter(admin.role for admin in admins)
        return {
            "total": len(admins),
            "by_role": dict(sorted(counts.items())),
        }

    def _product_matches(
        self,
        user_messages: Sequence[str],
        *,
        fallback_terms: Sequence[str] | None = None,
        sale_report: ReportOut | None = None,
        purchase_report: ReportOut | None = None,
    ) -> list[dict[str, object]]:
        terms = (
            list(fallback_terms)
            if fallback_terms is not None
            else conversation_query_terms(user_messages)
        )
        if not terms:
            return []
        products = ProductRepository(self._session).search_active_terms(
            terms, limit=MAX_PRODUCT_MATCHES
        )
        if not products:
            return []
        prices = CompetitorService(self._session).prices_for_products({p.id for p in products})
        sale_by_id, sale_by_sku = _report_lookup(sale_report)
        purchase_by_id, purchase_by_sku = _report_lookup(purchase_report)
        return [
            _product_entry(
                product,
                prices.get(product.id, []),
                sale_row=_match_report_product(product, by_id=sale_by_id, by_sku=sale_by_sku),
                purchase_row=_match_report_product(
                    product, by_id=purchase_by_id, by_sku=purchase_by_sku
                ),
            )
            for product in products
        ]

    def _scoped_products(
        self,
        *,
        matched_brands: Sequence[str],
        matched_groups: Sequence[str],
        matched_category_ids: Sequence[int],
    ) -> list[Product]:
        if not (matched_brands or matched_groups or matched_category_ids):
            return []
        repo = ProductRepository(self._session)
        seen: dict[int, Product] = {}
        if matched_groups or matched_category_ids:
            for product in repo.list_active_by_scope(
                group_names=matched_groups,
                category_ids=matched_category_ids,
                limit=MAX_SCOPED_PRODUCTS,
            ):
                seen[product.id] = product
        if matched_brands and len(seen) < MAX_SCOPED_PRODUCTS:
            for product in repo.search_active_terms(
                matched_brands,
                limit=MAX_SCOPED_PRODUCTS - len(seen),
            ):
                seen.setdefault(product.id, product)
        return list(seen.values())[:MAX_SCOPED_PRODUCTS]

    def build_context(
        self,
        query: str | Sequence[str],
    ) -> dict[str, Any]:
        """One bounded JSON-safe snapshot of the full panel for the system prompt."""
        user_messages = [query] if isinstance(query, str) else list(query)
        latest_query = user_messages[-1] if user_messages else ""
        current_day = (datetime.now(UTC) + TEHRAN_OFFSET).date()
        period, from_date, to_date, period_note = detect_requested_period(
            latest_query, today=current_day
        )

        # Preload uncapped persisted invoices from PostgreSQL FIRST so every
        # downstream report builder reuses them (and live Parsina windows are
        # fetched at most once across dashboard, sales, purchase, and scoped).
        window = select_window(
            period,
            periods=available_periods(today=current_day),
            from_date=from_date,
            to_date=to_date,
        )
        window_start, window_end = window.from_date, window.to_date
        prev_days = (window_end - window_start).days + 1
        prev_to = window_start - timedelta(days=1)
        prev_from = prev_to - timedelta(days=prev_days - 1)

        history_repo = ParsinaHistoryRepository(self._session)
        history_service = ParsinaHistorySyncService(self._session)
        history_state = ParsinaHistorySyncStateRepository(self._session).get()
        coverage_map = history_repo.invoice_coverage()

        cached_reports = _RequestReportCache(self._session)
        persisted_sale = history_service.load_report_out(
            kind="sale", period=period, from_date=window_start, to_date=window_end
        )
        persisted_purchase = history_service.load_report_out(
            kind="purchase", period=period, from_date=window_start, to_date=window_end
        )
        persisted_prev = (
            history_service.load_report_out(
                kind="sale", period="custom", from_date=prev_from, to_date=prev_to
            )
            if persisted_sale is not None
            else None
        )
        persisted_prev_purchase = history_service.load_report_out(
            kind="purchase", period="custom", from_date=prev_from, to_date=prev_to
        )
        if persisted_sale is not None:
            cached_reports.seed(persisted_sale)
        if persisted_purchase is not None:
            cached_reports.seed(persisted_purchase)
        if persisted_prev is not None:
            cached_reports.seed(persisted_prev)
        if persisted_prev_purchase is not None:
            cached_reports.seed(persisted_prev_purchase)

        analysis = DashboardAnalysisService(self._session, reports=cached_reports).build(
            period=period,
            from_date=from_date,
            to_date=to_date,
            include_details=True,
        )
        data_quality: dict[str, Any] = dict(analysis["data_quality"])
        notes = list(data_quality.get("notes") or [])
        if period_note is not None:
            notes.append(period_note)
        data_quality["notes"] = notes

        sales_report_data: dict[str, Any] | None = None
        purchase_plan_data: dict[str, Any] | None = None
        sale_raw: ReportOut | None = None
        sale_prev_raw: ReportOut | None = None
        purchase_raw: ReportOut | None = None
        if analysis["activity"]["configured"]:
            report_analysis = ReportAnalysisService(self._session, reports=cached_reports)
            sales_full = report_analysis.build(
                kind="sale",
                period=period,
                from_date=from_date,
                to_date=to_date,
            )
            purchase_full = report_analysis.build(
                kind="purchase",
                period=period,
                from_date=from_date,
                to_date=to_date,
            )
            sales_report_data = _compact_sales_report(sales_full)
            purchase_plan_data = _compact_purchase_plan(purchase_full.get("purchase_plan"))

            sale_raw = cached_reports.get_full(
                kind="sale",
                period=period,
                from_date=from_date,
                to_date=to_date,
            )
            purchase_raw = cached_reports.get_full(
                kind="purchase",
                period=period,
                from_date=from_date,
                to_date=to_date,
            )
            if sale_raw.configured:
                sale_prev_raw = cached_reports.get_full(
                    kind="sale",
                    period="custom",
                    from_date=prev_from,
                    to_date=prev_to,
                )

        sections = DashboardService(self._session).catalog_breakdown()
        categories = CategoryRepository(self._session).list()
        sale_types = SaleTypeRepository(self._session).list()
        matched_brands, matched_groups, matched_cat_ids, fallback_terms = match_catalog_entities(
            user_messages, sections=sections, categories=categories
        )
        matched_cat_names = [cat.name for cat in categories if cat.id in matched_cat_ids]

        if persisted_sale is not None:
            sale_raw = persisted_sale
            data_quality["sales_details_available"] = True
            notes = [n for n in notes if "سقف ۲۰۰ فاکتور" not in n]
            data_quality["notes"] = notes
            if persisted_prev is not None:
                sale_prev_raw = persisted_prev
        if persisted_purchase is not None:
            purchase_raw = persisted_purchase
            data_quality["purchase_details_available"] = True

        # Optional last-year seasonal comparison when persisted history spans 1y+.
        seasonal_last_year: dict[str, Any] | None = None
        ly_start = window_start - timedelta(days=365)
        ly_end = window_end - timedelta(days=365)
        persisted_ly = history_service.load_report_out(
            kind="sale", period="custom", from_date=ly_start, to_date=ly_end
        )
        if persisted_ly is not None:
            seasonal_last_year = {
                "period": {
                    "from": jalali_date(ly_start),
                    "to": jalali_date(ly_end),
                },
                "sale_amount_toman": persisted_ly.totals.amount,
                "sale_qty": round(persisted_ly.totals.quantity, 3),
                "invoice_count": persisted_ly.totals.invoice_count,
            }

        snapshot_days = history_repo.stock_snapshot_days()
        returns_summary = history_repo.returns_summary(from_date=window_start, to_date=window_end)
        top_suppliers = history_repo.top_suppliers(from_date=window_start, to_date=window_end)
        persisted_history: dict[str, Any] = {
            "sale_invoices_stored": coverage_map.get("sale", {}).get("count", 0),
            "purchase_invoices_stored": coverage_map.get("purchase", {}).get("count", 0),
            "sale_min_date": (
                jalali_date(coverage_map["sale"]["min_date"])
                if coverage_map.get("sale", {}).get("min_date") is not None
                else None
            ),
            "sale_max_date": (
                jalali_date(coverage_map["sale"]["max_date"])
                if coverage_map.get("sale", {}).get("max_date") is not None
                else None
            ),
            "stock_snapshot_days": snapshot_days,
            "last_success_at": _jalali_datetime(history_state.last_success_at),
            "used_uncapped_sale_history": persisted_sale is not None,
            "used_uncapped_purchase_history": persisted_purchase is not None,
        }

        has_invoices = bool(
            coverage_map.get("sale", {}).get("count", 0)
            or coverage_map.get("purchase", {}).get("count", 0)
        )
        has_returns = bool(
            returns_summary["sale_returns"]["doc_count"]
            or returns_summary["purchase_returns"]["doc_count"]
        )
        dynamic_available = list(DATA_COVERAGE["available"])
        dynamic_unavailable = list(DATA_COVERAGE["unavailable"])
        if has_invoices:
            dynamic_available.append(
                "فاکتورهای ذخیره‌شده فروش و خرید بدون سقف ۲۰۰ فاکتور و تأمین‌کنندگان برتر"
            )
            dynamic_unavailable = [u for u in dynamic_unavailable if "تأمین‌کنندگان" not in u]
        if has_returns:
            dynamic_available.append("مرجوعی‌های فروش و خرید بر اساس اسناد رسید و حواله انبار")
            dynamic_unavailable = [u for u in dynamic_unavailable if "مرجوعی" not in u]
        if snapshot_days >= 2:
            dynamic_available.append("تاریخچه روزانه موجودی ذخیره‌شده در پنل")
            dynamic_unavailable = [u for u in dynamic_unavailable if "تاریخچه موجودی" not in u]
        if seasonal_last_year is not None:
            dynamic_available.append("مقایسه فصلی با همان بازه در سال قبل")
        dynamic_coverage = {"available": dynamic_available, "unavailable": dynamic_unavailable}

        scoped_analysis: dict[str, Any] | None = None
        scoped_items = self._scoped_products(
            matched_brands=matched_brands,
            matched_groups=matched_groups,
            matched_category_ids=matched_cat_ids,
        )
        if scoped_items:
            scoped_prices = CompetitorService(self._session).prices_for_products(
                {p.id for p in scoped_items}
            )
            window_days = int(analysis["activity"]["period"]["days"])
            threshold = SettingsService(self._session).get_threshold()
            scoped_analysis = _build_scoped_analysis(
                products=scoped_items,
                prices=scoped_prices,
                matched_brands=matched_brands,
                matched_groups=matched_groups,
                matched_categories=matched_cat_names,
                sale_report=sale_raw,
                sale_prev_report=sale_prev_raw,
                purchase_report=purchase_raw,
                low_stock_threshold=threshold,
                today=current_day,
                days=window_days,
            )
            if snapshot_days >= 1:
                stock_hist = history_repo.stock_history_for_products(
                    [p.id for p in scoped_items], since_date=window_start
                )
                scoped_analysis["stock_history_summary"] = {
                    "snapshot_days": snapshot_days,
                    "products_with_history": len(stock_hist),
                }

        return {
            "generated_at": jalali_date(current_day),
            "requested_period": {
                "key": period,
                "label": _PERIOD_LABELS.get(period, "بازه دلخواه"),
                "from": analysis["activity"]["period"]["from"],
                "to": analysis["activity"]["period"]["to"],
                "days": analysis["activity"]["period"]["days"],
            },
            "activity": analysis["activity"],
            "sales": analysis["sales"],
            "purchases": analysis["purchases"],
            "comparison": analysis["comparison"],
            "category_analysis": analysis["category_analysis"],
            "inventory_status": analysis["inventory_status"],
            "products": analysis["products"],
            "sales_report": sales_report_data,
            "purchase_plan": purchase_plan_data,
            "scoped_analysis": scoped_analysis,
            "persisted_history": persisted_history,
            "returns_summary": returns_summary if has_returns else None,
            "top_suppliers": top_suppliers or None,
            "seasonal_last_year": seasonal_last_year,
            "catalog": analysis["catalog"],
            "catalog_sections_detail": _catalog_sections_detail(sections),
            "competitor_gaps": analysis["competitor_gaps"],
            "product_matches": self._product_matches(
                user_messages,
                fallback_terms=fallback_terms or None,
                sale_report=sale_raw,
                purchase_report=purchase_raw,
            ),
            "sale_types": [
                {
                    "id": row.id,
                    "code": row.code,
                    "title": row.title,
                    "prepayment_percent": row.prepayment_percent,
                    "installment_count": row.installment_count,
                    "is_active": row.is_active,
                    "description": row.description,
                }
                for row in sale_types
            ],
            "categories": [{"id": row.id, "name": row.name} for row in categories],
            "settings": SettingsService(self._session).get_all(),
            "sync_status": self._sync_status(),
            "saved_analyses_summary": self._saved_analyses_summary(),
            "backup_status": self._backup_status(),
            "users_summary": self._users_summary(),
            "panel_routes": PANEL_ROUTES,
            "data_coverage": dynamic_coverage,
            "data_quality": data_quality,
        }

    def stream(
        self,
        messages: Sequence[AssistantChatMessageIn],
        *,
        system_prompt: str = "",
    ) -> AIStream:
        """Start the model stream for a validated conversation history."""
        history = list(messages)[-ASSISTANT_HISTORY_LIMIT:]
        user_messages = [message.content for message in history if message.role == "user"]
        resolved_prompt = assistant_system_prompt(
            self.build_context(user_messages), system_prompt=system_prompt
        )
        chat: list[AIMessage] = []
        for message in history:
            if message.role == "user":
                chat.append({"role": "user", "content": message.content})
            else:
                chat.append({"role": "assistant", "content": message.content})
        return AIService(self._session).stream(chat, system_prompt=resolved_prompt)
