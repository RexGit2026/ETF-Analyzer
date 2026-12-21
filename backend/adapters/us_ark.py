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


class ArkAdapter(BaseHoldingAdapter):
    """ARK Invest daily holdings CSV downloader (ARKK, ARKW, ARKG, etc.)."""

    key = "us_ark"

    def fetch_latest(self, etf_row: dict[str, Any], settings: dict[str, str]) -> SnapshotResult:
        symbol = str(etf_row["symbol"]).strip().upper()
        cfg = etf_row.get("adapter_config", {}) or {}
        csv_name = str(cfg.get("csv_name") or f"ARK_INNOVATION_ETF_{symbol}_HOLDINGS.csv")
        urls = [
            f"https://ark-funds.com/wp-content/uploads/funds-etf-csv/{csv_name}",
            f"https://assets.ark-funds.com/fund-documents/funds-etf-csv/{csv_name}",
        ]
        last_err = None
        with httpx.Client(
            timeout=25.0,
            follow_redirects=True,
            headers=default_headers(referer="https://www.ark-funds.com/"),
        ) as client:
            for url in urls:
                try:
                    resp = client.get(url)
                    if resp.status_code != 200:
                        continue
                    text = resp.content.decode("utf-8-sig", errors="replace")
                    res = self.parse_csv(text, symbol)
                    if res.holdings:
                        return res
                except Exception as exc:
                    last_err = exc
        raise RuntimeError(f"ARK CSV unavailable for {symbol}: {last_err}")

    def parse_csv(self, text: str, symbol: str) -> SnapshotResult:
        reader = csv.DictReader(io.StringIO(text))
        holdings: list[HoldingRecord] = []
        as_of_date: str | None = None
        total_mv = 0.0

        for row in reader:
            company = str(row.get("company") or "").strip()
            if not company or company.lower().startswith("the principal risks"):
                continue
            if not as_of_date:
                as_of_date = parse_date_str(row.get("date"))
            ticker = str(row.get("ticker") or "").strip() or None
            cusip = str(row.get("cusip") or "").strip() or None
            shares = parse_number(row.get("shares"))
            mv = parse_number(row.get("market value ($)") or row.get("market value($)"))
            weight = parse_percent(row.get("weight (%)") or row.get("weight(%)"))
            if weight is None:
                continue
            if mv is not None:
                total_mv += mv
            htype = infer_holding_type(None, "EQUITY", company, ticker, cusip)
            ckey = normalize_constituent_key("US", htype, ticker, cusip, company)
            holdings.append(
                HoldingRecord(
                    constituent_key=ckey,
                    holding_type=htype,
                    name=company,
                    weight_pct=round(weight, 4),
                    ticker=ticker,
                    isin_or_cusip=cusip,
                    shares=shares,
                    market_value=mv,
                    currency="USD",
                )
            )

        if not holdings:
            raise RuntimeError(f"ARK CSV parsed 0 holdings for {symbol}")
        holdings.sort(key=lambda h: h.weight_pct, reverse=True)
        return SnapshotResult(
            as_of_date=as_of_date or datetime.now().strftime("%Y-%m-%d"),
            source_name="ark_csv",
            holdings=holdings,
            aum_native=round(total_mv, 2) if total_mv > 0 else None,
            status="OK",
        )
