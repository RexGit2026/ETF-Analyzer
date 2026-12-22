from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

import httpx
from bs4 import BeautifulSoup

from backend.adapters.base import (
    BaseHoldingAdapter,
    EtfMetricRecord,
    HoldingRecord,
    SnapshotResult,
    default_headers,
    parse_date_str,
    parse_number,
)


SUMMARY_ASSET_NAMES = {
    "CASH": "現金",
    "GDM": "期貨保證金",
    "RP": "附買回債券",
    "APAR": "應收付證券款",
}


class EzMoneyAdapter(BaseHoldingAdapter):
    """Official daily holdings + AUM/NAV/shares adapter for UPAMC (統一投信) ETFs (e.g. 00981A)."""

    key = "tw_ezmoney"

    def fetch_latest(self, etf_row: dict[str, Any], settings: dict[str, str]) -> SnapshotResult:
        symbol = str(etf_row["symbol"]).strip().upper()
        cfg = etf_row.get("adapter_config", {}) or {}
        fund_code = str(cfg.get("fund_code") or "").strip()
        if not fund_code:
            raise RuntimeError(f"EzMoney fund_code missing for {symbol}")

        url = f"https://www.ezmoney.com.tw/ETF/Fund/Info?fundCode={fund_code}"
        with httpx.Client(
            timeout=20.0,
            follow_redirects=True,
            headers=default_headers(referer="https://www.ezmoney.com.tw/ETF/"),
        ) as client:
            resp = client.get(url)
            resp.raise_for_status()
            return self.parse_html(resp.text, symbol)

    def parse_html(self, html: str, symbol: str) -> SnapshotResult:
        soup = BeautifulSoup(html, "lxml")
        el = soup.find(attrs={"data-content": re.compile("DetailCode")})
        if not el or not el.get("data-content"):
            raise RuntimeError(f"EzMoney data-content JSON not found for {symbol}")

        data = json.loads(el["data-content"])
        return self.parse_json(data, symbol)

    def parse_json(self, data: list[dict[str, Any]], symbol: str) -> SnapshotResult:
        aum_native: float | None = None
        shares_out: float | None = None
        nav: float | None = None
        as_of_date: str | None = None
        holdings: list[HoldingRecord] = []

        for block in data:
            if not isinstance(block, dict):
                continue
            ac = str(block.get("AssetCode") or "").upper()
            val = parse_number(block.get("Value"))
            if not as_of_date and block.get("EditDate"):
                as_of_date = parse_date_str(str(block["EditDate"])[:10])

            if ac == "NAV":
                aum_native = val
            elif ac == "OUT_UNIT":
                shares_out = val
            elif ac == "P_UNIT":
                nav = val

        for block in data:
            if not isinstance(block, dict):
                continue
            ac = str(block.get("AssetCode") or "").upper()
            details = block.get("Details") or []
            if ac == "ST" and isinstance(details, list):
                for d in details:
                    code = str(d.get("DetailCode") or "").strip().upper()
                    name = str(d.get("DetailName") or code).strip()
                    if not code and not name:
                        continue
                    if not as_of_date and d.get("TranDate"):
                        as_of_date = parse_date_str(str(d["TranDate"])[:10])
                    shares = parse_number(d.get("Share"))
                    mv = parse_number(d.get("Amount"))
                    weight = parse_number(d.get("NavRate"))
                    if weight is None and mv is not None and aum_native:
                        weight = mv / aum_native * 100.0
                    holdings.append(
                        HoldingRecord(
                            constituent_key=f"TW:{code}" if code else f"TW:{name}",
                            holding_type="EQUITY",
                            name=name,
                            weight_pct=round(weight or 0.0, 4),
                            ticker=code or None,
                            shares=shares,
                            market_value=mv,
                            currency="TWD",
                            country="Taiwan",
                        )
                    )
            elif ac == "GD" and isinstance(details, list):
                for d in details:
                    code = str(d.get("DetailCode") or "").strip().upper()
                    base_name = str(d.get("DetailName") or code).strip()
                    mth = str(d.get("MTH") or "").strip()
                    display_name = f"{base_name} {mth}".strip() if mth else base_name
                    if not as_of_date and d.get("TranDate"):
                        as_of_date = parse_date_str(str(d["TranDate"])[:10])
                    qty = parse_number(d.get("Share"))
                    mv = parse_number(d.get("Amount"))
                    weight = parse_number(d.get("NavRate"))
                    mth_slug = mth.replace("/", "")
                    ckey = f"DERIV:{code}_{mth_slug}" if mth_slug else f"DERIV:{code}"
                    holdings.append(
                        HoldingRecord(
                            constituent_key=ckey,
                            holding_type="DERIVATIVE",
                            name=display_name,
                            weight_pct=round(weight or 0.0, 4),
                            ticker=code or None,
                            shares=qty,
                            market_value=mv,
                            currency="TWD",
                            sector="期貨/衍生性商品",
                            country="Taiwan",
                        )
                    )
            elif ac in ("BD", "BOND") and isinstance(details, list):
                for d in details:
                    code = str(d.get("DetailCode") or "").strip().upper()
                    name = str(d.get("DetailName") or code).strip()
                    if not code and not name:
                        continue
                    if not as_of_date and d.get("TranDate"):
                        as_of_date = parse_date_str(str(d["TranDate"])[:10])
                    par_val = parse_number(d.get("Share"))
                    mv = parse_number(d.get("Amount"))
                    weight = parse_number(d.get("NavRate"))
                    if weight is None and mv is not None and aum_native:
                        weight = mv / aum_native * 100.0
                    from backend.adapters.base import extract_bond_info_from_name, normalize_constituent_key
                    coupon, maturity = extract_bond_info_from_name(name)
                    isin = code if len(code) >= 8 else None
                    ckey = normalize_constituent_key("TW", "BOND", None, isin, name, coupon, maturity)
                    holdings.append(
                        HoldingRecord(
                            constituent_key=ckey,
                            holding_type="BOND",
                            name=name,
                            weight_pct=round(weight or 0.0, 4),
                            isin_or_cusip=isin,
                            par_value=par_val,
                            market_value=mv,
                            currency=str(d.get("MoneyType") or "USD").upper(),
                            coupon_rate=coupon,
                            maturity_date=maturity,
                        )
                    )
            elif ac in SUMMARY_ASSET_NAMES:
                val = parse_number(block.get("Value"))
                if val is None or val == 0:
                    continue
                weight = round(val / aum_native * 100.0, 4) if aum_native and aum_native > 0 else 0.0
                holdings.append(
                    HoldingRecord(
                        constituent_key=f"CASH:{ac}",
                        holding_type="CASH",
                        name=str(block.get("AssetName") or SUMMARY_ASSET_NAMES[ac]),
                        weight_pct=weight,
                        ticker=ac,
                        market_value=val,
                        currency=str(block.get("MoneyType") or "TWD").upper(),
                        sector="現金及約當資產",
                        country="Taiwan",
                    )
                )

        if not holdings:
            raise RuntimeError(f"EzMoney parsed 0 holdings for {symbol}")

        # Keep equities/derivatives sorted by weight desc; cash rows remain intact
        holdings.sort(key=lambda h: (h.holding_type != "CASH", h.weight_pct), reverse=True)
        final_date = as_of_date or datetime.now().strftime("%Y-%m-%d")
        metrics = None
        if aum_native or shares_out or nav:
            metrics = EtfMetricRecord(
                as_of_date=final_date,
                nav=nav,
                shares_outstanding=shares_out,
                aum_native=aum_native,
                currency="TWD",
                source="ezmoney_official",
            )
        return SnapshotResult(
            as_of_date=final_date,
            source_name="ezmoney_official",
            holdings=holdings,
            metrics=metrics,
            aum_native=aum_native,
            nav_native=nav,
            status="OK",
        )
