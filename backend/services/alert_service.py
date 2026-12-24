from __future__ import annotations

import sqlite3

from backend.database import now_iso
from backend.services.analytics import compute_etf_diff


def evaluate_alerts_for_etf(conn: sqlite3.Connection, etf_id: int, from_date: str | None = None, to_date: str | None = None) -> int:
    """Evaluate enabled alert rules against the latest ETF snapshot diff and persist triggered alert events."""
    rules = conn.execute(
        "SELECT * FROM alert_rules WHERE is_enabled = 1 AND (etf_id IS NULL OR etf_id = ?)",
        (etf_id,),
    ).fetchall()
    if not rules:
        return 0

    diff = compute_etf_diff(conn, etf_id, from_date=from_date, to_date=to_date, exclude_cash=True)
    if not diff["has_comparison"]:
        return 0

    etf_symbol = diff["etf"]["symbol"]
    f_dt = diff["from_date"]
    t_dt = diff["to_date"]

    # Skip noisy alert floods when migrating from monthly MoneyDJ fallback (no shares) to a live daily source
    snap_srcs = {
        str(r["as_of_date"]): str(r["source_name"] or "")
        for r in conn.execute(
            "SELECT as_of_date, source_name FROM snapshots WHERE etf_id = ? AND as_of_date IN (?, ?)",
            (etf_id, f_dt, t_dt),
        ).fetchall()
    }
    daily_sources = {"wantgoo_daily", "yuanta_nuxt_daily", "ezmoney_official"}
    if snap_srcs.get(f_dt) == "moneydj_basic0007a" and snap_srcs.get(t_dt) in daily_sources:
        return 0

    created = 0
    ts = now_iso()

    for rule in rules:
        rid = int(rule["id"])
        w_thr = float(rule["weight_delta_threshold_pct"])
        q_thr = float(rule["shares_delta_threshold_pct"])

        for item in diff["items"]:
            event_type = None
            msg = ""
            st = item["status"]
            dw = float(item["delta_weight_pct"] or 0.0)
            dq_pct = item["delta_qty_pct"]

            if st == "NEW" and rule["trigger_new_entry"]:
                event_type = "NEW"
                msg = f"[{etf_symbol}] 新納入 {item['name']}（權重 {item['weight_to']:.2f}%）"
            elif st == "REMOVED" and rule["trigger_removed"]:
                event_type = "REMOVED"
                msg = f"[{etf_symbol}] 剔除 {item['name']}（原權重 {item['weight_from']:.2f}%）"
            elif w_thr > 0 and abs(dw) >= w_thr:
                event_type = "WEIGHT_SPIKE"
                sign = "+" if dw > 0 else ""
                msg = f"[{etf_symbol}] {item['name']} 權重變動 {sign}{dw:.2f}%（{item['weight_from']:.2f}% → {item['weight_to']:.2f}%）"
            elif q_thr > 0 and dq_pct is not None and abs(dq_pct) >= q_thr and st in ("INCREASED", "DECREASED", "ACTIVE_INCREASED", "ACTIVE_DECREASED"):
                event_type = "SHARES_SPIKE"
                sign = "+" if dq_pct > 0 else ""
                msg = f"[{etf_symbol}] {item['name']} 持股數變動 {sign}{dq_pct:.2f}%"

            if event_type:
                dup = conn.execute(
                    """
                    SELECT 1 FROM alert_events
                    WHERE rule_id=? AND etf_id=? AND from_date=? AND to_date=? AND constituent_key=? AND event_type=?
                    """,
                    (rid, etf_id, f_dt, t_dt, item["constituent_key"], event_type),
                ).fetchone()
                if dup:
                    continue
                conn.execute(
                    """
                    INSERT INTO alert_events
                        (rule_id, etf_id, from_date, to_date, constituent_key, constituent_name, event_type, weight_delta, shares_delta_pct, message, is_read, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                    """,
                    (rid, etf_id, f_dt, t_dt, item["constituent_key"], item["name"], event_type, dw, dq_pct, msg, ts),
                )
                created += 1
    return created
