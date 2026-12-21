from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx

from backend.adapters.base import EtfMetricRecord, default_headers, parse_date_str, parse_number

logger = logging.getLogger(__name__)

TWSE_ALL_ETF_URL = "https://mis.twse.com.tw/stock/data/all_etf.txt"


@dataclass
class TwEtfCatalogEntry:
    symbol: str
    name: str
    asset_class: str  # EQUITY | BOND | MULTI
    issuer: str
    metric: EtfMetricRecord


def _infer_tw_asset_class(symbol: str, name: str) -> str:
    if symbol.endswith("B") or any(k in name for k in ("債", "美債", "公債", "公司債", "金融債", "投等債")):
        return "BOND"
    return "EQUITY"


def fetch_tw_all_etf_catalog(timeout: float = 20.0) -> dict[str, TwEtfCatalogEntry]:
    """Fetch catalog + daily metrics (NAV, shares outstanding, unit change, premium/discount) for ALL ~366 TW ETFs."""
    results: dict[str, TwEtfCatalogEntry] = {}
    with httpx.Client(timeout=timeout, follow_redirects=True, headers=default_headers("https://mis.twse.com.tw/stock/etf_nav.jsp")) as client:
        resp = client.get(TWSE_ALL_ETF_URL)
        resp.raise_for_status()
        payload: dict[str, Any] = resp.json()

    fallback_date = datetime.now().strftime("%Y-%m-%d")
    for group in payload.get("a1", []):
        issuer_hint = str(group.get("refName") or "").strip()
        for item in group.get("msgArray", []):
            symbol = str(item.get("a", "")).strip().upper()
            if not symbol:
                continue
            name = str(item.get("b", "")).strip() or symbol
            shares_out = parse_number(item.get("c"))
            unit_change = parse_number(item.get("d"))
            market_price = parse_number(item.get("e"))
            est_nav = parse_number(item.get("f"))
            premium_discount = parse_number(item.get("g"))
            prev_nav = parse_number(item.get("h"))
            raw_date = item.get("i")
            as_of_date = parse_date_str(raw_date) or fallback_date

            nav = prev_nav if prev_nav and prev_nav > 0 else est_nav
            aum = None
            if shares_out is not None and nav is not None and shares_out > 0 and nav > 0:
                aum = round(shares_out * nav, 2)

            metric = EtfMetricRecord(
                as_of_date=as_of_date,
                nav=nav,
                market_price=market_price,
                shares_outstanding=shares_out,
                unit_change=unit_change,
                aum_native=aum,
                premium_discount_pct=premium_discount,
                currency="TWD",
                source="twse_mis_all_etf",
            )
            results[symbol] = TwEtfCatalogEntry(
                symbol=symbol,
                name=name,
                asset_class=_infer_tw_asset_class(symbol, name),
                issuer=issuer_hint,
                metric=metric,
            )
    return results


def fetch_tw_all_etf_metrics(timeout: float = 20.0) -> dict[str, EtfMetricRecord]:
    """Backwards-compatible wrapper returning symbol -> EtfMetricRecord."""
    return {sym: entry.metric for sym, entry in fetch_tw_all_etf_catalog(timeout=timeout).items()}
