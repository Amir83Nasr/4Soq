"""AI service — management-managed config plus the shared completion entry point.

Every AI feature should call ``AIService.complete`` (or ``stream``) rather than
building a provider request itself: credentials, error mapping, and timeout
stay in one place. One configured model serves every feature; each analysis
uses its own built-in system prompt, extended by the owner/admin additional
instructions stored in the settings.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.core.ai_endpoint import validate_ai_base_url
from app.integrations.openai_compatible import (
    AIAuthError,
    AICompletion,
    AIError,
    AIMessage,
    AINetworkError,
    AIResponseError,
    OpenAICompatibleClient,
)
from app.models.ai import AIConfig
from app.repositories import AIConfigRepository
from app.services.analysis_prompts import (
    ASSISTANT_SYSTEM_PROMPT,
    DASHBOARD_SYSTEM_PROMPT,
    LEGACY_ASSISTANT_SYSTEM_PROMPTS,
    LEGACY_DASHBOARD_SYSTEM_PROMPTS,
    LEGACY_PURCHASE_REPORT_SYSTEM_PROMPTS,
    LEGACY_REPORT_SYSTEM_PROMPTS,
    PRODUCT_SYSTEM_PROMPT,
    PURCHASE_REPORT_SYSTEM_PROMPT,
    REPORT_SYSTEM_PROMPT,
)

log = logging.getLogger("charsooq.ai")

DEFAULT_AI_BASE_URL = "https://api.gapgpt.ir/v1"
DEFAULT_AI_MODEL_ID = "gapgpt-deepseek-v4.1-flash"
# Per-operation HTTP timeout for the upstream provider. Reasoning models and
# large analytical contexts can pause before emitting the first chunk; keep it
# below the 300s stream ceiling while avoiding premature read timeouts.
AI_TIMEOUT_SECONDS = 120.0
# Some OpenAI-compatible gateways occasionally open a 200 SSE response and
# finish it without a single content delta. Retrying a stream that produced
# no text is safe (nothing was shown yet) and turns a visible failure into a
# normal answer.
AI_STREAM_EMPTY_RETRIES = 2
AI_STREAM_RETRY_DELAY_SECONDS = 0.5

AI_NOT_CONFIGURED_MESSAGE = (
    "اتصال هوش مصنوعی تنظیم نشده است؛ آدرس پایه، کلید API و شناسه مدل را در تنظیمات وارد کنید."
)


class AINotConfiguredError(Exception):
    """Base URL, model id, or API key is missing."""


class AIProviderError(Exception):
    """The configured provider could not answer; message is user-facing Persian."""


@dataclass(frozen=True)
class AIStream:
    """Configured model name plus the provider's visible answer chunks."""

    model: str
    chunks: Iterator[str]
    # Set by the SSE bridge when the client disconnects so retries stop early.
    cancel: threading.Event = field(default_factory=threading.Event, compare=False, repr=False)


@dataclass(frozen=True)
class EffectiveAIConfig:
    base_url: str
    api_key: str
    model_id: str
    product_system_prompt: str
    dashboard_system_prompt: str
    report_system_prompt: str
    purchase_report_system_prompt: str
    assistant_system_prompt: str

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.api_key and self.model_id)


def _is_empty_stream_error(exc: AIError) -> bool:
    return isinstance(exc, AIResponseError) and (
        "empty stream" in str(exc) or "empty completion" in str(exc)
    )


def _provider_message(exc: AIError) -> str:
    if isinstance(exc, AIAuthError):
        return "کلید API هوش مصنوعی پذیرفته نشد؛ کلید را در تنظیمات بررسی کنید."
    if isinstance(exc, AINetworkError):
        return "ارتباط با سرویس هوش مصنوعی برقرار نشد؛ آدرس پایه و اتصال شبکه را بررسی کنید."
    if isinstance(exc, AIResponseError):
        if exc.status_code in (400, 404, 422):
            return "مدل یا مسیر سرویس هوش مصنوعی پیدا نشد؛ آدرس پایه و شناسه مدل را بررسی کنید."
        if exc.status_code == 429:
            return "سرویس هوش مصنوعی محدودیت تعداد درخواست اعمال کرد؛ کمی بعد دوباره تلاش کنید."
    return "سرویس هوش مصنوعی پاسخ معتبری نداد؛ دوباره تلاش کنید."


def _prompt_text(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def _custom_instructions(stored: str, *built_in: str) -> str:
    """Return stored additional instructions, ignoring copies of built-in prompts.

    Older installations may have saved a full built-in prompt (current or
    legacy) from the settings form; sending that as additional instructions
    would duplicate the base prompt, so it is treated as unset.
    """
    candidate = _prompt_text(stored)
    if not candidate or any(candidate == _prompt_text(item) for item in built_in):
        return ""
    return candidate


class AIService:
    def __init__(self, session: Session) -> None:
        self._config = AIConfigRepository(session)

    def _effective(self, row: AIConfig | None) -> EffectiveAIConfig:
        return EffectiveAIConfig(
            base_url=(row.base_url if row is not None else "").strip() or DEFAULT_AI_BASE_URL,
            api_key=(row.api_key if row is not None else None) or "",
            model_id=(row.model_id if row is not None else "").strip() or DEFAULT_AI_MODEL_ID,
            product_system_prompt=_custom_instructions(
                row.product_system_prompt if row is not None else "",
                PRODUCT_SYSTEM_PROMPT,
            ),
            dashboard_system_prompt=_custom_instructions(
                row.dashboard_system_prompt if row is not None else "",
                DASHBOARD_SYSTEM_PROMPT,
                *LEGACY_DASHBOARD_SYSTEM_PROMPTS,
            ),
            report_system_prompt=_custom_instructions(
                row.report_system_prompt if row is not None else "",
                REPORT_SYSTEM_PROMPT,
                *LEGACY_REPORT_SYSTEM_PROMPTS,
            ),
            purchase_report_system_prompt=_custom_instructions(
                row.purchase_report_system_prompt if row is not None else "",
                PURCHASE_REPORT_SYSTEM_PROMPT,
                *LEGACY_PURCHASE_REPORT_SYSTEM_PROMPTS,
            ),
            assistant_system_prompt=_custom_instructions(
                row.assistant_system_prompt if row is not None else "",
                ASSISTANT_SYSTEM_PROMPT,
                *LEGACY_ASSISTANT_SYSTEM_PROMPTS,
            ),
        )

    def get_view(self) -> dict[str, object]:
        row = self._config.get()
        effective = self._effective(row)
        return {
            "base_url": effective.base_url,
            "model_id": effective.model_id,
            "product_system_prompt": effective.product_system_prompt,
            "dashboard_system_prompt": effective.dashboard_system_prompt,
            "report_system_prompt": effective.report_system_prompt,
            "purchase_report_system_prompt": effective.purchase_report_system_prompt,
            "assistant_system_prompt": effective.assistant_system_prompt,
            "api_key_set": bool(effective.api_key),
            "configured": effective.configured,
        }

    def update(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model_id: str | None = None,
        product_system_prompt: str | None = None,
        dashboard_system_prompt: str | None = None,
        report_system_prompt: str | None = None,
        purchase_report_system_prompt: str | None = None,
        assistant_system_prompt: str | None = None,
    ) -> dict[str, object]:
        row = self._config.ensure()
        base_url_changed = False
        if base_url is not None:
            normalized = base_url.strip().rstrip("/")
            current_effective = (row.base_url or "").strip() or DEFAULT_AI_BASE_URL
            next_effective = normalized or DEFAULT_AI_BASE_URL
            base_url_changed = next_effective != current_effective
            row.base_url = normalized
        if model_id is not None:
            row.model_id = model_id
        if product_system_prompt is not None:
            row.product_system_prompt = product_system_prompt.strip()
        if dashboard_system_prompt is not None:
            row.dashboard_system_prompt = dashboard_system_prompt.strip()
        if report_system_prompt is not None:
            row.report_system_prompt = report_system_prompt.strip()
        if purchase_report_system_prompt is not None:
            row.purchase_report_system_prompt = purchase_report_system_prompt.strip()
        if assistant_system_prompt is not None:
            row.assistant_system_prompt = assistant_system_prompt.strip()
        if api_key is not None and api_key != "":
            row.api_key = api_key
        elif base_url_changed:
            # The stored key is bound to its endpoint: never send it to a new origin.
            row.api_key = None
        return self.get_view()

    def _client(self, effective: EffectiveAIConfig) -> OpenAICompatibleClient:
        return OpenAICompatibleClient(
            base_url=effective.base_url,
            api_key=effective.api_key,
            model_id=effective.model_id,
            timeout_seconds=AI_TIMEOUT_SECONDS,
        )

    def _effective_or_raise(self) -> EffectiveAIConfig:
        effective = self._effective(self._config.get())
        if not effective.configured:
            raise AINotConfiguredError(AI_NOT_CONFIGURED_MESSAGE)
        try:
            validate_ai_base_url(effective.base_url)
        except ValueError as exc:
            raise AINotConfiguredError(str(exc)) from None
        return effective

    def complete(self, messages: Sequence[AIMessage], *, system_prompt: str = "") -> AICompletion:
        """Send one buffered completion with the configured model and a system prompt."""
        effective = self._effective_or_raise()
        try:
            return self._client(effective).complete(messages, system_prompt=system_prompt)
        except AIError as exc:
            log.warning("AI completion failed: %s", exc)
            raise AIProviderError(_provider_message(exc)) from exc

    def stream(self, messages: Sequence[AIMessage], *, system_prompt: str = "") -> AIStream:
        """Start a streaming completion with the configured model and a system prompt.

        Configuration is resolved eagerly so the route can return a proper
        error before opening the event stream; provider failures happen while
        the returned iterator is consumed and are mapped to Persian messages.
        """
        effective = self._effective_or_raise()
        client = self._client(effective)
        cancel = threading.Event()

        def chunks() -> Iterator[str]:
            # The loop only exits early on a provider error; the initial value
            # keeps the final mapping typed without an unreachable assert.
            last_error: AIError = AIResponseError("AI provider returned an empty stream")
            for attempt in range(AI_STREAM_EMPTY_RETRIES + 1):
                if cancel.is_set():
                    return
                emitted = False
                try:
                    for chunk in client.stream(messages, system_prompt=system_prompt):
                        if cancel.is_set():
                            return
                        emitted = True
                        yield chunk
                    return
                except AIError as exc:
                    last_error = exc
                    retryable = emitted is False and _is_empty_stream_error(exc)
                    if not retryable or attempt == AI_STREAM_EMPTY_RETRIES or cancel.is_set():
                        break
                    log.info(
                        "AI stream returned no content; retrying (%s/%s)",
                        attempt + 1,
                        AI_STREAM_EMPTY_RETRIES,
                    )
                    if cancel.wait(AI_STREAM_RETRY_DELAY_SECONDS):
                        return
            if cancel.is_set():
                return
            log.warning("AI streaming failed: %s", last_error)
            raise AIProviderError(_provider_message(last_error)) from last_error

        return AIStream(model=effective.model_id, chunks=chunks(), cancel=cancel)

    def test_connection(self, prompt: str) -> dict[str, object]:
        started = time.perf_counter()
        completion = self.complete([{"role": "user", "content": prompt}])
        return {
            "model": completion.model,
            "reply": completion.text,
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }
