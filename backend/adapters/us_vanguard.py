from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx

from backend.adapters.base import (
    BaseHoldingAdapter,
    EtfMetricRecord,
    HoldingRecord,
    SnapshotResult,
    default_headers,
    extract_bond_info_from_name,
    infer_holding_type,
    normalize_constituent_key,
    parse_date_str,
    parse_number,
    parse_percent,
)


class VanguardAdapter(BaseHoldingAdapter):
    """Vanguard JSON portfolio-holding API adapter (supports Equity & Bond ETFs)."""

    key = "us_vanguard"

    def fetch_latest(self, etf_row: dict[str, Any], settings: dict[str, str]) -> SnapshotResult:
        symbol = str(etf_row["symbol"]).strip().upper()
        asset_class = str(etf_row.get("asset_class", "EQUITY")).upper()
        cfg = etf_row.get("adapter_config", {}) or {}
        port_id = str(cfg.get("port_id") or "")
        asset_path = "bond" if asset_class == "BOND" else "stock"

        candidates = [
            f"https://investor.vanguard.com/vmf/api/{symbol}/portfolio-holding/{asset_path}.json?start=1&count=5000",
        ]
        if port_id:
            candidates.insert(0, f"https://investor.vanguard.com/vmf/api/{port_id}/portfolio-holding/{asset_path}.json?start=1&count=5000")

        last_err = None
        with httpx.Client(
            timeout=25.0,
            follow_redirects=True,
            headers=default_headers(
                referer=f"https://investor.vanguard.com/investment-products/etfs/profile/{symbol.lower()}",
                accept="application/json, text/plain, */*",
            ),
        ) as client:
            for url in candidates:
                try:
                    resp = client.get(url)
                    if resp.status_code != 200:
                        continue
                    data = resp.json()
                    res = self.parse_json(data, symbol, asset_class)
                    if res.holdings:
                        return res
                except Exception as exc:
                    last_err = exc
        raise RuntimeError(f"Vanguard JSON API unavailable for {symbol}: {last_err}")

    def parse_json(self, data: dict[str, Any], symbol: str, asset_class: str = "EQUITY") -> SnapshotResult:
        fund = data.get("fund", {}) if isinstance(data, dict) else {}
        entities = fund.get("entity", [])
        if not isinstance(entities, list) or not entities:
            raise RuntimeError(f"Vanguard JSON has no entities for {symbol}")

        as_of_date = parse_date_str(data.get("asOfDate") or fund.get("asOfDate")) or datetime.now().strftime("%Y-%m-%d")
        total_mv = 0.0
        holdings: list[HoldingRecord] = []
        for item in entities:
            if not isinstance(item, dict):
                continue
            name = str(item.get("longName") or item.get("shortName") or item.get("name") or "").strip()
            if not name:
                continue
            ticker = str(item.get("ticker") or "").strip() or None
            cusip = str(item.get("cusip") or item.get("isin") or item.get("sedol") or "").strip() or None
            weight = parse_percent(item.get("percentWeight") or item.get("weight"))
            if weight is None:
                continue
            shares = parse_number(item.get("sharesHeld") or item.get("parValue"))
            mv = parse_number(item.get("marketValue"))
            if mv is not None:
                total_mv += mv
            sector = str(item.get("sectorName") or item.get("sector") or "").strip() or None
            country = str(item.get("countryCode") or item.get("country") or "").strip() or None
            coupon = parse_number(item.get("couponRate"))
            maturity = parse_date_str(item.get("maturityDate"))
            rating = str(item.get("creditQuality") or "").strip() or None

            htype = infer_holding_type(item.get("assetClass"), asset_class, name, ticker, cusip)
            if htype == "BOND" and (coupon is None or maturity is None):
                c2, m2 = extract_bond_info_from_name(name)
                coupon = coupon if coupon is not None else c2
                maturity = maturity or m2

            ckey = normalize_constituent_key("US", htype, ticker, cusip, name, coupon, maturity)
            holdings.append(
                HoldingRecord(
                    constituent_key=ckey,
                    holding_type=htype,
                    name=name,
                    weight_pct=round(weight, 4),
                    ticker=ticker,
                    isin_or_cusip=cusip,
                    shares=shares if htype != "BOND" else None,
                    par_value=shares if htype == "BOND" else None,
                    market_value=mv,
                    currency="USD",
                    sector=sector,
                    country=country,
                    coupon_rate=coupon,
                    maturity_date=maturity,
                    credit_rating=rating,
                )
            )
        holdings.sort(key=lambda h: h.weight_pct, reverse=True)
        aum = round(total_mv, 2) if total_mv > 0 else None
        metrics = EtfMetricRecord(as_of_date=as_of_date, aum_native=aum, currency="USD", source="vanguard_json") if aum else None
        return SnapshotResult(
            as_of_date=as_of_date,
            source_name="vanguard_json",
            holdings=holdings,
            metrics=metrics,
            aum_native=aum,
            status="OK" if holdings else "ERROR",
        )
