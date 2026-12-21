"""AI handlers — owner-managed settings, connection test, and product analysis.

Only the `owner` enters the OpenAI-compatible endpoint, model, and API key
from the panel; one model serves every AI feature, and each analysis supplies
its own server-built system prompt. The
key is write-only: it is accepted by PUT and never returned; only `api_key_set`
leaves the API. Changing the base URL without a new key clears the stored key.
Management accounts generate and delete product analysis; every signed-in
account can read the saved report.

Product, dashboard, and report analyses are assembled server-side from bounded
data; the client names the product id or the page filters, never a prompt. The
last complete report for each context is saved and readable by any signed-in
account.
"""

import json
import logging
import queue
import threading
import time
from collections.abc import Callable, Generator
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.dependencies import (
    get_db,
    get_db_readonly,
    require_admin,
    require_owner,
    require_user,
)
from app.api.openapi import (
    BAD_GATEWAY,
    FORBIDDEN,
    NOT_FOUND,
    SERVICE_UNAVAILABLE,
    UNAUTHORIZED,
    VALIDATION_ERROR,
)
from app.core.database import get_engine
from app.core.top_groups import TopGroup
from app.models import Admin
from app.schemas import (
    AISettingsIn,
    AISettingsOut,
    AITestIn,
    AITestOut,
    AnalysisHistoryCreateIn,
    AnalysisHistoryItemOut,
    AnalysisHistoryOut,
    AnalysisHistoryScope,
    AnalysisHistoryUpdateIn,
    AnalysisReportOut,
    AssistantChatIn,
    AssistantConversationCreateIn,
    AssistantConversationItemOut,
    AssistantConversationOut,
    AssistantConversationUpdateIn,
    DashboardAnalysisIn,
    ProductAnalysisReportOut,
    ReportAnalysisIn,
    ReportKind,
)
from app.services import (
    AI_NOT_CONFIGURED_MESSAGE,
    AINotConfiguredError,
    AIProviderError,
    AIService,
    AIStream,
    AnalysisHistoryService,
    AnalysisReportService,
    AssistantConversationService,
    AssistantService,
    DashboardAnalysisService,
    ProductAnalysisProductNotFoundError,
    ProductAnalysisReportService,
    ProductAnalysisService,
    ReportAnalysisService,
    dashboard_analysis_prompt,
    product_analysis_prompt,
    report_analysis_prompt,
)
from app.services.cardex import CardexRangeError

router = APIRouter(prefix="/ai", tags=["AI"], responses={401: UNAUTHORIZED})

# Reasoning models can stay silent for a while before the first visible token.
# Proxies (the Next.js rewrite included) close an idle response after ~30s, so
# the stream sends a comment frame while the provider has nothing to say.
SSE_HEARTBEAT_SECONDS = 10.0
# Bounded queue: a slow client or stalled provider cannot grow memory without
# limit, and the producer stops once the consumer is gone.
STREAM_QUEUE_MAXSIZE = 64
GENERIC_STREAM_ERROR = "سرویس هوش مصنوعی پاسخ معتبری نداد؛ دوباره تلاش کنید."
log = logging.getLogger("charsooq.ai")


def _sse(event: str, data: dict[str, object]) -> str:
    """One SSE frame. JSON data keeps newlines and Persian text intact."""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _stream_events(
    stream: AIStream,
    *,
    on_complete: Callable[[str, str], datetime | None] | None = None,
) -> Generator[str, None, None]:
    """Translate service chunks into delta/done/error SSE events.

    The provider is consumed on a worker thread so the response can emit a
    keepalive comment every few seconds while the model is silent. Headers are
    already sent when the first provider error appears, so a failure after the
    stream opens is a terminal `error` event rather than a non-2xx status.
    Comment frames are ignored by the browser parser.
    """
    started = time.perf_counter()
    parts: list[str] = []
    cancel = stream.cancel
    events: queue.Queue[tuple[str, str | None]] = queue.Queue(maxsize=STREAM_QUEUE_MAXSIZE)

    def put_event(kind: str, value: str | None) -> bool:
        while not cancel.is_set():
            try:
                events.put((kind, value), timeout=0.25)
                return True
            except queue.Full:
                continue
        return False

    def produce() -> None:
        try:
            for chunk in stream.chunks:
                if cancel.is_set():
                    return
                if not put_event("delta", chunk):
                    return
        except AIProviderError as exc:
            if not cancel.is_set():
                put_event("error", str(exc))
        except Exception:
            # Never let an unexpected provider/parsing failure cut the HTTP
            # response with no terminal frame; log it and let the UI retry.
            log.exception("AI stream failed unexpectedly")
            if not cancel.is_set():
                put_event("error", GENERIC_STREAM_ERROR)
        finally:
            if cancel.is_set():
                # The client went away: release the upstream provider stream so
                # the worker stops consuming tokens.
                close = getattr(stream.chunks, "close", None)
                if callable(close):
                    try:
                        close()
                    except Exception:
                        log.debug("AI stream close failed", exc_info=True)
            else:
                put_event("done", None)

    worker = threading.Thread(target=produce, name="ai-stream", daemon=True)
    worker.start()

    try:
        yield ": connected\n\n"
        while True:
            try:
                kind, value = events.get(timeout=SSE_HEARTBEAT_SECONDS)
            except queue.Empty:
                yield ": ping\n\n"
                continue
            if kind == "delta" and value is not None:
                parts.append(value)
                yield _sse("delta", {"text": value})
                continue
            if kind == "error":
                yield _sse("error", {"message": value or GENERIC_STREAM_ERROR})
                return
            # `done` is queued last by the producer; a delta is handled above.
            content = "".join(parts)
            generated_at: datetime | None = None
            if on_complete is not None and content.strip():
                try:
                    generated_at = on_complete(content, stream.model)
                except Exception:
                    # Saving is best-effort: the user still gets the finished text.
                    log.exception("could not persist AI report")
            done_payload: dict[str, object] = {
                "model": stream.model,
                "latency_ms": int((time.perf_counter() - started) * 1000),
            }
            if generated_at is not None:
                done_payload["generated_at"] = generated_at.isoformat()
            yield _sse("done", done_payload)
            return
    finally:
        cancel.set()


@router.get(
    "/settings",
    response_model=AISettingsOut,
    summary="Read AI settings",
    description=(
        "Effective OpenAI-compatible base URL, model id, the stored additional "
        "system instructions per analysis, and whether an API key is stored. The "
        "key itself is never returned."
    ),
    responses={403: FORBIDDEN},
)
def get_ai_settings(
    _owner: Admin = Depends(require_owner),  # noqa: B008
    session: Session = Depends(get_db_readonly),  # noqa: B008
) -> AISettingsOut:
    return AISettingsOut.model_validate(AIService(session).get_view())


@router.put(
    "/settings",
    response_model=AISettingsOut,
    summary="Update AI settings",
    description=(
        "Partial update of the AI connection and per-analysis additional system "
        "instructions. Omitted fields keep their value; an empty `api_key` keeps "
        "the stored key unless the base URL changes (which clears it), and empty "
        "prompt fields clear the additional instructions. Built-in prompts are "
        "always sent and cannot be replaced. Owner only."
    ),
    responses={403: FORBIDDEN, 422: VALIDATION_ERROR},
)
def update_ai_settings(
    payload: AISettingsIn,
    _owner: Admin = Depends(require_owner),  # noqa: B008
    session: Session = Depends(get_db),  # noqa: B008
) -> AISettingsOut:
    view = AIService(session).update(
        base_url=payload.base_url,
        api_key=payload.api_key,
        model_id=payload.model_id,
        product_system_prompt=payload.product_system_prompt,
        dashboard_system_prompt=payload.dashboard_system_prompt,
        report_system_prompt=payload.report_system_prompt,
        purchase_report_system_prompt=payload.purchase_report_system_prompt,
        assistant_system_prompt=payload.assistant_system_prompt,
    )
    return AISettingsOut.model_validate(view)


@router.post(
    "/test",
    response_model=AITestOut,
    summary="Test the AI connection",
    description=(
        "Sends one prompt through the configured model and returns its reply. "
        "Returns `503` when the connection is not configured and `502` when the "
        "provider rejects or cannot answer the request. Owner only."
    ),
    responses={
        403: FORBIDDEN,
        422: VALIDATION_ERROR,
        502: BAD_GATEWAY,
        503: SERVICE_UNAVAILABLE,
    },
)
def test_ai_connection(
    payload: AITestIn,
    _owner: Admin = Depends(require_owner),  # noqa: B008
    session: Session = Depends(get_db_readonly),  # noqa: B008
) -> AITestOut:
    try:
        result = AIService(session).test_connection(payload.prompt)
    except AINotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from None
    except AIProviderError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from None
    return AITestOut.model_validate(result)


@router.post(
    "/stream",
    response_class=StreamingResponse,
    response_model=None,
    summary="Stream an AI reply",
    description=(
        "Sends one prompt and streams the model reply as Server-Sent Events: "
        '`delta` frames carry `{"text": ...}`, the terminal `done` frame '
        "carries `model` and `latency_ms`, and a post-open provider failure is "
        "reported as a terminal `error` frame with a Persian message. Returns "
        "`503` before the stream when the connection is not configured. Owner only."
    ),
    responses={
        200: {
            "description": "SSE stream of delta/done/error events.",
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        },
        403: FORBIDDEN,
        422: VALIDATION_ERROR,
        503: SERVICE_UNAVAILABLE,
    },
)
def stream_ai_connection(
    payload: AITestIn,
    _owner: Admin = Depends(require_owner),  # noqa: B008
    session: Session = Depends(get_db_readonly),  # noqa: B008
) -> StreamingResponse:
    try:
        stream = AIService(session).stream([{"role": "user", "content": payload.prompt}])
    except AINotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from None
    return StreamingResponse(
        _stream_events(stream),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post(
    "/chat",
    response_class=StreamingResponse,
    response_model=None,
    summary="Chat with the panel assistant",
    description=(
        "Streams a Persian answer about the panel as Server-Sent Events. The "
        "request carries only the conversation messages (`user`/`assistant`, "
        "last from the user) and an optional `conversation_id` to continue a "
        "saved chat owned by the caller; the backend builds a bounded panel "
        "snapshot and prepends it to the system prompt, so the client cannot "
        "inject data or a system prompt. Returns `503` before the stream when "
        "the connection is not configured and `404` when `conversation_id` is "
        "missing or belongs to another account. Owner and admin only; viewers "
        "receive `403`."
    ),
    responses={
        200: {
            "description": "SSE stream of delta/done/error events.",
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        },
        403: FORBIDDEN,
        404: NOT_FOUND,
        422: VALIDATION_ERROR,
        503: SERVICE_UNAVAILABLE,
    },
)
def stream_assistant_chat(
    payload: AssistantChatIn,
    admin: Admin = Depends(require_admin),  # noqa: B008
    session: Session = Depends(get_db_readonly),  # noqa: B008
) -> StreamingResponse:
    ai = AIService(session)
    view = ai.get_view()
    if not view["configured"]:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=AI_NOT_CONFIGURED_MESSAGE,
        )

    conversation_id = payload.conversation_id
    admin_id = admin.id
    if conversation_id is not None:
        if not AssistantConversationService(session).exists_for_admin(conversation_id, admin_id):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="گفتگوی ذخیره‌شده‌ای با این شناسه وجود ندارد",
            )

    try:
        stream = AssistantService(session).stream(
            payload.messages,
            system_prompt=str(view["assistant_system_prompt"]),
        )
    except AINotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from None

    on_complete: Callable[[str, str], datetime | None] | None = None
    if conversation_id is not None:
        latest_user_text = payload.messages[-1].content
        with Session(get_engine()) as db:
            AssistantConversationService(db).append_user_turn(
                conversation_id,
                admin_id,
                latest_user_text,
            )
            db.commit()

        def persist_reply(content: str, model_id: str) -> datetime | None:
            with Session(get_engine()) as db:
                saved_at = AssistantConversationService(db).append_assistant_reply(
                    conversation_id,
                    admin_id,
                    content=content,
                    model_id=model_id,
                )
                db.commit()
                return saved_at

        on_complete = persist_reply

    return StreamingResponse(
        _stream_events(stream, on_complete=on_complete),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post(
    "/products/{product_id}/analysis",
    response_class=StreamingResponse,
    response_model=None,
    summary="Stream an AI analysis of one product",
    description=(
        "Builds a bounded, privacy-safe context for one product (the catalog "
        "row, fresh competitor prices, and the live 60-day cardex for 30-day "
        "sales with previous-period comparison) and streams the model analysis "
        "as Server-Sent Events. The client sends no prompt and cannot inject "
        "context; counterparty names, invoice ids, and competitor URLs never "
        "leave the backend. Owner and admin only."
    ),
    responses={
        200: {
            "description": "SSE stream of delta/done/error events.",
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        },
        403: FORBIDDEN,
        404: NOT_FOUND,
        422: VALIDATION_ERROR,
        503: SERVICE_UNAVAILABLE,
    },
)
def stream_product_analysis(
    product_id: int,
    _admin: Admin = Depends(require_admin),  # noqa: B008
    session: Session = Depends(get_db_readonly),  # noqa: B008
) -> StreamingResponse:
    ai = AIService(session)
    # Fail before the live cardex fetch when the provider is not configured yet.
    view = ai.get_view()
    if not view["configured"]:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=AI_NOT_CONFIGURED_MESSAGE,
        )

    try:
        context = ProductAnalysisService(session).build(product_id)
    except ProductAnalysisProductNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None

    # The JSON is data only. Both prompts are fixed server-side so a product
    # name or note can never be mistaken for an instruction.
    prompt = product_analysis_prompt(context, system_prompt=str(view["product_system_prompt"]))

    def persist(content: str, model_id: str) -> datetime:
        # The request session is read-only and may close with the response;
        # the finished report gets its own short write session.
        with Session(get_engine()) as db:
            saved = ProductAnalysisReportService(db).save(
                product_id, content=content, model_id=model_id
            )
            db.commit()
            return saved.generated_at

    try:
        stream = ai.stream(
            [{"role": "user", "content": prompt.user}],
            system_prompt=prompt.system,
        )
    except AINotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from None
    return StreamingResponse(
        _stream_events(stream, on_complete=persist),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post(
    "/dashboard/analysis",
    response_class=StreamingResponse,
    response_model=None,
    summary="Stream an AI analysis of the dashboard window",
    description=(
        "Builds a bounded, privacy-safe context for the selected dashboard "
        "window (sale/purchase activity, comparison with the previous equal "
        "window, category shares, catalog sections, stock alerts, and the "
        "largest fresh competitor price gaps) and streams the model analysis "
        "as Server-Sent Events. The client sends only the window filters, never "
        "a prompt or data. Owner and admin only."
    ),
    responses={
        200: {
            "description": "SSE stream of delta/done/error events.",
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        },
        403: FORBIDDEN,
        422: VALIDATION_ERROR,
        503: SERVICE_UNAVAILABLE,
    },
)
def stream_dashboard_analysis(
    payload: DashboardAnalysisIn | None = None,
    _admin: Admin = Depends(require_admin),  # noqa: B008
    session: Session = Depends(get_db_readonly),  # noqa: B008
) -> StreamingResponse:
    ai = AIService(session)
    view = ai.get_view()
    if not view["configured"]:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=AI_NOT_CONFIGURED_MESSAGE,
        )

    window = payload or DashboardAnalysisIn()
    try:
        context = DashboardAnalysisService(session).build(
            period=window.period,
            from_date=window.from_date,
            to_date=window.to_date,
        )
    except CardexRangeError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from None
    prompt = dashboard_analysis_prompt(context, system_prompt=str(view["dashboard_system_prompt"]))

    def persist(content: str, model_id: str) -> datetime:
        with Session(get_engine()) as db:
            saved = AnalysisReportService(db).save_dashboard(
                period=window.period,
                from_date=window.from_date,
                to_date=window.to_date,
                content=content,
                model_id=model_id,
            )
            db.commit()
            return saved.generated_at

    try:
        stream = ai.stream(
            [{"role": "user", "content": prompt.user}],
            system_prompt=prompt.system,
        )
    except AINotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from None
    return StreamingResponse(
        _stream_events(stream, on_complete=persist),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post(
    "/reports/{kind}/analysis",
    response_class=StreamingResponse,
    response_model=None,
    summary="Stream an AI analysis of a sales or purchase report",
    description=(
        "Builds a bounded context from the filtered report (totals, previous-period "
        "comparison with quantity, product and category changes, bounded trend, "
        "model and category breakdowns, top/declining/growing products with "
        "current catalog stock, and product concentration; purchase reports also "
        "include deterministic purchase, inventory, and sales metrics for "
        "purchase and excess-stock recommendations) and streams the model "
        "analysis as Server-Sent Events. The client sends only the page filters, "
        "never a prompt or data. Owner and admin only."
    ),
    responses={
        200: {
            "description": "SSE stream of delta/done/error events.",
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        },
        403: FORBIDDEN,
        422: VALIDATION_ERROR,
        503: SERVICE_UNAVAILABLE,
    },
)
def stream_report_analysis(
    kind: ReportKind,
    payload: ReportAnalysisIn,
    _admin: Admin = Depends(require_admin),  # noqa: B008
    session: Session = Depends(get_db_readonly),  # noqa: B008
) -> StreamingResponse:
    ai = AIService(session)
    view = ai.get_view()
    if not view["configured"]:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=AI_NOT_CONFIGURED_MESSAGE,
        )

    try:
        context = ReportAnalysisService(session).build(
            kind=kind,
            period=payload.period,
            from_date=payload.from_date,
            to_date=payload.to_date,
            sale_type_id=payload.sale_type_id,
            top_group=payload.top_group,
            q=payload.q,
        )
    except CardexRangeError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from None

    report_prompt = (
        view["purchase_report_system_prompt"]
        if kind == "purchase"
        else view["report_system_prompt"]
    )
    prompt = report_analysis_prompt(
        context,
        kind=kind,
        system_prompt=str(report_prompt),
    )

    def persist(content: str, model_id: str) -> datetime:
        with Session(get_engine()) as db:
            saved = AnalysisReportService(db).save_report(
                kind=kind,
                period=payload.period,
                from_date=payload.from_date,
                to_date=payload.to_date,
                sale_type_id=payload.sale_type_id,
                top_group=payload.top_group,
                q=payload.q,
                content=content,
                model_id=model_id,
            )
            db.commit()
            return saved.generated_at

    try:
        stream = ai.stream(
            [{"role": "user", "content": prompt.user}],
            system_prompt=prompt.system,
        )
    except AINotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from None
    return StreamingResponse(
        _stream_events(stream, on_complete=persist),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.get(
    "/dashboard/analysis/report",
    response_model=AnalysisReportOut,
    summary="Read the saved dashboard analysis",
    description=(
        "The last complete AI dashboard analysis for one window, if any. Any "
        "signed-in account can read it; a new analysis for the same window "
        "replaces it."
    ),
    responses={404: NOT_FOUND, 422: VALIDATION_ERROR},
)
def get_dashboard_analysis_report(
    period: str = Query(
        default="7_days",
        pattern="^(today|3_days|7_days|30_days|custom)$",
    ),
    from_date: date | None = Query(  # noqa: B008
        default=None,
        description="Inclusive ISO start; required with `period=custom`.",
    ),
    to_date: date | None = Query(  # noqa: B008
        default=None,
        description="Inclusive ISO end; required with `period=custom`.",
    ),
    _user: Admin = Depends(require_user),  # noqa: B008
    session: Session = Depends(get_db_readonly),  # noqa: B008
) -> AnalysisReportOut:
    report = AnalysisReportService(session).get_dashboard(
        period=period,
        from_date=from_date,
        to_date=to_date,
    )
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="گزارش ذخیره‌شده‌ای برای داشبورد وجود ندارد",
        )
    return report


@router.get(
    "/reports/{kind}/analysis/report",
    response_model=AnalysisReportOut,
    summary="Read the saved report analysis",
    description=(
        "The last complete AI analysis for one report kind and filter set, if "
        "any. The page view is ignored because the context always reads invoice "
        "lines. Any signed-in account can read it; a new analysis replaces it."
    ),
    responses={404: NOT_FOUND, 422: VALIDATION_ERROR},
)
def get_report_analysis_report(
    kind: ReportKind,
    period: str = Query(
        default="30_days",
        pattern="^(today|3_days|7_days|30_days|custom)$",
    ),
    from_date: date | None = Query(  # noqa: B008
        default=None,
        description="Inclusive ISO start; required with `period=custom`.",
    ),
    to_date: date | None = Query(  # noqa: B008
        default=None,
        description="Inclusive ISO end; required with `period=custom`.",
    ),
    sale_type_id: int | None = Query(default=None, ge=1),
    top_group: TopGroup | None = Query(  # noqa: B008
        default=None,
        description="Catalog section filter (فرش، مبلمان، لوازم خانگی، کالای دیجیتال).",
    ),
    q: str = Query(default="", max_length=200),
    _user: Admin = Depends(require_user),  # noqa: B008
    session: Session = Depends(get_db_readonly),  # noqa: B008
) -> AnalysisReportOut:
    report = AnalysisReportService(session).get_report(
        kind=kind,
        period=period,
        from_date=from_date,
        to_date=to_date,
        sale_type_id=sale_type_id,
        top_group=top_group,
        q=q,
    )
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="گزارش ذخیره‌شده‌ای برای این فیلترها وجود ندارد",
        )
    return report


@router.delete(
    "/dashboard/analysis/report",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    summary="Delete the saved dashboard analysis",
    description=(
        "Removes the last complete AI dashboard analysis for one window. Owner "
        "and admin only. Idempotent: deleting a missing report still returns `204`."
    ),
    responses={403: FORBIDDEN, 422: VALIDATION_ERROR},
)
def delete_dashboard_analysis_report(
    period: str = Query(
        default="7_days",
        pattern="^(today|3_days|7_days|30_days|custom)$",
    ),
    from_date: date | None = Query(default=None),  # noqa: B008
    to_date: date | None = Query(default=None),  # noqa: B008
    _admin: Admin = Depends(require_admin),  # noqa: B008
    session: Session = Depends(get_db),  # noqa: B008
) -> None:
    AnalysisReportService(session).delete_dashboard(
        period=period,
        from_date=from_date,
        to_date=to_date,
    )
    session.commit()


@router.delete(
    "/reports/{kind}/analysis/report",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    summary="Delete the saved report analysis",
    description=(
        "Removes the last complete AI analysis for one report kind and filter "
        "set. Owner and admin only. Idempotent: deleting a missing report still "
        "returns `204`."
    ),
    responses={403: FORBIDDEN, 422: VALIDATION_ERROR},
)
def delete_report_analysis_report(
    kind: ReportKind,
    period: str = Query(
        default="30_days",
        pattern="^(today|3_days|7_days|30_days|custom)$",
    ),
    from_date: date | None = Query(default=None),  # noqa: B008
    to_date: date | None = Query(default=None),  # noqa: B008
    sale_type_id: int | None = Query(default=None, ge=1),  # noqa: B008
    top_group: TopGroup | None = Query(default=None),  # noqa: B008
    q: str = Query(default="", max_length=200),
    _admin: Admin = Depends(require_admin),  # noqa: B008
    session: Session = Depends(get_db),  # noqa: B008
) -> None:
    AnalysisReportService(session).delete_report(
        kind=kind,
        period=period,
        from_date=from_date,
        to_date=to_date,
        sale_type_id=sale_type_id,
        top_group=top_group,
        q=q,
    )
    session.commit()


@router.get(
    "/products/{product_id}/analysis/report",
    response_model=ProductAnalysisReportOut,
    summary="Read the saved product analysis report",
    description=(
        "The last complete AI report for one product, if any. Any signed-in "
        "account can read it; viewers are read-only. A new analysis replaces it; "
        "`DELETE` (management accounts) removes it."
    ),
    responses={404: NOT_FOUND, 422: VALIDATION_ERROR},
)
def get_product_analysis_report(
    product_id: int,
    _user: Admin = Depends(require_user),  # noqa: B008
    session: Session = Depends(get_db_readonly),  # noqa: B008
) -> ProductAnalysisReportOut:
    report = ProductAnalysisReportService(session).get(product_id)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="گزارش ذخیره‌شده‌ای برای این کالا وجود ندارد",
        )
    return report


@router.delete(
    "/products/{product_id}/analysis/report",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    summary="Delete the saved product analysis report",
    description=(
        "Owner and admin only. Idempotent: deleting a missing report still returns `204`."
    ),
    responses={403: FORBIDDEN, 404: NOT_FOUND, 422: VALIDATION_ERROR},
)
def delete_product_analysis_report(
    product_id: int,
    _admin: Admin = Depends(require_admin),  # noqa: B008
    session: Session = Depends(get_db),  # noqa: B008
) -> None:
    ProductAnalysisReportService(session).delete(product_id)


@router.get(
    "/analysis/history",
    response_model=list[AnalysisHistoryItemOut],
    summary="List saved analysis history entries",
    description=(
        "Named AI analysis snapshots for one analysis section, newest first. "
        "Any signed-in account can read the list; the full text is fetched by "
        "id."
    ),
    responses={422: VALIDATION_ERROR},
)
def list_analysis_history(
    scope: AnalysisHistoryScope,
    _user: Admin = Depends(require_user),  # noqa: B008
    session: Session = Depends(get_db_readonly),  # noqa: B008
) -> list[AnalysisHistoryItemOut]:
    return AnalysisHistoryService(session).list(scope)


@router.get(
    "/analysis/history/{entry_id}",
    response_model=AnalysisHistoryOut,
    summary="Read one saved analysis history entry",
    description="The full AI analysis text for one history entry.",
    responses={404: NOT_FOUND, 422: VALIDATION_ERROR},
)
def get_analysis_history_entry(
    entry_id: int,
    _user: Admin = Depends(require_user),  # noqa: B008
    session: Session = Depends(get_db_readonly),  # noqa: B008
) -> AnalysisHistoryOut:
    entry = AnalysisHistoryService(session).get(entry_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="گزارش تاریخی با این شناسه وجود ندارد",
        )
    return entry


@router.post(
    "/analysis/history",
    response_model=AnalysisHistoryOut,
    status_code=status.HTTP_201_CREATED,
    summary="Save an analysis output to history",
    description=(
        "Stores the visible AI analysis text as a named history snapshot for "
        "the dashboard or a report section. Owner and admin only."
    ),
    responses={403: FORBIDDEN, 422: VALIDATION_ERROR},
)
def save_analysis_history(
    payload: AnalysisHistoryCreateIn,
    _admin: Admin = Depends(require_admin),  # noqa: B008
    session: Session = Depends(get_db),  # noqa: B008
) -> AnalysisHistoryOut:
    saved = AnalysisHistoryService(session).save(payload)
    session.commit()
    return saved


@router.patch(
    "/analysis/history/{entry_id}",
    response_model=AnalysisHistoryOut,
    summary="Rename a saved analysis history entry",
    description="Changes the admin-chosen name of one history entry. Owner and admin only.",
    responses={403: FORBIDDEN, 404: NOT_FOUND, 422: VALIDATION_ERROR},
)
def rename_analysis_history_entry(
    entry_id: int,
    payload: AnalysisHistoryUpdateIn,
    _admin: Admin = Depends(require_admin),  # noqa: B008
    session: Session = Depends(get_db),  # noqa: B008
) -> AnalysisHistoryOut:
    renamed = AnalysisHistoryService(session).rename(entry_id, payload)
    if renamed is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="گزارش تاریخی با این شناسه وجود ندارد",
        )
    session.commit()
    return renamed


@router.delete(
    "/analysis/history/{entry_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    summary="Delete a saved analysis history entry",
    description=("Owner and admin only. Idempotent: deleting a missing entry still returns `204`."),
    responses={403: FORBIDDEN, 422: VALIDATION_ERROR},
)
def delete_analysis_history_entry(
    entry_id: int,
    _admin: Admin = Depends(require_admin),  # noqa: B008
    session: Session = Depends(get_db),  # noqa: B008
) -> None:
    AnalysisHistoryService(session).delete(entry_id)
    session.commit()


@router.get(
    "/assistant/conversations",
    response_model=list[AssistantConversationItemOut],
    summary="List saved assistant conversations",
    description=(
        "Saved assistant chats owned by the current management account, newest "
        "activity first. Supports optional title substring search via `q`."
    ),
    responses={403: FORBIDDEN, 422: VALIDATION_ERROR},
)
def list_assistant_conversations(
    q: str = Query(default="", max_length=200),
    admin: Admin = Depends(require_admin),  # noqa: B008
    session: Session = Depends(get_db_readonly),  # noqa: B008
) -> list[AssistantConversationItemOut]:
    return AssistantConversationService(session).list(admin.id, query=q)


@router.get(
    "/assistant/conversations/{conversation_id}",
    response_model=AssistantConversationOut,
    summary="Read one saved assistant conversation",
    description=(
        "Full ordered messages of one saved conversation owned by the current management account."
    ),
    responses={403: FORBIDDEN, 404: NOT_FOUND, 422: VALIDATION_ERROR},
)
def get_assistant_conversation(
    conversation_id: int,
    admin: Admin = Depends(require_admin),  # noqa: B008
    session: Session = Depends(get_db_readonly),  # noqa: B008
) -> AssistantConversationOut:
    conversation = AssistantConversationService(session).get(conversation_id, admin.id)
    if conversation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="گفتگوی ذخیره‌شده‌ای با این شناسه وجود ندارد",
        )
    return conversation


@router.post(
    "/assistant/conversations",
    response_model=AssistantConversationOut,
    status_code=status.HTTP_201_CREATED,
    summary="Save an assistant conversation",
    description=(
        "Manually saves the active assistant conversation for the current "
        "management account. An omitted title defaults to the first user message."
    ),
    responses={403: FORBIDDEN, 422: VALIDATION_ERROR},
)
def create_assistant_conversation(
    payload: AssistantConversationCreateIn,
    admin: Admin = Depends(require_admin),  # noqa: B008
    session: Session = Depends(get_db),  # noqa: B008
) -> AssistantConversationOut:
    saved = AssistantConversationService(session).create(admin.id, payload)
    session.commit()
    return saved


@router.patch(
    "/assistant/conversations/{conversation_id}",
    response_model=AssistantConversationItemOut,
    summary="Rename a saved assistant conversation",
    description=(
        "Updates the title of one saved conversation owned by the current management account."
    ),
    responses={403: FORBIDDEN, 404: NOT_FOUND, 422: VALIDATION_ERROR},
)
def rename_assistant_conversation(
    conversation_id: int,
    payload: AssistantConversationUpdateIn,
    admin: Admin = Depends(require_admin),  # noqa: B008
    session: Session = Depends(get_db),  # noqa: B008
) -> AssistantConversationItemOut:
    updated = AssistantConversationService(session).rename(conversation_id, admin.id, payload)
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="گفتگوی ذخیره‌شده‌ای با این شناسه وجود ندارد",
        )
    session.commit()
    return updated


@router.delete(
    "/assistant/conversations/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    summary="Delete a saved assistant conversation",
    description=(
        "Removes one saved conversation owned by the current management account. "
        "Idempotent: missing or foreign ids return `204` without affecting other "
        "accounts."
    ),
    responses={403: FORBIDDEN, 422: VALIDATION_ERROR},
)
def delete_assistant_conversation(
    conversation_id: int,
    admin: Admin = Depends(require_admin),  # noqa: B008
    session: Session = Depends(get_db),  # noqa: B008
) -> None:
    AssistantConversationService(session).delete(conversation_id, admin.id)
    session.commit()
