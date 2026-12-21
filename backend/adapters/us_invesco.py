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
    parse_date_str,
    parse_number,
    parse_percent,
)


class InvescoAdapter(BaseHoldingAdapter):
    """Invesco ETFs (QQQ, QQQM, etc.) holdings downloader."""

    key = "us_invesco"

    def fetch_latest(self, etf_row: dict[str, Any], settings: dict[str, str]) -> SnapshotResult:
        symbol = str(etf_row["symbol"]).strip().upper()
        urls = [
            f"https://www.invesco.com/us/financial-products/etfs/holdings/main/holdings/0?audienceType=Investor&action=download&ticker={symbol}",
            f"https://www.invesco.com/us/financial-products/etfs/holdings/files/{symbol}_holdings.csv",
        ]
        last_err = None
        with httpx.Client(
            timeout=25.0,
            follow_redirects=True,
            headers=default_headers(referer="https://www.invesco.com/us/financial-products/etfs/"),
        ) as client:
            for url in urls:
                try:
                    resp = client.get(url)
                    if resp.status_code != 200 or "html" in resp.headers.get("content-type", "").lower():
                        continue
                    text = resp.content.decode("utf-8-sig", errors="replace")
                    res = self.parse_csv(text, symbol)
                    if res.holdings:
                        return res
                except Exception as exc:
                    last_err = exc
        raise RuntimeError(f"Invesco CSV unavailable for {symbol}: {last_err}")

    def parse_csv(self, text: str, symbol: str) -> SnapshotResult:
        reader = csv.DictReader(io.StringIO(text))
        holdings: list[HoldingRecord] = []
        as_of_date: str | None = None
        for row in reader:
            clean = {str(k or "").strip(): str(v or "").strip() for k, v in row.items()}
            name = clean.get("Name") or clean.get("Holding") or ""
            if not name:
                continue
            ticker = clean.get("Holding Ticker") or clean.get("Ticker") or None
            if not as_of_date:
                as_of_date = parse_date_str(clean.get("As of Date") or clean.get("Date"))
            weight = parse_percent(clean.get("Weight") or clean.get("Weight (%)") or clean.get("% of Total Net Assets"))
            if weight is None:
                continue
            shares = parse_number(clean.get("Shares/Par Value") or clean.get("Shares"))
            mv = parse_number(clean.get("MarketValue") or clean.get("Market Value"))
            cusip = clean.get("Security Identifier") or clean.get("CUSIP") or None
            sector = clean.get("Sector") or None
            htype = infer_holding_type(clean.get("Class of Shares"), "EQUITY", name, ticker, cusip)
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
                    sector=sector,
                )
            )
        if not holdings:
            raise RuntimeError(f"Invesco CSV parsed 0 holdings for {symbol}")
        holdings.sort(key=lambda h: h.weight_pct, reverse=True)
        return SnapshotResult(
            as_of_date=as_of_date or datetime.now().strftime("%Y-%m-%d"),
            source_name="invesco_csv",
            holdings=holdings,
            status="OK",
        )
