"""Dashboard boundary schemas — machine-readable in/out only."""

from datetime import date

from pydantic import BaseModel, Field

from app.schemas.parsina import CardexPeriod


class DashboardGroupOut(BaseModel):
    name: str = Field(description="Raw Parsina `main_group_name`.")
    count: int = Field(ge=0, description="Product count in the group.")
    stock_value: int = Field(ge=0, description="Sum of price × stock, in Toman.")


class DashboardOverviewOut(BaseModel):
    total: int = Field(ge=0, description="All active catalog rows.")
    in_stock: int = Field(ge=0, description="Rows above the low-stock threshold.")
    low: int = Field(ge=0, description="Rows in stock but at or below the threshold.")
    out: int = Field(ge=0, description="Rows with zero stock.")
    stock_value: int = Field(ge=0, description="Sum of price × stock, in Toman.")
    competitor_coverage: int = Field(
        ge=0, description="Active products with at least one fresh competitor price."
    )
    price_alerts: int = Field(
        ge=0,
        description=(
            "Exact-competitor products whose fresh competitor price differs by at "
            "least `price_alert_percent`."
        ),
    )
    price_alert_percent: int = Field(ge=0, description="Configured price-alert cutoff, in percent.")
    appliance_total: int = Field(
        ge=0,
        description=(
            "Active products that compare directly with a competitor "
            "(non-فرش/مبلمان); the coverage denominator."
        ),
    )
    groups: list[DashboardGroupOut] = Field(
        default_factory=list, description="Top groups by stock value."
    )


class CompetitorGapOut(BaseModel):
    product_id: int
    name: str
    our_price: int = Field(ge=0, description="Our unit price in Toman.")
    competitor_price: int = Field(ge=0, description="Cheapest fresh competitor price in Toman.")
    competitor_store: str
    diff_percent: float = Field(
        description="(our_price − competitor_price) / competitor_price × 100, one decimal."
    )


class DashboardSummaryOut(BaseModel):
    """Single-call dashboard payload — overview + gaps + catalog breakdown.

    Replaces three sequential client fetches with one round-trip; the
    individual endpoints stay for backwards compatibility.
    """

    overview: DashboardOverviewOut
    gaps: list[CompetitorGapOut] = Field(default_factory=list)
    catalog: list["CatalogSectionOut"] = Field(default_factory=list)


class CatalogBrandOut(BaseModel):
    """One raw Parsina group inside a section — `group_name` is the full
    `main_group_name`, `brand` is the display remainder after the section
    prefix (same rule as the products table)."""

    group_name: str
    brand: str
    count: int = Field(ge=0)
    stock_value: int = Field(ge=0, description="Sum of price × stock, in Toman.")


class ActivityPointOut(BaseModel):
    date: date
    sale: int = Field(ge=0, description="Sale amount that day, in Toman.")
    purchase: int = Field(ge=0, description="Purchase amount that day, in Toman.")


class ActivityCategoryOut(BaseModel):
    top_group: str = Field(description="Catalog section name.")
    amount: int = Field(ge=0, description="Sale amount in the section, in Toman.")
    percent: float = Field(description="Share of total sales, one decimal.")


class DashboardActivityOut(BaseModel):
    """Sale/purchase totals and daily trend for the dashboard period."""

    period: str
    from_date: date
    to_date: date
    periods: list[CardexPeriod]
    configured: bool = Field(
        description="False when no Parsina connection or simulation data is available."
    )
    sale_total: int = Field(ge=0, description="Non-cancelled sales in the window, Toman.")
    purchase_total: int = Field(ge=0, description="Non-cancelled purchases in the window, Toman.")
    series: list[ActivityPointOut]
    categories: list[ActivityCategoryOut]
    categories_partial: bool = Field(
        default=False,
        description="True when the invoice-detail scan hit its cap.",
    )


class DashboardAnalysisIn(BaseModel):
    """Window for a server-built AI analysis of the dashboard."""

    period: str = Field(
        default="7_days",
        pattern="^(today|3_days|7_days|30_days|custom)$",
    )
    from_date: date | None = Field(default=None, description="Required when `period=custom`.")
    to_date: date | None = Field(default=None, description="Required when `period=custom`.")


class CatalogSectionOut(BaseModel):
    """Per-section (بخش) aggregate — فرش / مبلمان / لوازم خانگی / کالای دیجیتال / سایر."""

    top_group: str = Field(description="Section name.")
    items: int = Field(ge=0, description="Active products in the section.")
    group_count: int = Field(ge=0, description="Raw groups in the section.")
    brand_count: int = Field(ge=0, description="Distinct display brands in the section.")
    stock_value: int = Field(ge=0, description="Sum of price × stock, in Toman.")
    brands: list[CatalogBrandOut] = Field(default_factory=list)
