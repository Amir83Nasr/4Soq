"""AI integration boundary schemas.

The API key is write-only: `AISettingsOut` only reports whether one is stored.
"""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.ai_endpoint import validate_ai_base_url

AI_ANALYSIS_PROMPT_MAX_LENGTH = 20_000


class AISettingsOut(BaseModel):
    base_url: str = Field(description="Effective OpenAI-compatible API base URL.")
    model_id: str = Field(description="Effective model id sent with every request.")
    product_system_prompt: str = Field(
        description=(
            "Additional instructions for product analysis appended to the built-in prompt "
            "(empty when unset)."
        )
    )
    dashboard_system_prompt: str = Field(
        description=(
            "Additional instructions for dashboard analysis appended to the built-in prompt "
            "(empty when unset)."
        )
    )
    report_system_prompt: str = Field(
        description=(
            "Additional instructions for sales-report analysis appended to the built-in "
            "prompt (empty when unset)."
        )
    )
    purchase_report_system_prompt: str = Field(
        description=(
            "Additional instructions for purchase-report analysis appended to the built-in "
            "prompt (empty when unset)."
        )
    )
    assistant_system_prompt: str = Field(
        description=(
            "Additional instructions for the assistant chat appended to the built-in prompt "
            "(empty when unset)."
        )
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
        description=(
            "Write-only API key. Empty or omitted keeps the stored key unless "
            "the base URL changes, in which case the stored key is cleared."
        ),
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
        description=(
            "Additional instructions for product analysis appended to the built-in prompt; "
            "an empty string clears them."
        ),
    )
    dashboard_system_prompt: str | None = Field(
        default=None,
        max_length=AI_ANALYSIS_PROMPT_MAX_LENGTH,
        description=(
            "Additional instructions for dashboard analysis appended to the built-in prompt; "
            "an empty string clears them."
        ),
    )
    report_system_prompt: str | None = Field(
        default=None,
        max_length=AI_ANALYSIS_PROMPT_MAX_LENGTH,
        description=(
            "Additional instructions for sales-report analysis appended to the built-in "
            "prompt; an empty string clears them."
        ),
    )
    purchase_report_system_prompt: str | None = Field(
        default=None,
        max_length=AI_ANALYSIS_PROMPT_MAX_LENGTH,
        description=(
            "Additional instructions for purchase-report analysis appended to the built-in "
            "prompt; an empty string clears them."
        ),
    )
    assistant_system_prompt: str | None = Field(
        default=None,
        max_length=AI_ANALYSIS_PROMPT_MAX_LENGTH,
        description=(
            "Additional instructions for the assistant chat appended to the built-in prompt; "
            "an empty string clears them."
        ),
    )

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_ai_base_url(value)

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

    @field_validator(
        "product_system_prompt",
        "dashboard_system_prompt",
        "report_system_prompt",
        "purchase_report_system_prompt",
        "assistant_system_prompt",
    )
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


ASSISTANT_CHAT_MAX_MESSAGES = 40
ASSISTANT_CHAT_MAX_MESSAGE_CHARS = 8_000
ASSISTANT_CHAT_MAX_TOTAL_CHARS = 32_000
ASSISTANT_CONVERSATION_TITLE_MAX_LENGTH = 200
ASSISTANT_SAVED_MAX_MESSAGES = 200
ASSISTANT_SAVED_MESSAGE_MAX_CHARS = 50_000
AssistantChatRole = Literal["user", "assistant"]
AssistantSavedMessageStatus = Literal["done", "stopped"]


class AssistantChatMessageIn(BaseModel):
    """One message of the panel assistant conversation."""

    model_config = ConfigDict(extra="forbid")

    role: AssistantChatRole = Field(description="`user` or `assistant`.")
    content: str = Field(
        min_length=1,
        max_length=ASSISTANT_CHAT_MAX_MESSAGE_CHARS,
        description="Message text.",
    )

    @field_validator("content")
    @classmethod
    def reject_blank_chat_content(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("متن پیام نمی‌تواند خالی باشد")
        return text


class AssistantChatIn(BaseModel):
    """Conversation history for one assistant reply."""

    model_config = ConfigDict(extra="forbid")

    messages: list[AssistantChatMessageIn] = Field(
        min_length=1,
        max_length=ASSISTANT_CHAT_MAX_MESSAGES,
        description="Conversation messages, oldest first; the last message must be from the user.",
    )
    conversation_id: int | None = Field(
        default=None,
        ge=1,
        description=(
            "Optional saved conversation owned by the caller. When provided, "
            "the new user turn and completed assistant reply are appended to it."
        ),
    )

    @field_validator("messages")
    @classmethod
    def validate_chat_messages(
        cls, messages: list[AssistantChatMessageIn]
    ) -> list[AssistantChatMessageIn]:
        if messages[-1].role != "user":
            raise ValueError("آخرین پیام گفتگو باید از سوی کاربر باشد")
        total = sum(len(message.content) for message in messages)
        if total > ASSISTANT_CHAT_MAX_TOTAL_CHARS:
            raise ValueError("مجموع متن گفتگو بیش از حد مجاز است")
        return messages


class AssistantSavedMessageIn(BaseModel):
    """One completed or stopped message persisted into a saved conversation."""

    model_config = ConfigDict(extra="forbid")

    role: AssistantChatRole = Field(description="`user` or `assistant`.")
    content: str = Field(
        min_length=1,
        max_length=ASSISTANT_SAVED_MESSAGE_MAX_CHARS,
        description="Message text.",
    )
    status: AssistantSavedMessageStatus = Field(
        default="done",
        description="`done` or `stopped`.",
    )
    model_id: str | None = Field(
        default=None,
        max_length=255,
        description="Model id recorded for assistant messages, if known.",
    )

    @field_validator("content")
    @classmethod
    def reject_blank_saved_content(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("متن پیام نمی‌تواند خالی باشد")
        return text

    @field_validator("model_id")
    @classmethod
    def strip_saved_model_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class AssistantConversationCreateIn(BaseModel):
    """Manually save the active assistant conversation under an optional title."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(
        default=None,
        max_length=ASSISTANT_CONVERSATION_TITLE_MAX_LENGTH,
        description="Optional user-chosen title; derived from the first user message when omitted.",
    )
    messages: list[AssistantSavedMessageIn] = Field(
        min_length=1,
        max_length=ASSISTANT_SAVED_MAX_MESSAGES,
        description="Ordered messages to persist (oldest first).",
    )

    @field_validator("title")
    @classmethod
    def validate_optional_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        if not text:
            raise ValueError("عنوان گفتگو نمی‌تواند خالی باشد")
        return text


class AssistantConversationUpdateIn(BaseModel):
    """Rename one saved assistant conversation."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(
        min_length=1,
        max_length=ASSISTANT_CONVERSATION_TITLE_MAX_LENGTH,
        description="New title for the saved conversation.",
    )

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("عنوان گفتگو نمی‌تواند خالی باشد")
        return text


class AssistantMessageOut(BaseModel):
    """One saved assistant conversation message."""

    id: int
    role: AssistantChatRole
    content: str
    status: AssistantSavedMessageStatus
    model_id: str | None
    created_at: datetime = Field(description="UTC timestamp the message was saved.")

    model_config = ConfigDict(from_attributes=True)

    @field_validator("created_at")
    @classmethod
    def ensure_message_utc(cls, value: datetime) -> datetime:
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


class AssistantConversationItemOut(BaseModel):
    """Saved conversation metadata without message bodies."""

    id: int
    title: str
    model_id: str | None
    message_count: int
    created_at: datetime = Field(description="UTC timestamp the conversation was saved.")
    updated_at: datetime = Field(description="UTC timestamp of the latest update.")

    model_config = ConfigDict(from_attributes=True)

    @field_validator("created_at", "updated_at")
    @classmethod
    def ensure_conversation_utc(cls, value: datetime) -> datetime:
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


class AssistantConversationOut(AssistantConversationItemOut):
    """One saved assistant conversation with its full ordered messages."""

    messages: list[AssistantMessageOut]
