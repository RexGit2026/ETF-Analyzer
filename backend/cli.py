from __future__ import annotations

import argparse
import json
import sys

from backend.database import db_session, init_db
from backend.services.static_export import export_static_bundle
from backend.services.sync_service import backfill_etf, run_sync, sync_tw_market_catalog


def main() -> int:
    parser = argparse.ArgumentParser(description="Taiwan & US ETF Holdings Analyzer CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_sync = sub.add_parser("sync", help="Sync latest ETF holdings, AUM metrics, prices and FX")
    p_sync.add_argument("--market", choices=["ALL", "TW", "US"], default="ALL")
    p_sync.add_argument("--symbols", nargs="*", help="Optional list of ETF symbols to sync")
    p_sync.add_argument("--no-market-data", action="store_true")

    sub.add_parser("sync-tw-market", help="Sync daily NAV, shares outstanding & AUM for ALL ~366 TW ETFs")

    p_exp = sub.add_parser("export-static", help="Export static JSON bundle for GitHub Pages")
    p_exp.add_argument("--out", default="frontend/public/static-data")
    p_exp.add_argument("--max-snapshots", type=int, default=30)

    p_bf = sub.add_parser("backfill", help="Backfill historical snapshots for an ETF")
    p_bf.add_argument("--symbol", required=True)
    p_bf.add_argument("--periods", type=int, default=3)

    sub.add_parser("status", help="Show watchlist and snapshot counts")

    args = parser.parse_args()
    init_db()

    if args.command == "sync":
        etf_ids = None
        if args.symbols:
            syms = [s.strip().upper() for s in args.symbols]
            with db_session() as conn:
                placeholders = ",".join("?" for _ in syms)
                rows = conn.execute(f"SELECT id FROM etfs WHERE symbol IN ({placeholders})", syms).fetchall()
                etf_ids = [int(r["id"]) for r in rows]
        res = run_sync(
            market=args.market,
            etf_ids=etf_ids,
            include_market_data=not args.no_market_data,
            trigger_type="CLI",
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("error_count", 0) == 0 else 1

    if args.command == "sync-tw-market":
        res = sync_tw_market_catalog()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.command == "export-static":
        res = export_static_bundle(args.out, max_snapshots_per_etf=args.max_snapshots)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.command == "backfill":
        sym = args.symbol.strip().upper()
        with db_session() as conn:
            row = conn.execute("SELECT id FROM etfs WHERE symbol = ?", (sym,)).fetchone()
            if not row:
                print(f"ETF {sym} not found", file=sys.stderr)
                return 1
            eid = int(row["id"])
        res = backfill_etf(eid, periods=args.periods)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.command == "status":
        with db_session() as conn:
            rows = conn.execute(
                """
                SELECT e.symbol, e.market, e.asset_class, e.track_holdings, COUNT(DISTINCT s.id) AS snaps,
                       MAX(s.as_of_date) AS latest_date, COUNT(DISTINCT m.id) AS metrics
                FROM etfs e
                LEFT JOIN snapshots s ON e.id = s.etf_id
                LEFT JOIN etf_daily_metrics m ON e.id = m.etf_id
                WHERE e.track_holdings = 1
                GROUP BY e.id
                ORDER BY e.market, e.asset_class, e.symbol
                """
            ).fetchall()
            total_all = conn.execute("SELECT COUNT(*) FROM etfs").fetchone()[0]
            total_m = conn.execute("SELECT COUNT(*) FROM etf_daily_metrics").fetchone()[0]
            print(f"=== Tracked Holdings ETFs ({len(rows)}) | Full Catalog ({total_all}) | Daily Metric Rows ({total_m}) ===")
            for r in rows:
                print(f"{r['market']} {r['asset_class']:6s} {r['symbol']:7s} | snaps={r['snaps']:2d} metrics={r['metrics']:2d} latest={r['latest_date'] or '-'}")
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
