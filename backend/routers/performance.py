from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from backend.database import db_session
from backend.services.performance import get_performance_table, get_relative_performance

router = APIRouter(prefix="/api/performance", tags=["performance"])


class RelativeCompareRequest(BaseModel):
    benchmarks: list[str] = ["TAIEX", "SP500"]
    symbols: list[str] = []
    period: str = "1Y"
    start_date: str = ""
    end_date: str = ""


@router.get("/table")
def performance_table(
    scope: str = Query(default="default"),
    symbols: str = Query(default=""),
    force: bool = Query(default=False),
):
    sym_list = [s.strip() for s in symbols.split(",") if s.strip()] if symbols else None
    with db_session() as conn:
        try:
            return get_performance_table(conn, scope=scope, symbols=sym_list, force=force)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"績效資料取得失敗：{exc}")


@router.post("/compare")
def performance_compare(req: RelativeCompareRequest):
    with db_session() as conn:
        try:
            return get_relative_performance(
                conn,
                benchmarks=req.benchmarks,
                symbols=req.symbols,
                period=req.period,
                start_date=req.start_date,
                end_date=req.end_date,
            )
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"相對績效比較失敗：{exc}")
