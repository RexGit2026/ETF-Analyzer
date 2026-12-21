from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx

from backend.adapters.base import (
    BaseHoldingAdapter,
    HoldingRecord,
    SnapshotResult,
    infer_holding_type,
    normalize_constituent_key,
    parse_date_str,
    parse_number,
    parse_percent,
)


class FmpOptionalAdapter(BaseHoldingAdapter):
    """Tier-3 optional US ETF holdings adapter via Financial Modeling Prep API."""

    key = "us_fmp"

    def fetch_latest(self, etf_row: dict[str, Any], settings: dict[str, str]) -> SnapshotResult:
        api_key = (settings.get("fmp_api_key") or "").strip()
        if not api_key:
            raise RuntimeError("FMP API key not configured")
        symbol = str(etf_row["symbol"]).strip().upper()
        asset_class = str(etf_row.get("asset_class", "EQUITY")).upper()

        with httpx.Client(timeout=20.0) as client:
            resp = client.get(
                f"https://financialmodelingprep.com/api/v3/etf-holder/{symbol}",
                params={"apikey": api_key},
            )
            resp.raise_for_status()
            rows = resp.json()

        if not isinstance(rows, list) or not rows:
            raise RuntimeError(f"FMP returned no holdings for {symbol}")
        as_of_date = parse_date_str(rows[0].get("updated")) or datetime.now().strftime("%Y-%m-%d")
        holdings: list[HoldingRecord] = []
        for item in rows:
            ticker = str(item.get("asset") or "").strip() or None
            name = str(item.get("name") or ticker or "").strip()
            weight = parse_percent(item.get("weightPercentage"))
            if not name or weight is None:
                continue
            isin = str(item.get("isin") or item.get("cusip") or "").strip() or None
            shares = parse_number(item.get("sharesNumber"))
            mv = parse_number(item.get("marketValue"))
            htype = infer_holding_type(None, asset_class, name, ticker, isin)
            ckey = normalize_constituent_key("US", htype, ticker, isin, name)
            holdings.append(
                HoldingRecord(
                    constituent_key=ckey,
                    holding_type=htype,
                    name=name,
                    weight_pct=round(weight, 4),
                    ticker=ticker,
                    isin_or_cusip=isin,
                    shares=shares if htype != "BOND" else None,
                    par_value=shares if htype == "BOND" else None,
                    market_value=mv,
                    currency="USD",
                )
            )
        return SnapshotResult(
            as_of_date=as_of_date,
            source_name="fmp_api",
            holdings=holdings,
            status="OK" if holdings else "ERROR",
        )


class EodhdOptionalAdapter(BaseHoldingAdapter):
    """Tier-3 optional US ETF holdings adapter via EODHD Fundamentals API."""

    key = "us_eodhd"

    def fetch_latest(self, etf_row: dict[str, Any], settings: dict[str, str]) -> SnapshotResult:
        api_key = (settings.get("eodhd_api_key") or "").strip()
        if not api_key:
            raise RuntimeError("EODHD API key not configured")
        symbol = str(etf_row["symbol"]).strip().upper()
        asset_class = str(etf_row.get("asset_class", "EQUITY")).upper()

        with httpx.Client(timeout=20.0) as client:
            resp = client.get(
                f"https://eodhd.com/api/fundamentals/{symbol}.US",
                params={"api_token": api_key, "fmt": "json", "filter": "ETF_Data::Holdings"},
            )
            resp.raise_for_status()
            payload = resp.json()

        if not isinstance(payload, dict) or not payload:
            raise RuntimeError(f"EODHD returned no holdings for {symbol}")
        holdings: list[HoldingRecord] = []
        for code, item in payload.items():
            if not isinstance(item, dict):
                continue
            ticker = str(item.get("Code") or code).split(".")[0].strip() or None
            name = str(item.get("Name") or ticker or "").strip()
            weight = parse_percent(item.get("Assets_%"))
            if not name or weight is None:
                continue
            sector = str(item.get("Sector") or "").strip() or None
            country = str(item.get("Country") or "").strip() or None
            htype = infer_holding_type(None, asset_class, name, ticker)
            ckey = normalize_constituent_key("US", htype, ticker, None, name)
            holdings.append(
                HoldingRecord(
                    constituent_key=ckey,
                    holding_type=htype,
                    name=name,
                    weight_pct=round(weight, 4),
                    ticker=ticker,
                    currency="USD",
                    sector=sector,
                    country=country,
                )
            )
        return SnapshotResult(
            as_of_date=datetime.now().strftime("%Y-%m-%d"),
            source_name="eodhd_api",
            holdings=holdings,
            status="OK" if holdings else "ERROR",
        )
