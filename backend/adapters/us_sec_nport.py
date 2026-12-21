from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any

import httpx

from backend.adapters.base import (
    BaseHoldingAdapter,
    EtfMetricRecord,
    HoldingRecord,
    SnapshotResult,
    extract_bond_info_from_name,
    infer_holding_type,
    normalize_constituent_key,
    parse_date_str,
    parse_number,
)

logger = logging.getLogger(__name__)


def _local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _child_text(elem: ET.Element, name: str) -> str | None:
    for child in elem:
        if _local_tag(child.tag) == name:
            return (child.text or "").strip() or None
    return None


def _child_elem(elem: ET.Element, name: str) -> ET.Element | None:
    for child in elem:
        if _local_tag(child.tag) == name:
            return child
    return None


def _series_matches_etf(series_name: str | None, symbol: str, etf_name: str) -> bool:
    """Guard against umbrella-trust CIK returning a completely different ETF series."""
    if not series_name:
        return True
    s_low = series_name.lower()
    sym_low = symbol.lower()
    if sym_low and f" {sym_low}" in f" {s_low}" or s_low == sym_low:
        return True
    stopwords = {
        "ishares", "vanguard", "spdr", "invesco", "schwab", "vaneck", "ark",
        "etf", "trust", "fund", "core", "total", "us", "u.s.", "index", "select",
        "series", "inc", "corp", "the", "of", "and",
    }
    import re as _re
    tokens = [t for t in _re.findall(r"[a-z0-9]+", (etf_name or "").lower()) if len(t) >= 3 and t not in stopwords]
    if not tokens:
        return True
    hits = sum(1 for t in tokens if t in s_low)
    return hits >= max(1, (len(tokens) + 1) // 2)


def parse_nport_xml(
    xml_text: str,
    symbol: str,
    asset_class: str = "EQUITY",
    expected_name: str | None = None,
) -> SnapshotResult:
    """Parse SEC Form N-PORT XML directly (zero external fragility, full Equity + Bond support)."""
    root = ET.fromstring(xml_text)

    series_name: str | None = None
    as_of_date: str | None = None
    net_assets: float | None = None
    holdings: list[HoldingRecord] = []

    for elem in root.iter():
        tag = _local_tag(elem.tag)
        if tag == "seriesName" and elem.text and not series_name:
            series_name = elem.text.strip()
            if expected_name and not _series_matches_etf(series_name, symbol, expected_name):
                raise ValueError(f"N-PORT series '{series_name}' does not match '{symbol} {expected_name}'")
        elif tag == "repPdDate" and elem.text and not as_of_date:
            as_of_date = parse_date_str(elem.text.strip())
        elif tag == "netAssets" and elem.text and net_assets is None:
            net_assets = parse_number(elem.text.strip())
        elif tag == "invstOrSec":
            name = _child_text(elem, "name") or ""
            if not name:
                continue
            cusip = _child_text(elem, "cusip")
            if cusip == "000000000":
                cusip = None
            isin = None
            ticker = None
            ids_elem = _child_elem(elem, "identifiers")
            if ids_elem is not None:
                isin_elem = _child_elem(ids_elem, "isin")
                if isin_elem is not None:
                    isin = isin_elem.attrib.get("value") or None
                other_elem = _child_elem(ids_elem, "other")
                if other_elem is not None and not ticker:
                    desc = (other_elem.attrib.get("otherDesc") or "").upper()
                    if "TICKER" in desc:
                        ticker = other_elem.attrib.get("value") or None

            balance = parse_number(_child_text(elem, "balance"))
            units = (_child_text(elem, "units") or "").upper()
            mv = parse_number(_child_text(elem, "valUSD"))
            pct_val = parse_number(_child_text(elem, "pctVal")) or 0.0
            currency = _child_text(elem, "curCd") or "USD"
            country = _child_text(elem, "invCountry")
            asset_cat = (_child_text(elem, "assetCat") or "").upper()

            coupon = None
            maturity = None
            debt_elem = _child_elem(elem, "debtSec")
            if debt_elem is not None:
                maturity = parse_date_str(_child_text(debt_elem, "maturityDt"))
                coupon = parse_number(_child_text(debt_elem, "couponRt"))

            raw_ac = "BOND" if asset_cat in {"DBT", "UST", "ABS", "MBS"} else ("CASH" if asset_cat in {"STIV"} else ("DERIVATIVE" if asset_cat == "DE" else ("EQUITY" if asset_cat == "EC" else "")))
            htype = infer_holding_type(raw_ac, asset_class, name, ticker, isin or cusip)
            if htype == "BOND" and (coupon is None or maturity is None):
                c2, m2 = extract_bond_info_from_name(name)
                coupon = coupon if coupon is not None else c2
                maturity = maturity or m2

            is_par = htype == "BOND" or units == "PA"
            ckey = normalize_constituent_key("US", htype, ticker, isin or cusip, name, coupon, maturity)
            holdings.append(
                HoldingRecord(
                    constituent_key=ckey,
                    holding_type=htype,
                    name=name,
                    weight_pct=round(pct_val, 4),
                    ticker=ticker,
                    isin_or_cusip=isin or cusip,
                    shares=None if is_par else balance,
                    par_value=balance if is_par else None,
                    market_value=mv,
                    currency=currency,
                    country=country,
                    coupon_rate=coupon,
                    maturity_date=maturity,
                )
            )

    holdings.sort(key=lambda h: h.weight_pct, reverse=True)
    final_date = as_of_date or datetime.now().strftime("%Y-%m-%d")
    metrics = EtfMetricRecord(
        as_of_date=final_date,
        aum_native=net_assets,
        currency="USD",
        source="sec_nport",
    ) if net_assets else None

    return SnapshotResult(
        as_of_date=final_date,
        source_name="sec_nport",
        holdings=holdings,
        metrics=metrics,
        aum_native=net_assets,
        status="OK" if holdings else "ERROR",
    )


class SecNportAdapter(BaseHoldingAdapter):
    """Universal US Tier-2 fallback & historical backfill via SEC EDGAR Form N-PORT."""

    key = "us_sec_nport"

    def fetch_latest(self, etf_row: dict[str, Any], settings: dict[str, str]) -> SnapshotResult:
        snaps = self.fetch_historical(etf_row, periods=1, settings=settings)
        if not snaps:
            raise RuntimeError(f"SEC N-PORT returned no filings for {etf_row['symbol']}")
        return snaps[0]

    def fetch_historical(
        self, etf_row: dict[str, Any], periods: int, settings: dict[str, str]
    ) -> list[SnapshotResult]:
        symbol = str(etf_row["symbol"]).strip().upper()
        asset_class = str(etf_row.get("asset_class", "EQUITY")).upper()
        etf_name = str(etf_row.get("name", ""))
        user_agent = (settings.get("sec_user_agent") or "ETFAnalyzer research@example.com").strip()

        # Prefer edgartools Fund(symbol).series so umbrella trusts (iShares, Vanguard, etc.) resolve to the EXACT series!
        try:
            return self._fetch_via_edgartools(symbol, asset_class, etf_name, periods, user_agent)
        except Exception as exc:
            logger.warning("edgartools N-PORT lookup failed for %s: %s; trying direct EDGAR CIK fallback", symbol, exc)

        cfg = etf_row.get("adapter_config", {}) or {}
        cik = str(cfg.get("cik") or "").strip()
        if not cik:
            raise RuntimeError(f"SEC N-PORT fallback requires CIK or working edgartools lookup for {symbol}")
        return self._fetch_via_direct_edgar(symbol, asset_class, etf_name, cik, periods, user_agent)

    def _fetch_via_edgartools(
        self, symbol: str, asset_class: str, etf_name: str, periods: int, user_agent: str
    ) -> list[SnapshotResult]:
        from edgar import find, set_identity

        set_identity(user_agent)
        filings = None
        try:
            from edgar.funds import Fund

            fund = Fund(symbol)
            if getattr(fund, "series", None) is not None and hasattr(fund.series, "get_filings"):
                filings = fund.series.get_filings(form="NPORT-P")
            elif hasattr(fund, "get_filings"):
                filings = fund.get_filings(form="NPORT-P")
        except Exception as exc:
            logger.debug("Fund(%s) lookup failed: %s", symbol, exc)

        if filings is None or len(filings) == 0:
            entity = find(symbol)
            if entity is None:
                raise RuntimeError(f"edgartools could not find entity for {symbol}")
            filings = entity.get_filings(form="NPORT-P") if hasattr(entity, "get_filings") else None

        if filings is None or len(filings) == 0:
            raise RuntimeError(f"No NPORT-P filings found for {symbol}")

        results: list[SnapshotResult] = []
        seen_dates: set[str] = set()
        for i in range(min(len(filings), max(periods + 6, 15))):
            if len(results) >= periods:
                break
            filing = filings[i]
            try:
                xml_text = filing.xml()
                if not xml_text:
                    continue
                snap = parse_nport_xml(xml_text, symbol, asset_class, expected_name=etf_name)
                if snap.holdings and snap.as_of_date not in seen_dates:
                    seen_dates.add(snap.as_of_date)
                    results.append(snap)
            except Exception as exc:
                logger.debug("Skipping N-PORT filing %s for %s: %s", i, symbol, exc)
        if not results:
            raise RuntimeError(f"No matching NPORT-P XML for {symbol} ({etf_name})")
        return results

    def _fetch_via_direct_edgar(
        self, symbol: str, asset_class: str, etf_name: str, cik: str, periods: int, user_agent: str
    ) -> list[SnapshotResult]:
        cik10 = cik.zfill(10)
        cik_int = str(int(cik))
        headers = {"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"}
        results: list[SnapshotResult] = []
        seen_dates: set[str] = set()

        with httpx.Client(timeout=30.0, headers=headers) as client:
            sub_resp = client.get(f"https://data.sec.gov/submissions/CIK{cik10}.json")
            sub_resp.raise_for_status()
            recent = sub_resp.json().get("filings", {}).get("recent", {})
            forms = recent.get("form", [])
            accessions = recent.get("accessionNumber", [])
            primary_docs = recent.get("primaryDocument", [])

            scanned = 0
            for form, acc, doc in zip(forms, accessions, primary_docs):
                if len(results) >= periods or scanned >= 60:
                    break
                if form != "NPORT-P":
                    continue
                scanned += 1
                acc_clean = acc.replace("-", "")
                xml_url = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_clean}/primary_doc.xml"
                try:
                    x_resp = client.get(xml_url)
                    if x_resp.status_code != 200:
                        continue
                    snap = parse_nport_xml(x_resp.text, symbol, asset_class, expected_name=etf_name)
                    if snap.holdings and snap.as_of_date not in seen_dates:
                        seen_dates.add(snap.as_of_date)
                        results.append(snap)
                except Exception as exc:
                    logger.debug("Direct EDGAR N-PORT skip %s: %s", xml_url, exc)
        if not results:
            raise RuntimeError(f"No matching direct EDGAR NPORT-P XML for {symbol} ({etf_name})")
        return results
