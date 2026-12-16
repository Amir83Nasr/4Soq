"""Persisted AI analysis reports for the dashboard and filtered reports.

A dashboard analysis is keyed by its selected window and a report analysis by
its kind and the filters that shape the server-built context. A new complete
stream replaces the saved report for the same context. Partial or failed
streams are never saved.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from typing import TYPE_CHECKING

from app.core.top_groups import TopGroup
from app.models.base import utcnow
from app.repositories import AnalysisHistoryRepository, AnalysisReportRepository
from app.schemas import (
    AnalysisHistoryCreateIn,
    AnalysisHistoryItemOut,
    AnalysisHistoryOut,
    AnalysisHistoryScope,
    AnalysisHistoryUpdateIn,
    AnalysisReportOut,
    ReportKind,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

DASHBOARD_SCOPE = "dashboard"
DEFAULT_DASHBOARD_PERIOD = "7_days"


def _digest(payload: dict[str, object]) -> str:
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def dashboard_context_key(
    *,
    period: str,
    from_date: date | None,
    to_date: date | None,
) -> str:
    """Stable digest of the dashboard analysis window; dates matter only for custom."""
    custom = period == "custom"
    return _digest(
        {
            "period": period,
            "from_date": from_date.isoformat() if custom and from_date else None,
            "to_date": to_date.isoformat() if custom and to_date else None,
        }
    )


def report_scope(kind: ReportKind) -> str:
    return f"report:{kind}"


def report_context_key(
    *,
    kind: ReportKind,
    period: str,
    from_date: date | None,
    to_date: date | None,
    sale_type_id: int | None,
    top_group: TopGroup | None,
    q: str,
) -> str:
    """Stable digest of the filters that change the report analysis context.

    `view` is deliberately absent: the analysis always reads invoice lines, so
    switching between invoice and product views reuses the same saved report.
    Dates matter only for a custom range, and sale type only for sale reports.
    """
    custom = period == "custom"
    return _digest(
        {
            "period": period,
            "from_date": from_date.isoformat() if custom and from_date else None,
            "to_date": to_date.isoformat() if custom and to_date else None,
            "sale_type_id": sale_type_id if kind == "sale" else None,
            "top_group": top_group,
            "q": q.strip() or None,
        }
    )


class AnalysisReportService:
    """Reads and writes the saved dashboard and report analyses.

    The caller owns the transaction: request handlers commit through their
    dependency, and the streaming callback commits its own short session.
    """

    def __init__(self, session: Session) -> None:
        self._repo = AnalysisReportRepository(session)

    def get_dashboard(
        self,
        *,
        period: str = DEFAULT_DASHBOARD_PERIOD,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> AnalysisReportOut | None:
        key = dashboard_context_key(
            period=period,
            from_date=from_date,
            to_date=to_date,
        )
        return self._get(DASHBOARD_SCOPE, key)

    def get_report(
        self,
        *,
        kind: ReportKind,
        period: str = "30_days",
        from_date: date | None = None,
        to_date: date | None = None,
        sale_type_id: int | None = None,
        top_group: TopGroup | None = None,
        q: str = "",
    ) -> AnalysisReportOut | None:
        key = report_context_key(
            kind=kind,
            period=period,
            from_date=from_date,
            to_date=to_date,
            sale_type_id=sale_type_id,
            top_group=top_group,
            q=q,
        )
        return self._get(report_scope(kind), key)

    def save_dashboard(
        self,
        *,
        period: str = DEFAULT_DASHBOARD_PERIOD,
        from_date: date | None = None,
        to_date: date | None = None,
        content: str,
        model_id: str,
    ) -> AnalysisReportOut:
        key = dashboard_context_key(
            period=period,
            from_date=from_date,
            to_date=to_date,
        )
        return self._save(
            DASHBOARD_SCOPE,
            key,
            content=content,
            model_id=model_id,
        )

    def save_report(
        self,
        *,
        kind: ReportKind,
        period: str = "30_days",
        from_date: date | None = None,
        to_date: date | None = None,
        sale_type_id: int | None = None,
        top_group: TopGroup | None = None,
        q: str = "",
        content: str,
        model_id: str,
    ) -> AnalysisReportOut:
        key = report_context_key(
            kind=kind,
            period=period,
            from_date=from_date,
            to_date=to_date,
            sale_type_id=sale_type_id,
            top_group=top_group,
            q=q,
        )
        return self._save(
            report_scope(kind),
            key,
            content=content,
            model_id=model_id,
        )

    def delete_dashboard(
        self,
        *,
        period: str = DEFAULT_DASHBOARD_PERIOD,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> None:
        key = dashboard_context_key(
            period=period,
            from_date=from_date,
            to_date=to_date,
        )
        self._repo.delete(DASHBOARD_SCOPE, key)

    def delete_report(
        self,
        *,
        kind: ReportKind,
        period: str = "30_days",
        from_date: date | None = None,
        to_date: date | None = None,
        sale_type_id: int | None = None,
        top_group: TopGroup | None = None,
        q: str = "",
    ) -> None:
        key = report_context_key(
            kind=kind,
            period=period,
            from_date=from_date,
            to_date=to_date,
            sale_type_id=sale_type_id,
            top_group=top_group,
            q=q,
        )
        self._repo.delete(report_scope(kind), key)

    def _get(self, scope: str, context_key: str) -> AnalysisReportOut | None:
        row = self._repo.get(scope, context_key)
        return AnalysisReportOut.model_validate(row) if row is not None else None

    def _save(
        self,
        scope: str,
        context_key: str,
        *,
        content: str,
        model_id: str,
    ) -> AnalysisReportOut:
        row = self._repo.upsert(
            scope,
            context_key,
            content=content,
            model_id=model_id,
            generated_at=utcnow(),
        )
        return AnalysisReportOut.model_validate(row)


class AnalysisHistoryService:
    """Lists, reads, saves, and deletes named analysis history snapshots.

    Snapshot rows are scoped to one analysis section; saving creates a new row
    so the admin keeps earlier named reports alongside the latest-per-context
    cache. The caller owns the transaction.
    """

    def __init__(self, session: Session) -> None:
        self._repo = AnalysisHistoryRepository(session)

    def list(self, scope: AnalysisHistoryScope) -> list[AnalysisHistoryItemOut]:
        rows = self._repo.list_by_scope(scope)
        return [AnalysisHistoryItemOut.model_validate(row) for row in rows]

    def get(self, entry_id: int) -> AnalysisHistoryOut | None:
        row = self._repo.get(entry_id)
        return AnalysisHistoryOut.model_validate(row) if row is not None else None

    def save(self, payload: AnalysisHistoryCreateIn) -> AnalysisHistoryOut:
        now = utcnow()
        row = self._repo.create(
            scope=payload.scope,
            name=payload.name,
            content=payload.content,
            model_id=payload.model_id,
            generated_at=payload.generated_at or now,
            created_at=now,
        )
        return AnalysisHistoryOut.model_validate(row)

    def rename(self, entry_id: int, payload: AnalysisHistoryUpdateIn) -> AnalysisHistoryOut | None:
        row = self._repo.update_name(entry_id, payload.name)
        return AnalysisHistoryOut.model_validate(row) if row is not None else None

    def delete(self, entry_id: int) -> None:
        self._repo.delete(entry_id)
