"""Report handlers — sales and purchase invoice reports."""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_db_readonly, require_user
from app.api.openapi import UNAUTHORIZED, VALIDATION_ERROR
from app.core.top_groups import TopGroup
from app.models import Admin
from app.schemas import ReportKind, ReportOut, ReportView
from app.services import ReportService
from app.services.cardex import CardexRangeError

router = APIRouter(tags=["Reports"], responses={401: UNAUTHORIZED})


@router.get(
    "/reports/{kind}",
    response_model=ReportOut,
    summary="Sales or purchase invoice report",
    description=(
        "Invoice report for one window (presets or a custom range of at most 90 "
        "days). `kind=sale` supports `sale_type_id`; `kind=purchase` ignores it. "
        "`top_group` keeps only invoice lines whose product belongs to that catalog "
        "section; totals then cover those lines. "
        "`view=invoice` returns invoice headers with product lines, `view=product` "
        "aggregates the same lines per product. `breakdown` splits the scanned "
        "line amounts by catalog category and sale/purchase model. Amounts are "
        "integer Toman. "
        "`partial` is true when the detail scan hit its cap; totals stay "
        "header-based unless `top_group` restricts the report to scanned lines. "
        "Search matches invoice number, counterparty, sale type, "
        "product name, and SKU."
    ),
    responses={422: VALIDATION_ERROR},
)
def get_report(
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
    view: ReportView = Query(default="invoice"),  # noqa: B008
    _user: Admin = Depends(require_user),  # noqa: B008
    session: Session = Depends(get_db_readonly),  # noqa: B008
) -> ReportOut:
    try:
        return ReportService(session).get(
            kind=kind,
            period=period,
            from_date=from_date,
            to_date=to_date,
            sale_type_id=sale_type_id,
            top_group=top_group,
            q=q,
            view=view,
        )
    except CardexRangeError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from None
