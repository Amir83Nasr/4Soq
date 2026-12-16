"""AI integration boundary schemas.

The API key is write-only: `AISettingsOut` only reports whether one is stored.
"""

from datetime import UTC, datetime
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

AI_ANALYSIS_PROMPT_MAX_LENGTH = 20_000


class AISettingsOut(BaseModel):
    base_url: str = Field(description="Effective OpenAI-compatible API base URL.")
    model_id: str = Field(description="Effective model id sent with every request.")
    product_system_prompt: str = Field(
        description="Effective system prompt for product analysis (stored or built-in default)."
    )
    dashboard_system_prompt: str = Field(
        description="Effective system prompt for dashboard analysis (stored or built-in default)."
    )
    report_system_prompt: str = Field(
        description="Effective system prompt for report analysis (stored or built-in default)."
    )
    api_key_set: bool = Field(description="True when an API key is stored.")
    configured: bool = Field(
        description="True when base URL, model id, and API key are all available."
    )


class AISettingsIn(BaseModel):
    """Partial update. Omitted fields keep their stored value."""

    model_config = ConfigDict(
        extra="ignore",
        json_schema_extra={
            "examples": [
                {
                    "base_url": "https://api.gapgpt.ir/v1",
                    "api_key": "sk-...",
                    "model_id": "gapgpt-deepseek-v4.1-flash",
                }
            ]
        },
    )

    base_url: str | None = Field(
        default=None,
        max_length=512,
        description="OpenAI-compatible base URL, e.g. https://api.gapgpt.ir/v1.",
    )
    api_key: str | None = Field(
        default=None,
        max_length=512,
        description="Write-only API key. Empty or omitted keeps the stored key.",
        json_schema_extra={"writeOnly": True},
    )
    model_id: str | None = Field(
        default=None,
        max_length=255,
        description="Model id, e.g. gapgpt-deepseek-v4.1-flash.",
    )
    product_system_prompt: str | None = Field(
        default=None,
        max_length=AI_ANALYSIS_PROMPT_MAX_LENGTH,
        description="Product-analysis system prompt; an empty string restores the default.",
    )
    dashboard_system_prompt: str | None = Field(
        default=None,
        max_length=AI_ANALYSIS_PROMPT_MAX_LENGTH,
        description="Dashboard-analysis system prompt; an empty string restores the default.",
    )
    report_system_prompt: str | None = Field(
        default=None,
        max_length=AI_ANALYSIS_PROMPT_MAX_LENGTH,
        description="Report-analysis system prompt; an empty string restores the default.",
    )

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip().rstrip("/")
        if not text:
            return ""
        parsed = urlsplit(text)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("آدرس پایه باید یک URL معتبر با http یا https باشد")
        return text

    @field_validator("api_key")
    @classmethod
    def strip_api_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip()

    @field_validator("model_id")
    @classmethod
    def strip_model_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip()

    @field_validator("product_system_prompt", "dashboard_system_prompt", "report_system_prompt")
    @classmethod
    def strip_analysis_prompt(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip()


class AITestIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    prompt: str = Field(
        min_length=1,
        max_length=4_000,
        description="User prompt used for the connection check.",
    )

    @field_validator("prompt")
    @classmethod
    def reject_blank_prompt(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("متن آزمایش نمی‌تواند خالی باشد")
        return text


class AITestOut(BaseModel):
    model: str = Field(description="Model reported by the provider.")
    reply: str = Field(description="Model reply text.")
    latency_ms: int = Field(description="Round-trip time in milliseconds.")


class ProductAnalysisReportOut(BaseModel):
    """The last complete AI report saved for one product."""

    product_id: int
    content: str
    model_id: str
    generated_at: datetime = Field(description="UTC timestamp of the saved report.")

    model_config = ConfigDict(from_attributes=True)


class AnalysisReportOut(BaseModel):
    """The last complete AI report saved for one analysis context."""

    content: str
    model_id: str
    generated_at: datetime = Field(description="UTC timestamp of the saved report.")

    model_config = ConfigDict(from_attributes=True)

    @field_validator("generated_at")
    @classmethod
    def ensure_utc(cls, value: datetime) -> datetime:
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


AnalysisHistoryScope = Literal["dashboard", "report:sale", "report:purchase"]


class AnalysisHistoryCreateIn(BaseModel):
    """Save one visible analysis output under an admin-chosen name."""

    model_config = ConfigDict(extra="forbid")

    scope: AnalysisHistoryScope = Field(
        description="Analysis section: dashboard, report:sale, or report:purchase."
    )
    name: str = Field(
        min_length=1,
        max_length=200,
        description="Admin-chosen title for this saved analysis.",
    )
    content: str = Field(
        min_length=1,
        max_length=200_000,
        description="The AI analysis text being saved.",
    )
    model_id: str = Field(min_length=1, max_length=255)
    generated_at: datetime | None = Field(
        default=None,
        description="UTC timestamp shown as the analysis creation time.",
    )

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("نام گزارش نمی‌تواند خالی باشد")
        return text

    @field_validator("model_id")
    @classmethod
    def strip_history_model(cls, value: str) -> str:
        return value.strip()

    @field_validator("content")
    @classmethod
    def reject_blank_history_content(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("متن تحلیل نمی‌تواند خالی باشد")
        return value


class AnalysisHistoryUpdateIn(BaseModel):
    """Rename one saved analysis history entry."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(
        min_length=1,
        max_length=200,
        description="New admin-chosen title for the saved analysis.",
    )

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("نام گزارش نمی‌تواند خالی باشد")
        return text


class AnalysisHistoryItemOut(BaseModel):
    """History list row without the full analysis text."""

    id: int
    scope: AnalysisHistoryScope
    name: str
    model_id: str
    generated_at: datetime = Field(description="UTC timestamp of the analysis.")
    created_at: datetime = Field(description="UTC timestamp the entry was saved.")

    model_config = ConfigDict(from_attributes=True)

    @field_validator("generated_at", "created_at")
    @classmethod
    def ensure_history_utc(cls, value: datetime) -> datetime:
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


class AnalysisHistoryOut(AnalysisHistoryItemOut):
    """One saved named analysis with its full text."""

    content: str
