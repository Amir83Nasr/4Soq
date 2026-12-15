"""Deterministic report invoices for Development/Staging simulations.

Parsina is not reachable in local development, and the saved invoice dumps only
cover a short fixed window, so the report pages would otherwise be empty. This
module fabricates Parsina-shaped sale/purchase invoices across any window from
a stable hash of the day and invoice index — same shape the live endpoints
return, no network, no credentials, and no writes.

It is only called by `ReportService` for the Development and Staging
simulations; live Parsina and Production stay untouched.
"""

from __future__ import annotations

import hashlib
import random
from datetime import date, timedelta
from typing import Any

import jdatetime  # type: ignore[import-untyped]

from app.models import Product, SaleType

SALE_CUSTOMERS = (
    "فروشگاه آریا",
    "دیجی‌کالا",
    "فروشگاه پارس",
    "هایپر مارکت مرکزی",
    "مشتری خرد",
)
PURCHASE_SUPPLIERS = (
    "شرکت دیپوینت",
    "بازرگانی آرمان",
    "تأمین‌کننده مرکزی",
    "واردات پرشیا",
)
DEFAULT_SALE_TYPES: tuple[tuple[int, str], ...] = (
    (1, "نقدی"),
    (2, "۳ ماهه"),
    (3, "۶ ماهه"),
    (4, "۹ ماهه"),
    (5, "۱۲ ماهه"),
)
SALE_INVOICES_PER_DAY = (2, 4)
PURCHASE_INVOICES_PER_DAY = (1, 3)
LINES_PER_INVOICE = (1, 3)
BASE_PRICE_TOMAN = 100_000


def _rng(*parts: object) -> random.Random:
    """Stable random stream for one synthetic report day/invoice."""
    digest = hashlib.sha256("|".join(str(part) for part in parts).encode()).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))  # noqa: S311 — demo data


def _jalali(date_value: date) -> str:
    jalali = jdatetime.date.fromgregorian(date=date_value)  # type: ignore[reportUnknownMemberType]
    return f"{jalali.year:04d}/{jalali.month:02d}/{jalali.day:02d}"


def _invoice_id(day: date, kind: str, index: int) -> int:
    return 700_000_000 + day.toordinal() * 8 + index * 2 + (0 if kind == "sale" else 1)


def demo_report_invoices(
    *,
    kind: str,
    from_date: date,
    to_date: date,
    products: list[Product],
    sale_types: list[SaleType],
) -> list[dict[str, Any]]:
    """Parsina-shaped invoices for one direction and date window."""
    if kind not in ("sale", "purchase"):
        raise ValueError("نوع گزارش نامعتبر است")
    if not products or from_date > to_date:
        return []

    sale = kind == "sale"
    types = [(row.id, row.title) for row in sale_types] or list(DEFAULT_SALE_TYPES)
    invoices: list[dict[str, Any]] = []
    day = from_date
    while day <= to_date:
        rng = _rng("report-day", kind, day.isoformat())
        low, high = SALE_INVOICES_PER_DAY if sale else PURCHASE_INVOICES_PER_DAY
        for index in range(rng.randint(low, high)):
            invoice_rng = _rng("report-invoice", kind, day.isoformat(), index)
            type_id, type_title = invoice_rng.choice(types)
            line_count = min(invoice_rng.randint(*LINES_PER_INVOICE), len(products))
            details: list[dict[str, Any]] = []
            for product in invoice_rng.sample(products, k=line_count):
                quantity = invoice_rng.randint(1, 10) if sale else invoice_rng.randint(2, 20)
                # The catalog price is VAT-inclusive; invoice lines start from
                # the pre-VAT shelf price and carry the product's VAT rate as
                # their linear addition, matching Parsina's `AdditionPercent`.
                base = max(
                    float(product.price_without_vat or 0) or float(product.price or 0),
                    BASE_PRICE_TOMAN,
                )
                vat_percent = float(product.vat_percent)
                # Sales sit near the shelf price; purchases come in below it.
                unit = base * (
                    invoice_rng.uniform(0.97, 1.06) if sale else invoice_rng.uniform(0.72, 0.9)
                )
                unit_rial = int(round(unit * 10))
                total_rial = unit_rial * quantity
                addition_rial = int(round(total_rial * vat_percent / 100))
                details.append(
                    {
                        "goodid": product.external_id,
                        "goodcode": product.sku,
                        "goodname": product.name,
                        "TotalCount": quantity,
                        # Parsina money is rial; the report service converts once.
                        "UnitPrice": unit_rial,
                        "TotalPrice": total_rial,
                        "LinearOffPercent": 0,
                        "LinearOffPrice": 0,
                        "PriceAfterOff": total_rial,
                        "AdditionPercent": vat_percent,
                        "AdditionPrice": addition_rial,
                        "NetPrice": total_rial + addition_rial,
                    }
                )
            counterparty = invoice_rng.choice(SALE_CUSTOMERS if sale else PURCHASE_SUPPLIERS)
            invoices.append(
                {
                    "id": _invoice_id(day, kind, index),
                    "Number": 1_000 + (day.toordinal() % 8_000) * 8 + index,
                    "Date": _jalali(day),
                    "IsCancel": False,
                    "isConfirm": True,
                    "SaleTypeId": type_id,
                    "SaleTerms": type_title,
                    "NetTotal": sum(line["NetPrice"] for line in details),
                    "Ezafat": 0,
                    "Kosoorat": 0,
                    "TotalLinearAdditions": sum(line["AdditionPrice"] for line in details),
                    # Sale invoices carry the customer; purchases the supplier.
                    "BuyerName" if sale else "SellerName": counterparty,
                    "Details": details,
                }
            )
        day += timedelta(days=1)
    return invoices
