"""Bulk competitor-price refresh.

Links from different stores are checked concurrently so one slow store does
not serialize the whole run, but each fetch still waits for its store's slot
under ``competitor_prices._lock``. Per-item failures are recorded on the row
and counted, never aborting the run — only an unexpected crash marks the run
as failed.

The run owns a database lock for its whole duration and extends it while
workers fetch, so a run over hundreds of links cannot outlive the lock and let
a second run start. Progress counters live on the same state row, so the
status endpoint (served by either API worker) can report live progress.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

import httpx
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.integrations.competitor_prices import new_client
from app.models.competitor import CompetitorListing, CompetitorSyncState
from app.repositories.competitor import CompetitorRepository
from app.repositories.competitor_sync import CompetitorSyncStateRepository
from app.services.competitor_check import (
    RunFetchCache,
    execute_competitor_fetch,
    prepare_competitor_check,
    record_competitor_check,
)
from app.services.competitor_check import (
    apply_competitor_check as _apply_check,
)

log = logging.getLogger("charsooq.competitors")

LOCK_SECONDS = 30 * 60
# How often a running refresh publishes progress and extends its lock. The
# panel polls the status every 2s, so this is the freshest useful cadence.
PROGRESS_FLUSH_SECONDS = 2.0
# One worker group per store; the store set is small and fixed by the catalog
# sections (digikala, technolife, sofa, digifresh). Spacing inside a
# store still comes from its own politeness slot, so overlapping stores is safe.
MAX_WORKERS = 4
# Four workers per store pull from a shared queue so slow redirect chains or
# request timeouts never leave a store idle past its politeness slot; the slot
# itself still strictly spaces request starts.
WORKERS_PER_STORE = 4

Outcome = Literal["success", "failed", "blocked"]


class CompetitorSyncBusyError(Exception):
    """Another bulk refresh holds the lock."""


@dataclass(frozen=True)
class CompetitorSyncResult:
    checked: int
    updated: int
    failed: int
    skipped: int
    blocked: int = 0


class _ProgressCounter:
    """Thread-safe per-link outcome counts shared by the store workers."""

    def __init__(self) -> None:
        self._done = 0
        self._updated = 0
        self._failed = 0
        self._blocked = 0
        self._lock = threading.Lock()

    def increment(self, outcome: Outcome) -> None:
        with self._lock:
            self._done += 1
            if outcome == "success":
                self._updated += 1
            else:
                self._failed += 1
            if outcome == "blocked":
                self._blocked += 1

    @property
    def done(self) -> int:
        with self._lock:
            return self._done

    @property
    def updated(self) -> int:
        with self._lock:
            return self._updated

    @property
    def failed(self) -> int:
        with self._lock:
            return self._failed

    @property
    def blocked(self) -> int:
        with self._lock:
            return self._blocked


def _last_success_sort_key(row: CompetitorListing) -> datetime:
    """Oldest (or never) successful check first; SQLite may return naive rows."""
    last = row.last_success_at
    if last is None:
        return datetime.min.replace(tzinfo=UTC)
    return last if last.tzinfo is not None else last.replace(tzinfo=UTC)


class CompetitorSyncService:
    def __init__(
        self,
        session: Session,
        *,
        session_factory: Callable[[], Session] | None = None,
        acquired_at: datetime | None = None,
    ) -> None:
        self._session = session
        self._session_factory = session_factory
        # Set by acquire(); a background thread started by the POST handler
        # receives the timestamp of the lock taken in that request.
        self._acquired_at = acquired_at
        self._listings = CompetitorRepository(session)
        self._state = CompetitorSyncStateRepository(session)

    def acquire(self) -> datetime:
        """Take the cross-worker lock; only one bulk run may hold it."""
        now = datetime.now(UTC)
        if not self._state.try_acquire(now=now, lock_seconds=LOCK_SECONDS):
            raise CompetitorSyncBusyError("به‌روزرسانی دیگری در حال اجراست")
        self._acquired_at = now
        return now

    def run(self, *, force: bool = False, max_age: timedelta | None = None) -> CompetitorSyncResult:
        self.acquire()
        return self.run_acquired(force=force, max_age=max_age)

    def run_acquired(
        self, *, force: bool = False, max_age: timedelta | None = None
    ) -> CompetitorSyncResult:
        """Check every active link. Caller already holds the lock.

        Scheduled runs skip links whose successful price is still within the
        TTL (and, when the sync interval is shorter, within one interval) so a
        bulk refresh never re-spends politeness slots on freshly fetched data —
        while a short interval still refreshes links before their price goes
        stale. A manual run passes ``force=True`` so the button behaves like
        the per-product «بررسی لینک»: every active link is fetched again even
        when its stored price is fresh.
        """
        acquired_at = self._acquired_at
        if acquired_at is None:
            raise RuntimeError("competitor refresh lock was not acquired")
        try:
            rows = self._listings.list_all()
            ttl = timedelta(hours=get_settings().competitor_price_ttl_hours)
            skip_age = ttl if max_age is None else min(ttl, max_age)
            active: list[CompetitorListing] = []
            for row in rows:
                if not row.is_active:
                    continue
                last_success = row.last_success_at
                if not force and last_success is not None:
                    if last_success.tzinfo is None:
                        last_success = last_success.replace(tzinfo=UTC)
                    if acquired_at - last_success < skip_age:
                        continue
                active.append(row)
            # Work through the most outdated links first, so a time-budget stop
            # (manual runs) still refreshes what the user most needs.
            active.sort(key=_last_success_sort_key)
            budget = get_settings().competitor_manual_budget_seconds
            deadline = time.monotonic() + budget if force and budget > 0 else None
            self._progress(acquired_at, total=len(active), done=0, updated=0, failed=0, blocked=0)
            results, partial = self._check_many(
                active, force=force, acquired_at=acquired_at, deadline=deadline
            )
        except Exception as exc:  # noqa: BLE001 — record, then let the caller classify
            self._fail(acquired_at, exc)
            raise
        result = CompetitorSyncResult(
            checked=len(results),
            updated=sum(1 for outcome in results.values() if outcome == "success"),
            failed=sum(1 for outcome in results.values() if outcome != "success"),
            skipped=len(rows) - len(results),
            blocked=sum(1 for outcome in results.values() if outcome == "blocked"),
        )
        finished_at = datetime.now(UTC)
        self._state.record_result(
            acquired_at=acquired_at,
            attempted_at=acquired_at,
            success_at=finished_at,
            checked=result.checked,
            updated=result.updated,
            failed=result.failed,
            skipped=result.skipped,
            partial=partial,
            blocked=result.blocked,
        )
        self._state.release(acquired_at=acquired_at, success=True)
        log.info(
            "competitor bulk refresh ok: checked=%d updated=%d failed=%d blocked=%d "
            "skipped=%d partial=%s",
            result.checked,
            result.updated,
            result.failed,
            result.blocked,
            result.skipped,
            partial,
        )
        return result

    def _progress(
        self,
        acquired_at: datetime,
        *,
        total: int | None = None,
        done: int | None = None,
        updated: int | None = None,
        failed: int | None = None,
        blocked: int | None = None,
    ) -> None:
        """Publish progress and keep the lock alive; warn when it was lost."""
        if not self._state.heartbeat(
            acquired_at=acquired_at,
            lock_seconds=LOCK_SECONDS,
            total=total,
            done=done,
            updated=updated,
            failed=failed,
            blocked=blocked,
        ):
            log.warning("competitor bulk refresh lost its lock; finishing the current run")

    def _check_many(
        self,
        rows: list[CompetitorListing],
        *,
        force: bool = False,
        acquired_at: datetime,
        deadline: float | None = None,
    ) -> tuple[dict[int, Outcome], bool]:
        """Refresh links with up to ``WORKERS_PER_STORE`` workers per store.

        Each store's links sit in a shared queue (oldest first) consumed by
        ``min(WORKERS_PER_STORE, len(listing_ids))`` workers, so a slow page
        or timeout never blocks other links and no worker exits early while
        sibling links remain. The slot reservation in
        ``fetch_competitor_price`` still spaces request starts, so the request
        rate never exceeds the configured limit.

        With no session factory (tests and direct callers) the check stays
        sequential on the caller's Session. With a factory, workers open a
        short Session only to read the target and persist the outcome — zero DB
        connections stay checked out during network waits or politeness sleeps.

        ``deadline`` (monotonic) stops the workers before their next link once
        the time budget is spent; the returned flag is True only when links
        were actually left unprocessed.
        """
        if not rows:
            return {}, False
        run_cache = RunFetchCache()
        if self._session_factory is None:
            return (
                {
                    row.id: self._check_one(
                        self._session,
                        row.id,
                        use_cache=not force,
                        run_cache=run_cache,
                    )
                    for row in rows
                },
                False,
            )

        by_store: dict[str, list[int]] = {}
        for row in rows:
            by_store.setdefault(row.store, []).append(row.id)
        tasks: list[tuple[str, queue.Queue[int]]] = []
        for store, listing_ids in by_store.items():
            pending_ids: queue.Queue[int] = queue.Queue()
            for listing_id in listing_ids:
                pending_ids.put(listing_id)
            for _ in range(min(WORKERS_PER_STORE, len(listing_ids))):
                tasks.append((store, pending_ids))
        outcomes: dict[int, Outcome] = {}
        progress = _ProgressCounter()
        stop = threading.Event()
        with ThreadPoolExecutor(
            max_workers=min(MAX_WORKERS * WORKERS_PER_STORE, len(tasks))
        ) as pool:
            futures = {
                pool.submit(
                    self._check_store,
                    pending_ids,
                    use_cache=not force,
                    on_done=progress.increment,
                    stop=stop,
                    run_cache=run_cache,
                ): store
                for store, pending_ids in tasks
            }
            pending = set(futures)
            # Wait in slices so the row publishes progress and extends its
            # lock while the workers are still fetching.
            while pending:
                finished, pending = wait(pending, timeout=PROGRESS_FLUSH_SECONDS)
                for future in finished:
                    outcomes.update(future.result())
                if deadline is not None and pending and time.monotonic() >= deadline:
                    stop.set()
                self._progress(
                    acquired_at,
                    total=len(rows),
                    done=progress.done,
                    updated=progress.updated,
                    failed=progress.failed,
                    blocked=progress.blocked,
                )
        return outcomes, stop.is_set() and len(outcomes) < len(rows)

    def _check_store(
        self,
        pending_ids: queue.Queue[int],
        *,
        use_cache: bool = True,
        on_done: Callable[[Outcome], None] | None = None,
        stop: threading.Event | None = None,
        run_cache: RunFetchCache | None = None,
    ) -> dict[int, Outcome]:
        factory = self._session_factory
        if factory is None:  # pragma: no cover — guarded by _check_many
            raise RuntimeError("session factory is required for concurrent checks")
        results: dict[int, Outcome] = {}
        # One keep-alive HTTP client per worker thread: no new TLS handshake
        # per link, and short per-link DB sessions so no connection stays
        # checked out while waiting on politeness slots or external HTTP.
        with new_client() as client:
            while True:
                if stop is not None and stop.is_set():
                    break
                try:
                    listing_id = pending_ids.get_nowait()
                except queue.Empty:
                    break
                outcome = self._check_one_detached(
                    factory,
                    listing_id,
                    use_cache=use_cache,
                    client=client,
                    run_cache=run_cache,
                )
                results[listing_id] = outcome
                if on_done is not None:
                    on_done(outcome)
        return results

    @staticmethod
    def _check_one_detached(
        factory: Callable[[], Session],
        listing_id: int,
        *,
        use_cache: bool = True,
        client: httpx.Client | None = None,
        run_cache: RunFetchCache | None = None,
    ) -> Outcome:
        with factory() as session:
            repo = CompetitorRepository(session)
            row = repo.get(listing_id)
            if row is None or not row.is_active:
                return "failed"
            target = prepare_competitor_check(row, datetime.now(UTC))
            if target is None:
                repo.flush()
                session.commit()
                return "blocked"
        # No DB connection is held while waiting on politeness slots or HTTP.
        outcome = execute_competitor_fetch(
            target,
            use_cache=use_cache,
            client=client,
            run_cache=run_cache,
        )
        with factory() as session:
            repo = CompetitorRepository(session)
            row = repo.get(listing_id)
            if (
                row is None
                or not row.is_active
                or row.store != target.store
                or row.url != target.url
                or row.size_label != target.original_size_label
            ):
                return "failed"
            ok = record_competitor_check(
                row,
                datetime.now(UTC),
                outcome,
                was_blocked=target.was_blocked,
            )
            repo.flush()
            status = row.status
            session.commit()
        if ok:
            return "success"
        return "blocked" if status == "blocked" else "failed"

    @staticmethod
    def _check_one(
        session: Session,
        listing_id: int,
        *,
        use_cache: bool = True,
        client: httpx.Client | None = None,
        run_cache: RunFetchCache | None = None,
    ) -> Outcome:
        repo = CompetitorRepository(session)
        row = repo.get(listing_id)
        if row is None or not row.is_active:
            return "failed"
        ok = _apply_check(
            row,
            datetime.now(UTC),
            use_cache=use_cache,
            client=client,
            run_cache=run_cache,
        )
        repo.flush()
        if ok:
            return "success"
        return "blocked" if row.status == "blocked" else "failed"

    def state(self) -> CompetitorSyncState:
        return self._state.get()

    def _fail(self, acquired_at: datetime, exc: Exception) -> None:
        self._session.rollback()
        message = f"خطای به‌روزرسانی قیمت رقبا: {exc}"
        self._state.record_failure(acquired_at=acquired_at, attempted_at=acquired_at, error=message)
        self._state.release(acquired_at=acquired_at, success=False, error=message)
        log.warning("competitor bulk refresh failed: %s", message)


def _due(session: Session, *, interval_minutes: int) -> bool:
    """True unless a previous attempt ran more recently than the interval."""
    last_attempt = CompetitorSyncStateRepository(session).get().last_attempt_at
    if last_attempt is not None:
        if last_attempt.tzinfo is None:
            last_attempt = last_attempt.replace(tzinfo=UTC)
        if datetime.now(UTC) < last_attempt + timedelta(minutes=interval_minutes):
            return False
    return True


def competitor_sync_due(
    *,
    session_factory: Callable[[], Session],
    interval_minutes: int,
) -> bool:
    """Cheap check used by the scheduler before spawning the refresh thread."""
    with session_factory() as session:
        return _due(session, interval_minutes=interval_minutes)


def run_scheduled_competitor_sync(
    *,
    session_factory: Callable[[], Session],
    interval_minutes: int,
) -> CompetitorSyncResult | None:
    """One scheduler tick: no-op unless the interval has elapsed.

    A tick that finds the lock held (e.g. a manual run in progress, or a
    previous tick still working through many links) simply skips.
    """
    with session_factory() as session:
        if not _due(session, interval_minutes=interval_minutes):
            return None
        try:
            return CompetitorSyncService(session, session_factory=session_factory).run(
                max_age=timedelta(minutes=interval_minutes)
            )
        except CompetitorSyncBusyError:
            return None


__all__ = [
    "LOCK_SECONDS",
    "MAX_WORKERS",
    "PROGRESS_FLUSH_SECONDS",
    "WORKERS_PER_STORE",
    "CompetitorSyncBusyError",
    "CompetitorSyncResult",
    "CompetitorSyncService",
    "competitor_sync_due",
    "run_scheduled_competitor_sync",
]
