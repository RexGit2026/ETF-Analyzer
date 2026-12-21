from __future__ import annotations

import csv
import io
import logging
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

logger = logging.getLogger(__name__)


class ISharesAdapter(BaseHoldingAdapter):
    """iShares (BlackRock) CSV downloader supporting both Equity & Bond ETFs plus historical asOfDate."""

    key = "us_ishares"

    def _build_url(self, product_id: str, symbol: str, slug: str = "fund", as_of_date: str | None = None) -> str:
        safe_slug = (slug or "fund").strip("/")
        url = (
            f"https://www.ishares.com/us/products/{product_id}/{safe_slug}/1467271812596.ajax"
            f"?fileType=csv&fileName={symbol}_holdings&dataType=fund"
        )
        if as_of_date:
            compact = as_of_date.replace("-", "")
            url += f"&asOfDate={compact}"
        return url

    def fetch_latest(self, etf_row: dict[str, Any], settings: dict[str, str]) -> SnapshotResult:
        return self._fetch_one(etf_row, None)

    def fetch_historical(
        self, etf_row: dict[str, Any], periods: int, settings: dict[str, str]
    ) -> list[SnapshotResult]:
        """Fetch recent weekday snapshots via iShares asOfDate query parameter."""
        from datetime import timedelta

        results: list[SnapshotResult] = []
        seen_dates: set[str] = set()
        cursor = datetime.now().date()
        attempts = 0
        max_attempts = max(periods * 5, 15)
        while len(results) < periods and attempts < max_attempts:
            attempts += 1
            if cursor.weekday() < 5:
                try:
                    snap = self._fetch_one(etf_row, cursor.strftime("%Y-%m-%d"))
                    if snap.holdings and snap.as_of_date not in seen_dates:
                        seen_dates.add(snap.as_of_date)
                        results.append(snap)
                except Exception as exc:
                    logger.debug("iShares historical %s %s skipped: %s", etf_row["symbol"], cursor, exc)
            cursor -= timedelta(days=1)
        return results

    def _fetch_one(self, etf_row: dict[str, Any], as_of_param: str | None) -> SnapshotResult:
        symbol = str(etf_row["symbol"]).strip().upper()
        asset_class = str(etf_row.get("asset_class", "EQUITY")).upper()
        cfg = etf_row.get("adapter_config", {}) or {}
        product_id = str(cfg.get("product_id") or "")
        slug = str(cfg.get("slug") or "fund")
        if not product_id:
            raise RuntimeError(f"iShares product_id missing for {symbol}")

        url = self._build_url(product_id, symbol, slug, as_of_param)
        with httpx.Client(
            timeout=25.0,
            follow_redirects=True,
            headers=default_headers(referer=f"https://www.ishares.com/us/products/{product_id}/"),
        ) as client:
            resp = client.get(url)
            resp.raise_for_status()
            text = resp.content.decode("utf-8-sig", errors="replace")

        return self.parse_csv(text, symbol, asset_class)

    def parse_csv(self, text: str, symbol: str, asset_class: str = "EQUITY") -> SnapshotResult:
        lines = text.splitlines()
        meta_date: str | None = None
        meta_aum: float | None = None
        meta_shares: float | None = None
        header_idx: int | None = None

        for i, line in enumerate(lines[:30]):
            low = line.lower()
            parts = [p.strip().strip('"') for p in next(csv.reader([line]))] if line.strip() else []
            if not parts:
                continue
            first = parts[0].lower()
            if "fund holdings as of" in first and len(parts) >= 2:
                meta_date = parse_date_str(parts[1])
            elif first in {"net assets", "total net assets"} and len(parts) >= 2:
                meta_aum = parse_number(parts[1])
            elif "shares outstanding" in first and len(parts) >= 2:
                meta_shares = parse_number(parts[1])

            if ("ticker" in low or "isin" in low or "name" in low) and ("weight" in low) and len(parts) >= 5:
                header_idx = i
                break

        if header_idx is None:
            raise RuntimeError(f"iShares CSV header not found for {symbol}")

        reader = csv.DictReader(io.StringIO("\n".join(lines[header_idx:])))
        holdings: list[HoldingRecord] = []
        seen_keys: set[str] = set()

        for row in reader:
            if not row:
                continue
            clean_row = {str(k or "").strip(): str(v or "").strip() for k, v in row.items()}
            name = clean_row.get("Name") or ""
            if not name or name.startswith("The content contained") or len(name) > 150:
                continue
            ticker = clean_row.get("Ticker") or None
            if ticker in {"-", "--", ""}:
                ticker = None
            raw_ac = clean_row.get("Asset Class") or ""
            weight = parse_percent(clean_row.get("Weight (%)"))
            if weight is None:
                continue
            isin = clean_row.get("ISIN") or clean_row.get("CUSIP") or None
            if isin in {"-", "--", ""}:
                isin = None
            shares_val = parse_number(clean_row.get("Shares"))
            par_val = parse_number(clean_row.get("Par Value"))
            mv = parse_number(clean_row.get("Market Value"))
            sector = clean_row.get("Sector") or None
            if sector in {"-", "--", ""}:
                sector = None
            country = clean_row.get("Location") or None
            if country in {"-", "--", ""}:
                country = None
            currency = clean_row.get("Market Currency") or clean_row.get("Currency") or "USD"
            coupon = parse_number(clean_row.get("Coupon (%)"))
            maturity = parse_date_str(clean_row.get("Maturity"))
            rating = clean_row.get("Credit Quality") or clean_row.get("Moody's/S&P") or None
            if rating in {"-", "--", ""}:
                rating = None

            htype = infer_holding_type(raw_ac, asset_class, name, ticker, isin)
            if htype == "BOND" and (coupon is None or maturity is None):
                c2, m2 = extract_bond_info_from_name(name)
                coupon = coupon if coupon is not None else c2
                maturity = maturity or m2

            # For bonds, iShares uses Par Value (sometimes Shares column holds par)
            final_shares = shares_val if htype != "BOND" else None
            final_par = par_val if par_val is not None else (shares_val if htype == "BOND" else None)

            ckey = normalize_constituent_key("US", htype, ticker, isin, name, coupon, maturity)
            if ckey in seen_keys:
                continue
            seen_keys.add(ckey)

            holdings.append(
                HoldingRecord(
                    constituent_key=ckey,
                    holding_type=htype,
                    name=name,
                    weight_pct=round(weight, 4),
                    ticker=ticker,
                    isin_or_cusip=isin,
                    shares=final_shares,
                    par_value=final_par,
                    market_value=mv,
                    currency=currency,
                    sector=sector,
                    country=country,
                    coupon_rate=coupon,
                    maturity_date=maturity,
                    credit_rating=rating,
                )
            )

        if not holdings:
            raise RuntimeError(f"iShares CSV parsed 0 holdings for {symbol}")

        as_of = meta_date or datetime.now().strftime("%Y-%m-%d")
        nav_est = None
        if meta_aum and meta_shares and meta_shares > 0:
            nav_est = round(meta_aum / meta_shares, 4)

        metrics = None
        if meta_aum or meta_shares:
            metrics = EtfMetricRecord(
                as_of_date=as_of,
                nav=nav_est,
                shares_outstanding=meta_shares,
                aum_native=meta_aum,
                currency="USD",
                source="ishares_csv",
            )

        holdings.sort(key=lambda h: h.weight_pct, reverse=True)
        return SnapshotResult(
            as_of_date=as_of,
            source_name="ishares_csv",
            holdings=holdings,
            metrics=metrics,
            aum_native=meta_aum,
            nav_native=nav_est,
            status="OK",
        )
