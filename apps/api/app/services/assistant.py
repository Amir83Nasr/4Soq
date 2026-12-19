"""Panel chat assistant — live panel context plus streamed conversation replies.

The assistant answers questions about the whole panel. The client sends only
its conversation messages; the server builds a bounded, privacy-safe JSON
snapshot (dashboard activity, catalog, competitor gaps, query-matched
products, sale plans, categories, and settings) and prepends it to the system
prompt. A product mentioned in the latest user message is matched against the
catalog so questions about a specific item include that item's price, stock,
and fresh competitor prices. No credentials, user accounts, backup data,
invoice counterparties, or competitor URLs enter the context.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.integrations.openai_compatible import AIMessage
from app.models import Product
from app.repositories import CategoryRepository, ProductRepository, SaleTypeRepository
from app.schemas.ai import AssistantChatMessageIn
from app.schemas.competitor import CompetitorPriceOut
from app.schemas.dashboard import CatalogSectionOut
from app.services.ai import AIService, AIStream
from app.services.analysis_prompts import assistant_system_prompt
from app.services.cardex import TEHRAN_OFFSET, jalali_date
from app.services.competitor import STORE_LABELS, CompetitorService
from app.services.dashboard import DashboardService
from app.services.dashboard_analysis import DashboardAnalysisService
from app.services.settings import SettingsService

# Recent turns sent to the provider; older history is dropped to bound tokens.
ASSISTANT_HISTORY_LIMIT = 24
MAX_PRODUCT_TERMS = 8
MAX_PRODUCT_MATCHES = 12
MAX_SECTION_GROUPS = 8
ACTIVITY_PERIOD = "30_days"

_TRANSLATION = str.maketrans({"ي": "ی", "ك": "ک", "ة": "ه"})
_TOKEN_PATTERN = re.compile(r"[\u0600-\u06FFA-Za-z0-9\u200c]+")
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


def toman_amount(value: float | None, currency: str | None) -> int | None:
    """Competitor price in Toman; only IRR values are divided by ten."""
    if value is None:
        return None
    amount = value / 10 if currency == "IRR" else value
    return int(round(amount))


def _product_entry(product: Product, prices: Sequence[CompetitorPriceOut]) -> dict[str, object]:
    competitors: list[dict[str, object]] = []
    for price in prices:
        if not price.is_fresh or price.price is None:
            continue
        amount = toman_amount(price.price, price.currency)
        if amount is None:
            continue
        competitors.append(
            {
                "store": STORE_LABELS.get(price.store, price.store),
                "price_toman": amount,
                "in_stock": price.in_stock,
                "change_percent": price.price_change_percent,
            }
        )
    return {
        "id": product.id,
        "name": product.name,
        "sku": product.sku,
        "section": product.top_group,
        "group": product.main_group_name,
        "category": product.category.name if product.category is not None else None,
        "unit": product.unit_name,
        "price_toman": int(round(float(product.price))),
        "price_without_vat_toman": int(round(float(product.price_without_vat))),
        "vat_percent": float(product.extra) if product.extra is not None else 0.0,
        "stock": round(float(product.stock), 3),
        "pricing_mode": product.pricing_mode,
        "pinned": product.pinned,
        "competitor_prices": competitors,
    }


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


class AssistantService:
    """Builds the live panel context and starts one streamed chat reply."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def _product_matches(self, query: str) -> list[dict[str, object]]:
        terms = query_terms(query)
        if not terms:
            return []
        products = ProductRepository(self._session).search_active_terms(
            terms, limit=MAX_PRODUCT_MATCHES
        )
        if not products:
            return []
        prices = CompetitorService(self._session).prices_for_products({p.id for p in products})
        return [_product_entry(product, prices.get(product.id, [])) for product in products]

    def build_context(self, query: str) -> dict[str, Any]:
        """One bounded JSON-safe snapshot of the panel for the system prompt."""
        analysis = DashboardAnalysisService(self._session).build(
            period=ACTIVITY_PERIOD, include_details=False
        )
        sections = DashboardService(self._session).catalog_breakdown()
        categories = CategoryRepository(self._session).list()
        sale_types = SaleTypeRepository(self._session).list()
        current_day = (datetime.now(UTC) + TEHRAN_OFFSET).date()
        return {
            "generated_at": jalali_date(current_day),
            "activity": analysis["activity"],
            "comparison": analysis["comparison"],
            "catalog": analysis["catalog"],
            "catalog_sections_detail": _catalog_sections_detail(sections),
            "competitor_gaps": analysis["competitor_gaps"],
            "product_matches": self._product_matches(query),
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
            "data_quality": analysis["data_quality"],
        }

    def stream(
        self,
        messages: Sequence[AssistantChatMessageIn],
        *,
        system_prompt: str = "",
    ) -> AIStream:
        """Start the model stream for a validated conversation history."""
        history = list(messages)[-ASSISTANT_HISTORY_LIMIT:]
        latest_user = next(
            (message.content for message in reversed(history) if message.role == "user"),
            "",
        )
        resolved_prompt = assistant_system_prompt(
            self.build_context(latest_user), system_prompt=system_prompt
        )
        chat: list[AIMessage] = []
        for message in history:
            if message.role == "user":
                chat.append({"role": "user", "content": message.content})
            else:
                chat.append({"role": "assistant", "content": message.content})
        return AIService(self._session).stream(chat, system_prompt=resolved_prompt)
