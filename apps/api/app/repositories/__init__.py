"""Direct DB queries — no business rules here."""

from app.repositories.ai import AIConfigRepository
from app.repositories.analysis import (
    AnalysisHistoryRepository,
    AnalysisReportRepository,
    ProductAnalysisReportRepository,
)
from app.repositories.assistant import AssistantConversationRepository
from app.repositories.auth import AdminRepository, AdminSessionRepository
from app.repositories.backups import BackupRepository
from app.repositories.catalog import CategoryRepository, SaleTypeRepository
from app.repositories.competitor import CompetitorRepository
from app.repositories.competitor_sync import CompetitorSyncStateRepository
from app.repositories.parsina_history import (
    InvoiceHeaderInput,
    InvoiceLineInput,
    ParsinaHistoryRepository,
    ParsinaHistorySyncStateRepository,
    StockSnapshotInput,
    WarehouseDocHeaderInput,
    WarehouseDocLineInput,
)
from app.repositories.products import (
    SHOW_ALL_MAX,
    InventoryAlertRow,
    InventorySnapshotRow,
    ProductFilters,
    ProductRepository,
    ProductSort,
    PurchaseCatalogRow,
)
from app.repositories.settings import SettingsRepository, SuggestedPriceFormulaRepository
from app.repositories.sync import SyncStateRepository

__all__ = [
    "AIConfigRepository",
    "AnalysisHistoryRepository",
    "AnalysisReportRepository",
    "AssistantConversationRepository",
    "ProductAnalysisReportRepository",
    "AdminRepository",
    "AdminSessionRepository",
    "BackupRepository",
    "CategoryRepository",
    "CompetitorRepository",
    "CompetitorSyncStateRepository",
    "InvoiceHeaderInput",
    "InvoiceLineInput",
    "InventoryAlertRow",
    "InventorySnapshotRow",
    "ParsinaHistoryRepository",
    "ParsinaHistorySyncStateRepository",
    "ProductFilters",
    "PurchaseCatalogRow",
    "ProductRepository",
    "ProductSort",
    "SaleTypeRepository",
    "SHOW_ALL_MAX",
    "SettingsRepository",
    "StockSnapshotInput",
    "SuggestedPriceFormulaRepository",
    "SyncStateRepository",
    "WarehouseDocHeaderInput",
    "WarehouseDocLineInput",
]
