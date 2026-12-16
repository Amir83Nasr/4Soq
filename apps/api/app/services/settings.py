"""Settings service — admin display preferences get/update."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy.orm import Session

from app.models import SuggestedPriceFormula
from app.repositories import SettingsRepository, SuggestedPriceFormulaRepository
from app.schemas import SuggestedPriceFormulaIn
from app.schemas.settings import ProductTableColumn

LOW_STOCK_THRESHOLD_KEY = "low_stock_threshold"
DEFAULT_LOW_STOCK_THRESHOLD = 5

DEFAULT_PAGE_SIZE_KEY = "default_page_size"
DEFAULT_PAGE_SIZE = 100
ALLOWED_PAGE_SIZES = (0, 10, 100, 500)

SYNC_INTERVAL_KEY = "sync_interval_minutes"
DEFAULT_SYNC_INTERVAL_MINUTES = 1440
MIN_SYNC_INTERVAL_MINUTES = 1
MAX_SYNC_INTERVAL_MINUTES = 10080

COMPETITOR_SYNC_INTERVAL_KEY = "competitor_sync_interval_minutes"
DEFAULT_COMPETITOR_SYNC_INTERVAL_MINUTES = 1440
MIN_COMPETITOR_SYNC_INTERVAL_MINUTES = 15
MAX_COMPETITOR_SYNC_INTERVAL_MINUTES = 10080

# Dashboard price alert: exact-competitor products whose price differs from the
# fresh competitor price by at least this percentage (either direction).
COMPETITOR_PRICE_ALERT_PERCENT_KEY = "competitor_price_alert_percent"
DEFAULT_COMPETITOR_PRICE_ALERT_PERCENT = 10
MIN_COMPETITOR_PRICE_ALERT_PERCENT = 0
MAX_COMPETITOR_PRICE_ALERT_PERCENT = 1000

BACKUP_ENABLED_KEY = "backup_enabled"
# The owner opts in to the schedule; a manual backup is always available.
DEFAULT_BACKUP_ENABLED = False

BACKUP_INTERVAL_MINUTES_KEY = "backup_interval_minutes"
# One week, expressed in the machine unit; the panel shows it in whole days.
DEFAULT_BACKUP_INTERVAL_MINUTES = 10080
MIN_BACKUP_INTERVAL_MINUTES = 60
MAX_BACKUP_INTERVAL_MINUTES = 10080

PRODUCT_TABLE_COLUMNS_KEY = "product_table_columns"
# Canonical table order; also the default when nothing is stored yet.
# RTL order: unit is last so it appears immediately to the left of stock.
PRODUCT_TABLE_COLUMNS: tuple[ProductTableColumn, ...] = (
    "row",
    "name",
    "sku",
    "category",
    "brand",
    "price",
    "price_diff",
    "competitor_price",
    "suggested_price_change",
    "suggested_price",
    "stock",
    "unit",
)
DEFAULT_PRODUCT_TABLE_COLUMNS: tuple[ProductTableColumn, ...] = PRODUCT_TABLE_COLUMNS


class SettingsService:
    def __init__(self, session: Session) -> None:
        self._settings = SettingsRepository(session)
        self._formulas = SuggestedPriceFormulaRepository(session)

    def get_all(self) -> dict[str, object]:
        return {
            "low_stock_threshold": self.get_threshold(),
            "default_page_size": self.get_page_size(),
            "sync_interval_minutes": self.get_sync_interval(),
            "competitor_sync_interval_minutes": self.get_competitor_sync_interval(),
            "competitor_price_alert_percent": self.get_competitor_price_alert_percent(),
            "suggested_price_formulas": self.get_suggested_price_formulas(),
            "product_table_columns": self.get_product_table_columns(),
        }

    def get_suggested_price_formulas(self) -> list[dict[str, object]]:
        rows = self._formulas.list_ordered()
        return [{"top_group": row.top_group, "weight": float(row.weight)} for row in rows]

    def update_suggested_price_formulas(
        self, formulas: list[SuggestedPriceFormulaIn]
    ) -> list[dict[str, object]]:
        existing = self._formulas.get_map()
        submitted = {item.top_group: item.weight for item in formulas}
        for top_group, row in existing.items():
            if top_group not in submitted:
                self._formulas.delete(row)
        for top_group, weight in submitted.items():
            row = existing.get(top_group)
            decimal_weight = Decimal(str(weight))
            if row is None:
                new_row = SuggestedPriceFormula(top_group=top_group, weight=decimal_weight)
                self._formulas.add(new_row)
            else:
                self._formulas.update_weight(row, decimal_weight)
        return self.get_suggested_price_formulas()

    def get_threshold(self) -> int:
        row = self._settings.get(LOW_STOCK_THRESHOLD_KEY)
        if row is None:
            return DEFAULT_LOW_STOCK_THRESHOLD
        try:
            value = int(row.value)
        except ValueError:
            return DEFAULT_LOW_STOCK_THRESHOLD
        return max(value, 0)

    def update_threshold(self, threshold: int) -> int:
        self._settings.upsert(LOW_STOCK_THRESHOLD_KEY, str(threshold))
        return threshold

    def get_page_size(self) -> int:
        row = self._settings.get(DEFAULT_PAGE_SIZE_KEY)
        if row is None:
            return DEFAULT_PAGE_SIZE
        try:
            value = int(row.value)
        except ValueError:
            return DEFAULT_PAGE_SIZE
        return value if value in ALLOWED_PAGE_SIZES else DEFAULT_PAGE_SIZE

    def update_page_size(self, page_size: int) -> int:
        self._settings.upsert(DEFAULT_PAGE_SIZE_KEY, str(page_size))
        return page_size

    def get_sync_interval(self) -> int:
        row = self._settings.get(SYNC_INTERVAL_KEY)
        if row is None:
            return DEFAULT_SYNC_INTERVAL_MINUTES
        try:
            value = int(row.value)
        except ValueError:
            return DEFAULT_SYNC_INTERVAL_MINUTES
        return min(max(value, MIN_SYNC_INTERVAL_MINUTES), MAX_SYNC_INTERVAL_MINUTES)

    def update_sync_interval(self, minutes: int) -> int:
        self._settings.upsert(SYNC_INTERVAL_KEY, str(minutes))
        return minutes

    def get_competitor_sync_interval(self) -> int:
        row = self._settings.get(COMPETITOR_SYNC_INTERVAL_KEY)
        if row is None:
            return DEFAULT_COMPETITOR_SYNC_INTERVAL_MINUTES
        try:
            value = int(row.value)
        except ValueError:
            return DEFAULT_COMPETITOR_SYNC_INTERVAL_MINUTES
        return min(
            max(value, MIN_COMPETITOR_SYNC_INTERVAL_MINUTES),
            MAX_COMPETITOR_SYNC_INTERVAL_MINUTES,
        )

    def update_competitor_sync_interval(self, minutes: int) -> int:
        self._settings.upsert(COMPETITOR_SYNC_INTERVAL_KEY, str(minutes))
        return minutes

    def get_competitor_price_alert_percent(self) -> int:
        row = self._settings.get(COMPETITOR_PRICE_ALERT_PERCENT_KEY)
        if row is None:
            return DEFAULT_COMPETITOR_PRICE_ALERT_PERCENT
        try:
            value = int(row.value)
        except ValueError:
            return DEFAULT_COMPETITOR_PRICE_ALERT_PERCENT
        return min(
            max(value, MIN_COMPETITOR_PRICE_ALERT_PERCENT),
            MAX_COMPETITOR_PRICE_ALERT_PERCENT,
        )

    def update_competitor_price_alert_percent(self, percent: int) -> int:
        self._settings.upsert(COMPETITOR_PRICE_ALERT_PERCENT_KEY, str(percent))
        return percent

    def get_backup_enabled(self) -> bool:
        row = self._settings.get(BACKUP_ENABLED_KEY)
        if row is None:
            return DEFAULT_BACKUP_ENABLED
        return row.value.strip().lower() in {"true", "1"}

    def update_backup_enabled(self, enabled: bool) -> bool:
        self._settings.upsert(BACKUP_ENABLED_KEY, "true" if enabled else "false")
        return enabled

    def get_backup_interval_minutes(self) -> int:
        row = self._settings.get(BACKUP_INTERVAL_MINUTES_KEY)
        if row is None:
            return DEFAULT_BACKUP_INTERVAL_MINUTES
        try:
            value = int(row.value)
        except ValueError:
            return DEFAULT_BACKUP_INTERVAL_MINUTES
        return min(max(value, MIN_BACKUP_INTERVAL_MINUTES), MAX_BACKUP_INTERVAL_MINUTES)

    def update_backup_interval_minutes(self, minutes: int) -> int:
        self._settings.upsert(BACKUP_INTERVAL_MINUTES_KEY, str(minutes))
        return minutes

    def get_product_table_columns(self) -> list[ProductTableColumn]:
        row = self._settings.get(PRODUCT_TABLE_COLUMNS_KEY)
        if row is None:
            return list(DEFAULT_PRODUCT_TABLE_COLUMNS)
        stored = {part.strip() for part in row.value.split(",") if part.strip()}
        visible: list[ProductTableColumn] = [
            column for column in PRODUCT_TABLE_COLUMNS if column in stored
        ]
        # An empty or fully unknown value would hide the whole table.
        if not visible:
            return list(DEFAULT_PRODUCT_TABLE_COLUMNS)
        return visible

    def update_product_table_columns(
        self, columns: list[ProductTableColumn]
    ) -> list[ProductTableColumn]:
        requested = set(columns)
        visible: list[ProductTableColumn] = [
            column for column in PRODUCT_TABLE_COLUMNS if column in requested
        ]
        if not visible:
            visible = list(DEFAULT_PRODUCT_TABLE_COLUMNS)
        self._settings.upsert(PRODUCT_TABLE_COLUMNS_KEY, ",".join(visible))
        return visible
