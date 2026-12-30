from __future__ import annotations

import bisect
import calendar
import json
import logging
import math
import os
import re
import sqlite3
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from backend.config import DATA_DIR
from backend.services.market_data import _ensure_ascii_ca_bundle
from backend.services.watchlist_service import load_watchlists

logger = logging.getLogger(__name__)

PERF_CACHE_DIR = DATA_DIR / "perf_cache"
CACHE_TTL_HOURS = 12.0

BENCHMARKS: dict[str, dict[str, str]] = {
    "TAIEX": {"code": "TAIEX", "name": "台指 (TAIEX)", "yf": "^TWII"},
    "SOX": {"code": "SOX", "name": "SOX (費半)", "yf": "^SOX"},
    "NASDAQ": {"code": "NASDAQ", "name": "NASDAQ", "yf": "^IXIC"},
    "SP500": {"code": "SP500", "name": "S&P500", "yf": "^GSPC"},
    "DJI": {"code": "DJI", "name": "Dow Jones", "yf": "^DJI"},
}

_LOCK_GUARD = threading.Lock()
_FILE_LOCKS: dict[str, threading.Lock] = {}


def _get_lock(key: str) -> threading.Lock:
    with _LOCK_GUARD:
        lk = _FILE_LOCKS.get(key)
        if lk is None:
            lk = threading.Lock()
            _FILE_LOCKS[key] = lk
        return lk


def _sanitize_key(raw: str) -> str:
    return re.sub(r"[^A-Z0-9._-]", "_", str(raw or "").strip().upper())[:24]


def _series_cache_path(key: str) -> Path:
    return PERF_CACHE_DIR / f"series_{_sanitize_key(key)}.json"


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


def _read_series_cache(key: str) -> dict[str, Any] | None:
    path = _series_cache_path(key)
    if not path.exists():
        return None
    with _get_lock(key):
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(obj, dict) and isinstance(obj.get("dates"), list) and isinstance(obj.get("closes"), list):
                return obj
        except Exception:
            pass
    return None


def _write_series_cache(key: str, data: dict[str, Any]) -> None:
    path = _series_cache_path(key)
    with _get_lock(key):
        _atomic_write_json(path, data)


def _is_fresh(updated_at_iso: str | None, max_age_hours: float = CACHE_TTL_HOURS) -> bool:
    if not updated_at_iso:
        return False
    try:
        dt = datetime.fromisoformat(str(updated_at_iso).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt) < timedelta(hours=max_age_hours)
    except Exception:
        return False


def _shift_months(d: date, months: int) -> date:
    total = (d.year * 12 + (d.month - 1)) - months
    year = total // 12
    month = (total % 12) + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(d.day, last_day))


def _load_tw_market_map(conn: sqlite3.Connection) -> dict[str, str]:
    try:
        rows = conn.execute("SELECT ticker, market FROM tw_stock_directory").fetchall()
        return {str(r["ticker"]).strip().upper(): str(r["market"] or "TWSE").upper() for r in rows}
    except Exception:
        return {}


def _resolve_yf_candidates(symbol: str, market: str, tw_mkt_map: dict[str, str]) -> list[str]:
    sym = symbol.strip().upper()
    if sym in BENCHMARKS:
        return [BENCHMARKS[sym]["yf"]]
    if market == "US":
        return [sym]
    dir_mkt = tw_mkt_map.get(sym, "")
    if dir_mkt == "TPEX":
        return [f"{sym}.TWO", f"{sym}.TW"]
    if dir_mkt == "TWSE":
        return [f"{sym}.TW", f"{sym}.TWO"]
    if sym.endswith("B"):
        return [f"{sym}.TWO", f"{sym}.TW"]
    return [f"{sym}.TW", f"{sym}.TWO"]


def _extract_series_from_df(df: Any, ticker: str, single_mode: bool) -> tuple[list[str], list[float]]:
    import pandas as pd

    if df is None or df.empty:
        return [], []
    sub = df if single_mode else None
    if not single_mode:
        if isinstance(df.columns, pd.MultiIndex):
            if ticker in df.columns.get_level_values(0):
                sub = df[ticker]
            else:
                return [], []
        else:
            sub = df
    if sub is None or sub.empty or "Close" not in sub.columns:
        return [], []
    s = sub["Close"].dropna()
    if s.empty:
        return [], []
    dates: list[str] = []
    closes: list[float] = []
    for idx, val in s.items():
        try:
            fv = float(val)
        except (TypeError, ValueError):
            continue
        if math.isnan(fv) or math.isinf(fv) or fv <= 0:
            continue
        dt_str = idx.strftime("%Y-%m-%d") if hasattr(idx, "strftime") else str(idx)[:10]
        dates.append(dt_str)
        closes.append(round(fv, 4))
    return dates, closes


def _download_yf_batch(yf_tickers: list[str], period: str = "6y") -> dict[str, tuple[list[str], list[float]]]:
    if not yf_tickers:
        return {}
    _ensure_ascii_ca_bundle()
    import yfinance as yf

    unique = list(dict.fromkeys(yf_tickers))
    out: dict[str, tuple[list[str], list[float]]] = {}
    chunk_size = 45
    for i in range(0, len(unique), chunk_size):
        chunk = unique[i : i + chunk_size]
        single = len(chunk) == 1
        try:
            df = yf.download(
                chunk if not single else chunk[0],
                period=period,
                auto_adjust=True,
                group_by="ticker",
                progress=False,
                threads=True,
            )
            for tk in chunk:
                d_list, c_list = _extract_series_from_df(df, tk, single_mode=single)
                if d_list:
                    out[tk] = (d_list, c_list)
        except Exception as exc:
            logger.warning("yfinance batch download failed for chunk %s..: %s", chunk[0], exc)
    return out


def fetch_or_load_series_map(
    targets: list[tuple[str, str]],
    tw_mkt_map: dict[str, str],
    force: bool = False,
) -> dict[str, dict[str, Any]]:
    """Load cached 6y adjusted-close series or batch-fetch missing/stale tickers.

    targets: list of (key, market) where key is ETF symbol or benchmark code (TAIEX/SOX/NASDAQ/SP500/DJI).
    """
    result: dict[str, dict[str, Any]] = {}
    to_fetch: list[tuple[str, list[str]]] = []

    seen: set[str] = set()
    for raw_key, market in targets:
        key = raw_key.strip().upper()
        if not key or key in seen:
            continue
        seen.add(key)
        cached = _read_series_cache(key)
        if cached and not force and _is_fresh(cached.get("updated_at"), CACHE_TTL_HOURS):
            result[key] = cached
        else:
            if cached:
                result[key] = cached  # keep stale copy as fallback if network fails
            cands = _resolve_yf_candidates(key, market, tw_mkt_map)
            to_fetch.append((key, cands))

    if not to_fetch:
        return result

    # Pass 1: primary Yahoo tickers
    primary_map: dict[str, list[str]] = {}
    for key, cands in to_fetch:
        primary_map.setdefault(cands[0], []).append(key)
    fetched = _download_yf_batch(list(primary_map.keys()), period="6y")

    fallback_map: dict[str, list[str]] = {}
    ts = datetime.now(timezone.utc).isoformat()
    for key, cands in to_fetch:
        p_tk = cands[0]
        if p_tk in fetched:
            d_list, c_list = fetched[p_tk]
            obj = {"symbol": key, "yf_ticker": p_tk, "updated_at": ts, "dates": d_list, "closes": c_list}
            _write_series_cache(key, obj)
            result[key] = obj
        elif len(cands) > 1:
            fallback_map.setdefault(cands[1], []).append(key)

    # Pass 2: alternate suffix fallback (.TW <-> .TWO)
    if fallback_map:
        fetched_fb = _download_yf_batch(list(fallback_map.keys()), period="6y")
        for fb_tk, keys in fallback_map.items():
            if fb_tk in fetched_fb:
                d_list, c_list = fetched_fb[fb_tk]
                for key in keys:
                    obj = {"symbol": key, "yf_ticker": fb_tk, "updated_at": ts, "dates": d_list, "closes": c_list}
                    _write_series_cache(key, obj)
                    result[key] = obj

    return result


def compute_period_returns(dates: list[str], closes: list[float]) -> dict[str, Any]:
    """Compute dividend-adjusted total returns over 1M, 3M, 6M, YTD, 1Y, 2Y, 3Y, 5Y."""
    empty = {
        "latest_date": None,
        "latest_close": None,
        "first_date": None,
        "r_1m": None,
        "r_3m": None,
        "r_6m": None,
        "r_ytd": None,
        "r_1y": None,
        "r_2y": None,
        "r_3y": None,
        "r_5y": None,
    }
    if not dates or not closes or len(dates) != len(closes):
        return empty

    latest_date_str = dates[-1]
    latest_close = float(closes[-1])
    first_date_str = dates[0]
    try:
        latest_d = date.fromisoformat(latest_date_str[:10])
        first_d = date.fromisoformat(first_date_str[:10])
    except ValueError:
        return empty

    def _ret_since(target_d: date, allow_after_days: int = 10) -> float | None:
        if first_d > target_d + timedelta(days=allow_after_days):
            return None
        target_str = target_d.isoformat()
        idx = bisect.bisect_right(dates, target_str) - 1
        if idx < 0:
            # Allow slight holiday gap if first date is within allow_after_days
            if (date.fromisoformat(dates[0][:10]) - target_d).days <= allow_after_days:
                idx = 0
            else:
                return None
        base_px = float(closes[idx])
        if base_px <= 0:
            return None
        return round((latest_close / base_px - 1.0) * 100.0, 2)

    ytd_target = date(latest_d.year - 1, 12, 31)
    # YTD requires a trading day on or before Dec 31 of the previous year
    ytd_idx = bisect.bisect_right(dates, ytd_target.isoformat()) - 1
    r_ytd: float | None = None
    if ytd_idx >= 0 and float(closes[ytd_idx]) > 0:
        r_ytd = round((latest_close / float(closes[ytd_idx]) - 1.0) * 100.0, 2)

    return {
        "latest_date": latest_date_str,
        "latest_close": round(latest_close, 4),
        "first_date": first_date_str,
        "r_1m": _ret_since(_shift_months(latest_d, 1)),
        "r_3m": _ret_since(_shift_months(latest_d, 3)),
        "r_6m": _ret_since(_shift_months(latest_d, 6)),
        "r_ytd": r_ytd,
        "r_1y": _ret_since(_shift_months(latest_d, 12)),
        "r_2y": _ret_since(_shift_months(latest_d, 24)),
        "r_3y": _ret_since(_shift_months(latest_d, 36)),
        "r_5y": _ret_since(_shift_months(latest_d, 60)),
    }


def _load_active_etfs_with_aum(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT e.id, e.symbol, e.name, e.issuer, e.market, e.asset_class,
               (SELECT m.aum_native FROM etf_daily_metrics m
                WHERE m.etf_id = e.id AND m.aum_native IS NOT NULL
                ORDER BY m.as_of_date DESC LIMIT 1) AS latest_aum_native
        FROM etfs e
        WHERE e.is_active = 1
        ORDER BY e.market ASC, e.symbol ASC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def _default_target_symbols(etfs: list[dict[str, Any]]) -> list[tuple[str, str]]:
    wl = load_watchlists()
    wl_syms: set[str] = set()
    for g in wl.get("groups") or []:
        for it in g.get("items") or []:
            s = str(it.get("symbol") or "").strip().upper()
            if s:
                wl_syms.add(s)

    tw_sorted = sorted(
        [e for e in etfs if e["market"] == "TW"],
        key=lambda x: float(x.get("latest_aum_native") or 0.0),
        reverse=True,
    )
    top_tw_syms = {str(e["symbol"]).upper() for e in tw_sorted[:30]}

    targets: list[tuple[str, str]] = []
    for e in etfs:
        sym = str(e["symbol"]).upper()
        if e["market"] == "US" or sym in wl_syms or sym in top_tw_syms:
            targets.append((sym, str(e["market"])))
    return targets


def get_performance_table(
    conn: sqlite3.Connection,
    scope: str = "default",
    symbols: list[str] | None = None,
    force: bool = False,
) -> dict[str, Any]:
    etfs = _load_active_etfs_with_aum(conn)
    tw_mkt_map = _load_tw_market_map(conn)
    etf_by_sym = {str(e["symbol"]).upper(): e for e in etfs}

    if symbols:
        sym_clean = [s.strip().upper() for s in symbols if s.strip()]
        targets = [(s, str(etf_by_sym[s]["market"])) for s in sym_clean if s in etf_by_sym]
    elif scope == "all":
        targets = [(str(e["symbol"]).upper(), str(e["market"])) for e in etfs]
    else:
        targets = _default_target_symbols(etfs)

    series_map = fetch_or_load_series_map(targets, tw_mkt_map, force=force)

    # Also include any other active ETFs that already have cached series
    for e in etfs:
        sym = str(e["symbol"]).upper()
        if sym not in series_map:
            cached = _read_series_cache(sym)
            if cached and cached.get("dates"):
                series_map[sym] = cached

    rows: list[dict[str, Any]] = []
    cached_count = 0
    for e in etfs:
        sym = str(e["symbol"]).upper()
        ser = series_map.get(sym)
        if ser and ser.get("dates"):
            rets = compute_period_returns(ser["dates"], ser["closes"])
            cached_count += 1
            has_data = True
        else:
            rets = compute_period_returns([], [])
            has_data = False
        rows.append(
            {
                "etf_id": int(e["id"]),
                "symbol": e["symbol"],
                "name": e["name"],
                "issuer": e["issuer"] or "",
                "market": e["market"],
                "asset_class": e["asset_class"],
                "latest_aum_native": e.get("latest_aum_native"),
                "has_data": has_data,
                **rets,
            }
        )

    return {
        "scope": scope,
        "cached_count": cached_count,
        "total_active_count": len(etfs),
        "benchmarks": list(BENCHMARKS.values()),
        "rows": rows,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def _resolve_compare_range(period: str, start_date: str = "", end_date: str = "") -> tuple[str, str]:
    today = date.today()
    p = (period or "1Y").strip().upper()
    if p == "CUSTOM" and start_date:
        s_str = start_date[:10]
        e_str = (end_date[:10] if end_date else today.isoformat())
        if s_str > e_str:
            s_str, e_str = e_str, s_str
        return s_str, e_str
    if p == "3M":
        return _shift_months(today, 3).isoformat(), today.isoformat()
    if p == "6M":
        return _shift_months(today, 6).isoformat(), today.isoformat()
    if p == "YTD":
        return date(today.year - 1, 12, 31).isoformat(), today.isoformat()
    # Default 1Y
    return _shift_months(today, 12).isoformat(), today.isoformat()


def build_relative_performance(
    series_meta: list[dict[str, Any]],
    start_date: str,
    end_date: str,
) -> dict[str, Any]:
    """Align heterogeneous trading calendars onto union dates, forward-fill, and rebase to 0%."""
    union_dates_set: set[str] = set()
    filtered_list: list[tuple[dict[str, Any], dict[str, float]]] = []

    for item in series_meta:
        dates = item.get("dates") or []
        closes = item.get("closes") or []
        dmap: dict[str, float] = {}
        for d, c in zip(dates, closes):
            if start_date <= d <= end_date and c is not None and float(c) > 0:
                dmap[d] = float(c)
                union_dates_set.add(d)
        filtered_list.append((item, dmap))

    union_dates = sorted(union_dates_set)
    out_series: list[dict[str, Any]] = []

    for item, dmap in filtered_list:
        if not dmap or not union_dates:
            continue
        first_valid_date = min(dmap.keys())
        last_valid_date = max(dmap.keys())
        base_close = dmap[first_valid_date]
        end_close = dmap[last_valid_date]

        values: list[float | None] = []
        last_px: float | None = None
        peak_px = 0.0
        max_dd = 0.0
        daily_rets: list[float] = []
        prev_actual_px: float | None = None

        for dt in union_dates:
            if dt in dmap:
                px = dmap[dt]
                if prev_actual_px is not None and prev_actual_px > 0:
                    daily_rets.append(px / prev_actual_px - 1.0)
                prev_actual_px = px
                last_px = px
                if px > peak_px:
                    peak_px = px
                if peak_px > 0:
                    dd = (px / peak_px - 1.0) * 100.0
                    if dd < max_dd:
                        max_dd = dd
                values.append(round((px / base_close - 1.0) * 100.0, 2))
            elif last_px is not None:
                # Forward-fill across market holidays (no backfill before listing)
                values.append(round((last_px / base_close - 1.0) * 100.0, 2))
            else:
                values.append(None)

        vol_pct: float | None = None
        if len(daily_rets) >= 2:
            mean_r = sum(daily_rets) / len(daily_rets)
            var_r = sum((r - mean_r) ** 2 for r in daily_rets) / (len(daily_rets) - 1)
            vol_pct = round(math.sqrt(var_r) * math.sqrt(252.0) * 100.0, 2)

        out_series.append(
            {
                "code": item["code"],
                "name": item["name"],
                "kind": item["kind"],  # "benchmark" | "etf"
                "start_date": first_valid_date,
                "end_date": last_valid_date,
                "start_close": round(base_close, 4),
                "end_close": round(end_close, 4),
                "total_return_pct": round((end_close / base_close - 1.0) * 100.0, 2),
                "max_drawdown_pct": round(max_dd, 2),
                "volatility_pct": vol_pct,
                "values": values,
            }
        )

    return {
        "start_date": start_date,
        "end_date": end_date,
        "dates": union_dates,
        "series": out_series,
    }


def get_relative_performance(
    conn: sqlite3.Connection,
    benchmarks: list[str],
    symbols: list[str],
    period: str = "1Y",
    start_date: str = "",
    end_date: str = "",
) -> dict[str, Any]:
    s_iso, e_iso = _resolve_compare_range(period, start_date, end_date)
    tw_mkt_map = _load_tw_market_map(conn)

    etf_rows = conn.execute("SELECT symbol, name, market FROM etfs WHERE is_active = 1").fetchall()
    etf_meta_map = {str(r["symbol"]).upper(): dict(r) for r in etf_rows}

    targets: list[tuple[str, str]] = []
    bm_codes = [b.strip().upper() for b in (benchmarks or []) if b.strip().upper() in BENCHMARKS]
    for bc in bm_codes:
        targets.append((bc, "US"))

    sym_codes = [s.strip().upper() for s in (symbols or []) if s.strip()]
    for sc in sym_codes:
        mkt = str(etf_meta_map[sc]["market"]) if sc in etf_meta_map else ("TW" if sc[:2].isdigit() else "US")
        targets.append((sc, mkt))

    series_map = fetch_or_load_series_map(targets, tw_mkt_map, force=False)

    meta_list: list[dict[str, Any]] = []
    for bc in bm_codes:
        ser = series_map.get(bc)
        if ser and ser.get("dates"):
            meta_list.append({
                "code": bc,
                "name": BENCHMARKS[bc]["name"],
                "kind": "benchmark",
                "dates": ser["dates"],
                "closes": ser["closes"],
            })

    for sc in sym_codes:
        ser = series_map.get(sc)
        if ser and ser.get("dates"):
            nm = f"{sc} {etf_meta_map[sc]['name']}" if sc in etf_meta_map else sc
            meta_list.append({
                "code": sc,
                "name": nm,
                "kind": "etf",
                "dates": ser["dates"],
                "closes": ser["closes"],
            })

    res = build_relative_performance(meta_list, s_iso, e_iso)
    res["period"] = (period or "1Y").strip().upper()
    res["benchmarks"] = list(BENCHMARKS.values())
    return res
