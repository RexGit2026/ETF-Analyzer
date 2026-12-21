from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from backend.database import db_session
from backend.models import AlertRuleCreate, AlertRuleUpdate

router = APIRouter(prefix="/api/alerts", tags=["alerts"])


@router.get("/rules")
def list_rules() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT r.*, e.symbol AS etf_symbol, e.name AS etf_name
            FROM alert_rules r
            LEFT JOIN etfs e ON r.etf_id = e.id
            ORDER BY r.id ASC
            """
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["trigger_new_entry"] = bool(d["trigger_new_entry"])
            d["trigger_removed"] = bool(d["trigger_removed"])
            d["is_enabled"] = bool(d["is_enabled"])
            out.append(d)
        return out


@router.post("/rules", status_code=201)
def create_rule(body: AlertRuleCreate) -> dict[str, Any]:
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO alert_rules
                (name, etf_id, trigger_new_entry, trigger_removed, weight_delta_threshold_pct, shares_delta_threshold_pct, is_enabled)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                body.name.strip(),
                body.etf_id,
                1 if body.trigger_new_entry else 0,
                1 if body.trigger_removed else 0,
                body.weight_delta_threshold_pct,
                body.shares_delta_threshold_pct,
                1 if body.is_enabled else 0,
            ),
        )
        row = conn.execute("SELECT * FROM alert_rules WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


@router.put("/rules/{rule_id}")
def update_rule(rule_id: int, body: AlertRuleUpdate) -> dict[str, Any]:
    with db_session() as conn:
        if not conn.execute("SELECT 1 FROM alert_rules WHERE id = ?", (rule_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Alert rule not found")
        fields = []
        vals: list[Any] = []
        if body.name is not None:
            fields.append("name=?"); vals.append(body.name.strip())
        if body.etf_id is not None:
            fields.append("etf_id=?"); vals.append(body.etf_id if body.etf_id > 0 else None)
        if body.trigger_new_entry is not None:
            fields.append("trigger_new_entry=?"); vals.append(1 if body.trigger_new_entry else 0)
        if body.trigger_removed is not None:
            fields.append("trigger_removed=?"); vals.append(1 if body.trigger_removed else 0)
        if body.weight_delta_threshold_pct is not None:
            fields.append("weight_delta_threshold_pct=?"); vals.append(body.weight_delta_threshold_pct)
        if body.shares_delta_threshold_pct is not None:
            fields.append("shares_delta_threshold_pct=?"); vals.append(body.shares_delta_threshold_pct)
        if body.is_enabled is not None:
            fields.append("is_enabled=?"); vals.append(1 if body.is_enabled else 0)
        if fields:
            vals.append(rule_id)
            conn.execute(f"UPDATE alert_rules SET {', '.join(fields)} WHERE id=?", vals)
        row = conn.execute("SELECT * FROM alert_rules WHERE id = ?", (rule_id,)).fetchone()
        return dict(row)


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: int) -> dict[str, Any]:
    with db_session() as conn:
        conn.execute("DELETE FROM alert_rules WHERE id = ?", (rule_id,))
        return {"deleted": True}


@router.get("/events")
def list_events(unread_only: bool = False, limit: int = 100) -> dict[str, Any]:
    with db_session() as conn:
        sql = """
            SELECT ev.*, e.symbol AS etf_symbol, e.name AS etf_name
            FROM alert_events ev
            INNER JOIN etfs e ON ev.etf_id = e.id
        """
        if unread_only:
            sql += " WHERE ev.is_read = 0"
        sql += " ORDER BY ev.created_at DESC, ev.id DESC LIMIT ?"
        rows = conn.execute(sql, (min(max(limit, 1), 500),)).fetchall()
        unread = conn.execute("SELECT COUNT(*) AS cnt FROM alert_events WHERE is_read = 0").fetchone()["cnt"]
        events = []
        for r in rows:
            d = dict(r)
            d["is_read"] = bool(d["is_read"])
            events.append(d)
        return {"unread_count": int(unread), "events": events}


@router.post("/events/{event_id}/read")
def mark_read(event_id: int) -> dict[str, Any]:
    with db_session() as conn:
        conn.execute("UPDATE alert_events SET is_read = 1 WHERE id = ?", (event_id,))
        return {"ok": True}


@router.post("/events/read-all")
def mark_all_read() -> dict[str, Any]:
    with db_session() as conn:
        conn.execute("UPDATE alert_events SET is_read = 1 WHERE is_read = 0")
        return {"ok": True}
