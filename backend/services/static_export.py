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

        # Write leaderboard, resonance, alerts
        lb = compute_aum_flow_leaderboard(conn, market="ALL", lookback_days=30)
        (target / "aum_leaderboard.json").write_text(json.dumps(lb, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

        res_all = compute_resonance(conn, market="ALL", lookback_days=14)
        (target / "resonance.json").write_text(json.dumps(res_all, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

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

        # Write per-ETF data bundles for all ETFs with snapshots or metrics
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

        manifest = {
            "generated_at": now_iso(),
            "fx": {"pair": "USD/TWD", "rate": fx_rate, "rate_date": fx_date, "source": fx_source},
            "etf_count": len(enriched),
            "tracked_count": tracked_count,
            "exported_etf_files": exported_files,
        }
        (target / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return manifest
