"""Latest AI analysis reports — one replaceable row per product or context."""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import utcnow


class ProductAnalysisReport(Base):
    """The last complete AI report for a product.

    A new analysis replaces the row; the owner deletes it explicitly. The FK
    cascade keeps reports from outliving a product.
    """

    __tablename__ = "product_analysis_reports"

    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"),
        primary_key=True,
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    model_id: Mapped[str] = mapped_column(String(255), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class AnalysisReport(Base):
    """The last complete AI report for one dashboard or filtered-report context.

    `scope` names the feature ("dashboard" or "report:<kind>") and
    `context_key` a digest of the normalized filters for that scope. A new
    generation replaces the row; partial or failed streams are never saved.
    """

    __tablename__ = "analysis_reports"

    scope: Mapped[str] = mapped_column(String(64), primary_key=True)
    context_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    model_id: Mapped[str] = mapped_column(String(255), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
