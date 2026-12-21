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


class FugleOptionalAdapter(BaseHoldingAdapter):
    """Tier-3 optional Taiwan ETF holdings adapter via Fugle MarketData API (requires fugle_api_key)."""

    key = "tw_fugle"

    def fetch_latest(self, etf_row: dict[str, Any], settings: dict[str, str]) -> SnapshotResult:
        api_key = (settings.get("fugle_api_key") or "").strip()
        if not api_key:
            raise RuntimeError("Fugle API key not configured")
        symbol = str(etf_row["symbol"]).strip().upper()
        asset_class = str(etf_row.get("asset_class", "EQUITY")).upper()

        url = f"https://api.fugle.tw/marketdata/v1.0/stock/ownership/etf-holdings/{symbol}"
        with httpx.Client(timeout=20.0, headers={"X-API-KEY": api_key}) as client:
            resp = client.get(url)
            resp.raise_for_status()
            payload = resp.json()

        data = payload.get("data", payload) if isinstance(payload, dict) else []
        if not isinstance(data, list) or not data:
            raise RuntimeError(f"Fugle returned no holdings for {symbol}")
        # Take most recent date entry if multiple returned
        latest = data[0] if isinstance(data[0], dict) else {}
        as_of_date = parse_date_str(latest.get("date")) or datetime.now().strftime("%Y-%m-%d")
        rows = latest.get("constituents") or latest.get("holdings") or data
        holdings: list[HoldingRecord] = []
        for item in rows:
            if not isinstance(item, dict):
                continue
            code = str(item.get("symbol") or item.get("code") or "").strip()
            name = str(item.get("name") or code).strip()
            weight = parse_percent(item.get("weight"))
            shares = parse_number(item.get("shares") or item.get("quantity"))
            if not name or weight is None:
                continue
            htype = infer_holding_type(item.get("type"), asset_class, name, code)
            ckey = normalize_constituent_key("TW", htype, code or None, None, name)
            holdings.append(
                HoldingRecord(
                    constituent_key=ckey,
                    holding_type=htype,
                    name=name,
                    weight_pct=round(weight, 4),
                    ticker=code or None,
                    shares=shares if htype != "BOND" else None,
                    par_value=shares if htype == "BOND" else None,
                    currency="TWD",
                )
            )
        return SnapshotResult(
            as_of_date=as_of_date,
            source_name="fugle_api",
            holdings=holdings,
            status="OK" if holdings else "ERROR",
        )


class FinMindOptionalAdapter(BaseHoldingAdapter):
    """Tier-3 optional Taiwan ETF holdings adapter via FinMind API (requires finmind_api_key)."""

    key = "tw_finmind"

    def fetch_latest(self, etf_row: dict[str, Any], settings: dict[str, str]) -> SnapshotResult:
        token = (settings.get("finmind_api_key") or "").strip()
        if not token:
            raise RuntimeError("FinMind API token not configured")
        symbol = str(etf_row["symbol"]).strip().upper()
        asset_class = str(etf_row.get("asset_class", "EQUITY")).upper()

        with httpx.Client(timeout=20.0) as client:
            resp = client.get(
                "https://api.finmindtrade.com/api/v4/data",
                params={"dataset": "TaiwanETFHolding", "data_id": symbol, "token": token},
            )
            resp.raise_for_status()
            payload = resp.json()

        rows = payload.get("data", [])
        if not rows:
            raise RuntimeError(f"FinMind returned no holdings for {symbol}")
        latest_date = max(str(r.get("date", "")) for r in rows)
        latest_rows = [r for r in rows if str(r.get("date", "")) == latest_date]
        holdings: list[HoldingRecord] = []
        for item in latest_rows:
            code = str(item.get("stock_id") or "").strip()
            name = str(item.get("stock_name") or code).strip()
            weight = parse_percent(item.get("weight"))
            shares = parse_number(item.get("shares"))
            if not name or weight is None:
                continue
            htype = infer_holding_type(None, asset_class, name, code)
            ckey = normalize_constituent_key("TW", htype, code or None, None, name)
            holdings.append(
                HoldingRecord(
                    constituent_key=ckey,
                    holding_type=htype,
                    name=name,
                    weight_pct=round(weight, 4),
                    ticker=code or None,
                    shares=shares if htype != "BOND" else None,
                    par_value=shares if htype == "BOND" else None,
                    currency="TWD",
                )
            )
        return SnapshotResult(
            as_of_date=parse_date_str(latest_date) or datetime.now().strftime("%Y-%m-%d"),
            source_name="finmind_api",
            holdings=holdings,
            status="OK" if holdings else "ERROR",
        )
