from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from backend.adapters.base import (
    BaseHoldingAdapter,
    EtfMetricRecord,
    HoldingRecord,
    SnapshotResult,
    default_headers,
    normalize_constituent_key,
    parse_number,
    parse_percent,
)

logger = logging.getLogger(__name__)

_TST = timezone(timedelta(hours=8))


def _epoch_ms_to_date(val: Any) -> str | None:
    if val is None:
        return None
    try:
        ms = float(val)
        if ms == 0:
            return None
        return datetime.fromtimestamp(ms / 1000.0, _TST).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OSError):
        return None


class WantGooAdapter(BaseHoldingAdapter):
    """Tier-2 universal daily Taiwan ETF holdings adapter via WantGoo public JSON endpoint.

    Covers ~14 Taiwan issuers (Cathay, Capital, Fubon, FHTrust, CTBC, KGI, Nomura, Taishin,
    SinoPac, UOB, Mega, FSITC, FT, etc.) with exact daily shares, bonds, futures, cash & NAV.
    """

    key = "tw_wantgoo"

    def fetch_latest(self, etf_row: dict[str, Any], settings: dict[str, str]) -> SnapshotResult:
        symbol = str(etf_row["symbol"]).strip().upper()
        asset_class = str(etf_row.get("asset_class", "EQUITY")).upper()
        slug = symbol.lower()
        url = f"https://www.wantgoo.com/stock/etf/{slug}/all-constituent-combine-data"
        headers = default_headers(
            referer=f"https://www.wantgoo.com/stock/etf/{slug}/constituent",
            accept="application/json, text/plain, */*",
        )
        headers["X-Requested-With"] = "XMLHttpRequest"

        time.sleep(0.12)
        last_exc: Exception | None = None
        for attempt, backoff in enumerate((0.0, 0.8, 1.8)):
            if backoff > 0:
                time.sleep(backoff)
            try:
                with httpx.Client(timeout=20.0, follow_redirects=True, headers=headers) as client:
                    resp = client.get(url)
                if resp.status_code in (400, 404):
                    raise RuntimeError(f"WantGoo has no daily holdings for {symbol} (HTTP {resp.status_code})")
                if resp.status_code in (429, 500, 502, 503, 504):
                    last_exc = RuntimeError(f"WantGoo HTTP {resp.status_code} for {symbol}")
                    continue
                resp.raise_for_status()
                data = resp.json()
                res = self.parse_json(data, symbol, asset_class)
                if res.holdings:
                    return res
                raise RuntimeError(f"WantGoo returned 0 holdings for {symbol}")
            except RuntimeError as exc:
                if "has no daily holdings" in str(exc) or "returned 0 holdings" in str(exc):
                    raise
                last_exc = exc
            except (httpx.TimeoutException, httpx.TransportError, ValueError) as exc:
                last_exc = exc
                logger.debug("WantGoo attempt %d failed for %s: %s", attempt + 1, symbol, exc)
        raise RuntimeError(f"WantGoo failed for {symbol}: {last_exc}")

    def parse_json(self, data: Any, symbol: str, asset_class: str = "EQUITY") -> SnapshotResult:
        if not isinstance(data, dict):
            raise RuntimeError(f"WantGoo invalid JSON payload for {symbol}")

        as_of_date = _epoch_ms_to_date(data.get("date")) or datetime.now(_TST).strftime("%Y-%m-%d")

        nav_info = data.get("nav") if isinstance(data.get("nav"), dict) else {}
        nav_per_unit = parse_number(nav_info.get("navPerUnit"))
        out_units = parse_number(nav_info.get("outstandingUnits"))
        total_net_assets = parse_number(nav_info.get("totalNetAssets"))

        metrics: EtfMetricRecord | None = None
        if nav_per_unit or out_units or total_net_assets:
            metrics = EtfMetricRecord(
                as_of_date=as_of_date,
                nav=nav_per_unit,
                shares_outstanding=out_units,
                aum_native=total_net_assets,
                currency="TWD",
                source="wantgoo_daily",
            )

        holdings: list[HoldingRecord] = []

        # 1) Equities
        for item in data.get("stockHoldings") or []:
            if not isinstance(item, dict):
                continue
            code = str(item.get("stockCode") or "").strip().upper()
            name = str(item.get("stockName") or code).strip()
            weight = parse_percent(item.get("weight"))
            shares = parse_number(item.get("shares"))
            if not name or weight is None:
                continue
            is_tw_ticker = bool(re.match(r"^\d{4,6}[A-Z]?$", code))
            ckey = normalize_constituent_key("TW", "EQUITY", code or None, None, name)
            holdings.append(
                HoldingRecord(
                    constituent_key=ckey,
                    holding_type="EQUITY",
                    name=name,
                    weight_pct=round(weight, 4),
                    ticker=code or None,
                    shares=shares,
                    currency="TWD",
                    country="Taiwan" if is_tw_ticker else None,
                )
            )

        # 2) Bonds
        for item in data.get("bondHoldings") or []:
            if not isinstance(item, dict):
                continue
            isin = str(item.get("isin") or "").strip().upper() or None
            name = str(item.get("issuerName") or isin or "").strip()
            weight = parse_percent(item.get("weight"))
            coupon = parse_number(item.get("couponRate"))
            maturity = _epoch_ms_to_date(item.get("expiryDate"))
            par_val = parse_number(item.get("units"))
            mv = parse_number(item.get("marketValue"))
            ccy = str(item.get("currency") or "USD").strip().upper()
            if not name or weight is None:
                continue
            ckey = normalize_constituent_key("TW", "BOND", None, isin, name, coupon, maturity)
            holdings.append(
                HoldingRecord(
                    constituent_key=ckey,
                    holding_type="BOND",
                    name=name,
                    weight_pct=round(weight, 4),
                    isin_or_cusip=isin,
                    par_value=par_val,
                    market_value=mv,
                    currency=ccy,
                    country="United States" if "US TREASURY" in name.upper() or "UNITED STATES" in name.upper() else None,
                    coupon_rate=coupon,
                    maturity_date=maturity,
                )
            )

        # 3) Futures
        for item in data.get("futuresPositions") or []:
            if not isinstance(item, dict):
                continue
            code = str(item.get("contractCode") or "").strip().upper()
            target_name = str(item.get("targetName") or code).strip()
            weight = parse_percent(item.get("weight"))
            contracts = parse_number(item.get("contracts"))
            if not target_name or weight is None:
                continue
            ckey = f"DERIV:{code or target_name}"
            holdings.append(
                HoldingRecord(
                    constituent_key=ckey,
                    holding_type="DERIVATIVE",
                    name=target_name,
                    weight_pct=round(weight, 4),
                    ticker=code or None,
                    shares=contracts,
                    currency="TWD",
                    sector="期貨/衍生性商品",
                )
            )

        # 4) Underlying funds / ETFs
        for item in data.get("fundHoldings") or []:
            if not isinstance(item, dict):
                continue
            code = str(item.get("code") or item.get("fundCode") or item.get("stockCode") or "").strip().upper()
            name = str(item.get("name") or item.get("fundName") or item.get("stockName") or code).strip()
            weight = parse_percent(item.get("weight"))
            qty = parse_number(item.get("shares") or item.get("units"))
            if not name or weight is None:
                continue
            ckey = normalize_constituent_key("TW", "OTHER", code or None, None, name)
            holdings.append(
                HoldingRecord(
                    constituent_key=ckey,
                    holding_type="OTHER",
                    name=name,
                    weight_pct=round(weight, 4),
                    ticker=code or None,
                    shares=qty,
                    currency="TWD",
                )
            )

        # 5) Cash / other assets
        if total_net_assets and total_net_assets > 0:
            for item in data.get("otherAssets") or []:
                if not isinstance(item, dict):
                    continue
                atype = str(item.get("assetType") or "").strip()
                if "現金" not in atype and "CASH" not in atype.upper():
                    continue
                amount = parse_number(item.get("amount"))
                if amount is None or amount <= 0:
                    continue
                w = amount / total_net_assets * 100.0
                if not (0 < w <= 100):
                    continue
                ccy = str(item.get("currency") or "TWD").strip().upper()
                holdings.append(
                    HoldingRecord(
                        constituent_key=f"CASH:{ccy}",
                        holding_type="CASH",
                        name=f"現金 ({ccy})",
                        weight_pct=round(w, 4),
                        market_value=amount,
                        currency=ccy,
                        sector="現金/約當現金",
                    )
                )

        holdings.sort(key=lambda h: h.weight_pct, reverse=True)
        return SnapshotResult(
            as_of_date=as_of_date,
            source_name="wantgoo_daily",
            holdings=holdings,
            aum_native=total_net_assets,
            nav_native=nav_per_unit,
            metrics=metrics,
            status="OK" if holdings else "ERROR",
        )
