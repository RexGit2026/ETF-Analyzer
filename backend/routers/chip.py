from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Header, HTTPException, Query, Response
from pydantic import BaseModel

from backend.database import db_session
from backend.services.chip_analysis import (
    DEFAULT_SYNC_BACKFILL_DAYS,
    build_chip_payload,
    build_chip_workbook_bytes,
    fetch_chip_dataset,
)

router = APIRouter(prefix="/api/chip", tags=["chip"])


def _resolve_etf(conn, etf_id: int | None, symbol: str | None) -> dict:
    row = None
    if etf_id is not None:
        row = conn.execute("SELECT * FROM etfs WHERE id = ?", (etf_id,)).fetchone()
    elif symbol:
        row = conn.execute("SELECT * FROM etfs WHERE UPPER(symbol) = ?", (symbol.strip().upper(),)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="找不到指定的 ETF")
    return dict(row)


class ChipBackfillRequest(BaseModel):
    etf_id: int | None = None
    symbol: str | None = None
    start: str = ""
    end: str = ""
    token: str = ""


class ChipExportRequest(BaseModel):
    etf_id: int | None = None
    symbol: str | None = None
    start: str = ""
    end: str = ""
    unit: str = "est_yi"
    visible_start_idx: int = 0
    visible_end_idx: int | None = None
    frvp_start_idx: int | None = None
    frvp_end_idx: int | None = None
    frvp_bins: int = 40
    token: str = ""


@router.get("/data")
def get_chip_data(
    etf_id: int | None = Query(default=None),
    symbol: str | None = Query(default=None),
    start: str = Query(default=""),
    end: str = Query(default=""),
    force: bool = Query(default=False),
    backfill_days: int = Query(default=DEFAULT_SYNC_BACKFILL_DAYS, ge=0, le=300),
    x_finmind_token: str | None = Header(default=None, alias="X-FinMind-Token"),
):
    with db_session() as conn:
        etf_row = _resolve_etf(conn, etf_id, symbol)
        try:
            ds = fetch_chip_dataset(
                conn,
                etf_row,
                start_date=start,
                end_date=end,
                token=(x_finmind_token or "").strip(),
                backfill_days=backfill_days,
                force=force,
            )
            return build_chip_payload(ds)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"籌碼資料取得失敗：{exc}")


@router.post("/backfill")
def backfill_chip_data(
    req: ChipBackfillRequest,
    x_finmind_token: str | None = Header(default=None, alias="X-FinMind-Token"),
):
    token = (x_finmind_token or req.token or "").strip()
    with db_session() as conn:
        etf_row = _resolve_etf(conn, req.etf_id, req.symbol)
        try:
            ds = fetch_chip_dataset(
                conn,
                etf_row,
                start_date=req.start,
                end_date=req.end,
                token=token,
                backfill_days=300,
                force=False,
                retry_empty_sbl=True,
            )
            return build_chip_payload(ds)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"補齊官方資料失敗：{exc}")


@router.post("/export-excel")
def export_chip_excel(
    req: ChipExportRequest,
    x_finmind_token: str | None = Header(default=None, alias="X-FinMind-Token"),
):
    unit = req.unit if req.unit in ("lots", "pct_vol", "est_yi") else "est_yi"
    bins = max(10, min(int(req.frvp_bins or 40), 100))
    token = (x_finmind_token or req.token or "").strip()
    with db_session() as conn:
        etf_row = _resolve_etf(conn, req.etf_id, req.symbol)
        try:
            ds = fetch_chip_dataset(
                conn,
                etf_row,
                start_date=req.start,
                end_date=req.end,
                token=token,
                backfill_days=0,
                force=False,
            )
            payload = build_chip_payload(
                ds,
                visible_start_idx=req.visible_start_idx,
                visible_end_idx=req.visible_end_idx,
                frvp_bins=bins,
                frvp_start_idx=req.frvp_start_idx,
                frvp_end_idx=req.frvp_end_idx,
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"匯出失敗：{exc}")

    xlsx_bytes = build_chip_workbook_bytes(payload, unit=unit, frvp_bins=bins)
    date_tag = str(payload["rows"][-1]["date"]).replace("-", "")
    fname = f"成交量籌碼分析_{payload['target']}_{payload['name']}_{date_tag}.xlsx"
    ascii_name = f"chip_analysis_{payload['target']}_{date_tag}.xlsx"
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(fname)}',
        },
    )
