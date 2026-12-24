from __future__ import annotations

import logging
import re
import threading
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
_wantgoo_rate_lock = threading.Lock()
_last_request_ts = 0.0
_MIN_INTERVAL_SEC = 0.45
_shared_client: httpx.Client | None = None
_session_warmed = False


def _get_shared_client(refresh: bool = False) -> httpx.Client:
    """Return a shared cookie-warmed httpx.Client; refresh when WantGoo returns burst HTTP 400/429."""
    global _shared_client, _session_warmed
    if refresh and _shared_client is not None:
        try:
            _shared_client.close()
        except Exception:
            pass
        _shared_client = None
        _session_warmed = False

    if _shared_client is None:
        hdrs = default_headers(
            referer="https://www.wantgoo.com/stock/etf/00878/constituent",
            accept="application/json, text/plain, */*",
        )
        hdrs["X-Requested-With"] = "XMLHttpRequest"
        _shared_client = httpx.Client(timeout=20.0, follow_redirects=True, headers=hdrs)

    if not _session_warmed:
        try:
            _shared_client.get(
                "https://www.wantgoo.com/stock/etf/00878/constituent",
                headers={"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"},
            )
            _session_warmed = True
        except Exception as exc:
            logger.debug("WantGoo session warmup failed: %s", exc)
    return _shared_client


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

    Uses a shared cookie-warmed HTTP session with global pacing (0.45s spacing) and
    HTTP 400/429 retry to bypass burst rate-limiting and cover 300+ TW ETFs daily.
    """

    key = "tw_wantgoo"

    def fetch_latest(self, etf_row: dict[str, Any], settings: dict[str, str]) -> SnapshotResult:
        global _last_request_ts
        symbol = str(etf_row["symbol"]).strip().upper()
        asset_class = str(etf_row.get("asset_class", "EQUITY")).upper()
        slug = symbol.lower()
        url = f"https://www.wantgoo.com/stock/etf/{slug}/all-constituent-combine-data"
        req_headers = {
            "Referer": f"https://www.wantgoo.com/stock/etf/{slug}/constituent",
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/json, text/plain, */*",
        }

        last_exc: Exception | None = None
        bad_req_count = 0
        for attempt in range(3):
            with _wantgoo_rate_lock:
                elapsed = time.monotonic() - _last_request_ts
                if elapsed < _MIN_INTERVAL_SEC:
                    time.sleep(_MIN_INTERVAL_SEC - elapsed)
                _last_request_ts = time.monotonic()
                refresh = attempt > 0
                try:
                    client = _get_shared_client(refresh=refresh)
                    resp = client.get(url, headers=req_headers)
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    last_exc = exc
                    logger.debug("WantGoo transport attempt %d failed for %s: %s", attempt + 1, symbol, exc)
                    time.sleep(1.5)
                    continue

            if resp.status_code == 404:
                raise RuntimeError(f"WantGoo has no daily holdings for {symbol} (HTTP 404)")
            if resp.status_code == 400:
                bad_req_count += 1
                last_exc = RuntimeError(f"WantGoo has no daily holdings for {symbol} (HTTP 400)")
                if bad_req_count >= 2:
                    raise last_exc
                # Burst rate-limit often returns HTTP 400: sleep, refresh session cookies, retry once
                time.sleep(1.5)
                continue
            if resp.status_code in (429, 500, 502, 503, 504):
                last_exc = RuntimeError(f"WantGoo HTTP {resp.status_code} for {symbol}")
                time.sleep(1.5 * (attempt + 1))
                continue

            try:
                resp.raise_for_status()
                data = resp.json()
                res = self.parse_json(data, symbol, asset_class)
                if res.holdings:
                    return res
                raise RuntimeError(f"WantGoo returned 0 holdings for {symbol}")
            except RuntimeError as exc:
                if "returned 0 holdings" in str(exc):
                    raise
                last_exc = exc
            except ValueError as exc:
                last_exc = exc
                logger.debug("WantGoo invalid JSON attempt %d for %s: %s", attempt + 1, symbol, exc)
                if attempt < 2:
                    time.sleep(1.2)
                    continue
        raise RuntimeError(f"WantGoo failed for {symbol}: {last_exc}")

    def parse_json(self, data: Any, symbol: str, asset_class: str = "EQUITY") -> SnapshotResult:
        if not isinstance(data, dict):
            raise RuntimeError(f"WantGoo invalid JSON payload for {symbol}")

        sym_up = symbol.strip().upper()
        # Foreign-currency secondary share classes (+R / +U, e.g. 00625K, 00687C) on WantGoo
        # often return the parent TWD fund's AUM/NAV instead of the share class's own metrics.
        is_foreign_share_class = sym_up.endswith(("K", "C"))

        as_of_date = _epoch_ms_to_date(data.get("date")) or datetime.now(_TST).strftime("%Y-%m-%d")

        nav_info = data.get("nav") if isinstance(data.get("nav"), dict) else {}
        nav_per_unit = parse_number(nav_info.get("navPerUnit"))
        out_units = parse_number(nav_info.get("outstandingUnits"))
        total_net_assets = parse_number(nav_info.get("totalNetAssets"))

        metrics: EtfMetricRecord | None = None
        if not is_foreign_share_class and (nav_per_unit or out_units or total_net_assets):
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
            aum_native=None if is_foreign_share_class else total_net_assets,
            nav_native=None if is_foreign_share_class else nav_per_unit,
            metrics=metrics,
            status="OK" if holdings else "ERROR",
        )
