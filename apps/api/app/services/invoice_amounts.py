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

from app.integrations.parsina import field

RIALS_PER_TOMAN = 10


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
) -> list[int]:
    """Integer-toman line amounts that sum to the invoice net total.

    The base line amount is the line's `NetPrice` (rial → toman). Any gap
    between the header `NetTotal` and the sum of line nets is distributed
    proportionally, which is how Parsina's invoice-level additions/discounts
    (including footer VAT) reach the individual lines.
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
    shares = _allocate_delta(delta, weights)
    amounts = [amount + share for amount, share in zip(base, shares, strict=True)]
    if all(amount >= 0 for amount in amounts):
        return amounts
    clamped = [max(amount, 0) for amount in amounts]
    gap = invoice_total - sum(clamped)
    largest = max(range(len(clamped)), key=lambda index: clamped[index])
    clamped[largest] = max(clamped[largest] + gap, 0)
    return clamped
