from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from backend.adapters.csv_importer import parse_uploaded_file
from backend.database import db_session, now_iso
from backend.models import EtfCreate, EtfUpdate
from backend.services.alert_service import evaluate_alerts_for_etf
from backend.services.sync_service import save_snapshot

router = APIRouter(prefix="/api/etfs", tags=["etfs"])


def _is_futures_or_leveraged(symbol: str, name: str) -> bool:
    sym = str(symbol or "").upper()
    nm = str(name or "")
    if sym.endswith(("L", "R", "U")):
        return True
    return any(k in nm for k in ("正2", "反1", "反2", "期貨", "原油", "黃金", "白銀", "黃豆", "銅", "日圓"))


def _enrich_etf(conn: Any, row: Any) -> dict[str, Any]:
    d = dict(row)
    eid = int(d["id"])
    try:
        d["adapter_config"] = json.loads(d.pop("adapter_config_json", "{}"))
    except Exception:
        d["adapter_config"] = {}
    d["is_active"] = bool(d["is_active"])
    d["track_holdings"] = bool(d.get("track_holdings", 1))
    d["is_futures_or_leveraged"] = _is_futures_or_leveraged(d["symbol"], d["name"])

    snaps = conn.execute(
        """
        SELECT as_of_date, source_name, total_holdings, aum_native, nav_native
        FROM snapshots
        WHERE etf_id = ? AND status IN ('OK', 'PARTIAL')
        ORDER BY as_of_date DESC
        LIMIT 2
        """,
        (eid,),
    ).fetchall()
    cnt_row = conn.execute("SELECT COUNT(*) AS cnt FROM snapshots WHERE etf_id = ?", (eid,)).fetchone()
    d["snapshot_count"] = int(cnt_row["cnt"])
    d["latest_date"] = snaps[0]["as_of_date"] if snaps else None
    d["previous_date"] = snaps[1]["as_of_date"] if len(snaps) > 1 else None
    d["total_holdings"] = snaps[0]["total_holdings"] if snaps else None
    d["source_name"] = snaps[0]["source_name"] if snaps else None

    metrics = conn.execute(
        """
        SELECT as_of_date, nav, shares_outstanding, unit_change, aum_native, premium_discount_pct
        FROM etf_daily_metrics
        WHERE etf_id = ?
        ORDER BY as_of_date DESC
        LIMIT 2
        """,
        (eid,),
    ).fetchall()
    mcnt = conn.execute("SELECT COUNT(*) AS cnt FROM etf_daily_metrics WHERE etf_id = ?", (eid,)).fetchone()
    d["metrics_count"] = int(mcnt["cnt"])
    if metrics:
        m0 = metrics[0]
        d["latest_metrics_date"] = m0["as_of_date"]
        d["latest_nav"] = m0["nav"]
        d["latest_shares_outstanding"] = m0["shares_outstanding"]
        d["latest_unit_change"] = m0["unit_change"]
        d["latest_aum_native"] = m0["aum_native"] or (snaps[0]["aum_native"] if snaps else None)
        d["latest_premium_discount_pct"] = m0["premium_discount_pct"]
        if len(metrics) > 1 and m0["shares_outstanding"] and metrics[1]["shares_outstanding"] and m0["nav"]:
            d["latest_daily_flow_native"] = round((float(m0["shares_outstanding"]) - float(metrics[1]["shares_outstanding"])) * float(m0["nav"]), 2)
        elif m0["unit_change"] is not None and m0["nav"]:
            d["latest_daily_flow_native"] = round(float(m0["unit_change"]) * float(m0["nav"]), 2)
        else:
            d["latest_daily_flow_native"] = None
    else:
        d["latest_metrics_date"] = None
        d["latest_nav"] = snaps[0]["nav_native"] if snaps else None
        d["latest_shares_outstanding"] = None
        d["latest_unit_change"] = None
        d["latest_aum_native"] = snaps[0]["aum_native"] if snaps else None
        d["latest_premium_discount_pct"] = None
        d["latest_daily_flow_native"] = None
    return d


@router.get("")
def list_etfs(
    market: str | None = None,
    asset_class: str | None = None,
    include_inactive: bool = False,
    tracked_only: bool = True,
) -> list[dict[str, Any]]:
    with db_session() as conn:
        sql = "SELECT * FROM etfs WHERE 1=1"
        params: list[Any] = []
        if not include_inactive:
            sql += " AND is_active = 1"
        if tracked_only:
            sql += " AND track_holdings = 1"
        if market in ("TW", "US"):
            sql += " AND market = ?"
            params.append(market)
        if asset_class in ("EQUITY", "BOND", "MULTI"):
            sql += " AND asset_class = ?"
            params.append(asset_class)
        sql += " ORDER BY track_holdings DESC, market ASC, asset_class ASC, symbol ASC"
        rows = conn.execute(sql, params).fetchall()
        return [_enrich_etf(conn, r) for r in rows]


@router.post("", status_code=201)
def create_etf(body: EtfCreate) -> dict[str, Any]:
    sym = body.symbol.strip().upper()
    ccy = (body.currency or ("TWD" if body.market == "TW" else "USD")).upper()
    adapter_key = body.adapter_key
    if adapter_key == "auto":
        adapter_key = "tw_moneydj" if body.market == "TW" else "us_sec_nport"

    with db_session() as conn:
        existing = conn.execute("SELECT id FROM etfs WHERE symbol = ?", (sym,)).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail=f"ETF {sym} 已存在追蹤清單中")
        cur = conn.execute(
            """
            INSERT INTO etfs
                (symbol, market, asset_class, name, issuer, currency, adapter_key, adapter_config_json, update_cadence, is_active, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                sym,
                body.market,
                body.asset_class,
                body.name.strip(),
                body.issuer.strip(),
                ccy,
                adapter_key,
                json.dumps(body.adapter_config, ensure_ascii=False),
                body.update_cadence,
                now_iso(),
            ),
        )
        row = conn.execute("SELECT * FROM etfs WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _enrich_etf(conn, row)


@router.patch("/{etf_id}")
def update_etf(etf_id: int, body: EtfUpdate) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM etfs WHERE id = ?", (etf_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="ETF not found")
        fields = []
        vals: list[Any] = []
        if body.name is not None:
            fields.append("name=?"); vals.append(body.name.strip())
        if body.issuer is not None:
            fields.append("issuer=?"); vals.append(body.issuer.strip())
        if body.asset_class is not None:
            fields.append("asset_class=?"); vals.append(body.asset_class)
        if body.adapter_key is not None:
            fields.append("adapter_key=?"); vals.append(body.adapter_key)
        if body.adapter_config is not None:
            fields.append("adapter_config_json=?"); vals.append(json.dumps(body.adapter_config, ensure_ascii=False))
        if body.update_cadence is not None:
            fields.append("update_cadence=?"); vals.append(body.update_cadence)
        if body.is_active is not None:
            fields.append("is_active=?"); vals.append(1 if body.is_active else 0)
        if body.track_holdings is not None:
            fields.append("track_holdings=?"); vals.append(1 if body.track_holdings else 0)
        if fields:
            vals.append(etf_id)
            conn.execute(f"UPDATE etfs SET {', '.join(fields)} WHERE id=?", vals)
        updated = conn.execute("SELECT * FROM etfs WHERE id = ?", (etf_id,)).fetchone()
        return _enrich_etf(conn, updated)


@router.delete("/{etf_id}")
def delete_etf(etf_id: int) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT symbol FROM etfs WHERE id = ?", (etf_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="ETF not found")
        conn.execute("DELETE FROM etfs WHERE id = ?", (etf_id,))
        return {"deleted": True, "symbol": row["symbol"]}


@router.post("/{etf_id}/import")
async def import_holdings_file(
    etf_id: int,
    file: UploadFile = File(...),
    as_of_date: str | None = Form(default=None),
) -> dict[str, Any]:
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="上傳檔案為空")

    with db_session() as conn:
        etf = conn.execute("SELECT * FROM etfs WHERE id = ?", (etf_id,)).fetchone()
        if not etf:
            raise HTTPException(status_code=404, detail="ETF not found")
        try:
            snap = parse_uploaded_file(content, file.filename or "upload.csv", dict(etf), as_of_date_override=as_of_date)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        saved = save_snapshot(conn, etf_id, snap)
        alerts = evaluate_alerts_for_etf(conn, etf_id)
        return {
            "symbol": etf["symbol"],
            "as_of_date": snap.as_of_date,
            "rows_saved": saved,
            "total_weight_pct": snap.total_weight_pct,
            "alerts_created": alerts,
            "source": snap.source_name,
        }
