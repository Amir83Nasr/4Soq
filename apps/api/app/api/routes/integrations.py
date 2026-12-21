"""Integration handlers — manual sync triggers + status (auth required).

Both manual syncs are background jobs: the POST returns at once and the UI
polls `status`. The shared DB lock is taken inside the POST, so a double
click, a second admin, and the scheduler can never run in parallel.
"""

import logging
import threading
from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session, sessionmaker

from app.api.dependencies import get_db, get_db_readonly, require_admin, require_owner, require_user
from app.api.openapi import (
    CONFLICT,
    FORBIDDEN,
    NOT_FOUND,
    SERVICE_UNAVAILABLE,
    UNAUTHORIZED,
    VALIDATION_ERROR,
)
from app.core.database import get_engine
from app.models import Admin, ParsinaSyncState
from app.models.competitor import CompetitorSyncState
from app.models.parsina_history import ParsinaHistorySyncState
from app.repositories import ParsinaHistoryRepository
from app.schemas import (
    ParsinaConnectionIn,
    ParsinaConnectionOut,
    ProductCardexOut,
    SyncRunOut,
    SyncStatusOut,
)
from app.schemas.competitor import CompetitorSyncRunOut, CompetitorSyncStatusOut
from app.schemas.parsina import (
    ParsinaHistorySyncIn,
    ParsinaHistorySyncRunOut,
    ParsinaHistorySyncStatusOut,
)
from app.services import SettingsService
from app.services.cardex import (
    CardexProductNotFoundError,
    CardexRangeError,
    ProductCardexService,
)
from app.services.competitor_sync import CompetitorSyncBusyError, CompetitorSyncService
from app.services.parsina_connection import (
    ParsinaConnectionConfigError,
    get_parsina_connection_view,
    update_parsina_connection,
)
from app.services.parsina_history import (
    HistorySyncBusyError,
    HistorySyncNotConfiguredError,
    ParsinaHistorySyncService,
)
from app.services.sync import (
    ProductSyncService,
    SyncBusyError,
    SyncNotConfiguredError,
)

router = APIRouter(tags=["Integrations"], responses={401: UNAUTHORIZED})
log = logging.getLogger("charsooq.integrations")


def _is_running(
    state: ParsinaSyncState | CompetitorSyncState | ParsinaHistorySyncState, *, now: datetime
) -> bool:
    if state.lock_until is None:
        return False
    lock_until = (
        state.lock_until if state.lock_until.tzinfo else state.lock_until.replace(tzinfo=UTC)
    )
    return lock_until > now


def _status(session: Session) -> SyncStatusOut:
    service = ProductSyncService(session)
    state = service.state()
    interval = SettingsService(session).get_sync_interval()
    return SyncStatusOut(
        configured=service.configured,
        source=service.source_label,
        running=_is_running(state, now=datetime.now(UTC)),
        running_since=state.running_since,
        last_attempt_at=state.last_attempt_at,
        last_success_at=state.last_success_at,
        last_error=state.last_error,
        last_processed=state.last_processed,
        last_created=state.last_created,
        last_updated=state.last_updated,
        last_deactivated=state.last_deactivated,
        last_skipped=state.last_skipped,
        interval_minutes=interval,
    )


def _run_manual() -> None:
    """Worker thread — owns its own Session; the HTTP request has returned."""
    factory = sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)
    with factory() as session:
        try:
            ProductSyncService(session).run_acquired()
        except Exception:  # noqa: BLE001 — failure is recorded in sync state
            log.exception("manual parsina sync failed")


def _competitor_status(session: Session) -> CompetitorSyncStatusOut:
    state = CompetitorSyncService(session).state()
    return CompetitorSyncStatusOut(
        running=_is_running(state, now=datetime.now(UTC)),
        running_since=state.running_since,
        last_attempt_at=state.last_attempt_at,
        last_success_at=state.last_success_at,
        last_error=state.last_error,
        last_checked=state.last_checked,
        last_updated=state.last_updated,
        last_failed=state.last_failed,
        last_skipped=state.last_skipped,
        running_total=state.running_total,
        running_done=state.running_done,
        running_updated=state.running_updated,
        running_failed=state.running_failed,
        running_blocked=state.running_blocked,
        last_blocked=state.last_blocked,
        last_partial=state.last_partial,
    )


def _run_competitor_manual(acquired_at: datetime) -> None:
    """Worker thread — owns its own Session; the HTTP request has returned."""
    factory = sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)
    with factory() as session:
        try:
            # A factory is passed so the refresh can fan out across links with
            # one independent Session per concurrent worker. `force` re-checks
            # every active link even when its stored price is still fresh — a
            # manual press must behave like the per-product link check.
            CompetitorSyncService(
                session, session_factory=factory, acquired_at=acquired_at
            ).run_acquired(force=True)
        except Exception:  # noqa: BLE001 — failure is recorded in sync state
            log.exception("manual competitor refresh failed")


@router.get(
    "/integrations/parsina/status",
    response_model=SyncStatusOut,
    summary="Parsina sync status",
    description=(
        "Current product-sync state: configured source, running flag, last "
        "attempt/success, last error, counters from the last run, and the "
        "configured interval in minutes."
    ),
)
def parsina_status(
    _user: Admin = Depends(require_user),  # noqa: B008
    session: Session = Depends(get_db_readonly),  # noqa: B008
) -> SyncStatusOut:
    return _status(session)


@router.get(
    "/integrations/parsina/connection",
    response_model=ParsinaConnectionOut,
    summary="Parsina connection config",
    description=(
        "Effective Parsina connection details for the super admin. The password "
        "is never returned; `password_set` indicates whether one is configured."
    ),
    responses={403: FORBIDDEN},
)
def parsina_connection(
    _owner: Admin = Depends(require_owner),  # noqa: B008
    session: Session = Depends(get_db_readonly),  # noqa: B008
) -> ParsinaConnectionOut:
    return ParsinaConnectionOut.model_validate(get_parsina_connection_view(session))


@router.put(
    "/integrations/parsina/connection",
    response_model=ParsinaConnectionOut,
    summary="Update Parsina connection config",
    description=(
        "Saves Parsina connection details (base URL, username, password, "
        "organization id, fiscal year). Only the super admin may update them. "
        "Leave `password` empty to keep the existing password."
    ),
    responses={403: FORBIDDEN, 422: VALIDATION_ERROR},
)
def update_parsina_connection_view(
    payload: ParsinaConnectionIn,
    _owner: Admin = Depends(require_owner),  # noqa: B008
    session: Session = Depends(get_db),  # noqa: B008
) -> ParsinaConnectionOut:
    try:
        result = update_parsina_connection(
            session,
            base_url=payload.base_url,
            username=payload.username,
            password=payload.password,
            org_id=payload.org_id,
            fiscal_year=payload.fiscal_year,
        )
    except ParsinaConnectionConfigError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from None
    return ParsinaConnectionOut.model_validate(result)


@router.post(
    "/integrations/parsina/sync",
    response_model=SyncRunOut,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start product sync",
    description=(
        "Starts a background catalog sync and returns immediately. Poll the "
        "status endpoint for progress. A run already holding the lock returns "
        "`409`; an unconfigured source returns `503`."
    ),
    responses={409: CONFLICT, 422: VALIDATION_ERROR, 503: SERVICE_UNAVAILABLE},
)
def parsina_sync(
    _admin: Admin = Depends(require_admin),  # noqa: B008
    session: Session = Depends(get_db),  # noqa: B008
) -> SyncRunOut:
    service = ProductSyncService(session)
    try:
        service.acquire()
    except SyncNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from None
    except SyncBusyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    threading.Thread(target=_run_manual, name="parsina-sync-manual", daemon=True).start()
    if service.source_label == "csv":
        message = "بارگذاری داده آزمایشی محصولات آغاز شد"
    elif service.source_label == "dev":
        message = "همگام‌سازی با دیتابیس dev آغاز شد"
    else:
        message = "همگام‌سازی با پارسینا آغاز شد"
    return SyncRunOut(status="running", message=message)


@router.get(
    "/products/{product_id}/cardex",
    response_model=ProductCardexOut,
    summary="Product cardex (Parsina sales and purchases)",
    description=(
        "Sales/purchase lines and totals recorded in Parsina for one product. "
        "`period` is one of `today`, `3_days`, `7_days`, or `30_days`, or "
        "`custom` with `from_date` and `to_date` (ISO, inclusive, at most 90 days). "
        "The response carries the selected window bounds and the four presets."
    ),
    responses={404: NOT_FOUND, 422: VALIDATION_ERROR},
)
def product_cardex(
    product_id: int,
    period: str = Query(
        default="7_days",
        pattern="^(today|3_days|7_days|30_days|custom)$",
    ),
    from_date: date | None = Query(  # noqa: B008
        default=None,
        description="Inclusive ISO start date; required when `period=custom`.",
    ),
    to_date: date | None = Query(  # noqa: B008
        default=None,
        description="Inclusive ISO end date; required when `period=custom`.",
    ),
    _user: Admin = Depends(require_user),  # noqa: B008
    session: Session = Depends(get_db_readonly),  # noqa: B008
) -> ProductCardexOut:
    try:
        return ProductCardexService(session).get(
            product_id=product_id,
            period=period,
            from_date=from_date,
            to_date=to_date,
        )
    except CardexProductNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None
    except CardexRangeError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from None


@router.get(
    "/integrations/competitors/status",
    response_model=CompetitorSyncStatusOut,
    summary="Competitor sync status",
    description=(
        "Current bulk-refresh state: running flag, last attempt/success, last "
        "error, and counters from the last run."
    ),
)
def competitors_status(
    _user: Admin = Depends(require_user),  # noqa: B008
    session: Session = Depends(get_db_readonly),  # noqa: B008
) -> CompetitorSyncStatusOut:
    return _competitor_status(session)


@router.post(
    "/integrations/competitors/sync",
    response_model=CompetitorSyncRunOut,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start competitor refresh",
    description=(
        "Refreshes every active competitor link in the background and returns "
        "immediately. A manual run re-checks every active link even when its "
        "stored price is still fresh and bypasses the short-lived page cache, "
        "so the store is queried again. Poll the status endpoint for progress; "
        "`409` while another bulk run holds the lock."
    ),
    responses={409: CONFLICT},
)
def competitors_sync(
    _admin: Admin = Depends(require_admin),  # noqa: B008
    session: Session = Depends(get_db),  # noqa: B008
) -> CompetitorSyncRunOut:
    service = CompetitorSyncService(session)
    try:
        acquired_at = service.acquire()
    except CompetitorSyncBusyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    threading.Thread(
        target=_run_competitor_manual,
        args=(acquired_at,),
        name="competitor-sync-manual",
        daemon=True,
    ).start()
    return CompetitorSyncRunOut(status="running", message="به‌روزرسانی قیمت رقبا آغاز شد")


def _run_history_manual(lookback_days: int, force_details: bool) -> None:
    factory = sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)
    with factory() as session:
        try:
            ParsinaHistorySyncService(session).run_acquired(
                lookback_days=lookback_days,
                force_details=force_details,
            )
        except Exception:  # noqa: BLE001 — failure is recorded in history sync state
            log.exception("manual parsina history sync failed")


@router.get(
    "/integrations/parsina/history/status",
    response_model=ParsinaHistorySyncStatusOut,
    summary="Parsina history sync status",
    description=(
        "Status of persisted invoice, warehouse-document (returns), and daily "
        "stock-snapshot mirroring."
    ),
)
def parsina_history_status(
    _user: Admin = Depends(require_user),  # noqa: B008
    session: Session = Depends(get_db_readonly),  # noqa: B008
) -> ParsinaHistorySyncStatusOut:
    service = ParsinaHistorySyncService(session)
    state = service.state()
    repo = ParsinaHistoryRepository(session)
    coverage = repo.invoice_coverage()
    return ParsinaHistorySyncStatusOut(
        configured=service.configured,
        running=_is_running(state, now=datetime.now(UTC)),
        running_since=state.running_since,
        last_attempt_at=state.last_attempt_at,
        last_success_at=state.last_success_at,
        last_error=state.last_error,
        last_sale_invoices=state.last_sale_invoices,
        last_purchase_invoices=state.last_purchase_invoices,
        last_warehouse_docs=state.last_warehouse_docs,
        last_snapshots=state.last_snapshots,
        synced_from_date=state.synced_from_date,
        synced_to_date=state.synced_to_date,
        stock_snapshot_days=repo.stock_snapshot_days(),
        stored_sale_invoices=coverage.get("sale", {}).get("count", 0),
        stored_purchase_invoices=coverage.get("purchase", {}).get("count", 0),
    )


@router.post(
    "/integrations/parsina/history/sync",
    response_model=ParsinaHistorySyncRunOut,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start Parsina history sync",
    description=(
        "Mirrors Parsina sales/purchase invoices, warehouse receipts/drafts "
        "(including returns), and today's stock snapshot in the background."
    ),
    responses={409: CONFLICT, 422: VALIDATION_ERROR, 503: SERVICE_UNAVAILABLE},
)
def parsina_history_sync(
    payload: ParsinaHistorySyncIn | None = None,
    _admin: Admin = Depends(require_admin),  # noqa: B008
    session: Session = Depends(get_db),  # noqa: B008
) -> ParsinaHistorySyncRunOut:
    options = payload or ParsinaHistorySyncIn()
    service = ParsinaHistorySyncService(session)
    try:
        service.acquire()
    except HistorySyncNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from None
    except HistorySyncBusyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    threading.Thread(
        target=_run_history_manual,
        args=(options.lookback_days, options.force_details),
        name="parsina-history-sync-manual",
        daemon=True,
    ).start()
    return ParsinaHistorySyncRunOut(status="running", message="همگام‌سازی سوابق پارسینا آغاز شد")


__all__ = ["router"]
