from __future__ import annotations

import math
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from typing import Any

from backend.adapters.base import canonicalize_holding_key
from backend.services.market_data import (
    get_effective_fx_rate,
    get_latest_price_map,
    get_stock_issued_shares_map,
    normalize_tw_stock_name,
)

QTY_REL_EPS = 0.0005  # 0.05% tolerance for quantity rounding noise
WEIGHT_EPS = 0.0001   # 0.0001% weight tolerance
BASKET_REL_EPS = 0.5  # 0.5% tolerance to distinguish FLOW_DRIVEN vs ACTIVE_INCREASED/DECREASED
UNIT_CHANGE_EPS = 0.05  # 0.05% ETF unit change threshold for FLOW_DRIVEN tagging


def _safe_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
        return None if (math.isnan(f) or math.isinf(f)) else f
    except (TypeError, ValueError):
        return None


def _holding_qty(row: dict[str, Any]) -> float | None:
    if row.get("holding_type") == "BOND":
        p = _safe_float(row.get("par_value"))
        if p is not None:
            return p
    return _safe_float(row.get("shares")) if _safe_float(row.get("shares")) is not None else _safe_float(row.get("par_value"))


def _compute_concentration(weights: list[float]) -> tuple[float, float]:
    pos = sorted([w for w in weights if w > 0], reverse=True)
    cr10 = round(sum(pos[:10]), 4)
    hhi = round(sum(w * w for w in pos), 2)
    return cr10, hhi


def get_etf_snapshot_dates(conn: sqlite3.Connection, etf_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT as_of_date, source_name, total_holdings, total_weight_pct, aum_native, nav_native, status
        FROM snapshots
        WHERE etf_id = ? AND status IN ('OK', 'PARTIAL')
        ORDER BY as_of_date DESC
        """,
        (etf_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def _get_shares_outstanding_on(conn: sqlite3.Connection, etf_id: int, as_of_date: str) -> float | None:
    row = conn.execute(
        "SELECT shares_outstanding FROM etf_daily_metrics WHERE etf_id = ? AND as_of_date = ?",
        (etf_id, as_of_date),
    ).fetchone()
    if row and row["shares_outstanding"] and float(row["shares_outstanding"]) > 0:
        return float(row["shares_outstanding"])
    return None


def compute_etf_diff(
    conn: sqlite3.Connection,
    etf_id: int,
    from_date: str | None = None,
    to_date: str | None = None,
    exclude_cash: bool = False,
) -> dict[str, Any]:
    etf = conn.execute("SELECT * FROM etfs WHERE id = ?", (etf_id,)).fetchone()
    if not etf:
        raise ValueError(f"ETF id={etf_id} not found")
    etf_dict = dict(etf)

    snaps = get_etf_snapshot_dates(conn, etf_id)
    if not snaps:
        return {
            "etf": etf_dict,
            "from_date": None,
            "to_date": None,
            "available_dates": [],
            "has_comparison": False,
            "has_three_factor": False,
            "etf_unit_delta_pct": None,
            "summary": {
                "total_items": 0,
                "new_count": 0,
                "removed_count": 0,
                "increased_count": 0,
                "decreased_count": 0,
                "flow_driven_count": 0,
                "price_drift_count": 0,
                "unchanged_count": 0,
                "cr10_to": 0.0,
                "cr10_from": 0.0,
                "hhi_to": 0.0,
                "hhi_from": 0.0,
            },
            "items": [],
        }

    available_dates = [s["as_of_date"] for s in snaps]
    resolved_to = to_date if (to_date and to_date in available_dates) else available_dates[0]
    if from_date and from_date in available_dates:
        resolved_from = from_date
    else:
        older = [d for d in available_dates if d < resolved_to]
        resolved_from = older[0] if older else resolved_to

    has_comparison = resolved_from != resolved_to

    def load_holdings(dt: str) -> dict[str, dict[str, Any]]:
        sql = "SELECT * FROM holdings WHERE etf_id = ? AND as_of_date = ?"
        if exclude_cash:
            sql += " AND holding_type NOT IN ('CASH', 'DERIVATIVE')"
        rows = conn.execute(sql, (etf_id, dt)).fetchall()
        out: dict[str, dict[str, Any]] = {}
        for r in rows:
            d = dict(r)
            raw_key = str(d["constituent_key"])
            ck = canonicalize_holding_key(raw_key, d.get("ticker"), str(d.get("holding_type") or "EQUITY"))
            if ck in out:
                existing = out[ck]
                existing["weight_pct"] = float(existing.get("weight_pct") or 0.0) + float(d.get("weight_pct") or 0.0)
                for col in ("shares", "par_value", "market_value"):
                    if d.get(col) is not None:
                        existing[col] = float(existing.get(col) or 0.0) + float(d[col])
            else:
                d["constituent_key"] = ck
                d["_raw_key"] = raw_key
                out[ck] = d
        return out

    h_to = load_holdings(resolved_to)
    h_from = load_holdings(resolved_from) if has_comparison else {}

    # 3-factor detection using ETF shares_outstanding
    s_from = _get_shares_outstanding_on(conn, etf_id, resolved_from) if has_comparison else None
    s_to = _get_shares_outstanding_on(conn, etf_id, resolved_to)
    has_three_factor = bool(has_comparison and s_from and s_to and s_from > 0 and s_to > 0)
    etf_unit_delta_pct = round((s_to - s_from) / s_from * 100.0, 4) if has_three_factor else None

    fx_rate, _, _ = get_effective_fx_rate(conn)
    price_map = get_latest_price_map(conn, resolved_to)

    all_keys = set(h_to.keys()) | set(h_from.keys())
    items: list[dict[str, Any]] = []
    counts = defaultdict(int)

    for key in all_keys:
        r_from = h_from.get(key)
        r_to = h_to.get(key)
        ref = r_to or r_from
        assert ref is not None

        w_from = float(r_from["weight_pct"]) if r_from else 0.0
        w_to = float(r_to["weight_pct"]) if r_to else 0.0
        delta_w = round(w_to - w_from, 4)

        q_from = _holding_qty(r_from) if r_from else None
        q_to = _holding_qty(r_to) if r_to else None
        delta_q = None
        delta_q_pct = None
        if q_from is not None and q_to is not None:
            delta_q = q_to - q_from
            if q_from > 0:
                delta_q_pct = round(delta_q / q_from * 100.0, 4)

        mv_from = _safe_float(r_from.get("market_value")) if r_from else None
        mv_to = _safe_float(r_to.get("market_value")) if r_to else None

        # Basket ratio (holding quantity per ETF share)
        br_from = (q_from / s_from) if (q_from is not None and s_from) else None
        br_to = (q_to / s_to) if (q_to is not None and s_to) else None
        br_delta_pct = None
        if br_from is not None and br_to is not None and br_from > 0:
            br_delta_pct = round((br_to - br_from) / br_from * 100.0, 4)

        # Classification
        if not has_comparison:
            status = "SNAPSHOT"
        elif r_from is None and r_to is not None:
            status = "NEW"
            counts["new"] += 1
        elif r_from is not None and r_to is None:
            status = "REMOVED"
            counts["removed"] += 1
        else:
            if delta_q is None or q_from is None or q_from == 0:
                if abs(delta_w) > WEIGHT_EPS:
                    status = "PRICE_DRIFT_ONLY"
                    counts["price_drift"] += 1
                else:
                    status = "UNCHANGED"
                    counts["unchanged"] += 1
            elif abs(delta_q) / abs(q_from) <= QTY_REL_EPS:
                if abs(delta_w) > WEIGHT_EPS:
                    status = "PRICE_DRIFT_ONLY"
                    counts["price_drift"] += 1
                else:
                    status = "UNCHANGED"
                    counts["unchanged"] += 1
            elif has_three_factor and br_delta_pct is not None and abs(etf_unit_delta_pct or 0.0) > UNIT_CHANGE_EPS and abs(br_delta_pct) <= BASKET_REL_EPS:
                status = "FLOW_DRIVEN"
                counts["flow_driven"] += 1
            elif has_three_factor and br_delta_pct is not None:
                if br_delta_pct > 0:
                    status = "ACTIVE_INCREASED"
                    counts["increased"] += 1
                else:
                    status = "ACTIVE_DECREASED"
                    counts["decreased"] += 1
            else:
                if delta_q > 0:
                    status = "INCREASED"
                    counts["increased"] += 1
                else:
                    status = "DECREASED"
                    counts["decreased"] += 1

        # Estimated flow value (native ETF currency & TWD)
        est_flow_native = None
        if has_comparison:
            raw_key = str(ref.get("_raw_key") or key)
            price_info = price_map.get(key) or price_map.get(raw_key)
            if ref["holding_type"] == "EQUITY" and delta_q is not None and price_info:
                px, px_ccy = price_info
                flow_val = delta_q * px
                if px_ccy == etf_dict["currency"]:
                    est_flow_native = flow_val
                elif px_ccy == "USD" and etf_dict["currency"] == "TWD":
                    est_flow_native = flow_val * fx_rate
                elif px_ccy == "TWD" and etf_dict["currency"] == "USD":
                    est_flow_native = flow_val / fx_rate
            elif ref["holding_type"] == "EQUITY" and status == "NEW" and q_to is not None and price_info:
                px, px_ccy = price_info
                est_flow_native = q_to * px if px_ccy == etf_dict["currency"] else None
            elif ref["holding_type"] == "EQUITY" and status == "REMOVED" and q_from is not None and price_info:
                px, px_ccy = price_info
                est_flow_native = -q_from * px if px_ccy == etf_dict["currency"] else None
            elif mv_to is not None and mv_from is not None:
                est_flow_native = mv_to - mv_from
            elif status == "NEW" and mv_to is not None:
                est_flow_native = mv_to
            elif status == "REMOVED" and mv_from is not None:
                est_flow_native = -mv_from

        est_flow_twd = None
        if est_flow_native is not None:
            est_flow_twd = round(est_flow_native * (fx_rate if etf_dict["currency"] == "USD" else 1.0), 2)
            est_flow_native = round(est_flow_native, 2)

        items.append(
            {
                "constituent_key": key,
                "holding_type": ref["holding_type"],
                "ticker": ref["ticker"],
                "isin_or_cusip": ref["isin_or_cusip"],
                "name": ref["name"],
                "currency": ref["currency"] or etf_dict["currency"],
                "sector": ref["sector"],
                "country": ref["country"],
                "coupon_rate": _safe_float(ref["coupon_rate"]),
                "maturity_date": ref["maturity_date"],
                "credit_rating": ref["credit_rating"],
                "status": status,
                "weight_from": round(w_from, 4),
                "weight_to": round(w_to, 4),
                "delta_weight_pct": delta_w,
                "qty_from": q_from,
                "qty_to": q_to,
                "delta_qty": round(delta_q, 4) if delta_q is not None else None,
                "delta_qty_pct": delta_q_pct,
                "shares_from": _safe_float(r_from["shares"]) if r_from else None,
                "shares_to": _safe_float(r_to["shares"]) if r_to else None,
                "par_value_from": _safe_float(r_from["par_value"]) if r_from else None,
                "par_value_to": _safe_float(r_to["par_value"]) if r_to else None,
                "market_value_from": mv_from,
                "market_value_to": mv_to,
                "basket_ratio_from": round(br_from, 8) if br_from is not None else None,
                "basket_ratio_to": round(br_to, 8) if br_to is not None else None,
                "basket_delta_pct": br_delta_pct,
                "est_flow_native": est_flow_native,
                "est_flow_twd": est_flow_twd,
            }
        )

    # Sort primarily by current weight desc (removed items follow by prior weight)
    items.sort(key=lambda x: (x["weight_to"], x["weight_from"]), reverse=True)

    cr10_to, hhi_to = _compute_concentration([float(r["weight_pct"]) for r in h_to.values()])
    cr10_from, hhi_from = _compute_concentration([float(r["weight_pct"]) for r in h_from.values()]) if has_comparison else (0.0, 0.0)

    return {
        "etf": etf_dict,
        "from_date": resolved_from,
        "to_date": resolved_to,
        "available_dates": available_dates,
        "has_comparison": has_comparison,
        "has_three_factor": has_three_factor,
        "shares_outstanding_from": s_from,
        "shares_outstanding_to": s_to,
        "etf_unit_delta_pct": etf_unit_delta_pct,
        "summary": {
            "total_items": len(items),
            "new_count": counts["new"],
            "removed_count": counts["removed"],
            "increased_count": counts["increased"],
            "decreased_count": counts["decreased"],
            "flow_driven_count": counts["flow_driven"],
            "price_drift_count": counts["price_drift"],
            "unchanged_count": counts["unchanged"],
            "cr10_to": cr10_to,
            "cr10_from": cr10_from,
            "hhi_to": hhi_to,
            "hhi_from": hhi_from,
        },
        "items": items,
    }


def compute_aum_attribution(
    conn: sqlite3.Connection,
    etf_id: int,
    from_date: str | None = None,
    to_date: str | None = None,
) -> dict[str, Any]:
    """Zero-residual exact additive decomposition of ETF AUM change into Price/NAV vs Creation/Redemption Flow."""
    etf = conn.execute("SELECT * FROM etfs WHERE id = ?", (etf_id,)).fetchone()
    if not etf:
        raise ValueError(f"ETF id={etf_id} not found")
    etf_dict = dict(etf)
    fx_rate, _, _ = get_effective_fx_rate(conn)
    fx_mult = fx_rate if etf_dict["currency"] == "USD" else 1.0

    rows = conn.execute(
        """
        SELECT as_of_date, nav, market_price, shares_outstanding, unit_change, aum_native, premium_discount_pct, source
        FROM etf_daily_metrics
        WHERE etf_id = ?
        ORDER BY as_of_date ASC
        """,
        (etf_id,),
    ).fetchall()

    all_dates = [str(r["as_of_date"]) for r in rows]
    filtered = []
    for r in rows:
        dt = str(r["as_of_date"])
        if from_date and dt < from_date:
            continue
        if to_date and dt > to_date:
            continue
        nav = _safe_float(r["nav"]) or _safe_float(r["market_price"])
        shares = _safe_float(r["shares_outstanding"])
        aum = _safe_float(r["aum_native"])
        if aum is None and nav and shares and nav > 0 and shares > 0:
            aum = nav * shares
        elif nav is None and aum and shares and shares > 0:
            nav = aum / shares
        elif shares is None and aum and nav and nav > 0:
            shares = aum / nav

        if aum is not None and aum > 0 and shares is not None and nav is not None:
            filtered.append(
                {
                    "as_of_date": dt,
                    "nav": nav,
                    "market_price": _safe_float(r["market_price"]),
                    "shares_outstanding": shares,
                    "unit_change": _safe_float(r["unit_change"]),
                    "aum_native": aum,
                    "premium_discount_pct": _safe_float(r["premium_discount_pct"]),
                    "source": str(r["source"]),
                }
            )

    if len(filtered) < 2:
        latest = filtered[-1] if filtered else None
        return {
            "etf": etf_dict,
            "has_data": False,
            "available_dates": all_dates,
            "message": "至少需要兩個交易日／申報期的規模與單位數紀錄才能拆解價格與申購贖回貢獻度；系統會於每日同步時自動累積。",
            "latest_metric": latest,
            "series": filtered,
            "waterfall": [],
            "summary": None,
        }

    start = filtered[0]
    end = filtered[-1]
    cum_flow = 0.0
    cum_price = 0.0
    series: list[dict[str, Any]] = [
        {
            **start,
            "daily_aum_change": 0.0,
            "daily_flow_contrib": 0.0,
            "daily_price_contrib": 0.0,
            "cum_flow_contrib": 0.0,
            "cum_price_contrib": 0.0,
            "cum_total_change": 0.0,
        }
    ]

    for i in range(1, len(filtered)):
        prev = filtered[i - 1]
        cur = filtered[i]
        daily_total = cur["aum_native"] - prev["aum_native"]
        # Exact zero-residual decomposition:
        # flow_t = (S_t - S_{t-1}) * NAV_t
        # price_t = (AUM_t - AUM_{t-1}) - flow_t
        daily_flow = (cur["shares_outstanding"] - prev["shares_outstanding"]) * cur["nav"]
        daily_price = daily_total - daily_flow
        cum_flow += daily_flow
        cum_price += daily_price
        series.append(
            {
                **cur,
                "daily_aum_change": round(daily_total, 2),
                "daily_flow_contrib": round(daily_flow, 2),
                "daily_price_contrib": round(daily_price, 2),
                "cum_flow_contrib": round(cum_flow, 2),
                "cum_price_contrib": round(cum_price, 2),
                "cum_total_change": round(cur["aum_native"] - start["aum_native"], 2),
            }
        )

    total_change = end["aum_native"] - start["aum_native"]
    # Guard floating drift so cum_price + cum_flow == total_change strictly
    cum_price = total_change - cum_flow
    aum_start = start["aum_native"]
    aum_end = end["aum_native"]

    total_growth_pct = (total_change / aum_start * 100.0) if aum_start > 0 else 0.0
    price_contrib_pct = (cum_price / aum_start * 100.0) if aum_start > 0 else 0.0
    flow_contrib_pct = (cum_flow / aum_start * 100.0) if aum_start > 0 else 0.0

    abs_denom = abs(cum_price) + abs(cum_flow)
    price_driver_share_pct = (abs(cum_price) / abs_denom * 100.0) if abs_denom > 0 else 0.0
    flow_driver_share_pct = (abs(cum_flow) / abs_denom * 100.0) if abs_denom > 0 else 0.0

    unit_delta = end["shares_outstanding"] - start["shares_outstanding"]
    unit_delta_pct = (unit_delta / start["shares_outstanding"] * 100.0) if start["shares_outstanding"] > 0 else 0.0
    nav_delta_pct = ((end["nav"] - start["nav"]) / start["nav"] * 100.0) if start["nav"] > 0 else 0.0

    # Interpretation tag
    if cum_price < 0 and cum_flow > 0:
        behavior_tag = "越跌越買（逢低申購）"
    elif cum_price > 0 and cum_flow < 0:
        behavior_tag = "越漲越賣（獲利贖回）"
    elif cum_price > 0 and cum_flow > 0:
        behavior_tag = "價量齊揚（追價流入）"
    elif cum_price < 0 and cum_flow < 0:
        behavior_tag = "價跌量縮（同步失血）"
    else:
        behavior_tag = "持平整理"

    summary = {
        "from_date": start["as_of_date"],
        "to_date": end["as_of_date"],
        "data_points": len(filtered),
        "currency": etf_dict["currency"],
        "aum_start": round(aum_start, 2),
        "aum_end": round(aum_end, 2),
        "total_change_native": round(total_change, 2),
        "price_contrib_native": round(cum_price, 2),
        "flow_contrib_native": round(cum_flow, 2),
        "total_change_twd": round(total_change * fx_mult, 2),
        "price_contrib_twd": round(cum_price * fx_mult, 2),
        "flow_contrib_twd": round(cum_flow * fx_mult, 2),
        "total_growth_pct": round(total_growth_pct, 4),
        "price_contrib_pct": round(price_contrib_pct, 4),
        "flow_contrib_pct": round(flow_contrib_pct, 4),
        "price_driver_share_pct": round(price_driver_share_pct, 2),
        "flow_driver_share_pct": round(flow_driver_share_pct, 2),
        "shares_start": start["shares_outstanding"],
        "shares_end": end["shares_outstanding"],
        "unit_delta": unit_delta,
        "unit_delta_pct": round(unit_delta_pct, 4),
        "nav_start": round(start["nav"], 4),
        "nav_end": round(end["nav"], 4),
        "nav_delta_pct": round(nav_delta_pct, 4),
        "residual": round(total_change - (cum_price + cum_flow), 6),
        "behavior_tag": behavior_tag,
    }

    waterfall = [
        {"label": f"期初規模 ({start['as_of_date']})", "value": round(aum_start, 2), "kind": "total"},
        {"label": "價格/淨值貢獻", "value": round(cum_price, 2), "kind": "price"},
        {"label": "申購/贖回貢獻", "value": round(cum_flow, 2), "kind": "flow"},
        {"label": f"期末規模 ({end['as_of_date']})", "value": round(aum_end, 2), "kind": "total"},
    ]

    return {
        "etf": etf_dict,
        "has_data": True,
        "available_dates": all_dates,
        "latest_metric": end,
        "summary": summary,
        "waterfall": waterfall,
        "series": series,
    }


def compute_aum_flow_leaderboard(
    conn: sqlite3.Connection,
    market: str = "ALL",
    lookback_days: int = 30,
) -> dict[str, Any]:
    sql = "SELECT * FROM etfs WHERE is_active = 1"
    params: list[Any] = []
    if market in ("TW", "US"):
        sql += " AND market = ?"
        params.append(market)
    etfs = conn.execute(sql, params).fetchall()
    etf_by_id = {int(e["id"]): e for e in etfs}
    if not etf_by_id:
        return {
            "market": market,
            "lookback_days": lookback_days,
            "total_tracked": 0,
            "date_range": {"from_date": None, "to_date": None},
            "inflows": [],
            "outflows": [],
            "all_items": [],
        }

    # Preload valid metric dates per active ETF in one query
    m_sql = """
        SELECT m.etf_id, m.as_of_date, m.nav, m.market_price, m.shares_outstanding, m.aum_native
        FROM etf_daily_metrics m
        INNER JOIN etfs e ON e.id = m.etf_id
        WHERE e.is_active = 1
    """
    m_params: list[Any] = []
    if market in ("TW", "US"):
        m_sql += " AND e.market = ?"
        m_params.append(market)
    m_sql += " ORDER BY m.etf_id ASC, m.as_of_date ASC"

    valid_dates_by_etf: dict[int, list[str]] = defaultdict(list)
    for mr in conn.execute(m_sql, m_params).fetchall():
        nav = _safe_float(mr["nav"])
        if nav is None:
            nav = _safe_float(mr["market_price"])
        shares = _safe_float(mr["shares_outstanding"])
        aum = _safe_float(mr["aum_native"])
        if aum is None and nav is not None and shares is not None:
            aum = nav * shares
        elif nav is None and aum is not None and shares is not None and shares > 0:
            nav = aum / shares
        elif shares is None and aum is not None and nav is not None and nav > 0:
            shares = aum / nav
        if aum is not None and aum > 0 and shares is not None and nav is not None:
            valid_dates_by_etf[int(mr["etf_id"])].append(str(mr["as_of_date"]))

    eligible = {eid: dts for eid, dts in valid_dates_by_etf.items() if len(dts) >= 2 and eid in etf_by_id}
    if not eligible:
        return {
            "market": market,
            "lookback_days": lookback_days,
            "total_tracked": 0,
            "date_range": {"from_date": None, "to_date": None},
            "inflows": [],
            "outflows": [],
            "all_items": [],
        }

    ref_latest = date.fromisoformat(max(dts[-1] for dts in eligible.values()))
    cutoff = (ref_latest - timedelta(days=lookback_days)).isoformat()

    items: list[dict[str, Any]] = []
    for eid, dts in eligible.items():
        e = etf_by_id[eid]
        if lookback_days <= 10:
            end_dt = dts[-1]
            end_d = date.fromisoformat(end_dt)
            if (ref_latest - end_d).days > 7:
                continue
            start_idx = max(0, len(dts) - 1 - lookback_days)
            start_dt = dts[start_idx]
            max_span = lookback_days * 2 + 6
            if (end_d - date.fromisoformat(start_dt)).days > max_span:
                continue
            res = compute_aum_attribution(conn, eid, from_date=start_dt, to_date=end_dt)
        else:
            res = compute_aum_attribution(conn, eid, from_date=cutoff)

        if res["has_data"] and res["summary"]:
            s = res["summary"]
            items.append(
                {
                    "etf_id": eid,
                    "symbol": e["symbol"],
                    "name": e["name"],
                    "market": e["market"],
                    "asset_class": e["asset_class"],
                    "currency": e["currency"],
                    **s,
                }
            )

    inflows = sorted([i for i in items if i["flow_contrib_twd"] > 0], key=lambda x: x["flow_contrib_twd"], reverse=True)
    outflows = sorted([i for i in items if i["flow_contrib_twd"] < 0], key=lambda x: x["flow_contrib_twd"])
    pair_counts = Counter((i["from_date"], i["to_date"]) for i in items if i.get("from_date") and i.get("to_date"))
    if pair_counts:
        modal_from, modal_to = pair_counts.most_common(1)[0][0]
    else:
        modal_from, modal_to = None, None
    return {
        "market": market,
        "lookback_days": lookback_days,
        "total_tracked": len(items),
        "date_range": {
            "from_date": modal_from,
            "to_date": modal_to,
        },
        "inflows": inflows[:15],
        "outflows": outflows[:15],
        "all_items": sorted(items, key=lambda x: x["flow_contrib_twd"], reverse=True),
    }


def compute_constituent_history(
    conn: sqlite3.Connection, etf_id: int, constituent_key: str
) -> dict[str, Any]:
    all_rows = conn.execute(
        """
        SELECT h.constituent_key, h.as_of_date, h.name, h.ticker, h.holding_type, h.weight_pct, h.shares, h.par_value, h.market_value,
               m.shares_outstanding
        FROM holdings h
        LEFT JOIN etf_daily_metrics m ON h.etf_id = m.etf_id AND h.as_of_date = m.as_of_date
        WHERE h.etf_id = ?
        ORDER BY h.as_of_date ASC
        """,
        (etf_id,),
    ).fetchall()
    target_canon = canonicalize_holding_key(constituent_key, None, "EQUITY")
    rows = [
        r for r in all_rows
        if str(r["constituent_key"]) == constituent_key
        or canonicalize_holding_key(str(r["constituent_key"]), r["ticker"], str(r["holding_type"])) == target_canon
    ]
    points = []
    name = ""
    ticker = None
    htype = "EQUITY"
    for r in rows:
        name = r["name"]
        ticker = r["ticker"]
        htype = r["holding_type"]
        qty = _holding_qty(dict(r))
        so = _safe_float(r["shares_outstanding"])
        br = (qty / so) if (qty is not None and so and so > 0) else None
        points.append(
            {
                "as_of_date": r["as_of_date"],
                "weight_pct": float(r["weight_pct"]),
                "qty": qty,
                "market_value": _safe_float(r["market_value"]),
                "basket_ratio": round(br, 8) if br is not None else None,
            }
        )
    return {
        "etf_id": etf_id,
        "constituent_key": constituent_key,
        "name": name,
        "ticker": ticker,
        "holding_type": htype,
        "series": points,
    }


def compute_overlap_matrix(
    conn: sqlite3.Connection, etf_ids: list[int], exclude_cash: bool = True
) -> dict[str, Any]:
    etfs_info: list[dict[str, Any]] = []
    holdings_by_etf: dict[int, dict[str, dict[str, Any]]] = {}

    for eid in etf_ids:
        e = conn.execute("SELECT * FROM etfs WHERE id = ?", (eid,)).fetchone()
        if not e:
            continue
        snaps = get_etf_snapshot_dates(conn, eid)
        if not snaps:
            continue
        latest_dt = snaps[0]["as_of_date"]
        sql = "SELECT constituent_key, ticker, name, holding_type, weight_pct FROM holdings WHERE etf_id = ? AND as_of_date = ?"
        if exclude_cash:
            sql += " AND holding_type NOT IN ('CASH', 'DERIVATIVE')"
        rows = conn.execute(sql, (eid, latest_dt)).fetchall()
        wmap: dict[str, dict[str, Any]] = {}
        for r in rows:
            ck = canonicalize_holding_key(str(r["constituent_key"]), r["ticker"], str(r["holding_type"]))
            if ck in wmap:
                wmap[ck]["weight_pct"] += float(r["weight_pct"])
            else:
                d = dict(r)
                d["constituent_key"] = ck
                wmap[ck] = d
        holdings_by_etf[eid] = wmap
        etfs_info.append(
            {
                "id": int(e["id"]),
                "symbol": e["symbol"],
                "name": e["name"],
                "market": e["market"],
                "asset_class": e["asset_class"],
                "as_of_date": latest_dt,
                "holdings_count": len(wmap),
            }
        )

    matrix: list[list[float]] = []
    count_matrix: list[list[int]] = []
    pairs: list[dict[str, Any]] = []

    for i, ea in enumerate(etfs_info):
        row_pct = []
        row_cnt = []
        ha = holdings_by_etf[ea["id"]]
        for j, eb in enumerate(etfs_info):
            hb = holdings_by_etf[eb["id"]]
            common = set(ha.keys()) & set(hb.keys())
            if i == j:
                ov = round(sum(max(0.0, float(v["weight_pct"])) for v in ha.values()), 2)
                row_pct.append(min(100.0, ov))
                row_cnt.append(len(ha))
                continue
            ov_val = sum(min(max(0.0, float(ha[k]["weight_pct"])), max(0.0, float(hb[k]["weight_pct"]))) for k in common)
            row_pct.append(round(ov_val, 2))
            row_cnt.append(len(common))
            if i < j:
                shared = sorted(
                    [
                        {
                            "constituent_key": k,
                            "ticker": ha[k]["ticker"] or hb[k]["ticker"],
                            "name": ha[k]["name"],
                            "weight_a": round(float(ha[k]["weight_pct"]), 4),
                            "weight_b": round(float(hb[k]["weight_pct"]), 4),
                            "overlap_weight": round(min(float(ha[k]["weight_pct"]), float(hb[k]["weight_pct"])), 4),
                        }
                        for k in common
                    ],
                    key=lambda x: x["overlap_weight"],
                    reverse=True,
                )
                pairs.append(
                    {
                        "etf_a": ea["symbol"],
                        "etf_b": eb["symbol"],
                        "etf_a_id": ea["id"],
                        "etf_b_id": eb["id"],
                        "overlap_pct": round(ov_val, 2),
                        "shared_count": len(common),
                        "top_shared": shared[:30],
                    }
                )
        matrix.append(row_pct)
        count_matrix.append(row_cnt)

    return {
        "etfs": etfs_info,
        "matrix": matrix,
        "count_matrix": count_matrix,
        "pairs": sorted(pairs, key=lambda x: x["overlap_pct"], reverse=True),
    }


def compute_portfolio_lookthrough(
    conn: sqlite3.Connection,
    items: list[dict[str, Any]],
    display_currency: str = "TWD",
    exclude_cash: bool = False,
) -> dict[str, Any]:
    fx_rate, fx_date, fx_source = get_effective_fx_rate(conn)
    if not items:
        return {
            "display_currency": display_currency,
            "fx_rate": fx_rate,
            "fx_date": fx_date,
            "fx_source": fx_source,
            "total_value": 0.0,
            "allocations": [],
            "holdings": [],
            "asset_class_split": [],
            "currency_split": [],
            "sector_split": [],
        }

    # Resolve raw values in display currency
    resolved = []
    has_amount = any((i.get("input_mode") == "AMOUNT" and float(i.get("amount_native") or 0) > 0) for i in items)
    for item in items:
        eid = int(item["etf_id"])
        e = conn.execute("SELECT * FROM etfs WHERE id = ?", (eid,)).fetchone()
        if not e:
            continue
        snaps = get_etf_snapshot_dates(conn, eid)
        latest_dt = snaps[0]["as_of_date"] if snaps else None
        raw_ccy = str(item.get("currency") or e["currency"]).upper()
        if has_amount:
            amt = float(item.get("amount_native") or 0.0)
            if amt <= 0:
                continue
            if raw_ccy == display_currency:
                disp_val = amt
            elif raw_ccy == "USD" and display_currency == "TWD":
                disp_val = amt * fx_rate
            elif raw_ccy == "TWD" and display_currency == "USD":
                disp_val = amt / fx_rate
            else:
                disp_val = amt
        else:
            disp_val = max(0.0, float(item.get("weight_pct") or 0.0))
        if disp_val <= 0:
            continue
        resolved.append(
            {
                "etf_id": eid,
                "symbol": e["symbol"],
                "name": e["name"],
                "market": e["market"],
                "asset_class": e["asset_class"],
                "etf_currency": e["currency"],
                "as_of_date": latest_dt,
                "display_value": disp_val,
            }
        )

    total_val = sum(r["display_value"] for r in resolved)
    if total_val <= 0:
        return {
            "display_currency": display_currency,
            "fx_rate": fx_rate,
            "fx_date": fx_date,
            "fx_source": fx_source,
            "total_value": 0.0,
            "allocations": [],
            "holdings": [],
            "asset_class_split": [],
            "currency_split": [],
            "sector_split": [],
        }

    agg: dict[str, dict[str, Any]] = {}
    asset_split: dict[str, float] = defaultdict(float)
    ccy_split: dict[str, float] = defaultdict(float)
    sector_split: dict[str, float] = defaultdict(float)

    for r in resolved:
        pf_weight = r["display_value"] / total_val  # 0..1
        r["portfolio_weight_pct"] = round(pf_weight * 100.0, 4)
        r["display_value"] = round(r["display_value"], 2)
        if not r["as_of_date"]:
            asset_split[r["asset_class"]] += pf_weight * 100.0
            ccy_split[r["etf_currency"]] += pf_weight * 100.0
            continue

        sql = "SELECT * FROM holdings WHERE etf_id = ? AND as_of_date = ?"
        if exclude_cash:
            sql += " AND holding_type NOT IN ('CASH', 'DERIVATIVE')"
        rows = conn.execute(sql, (r["etf_id"], r["as_of_date"])).fetchall()
        sum_w = sum(max(0.0, float(h["weight_pct"])) for h in rows)
        norm_factor = (100.0 / sum_w) if (exclude_cash and sum_w > 0) else 1.0

        for h in rows:
            hw = max(0.0, float(h["weight_pct"])) * norm_factor
            contrib = pf_weight * hw  # percentage points of portfolio (sums to ~100)
            if contrib <= 0:
                continue
            ck = canonicalize_holding_key(str(h["constituent_key"]), h["ticker"], str(h["holding_type"]))
            h_ccy = str(h["currency"] or r["etf_currency"]).upper()
            h_type = str(h["holding_type"])
            h_sector = str(h["sector"] or ("固定收益/債券" if h_type == "BOND" else ("現金/約當現金" if h_type == "CASH" else "未分類")))

            asset_split[h_type] += contrib
            ccy_split[h_ccy] += contrib
            sector_split[h_sector] += contrib

            if ck not in agg:
                agg[ck] = {
                    "constituent_key": ck,
                    "ticker": h["ticker"],
                    "name": h["name"],
                    "holding_type": h_type,
                    "currency": h_ccy,
                    "sector": h_sector,
                    "effective_weight_pct": 0.0,
                    "effective_value": 0.0,
                    "sources": [],
                }
            agg[ck]["effective_weight_pct"] += contrib
            agg[ck]["effective_value"] += (contrib / 100.0) * total_val if has_amount else 0.0
            agg[ck]["sources"].append({"symbol": r["symbol"], "contrib_pct": round(contrib, 4)})

    holdings_out = []
    for v in agg.values():
        v["effective_weight_pct"] = round(v["effective_weight_pct"], 4)
        v["effective_value"] = round(v["effective_value"], 2) if has_amount else None
        v["sources"].sort(key=lambda s: s["contrib_pct"], reverse=True)
        holdings_out.append(v)
    holdings_out.sort(key=lambda x: x["effective_weight_pct"], reverse=True)

    return {
        "display_currency": display_currency,
        "has_amount": has_amount,
        "fx_rate": fx_rate,
        "fx_date": fx_date,
        "fx_source": fx_source,
        "total_value": round(total_val, 2) if has_amount else 100.0,
        "total_effective_weight_pct": round(sum(h["effective_weight_pct"] for h in holdings_out), 2),
        "allocations": resolved,
        "holdings": holdings_out[:100],
        "asset_class_split": sorted([{"name": k, "weight_pct": round(v, 2)} for k, v in asset_split.items()], key=lambda x: x["weight_pct"], reverse=True),
        "currency_split": sorted([{"name": k, "weight_pct": round(v, 2)} for k, v in ccy_split.items()], key=lambda x: x["weight_pct"], reverse=True),
        "sector_split": sorted([{"name": k, "weight_pct": round(v, 2)} for k, v in sector_split.items()], key=lambda x: x["weight_pct"], reverse=True)[:15],
    }


_FOREIGN_ETF_KEYWORDS = (
    "日本", "日經", "東證", "中國", "香港", "恒生", "滬深", "上証", "A50", "深証",
    "韓國", "KOSPI", "美國", "標普", "S&P", "NASDAQ", "納斯達克", "那斯達克",
    "道瓊", "費城", "北美", "歐洲", "印度", "越南", "澳洲", "全球", "世界",
    "亞太", "FANG", "MAG7", "ARK",
)
_FOREIGN_TICKER_SUFFIXES = (
    " JP", " JT", " HK", " CH", " CN", " KS", " KR", " US", " LN",
    " GY", " FP", " AU", " SG", " IN", " VN", " SS", " SZ",
)


def _is_foreign_equity_etf(etf_name: str, etf_market: str) -> bool:
    if str(etf_market).upper() == "US":
        return True
    nm = str(etf_name or "").upper()
    return any(k.upper() in nm for k in _FOREIGN_ETF_KEYWORDS)


def _has_foreign_ticker_suffix(ticker: str | None) -> bool:
    if not ticker:
        return False
    tk_up = str(ticker).strip().upper()
    return any(tk_up.endswith(suf) for suf in _FOREIGN_TICKER_SUFFIXES)


def compute_reverse_lookup(
    conn: sqlite3.Connection,
    query: str,
    target_market: str = "AUTO",
) -> dict[str, Any]:
    q = (query or "").strip()
    if not q:
        return {"query": "", "target_market": target_market, "total": 0, "summary": None, "matches": []}
    tm = (target_market or "AUTO").upper()
    q_up = q.upper()

    # Expand search terms via TWSE/TPEx stock directory so ticker <-> Chinese name always match
    combo_m = re.fullmatch(r"(\d{4,6}[A-Z]?)\s*([^\d\s].*)", q)
    combo_ticker = combo_m.group(1).upper() if combo_m else None
    dir_rows: list[Any] = []
    if tm != "US":
        try:
            lookup_tk = combo_ticker or q_up
            dir_rows = conn.execute(
                "SELECT ticker, name FROM tw_stock_directory WHERE ticker = ? OR norm_name = ?",
                (lookup_tk, normalize_tw_stock_name(q)),
            ).fetchall()
        except Exception:
            pass

    exact_tickers: list[str] = []
    for dr in dir_rows:
        tk = str(dr["ticker"]).strip().upper()
        if tk and tk not in exact_tickers:
            exact_tickers.append(tk)
    if combo_ticker and combo_ticker not in exact_tickers:
        exact_tickers.append(combo_ticker)
    if re.fullmatch(r"[A-Za-z0-9.\-]{1,10}", q) and q_up not in exact_tickers:
        exact_tickers.append(q_up)

    resolved_exact_tw = bool(dir_rows)
    exact_tickers_set = set(exact_tickers)
    exact_dir_names = {normalize_tw_stock_name(str(dr["name"])) for dr in dir_rows if dr["name"]}
    is_pure_ticker_query = bool(re.fullmatch(r"[A-Za-z0-9.\-]{1,10}", q)) or bool(combo_ticker)

    name_terms: list[str] = []

    def _add_name_term(term: str) -> None:
        t = (term or "").strip()
        if not t:
            return
        variants = [t]
        if "台" in t:
            variants.append(t.replace("台", "臺"))
        if "臺" in t:
            variants.append(t.replace("臺", "台"))
        for v in variants:
            if v not in name_terms:
                name_terms.append(v)

    for dr in dir_rows:
        _add_name_term(str(dr["name"]))
    if not (q.isdigit() and dir_rows):
        _add_name_term(q)

    norm_tw_name_terms = {t.replace("臺", "台").upper() for t in name_terms if not t.isdigit()}
    allow_isin_substr = len(q_up) >= 8 and bool(re.fullmatch(r"[A-Za-z0-9:\-]+", q_up))

    effective_tm = tm
    if tm == "AUTO":
        if dir_rows:
            effective_tm = "TW"
        elif re.fullmatch(r"[A-Za-z]{1,6}", q):
            effective_tm = "ALL"

    price_map = get_latest_price_map(conn)
    issued_map = get_stock_issued_shares_map(conn)
    fx_rate, _, _ = get_effective_fx_rate(conn)

    # Preload latest AUM per ETF in one query
    etf_aum_map: dict[int, float] = {}
    for mr in conn.execute(
        """
        SELECT m.etf_id, m.aum_native
        FROM etf_daily_metrics m
        INNER JOIN (
            SELECT etf_id, MAX(as_of_date) AS max_dt
            FROM etf_daily_metrics
            WHERE aum_native IS NOT NULL AND aum_native > 0
            GROUP BY etf_id
        ) x ON m.etf_id = x.etf_id AND m.as_of_date = x.max_dt
        """
    ).fetchall():
        etf_aum_map[int(mr["etf_id"])] = float(mr["aum_native"])

    # Preload latest and previous snapshot dates per ETF in ONE query (replaces 387+ queries)
    snap_dates_by_etf: dict[int, list[tuple[str, float | None]]] = defaultdict(list)
    for sr in conn.execute(
        """
        SELECT s.etf_id, s.as_of_date, s.aum_native
        FROM snapshots s
        INNER JOIN etfs e ON e.id = s.etf_id
        WHERE e.is_active = 1
        ORDER BY s.etf_id ASC, s.as_of_date DESC
        """
    ).fetchall():
        eid = int(sr["etf_id"])
        if len(snap_dates_by_etf[eid]) < 2:
            snap_dates_by_etf[eid].append((str(sr["as_of_date"]), _safe_float(sr["aum_native"])))

    if not snap_dates_by_etf:
        return {"query": q, "target_market": effective_tm, "total": 0, "summary": None, "matches": []}

    # Build bulk holding match SQL
    clauses: list[str] = []
    params: list[Any] = []
    for tk in exact_tickers:
        is_alpha_tk = bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9.\-]{0,9}", tk))
        if is_alpha_tk:
            clauses.append(
                "(UPPER(h.ticker) = ? OR UPPER(h.ticker) LIKE ? OR UPPER(h.constituent_key) IN (?, ?, ?) "
                "OR UPPER(h.constituent_key) LIKE ? OR UPPER(h.constituent_key) LIKE ?)"
            )
            params.extend([tk, f"{tk} %", f"TW:{tk}", f"US:{tk}", tk, f"TW:{tk} %", f"US:{tk} %"])
        else:
            # Pure-digit TW tickers MUST NOT match foreign exchange suffixes like '7751 JP' or '7751 JT'
            clauses.append("(UPPER(h.ticker) = ? OR UPPER(h.constituent_key) IN (?, ?, ?))")
            params.extend([tk, f"TW:{tk}", f"US:{tk}", tk])
    clauses.append("(UPPER(h.isin_or_cusip) = ? OR UPPER(h.constituent_key) = ?)")
    params.extend([q_up, f"BOND:{q_up}"])
    if allow_isin_substr:
        clauses.append("UPPER(h.isin_or_cusip) LIKE ?")
        params.append(f"%{q_up}%")
    for nt in name_terms:
        if nt.isdigit():
            clauses.append("(h.holding_type != 'BOND' AND h.name LIKE ?)")
        else:
            clauses.append("h.name LIKE ?")
        params.append(f"%{nt}%")

    raw_rows = conn.execute(
        f"""
        SELECT h.*, e.symbol AS etf_symbol, e.name AS etf_name, e.market AS etf_market,
               e.asset_class AS etf_asset_class, e.currency AS etf_currency
        FROM holdings h
        INNER JOIN etfs e ON e.id = h.etf_id
        WHERE e.is_active = 1
          AND ({' OR '.join(clauses)})
        ORDER BY h.weight_pct DESC
        """,
        params,
    ).fetchall()

    # Filter strictly to each ETF's latest snapshot date and apply cross-market disambiguation
    latest_hits: list[sqlite3.Row] = []
    prev_keys: set[tuple[int, str, str]] = set()
    for r in raw_rows:
        eid = int(r["etf_id"])
        slist = snap_dates_by_etf.get(eid)
        if not slist or str(r["as_of_date"]) != slist[0][0]:
            continue
        ht = str(r["holding_type"])
        tk_raw = str(r["ticker"] or "")
        tk_clean = tk_raw.strip().upper().split(" ")[0]
        ck_up = str(r["constituent_key"] or "").upper()
        if not tk_clean:
            m_ck = re.fullmatch(r"(?:TW|US):(\d{4,6}[A-Z]?)", ck_up)
            if m_ck:
                tk_clean = m_ck.group(1)
        nm_norm = str(r["name"] or "").replace("臺", "台").upper()
        nm_norm_strict = normalize_tw_stock_name(str(r["name"] or ""))
        isin_up = str(r["isin_or_cusip"] or "").strip().upper()
        is_foreign_etf = _is_foreign_equity_etf(str(r["etf_name"]), str(r["etf_market"]))

        # Guard against substring name collisions when querying an exact TW stock (e.g. 1303 南亞 vs 2408 南亞科 / 8046 南亞電路)
        if resolved_exact_tw and ht == "EQUITY":
            if tk_clean:
                if tk_clean not in exact_tickers_set:
                    continue
            else:
                if nm_norm_strict not in exact_dir_names:
                    continue
        elif is_pure_ticker_query and exact_tickers_set and ht == "EQUITY":
            matched_isin = isin_up == q_up or (allow_isin_substr and q_up in isin_up)
            if tk_clean and tk_clean not in exact_tickers_set and not matched_isin:
                continue

        if ht == "EQUITY":
            if effective_tm == "TW":
                if _has_foreign_ticker_suffix(tk_raw):
                    continue
                if is_foreign_etf and norm_tw_name_terms and not any(nt in nm_norm for nt in norm_tw_name_terms):
                    continue
            elif effective_tm == "US":
                is_us_holding = (
                    str(r["constituent_key"]).startswith("US:")
                    or tk_raw.strip().upper().endswith(" US")
                    or str(r["etf_market"]).upper() == "US"
                )
                if not is_us_holding:
                    continue

        latest_hits.append(r)
        if len(slist) > 1:
            prev_keys.add((eid, slist[1][0], str(r["constituent_key"])))

    # Batch-fetch previous-date holdings in ONE query per unique constituent key set
    prev_map: dict[tuple[int, str, str], dict[str, Any]] = {}
    if prev_keys:
        by_ck = sorted({k[2] for k in prev_keys})
        ph = ",".join("?" for _ in by_ck)
        p_eids = sorted({k[0] for k in prev_keys})
        ph_e = ",".join("?" for _ in p_eids)
        for pr in conn.execute(
            f"""
            SELECT etf_id, as_of_date, constituent_key, holding_type, weight_pct, shares, par_value
            FROM holdings
            WHERE etf_id IN ({ph_e}) AND constituent_key IN ({ph})
            """,
            [*p_eids, *by_ck],
        ).fetchall():
            key = (int(pr["etf_id"]), str(pr["as_of_date"]), str(pr["constituent_key"]))
            if key in prev_keys:
                prev_map[key] = dict(pr)

    matches: list[dict[str, Any]] = []
    for r in latest_hits:
        eid = int(r["etf_id"])
        slist = snap_dates_by_etf[eid]
        latest_dt = slist[0][0]
        prev_dt = slist[1][0] if len(slist) > 1 else None
        etf_aum = etf_aum_map.get(eid) or slist[0][1]
        etf_ccy = str(r["etf_currency"] or ("TWD" if r["etf_market"] == "TW" else "USD")).upper()

        ck = str(r["constituent_key"])
        prev_row = prev_map.get((eid, prev_dt, ck)) if prev_dt else None
        w_to = float(r["weight_pct"])
        w_from = float(prev_row["weight_pct"]) if prev_row else None
        q_to = _holding_qty(dict(r))
        q_from = _holding_qty(prev_row) if prev_row else None
        ht = str(r["holding_type"])
        tk_clean = str(r["ticker"] or "").strip().upper().split(" ")[0]
        px_info = price_map.get(ck)
        close_px = float(px_info[0]) if px_info else None
        px_ccy = str(px_info[1]).upper() if px_info else str(r["currency"] or etf_ccy).upper()

        effective_qty = q_to
        qty_is_estimated = False
        if ht == "EQUITY" and (effective_qty is None or effective_qty <= 0):
            if etf_aum and etf_aum > 0 and close_px and close_px > 0 and w_to > 0:
                aum_in_px_ccy = etf_aum
                if etf_ccy != px_ccy:
                    aum_in_px_ccy = (etf_aum * fx_rate) if (etf_ccy == "USD" and px_ccy == "TWD") else (etf_aum / fx_rate)
                effective_qty = round((aum_in_px_ccy * w_to / 100.0) / close_px, 0)
                qty_is_estimated = True

        row_issued = issued_map.get(tk_clean) if (ht == "EQUITY" and tk_clean and not _has_foreign_ticker_suffix(r["ticker"])) else None
        if row_issued and _is_foreign_equity_etf(str(r["etf_name"]), str(r["etf_market"])) and norm_tw_name_terms:
            nm_norm = str(r["name"] or "").replace("臺", "台").upper()
            if not any(nt in nm_norm for nt in norm_tw_name_terms):
                row_issued = None
        pct_of_issued = (
            round(effective_qty / row_issued * 100.0, 4)
            if (effective_qty is not None and row_issued and row_issued > 0)
            else None
        )
        est_mv = (
            round(effective_qty * close_px, 2)
            if (effective_qty is not None and close_px and close_px > 0)
            else _safe_float(r["market_value"])
        )

        matches.append(
            {
                "etf_id": eid,
                "etf_symbol": r["etf_symbol"],
                "etf_name": r["etf_name"],
                "market": r["etf_market"],
                "asset_class": r["etf_asset_class"],
                "as_of_date": latest_dt,
                "prev_date": prev_dt,
                "constituent_key": ck,
                "ticker": r["ticker"],
                "name": r["name"],
                "holding_type": ht,
                "weight_pct": round(w_to, 4),
                "delta_weight_pct": round(w_to - w_from, 4) if w_from is not None else None,
                "qty": q_to,
                "effective_qty": effective_qty,
                "qty_is_estimated": qty_is_estimated,
                "delta_qty": round(q_to - q_from, 4) if (q_to is not None and q_from is not None) else None,
                "est_market_value": est_mv,
                "pct_of_issued": pct_of_issued,
                "issued_shares": row_issued,
                "coupon_rate": _safe_float(r["coupon_rate"]),
                "maturity_date": r["maturity_date"],
            }
        )
    matches.sort(key=lambda x: x["weight_pct"], reverse=True)

    # Compute aggregated ownership summary for the primary equity target
    equity_counts: dict[str, int] = defaultdict(int)
    equity_sample: dict[str, dict[str, Any]] = {}
    for m in matches:
        if m["holding_type"] == "EQUITY":
            ck = m["constituent_key"]
            equity_counts[ck] += 1
            if ck not in equity_sample:
                equity_sample[ck] = m

    summary: dict[str, Any] | None = None
    if equity_counts:
        primary_key = max(equity_counts.items(), key=lambda kv: kv[1])[0]
        ref = equity_sample[primary_key]
        p_ticker = str(ref.get("ticker") or "").strip().upper().split(" ")[0]
        p_market = "TW" if primary_key.startswith("TW:") else "US"
        p_px_info = price_map.get(primary_key)
        p_price = float(p_px_info[0]) if p_px_info else None
        p_ccy = str(p_px_info[1]).upper() if p_px_info else ("TWD" if p_market == "TW" else "USD")
        p_issued = issued_map.get(p_ticker) if (p_ticker and not _has_foreign_ticker_suffix(ref.get("ticker"))) else None

        seen_etfs: set[int] = set()
        exact_etf_count = 0
        estimated_etf_count = 0
        missing_qty_etf_count = 0
        total_exact_shares = 0.0
        total_combined_shares = 0.0
        total_delta_shares = 0.0
        has_delta = False

        for m in matches:
            if m["constituent_key"] != primary_key or m["etf_id"] in seen_etfs:
                continue
            seen_etfs.add(m["etf_id"])
            if m["qty"] is not None and m["qty"] > 0:
                exact_etf_count += 1
                total_exact_shares += float(m["qty"])
                total_combined_shares += float(m["qty"])
            elif m["qty_is_estimated"] and m["effective_qty"] is not None:
                estimated_etf_count += 1
                total_combined_shares += float(m["effective_qty"])
            else:
                missing_qty_etf_count += 1
            if m["delta_qty"] is not None:
                total_delta_shares += float(m["delta_qty"])
                has_delta = True

        summary = {
            "target_key": primary_key,
            "target_ticker": p_ticker or None,
            "target_name": ref.get("name"),
            "market": p_market,
            "currency": p_ccy,
            "multi_target": len(equity_counts) > 1,
            "distinct_targets": len(equity_counts),
            "etf_count": len(seen_etfs),
            "exact_etf_count": exact_etf_count,
            "estimated_etf_count": estimated_etf_count,
            "missing_qty_etf_count": missing_qty_etf_count,
            "issued_shares": p_issued,
            "latest_price": p_price,
            "total_exact_shares": round(total_exact_shares, 0),
            "total_combined_shares": round(total_combined_shares, 0),
            "total_delta_shares": round(total_delta_shares, 0) if has_delta else None,
            "exact_pct_of_issued": round(total_exact_shares / p_issued * 100.0, 4) if (p_issued and p_issued > 0) else None,
            "combined_pct_of_issued": round(total_combined_shares / p_issued * 100.0, 4) if (p_issued and p_issued > 0) else None,
            "total_est_market_value": round(total_combined_shares * p_price, 2) if (p_price and p_price > 0) else None,
        }

    return {"query": q, "target_market": effective_tm, "total": len(matches), "summary": summary, "matches": matches}


def compute_resonance(
    conn: sqlite3.Connection,
    market: str = "ALL",
    lookback_days: int = 14,
    etf_symbols: list[str] | None = None,
    holding_type: str = "ALL",
    min_etf_count: int = 1,
    sort_by: str = "etf_count",
    keyword: str = "",
    limit: int = 30,
) -> dict[str, Any]:
    cutoff = (datetime.now().date() - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    sql = "SELECT * FROM etfs WHERE is_active = 1"
    params: list[Any] = []
    if market in ("TW", "US"):
        sql += " AND market = ?"
        params.append(market)
    if etf_symbols:
        syms_up = [s.strip().upper() for s in etf_symbols if s.strip()]
        if syms_up:
            ph = ",".join("?" for _ in syms_up)
            sql += f" AND UPPER(symbol) IN ({ph})"
            params.extend(syms_up)
    etfs = conn.execute(sql, params).fetchall()

    buy_agg: dict[str, dict[str, Any]] = {}
    sell_agg: dict[str, dict[str, Any]] = {}
    compared_etfs = 0
    ht_filter = (holding_type or "ALL").upper()
    kw = (keyword or "").strip().lower()

    for e in etfs:
        eid = int(e["id"])
        snaps = get_etf_snapshot_dates(conn, eid)
        if len(snaps) < 2:
            continue
        to_dt = snaps[0]["as_of_date"]
        window_older = [s["as_of_date"] for s in snaps if s["as_of_date"] < to_dt and s["as_of_date"] >= cutoff]
        from_dt = window_older[-1] if window_older else snaps[1]["as_of_date"]
        diff = compute_etf_diff(conn, eid, from_date=from_dt, to_date=to_dt, exclude_cash=True)
        if not diff["has_comparison"]:
            continue
        compared_etfs += 1
        for item in diff["items"]:
            st = item["status"]
            ck = item["constituent_key"]
            it_ht = str(item["holding_type"] or "").upper()
            if ht_filter in ("EQUITY", "BOND") and it_ht != ht_filter:
                continue
            if kw and kw not in f"{item['ticker'] or ''} {item['name'] or ''}".lower():
                continue
            if st in ("NEW", "INCREASED", "ACTIVE_INCREASED"):
                bucket = buy_agg.setdefault(
                    ck,
                    {
                        "constituent_key": ck,
                        "ticker": item["ticker"],
                        "name": item["name"],
                        "holding_type": item["holding_type"],
                        "etf_count": 0,
                        "total_est_flow_twd": 0.0,
                        "avg_delta_weight_pct": 0.0,
                        "etfs": [],
                    },
                )
                bucket["etf_count"] += 1
                bucket["total_est_flow_twd"] += item["est_flow_twd"] or 0.0
                bucket["avg_delta_weight_pct"] += item["delta_weight_pct"]
                bucket["etfs"].append({"symbol": e["symbol"], "market": e["market"], "status": st, "delta_weight_pct": item["delta_weight_pct"], "est_flow_twd": item["est_flow_twd"]})
            elif st in ("REMOVED", "DECREASED", "ACTIVE_DECREASED"):
                bucket = sell_agg.setdefault(
                    ck,
                    {
                        "constituent_key": ck,
                        "ticker": item["ticker"],
                        "name": item["name"],
                        "holding_type": item["holding_type"],
                        "etf_count": 0,
                        "total_est_flow_twd": 0.0,
                        "avg_delta_weight_pct": 0.0,
                        "etfs": [],
                    },
                )
                bucket["etf_count"] += 1
                bucket["total_est_flow_twd"] += item["est_flow_twd"] or 0.0
                bucket["avg_delta_weight_pct"] += item["delta_weight_pct"]
                bucket["etfs"].append({"symbol": e["symbol"], "market": e["market"], "status": st, "delta_weight_pct": item["delta_weight_pct"], "est_flow_twd": item["est_flow_twd"]})

    def finalize(d: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for v in d.values():
            if v["etf_count"] < min_etf_count:
                continue
            if v["etf_count"] > 0:
                v["avg_delta_weight_pct"] = round(v["avg_delta_weight_pct"] / v["etf_count"], 4)
                v["total_est_flow_twd"] = round(v["total_est_flow_twd"], 2)
            out.append(v)
        if sort_by == "flow":
            out.sort(key=lambda x: (abs(x["total_est_flow_twd"]), x["etf_count"]), reverse=True)
        else:
            out.sort(key=lambda x: (x["etf_count"], abs(x["total_est_flow_twd"])), reverse=True)
        return out[:limit]

    return {
        "market": market,
        "lookback_days": lookback_days,
        "holding_type": ht_filter,
        "min_etf_count": min_etf_count,
        "sort_by": sort_by,
        "compared_etfs": compared_etfs,
        "consensus_buys": finalize(buy_agg),
        "consensus_sells": finalize(sell_agg),
    }


def compute_breakdown(
    conn: sqlite3.Connection,
    etf_id: int,
    as_of_date: str | None = None,
    compare_date: str | None = None,
) -> dict[str, Any]:
    etf = conn.execute("SELECT * FROM etfs WHERE id = ?", (etf_id,)).fetchone()
    if not etf:
        raise ValueError(f"ETF id={etf_id} not found")
    etf_dict = dict(etf)
    snaps = get_etf_snapshot_dates(conn, etf_id)
    if not snaps:
        return {"etf": etf_dict, "has_data": False, "available_dates": []}

    available_dates = [s["as_of_date"] for s in snaps]
    resolved_to = as_of_date if (as_of_date and as_of_date in available_dates) else available_dates[0]
    older = [d for d in available_dates if d < resolved_to]
    resolved_from = compare_date if (compare_date and compare_date in available_dates) else (older[0] if older else None)

    def load_rows(dt: str) -> list[dict[str, Any]]:
        rows = conn.execute("SELECT * FROM holdings WHERE etf_id = ? AND as_of_date = ?", (etf_id, dt)).fetchall()
        return [dict(r) for r in rows]

    rows_to = load_rows(resolved_to)
    rows_from = load_rows(resolved_from) if resolved_from else []

    sector_to: dict[str, float] = defaultdict(float)
    sector_from: dict[str, float] = defaultdict(float)
    country_to: dict[str, float] = defaultdict(float)
    rating_to: dict[str, float] = defaultdict(float)
    asset_type_to: dict[str, dict[str, Any]] = defaultdict(lambda: {"weight": 0.0, "mv": 0.0, "count": 0})
    asset_type_from: dict[str, float] = defaultdict(float)
    maturity_buckets: dict[str, float] = {"<3Y": 0.0, "3-7Y": 0.0, "7-10Y": 0.0, "10-20Y": 0.0, "20Y+": 0.0, "未知/現金": 0.0}

    HOLDING_TYPE_ZH = {
        "EQUITY": "股票",
        "BOND": "債券",
        "DERIVATIVE": "期貨/衍生性商品",
        "CASH": "現金及約當資產",
        "OTHER": "其他資產",
    }

    ref_date = datetime.strptime(resolved_to, "%Y-%m-%d").date()
    coupon_weighted_sum = 0.0
    coupon_weight_total = 0.0

    for r in rows_to:
        w = float(r["weight_pct"])
        ht = str(r["holding_type"] or "OTHER")
        asset_type_to[ht]["weight"] += w
        asset_type_to[ht]["mv"] += _safe_float(r.get("market_value")) or 0.0
        asset_type_to[ht]["count"] += 1
        sec = r["sector"] or ("債券" if ht == "BOND" else ("現金/期貨" if ht in ("CASH", "DERIVATIVE") else "未分類"))
        sector_to[sec] += w
        cty = r["country"] or ("Taiwan" if etf_dict["market"] == "TW" and ht == "EQUITY" else "未知")
        country_to[cty] += w
        if r["credit_rating"]:
            rating_to[str(r["credit_rating"])] += w
        cpn = _safe_float(r["coupon_rate"])
        if cpn is not None and w > 0:
            coupon_weighted_sum += cpn * w
            coupon_weight_total += w
        mat = r["maturity_date"]
        if mat and ht == "BOND":
            try:
                years = (datetime.strptime(mat, "%Y-%m-%d").date() - ref_date).days / 365.25
                if years < 3:
                    maturity_buckets["<3Y"] += w
                elif years < 7:
                    maturity_buckets["3-7Y"] += w
                elif years < 10:
                    maturity_buckets["7-10Y"] += w
                elif years < 20:
                    maturity_buckets["10-20Y"] += w
                else:
                    maturity_buckets["20Y+"] += w
            except ValueError:
                maturity_buckets["未知/現金"] += w
        elif ht == "BOND":
            maturity_buckets["未知/現金"] += w

    for r in rows_from:
        ht = str(r["holding_type"] or "OTHER")
        asset_type_from[ht] += float(r["weight_pct"])
        sec = r["sector"] or ("債券" if ht == "BOND" else ("現金/期貨" if ht in ("CASH", "DERIVATIVE") else "未分類"))
        sector_from[sec] += float(r["weight_pct"])

    all_sectors = set(sector_to.keys()) | set(sector_from.keys())
    sectors = sorted(
        [
            {
                "name": s,
                "weight_to": round(sector_to[s], 2),
                "weight_from": round(sector_from[s], 2) if resolved_from else None,
                "delta": round(sector_to[s] - sector_from[s], 2) if resolved_from else None,
            }
            for s in all_sectors
        ],
        key=lambda x: x["weight_to"],
        reverse=True,
    )

    all_hts = set(asset_type_to.keys()) | set(asset_type_from.keys())
    asset_summary = sorted(
        [
            {
                "holding_type": ht,
                "label": HOLDING_TYPE_ZH.get(ht, ht),
                "count": asset_type_to[ht]["count"],
                "weight_to": round(asset_type_to[ht]["weight"], 2),
                "weight_from": round(asset_type_from[ht], 2) if resolved_from else None,
                "delta": round(asset_type_to[ht]["weight"] - asset_type_from[ht], 2) if resolved_from else None,
                "market_value_to": round(asset_type_to[ht]["mv"], 2) if asset_type_to[ht]["mv"] else None,
            }
            for ht in all_hts
        ],
        key=lambda x: x["weight_to"],
        reverse=True,
    )

    # Concentration history
    conc_history = []
    for s in reversed(snaps):
        dt = s["as_of_date"]
        ws = [float(x["weight_pct"]) for x in conn.execute("SELECT weight_pct FROM holdings WHERE etf_id = ? AND as_of_date = ? AND holding_type NOT IN ('CASH', 'DERIVATIVE')", (etf_id, dt)).fetchall()]
        cr10, hhi = _compute_concentration(ws)
        conc_history.append({"as_of_date": dt, "cr10": cr10, "hhi": hhi, "count": len(ws)})

    return {
        "etf": etf_dict,
        "has_data": True,
        "as_of_date": resolved_to,
        "compare_date": resolved_from,
        "available_dates": available_dates,
        "sectors": sectors,
        "asset_summary": asset_summary,
        "countries": sorted([{"name": k, "weight_pct": round(v, 2)} for k, v in country_to.items()], key=lambda x: x["weight_pct"], reverse=True),
        "maturity_buckets": [{"bucket": k, "weight_pct": round(v, 2)} for k, v in maturity_buckets.items()],
        "credit_ratings": sorted([{"name": k, "weight_pct": round(v, 2)} for k, v in rating_to.items()], key=lambda x: x["weight_pct"], reverse=True),
        "weighted_avg_coupon_pct": round(coupon_weighted_sum / coupon_weight_total, 3) if coupon_weight_total > 0 else None,
        "concentration_history": conc_history,
    }
