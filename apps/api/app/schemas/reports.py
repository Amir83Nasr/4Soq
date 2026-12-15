"""Report boundary schemas — sales/purchase invoice reports."""

from datetime import date as date_type
from typing import Literal

from pydantic import BaseModel, Field

from app.core.top_groups import TopGroup
from app.schemas.parsina import CardexPeriod

ReportKind = Literal["sale", "purchase"]
ReportView = Literal["invoice", "product"]


class ReportLineOut(BaseModel):
    """One product line inside an invoice."""

    good_id: int | None = Field(default=None, description="Parsina goodId.")
    sku: str | None = Field(default=None, description="Parsina good code.")
    name: str = Field(description="Product name as recorded on the invoice.")
    quantity: float = Field(ge=0, description="Line quantity.")
    amount: int = Field(ge=0, description="Net line amount in Toman.")


class ReportInvoiceOut(BaseModel):
    """One invoice header with its product lines."""

    id: int
    number: int | None = Field(default=None, description="Parsina invoice number.")
    date: date_type | None = Field(default=None, description="Invoice date, ISO.")
    counterparty: str | None = Field(default=None, description="Buyer (sale) or seller (purchase).")
    sale_type_id: int | None = Field(default=None, description="Parsina sale type id.")
    sale_type_title: str | None = Field(default=None, description="Sale type title.")
    quantity: float = Field(ge=0, description="Sum of the line quantities.")
    amount: int = Field(ge=0, description="Invoice net total in Toman.")
    lines: list[ReportLineOut] = Field(
        default_factory=list,
        description="Invoice lines; empty when the detail request was unavailable.",
    )


class ReportProductOut(BaseModel):
    """One product aggregated across the invoices in the window."""

    good_id: int | None = Field(default=None, description="Parsina goodId.")
    sku: str | None = Field(default=None, description="Parsina good code.")
    name: str
    quantity: float = Field(ge=0, description="Total quantity sold/purchased.")
    amount: int = Field(ge=0, description="Total net amount in Toman.")
    invoice_count: int = Field(ge=0, description="Invoices containing this product.")
    share_percent: float = Field(ge=0, description="Share of the report amount, one decimal.")


class ReportSaleTypeOut(BaseModel):
    """A selectable sale type for the sales report filter."""

    id: int
    title: str


class ReportBreakdownOut(BaseModel):
    """One category × sale/purchase model cell of the report amount split."""

    category: str = Field(description="Catalog category (دسته‌بندی) or «سایر».")
    model: str = Field(
        description="Sale type (sales) or purchase terms (purchases); «نامشخص» when missing."
    )
    amount: int = Field(ge=0, description="Net line amount in Toman.")


class ReportTotalsOut(BaseModel):
    amount: int = Field(ge=0, description="Invoice net totals in Toman.")
    quantity: float = Field(ge=0, description="Sum of the scanned line quantities.")
    invoice_count: int = Field(ge=0)
    product_count: int = Field(ge=0, description="Distinct products in the scanned lines.")


class ReportOut(BaseModel):
    """One report page payload for the selected window and filters."""

    kind: ReportKind
    view: ReportView
    period: str
    from_date: date_type
    to_date: date_type
    periods: list[CardexPeriod]
    configured: bool = Field(
        description="False when no Parsina connection or simulation data is available."
    )
    partial: bool = Field(
        default=False,
        description="True when the invoice-detail scan hit its cap; totals stay header-based.",
    )
    sale_types: list[ReportSaleTypeOut] = Field(
        default_factory=list,
        description="Sale types available for filtering (sales only).",
    )
    totals: ReportTotalsOut
    invoices: list[ReportInvoiceOut] = Field(
        default_factory=list,
        description="Filled when `view=invoice`.",
    )
    products: list[ReportProductOut] = Field(
        default_factory=list,
        description="Filled when `view=product`.",
    )
    breakdown: list[ReportBreakdownOut] = Field(
        default_factory=list,
        description="Scanned line amounts split by catalog category and sale/purchase model.",
    )


class ReportAnalysisIn(BaseModel):
    """Filters for a server-built AI analysis of one report page."""

    period: str = Field(
        default="30_days",
        pattern="^(today|3_days|7_days|30_days|custom)$",
    )
    from_date: date_type | None = Field(default=None, description="Required when `period=custom`.")
    to_date: date_type | None = Field(default=None, description="Required when `period=custom`.")
    sale_type_id: int | None = Field(default=None, ge=1)
    top_group: TopGroup | None = None
    q: str = Field(default="", max_length=200)
    view: ReportView = "invoice"
