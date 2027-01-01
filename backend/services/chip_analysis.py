from __future__ import annotations

import hashlib
import io
import json
import logging
import math
import os
import re
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
from bs4 import BeautifulSoup
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from backend.adapters.base import parse_date_str
from backend.config import DATA_DIR, DEFAULT_USER_AGENT
from backend.database import get_settings_map

logger = logging.getLogger(__name__)

CACHE_DIR = DATA_DIR / "chip_cache"
FINMIND_API_URL = "https://api.finmindtrade.com/api/v4/data"
TWSE_TWT72U_URL = "https://www.twse.com.tw/rwd/zh/lending/TWT72U"

MA_PERIODS: tuple[int, ...] = (5, 10, 20, 60, 120, 240)
MA_PAD_CALENDAR_DAYS = 400
DEFAULT_RANGE_DAYS = 365
DEFAULT_SYNC_BACKFILL_DAYS = 25
CACHE_TTL_HOURS = 12.0
RECENT_EMPTY_DAYS = 14
RECENT_EMPTY_COOLDOWN_MINUTES = 30.0

STAT_PERIODS: list[tuple[str, int, str]] = [
    ("1d", 1, "當日"),
    ("3d", 3, "3日"),
    ("5d", 5, "5日"),
    ("10d", 10, "10日"),
    ("20d", 20, "20日"),
    ("60d", 60, "60日"),
]

_HTTP_HEADERS = {
    "User-Agent": DEFAULT_USER_AGENT,
    "Accept": "application/json, text/html, */*;q=0.8",
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
}

_LOCK_GUARD = threading.Lock()
_FILE_LOCKS: dict[str, threading.Lock] = {}
_TIER_LOCK = threading.Lock()
_TOKEN_TIER_CACHE: dict[str, str] = {}


def _get_lock(key: str) -> threading.Lock:
    with _LOCK_GUARD:
        lk = _FILE_LOCKS.get(key)
        if lk is None:
            lk = threading.Lock()
            _FILE_LOCKS[key] = lk
        return lk


def sanitize_symbol(raw: str) -> str:
    s = str(raw or "").strip().upper()
    s = re.sub(r"[^A-Z0-9._-]", "", s)
    return s[:16]


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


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


def _read_ticker_cache(symbol: str) -> dict[str, Any] | None:
    sym = sanitize_symbol(symbol)
    if not sym:
        return None
    with _get_lock(f"ticker_{sym}"):
        return _read_json(CACHE_DIR / f"ticker_{sym}.json")


def _write_ticker_cache(symbol: str, data: dict[str, Any]) -> None:
    sym = sanitize_symbol(symbol)
    if not sym:
        return
    with _get_lock(f"ticker_{sym}"):
        _atomic_write_json(CACHE_DIR / f"ticker_{sym}.json", data)


def _read_shared_cache(name: str) -> dict[str, Any]:
    path = CACHE_DIR / f"{name}.json"
    with _get_lock(f"shared_{name}"):
        obj = _read_json(path)
        if not obj or not isinstance(obj.get("dates"), dict):
            return {"dates": {}, "empty_dates": [], "empty_checked_at": {}}
        if not isinstance(obj.get("empty_dates"), list):
            obj["empty_dates"] = []
        if not isinstance(obj.get("empty_checked_at"), dict):
            obj["empty_checked_at"] = {}
        return obj


def _update_shared_cache(
    name: str,
    new_dates: dict[str, Any],
    empty_dates: list[str] | None = None,
    recent_empty_dates: list[str] | None = None,
    clear_empty_dates: list[str] | None = None,
) -> dict[str, Any]:
    path = CACHE_DIR / f"{name}.json"
    now_iso = datetime.now(timezone.utc).isoformat()
    prune_cutoff = (date.today() - timedelta(days=30)).isoformat()
    with _get_lock(f"shared_{name}"):
        obj = _read_json(path)
        if not obj or not isinstance(obj.get("dates"), dict):
            obj = {"dates": {}, "empty_dates": [], "empty_checked_at": {}}
        dmap = obj["dates"]
        for d, val in (new_dates or {}).items():
            if d in dmap and isinstance(dmap[d], dict) and isinstance(val, dict):
                merged = dict(dmap[d])
                merged.update(val)
                dmap[d] = merged
            else:
                dmap[d] = val
        empties = set(obj.get("empty_dates") or [])
        checked_at = dict(obj.get("empty_checked_at") or {}) if isinstance(obj.get("empty_checked_at"), dict) else {}
        if clear_empty_dates:
            for d in clear_empty_dates:
                empties.discard(d)
                checked_at.pop(d, None)
        if recent_empty_dates:
            for d in recent_empty_dates:
                if d not in dmap:
                    empties.discard(d)
                    checked_at[d] = now_iso
        if empty_dates:
            for d in empty_dates:
                if d not in dmap:
                    empties.add(d)
                    checked_at.pop(d, None)
        empties -= set(dmap.keys())
        checked_at = {
            d: ts
            for d, ts in checked_at.items()
            if d not in dmap and str(d)[:10] >= prune_cutoff
        }
        obj["empty_dates"] = sorted(empties)
        obj["empty_checked_at"] = checked_at
        obj["updated_at"] = now_iso
        _atomic_write_json(path, obj)
        return obj


def _to_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        f = float(val)
        return None if (math.isnan(f) or math.isinf(f)) else f
    s = str(val).replace(",", "").replace("%", "").replace("\u3000", "").strip()
    if s in ("", "-", "--", "N/A", "X"):
        return None
    try:
        f = float(s)
        return None if (math.isnan(f) or math.isinf(f)) else f
    except ValueError:
        return None


def _r(val: float | None, nd: int = 2) -> float | None:
    if val is None or (isinstance(val, float) and (math.isnan(val) or math.isinf(val))):
        return None
    return round(float(val), nd)


def _parse_iso_date(s: str, fallback: date) -> date:
    try:
        return date.fromisoformat(str(s or "")[:10])
    except ValueError:
        return fallback


def _normalize_date_str(s: str) -> str:
    s = str(s or "").strip().replace("/", "-")
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", s)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return s[:10]


def _token_hash(token: str) -> str:
    return hashlib.sha1((token or "").strip().encode("utf-8")).hexdigest()[:16]


def _call_finmind(
    dataset: str,
    data_id: str = "",
    start_date: str | None = None,
    end_date: str | None = None,
    token: str = "",
    timeout: float = 25.0,
) -> tuple[list[dict[str, Any]], int, str]:
    params: dict[str, str] = {"dataset": dataset}
    if data_id:
        params["data_id"] = data_id
    if start_date:
        params["start_date"] = start_date
    if end_date:
        params["end_date"] = end_date
    if token and token.strip():
        params["token"] = token.strip()
    try:
        with httpx.Client(timeout=timeout, headers=_HTTP_HEADERS, follow_redirects=True) as client:
            resp = client.get(FINMIND_API_URL, params=params)
        j = resp.json() if resp.content else {}
        msg = str(j.get("msg") or "")
        rows = j.get("data") if isinstance(j.get("data"), list) else []
        return rows, resp.status_code, msg
    except Exception as exc:
        return [], 0, str(exc)


def detect_finmind_tier(token: str) -> str:
    t = (token or "").strip()
    if not t:
        return "free"
    h = _token_hash(t)
    with _TIER_LOCK:
        cached = _TOKEN_TIER_CACHE.get(h)
        if cached:
            return cached
    probe_start = (date.today() - timedelta(days=10)).isoformat()
    _, status, msg = _call_finmind("TaiwanStockGovernmentBankBuySell", "0050", start_date=probe_start, token=t, timeout=12.0)
    tier = "paid" if (status == 200 and "free" not in msg.lower()) else "free"
    if status in (200, 400):
        with _TIER_LOCK:
            _TOKEN_TIER_CACHE[h] = tier
    return tier


# ---------------------------------------------------------------------------
# Data fetchers
# ---------------------------------------------------------------------------

def _fetch_yfinance_price(symbol: str, market: str, start_date: str, end_date: str) -> dict[str, dict[str, Any]]:
    import yfinance as yf

    candidates = [f"{symbol}.TW", f"{symbol}.TWO"] if market == "TW" else [symbol]
    d_end = _parse_iso_date(end_date, date.today()) + timedelta(days=2)
    for yf_sym in candidates:
        try:
            df = yf.Ticker(yf_sym).history(start=start_date, end=d_end.isoformat(), auto_adjust=False)
            if df is None or df.empty:
                continue
            out: dict[str, dict[str, Any]] = {}
            for idx, row in df.iterrows():
                dt = idx.strftime("%Y-%m-%d")
                c = _to_float(row.get("Close"))
                if c is None or c <= 0:
                    continue
                o = _to_float(row.get("Open")) or c
                h = _to_float(row.get("High")) or c
                lo = _to_float(row.get("Low")) or c
                vol_raw = _to_float(row.get("Volume")) or 0.0
                if market == "TW":
                    vol_unit = round(vol_raw / 1000.0, 2)
                    amt_yi = round(vol_raw * c / 1e8, 4)
                else:
                    vol_unit = round(vol_raw, 0)
                    amt_yi = round(vol_raw * c / 1e8, 4)
                out[dt] = {
                    "open": round(o, 2),
                    "high": round(h, 2),
                    "low": round(lo, 2),
                    "close": round(c, 2),
                    "spread": None,
                    "volume": vol_unit,
                    "amount_yi": amt_yi,
                }
            if out:
                return out
        except Exception as exc:
            logger.debug("yfinance price fallback failed for %s: %s", yf_sym, exc)
    return {}


def _fetch_fm_price(symbol: str, start_date: str, end_date: str, token: str) -> dict[str, dict[str, Any]]:
    rows, status, msg = _call_finmind("TaiwanStockPrice", symbol, start_date=start_date, end_date=end_date, token=token)
    if status != 200 or not rows:
        logger.warning("FinMind price empty/error for %s (HTTP %s %s), falling back to yfinance", symbol, status, msg)
        return _fetch_yfinance_price(symbol, "TW", start_date, end_date)
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        d = _normalize_date_str(str(r.get("date") or ""))
        if not d:
            continue
        c = _to_float(r.get("close"))
        if c is None or c <= 0:
            continue
        o = _to_float(r.get("open"))
        h = _to_float(r.get("max"))
        lo = _to_float(r.get("min"))
        vol_shares = _to_float(r.get("Trading_Volume")) or 0.0
        money = _to_float(r.get("Trading_money")) or 0.0
        spread = _to_float(r.get("spread"))
        out[d] = {
            "open": round(o if o is not None else c, 2),
            "high": round(h if h is not None else c, 2),
            "low": round(lo if lo is not None else c, 2),
            "close": round(c, 2),
            "spread": round(spread, 2) if spread is not None else None,
            "volume": round(vol_shares / 1000.0, 2),  # 張
            "amount_yi": round(money / 1e8, 4),  # 億元
        }
    return out


def _fetch_fm_insti(symbol: str, start_date: str, end_date: str, token: str) -> dict[str, dict[str, Any]]:
    rows, status, _ = _call_finmind("TaiwanStockInstitutionalInvestorsBuySell", symbol, start_date, end_date, token)
    if status != 200:
        return {}
    by_date: dict[str, dict[str, float]] = {}
    for r in rows:
        d = _normalize_date_str(str(r.get("date") or ""))
        if not d:
            continue
        name = str(r.get("name") or "")
        buy_l = (_to_float(r.get("buy")) or 0.0) / 1000.0
        sell_l = (_to_float(r.get("sell")) or 0.0) / 1000.0
        rec = by_date.setdefault(d, {
            "f_buy": 0.0, "f_sell": 0.0,
            "d_buy": 0.0, "d_sell": 0.0,
            "ds_buy": 0.0, "ds_sell": 0.0,
            "dh_buy": 0.0, "dh_sell": 0.0,
        })
        if name in ("Foreign_Investor", "Foreign_Dealer_Self"):
            rec["f_buy"] += buy_l
            rec["f_sell"] += sell_l
        elif name == "Dealer_self":
            rec["d_buy"] += buy_l
            rec["d_sell"] += sell_l
            rec["ds_buy"] += buy_l
            rec["ds_sell"] += sell_l
        elif name == "Dealer_Hedging":
            rec["d_buy"] += buy_l
            rec["d_sell"] += sell_l
            rec["dh_buy"] += buy_l
            rec["dh_sell"] += sell_l

    out: dict[str, dict[str, Any]] = {}
    for d, v in by_date.items():
        ds_net = v["ds_buy"] - v["ds_sell"]
        dh_net = v["dh_buy"] - v["dh_sell"]
        out[d] = {
            "foreign": {"buy": round(v["f_buy"], 2), "sell": round(v["f_sell"], 2), "net": round(v["f_buy"] - v["f_sell"], 2)},
            "dealer": {
                "buy": round(v["d_buy"], 2),
                "sell": round(v["d_sell"], 2),
                "net": round(v["d_buy"] - v["d_sell"], 2),
                "self_net": round(ds_net, 2),
                "hedge_net": round(dh_net, 2),
            },
            "dealer_self": {"buy": round(v["ds_buy"], 2), "sell": round(v["ds_sell"], 2), "net": round(ds_net, 2)},
            "dealer_hedge": {"buy": round(v["dh_buy"], 2), "sell": round(v["dh_sell"], 2), "net": round(dh_net, 2)},
        }
    return out


def _fetch_fm_shareholding(symbol: str, start_date: str, end_date: str, token: str) -> dict[str, float]:
    rows, status, _ = _call_finmind("TaiwanStockShareholding", symbol, start_date, end_date, token)
    if status != 200:
        return {}
    out: dict[str, float] = {}
    for r in rows:
        d = _normalize_date_str(str(r.get("date") or ""))
        issued = _to_float(r.get("NumberOfSharesIssued"))
        if d and issued is not None and issued > 0:
            out[d] = float(issued)
    return out


def _load_db_etf_metrics(conn: sqlite3.Connection, etf_id: int) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT as_of_date, nav, shares_outstanding, unit_change, source
        FROM etf_daily_metrics
        WHERE etf_id = ?
        ORDER BY as_of_date ASC
        """,
        (etf_id,),
    ).fetchall()
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        out[str(r["as_of_date"])] = {
            "nav": _to_float(r["nav"]),
            "shares_outstanding": _to_float(r["shares_outstanding"]),
            "unit_change": _to_float(r["unit_change"]),
            "source": str(r["source"] or ""),
        }
    return out


def _parse_moneydj_djbcd_nav(text: str) -> dict[str, float]:
    """Parse MoneyDJ .djbcd plain-text payload (space-separated comma lists) into {YYYY-MM-DD: nav}."""
    if not text or len(text) < 10:
        return {}
    fields = re.split(r"\s+", text.strip())
    if len(fields) < 2:
        return {}
    raw_dates = [d.strip() for d in fields[0].split(",") if d.strip()]
    raw_vals = [v.strip() for v in fields[1].split(",") if v.strip()]
    if not raw_dates or len(raw_dates) != len(raw_vals):
        return {}
    out: dict[str, float] = {}
    for rd, rv in zip(raw_dates, raw_vals):
        if re.match(r"^\d{8}$", rd):
            iso = f"{rd[:4]}-{rd[4:6]}-{rd[6:8]}"
        elif re.match(r"^\d{4}[/\-]\d{1,2}[/\-]\d{1,2}$", rd):
            iso = _normalize_date_str(rd)
        else:
            return {}
        nv = _to_float(rv)
        if nv is not None and nv > 0:
            out[iso] = float(nv)
    return out


def _parse_moneydj_basic0003_nav(html: str) -> dict[str, float]:
    """Parse historical NAV HTML tables from MoneyDJ Basic0003.xdjhtm into {YYYY-MM-DD: nav}.

    Supports both AD (YYYY/MM/DD) and ROC (YYY/MM/DD) dates as well as side-by-side
    multi-pair tables like [日期, 淨值, ..., 日期, 淨值] in the same table.
    """
    if not html:
        return {}
    soup = BeautifulSoup(html, "lxml")
    out: dict[str, float] = {}
    for tbl in soup.find_all("table"):
        rows = tbl.find_all("tr")
        if len(rows) < 2:
            continue
        col_pairs: list[tuple[int, int]] = []
        header_row_pos = -1
        for r_i, tr in enumerate(rows[:3]):
            cells = [re.sub(r"\s+", "", c.get_text(strip=True)) for c in tr.find_all(["th", "td"])]
            d_cols = [c_i for c_i, txt in enumerate(cells) if "日期" in txt]
            n_cols = [
                c_i
                for c_i, txt in enumerate(cells)
                if "淨值" in txt and not any(bad in txt for bad in ("漲跌", "報酬", "折溢", "%"))
            ]
            if d_cols and n_cols:
                pairs: list[tuple[int, int]] = []
                for di in d_cols:
                    # Pair each date column with the nearest following NAV column before the next date column
                    cands = [ni for ni in n_cols if ni > di]
                    if cands:
                        pairs.append((di, cands[0]))
                if pairs:
                    col_pairs = pairs
                    header_row_pos = r_i
                    break
        if not col_pairs:
            continue
        for tr in rows[header_row_pos + 1 :]:
            cells = [c.get_text(strip=True) for c in tr.find_all(["td", "th"])]
            for date_idx, nav_idx in col_pairs:
                if len(cells) <= max(date_idx, nav_idx):
                    continue
                d_raw = cells[date_idx].strip()
                if not re.match(r"^\d{2,4}[/\-]\d{1,2}[/\-]\d{1,2}$", d_raw):
                    continue
                iso = parse_date_str(d_raw)
                if not iso:
                    continue
                nv = _to_float(cells[nav_idx])
                if nv is not None and nv > 0:
                    out[iso] = float(nv)
    return out


def _fetch_moneydj_nav(symbol: str, market: str) -> dict[str, float]:
    """Fetch historical ETF NAV series from MoneyDJ (.djbcd + Basic0003.xdjhtm HTML tables)."""
    etfid = f"{symbol}.TW" if market == "TW" else symbol
    page_url = f"https://www.moneydj.com/ETF/X/Basic/Basic0003.xdjhtm?etfid={etfid}"
    out: dict[str, float] = {}
    djbcd_urls: list[str] = []
    hdrs = {**_HTTP_HEADERS, "Referer": "https://www.moneydj.com/ETF/"}
    try:
        with httpx.Client(timeout=15.0, follow_redirects=True, headers=hdrs) as client:
            html = ""
            try:
                resp = client.get(page_url)
                if resp.status_code == 200:
                    html = resp.text
                    for m in re.finditer(r'["\']([^"\']*\.djbcd[^"\']*)["\']', html, flags=re.IGNORECASE):
                        raw_u = m.group(1).strip()
                        if raw_u.startswith("http"):
                            djbcd_urls.append(raw_u)
                        elif raw_u.startswith("/"):
                            djbcd_urls.append(f"https://www.moneydj.com{raw_u}")
            except Exception as exc:
                logger.debug("MoneyDJ Basic0003 fetch failed for %s: %s", etfid, exc)

            # Standard MoneyDJ ETF NAV .djbcd candidate URLs
            for cand in (
                f"https://www.moneydj.com/etf/X/bcd/bcde.djbcd?a={etfid}",
                f"https://www.moneydj.com/ETF/X/bcd/BCDNavList.djbcd?a={etfid}",
            ):
                if cand not in djbcd_urls:
                    djbcd_urls.append(cand)

            for du in djbcd_urls:
                try:
                    dr = client.get(du)
                    if dr.status_code == 200:
                        parsed = _parse_moneydj_djbcd_nav(dr.text)
                        if parsed:
                            out.update(parsed)
                            break
                except Exception as exc:
                    logger.debug("MoneyDJ djbcd fetch failed for %s (%s): %s", etfid, du, exc)

            if html:
                tbl_nav = _parse_moneydj_basic0003_nav(html)
                if tbl_nav:
                    out.update(tbl_nav)
    except Exception as exc:
        logger.warning("MoneyDJ NAV fetch failed for %s: %s", etfid, exc)
    return out


def build_creation_map(
    fm_issued: dict[str, float],
    db_metrics: dict[str, dict[str, Any]],
    unit_divisor: float = 1000.0,
) -> dict[str, dict[str, Any]]:
    """Combine FinMind historical NumberOfSharesIssued + SQLite etf_daily_metrics into daily creation/redemption."""
    all_dates = sorted(set(fm_issued.keys()) | set(db_metrics.keys()))
    out: dict[str, dict[str, Any]] = {}
    prev_units: float | None = None

    for dt in all_dates:
        db_row = db_metrics.get(dt) or {}
        db_units = db_row.get("shares_outstanding")
        db_chg = db_row.get("unit_change")
        db_src = str(db_row.get("source") or "")
        fm_units = fm_issued.get(dt)

        cur_units = db_units if (db_units is not None and db_units > 0) else fm_units
        net_units: float | None = None

        if db_chg is not None and db_src == "twse_mis_all_etf":
            net_units = float(db_chg)
        elif cur_units is not None and prev_units is not None and prev_units > 0:
            ratio = cur_units / prev_units
            # Split / reverse-split guard so ETF splits (e.g. 1:4) don't spike creation/redemption
            if ratio >= 1.8 or ratio <= 0.55:
                net_units = 0.0
            else:
                net_units = cur_units - prev_units
        elif db_chg is not None:
            net_units = float(db_chg)

        if cur_units is not None:
            prev_units = float(cur_units)

        if net_units is None and cur_units is None:
            continue

        net_val = (net_units / unit_divisor) if net_units is not None else None
        issued_val = (cur_units / unit_divisor) if cur_units is not None else None
        out[dt] = {
            "buy": round(max(net_val, 0.0), 2) if net_val is not None else None,
            "sell": round(max(-net_val, 0.0), 2) if net_val is not None else None,
            "net": round(net_val, 2) if net_val is not None else None,
            "issued_lots": round(issued_val, 2) if issued_val is not None else None,
        }
    return out


def _fetch_fm_margin(symbol: str, start_date: str, end_date: str, token: str) -> dict[str, dict[str, Any]]:
    rows, status, _ = _call_finmind("TaiwanStockMarginPurchaseShortSale", symbol, start_date, end_date, token)
    if status != 200:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        d = _normalize_date_str(str(r.get("date") or ""))
        if not d:
            continue
        mb = _to_float(r.get("MarginPurchaseBuy")) or 0.0
        ms = _to_float(r.get("MarginPurchaseSell")) or 0.0
        mr = _to_float(r.get("MarginPurchaseCashRepayment")) or 0.0
        m_prev = _to_float(r.get("MarginPurchaseYesterdayBalance")) or 0.0
        m_bal = _to_float(r.get("MarginPurchaseTodayBalance")) or 0.0
        sb = _to_float(r.get("ShortSaleBuy")) or 0.0
        ss = _to_float(r.get("ShortSaleSell")) or 0.0
        sr = _to_float(r.get("ShortSaleCashRepayment")) or 0.0
        s_prev = _to_float(r.get("ShortSaleYesterdayBalance")) or 0.0
        s_bal = _to_float(r.get("ShortSaleTodayBalance")) or 0.0
        out[d] = {
            "margin": {
                "buy": round(mb, 2),
                "sell": round(ms, 2),
                "repay": round(mr, 2),
                "net": round(m_bal - m_prev, 2),
                "balance": round(m_bal, 2),
            },
            "short": {
                "buy": round(sb, 2),
                "sell": round(ss, 2),
                "repay": round(sr, 2),
                "net": round(s_bal - s_prev, 2),
                "balance": round(s_bal, 2),
            },
        }
    return out


def _fetch_fm_sbl_short(symbol: str, start_date: str, end_date: str, token: str) -> dict[str, dict[str, Any]]:
    rows, status, _ = _call_finmind("TaiwanDailyShortSaleBalances", symbol, start_date, end_date, token)
    if status != 200:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        d = _normalize_date_str(str(r.get("date") or ""))
        if not d:
            continue
        prev_sh = _to_float(r.get("SBLShortSalesPreviousDayBalance")) or 0.0
        cur_sh = _to_float(r.get("SBLShortSalesCurrentDayBalance")) or 0.0
        out[d] = {
            "short_balance": round(cur_sh / 1000.0, 2),
            "short_net": round((cur_sh - prev_sh) / 1000.0, 2),
        }
    return out


def _twse_get_json(url: str, params: dict[str, str], timeout: float = 12.0) -> dict[str, Any] | None:
    for attempt in range(3):
        try:
            with httpx.Client(timeout=timeout, headers=_HTTP_HEADERS, verify=False, follow_redirects=True) as client:
                resp = client.get(url, params=params)
            if resp.status_code == 200:
                j = resp.json()
                if isinstance(j, dict):
                    return j
            elif resp.status_code in (307, 429, 503):
                time.sleep(0.8 * (attempt + 1))
                continue
        except Exception:
            time.sleep(0.5 * (attempt + 1))
    return None


def _fetch_one_twt72u(iso_date: str) -> tuple[dict[str, Any] | None, str]:
    compact = iso_date.replace("-", "")
    j = _twse_get_json(TWSE_TWT72U_URL, {"response": "json", "date": compact})
    if j is None:
        return None, "error"
    if j.get("stat") != "OK" or not isinstance(j.get("data"), list):
        return None, "empty"
    stocks: dict[str, float] = {}
    for row in j["data"]:
        if len(row) < 9:
            continue
        code = str(row[0]).strip()
        bal_shares = _to_float(row[5])
        if bal_shares is None or code == "合計":
            continue
        if code and re.match(r"^[0-9A-Za-z]{4,6}$", code):
            stocks[code.upper()] = round(bal_shares / 1000.0, 2)
    return ({"stocks": stocks}, "ok") if stocks else (None, "empty")


def ensure_twt72u_dates(
    dates: list[str],
    max_fetch: int = DEFAULT_SYNC_BACKFILL_DAYS,
    retry_empty: bool = False,
) -> tuple[dict[str, Any], int]:
    cache = _read_shared_cache("daily_twt72u")
    today_d = date.today()
    recent_cutoff = today_d - timedelta(days=RECENT_EMPTY_DAYS)
    cooldown_hours = RECENT_EMPTY_COOLDOWN_MINUTES / 60.0
    have_data = set(cache["dates"].keys())
    perm_empty = set(cache["empty_dates"])
    checked_at = cache.get("empty_checked_at") or {}

    missing: list[str] = []
    for d in sorted(dates, reverse=True):
        if d in have_data:
            continue
        if not retry_empty:
            if _parse_iso_date(d, today_d) >= recent_cutoff:
                ts = checked_at.get(d)
                if ts and _is_fresh(ts, max_age_hours=cooldown_hours):
                    continue
            else:
                if d in perm_empty:
                    continue
        missing.append(d)

    to_fetch = missing[: max(0, max_fetch)]
    new_dates: dict[str, Any] = {}
    recent_empties: list[str] = []
    old_empties: list[str] = []
    clear_empties: list[str] = []
    for i, d in enumerate(to_fetch):
        parsed, status = _fetch_one_twt72u(d)
        if status == "ok" and parsed is not None:
            new_dates[d] = parsed
        elif status == "empty":
            if _parse_iso_date(d, today_d) >= recent_cutoff:
                recent_empties.append(d)
            else:
                old_empties.append(d)
        else:
            if d in perm_empty:
                clear_empties.append(d)
        if i < len(to_fetch) - 1:
            time.sleep(0.32)
    if new_dates or old_empties or recent_empties or clear_empties:
        cache = _update_shared_cache(
            "daily_twt72u",
            new_dates,
            empty_dates=old_empties,
            recent_empty_dates=recent_empties,
            clear_empty_dates=clear_empties,
        )
    remaining = max(0, len(missing) - len(to_fetch))
    return cache["dates"], remaining


def _merge_dict(base: dict[str, Any] | None, incoming: dict[str, Any] | None) -> dict[str, Any]:
    out = dict(base or {})
    for k, v in (incoming or {}).items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            m = dict(out[k])
            m.update(v)
            out[k] = m
        else:
            out[k] = v
    return out


# ---------------------------------------------------------------------------
# Main dataset loader
# ---------------------------------------------------------------------------

def fetch_chip_dataset(
    conn: sqlite3.Connection,
    etf_row: dict[str, Any],
    start_date: str = "",
    end_date: str = "",
    token: str = "",
    backfill_days: int = DEFAULT_SYNC_BACKFILL_DAYS,
    force: bool = False,
    retry_empty_sbl: bool = False,
) -> dict[str, Any]:
    symbol = sanitize_symbol(str(etf_row["symbol"]))
    market = str(etf_row.get("market") or "TW").upper()
    etf_id = int(etf_row["id"])
    name = str(etf_row.get("name") or symbol)
    asset_class = str(etf_row.get("asset_class") or "EQUITY").upper()

    if not token:
        settings = get_settings_map(conn)
        token = str(settings.get("finmind_api_key") or "").strip()

    today_d = date.today()
    end_d = _parse_iso_date(end_date, today_d)
    if end_d > today_d:
        end_d = today_d
    start_d = _parse_iso_date(start_date, end_d - timedelta(days=DEFAULT_RANGE_DAYS))
    if start_d > end_d:
        start_d = end_d - timedelta(days=DEFAULT_RANGE_DAYS)

    pad_start_d = start_d - timedelta(days=MA_PAD_CALENDAR_DAYS)
    issued_pad_start_d = start_d - timedelta(days=15)
    start_iso = start_d.isoformat()
    end_iso = end_d.isoformat()
    pad_start_iso = pad_start_d.isoformat()
    issued_pad_iso = issued_pad_start_d.isoformat()

    tier = detect_finmind_tier(token) if market == "TW" else "free"
    cached = _read_ticker_cache(symbol) or {}
    schema_old = int(cached.get("schema_v") or 0) < 2
    cache_fresh = (not force) and (not schema_old) and _is_fresh(cached.get("updated_at"), CACHE_TTL_HOURS)

    price_map: dict[str, Any] = dict(cached.get("price_by_date") or {})
    insti_map: dict[str, Any] = dict(cached.get("insti_by_date") or {})
    issued_map: dict[str, float] = dict(cached.get("issued_by_date") or {})
    margin_map: dict[str, Any] = dict(cached.get("margin_by_date") or {})
    sbl_short_map: dict[str, Any] = dict(cached.get("sbl_short_by_date") or {})
    nav_map: dict[str, float] = dict(cached.get("nav_by_date") or {})

    need_price = force or not cache_fresh or not price_map or min(price_map.keys()) > (pad_start_iso if pad_start_d.year >= 2015 else start_iso)
    need_chip = (market == "TW") and (
        force or schema_old or not cache_fresh or not insti_map or min(insti_map.keys()) > start_iso
    )
    need_issued = (market == "TW") and (
        force or schema_old or not cache_fresh or not issued_map or min(issued_map.keys()) > start_iso
    )
    need_nav = force or schema_old or not cache_fresh or not nav_map

    if need_price or need_chip or need_issued or need_nav:
        if not force and price_map and min(price_map.keys()) <= pad_start_iso:
            p_req_start = (_parse_iso_date(max(price_map.keys()), start_d) - timedelta(days=10)).isoformat()
        else:
            p_req_start = pad_start_iso

        if not force and not schema_old and insti_map and min(insti_map.keys()) <= start_iso:
            c_req_start = (_parse_iso_date(max(insti_map.keys()), start_d) - timedelta(days=10)).isoformat()
        else:
            c_req_start = start_iso

        if not force and not schema_old and issued_map and min(issued_map.keys()) <= start_iso:
            i_req_start = (_parse_iso_date(max(issued_map.keys()), start_d) - timedelta(days=15)).isoformat()
        else:
            i_req_start = issued_pad_iso

        with ThreadPoolExecutor(max_workers=5) as ex:
            futs: dict[str, Any] = {}
            if need_price:
                if market == "TW":
                    futs["price"] = ex.submit(_fetch_fm_price, symbol, p_req_start, end_iso, token)
                else:
                    futs["price"] = ex.submit(_fetch_yfinance_price, symbol, "US", p_req_start, end_iso)
            if market == "TW":
                if need_chip:
                    futs["insti"] = ex.submit(_fetch_fm_insti, symbol, c_req_start, end_iso, token)
                    futs["margin"] = ex.submit(_fetch_fm_margin, symbol, c_req_start, end_iso, token)
                    futs["sbl_short"] = ex.submit(_fetch_fm_sbl_short, symbol, c_req_start, end_iso, token)
                if need_issued:
                    futs["issued"] = ex.submit(_fetch_fm_shareholding, symbol, i_req_start, end_iso, token)
            if need_nav:
                futs["nav"] = ex.submit(_fetch_moneydj_nav, symbol, market)

            for key, fut in futs.items():
                try:
                    data = fut.result() or {}
                    if key == "price":
                        price_map = _merge_dict(price_map, data)
                    elif key == "insti":
                        insti_map = _merge_dict(insti_map, data)
                    elif key == "margin":
                        margin_map = _merge_dict(margin_map, data)
                    elif key == "sbl_short":
                        sbl_short_map = _merge_dict(sbl_short_map, data)
                    elif key == "issued":
                        issued_map = {**issued_map, **{k: float(v) for k, v in data.items()}}
                    elif key == "nav":
                        nav_map = {**nav_map, **{k: float(v) for k, v in data.items()}}
                except Exception as exc:
                    logger.warning("Chip fetch task %s failed for %s: %s", key, symbol, exc)
                    if key == "price" and not price_map:
                        raise

        _write_ticker_cache(symbol, {
            "symbol": symbol,
            "market": market,
            "schema_v": 2,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "price_by_date": price_map,
            "insti_by_date": insti_map,
            "issued_by_date": issued_map,
            "margin_by_date": margin_map,
            "sbl_short_by_date": sbl_short_map,
            "nav_by_date": nav_map,
        })

    visible_dates = sorted(d for d in price_map.keys() if start_iso <= d <= end_iso)
    db_metrics = _load_db_etf_metrics(conn, etf_id)
    merged_nav_map: dict[str, float] = {k: float(v) for k, v in nav_map.items()}
    for dt_k, m_row in db_metrics.items():
        if m_row.get("nav") is not None and float(m_row["nav"]) > 0:
            merged_nav_map[dt_k] = float(m_row["nav"])
    unit_divisor = 1000.0 if market == "TW" else 1.0
    creation_map = build_creation_map(issued_map, db_metrics, unit_divisor=unit_divisor)

    miss_twt72u = 0
    sbl_map: dict[str, dict[str, Any]] = {}
    if market == "TW" and visible_dates:
        twt72u_dates, miss_twt72u = ensure_twt72u_dates(
            visible_dates,
            max_fetch=backfill_days,
            retry_empty=(force or retry_empty_sbl),
        )
        for d in visible_dates:
            tw_row = twt72u_dates.get(d) or {}
            bal = (tw_row.get("stocks") or {}).get(symbol)
            sh_info = sbl_short_map.get(d) or {}
            sbl_map[d] = {
                "balance": bal,
                "short_balance": sh_info.get("short_balance"),
                "short_net": sh_info.get("short_net"),
            }

    sources_meta = {
        "token_tier": tier,
        "missing_official_dates": miss_twt72u,
        "price": "FinMind TaiwanStockPrice (含 MA240 前補 / yfinance 備援)" if market == "TW" else "yfinance 歷史日K線 (含 MA240 前補)",
        "nav": "MoneyDJ 歷史淨值 + 本機 SQLite etf_daily_metrics",
        "insti": "FinMind InstitutionalInvestorsBuySell (外資 / 自營商)" if market == "TW" else "美股 ETF 無台股三大法人資料",
        "creation": "FinMind TaiwanStockShareholding + 本機 SQLite etf_daily_metrics" if market == "TW" else "本機 SQLite etf_daily_metrics (每日累積)",
        "margin": "FinMind MarginPurchaseShortSale" if market == "TW" else "美股 ETF 無台股融資融券資料",
        "sbl": "TWSE TWT72U (借券餘額) + FinMind TaiwanDailyShortSaleBalances (借券賣出)" if market == "TW" else "美股 ETF 無台股借券資料",
        "coverage": {
            "price_days": len(visible_dates),
            "nav_days": sum(1 for d in visible_dates if d in merged_nav_map),
            "insti_days": sum(1 for d in visible_dates if d in insti_map),
            "creation_days": sum(1 for d in visible_dates if (creation_map.get(d) or {}).get("net") is not None),
            "margin_days": sum(1 for d in visible_dates if d in margin_map),
            "sbl_balance_days": sum(1 for d in visible_dates if (sbl_map.get(d) or {}).get("balance") is not None),
            "sbl_short_days": sum(1 for d in visible_dates if (sbl_map.get(d) or {}).get("short_balance") is not None),
        },
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }

    return {
        "etf_id": etf_id,
        "target": symbol,
        "name": name,
        "market": market,
        "asset_class": asset_class,
        "primary_unit": "lots" if market == "TW" else "shares",
        "start_date": start_iso,
        "end_date": end_iso,
        "price_by_date": price_map,
        "nav_by_date": merged_nav_map,
        "insti_by_date": insti_map,
        "creation_by_date": creation_map,
        "margin_by_date": margin_map,
        "sbl_by_date": sbl_map,
        "sources_meta": sources_meta,
    }


# ---------------------------------------------------------------------------
# Analytics engine (aligned series, MAs, FRVP, summary tables)
# ---------------------------------------------------------------------------

def compute_moving_averages(
    values: list[float | None],
    periods: tuple[int, ...] = MA_PERIODS,
) -> dict[int, list[float | None]]:
    n = len(values)
    out: dict[int, list[float | None]] = {}
    for p in periods:
        arr: list[float | None] = [None] * n
        window_sum = 0.0
        valid_cnt = 0
        for i in range(n):
            v = values[i]
            if v is not None:
                window_sum += v
                valid_cnt += 1
            if i >= p:
                old = values[i - p]
                if old is not None:
                    window_sum -= old
                    valid_cnt -= 1
            if i >= p - 1 and valid_cnt == p:
                arr[i] = round(window_sum / p, 2)
        out[p] = arr
    return out


def build_aligned_series(dataset: dict[str, Any]) -> list[dict[str, Any]]:
    price_map = dataset.get("price_by_date") or {}
    nav_map = dataset.get("nav_by_date") or {}
    insti_map = dataset.get("insti_by_date") or {}
    creation_map = dataset.get("creation_by_date") or {}
    margin_map = dataset.get("margin_by_date") or {}
    sbl_map = dataset.get("sbl_by_date") or {}
    start_iso = str(dataset.get("start_date") or "")
    end_iso = str(dataset.get("end_date") or "")

    all_dates = sorted(price_map.keys())
    if not all_dates:
        return []

    closes: list[float | None] = [price_map[d]["close"] for d in all_dates]
    vols: list[float | None] = [price_map[d]["volume"] for d in all_dates]
    ma_dict = compute_moving_averages(closes, MA_PERIODS)
    vma_dict = compute_moving_averages(vols, (5, 20))

    rows: list[dict[str, Any]] = []
    f_cum = c_cum = d_cum = ds_cum = dh_cum = m_cum = 0.0
    has_f = has_c = has_d = has_ds = has_dh = has_m = False
    prev_sbl_bal: float | None = None
    prev_sbl_sh: float | None = None

    for idx, dt in enumerate(all_dates):
        if start_iso and dt < start_iso:
            continue
        if end_iso and dt > end_iso:
            continue
        p = price_map[dt]
        prev_c = closes[idx - 1] if idx > 0 else (p["close"] - (p.get("spread") or 0.0))
        chg = (p["close"] - prev_c) if prev_c else 0.0
        chg_pct = ((chg / prev_c) * 100.0) if prev_c else 0.0

        inst = insti_map.get(dt) or {}
        f = inst.get("foreign") or {}
        dl = inst.get("dealer") or {}
        ds = inst.get("dealer_self") or {}
        dh = inst.get("dealer_hedge") or {}

        f_net = f.get("net")
        if f_net is not None:
            f_cum += f_net
            has_f = True

        cr = creation_map.get(dt) or {}
        c_net = cr.get("net")
        if c_net is not None:
            c_cum += c_net
            has_c = True

        d_net = dl.get("net")
        if d_net is not None:
            d_cum += d_net
            has_d = True

        ds_net = ds.get("net") if ds.get("net") is not None else dl.get("self_net")
        if ds_net is not None:
            ds_cum += ds_net
            has_ds = True

        dh_net = dh.get("net") if dh.get("net") is not None else dl.get("hedge_net")
        if dh_net is not None:
            dh_cum += dh_net
            has_dh = True

        mg_wrap = margin_map.get(dt) or {}
        mg = mg_wrap.get("margin") or {}
        sh = mg_wrap.get("short") or {}

        m_net = mg.get("net")
        if m_net is not None:
            m_cum += m_net
            has_m = True

        sbl = sbl_map.get(dt) or {}
        sbl_bal = sbl.get("balance")
        sbl_sh = sbl.get("short_balance")
        sbl_bal_chg = round(sbl_bal - prev_sbl_bal, 2) if (sbl_bal is not None and prev_sbl_bal is not None) else None
        sbl_sh_chg = sbl.get("short_net")
        if sbl_sh_chg is None and sbl_sh is not None and prev_sbl_sh is not None:
            sbl_sh_chg = round(sbl_sh - prev_sbl_sh, 2)
        if sbl_bal is not None:
            prev_sbl_bal = sbl_bal
        if sbl_sh is not None:
            prev_sbl_sh = sbl_sh
        sbl_ratio = round((sbl_sh / sbl_bal) * 100.0, 2) if (sbl_bal is not None and sbl_bal > 0 and sbl_sh is not None) else None

        raw_nav = _to_float(nav_map.get(dt))
        nav_val = (
            raw_nav
            if (raw_nav is not None and raw_nav > 0 and p["close"] > 0 and 0.3 <= (raw_nav / p["close"]) <= 3.0)
            else None
        )
        prem_disc = round((p["close"] - nav_val) / nav_val * 100.0, 2) if nav_val is not None else None

        rows.append({
            "date": dt,
            "open": p["open"],
            "high": p["high"],
            "low": p["low"],
            "close": p["close"],
            "nav": _r(nav_val, 4),
            "premium_discount_pct": prem_disc,
            "prev_close": round(prev_c, 2) if prev_c else None,
            "change": round(chg, 2),
            "change_pct": round(chg_pct, 2),
            "volume": p["volume"],
            "amount_yi": p["amount_yi"],
            "ma5": ma_dict[5][idx],
            "ma10": ma_dict[10][idx],
            "ma20": ma_dict[20][idx],
            "ma60": ma_dict[60][idx],
            "ma120": ma_dict[120][idx],
            "ma240": ma_dict[240][idx],
            "vol_ma5": vma_dict[5][idx],
            "vol_ma20": vma_dict[20][idx],
            "foreign_buy": _r(f.get("buy"), 2),
            "foreign_sell": _r(f.get("sell"), 2),
            "foreign_net": _r(f_net, 2),
            "foreign_cum": _r(f_cum, 2) if has_f else None,
            "creation_buy": _r(cr.get("buy"), 2),
            "creation_sell": _r(cr.get("sell"), 2),
            "creation_net": _r(c_net, 2),
            "creation_cum": _r(c_cum, 2) if has_c else None,
            "issued_lots": _r(cr.get("issued_lots"), 2),
            "dealer_buy": _r(dl.get("buy"), 2),
            "dealer_sell": _r(dl.get("sell"), 2),
            "dealer_net": _r(d_net, 2),
            "dealer_cum": _r(d_cum, 2) if has_d else None,
            "dealer_self_buy": _r(ds.get("buy"), 2),
            "dealer_self_sell": _r(ds.get("sell"), 2),
            "dealer_self_net": _r(ds_net, 2),
            "dealer_self_cum": _r(ds_cum, 2) if has_ds else None,
            "dealer_hedge_buy": _r(dh.get("buy"), 2),
            "dealer_hedge_sell": _r(dh.get("sell"), 2),
            "dealer_hedge_net": _r(dh_net, 2),
            "dealer_hedge_cum": _r(dh_cum, 2) if has_dh else None,
            "margin_buy": _r(mg.get("buy"), 2),
            "margin_sell": _r(mg.get("sell"), 2),
            "margin_net": _r(m_net, 2),
            "margin_cum": _r(m_cum, 2) if has_m else None,
            "margin_balance": _r(mg.get("balance"), 2),
            "short_buy": _r(sh.get("buy"), 2),
            "short_sell": _r(sh.get("sell"), 2),
            "short_net": _r(sh.get("net"), 2),
            "short_balance": _r(sh.get("balance"), 2),
            "sbl_balance": _r(sbl_bal, 2),
            "sbl_balance_chg": _r(sbl_bal_chg, 2),
            "sbl_short_balance": _r(sbl_sh, 2),
            "sbl_short_chg": _r(sbl_sh_chg, 2),
            "sbl_ratio_pct": _r(sbl_ratio, 2),
        })
    return rows


def compute_frvp(
    rows: list[dict[str, Any]],
    start_idx: int = 0,
    end_idx: int | None = None,
    bins: int = 40,
    value_area_pct: float = 0.70,
) -> dict[str, Any]:
    if not rows:
        return {
            "bins": [],
            "poc_price": None,
            "vah": None,
            "val": None,
            "total_vol": 0.0,
            "max_bin_vol": 0.0,
            "start_date": "",
            "end_date": "",
        }
    n = len(rows)
    s_i = max(0, min(int(start_idx or 0), n - 1))
    e_i = n - 1 if end_idx is None else max(s_i, min(int(end_idx), n - 1))
    sub = rows[s_i : e_i + 1]
    n_bins = max(10, min(int(bins or 40), 100))

    min_p = min(r["low"] for r in sub)
    max_p = max(r["high"] for r in sub)
    if max_p <= min_p:
        max_p = min_p + 1.0
    step = (max_p - min_p) / n_bins

    buckets = [
        {
            "idx": i,
            "low": round(min_p + i * step, 2),
            "high": round(min_p + (i + 1) * step, 2),
            "mid": round(min_p + (i + 0.5) * step, 2),
            "up_vol": 0.0,
            "down_vol": 0.0,
            "total_vol": 0.0,
            "is_poc": False,
            "in_va": False,
        }
        for i in range(n_bins)
    ]

    total_vol = 0.0
    for r in sub:
        v = float(r.get("volume") or 0.0)
        if v <= 0:
            continue
        total_vol += v
        is_up = float(r.get("close") or 0.0) >= float(r.get("open") or 0.0)
        lo = float(r["low"])
        hi = float(r["high"])
        span = hi - lo
        if span <= 1e-9:
            b_idx = min(n_bins - 1, max(0, int((r["close"] - min_p) / step)))
            if is_up:
                buckets[b_idx]["up_vol"] += v
            else:
                buckets[b_idx]["down_vol"] += v
            buckets[b_idx]["total_vol"] += v
        else:
            b0 = max(0, int((lo - min_p) / step))
            b1 = min(n_bins - 1, int((hi - min_p) / step))
            for bi in range(b0, b1 + 1):
                b_lo = min_p + bi * step
                b_hi = b_lo + step
                overlap = max(0.0, min(hi, b_hi) - max(lo, b_lo))
                if overlap <= 0:
                    continue
                share = v * (overlap / span)
                if is_up:
                    buckets[bi]["up_vol"] += share
                else:
                    buckets[bi]["down_vol"] += share
                buckets[bi]["total_vol"] += share

    poc_idx = max(range(n_bins), key=lambda i: buckets[i]["total_vol"])
    max_bin_vol = buckets[poc_idx]["total_vol"]
    buckets[poc_idx]["is_poc"] = True

    target_va = total_vol * value_area_pct
    va_vol = buckets[poc_idx]["total_vol"]
    buckets[poc_idx]["in_va"] = True
    lo_i = hi_i = poc_idx
    while va_vol < target_va and (lo_i > 0 or hi_i < n_bins - 1):
        left_v = buckets[lo_i - 1]["total_vol"] if lo_i > 0 else -1.0
        right_v = buckets[hi_i + 1]["total_vol"] if hi_i < n_bins - 1 else -1.0
        if right_v >= left_v and hi_i < n_bins - 1:
            hi_i += 1
            va_vol += buckets[hi_i]["total_vol"]
            buckets[hi_i]["in_va"] = True
        elif lo_i > 0:
            lo_i -= 1
            va_vol += buckets[lo_i]["total_vol"]
            buckets[lo_i]["in_va"] = True
        else:
            break

    for b in buckets:
        b["up_vol"] = round(b["up_vol"], 2)
        b["down_vol"] = round(b["down_vol"], 2)
        b["total_vol"] = round(b["total_vol"], 2)

    return {
        "start_date": sub[0]["date"],
        "end_date": sub[-1]["date"],
        "min_price": round(min_p, 2),
        "max_price": round(max_p, 2),
        "poc_price": buckets[poc_idx]["mid"],
        "vah": buckets[hi_i]["high"],
        "val": buckets[lo_i]["low"],
        "total_vol": round(total_vol, 2),
        "max_bin_vol": round(max_bin_vol, 2),
        "va_pct": round((va_vol / total_vol * 100.0), 1) if total_vol > 0 else 0.0,
        "bins": buckets,
    }


def _compute_streak(rows: list[dict[str, Any]], key: str, mode: str = "bs") -> str:
    vals = [r.get(key) for r in rows]
    idx = len(vals) - 1
    while idx >= 0 and vals[idx] is None:
        idx -= 1
    if idx < 0:
        return "—"
    v0 = float(vals[idx])
    if abs(v0) < 1e-9:
        return "持平"
    sign = 1 if v0 > 0 else -1
    cnt = 0
    while idx >= 0:
        v = vals[idx]
        if v is None:
            break
        if (v > 0 and sign > 0) or (v < 0 and sign < 0):
            cnt += 1
            idx -= 1
        else:
            break
    if mode == "inc":
        lbl = "連增" if sign > 0 else "連減"
    elif mode == "cr":
        lbl = "連申" if sign > 0 else "連贖"
    else:
        lbl = "連買" if sign > 0 else "連賣"
    return f"{lbl} {cnt} 天"


def _latest_non_null(rows: list[dict[str, Any]], key: str) -> float | None:
    for r in reversed(rows):
        if r.get(key) is not None:
            return r[key]
    return None


def compute_summary_tables(
    rows: list[dict[str, Any]],
    custom_start_idx: int = 0,
    custom_end_idx: int | None = None,
) -> dict[str, Any]:
    n = len(rows)
    if n == 0:
        return {"periods": [], "table1": [], "table2": [], "latest_close": None, "custom_range_label": ""}

    s_i = max(0, min(int(custom_start_idx or 0), n - 1))
    e_i = n - 1 if custom_end_idx is None else max(s_i, min(int(custom_end_idx), n - 1))
    latest_close = rows[-1]["close"]

    period_defs: list[tuple[str, str, list[dict[str, Any]], int | None]] = []
    for pkey, pdays, plbl in STAT_PERIODS:
        period_defs.append((pkey, plbl, rows[max(0, n - pdays) : n], pdays))
    custom_sub = rows[s_i : e_i + 1]
    period_defs.append(("custom", "自選區間", custom_sub, None))

    def _sum_field(sub: list[dict[str, Any]], key: str) -> float | None:
        vals = [r[key] for r in sub if r.get(key) is not None]
        return sum(vals) if vals else None

    def _sum_est_yi_from_lots(sub: list[dict[str, Any]], key: str) -> float | None:
        total = 0.0
        has_any = False
        for r in sub:
            v = r.get(key)
            c = r.get("close")
            if v is not None and c is not None:
                total += float(v) * float(c) / 1e5
                has_any = True
        return total if has_any else None

    def _period_vwap(sub: list[dict[str, Any]]) -> float | None:
        vol_sum = sum(float(r.get("volume") or 0.0) for r in sub)
        if vol_sum <= 0:
            return None
        amt_sum = sum(float(r.get("amount_yi") or 0.0) * 1e8 for r in sub)
        if amt_sum > 0:
            return amt_sum / (vol_sum * 1000.0)
        pv_sum = sum(float(r["close"]) * float(r.get("volume") or 0.0) for r in sub)
        return pv_sum / vol_sum

    def _build_row(
        row_id: str,
        label: str,
        net_key: str,
        streak_mode: str = "bs",
        balance_lots_key: str | None = None,
        is_subrow: bool = False,
    ) -> dict[str, Any]:
        values: dict[str, dict[str, float | None]] = {}
        for pkey, _, sub, _ in period_defs:
            vol_sum = sum(float(r.get("volume") or 0.0) for r in sub)
            lots_v = _sum_field(sub, net_key)
            if lots_v is None:
                values[pkey] = {"lots": None, "pct_vol": None, "est_yi": None}
                continue
            pct_v = (lots_v / vol_sum * 100.0) if vol_sum > 0 else None
            yi_v = _sum_est_yi_from_lots(sub, net_key)
            values[pkey] = {"lots": _r(lots_v, 0), "pct_vol": _r(pct_v, 2), "est_yi": _r(yi_v, 2)}

        out: dict[str, Any] = {
            "id": row_id,
            "label": label,
            "values": values,
            "streak": _compute_streak(rows, net_key, mode=streak_mode),
            "latest_balance_lots": _r(_latest_non_null(rows, balance_lots_key), 0) if balance_lots_key else None,
            "latest_balance_yi": None,
        }
        if is_subrow:
            out["is_subrow"] = True
        return out

    row_foreign = _build_row("foreign", "外資", "foreign_net", "bs")
    row_creation = _build_row("creation", "贖回/申購", "creation_net", "cr", balance_lots_key="issued_lots")
    row_dealer = _build_row("dealer", "自營商", "dealer_net", "bs")
    row_dealer_self = _build_row("dealer_self", "└ 自營商(自行買賣)", "dealer_self_net", "bs", is_subrow=True)
    row_dealer_hedge = _build_row("dealer_hedge", "└ 自營商(避險)", "dealer_hedge_net", "bs", is_subrow=True)
    row_margin = _build_row("margin", "融資", "margin_net", "inc", balance_lots_key="margin_balance")
    row_short = _build_row("short", "融券", "short_net", "inc", balance_lots_key="short_balance")
    row_sbl_bal = _build_row("sbl_balance", "借券餘額", "sbl_balance_chg", "inc", balance_lots_key="sbl_balance")
    row_sbl_sh = _build_row("sbl_short", "借券賣出", "sbl_short_chg", "inc", balance_lots_key="sbl_short_balance")

    # Composite chip score (±100): 外資+自營商 (45%) + 申購贖回 (35%) + 資券 (20%)
    score_values: dict[str, dict[str, float | None]] = {}
    for pkey, _, _, _ in period_defs:
        f_p = row_foreign["values"][pkey].get("pct_vol")
        d_p = row_dealer["values"][pkey].get("pct_vol")
        cr_p = row_creation["values"][pkey].get("pct_vol")
        mg_p = row_margin["values"][pkey].get("pct_vol")
        sh_p = row_short["values"][pkey].get("pct_vol")
        has_insti = (f_p is not None) or (d_p is not None)
        has_cr = cr_p is not None
        has_ms = (mg_p is not None) or (sh_p is not None)
        if not has_insti and not has_cr and not has_ms:
            score_values[pkey] = {"lots": None, "pct_vol": None, "est_yi": None}
            continue
        w_sum = 0.0
        acc = 0.0
        if has_insti:
            acc += 0.45 * (100.0 * math.tanh(((f_p or 0.0) + (d_p or 0.0)) / 12.0))
            w_sum += 0.45
        if has_cr:
            acc += 0.35 * (100.0 * math.tanh((cr_p or 0.0) / 15.0))
            w_sum += 0.35
        if has_ms:
            acc += 0.20 * (100.0 * math.tanh(((mg_p or 0.0) - (sh_p or 0.0)) / 6.0))
            w_sum += 0.20
        sc_r = _r(max(-100.0, min(100.0, acc / w_sum if w_sum > 0 else 0.0)), 1)
        score_values[pkey] = {"lots": sc_r, "pct_vol": sc_r, "est_yi": sc_r}

    row_score = {
        "id": "main_score",
        "label": "籌碼分數 (±100)",
        "values": score_values,
        "streak": "",
        "latest_balance_lots": None,
        "latest_balance_yi": None,
        "is_score": True,
    }

    table1 = [
        row_score,
        row_foreign,
        row_creation,
        row_dealer,
        row_dealer_self,
        row_dealer_hedge,
        row_margin,
        row_short,
        row_sbl_bal,
        row_sbl_sh,
    ]

    def _day_rep_price(r: dict[str, Any]) -> float | None:
        c = r.get("close")
        if c is None:
            return None
        cf = float(c)
        vol = float(r.get("volume") or 0.0)
        amt = float(r.get("amount_yi") or 0.0) * 1e8
        if vol > 0 and amt > 0:
            px = amt / (vol * 1000.0)
            lo = float(r.get("low") or 0.0)
            hi = float(r.get("high") or 0.0)
            if lo > 0 and hi >= lo:
                px = max(lo, min(hi, px))
            return px if px > 0 else cf
        return cf if cf > 0 else None

    def _participant_avg(
        sub: list[dict[str, Any]],
        net_key: str,
        buy_key: str | None = None,
        sell_key: str | None = None,
    ) -> float | None:
        valid = []
        for r in sub:
            nv = r.get(net_key)
            px = _day_rep_price(r)
            if nv is not None and px is not None and px > 0:
                valid.append((r, float(nv), px))
        if not valid:
            return None
        net_sum = sum(v for _, v, _ in valid)
        if abs(net_sum) > 1e-9:
            sign = 1 if net_sum > 0 else -1
            num = den = 0.0
            for _, v, px in valid:
                if (v > 0) == (sign > 0):
                    w = abs(v)
                    num += px * w
                    den += w
            if den > 0:
                return _r(num / den, 2)
        if buy_key and sell_key:
            num = den = 0.0
            for r, _, px in valid:
                w = abs(float(r.get(buy_key) or 0.0)) + abs(float(r.get(sell_key) or 0.0))
                if w > 0:
                    num += px * w
                    den += w
            if den > 0:
                return _r(num / den, 2)
        return None

    t2_foreign: dict[str, float | None] = {}
    t2_creation: dict[str, float | None] = {}
    t2_dealer: dict[str, float | None] = {}
    t2_margin: dict[str, float | None] = {}
    t2_sbl_short: dict[str, float | None] = {}
    t2_close: dict[str, float | None] = {}
    t2_vwap: dict[str, float | None] = {}

    for pkey, _, sub, _ in period_defs:
        t2_foreign[pkey] = _participant_avg(sub, "foreign_net", "foreign_buy", "foreign_sell")
        t2_creation[pkey] = _participant_avg(sub, "creation_net", "creation_buy", "creation_sell")
        t2_dealer[pkey] = _participant_avg(sub, "dealer_net", "dealer_buy", "dealer_sell")
        t2_margin[pkey] = _participant_avg(sub, "margin_net", "margin_buy", "margin_sell")
        t2_sbl_short[pkey] = _participant_avg(sub, "sbl_short_chg")
        closes_sub = [float(r["close"]) for r in sub if r.get("close") is not None]
        t2_close[pkey] = _r(sum(closes_sub) / len(closes_sub), 2) if closes_sub else None
        t2_vwap[pkey] = _r(_period_vwap(sub), 2)

    table2 = [
        {"id": "foreign_avg", "label": "外資均價", "fmt": "price", "values": t2_foreign},
        {"id": "creation_avg", "label": "贖回/申購均價", "fmt": "price", "values": t2_creation},
        {"id": "dealer_avg", "label": "自營商均價", "fmt": "price", "values": t2_dealer},
        {"id": "margin_avg", "label": "融資均價", "fmt": "price", "values": t2_margin},
        {"id": "sbl_short_avg", "label": "借券賣出均價", "fmt": "price", "values": t2_sbl_short},
        {"id": "close_avg", "label": "收盤價均價", "fmt": "price", "values": t2_close},
        {"id": "vwap", "label": "量加權均價", "fmt": "price", "values": t2_vwap},
    ]

    return {
        "periods": [{"key": k, "label": lbl, "days": d} for k, lbl, _, d in period_defs],
        "table1": table1,
        "table2": table2,
        "latest_close": _r(latest_close, 2),
        "latest_sbl_ratio_pct": _latest_non_null(rows, "sbl_ratio_pct"),
        "score_weights_note": "法人(外資+自營商) 45% + 贖回/申購 35% + 融資融券 20%",
        "custom_range_label": f"{custom_sub[0]['date']} ~ {custom_sub[-1]['date']} ({len(custom_sub)}日)" if custom_sub else "",
    }


def build_chip_payload(
    dataset: dict[str, Any],
    visible_start_idx: int = 0,
    visible_end_idx: int | None = None,
    frvp_bins: int = 40,
    frvp_start_idx: int | None = None,
    frvp_end_idx: int | None = None,
) -> dict[str, Any]:
    rows = build_aligned_series(dataset)
    if not rows:
        raise ValueError(f"查無 {dataset.get('target')} 在選定區間內之價量資料")
    n = len(rows)
    s_i = max(0, min(int(visible_start_idx or 0), n - 1))
    e_i = n - 1 if visible_end_idx is None else max(s_i, min(int(visible_end_idx), n - 1))
    f_s = s_i if frvp_start_idx is None else max(0, min(int(frvp_start_idx), n - 1))
    f_e = e_i if frvp_end_idx is None else max(f_s, min(int(frvp_end_idx), n - 1))
    summary = compute_summary_tables(rows, custom_start_idx=s_i, custom_end_idx=e_i)
    frvp = compute_frvp(rows, start_idx=f_s, end_idx=f_e, bins=frvp_bins)
    return {
        "status": "ok",
        "etf_id": dataset["etf_id"],
        "target": dataset["target"],
        "name": dataset["name"],
        "market": dataset["market"],
        "asset_class": dataset["asset_class"],
        "primary_unit": dataset["primary_unit"],
        "start_date": dataset["start_date"],
        "end_date": dataset["end_date"],
        "rows": rows,
        "summary": summary,
        "frvp": frvp,
        "sources_meta": dataset["sources_meta"],
    }


def build_chip_workbook_bytes(payload: dict[str, Any], unit: str = "est_yi", frvp_bins: int = 40) -> bytes:
    """Export 3-sheet formatted Excel workbook for ETF chip analysis."""
    wb = Workbook()
    hdr_fill = PatternFill("solid", fgColor="1B365D")
    hdr_font = Font(color="FFFFFF", bold=True, size=10)
    sub_fill = PatternFill("solid", fgColor="E2E8F0")
    sub_font = Font(bold=True, size=10)

    # Sheet 1: 籌碼統計摘要
    ws1 = wb.active
    ws1.title = "籌碼統計摘要"
    ws1.append([f"{payload['target']} {payload['name']} — 成交量籌碼分析摘要（單位：{unit}）"])
    ws1.merge_cells("A1:J1")
    ws1["A1"].font = Font(bold=True, size=12)
    ws1.append([f"區間：{payload['start_date']} ~ {payload['end_date']} | 最新收盤：{payload['summary'].get('latest_close')}"])
    ws1.append([])

    periods = payload["summary"]["periods"]
    t1_headers = ["項目"] + [p["label"] for p in periods] + ["連續", "最新餘額(張)"]
    ws1.append(t1_headers)
    for col_i in range(1, len(t1_headers) + 1):
        c = ws1.cell(row=4, column=col_i)
        c.fill = hdr_fill
        c.font = hdr_font
        c.alignment = Alignment(horizontal="center")

    for r in payload["summary"]["table1"]:
        vals = [r["label"]]
        for p in periods:
            vals.append((r["values"].get(p["key"]) or {}).get(unit))
        vals.append(r.get("streak") or "")
        vals.append(r.get("latest_balance_lots"))
        ws1.append(vals)

    ws1.append([])
    t2_headers = ["各週期平均價格"] + [p["label"] for p in periods]
    t2_row_idx = ws1.max_row + 1
    ws1.append(t2_headers)
    for col_i in range(1, len(t2_headers) + 1):
        c = ws1.cell(row=t2_row_idx, column=col_i)
        c.fill = sub_fill
        c.font = sub_font
        c.alignment = Alignment(horizontal="center")
    for r in payload["summary"]["table2"]:
        vals = [r["label"]] + [r["values"].get(p["key"]) for p in periods]
        ws1.append(vals)

    for col_i in range(1, ws1.max_column + 1):
        ws1.column_dimensions[get_column_letter(col_i)].width = 18 if col_i == 1 else 13

    # Sheet 2: 每日價量與籌碼明細
    ws2 = wb.create_sheet("每日價量與籌碼明細")
    cols = [
        ("date", "日期"), ("open", "開盤"), ("high", "最高"), ("low", "最低"), ("close", "收盤"),
        ("nav", "淨值"), ("premium_discount_pct", "折溢價%"),
        ("change", "漲跌"), ("change_pct", "漲跌幅%"), ("volume", "成交量"),
        ("ma5", "MA5"), ("ma10", "MA10"), ("ma20", "MA20"), ("ma60", "MA60"), ("ma120", "MA120"), ("ma240", "MA240"),
        ("foreign_buy", "外資買"), ("foreign_sell", "外資賣"), ("foreign_net", "外資淨"), ("foreign_cum", "外資累積"),
        ("creation_buy", "申購"), ("creation_sell", "贖回"), ("creation_net", "淨申贖"), ("creation_cum", "累積淨申贖"), ("issued_lots", "發行總張數"),
        ("dealer_buy", "自營買"), ("dealer_sell", "自營賣"), ("dealer_net", "自營淨"), ("dealer_cum", "自營累積"),
        ("dealer_self_net", "自營自行淨"), ("dealer_hedge_net", "自營避險淨"),
        ("margin_buy", "資買"), ("margin_sell", "資賣"), ("margin_net", "融資增減"), ("margin_cum", "融資累積"), ("margin_balance", "融資餘額"),
        ("sbl_balance", "借券餘額"), ("sbl_short_balance", "借券賣出餘額"), ("sbl_ratio_pct", "借券賣出比%"),
    ]
    ws2.append([lbl for _, lbl in cols])
    for col_i in range(1, len(cols) + 1):
        c = ws2.cell(row=1, column=col_i)
        c.fill = hdr_fill
        c.font = hdr_font
        c.alignment = Alignment(horizontal="center")
    for rw in payload["rows"]:
        ws2.append([rw.get(k) for k, _ in cols])
    ws2.freeze_panes = "B2"
    for col_i in range(1, len(cols) + 1):
        ws2.column_dimensions[get_column_letter(col_i)].width = 12

    # Sheet 3: FRVP價位分布
    ws3 = wb.create_sheet("FRVP價位分布")
    frvp = payload.get("frvp") or {}
    ws3.append([f"FRVP 區間：{frvp.get('start_date')} ~ {frvp.get('end_date')} | 分箱：{frvp_bins} | POC：{frvp.get('poc_price')} | VAH：{frvp.get('vah')} | VAL：{frvp.get('val')}"])
    ws3.append(["價位下限", "價位上限", "中價", "紅K量", "綠K量", "總量", "POC", "70% Value Area"])
    for col_i in range(1, 9):
        c = ws3.cell(row=2, column=col_i)
        c.fill = hdr_fill
        c.font = hdr_font
    for b in frvp.get("bins") or []:
        ws3.append([
            b["low"], b["high"], b["mid"], b["up_vol"], b["down_vol"], b["total_vol"],
            "★" if b["is_poc"] else "", "是" if b["in_va"] else "",
        ])
    for col_i in range(1, 9):
        ws3.column_dimensions[get_column_letter(col_i)].width = 14

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
