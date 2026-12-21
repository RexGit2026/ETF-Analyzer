from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from backend.database import db_session
from backend.models import BackfillRequest, SyncRequest
from backend.services.sync_service import SYNC_STATUS, backfill_etf, run_sync, start_sync_in_background, sync_tw_market_catalog

router = APIRouter(prefix="/api/sync", tags=["sync"])


@router.post("/run")
def trigger_sync(body: SyncRequest) -> dict[str, Any]:
    if body.background:
        return start_sync_in_background(
            market=body.market,
            etf_ids=body.etf_ids,
            include_market_data=body.include_market_data,
            trigger_type="MANUAL",
        )
    return run_sync(
        market=body.market,
        etf_ids=body.etf_ids,
        include_market_data=body.include_market_data,
        trigger_type="MANUAL",
    )


@router.post("/backfill/{etf_id}")
def trigger_backfill(etf_id: int, body: BackfillRequest) -> dict[str, Any]:
    try:
        return backfill_etf(etf_id, periods=body.periods)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/tw-market-catalog")
def trigger_tw_market_catalog() -> dict[str, Any]:
    return sync_tw_market_catalog()


@router.get("/status")
def get_sync_status() -> dict[str, Any]:
    return dict(SYNC_STATUS)


@router.get("/logs")
def get_sync_logs(limit: int = 100) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM sync_logs ORDER BY id DESC LIMIT ?",
            (min(max(limit, 1), 500),),
        ).fetchall()
        return [dict(r) for r in rows]
