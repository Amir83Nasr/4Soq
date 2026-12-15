"""Bulk-refresh state repository — single-row lock + run bookkeeping.

Mirrors the Parsina sync-state compare-and-swap so only one bulk competitor
refresh (manual button) can hold the lock at a time. Every mutation is scoped
to the run that took the lock (``running_since == acquired_at``), so a run
that outlived its lock can never clear or overwrite the next run's state.
"""

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, cast

from sqlalchemy import or_, update
from sqlalchemy.orm import Session

from app.models.competitor import COMPETITOR_SYNC_STATE_ID, CompetitorSyncState

if TYPE_CHECKING:
    from sqlalchemy.engine import CursorResult


def _rowcount(result: "CursorResult[Any]") -> int:
    return int(result.rowcount or 0)


def _updated(result: "CursorResult[Any]") -> bool:
    """True when a row matched; drivers report -1 when the count is unknown."""
    return _rowcount(result) != 0


def _acquired_by_us(state: CompetitorSyncState | None, now: datetime) -> bool:
    if state is None or state.running_since is None:
        return False
    acquired_at = state.running_since
    if acquired_at.tzinfo is None:
        acquired_at = acquired_at.replace(tzinfo=UTC)
    return acquired_at == now


class CompetitorSyncStateRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def ensure_state(self) -> CompetitorSyncState:
        state = self._session.get(CompetitorSyncState, COMPETITOR_SYNC_STATE_ID)
        if state is None:
            state = CompetitorSyncState(id=COMPETITOR_SYNC_STATE_ID)
            self._session.add(state)
            self._session.flush()
        return state

    def try_acquire(self, *, now: datetime, lock_seconds: int) -> bool:
        """Atomic compare-and-swap: only one bulk run wins the lock."""
        self.ensure_state()
        self._session.commit()
        result = self._session.execute(
            update(CompetitorSyncState)
            .where(
                CompetitorSyncState.id == COMPETITOR_SYNC_STATE_ID,
                or_(
                    CompetitorSyncState.lock_until.is_(None),
                    CompetitorSyncState.lock_until < now,
                ),
            )
            .values(
                lock_until=now + timedelta(seconds=lock_seconds),
                running_since=now,
                running_total=None,
                running_done=None,
                running_updated=None,
                running_failed=None,
                running_blocked=None,
            )
            .execution_options(synchronize_session="fetch")
        )
        self._session.commit()
        rowcount = _rowcount(cast("CursorResult[Any]", result))
        if rowcount >= 0:
            return rowcount == 1
        state = self._session.get(CompetitorSyncState, COMPETITOR_SYNC_STATE_ID)
        return _acquired_by_us(state, now)

    def heartbeat(
        self,
        *,
        acquired_at: datetime,
        lock_seconds: int,
        total: int | None = None,
        done: int | None = None,
        updated: int | None = None,
        failed: int | None = None,
        blocked: int | None = None,
    ) -> bool:
        """Extend the lock and publish progress; False once the lock is lost."""
        values: dict[str, object] = {
            "lock_until": datetime.now(UTC) + timedelta(seconds=lock_seconds)
        }
        if total is not None:
            values["running_total"] = total
        if done is not None:
            values["running_done"] = done
        if updated is not None:
            values["running_updated"] = updated
        if failed is not None:
            values["running_failed"] = failed
        if blocked is not None:
            values["running_blocked"] = blocked
        result = self._session.execute(
            update(CompetitorSyncState)
            .where(
                CompetitorSyncState.id == COMPETITOR_SYNC_STATE_ID,
                CompetitorSyncState.running_since == acquired_at,
            )
            .values(**values)
            .execution_options(synchronize_session="fetch")
        )
        self._session.commit()
        return _updated(cast("CursorResult[Any]", result))

    def release(self, *, acquired_at: datetime, success: bool, error: str | None = None) -> bool:
        values: dict[str, object] = {
            "lock_until": None,
            "running_since": None,
            "running_total": None,
            "running_done": None,
            "running_updated": None,
            "running_failed": None,
            "running_blocked": None,
        }
        if not success:
            values["last_error"] = (error or "خطای نامشخص")[:500]
        result = self._session.execute(
            update(CompetitorSyncState)
            .where(
                CompetitorSyncState.id == COMPETITOR_SYNC_STATE_ID,
                CompetitorSyncState.running_since == acquired_at,
            )
            .values(**values)
            .execution_options(synchronize_session="fetch")
        )
        self._session.commit()
        return _updated(cast("CursorResult[Any]", result))

    def record_result(
        self,
        *,
        acquired_at: datetime,
        attempted_at: datetime,
        success_at: datetime,
        checked: int,
        updated: int,
        failed: int,
        skipped: int,
        partial: bool = False,
        blocked: int = 0,
    ) -> bool:
        result = self._session.execute(
            update(CompetitorSyncState)
            .where(
                CompetitorSyncState.id == COMPETITOR_SYNC_STATE_ID,
                CompetitorSyncState.running_since == acquired_at,
            )
            .values(
                last_attempt_at=attempted_at,
                last_success_at=success_at,
                last_error=None,
                last_checked=checked,
                last_updated=updated,
                last_failed=failed,
                last_skipped=skipped,
                last_partial=partial,
                last_blocked=blocked,
            )
            .execution_options(synchronize_session="fetch")
        )
        self._session.commit()
        return _updated(cast("CursorResult[Any]", result))

    def record_failure(self, *, acquired_at: datetime, attempted_at: datetime, error: str) -> bool:
        result = self._session.execute(
            update(CompetitorSyncState)
            .where(
                CompetitorSyncState.id == COMPETITOR_SYNC_STATE_ID,
                CompetitorSyncState.running_since == acquired_at,
            )
            .values(last_attempt_at=attempted_at, last_error=error[:500])
            .execution_options(synchronize_session="fetch")
        )
        self._session.commit()
        return _updated(cast("CursorResult[Any]", result))

    def get(self) -> CompetitorSyncState:
        return self.ensure_state()
