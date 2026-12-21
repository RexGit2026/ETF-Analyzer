from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx

from backend.adapters.base import (
    BaseHoldingAdapter,
    HoldingRecord,
    SnapshotResult,
    default_headers,
    infer_holding_type,
    normalize_constituent_key,
    parse_date_str,
    parse_number,
    parse_percent,
)


class VanEckAdapter(BaseHoldingAdapter):
    """VanEck ETFs (SMH, etc.) official holdings JSON endpoint with fallback to SEC N-PORT."""

    key = "us_vaneck"

    def fetch_latest(self, etf_row: dict[str, Any], settings: dict[str, str]) -> SnapshotResult:
        symbol = str(etf_row["symbol"]).strip().upper()
        url = f"https://www.vaneck.com/us/en/Main/Holdings/{symbol.upper()}"
        with httpx.Client(
            timeout=20.0,
            follow_redirects=True,
            headers=default_headers(
                referer=f"https://www.vaneck.com/us/en/investments/semiconductor-etf-{symbol.lower()}/holdings/",
                accept="application/json, text/plain, */*",
            ),
        ) as client:
            resp = client.get(url)
            resp.raise_for_status()
            data = resp.json()

        items = data.get("data", {}).get("holdings", []) if isinstance(data, dict) else []
        if not items:
            raise RuntimeError(f"VanEck JSON returned no holdings for {symbol}")
        as_of_date = parse_date_str(data.get("data", {}).get("asOfDate")) or datetime.now().strftime("%Y-%m-%d")
        holdings: list[HoldingRecord] = []
        for item in items:
            name = str(item.get("name") or item.get("securityName") or "").strip()
            ticker = str(item.get("ticker") or "").strip() or None
            weight = parse_percent(item.get("weight") or item.get("percentOfNetAssets"))
            if not name or weight is None:
                continue
            shares = parse_number(item.get("shares") or item.get("quantity"))
            mv = parse_number(item.get("marketValue"))
            cusip = str(item.get("isin") or item.get("cusip") or "").strip() or None
            htype = infer_holding_type(None, "EQUITY", name, ticker, cusip)
            ckey = normalize_constituent_key("US", htype, ticker, cusip, name)
            holdings.append(
                HoldingRecord(
                    constituent_key=ckey,
                    holding_type=htype,
                    name=name,
                    weight_pct=round(weight, 4),
                    ticker=ticker,
                    isin_or_cusip=cusip,
                    shares=shares,
                    market_value=mv,
                    currency="USD",
                )
            )
        if not holdings:
            raise RuntimeError(f"VanEck parsed 0 holdings for {symbol}")
        holdings.sort(key=lambda h: h.weight_pct, reverse=True)
        return SnapshotResult(
            as_of_date=as_of_date,
            source_name="vaneck_json",
            holdings=holdings,
            status="OK",
        )
