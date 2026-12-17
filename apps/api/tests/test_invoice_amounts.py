"""Invoice line allocation — VAT-aware splitting of footer adjustments."""

from __future__ import annotations

from decimal import Decimal

from app.services.invoice_amounts import (
    allocate_invoice_line_amounts,
    vat_lookup_keys,
    vat_rates_for_lines,
)


def test_footer_vat_weights_by_line_vat_rate() -> None:
    # 100,000 each; 10% VAT applies only to the second line.
    amounts = allocate_invoice_line_amounts(
        [Decimal("100000"), Decimal("100000")],
        net_total_rial=Decimal("210000"),
        vat_rates=[Decimal("0"), Decimal("10")],
    )
    assert amounts == [10_000, 11_000]


def test_footer_vat_falls_back_to_proportional_without_rates() -> None:
    amounts = allocate_invoice_line_amounts(
        [Decimal("120000"), Decimal("80000")],
        net_total_rial=Decimal("220000"),
        vat_rates=[Decimal("0"), Decimal("0")],
    )
    assert amounts == [13_200, 8_800]


def test_footer_discount_stays_proportional_to_line_nets() -> None:
    amounts = allocate_invoice_line_amounts(
        [Decimal("120000"), Decimal("80000")],
        net_total_rial=Decimal("190000"),
        vat_rates=[Decimal("0"), Decimal("10")],
    )
    assert amounts == [11_400, 7_600]


def test_vat_rates_resolve_from_catalog_when_lines_have_no_percent() -> None:
    lines = [
        {"goodid": 42, "goodcode": "X-1"},
        {"goodid": 99, "goodcode": "Y-1"},
        {"goodid": 7, "goodcode": "Z-1"},
    ]
    external_ids, skus = vat_lookup_keys(lines)
    assert external_ids == {42, 99, 7}
    assert skus == {"X-1", "Y-1", "Z-1"}
    rates = vat_rates_for_lines(
        lines,
        lookup=({42: Decimal("0"), 99: Decimal("10")}, {"Z-1": Decimal("5")}),
    )
    assert rates == [Decimal("0"), Decimal("10"), Decimal("5")]


def test_vat_rates_come_from_product_over_line_percent() -> None:
    lines = [
        {"goodid": 42, "AdditionPercent": 0},
        {"goodid": 99, "AdditionPercent": 10},
        {"goodid": 7, "AdditionPercent": 10},
    ]
    # Catalog wins even when 0 or when the line carries a different percent;
    # the line value is only used for products missing from the catalog.
    rates = vat_rates_for_lines(
        lines,
        lookup=({42: Decimal("10"), 99: Decimal("0")}, {}),
    )
    assert rates == [Decimal("10"), Decimal("0"), Decimal("10")]
