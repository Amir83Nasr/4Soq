"""Business logic lives here — never in route handlers."""

from app.services.ai import (
    AI_NOT_CONFIGURED_MESSAGE,
    AINotConfiguredError,
    AIProviderError,
    AIService,
    AIStream,
)
from app.services.analysis_prompts import (
    dashboard_analysis_prompt,
    product_analysis_prompt,
    report_analysis_prompt,
)
from app.services.analysis_reports import AnalysisHistoryService, AnalysisReportService
from app.services.assistant import AssistantService
from app.services.assistant_conversations import AssistantConversationService
from app.services.auth import LOGIN_ERROR, AuthService
from app.services.backups import (
    BackupRequestError,
    BackupService,
    BackupUnavailableError,
    InvalidArchiveError,
    UploadTooLargeError,
)
from app.services.cardex import CardexProductNotFoundError, ProductCardexService
from app.services.catalog import CategoryService, SaleTypeService
from app.services.dashboard import DashboardService
from app.services.dashboard_activity import DashboardActivityService
from app.services.dashboard_analysis import DashboardAnalysisService
from app.services.exports import (
    EXPORT_TOO_LARGE_MESSAGE,
    ExportService,
    ExportTooLargeError,
)
from app.services.product_analysis import (
    ProductAnalysisProductNotFoundError,
    ProductAnalysisReportService,
    ProductAnalysisService,
)
from app.services.products import (
    INVALID_CATEGORY_ERROR,
    InvalidCategoryError,
    ProductNotFoundError,
    ProductService,
)
from app.services.reports import ReportAnalysisService, ReportService
from app.services.settings import (
    ALLOWED_PAGE_SIZES,
    COMPETITOR_SYNC_INTERVAL_KEY,
    DEFAULT_COMPETITOR_SYNC_INTERVAL_MINUTES,
    DEFAULT_LOW_STOCK_THRESHOLD,
    DEFAULT_PAGE_SIZE,
    DEFAULT_PAGE_SIZE_KEY,
    LOW_STOCK_THRESHOLD_KEY,
    SYNC_INTERVAL_KEY,
    SettingsService,
)
from app.services.users import (
    CannotDeleteOwnerError,
    CannotDeleteSelfError,
    ForbiddenRoleError,
    LastAdminError,
    UsernameTakenError,
    UserNotFoundError,
    UserService,
)

__all__ = [
    "AI_NOT_CONFIGURED_MESSAGE",
    "AINotConfiguredError",
    "AIProviderError",
    "AIService",
    "AIStream",
    "AnalysisHistoryService",
    "AnalysisReportService",
    "AssistantConversationService",
    "AssistantService",
    "dashboard_analysis_prompt",
    "product_analysis_prompt",
    "report_analysis_prompt",
    "LOGIN_ERROR",
    "INVALID_CATEGORY_ERROR",
    "LOW_STOCK_THRESHOLD_KEY",
    "DEFAULT_LOW_STOCK_THRESHOLD",
    "ALLOWED_PAGE_SIZES",
    "COMPETITOR_SYNC_INTERVAL_KEY",
    "DEFAULT_COMPETITOR_SYNC_INTERVAL_MINUTES",
    "DEFAULT_PAGE_SIZE",
    "DEFAULT_PAGE_SIZE_KEY",
    "AuthService",
    "BackupRequestError",
    "CardexProductNotFoundError",
    "BackupService",
    "BackupUnavailableError",
    "InvalidArchiveError",
    "UploadTooLargeError",
    "CannotDeleteOwnerError",
    "CannotDeleteSelfError",
    "CategoryService",
    "SaleTypeService",
    "DashboardService",
    "DashboardActivityService",
    "DashboardAnalysisService",
    "EXPORT_TOO_LARGE_MESSAGE",
    "ExportService",
    "ExportTooLargeError",
    "ForbiddenRoleError",
    "InvalidCategoryError",
    "LastAdminError",
    "ProductAnalysisProductNotFoundError",
    "ProductAnalysisReportService",
    "ProductAnalysisService",
    "ProductService",
    "ProductNotFoundError",
    "ProductCardexService",
    "ReportAnalysisService",
    "ReportService",
    "SettingsService",
    "SYNC_INTERVAL_KEY",
    "UsernameTakenError",
    "UserNotFoundError",
    "UserService",
]
