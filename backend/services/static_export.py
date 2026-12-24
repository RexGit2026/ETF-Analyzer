from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from backend.database import db_session, now_iso
from backend.routers.etfs import _enrich_etf
from backend.services.analytics import (
    compute_aum_flow_leaderboard,
    compute_resonance,
    get_etf_snapshot_dates,
)
from backend.services.market_data import (
    get_effective_fx_rate,
    get_latest_price_map,
    get_stock_issued_shares_map,
)
from backend.services.watchlist_service import load_watchlists


def export_static_bundle(out_dir: Path | str, max_snapshots_per_etf: int = 20, db_path: Path | str | None = None) -> dict[str, Any]:
    """Export compact static JSON dataset so GitHub Pages can run full client-side analysis with zero backend."""
    target = Path(out_dir)
    etfs_dir = target / "etfs"
    etfs_dir.mkdir(parents=True, exist_ok=True)

    with db_session(db_path) as conn:
        fx_rate, fx_date, fx_source = get_effective_fx_rate(conn)
        price_map = get_latest_price_map(conn)
        issued_map = get_stock_issued_shares_map(conn)
        stock_shares_out: dict[str, dict[str, Any]] = {}

        rows = conn.execute(
            "SELECT * FROM etfs WHERE is_active = 1 ORDER BY track_holdings DESC, market ASC, asset_class ASC, symbol ASC"
        ).fetchall()
        enriched = [_enrich_etf(conn, r) for r in rows]
        tracked_count = sum(1 for e in enriched if e.get("track_holdings"))

        # Write enriched ETF catalog & watchlists
        (target / "etfs.json").write_text(json.dumps(enriched, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        (target / "watchlists.json").write_text(json.dumps(load_watchlists(), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

        # Write multi-window leaderboard, resonance, alerts
        lb_by_days: dict[str, Any] = {}
        for d_win in (1, 3, 5, 10, 30, 90):
            lb_by_days[str(d_win)] = compute_aum_flow_leaderboard(conn, market="ALL", lookback_days=d_win)
        lb_default = dict(lb_by_days["30"])
        lb_default["by_days"] = lb_by_days
        (target / "aum_leaderboard.json").write_text(json.dumps(lb_default, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

        res_by_days: dict[str, Any] = {}
        for d_win in (7, 14, 30, 90):
            res_by_days[str(d_win)] = compute_resonance(conn, market="ALL", lookback_days=d_win, limit=150)
        res_default = dict(res_by_days["14"])
        res_default["by_days"] = res_by_days
        (target / "resonance.json").write_text(json.dumps(res_default, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

        alert_rows = conn.execute(
            """
            SELECT ev.*, e.symbol AS etf_symbol, e.name AS etf_name
            FROM alert_events ev
            INNER JOIN etfs e ON ev.etf_id = e.id
            ORDER BY ev.created_at DESC, ev.id DESC
            LIMIT 150
            """
        ).fetchall()
        alerts_payload = {
            "unread_count": sum(1 for a in alert_rows if not a["is_read"]),
            "events": [{**dict(a), "is_read": bool(a["is_read"])} for a in alert_rows],
        }
        (target / "alerts.json").write_text(json.dumps(alerts_payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

        # Write per-ETF data bundles for all ETFs with snapshots or metrics + compact reverse lookup index
        reverse_items: list[dict[str, Any]] = []
        tw_dir_subset: dict[str, str] = {}
        dir_lookup: dict[str, str] = {}
        try:
            for dr in conn.execute("SELECT ticker, name FROM tw_stock_directory").fetchall():
                dir_lookup[str(dr["ticker"]).strip().upper()] = str(dr["name"])
        except Exception:
            pass

        exported_files = 0
        for e in enriched:
            eid = int(e["id"])
            snaps = get_etf_snapshot_dates(conn, eid)[:max_snapshots_per_etf]
            metrics_rows = conn.execute(
                """
                SELECT as_of_date, nav, market_price, shares_outstanding, unit_change, aum_native, premium_discount_pct, source
                FROM etf_daily_metrics
                WHERE etf_id = ?
                ORDER BY as_of_date ASC
                """,
                (eid,),
            ).fetchall()
            if not snaps and not metrics_rows:
                continue

            holdings_by_date: dict[str, list[dict[str, Any]]] = {}
            prices_subset: dict[str, list[Any]] = {}
            for s in snaps:
                dt = s["as_of_date"]
                hrows = conn.execute(
                    """
                    SELECT constituent_key, holding_type, ticker, isin_or_cusip, name,
                           shares, par_value, weight_pct, market_value, currency,
                           sector, country, coupon_rate, maturity_date, credit_rating
                    FROM holdings
                    WHERE etf_id = ? AND as_of_date = ?
                    ORDER BY weight_pct DESC
                    """,
                    (eid, dt),
                ).fetchall()
                hlist = []
                for hr in hrows:
                    hd = dict(hr)
                    hlist.append(hd)
                    ck = hd["constituent_key"]
                    if ck not in prices_subset and ck in price_map:
                        px, px_ccy = price_map[ck]
                        prices_subset[ck] = [px, px_ccy]
                    if hd.get("holding_type") == "EQUITY" and ck not in stock_shares_out:
                        tk_clean = str(hd.get("ticker") or "").strip().upper().split(" ")[0]
                        px_info = price_map.get(ck)
                        ish = issued_map.get(tk_clean) if tk_clean else None
                        if ish or px_info:
                            stock_shares_out[ck] = {
                                "ticker": tk_clean or None,
                                "name": hd.get("name"),
                                "issued_shares": ish,
                                "close_price": px_info[0] if px_info else None,
                                "currency": px_info[1] if px_info else (hd.get("currency") or "TWD"),
                            }
                holdings_by_date[dt] = hlist

            # Populate compact reverse_index.json with precomputed Weight Δ% and Qty Δ vs previous snapshot
            if snaps:
                latest_dt = snaps[0]["as_of_date"]
                prev_dt = snaps[1]["as_of_date"] if len(snaps) > 1 else None
                prev_by_ck: dict[str, dict[str, Any]] = {}
                if prev_dt:
                    for ph in holdings_by_date.get(prev_dt, []):
                        prev_by_ck[str(ph["constituent_key"])] = ph
                etf_aum = e.get("latest_aum_native") or (float(metrics_rows[-1]["aum_native"]) if metrics_rows and metrics_rows[-1]["aum_native"] else None)
                for hd in holdings_by_date.get(latest_dt, []):
                    ht = str(hd.get("holding_type") or "")
                    if ht in ("CASH", "DERIVATIVE"):
                        continue
                    ck = str(hd["constituent_key"])
                    prev_h = prev_by_ck.get(ck)
                    w_to = float(hd.get("weight_pct") or 0.0)
                    w_from = float(prev_h["weight_pct"]) if prev_h and prev_h.get("weight_pct") is not None else None
                    q_to = hd.get("par_value") if ht == "BOND" and hd.get("par_value") is not None else hd.get("shares")
                    if q_to is None and hd.get("par_value") is not None:
                        q_to = hd.get("par_value")
                    q_from = None
                    if prev_h:
                        q_from = prev_h.get("par_value") if ht == "BOND" and prev_h.get("par_value") is not None else prev_h.get("shares")
                        if q_from is None and prev_h.get("par_value") is not None:
                            q_from = prev_h.get("par_value")
                    tk_raw = str(hd.get("ticker") or "").strip()
                    tk_clean = tk_raw.upper().split(" ")[0]
                    if tk_clean and tk_clean in dir_lookup and tk_clean not in tw_dir_subset:
                        tw_dir_subset[tk_clean] = dir_lookup[tk_clean]
                    reverse_items.append({
                        "eid": eid,
                        "sym": e["symbol"],
                        "enm": e["name"],
                        "emk": e["market"],
                        "ec": e["currency"],
                        "aum": etf_aum,
                        "dt": latest_dt,
                        "pdt": prev_dt,
                        "ck": ck,
                        "tk": tk_raw or None,
                        "nm": hd.get("name"),
                        "ht": ht,
                        "ic": hd.get("isin_or_cusip"),
                        "w": round(w_to, 4),
                        "dw": round(w_to - w_from, 4) if w_from is not None else None,
                        "q": q_to,
                        "dq": round(float(q_to) - float(q_from), 4) if (q_to is not None and q_from is not None) else None,
                        "mv": hd.get("market_value"),
                    })

            etf_bundle = {
                "etf": e,
                "snapshots": snaps,
                "holdings_by_date": holdings_by_date,
                "metrics": [dict(m) for m in metrics_rows],
                "prices": prices_subset,
            }
            (etfs_dir / f"{eid}.json").write_text(
                json.dumps(etf_bundle, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8",
            )
            exported_files += 1

        (target / "stock_shares.json").write_text(
            json.dumps(stock_shares_out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
        )
        (target / "reverse_index.json").write_text(
            json.dumps({"tw_dir": tw_dir_subset, "items": reverse_items}, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )

        manifest = {
            "generated_at": now_iso(),
            "fx": {"pair": "USD/TWD", "rate": fx_rate, "rate_date": fx_date, "source": fx_source},
            "etf_count": len(enriched),
            "tracked_count": tracked_count,
            "exported_etf_files": exported_files,
        }
        (target / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return manifest
