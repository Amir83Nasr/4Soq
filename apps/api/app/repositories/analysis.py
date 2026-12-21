"""AI analysis report repositories — direct queries only."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session, defer

from app.models.analysis import AnalysisHistory, AnalysisReport, ProductAnalysisReport


class ProductAnalysisReportRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, product_id: int) -> ProductAnalysisReport | None:
        return self._session.get(ProductAnalysisReport, product_id)

    def upsert(
        self,
        product_id: int,
        *,
        content: str,
        model_id: str,
        generated_at: datetime,
    ) -> ProductAnalysisReport:
        row = self.get(product_id)
        if row is None:
            row = ProductAnalysisReport(
                product_id=product_id,
                content=content,
                model_id=model_id,
                generated_at=generated_at,
            )
            self._session.add(row)
        else:
            row.content = content
            row.model_id = model_id
            row.generated_at = generated_at
        self._session.flush()
        return row

    def delete(self, product_id: int) -> bool:
        row = self.get(product_id)
        if row is None:
            return False
        self._session.delete(row)
        self._session.flush()
        return True

    def count(self) -> int:
        return int(
            self._session.execute(
                select(func.count()).select_from(ProductAnalysisReport)
            ).scalar_one()
        )


class AnalysisReportRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, scope: str, context_key: str) -> AnalysisReport | None:
        return self._session.get(AnalysisReport, (scope, context_key))

    def delete(self, scope: str, context_key: str) -> bool:
        row = self.get(scope, context_key)
        if row is None:
            return False
        self._session.delete(row)
        self._session.flush()
        return True

    def upsert(
        self,
        scope: str,
        context_key: str,
        *,
        content: str,
        model_id: str,
        generated_at: datetime,
    ) -> AnalysisReport:
        row = self.get(scope, context_key)
        if row is None:
            row = AnalysisReport(
                scope=scope,
                context_key=context_key,
                content=content,
                model_id=model_id,
                generated_at=generated_at,
            )
            self._session.add(row)
        else:
            row.content = content
            row.model_id = model_id
            row.generated_at = generated_at
        self._session.flush()
        return row

    def list_latest_summaries(self, *, limit: int = 10) -> list[AnalysisReport]:
        """Most recent saved analysis metadata per context (content deferred)."""
        return list(
            self._session.execute(
                select(AnalysisReport)
                .options(defer(AnalysisReport.content))
                .order_by(AnalysisReport.generated_at.desc())
                .limit(max(limit, 1))
            ).scalars()
        )


class AnalysisHistoryRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def list_by_scope(self, scope: str, *, limit: int = 100) -> list[AnalysisHistory]:
        return list(
            self._session.execute(
                select(AnalysisHistory)
                .options(defer(AnalysisHistory.content))
                .where(AnalysisHistory.scope == scope)
                .order_by(
                    AnalysisHistory.created_at.desc(),
                    AnalysisHistory.id.desc(),
                )
                .limit(limit)
            ).scalars()
        )

    def get(self, entry_id: int) -> AnalysisHistory | None:
        return self._session.get(AnalysisHistory, entry_id)

    def create(
        self,
        *,
        scope: str,
        name: str,
        content: str,
        model_id: str,
        generated_at: datetime,
        created_at: datetime,
    ) -> AnalysisHistory:
        row = AnalysisHistory(
            scope=scope,
            name=name,
            content=content,
            model_id=model_id,
            generated_at=generated_at,
            created_at=created_at,
        )
        self._session.add(row)
        self._session.flush()
        return row

    def update_name(self, entry_id: int, name: str) -> AnalysisHistory | None:
        row = self.get(entry_id)
        if row is None:
            return None
        row.name = name
        self._session.flush()
        return row

    def delete(self, entry_id: int) -> bool:
        row = self.get(entry_id)
        if row is None:
            return False
        self._session.delete(row)
        self._session.flush()
        return True

    def count_by_scope(self) -> dict[str, int]:
        rows = self._session.execute(
            select(AnalysisHistory.scope, func.count())
            .select_from(AnalysisHistory)
            .group_by(AnalysisHistory.scope)
        ).all()
        return {str(scope): int(count) for scope, count in rows}
