"""Parsina invoice amount helpers — shared by reports and cardex.

Parsina stores each line's net amount in `NetPrice` (rial, already including the
line's own `AdditionPrice`/VAT). Invoice-level additions such as value-added tax
added in the footer (`addOrDiscounts`/`Ezafat`) are not part of any line; they
only show up in the header `NetTotal`. These helpers spread the difference
between `NetTotal` and the sum of line nets across the lines proportionally, so
line, product and category totals include invoice-level VAT and still add up to
the invoice total.
"""

from __future__ import annotations

from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any

from app.integrations.parsina import field, integer

RIALS_PER_TOMAN = 10

# Parsina goodId → VAT percent, and good code/SKU → VAT percent.
VatLookup = tuple[dict[int, Decimal], dict[str, Decimal]]


def _decimal(raw: Any) -> Decimal:
    if raw is None or raw == "":
        return Decimal("0")
    try:
        return Decimal(str(raw))
    except (ArithmeticError, ValueError):
        return Decimal("0")


def _toman(value: Decimal) -> int:
    return int((value / RIALS_PER_TOMAN).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def line_net_rial(line: dict[str, Any]) -> Decimal:
    """Parsina line net amount in rial (includes the line's own additions)."""
    return _decimal(field(line, "NetPrice", "PriceAfterOff", "TotalPrice"))


def line_vat_rate(line: dict[str, Any]) -> Decimal:
    """VAT percent carried by the invoice line itself, or 0 when absent."""
    return max(_decimal(field(line, "AdditionPercent")), Decimal("0"))


def vat_lookup_keys(lines: list[dict[str, Any]]) -> tuple[set[int], set[str]]:
    """Catalog keys (goodId, good code) needed to resolve line VAT rates."""
    good_ids: set[int] = set()
    skus: set[str] = set()
    for line in lines:
        good_id = integer(field(line, "goodid", "goodId"))
        if good_id is not None:
            good_ids.add(good_id)
        code = field(line, "goodcode", "goodCode")
        if code is not None and str(code).strip():
            skus.add(str(code).strip())
    return good_ids, skus


def vat_rates_for_lines(
    lines: list[dict[str, Any]],
    *,
    lookup: VatLookup | None = None,
) -> list[Decimal]:
    """VAT percent per line, taken from the product's own configured rate.

    Parsina `extra` is synced to `Product.extra`, so the catalog lookup is the
    source of truth for every line; the line-level `AdditionPercent` is only a
    fallback when the product is missing from the catalog.
    """
    inline = [line_vat_rate(line) for line in lines]
    if lookup is None:
        return inline
    by_good_id, by_sku = lookup
    rates: list[Decimal] = []
    for index, line in enumerate(lines):
        rate: Decimal | None = None
        good_id = integer(field(line, "goodid", "goodId"))
        if good_id is not None and good_id in by_good_id:
            rate = by_good_id[good_id]
        else:
            code = field(line, "goodcode", "goodCode")
            if code is not None and str(code).strip() in by_sku:
                rate = by_sku[str(code).strip()]
        rates.append(max(rate if rate is not None else inline[index], Decimal("0")))
    return rates


def invoice_net_total_rial(invoice: dict[str, Any]) -> Decimal | None:
    """Header `NetTotal` in rial, or None when the endpoint omitted it."""
    raw = field(invoice, "NetTotal")
    if raw is None or raw == "":
        return None
    return _decimal(raw)


def _allocate_delta(delta: int, weights: list[Decimal]) -> list[int]:
    """Split an integer delta by weights, rounding with the largest remainder."""
    if delta == 0:
        return [0] * len(weights)
    total = sum(weights)
    if total <= 0:
        weights = [Decimal("1")] * len(weights)
        total = Decimal(len(weights))
    exact = [Decimal(delta) * weight / total for weight in weights]
    shares = [int(value.to_integral_value(rounding=ROUND_FLOOR)) for value in exact]
    remainder = delta - sum(shares)
    order = sorted(
        range(len(weights)),
        key=lambda index: (exact[index] - shares[index], -index),
        reverse=True,
    )
    for index in order[:remainder]:
        shares[index] += 1
    return shares


def allocate_invoice_line_amounts(
    line_nets_rial: list[Decimal],
    *,
    net_total_rial: Decimal | None,
    vat_rates: list[Decimal] | None = None,
) -> list[int]:
    """Integer-toman line amounts that sum to the invoice net total.

    The base line amount is the line's `NetPrice` (rial → toman). Any gap
    between the header `NetTotal` and the sum of line nets is how Parsina's
    invoice-level additions/discounts (including footer VAT) reach the lines.
    Positive gaps are distributed by each line's taxable amount
    (`NetPrice × VAT%`) so exempt lines stay untaxed; without VAT rates or for
    discounts the split stays proportional to line nets.
    """
    base = [_toman(value) for value in line_nets_rial]
    if net_total_rial is None or not base:
        return base
    invoice_total = _toman(net_total_rial)
    if invoice_total <= 0:
        return base
    delta = invoice_total - sum(base)
    if delta == 0:
        return base
    weights = [max(value, Decimal("0")) for value in line_nets_rial]
    if delta > 0 and vat_rates is not None:
        vat_weights = [
            weight * max(rate, Decimal("0")) / Decimal("100")
            for weight, rate in zip(weights, vat_rates, strict=True)
        ]
        if sum(vat_weights) > 0:
            weights = vat_weights
    shares = _allocate_delta(delta, weights)
    amounts = [amount + share for amount, share in zip(base, shares, strict=True)]
    if all(amount >= 0 for amount in amounts):
        return amounts
    clamped = [max(amount, 0) for amount in amounts]
    gap = invoice_total - sum(clamped)
    largest = max(range(len(clamped)), key=lambda index: clamped[index])
    clamped[largest] = max(clamped[largest] + gap, 0)
    return clamped
