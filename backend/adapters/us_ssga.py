from __future__ import annotations

import io
import logging
from datetime import datetime
from typing import Any

import httpx
import openpyxl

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

logger = logging.getLogger(__name__)


class SsgaAdapter(BaseHoldingAdapter):
    """State Street SPDR (SPY, XLK, etc.) official XLSX holdings downloader."""

    key = "us_ssga"

    def fetch_latest(self, etf_row: dict[str, Any], settings: dict[str, str]) -> SnapshotResult:
        symbol = str(etf_row["symbol"]).strip().upper()
        asset_class = str(etf_row.get("asset_class", "EQUITY")).upper()
        sym_l = symbol.lower()
        urls = [
            f"https://www.ssga.com/us/en/intermediary/library-content/products/fund-data/etfs/us/holdings-daily-us-en-{sym_l}.xlsx",
            f"https://www.ssga.com/library-content/products/fund-data/holdings/etf/us/holdings-us-en-{sym_l}.xlsx",
        ]
        last_err = None
        with httpx.Client(
            timeout=25.0,
            follow_redirects=True,
            headers=default_headers(referer="https://www.ssga.com/us/en/intermediary/etfs"),
        ) as client:
            for url in urls:
                try:
                    resp = client.get(url)
                    if resp.status_code != 200:
                        last_err = f"HTTP {resp.status_code} for {url}"
                        continue
                    return self.parse_xlsx(resp.content, symbol, asset_class)
                except Exception as exc:
                    last_err = exc
        raise RuntimeError(f"SSGA XLSX unavailable for {symbol}: {last_err}")

    def parse_xlsx(self, content: bytes, symbol: str, asset_class: str = "EQUITY") -> SnapshotResult:
        wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True, read_only=True)
        ws = wb.active

        rows = list(ws.iter_rows(values_only=True))
        wb.close()

        as_of_date: str | None = None
        header_idx: int | None = None
        headers: list[str] = []

        for i, row in enumerate(rows[:20]):
            vals = [str(v).strip() if v is not None else "" for v in row]
            joined = " ".join(vals)
            if "As of" in joined and not as_of_date:
                as_of_date = parse_date_str(joined)
            low = joined.lower()
            if "name" in low and "ticker" in low and "weight" in low:
                header_idx = i
                headers = vals
                break

        if header_idx is None:
            raise RuntimeError(f"SSGA XLSX header row not found for {symbol}")

        def find_col(*keywords: str) -> int | None:
            for idx, h in enumerate(headers):
                hl = h.lower()
                if any(k in hl for k in keywords):
                    return idx
            return None

        name_i = find_col("name")
        ticker_i = find_col("ticker")
        id_i = find_col("identifier", "isin", "cusip")
        weight_i = find_col("weight")
        sector_i = find_col("sector")
        shares_i = find_col("shares held", "shares")
        ccy_i = find_col("local currency", "currency")

        holdings: list[HoldingRecord] = []
        seen_keys: set[str] = set()
        for row in rows[header_idx + 1 :]:
            if not row or name_i is None or weight_i is None:
                continue
            name = str(row[name_i]).strip() if row[name_i] is not None else ""
            if not name or name.lower().startswith("total") or "disclaimer" in name.lower():
                continue
            weight = parse_percent(row[weight_i])
            if weight is None:
                continue
            ticker = str(row[ticker_i]).strip() if ticker_i is not None and row[ticker_i] is not None else None
            if ticker in {"-", "--", "", "None"}:
                ticker = None
            identifier = str(row[id_i]).strip() if id_i is not None and row[id_i] is not None else None
            if identifier in {"-", "--", "", "None"}:
                identifier = None
            shares = parse_number(row[shares_i]) if shares_i is not None else None
            sector = str(row[sector_i]).strip() if sector_i is not None and row[sector_i] is not None else None
            if sector in {"-", "--", "Unassigned"}:
                sector = None
            ccy = str(row[ccy_i]).strip().upper() if ccy_i is not None and row[ccy_i] is not None else "USD"

            htype = infer_holding_type(None, asset_class, name, ticker, identifier)
            ckey = normalize_constituent_key("US", htype, ticker, identifier, name)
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
                    isin_or_cusip=identifier,
                    shares=shares if htype != "BOND" else None,
                    par_value=shares if htype == "BOND" else None,
                    currency=ccy,
                    sector=sector,
                )
            )

        if not holdings:
            raise RuntimeError(f"SSGA XLSX parsed 0 holdings for {symbol}")

        holdings.sort(key=lambda h: h.weight_pct, reverse=True)
        return SnapshotResult(
            as_of_date=as_of_date or datetime.now().strftime("%Y-%m-%d"),
            source_name="ssga_xlsx",
            holdings=holdings,
            status="OK",
        )
