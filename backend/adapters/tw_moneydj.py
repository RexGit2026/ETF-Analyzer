from __future__ import annotations

import logging
import re
from datetime import datetime
from io import StringIO
from typing import Any

import httpx
import pandas as pd
from bs4 import BeautifulSoup

from backend.adapters.base import (
    BaseHoldingAdapter,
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


def _extract_tw_ticker_from_link_or_text(cell_text: str, href: str | None = None) -> tuple[str | None, str]:
    """Extract TW ticker code and clean name from MoneyDJ text/link."""
    text = re.sub(r"\s+", " ", cell_text or "").strip()
    if href:
        m = re.search(r"([0-9]{4,6}[A-Z]?)(?:\.TW|\.TWO)?", href.upper())
        if m:
            return m.group(1), text
    m_code = re.match(r"^(\d{4,6}[A-Z]?)\s+(.+)$", text)
    if m_code:
        return m_code.group(1), m_code.group(2).strip()
    m_paren = re.match(r"^(.+?)\s*\((\d{4,6}[A-Z]?)\)$", text)
    if m_paren:
        return m_paren.group(2), m_paren.group(1).strip()
    return None, text


class MoneyDJAdapter(BaseHoldingAdapter):
    """Universal Tier-2 adapter for Taiwan Equity & Bond ETFs via MoneyDJ."""

    key = "tw_moneydj"

    def fetch_latest(self, etf_row: dict[str, Any], settings: dict[str, str]) -> SnapshotResult:
        symbol = str(etf_row["symbol"]).strip().upper()
        asset_class = str(etf_row.get("asset_class", "EQUITY")).upper()

        urls = [
            f"https://www.moneydj.com/ETF/X/Basic/Basic0007a.xdjhtm?etfid={symbol}.TW",
            f"https://www.moneydj.com/ETF/X/Basic/Basic0004.xdjhtm?etfid={symbol}.TW",
        ]
        last_err = None
        with httpx.Client(
            timeout=25.0,
            follow_redirects=True,
            headers=default_headers(referer="https://www.moneydj.com/ETF/"),
        ) as client:
            for url in urls:
                try:
                    resp = client.get(url)
                    if resp.status_code != 200:
                        continue
                    resp.encoding = resp.encoding or "utf-8"
                    result = self.parse_html(resp.text, symbol, asset_class, source_url=url)
                    if result.holdings:
                        return result
                except Exception as exc:
                    last_err = exc
                    logger.warning("MoneyDJ fetch failed for %s (%s): %s", symbol, url, exc)

        raise RuntimeError(f"MoneyDJ returned no holdings for {symbol}: {last_err}")

    def parse_html(
        self, html: str, symbol: str, asset_class: str = "EQUITY", source_url: str = ""
    ) -> SnapshotResult:
        soup = BeautifulSoup(html, "lxml")

        # Extract as-of date specifically next to 持股明細 first (avoid picking weekly sector date!)
        full_text = soup.get_text(" ", strip=True)
        as_of_date = None
        for pat in (
            r"持股明細\s*資料日期[:：\s]*(\d{4}[/\-]\d{1,2}[/\-]\d{1,2})",
            r"持股狀況\s*資料日期[:：\s]*(\d{4}[/\-]\d{1,2}[/\-]\d{1,2})",
            r"前十大持股\s*資料日期[:：\s]*(\d{4}[/\-]\d{1,2}[/\-]\d{1,2})",
            r"債券明細\s*資料日期[:：\s]*(\d{4}[/\-]\d{1,2}[/\-]\d{1,2})",
            r"持股日期[:：\s]*(\d{4}[/\-]\d{1,2}[/\-]\d{1,2})",
            r"資料日期[:：\s]*(\d{4}[/\-]\d{1,2}[/\-]\d{1,2})",
        ):
            m = re.search(pat, full_text)
            if m:
                as_of_date = parse_date_str(m.group(1))
                if as_of_date:
                    break
        if not as_of_date:
            as_of_date = datetime.now().strftime("%Y-%m-%d")

        # Attempt to collect href ticker mappings from HTML links
        name_to_ticker: dict[str, str] = {}
        for a in soup.find_all("a", href=True):
            href = a["href"]
            txt = re.sub(r"\s+", " ", a.get_text(strip=True))
            if not txt:
                continue
            m = re.search(r"(?:AS|stock|etfid|id)=([0-9]{4,6}[A-Z]?)(?:\.TW)?", href, flags=re.IGNORECASE)
            if m:
                name_to_ticker[txt] = m.group(1).upper()

        holdings: list[HoldingRecord] = []
        seen_keys: set[str] = set()

        # Parse all HTML tables dynamically by header keywords
        try:
            tables = pd.read_html(StringIO(html))
        except Exception:
            tables = []

        for df in tables:
            if df.empty or len(df.columns) < 2:
                continue
            cols = [re.sub(r"\s+", "", str(c)) for c in df.columns]
            # Sometimes header row is embedded in first row
            if all(c.isdigit() or c.startswith("Unnamed") for c in cols):
                first_row = [re.sub(r"\s+", "", str(v)) for v in df.iloc[0].tolist()]
                if any(k in "".join(first_row) for k in ("名稱", "比例", "權重", "股數", "股票", "標的")):
                    df = df.iloc[1:].copy()
                    cols = first_row
                    df.columns = cols

            joined_cols = "|".join(cols)
            has_name = any(k in joined_cols for k in ("股票名稱", "投資標的", "名稱", "成分股", "標的名稱", "持股名稱", "債券名稱"))
            has_weight = any(k in joined_cols for k in ("比例", "權重", "投資比例", "佔比", "占比", "比率"))
            if not (has_name and has_weight):
                continue

            name_idx = next(
                (i for i, c in enumerate(cols) if any(k in c for k in ("股票名稱", "投資標的", "名稱", "成分股", "標的名稱", "持股名稱", "債券名稱"))),
                None,
            )
            code_idx = next(
                (i for i, c in enumerate(cols) if any(k in c for k in ("代碼", "代號", "股票代號", "ISIN"))),
                None,
            )
            weight_idx = next(
                (i for i, c in enumerate(cols) if any(k in c for k in ("比例", "權重", "佔比", "占比", "比率"))),
                None,
            )
            shares_idx = next(
                (i for i, c in enumerate(cols) if any(k in c for k in ("股數", "張數", "持有股數", "面額", "單位數"))),
                None,
            )
            mv_idx = next(
                (i for i, c in enumerate(cols) if any(k in c for k in ("金額", "市值"))),
                None,
            )
            is_lots = shares_idx is not None and "張" in cols[shares_idx]

            if name_idx is None or weight_idx is None:
                continue

            for _, row in df.iterrows():
                raw_name = str(row.iloc[name_idx]).strip()
                if not raw_name or raw_name.lower() == "nan":
                    continue
                if raw_name in {"合計", "總計", "股票名稱", "投資標的", "名稱", "小計"}:
                    continue
                # Skip chart legend / duplicate summary rows
                weight = parse_percent(row.iloc[weight_idx])
                if weight is None:
                    continue

                raw_code = str(row.iloc[code_idx]).strip() if code_idx is not None else ""
                if raw_code.lower() == "nan":
                    raw_code = ""
                ticker, clean_name = _extract_tw_ticker_from_link_or_text(raw_name)
                if raw_code:
                    if re.match(r"^[A-Z]{2}[A-Z0-9]{10}$", raw_code.upper()):
                        isin = raw_code.upper()
                    else:
                        ticker = raw_code.upper()
                        isin = None
                else:
                    isin = None
                    if not ticker and clean_name in name_to_ticker:
                        ticker = name_to_ticker[clean_name]

                qty = parse_number(row.iloc[shares_idx]) if shares_idx is not None else None
                if qty is not None and is_lots:
                    qty *= 1000.0
                mv = parse_number(row.iloc[mv_idx]) if mv_idx is not None else None

                htype = infer_holding_type(None, asset_class, clean_name, ticker, isin)
                coupon, maturity = (None, None)
                if htype == "BOND":
                    coupon, maturity = extract_bond_info_from_name(clean_name)

                shares = qty if htype != "BOND" else None
                par_value = qty if htype == "BOND" else None
                ckey = normalize_constituent_key(
                    market="TW",
                    holding_type=htype,
                    ticker=ticker,
                    isin_or_cusip=isin,
                    name=clean_name,
                    coupon_rate=coupon,
                    maturity_date=maturity,
                )
                if ckey in seen_keys:
                    continue
                seen_keys.add(ckey)

                holdings.append(
                    HoldingRecord(
                        constituent_key=ckey,
                        holding_type=htype,
                        name=clean_name,
                        weight_pct=round(weight, 4),
                        ticker=ticker,
                        isin_or_cusip=isin,
                        shares=shares,
                        par_value=par_value,
                        market_value=mv,
                        currency="USD" if htype == "BOND" and "US" in clean_name.upper() else "TWD",
                        coupon_rate=coupon,
                        maturity_date=maturity,
                    )
                )

        # Deduplicate & sort descending by weight
        holdings.sort(key=lambda h: h.weight_pct, reverse=True)
        source_name = "moneydj_basic0007a" if "Basic0007a" in source_url else "moneydj_basic0004"
        return SnapshotResult(
            as_of_date=as_of_date,
            source_name=source_name,
            holdings=holdings,
            status="OK" if holdings else "ERROR",
        )
