from __future__ import annotations

import io
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

from backend.database import db_session
from backend.models import DashboardExportRequest, PortfolioLookthroughRequest
from backend.services.analytics import compute_portfolio_lookthrough
from backend.services.export_service import (
    export_dashboard_xlsx,
    export_etf_csv,
    export_etf_xlsx,
    export_portfolio_xlsx,
)

router = APIRouter(prefix="/api/export", tags=["export"])


@router.get("/etf/{etf_id}")
def export_etf(
    etf_id: int,
    format: str = Query(default="xlsx", pattern="^(csv|xlsx)$"),
    from_date: str | None = None,
    to_date: str | None = None,
) -> StreamingResponse:
    with db_session() as conn:
        try:
            if format == "csv":
                filename, data = export_etf_csv(conn, etf_id, from_date=from_date, to_date=to_date)
                media = "text/csv; charset=utf-8"
            else:
                filename, data = export_etf_xlsx(conn, etf_id, from_date=from_date, to_date=to_date)
                media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    return StreamingResponse(
        io.BytesIO(data),
        media_type=media,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


@router.post("/portfolio")
def export_portfolio(body: PortfolioLookthroughRequest) -> StreamingResponse:
    with db_session() as conn:
        result = compute_portfolio_lookthrough(
            conn,
            [i.model_dump() for i in body.items],
            display_currency=body.display_currency,
            exclude_cash=body.exclude_cash,
        )
        filename, data = export_portfolio_xlsx(result)
    return StreamingResponse(
        io.BytesIO(data),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


@router.post("/dashboard")
def export_dashboard(body: DashboardExportRequest) -> StreamingResponse:
    filename, data = export_dashboard_xlsx(body.items, group_name=body.group_name)
    return StreamingResponse(
        io.BytesIO(data),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )
