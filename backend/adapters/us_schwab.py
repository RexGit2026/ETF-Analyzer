from __future__ import annotations

import csv
import io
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
    parse_number,
    parse_percent,
)


class SchwabAdapter(BaseHoldingAdapter):
    """Charles Schwab ETFs (SCHD, etc.) CSV holdings endpoint with fallback to SEC N-PORT."""

    key = "us_schwab"

    def fetch_latest(self, etf_row: dict[str, Any], settings: dict[str, str]) -> SnapshotResult:
        symbol = str(etf_row["symbol"]).strip().upper()
        url = f"https://www.schwabassetmanagement.com/allholdings/{symbol}"
        with httpx.Client(
            timeout=20.0,
            follow_redirects=True,
            headers=default_headers(referer="https://www.schwabassetmanagement.com/"),
        ) as client:
            resp = client.get(url)
            resp.raise_for_status()
            ctype = resp.headers.get("content-type", "").lower()
            if "html" in ctype:
                raise RuntimeError(f"Schwab endpoint returned HTML (delegating to SEC N-PORT) for {symbol}")
            text = resp.content.decode("utf-8-sig", errors="replace")

        reader = csv.DictReader(io.StringIO(text))
        holdings: list[HoldingRecord] = []
        for row in reader:
            clean = {str(k or "").strip(): str(v or "").strip() for k, v in row.items()}
            name = clean.get("Description") or clean.get("Name") or ""
            ticker = clean.get("Symbol") or clean.get("Ticker") or None
            weight = parse_percent(clean.get("% of Assets") or clean.get("Weight"))
            if not name or weight is None:
                continue
            shares = parse_number(clean.get("Shares/Par") or clean.get("Quantity"))
            mv = parse_number(clean.get("Market Value"))
            htype = infer_holding_type(None, "EQUITY", name, ticker)
            ckey = normalize_constituent_key("US", htype, ticker, None, name)
            holdings.append(
                HoldingRecord(
                    constituent_key=ckey,
                    holding_type=htype,
                    name=name,
                    weight_pct=round(weight, 4),
                    ticker=ticker,
                    shares=shares,
                    market_value=mv,
                    currency="USD",
                )
            )
        if not holdings:
            raise RuntimeError(f"Schwab CSV parsed 0 holdings for {symbol}")
        holdings.sort(key=lambda h: h.weight_pct, reverse=True)
        return SnapshotResult(
            as_of_date=datetime.now().strftime("%Y-%m-%d"),
            source_name="schwab_csv",
            holdings=holdings,
            status="OK",
        )
