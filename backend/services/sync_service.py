from __future__ import annotations

import logging
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from backend.adapters.base import SnapshotResult
from backend.adapters.registry import fetch_historical_with_fallback, fetch_latest_with_fallback
from backend.adapters.tw_metrics import fetch_tw_all_etf_catalog, fetch_tw_all_etf_metrics
from backend.database import db_session, get_settings_map, now_iso
from backend.services.alert_service import evaluate_alerts_for_etf
from backend.services.market_data import (
    load_tw_name_to_ticker_map,
    normalize_tw_stock_name,
    repair_tw_holding_tickers,
    sync_fx_rate,
    sync_tw_prices,
    sync_us_prices_and_metrics,
    upsert_etf_metric,
)

logger = logging.getLogger(__name__)

_sync_lock = threading.Lock()
_db_write_lock = threading.Lock()
_status_lock = threading.Lock()
SYNC_WORKERS = 4
SYNC_STATUS: dict[str, Any] = {
    "running": False,
    "started_at": None,
    "finished_at": None,
    "current_symbol": None,
    "completed": 0,
    "total": 0,
    "results": [],
    "last_error": None,
}


def save_snapshot(
    conn: sqlite3.Connection,
    etf_id: int,
    snap: SnapshotResult,
    tw_name_map: dict[str, str] | None = None,
) -> int:
    """Persist a SnapshotResult into snapshots, holdings and optional etf_daily_metrics."""
    ts = now_iso()
    total_w = snap.total_weight_pct
    aum = snap.aum_native or (snap.metrics.aum_native if snap.metrics else None)
    nav = snap.nav_native or (snap.metrics.nav if snap.metrics else None)

    etf_meta = conn.execute("SELECT market FROM etfs WHERE id=?", (etf_id,)).fetchone()
    is_tw = bool(etf_meta and etf_meta["market"] == "TW")
    need_name_map = is_tw and any(h.holding_type == "EQUITY" and not h.ticker for h in snap.holdings)
    if need_name_map and tw_name_map is None:
        tw_name_map = load_tw_name_to_ticker_map(conn)
    lookup_map = tw_name_map or {}

    resolved_holdings = []
    for h in snap.holdings:
        ticker = h.ticker
        ckey = h.constituent_key
        if is_tw and h.holding_type == "EQUITY" and not ticker:
            code = lookup_map.get(normalize_tw_stock_name(h.name))
            if code:
                ticker = code
                ckey = f"TW:{code}"
        resolved_holdings.append((h, ticker, ckey))

    conn.execute(
        """
        INSERT INTO snapshots
            (etf_id, as_of_date, fetched_at, source_name, total_holdings, total_weight_pct, aum_native, nav_native, status, error_message)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(etf_id, as_of_date) DO UPDATE SET
            fetched_at=excluded.fetched_at,
            source_name=excluded.source_name,
            total_holdings=excluded.total_holdings,
            total_weight_pct=excluded.total_weight_pct,
            aum_native=COALESCE(excluded.aum_native, snapshots.aum_native),
            nav_native=COALESCE(excluded.nav_native, snapshots.nav_native),
            status=excluded.status,
            error_message=excluded.error_message
        """,
        (etf_id, snap.as_of_date, ts, snap.source_name, len(resolved_holdings), total_w, aum, nav, snap.status, snap.error_message),
    )
    snap_id = int(
        conn.execute("SELECT id FROM snapshots WHERE etf_id=? AND as_of_date=?", (etf_id, snap.as_of_date)).fetchone()["id"]
    )
    conn.execute("DELETE FROM holdings WHERE snapshot_id=?", (snap_id,))
    conn.executemany(
        """
        INSERT INTO holdings
            (snapshot_id, etf_id, as_of_date, constituent_key, holding_type, ticker, isin_or_cusip, name,
             shares, par_value, weight_pct, market_value, currency, sector, country, coupon_rate, maturity_date, credit_rating)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                snap_id,
                etf_id,
                snap.as_of_date,
                ckey,
                h.holding_type,
                ticker,
                h.isin_or_cusip,
                h.name,
                h.shares,
                h.par_value,
                h.weight_pct,
                h.market_value,
                h.currency,
                h.sector,
                h.country,
                h.coupon_rate,
                h.maturity_date,
                h.credit_rating,
            )
            for h, ticker, ckey in resolved_holdings
        ],
    )
    if snap.metrics:
        upsert_etf_metric(conn, etf_id, snap.metrics)
    return len(resolved_holdings)


def _log_sync(
    conn: sqlite3.Connection,
    started_at: str,
    trigger_type: str,
    etf_symbol: str,
    source_used: str | None,
    status: str,
    rows_saved: int,
    message: str = "",
) -> None:
    conn.execute(
        """
        INSERT INTO sync_logs (started_at, finished_at, trigger_type, etf_symbol, source_used, status, rows_saved, message)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (started_at, now_iso(), trigger_type, etf_symbol, source_used or "", status, rows_saved, message[:1000]),
    )


def run_sync(
    market: str = "ALL",
    etf_ids: list[int] | None = None,
    include_market_data: bool = True,
    trigger_type: str = "MANUAL",
) -> dict[str, Any]:
    if not _sync_lock.acquire(blocking=False):
        return {"started": False, "message": "同步作業已在進行中，請稍候。"}

    try:
        started_all = now_iso()
        SYNC_STATUS.update(
            {
                "running": True,
                "started_at": started_all,
                "finished_at": None,
                "current_symbol": None,
                "completed": 0,
                "total": 0,
                "results": [],
                "last_error": None,
            }
        )

        with db_session() as conn:
            settings = get_settings_map(conn)
            sql = "SELECT * FROM etfs WHERE is_active = 1"
            params: list[Any] = []
            if etf_ids:
                placeholders = ",".join("?" for _ in etf_ids)
                sql += f" AND id IN ({placeholders})"
                params.extend(etf_ids)
            else:
                sql += " AND track_holdings = 1"
                if market in ("TW", "US"):
                    sql += " AND market = ?"
                    params.append(market)
            etf_rows = [dict(r) for r in conn.execute(sql, params).fetchall()]

        SYNC_STATUS["total"] = len(etf_rows)
        has_tw = any(e["market"] == "TW" for e in etf_rows)
        has_us = any(e["market"] == "US" for e in etf_rows)

        # 1) Bulk fetch TW official metrics + ensure TW stock name->ticker directory exists before saving MoneyDJ rows
        tw_metrics_map = {}
        cached_tw_name_map: dict[str, str] | None = None
        if has_tw:
            SYNC_STATUS["current_symbol"] = "TWSE_ETF_METRICS"
            try:
                tw_metrics_map = fetch_tw_all_etf_metrics()
                with db_session() as conn:
                    all_tw = conn.execute("SELECT id, symbol FROM etfs WHERE market = 'TW' AND is_active = 1").fetchall()
                    for e in all_tw:
                        if e["symbol"] in tw_metrics_map:
                            upsert_etf_metric(conn, int(e["id"]), tw_metrics_map[e["symbol"]])
                    dir_cnt = conn.execute("SELECT COUNT(*) FROM tw_stock_directory").fetchone()[0]
                    if dir_cnt < 100:
                        sync_tw_prices(conn)
                    cached_tw_name_map = load_tw_name_to_ticker_map(conn)
            except Exception as exc:
                logger.warning("Bulk TW ETF metrics fetch failed: %s", exc)

        # 2) Fetch holdings concurrently per ETF with multi-tier fallback
        results: list[dict[str, Any]] = []
        us_holding_tickers: list[str] = []
        completed_cnt = 0

        def _sync_single(etf: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
            sym = etf["symbol"]
            eid = int(etf["id"])
            t_start = now_iso()
            tickers_found: list[str] = []
            try:
                snap, trace = fetch_latest_with_fallback(etf, settings)
                if etf["market"] == "TW" and sym in tw_metrics_map:
                    m = tw_metrics_map[sym]
                    if snap.aum_native is None:
                        snap.aum_native = m.aum_native
                    if snap.nav_native is None:
                        snap.nav_native = m.nav

                with _db_write_lock:
                    with db_session() as conn:
                        rows_saved = save_snapshot(conn, eid, snap, tw_name_map=cached_tw_name_map)
                        alerts_created = evaluate_alerts_for_etf(conn, eid)
                        msg = f"date={snap.as_of_date}, alerts={alerts_created}"
                        if trace:
                            msg += f" | fallback_from: {'; '.join(trace)}"
                        _log_sync(conn, t_start, trigger_type, sym, snap.source_name, "OK", rows_saved, msg)

                if etf["market"] == "US":
                    for h in snap.holdings[:40]:
                        if h.holding_type == "EQUITY" and h.ticker:
                            tickers_found.append(h.ticker)

                return {
                    "symbol": sym,
                    "status": "OK",
                    "as_of_date": snap.as_of_date,
                    "source": snap.source_name,
                    "rows": rows_saved,
                    "alerts": alerts_created,
                }, tickers_found
            except Exception as exc:
                err_msg = str(exc)
                # Leveraged / inverse / commodity / futures ETFs often have no equity/bond table on free portals
                is_expected_empty = (
                    etf["market"] == "TW"
                    and (
                        sym.endswith(("L", "R", "U"))
                        or any(k in str(etf.get("name", "")) for k in ("正2", "反1", "反2", "原油", "黃金", "白銀", "黃豆", "銅", "期貨"))
                    )
                    and ("no holdings" in err_msg.lower() or "0 holdings" in err_msg.lower() or "returned no" in err_msg.lower())
                )
                status_label = "SKIPPED" if is_expected_empty else "ERROR"
                logger.info("Sync %s for %s: %s", status_label, sym, err_msg)
                with _db_write_lock:
                    with db_session() as conn:
                        _log_sync(conn, t_start, trigger_type, sym, None, status_label, 0, err_msg)
                return {"symbol": sym, "status": status_label, "error": err_msg}, tickers_found

        worker_count = min(SYNC_WORKERS, max(1, len(etf_rows)))
        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            futures = {pool.submit(_sync_single, etf): etf["symbol"] for etf in etf_rows}
            for fut in as_completed(futures):
                sym_done = futures[fut]
                item_res, t_found = fut.result()
                with _status_lock:
                    completed_cnt += 1
                    results.append(item_res)
                    us_holding_tickers.extend(t_found)
                    SYNC_STATUS["current_symbol"] = sym_done
                    SYNC_STATUS["completed"] = completed_cnt
                    SYNC_STATUS["results"] = list(results)

        # 3) Market data: FX rate, TWSE/TPEx prices, US yfinance prices & metrics
        if include_market_data:
            with db_session() as conn:
                SYNC_STATUS["current_symbol"] = "FX_AND_PRICES"
                fx = sync_fx_rate(conn)
                tw_px = sync_tw_prices(conn) if has_tw else 0
                us_px, us_m = sync_us_prices_and_metrics(
                    conn,
                    [e for e in etf_rows if e["market"] == "US"],
                    us_holding_tickers,
                ) if has_us else (0, 0)
                _log_sync(
                    conn,
                    started_all,
                    trigger_type,
                    "MARKET_DATA",
                    "twse+yfinance",
                    "OK",
                    tw_px + us_px + us_m,
                    f"fx={fx}, tw_prices={tw_px}, us_prices={us_px}, us_metrics={us_m}",
                )

        SYNC_STATUS["running"] = False
        SYNC_STATUS["current_symbol"] = None
        SYNC_STATUS["finished_at"] = now_iso()
        return {
            "started": True,
            "completed": len(results),
            "ok_count": sum(1 for r in results if r["status"] == "OK"),
            "skipped_count": sum(1 for r in results if r["status"] == "SKIPPED"),
            "error_count": sum(1 for r in results if r["status"] == "ERROR"),
            "results": results,
        }
    except Exception as exc:
        SYNC_STATUS["running"] = False
        SYNC_STATUS["last_error"] = str(exc)
        SYNC_STATUS["finished_at"] = now_iso()
        raise
    finally:
        _sync_lock.release()


def start_sync_in_background(
    market: str = "ALL",
    etf_ids: list[int] | None = None,
    include_market_data: bool = True,
    trigger_type: str = "MANUAL",
) -> dict[str, Any]:
    if SYNC_STATUS["running"]:
        return {"started": False, "message": "同步作業已在進行中，請稍候。"}
    t = threading.Thread(
        target=run_sync,
        kwargs={
            "market": market,
            "etf_ids": etf_ids,
            "include_market_data": include_market_data,
            "trigger_type": trigger_type,
        },
        daemon=True,
    )
    t.start()
    return {"started": True, "message": "已在背景啟動同步作業。"}


def sync_tw_market_catalog() -> dict[str, Any]:
    """Import/update ALL ~366 Taiwan ETFs' daily AUM, NAV, shares outstanding & flows from TWSE MIS."""
    t_start = now_iso()
    catalog = fetch_tw_all_etf_catalog()
    inserted = 0
    metrics_saved = 0
    with db_session() as conn:
        ezmoney_codes = {
            "00981A": "49YTW",
            "00403A": "63YTW",
            "00939": "46YTW",
            "00988A": "61YTW",
            "00411A": "64YTW",
            "00987D": "65YTW",
            "00757": "36YTW",
            "00853B": "37YTW",
            "00931B": "44YTW",
            "00966B": "47YTW",
            "009811": "50YTW",
        }
        for sym, entry in catalog.items():
            inferred_adapter = "tw_yuanta" if "元大" in entry.name else "tw_moneydj"
            adapter_cfg = "{}"
            if sym in ezmoney_codes:
                inferred_adapter = "tw_ezmoney"
                adapter_cfg = f'{{"fund_code": "{ezmoney_codes[sym]}"}}'
            row = conn.execute("SELECT id, adapter_key, track_holdings FROM etfs WHERE symbol = ?", (sym,)).fetchone()
            if row:
                eid = int(row["id"])
                if inferred_adapter in ("tw_yuanta", "tw_ezmoney") and row["adapter_key"] == "tw_moneydj":
                    conn.execute(
                        "UPDATE etfs SET adapter_key = ?, adapter_config_json = ?, track_holdings = 1 WHERE id = ?",
                        (inferred_adapter, adapter_cfg, eid),
                    )
                elif not row["track_holdings"]:
                    conn.execute("UPDATE etfs SET track_holdings = 1 WHERE id = ?", (eid,))
            else:
                cur = conn.execute(
                    """
                    INSERT INTO etfs
                        (symbol, market, asset_class, name, issuer, currency, adapter_key, adapter_config_json, update_cadence, is_active, track_holdings, created_at)
                    VALUES (?, 'TW', ?, ?, ?, 'TWD', ?, ?, 'DAILY', 1, 1, ?)
                    """,
                    (sym, entry.asset_class, entry.name, entry.issuer, inferred_adapter, adapter_cfg, now_iso()),
                )
                eid = int(cur.lastrowid)
                inserted += 1
            upsert_etf_metric(conn, eid, entry.metric)
            metrics_saved += 1
        _log_sync(
            conn,
            t_start,
            "TW_CATALOG",
            "ALL_TW_ETFS",
            "twse_mis_all_etf",
            "OK",
            metrics_saved,
            f"total={len(catalog)}, new_catalog_etfs={inserted}, metrics_updated={metrics_saved}",
        )
    return {"total_tw_etfs": len(catalog), "new_added": inserted, "metrics_updated": metrics_saved}


def backfill_etf(etf_id: int, periods: int = 3) -> dict[str, Any]:
    t_start = now_iso()
    with db_session() as conn:
        etf = conn.execute("SELECT * FROM etfs WHERE id = ?", (etf_id,)).fetchone()
        if not etf:
            raise ValueError(f"ETF id={etf_id} not found")
        etf_dict = dict(etf)
        settings = get_settings_map(conn)

    snaps, trace = fetch_historical_with_fallback(etf_dict, periods, settings)
    saved_dates: list[str] = []
    total_rows = 0
    with db_session() as conn:
        for snap in snaps:
            total_rows += save_snapshot(conn, etf_id, snap)
            saved_dates.append(snap.as_of_date)
        alerts = evaluate_alerts_for_etf(conn, etf_id)
        _log_sync(
            conn,
            t_start,
            "BACKFILL",
            etf_dict["symbol"],
            snaps[0].source_name if snaps else None,
            "OK",
            total_rows,
            f"dates={','.join(sorted(saved_dates))}, alerts={alerts}",
        )
    return {
        "symbol": etf_dict["symbol"],
        "periods_saved": len(saved_dates),
        "dates": sorted(saved_dates),
        "total_rows": total_rows,
        "source": snaps[0].source_name if snaps else None,
    }
