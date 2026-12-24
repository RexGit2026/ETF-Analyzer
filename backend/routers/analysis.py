from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from backend.database import db_session
from backend.models import OverlapRequest
from backend.services.analytics import (
    compute_aum_attribution,
    compute_aum_flow_leaderboard,
    compute_breakdown,
    compute_constituent_history,
    compute_etf_diff,
    compute_overlap_matrix,
    compute_resonance,
    compute_reverse_lookup,
    get_etf_snapshot_dates,
)

router = APIRouter(prefix="/api/analysis", tags=["analysis"])


@router.get("/etf/{etf_id}/snapshots")
def get_snapshots(etf_id: int) -> list[dict[str, Any]]:
    with db_session() as conn:
        return get_etf_snapshot_dates(conn, etf_id)


@router.get("/etf/{etf_id}/diff")
def get_diff(
    etf_id: int,
    from_date: str | None = None,
    to_date: str | None = None,
    exclude_cash: bool = False,
) -> dict[str, Any]:
    with db_session() as conn:
        try:
            return compute_etf_diff(conn, etf_id, from_date=from_date, to_date=to_date, exclude_cash=exclude_cash)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))


@router.get("/etf/{etf_id}/aum-attribution")
def get_aum_attribution(
    etf_id: int,
    from_date: str | None = None,
    to_date: str | None = None,
) -> dict[str, Any]:
    with db_session() as conn:
        try:
            return compute_aum_attribution(conn, etf_id, from_date=from_date, to_date=to_date)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))


@router.get("/etf/{etf_id}/history")
def get_holding_history(
    etf_id: int,
    constituent_key: str = Query(..., min_length=1),
) -> dict[str, Any]:
    with db_session() as conn:
        return compute_constituent_history(conn, etf_id, constituent_key)


@router.get("/etf/{etf_id}/breakdown")
def get_breakdown(
    etf_id: int,
    as_of_date: str | None = None,
    compare_date: str | None = None,
) -> dict[str, Any]:
    with db_session() as conn:
        try:
            return compute_breakdown(conn, etf_id, as_of_date=as_of_date, compare_date=compare_date)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))


@router.get("/aum-leaderboard")
def get_aum_leaderboard(
    market: str = "ALL",
    lookback_days: int = Query(default=30, ge=1, le=3650),
) -> dict[str, Any]:
    with db_session() as conn:
        return compute_aum_flow_leaderboard(conn, market=market.upper(), lookback_days=lookback_days)


@router.post("/overlap")
def get_overlap(body: OverlapRequest) -> dict[str, Any]:
    with db_session() as conn:
        return compute_overlap_matrix(conn, body.etf_ids, exclude_cash=body.exclude_cash)


@router.get("/reverse-lookup")
def reverse_lookup(
    q: str = Query(default="", max_length=80),
    target_market: str = Query(default="AUTO", pattern="^(AUTO|TW|US|ALL)$"),
) -> dict[str, Any]:
    with db_session() as conn:
        return compute_reverse_lookup(conn, q, target_market=target_market.upper())


@router.get("/resonance")
def get_resonance(
    market: str = "ALL",
    lookback_days: int = Query(default=14, ge=1, le=365),
    symbols: str = Query(default=""),
    holding_type: str = Query(default="ALL", pattern="^(ALL|EQUITY|BOND)$"),
    min_etf_count: int = Query(default=1, ge=1, le=100),
    sort_by: str = Query(default="etf_count", pattern="^(etf_count|flow)$"),
    keyword: str = Query(default="", max_length=60),
) -> dict[str, Any]:
    etf_syms = [s.strip().upper() for s in symbols.split(",") if s.strip()] if symbols else None
    with db_session() as conn:
        return compute_resonance(
            conn,
            market=market.upper(),
            lookback_days=lookback_days,
            etf_symbols=etf_syms,
            holding_type=holding_type.upper(),
            min_etf_count=min_etf_count,
            sort_by=sort_by,
            keyword=keyword,
        )
