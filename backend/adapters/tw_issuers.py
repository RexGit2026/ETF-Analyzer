from __future__ import annotations

import logging
import re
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


def _parse_js_arg_list(arg_str: str) -> list[Any]:
    """Parse a comma-separated JS literal argument list (from Nuxt __NUXT__ IIFE tail) in pure Python."""
    import json

    args: list[Any] = []
    i = 0
    n = len(arg_str)
    while i < n:
        while i < n and arg_str[i] in " \t\r\n,":
            i += 1
        if i >= n:
            break
        ch = arg_str[i]
        if ch == '"':
            j = i + 1
            while j < n:
                if arg_str[j] == "\\":
                    j += 2
                    continue
                if arg_str[j] == '"':
                    break
                j += 1
            raw_s = arg_str[i : j + 1]
            try:
                args.append(json.loads(raw_s))
            except Exception:
                args.append(raw_s[1:-1])
            i = j + 1
        else:
            j = i
            depth = 0
            while j < n:
                c = arg_str[j]
                if c in "([{":
                    depth += 1
                elif c in ")]}":
                    depth -= 1
                elif c == "," and depth == 0:
                    break
                j += 1
            tok = arg_str[i:j].strip()
            if tok == "null" or tok == "void 0":
                args.append(None)
            elif tok == "true":
                args.append(True)
            elif tok == "false":
                args.append(False)
            else:
                try:
                    args.append(float(tok) if "." in tok or tok.startswith(".") else int(tok))
                except ValueError:
                    args.append(tok)
            i = j + 1
    return args


def _parse_js_obj_array(raw_arr: str, env: dict[str, Any]) -> list[dict[str, Any]]:
    """Parse a flat JS array of object literals resolving Nuxt parameter identifiers via env."""
    if not raw_arr or raw_arr.strip() == "":
        return []
    out: list[dict[str, Any]] = []
    for obj_m in re.finditer(r"\{([^{}]+)\}", raw_arr):
        body = obj_m.group(1)
        item: dict[str, Any] = {}
        # Split key:val pairs respecting quoted strings
        i = 0
        n = len(body)
        while i < n:
            while i < n and body[i] in " \t\r\n,":
                i += 1
            colon = body.find(":", i)
            if colon < 0:
                break
            key = body[i:colon].strip().strip('"')
            v_start = colon + 1
            while v_start < n and body[v_start] in " \t":
                v_start += 1
            if v_start < n and body[v_start] == '"':
                j = v_start + 1
                while j < n:
                    if body[j] == "\\":
                        j += 2
                        continue
                    if body[j] == '"':
                        break
                    j += 1
                raw_val = body[v_start : j + 1]
                import json
                try:
                    item[key] = json.loads(raw_val)
                except Exception:
                    item[key] = raw_val[1:-1]
                i = j + 1
            else:
                j = v_start
                while j < n and body[j] != ",":
                    j += 1
                tok = body[v_start:j].strip()
                if tok in env:
                    item[key] = env[tok]
                elif tok in ("null", "void 0"):
                    item[key] = None
                elif tok == "true":
                    item[key] = True
                elif tok == "false":
                    item[key] = False
                else:
                    try:
                        item[key] = float(tok) if "." in tok or tok.startswith(".") else int(tok)
                    except ValueError:
                        item[key] = tok
                i = j + 1
        out.append(item)
    return out


class YuantaEtfAdapter(BaseHoldingAdapter):
    """Tier-1 live daily adapter for Yuanta ETFs (0050, 0056, 00713, 00679B, etc.) via __NUXT__ SSR payload."""

    key = "tw_yuanta"

    def fetch_latest(self, etf_row: dict[str, Any], settings: dict[str, str]) -> SnapshotResult:
        symbol = str(etf_row["symbol"]).strip().upper()
        asset_class = str(etf_row.get("asset_class", "EQUITY")).upper()

        url = f"https://www.yuantaetfs.com/product/detail/{symbol}/ratio"
        with httpx.Client(
            timeout=25.0,
            follow_redirects=True,
            headers=default_headers(referer=f"https://www.yuantaetfs.com/product/detail/{symbol}/ratio"),
        ) as client:
            resp = client.get(url)
            resp.raise_for_status()
            res = self.parse_nuxt_html(resp.text, symbol, asset_class)
            if res.holdings:
                return res
        raise RuntimeError(f"Yuanta __NUXT__ returned 0 holdings for {symbol}")

    def parse_nuxt_html(self, html_text: str, symbol: str, asset_class: str = "EQUITY") -> SnapshotResult:
        m = re.search(r"window\.__NUXT__\s*=\s*\(function\(([^)]*)\)\{(.*)\}\((.*)\)\)\s*;?\s*</script>", html_text, re.DOTALL)
        if not m:
            raise RuntimeError(f"Yuanta __NUXT__ IIFE not found for {symbol}")
        params = [p.strip() for p in m.group(1).split(",") if p.strip()]
        body = m.group(2)
        args = _parse_js_arg_list(m.group(3))
        env: dict[str, Any] = {p: args[i] for i, p in enumerate(params) if i < len(args)}

        # Extract as_of_date from FundWeights / SSR text
        as_of_date: str | None = None
        dates_found = re.findall(r"(20\d{2}/\d{2}/\d{2})", html_text)
        # Check table display date right near FundWeights / 商品權重
        idx_tbl = html_text.find("商品權重")
        if idx_tbl > 0:
            near_dates = re.findall(r"(20\d{2}[/\-]\d{2}[/\-]\d{2})", html_text[max(0, idx_tbl - 1500) : idx_tbl])
            if near_dates:
                as_of_date = parse_date_str(near_dates[-1])
        if not as_of_date and dates_found:
            as_of_date = parse_date_str(dates_found[0])

        # Extract FundWeights arrays
        def grab_array(field_name: str) -> list[dict[str, Any]]:
            mm = re.search(rf"{field_name}:\[(.*?)\](?:,(?:StockWeights|FutureWeights|ETFWeights|BondWeights)\b|\}})", body, re.DOTALL)
            if not mm:
                return []
            return _parse_js_obj_array(mm.group(1), env)

        stocks = grab_array("StockWeights")
        futures = grab_array("FutureWeights")
        etf_items = grab_array("ETFWeights")
        bonds = grab_array("BondWeights")

        # Summary fund size
        aum_native: float | None = None
        m_fs = re.search(r"fundsize:([A-Za-z0-9_$.]+)", body)
        if m_fs:
            raw_fs = m_fs.group(1)
            aum_native = parse_number(env.get(raw_fs, raw_fs))

        holdings: list[HoldingRecord] = []
        for item in stocks:
            code = str(item.get("code") or "").strip().upper()
            name = str(item.get("name") or item.get("ename") or code).strip()
            weight = parse_percent(item.get("weights"))
            qty = parse_number(item.get("qty"))
            if not name or weight is None:
                continue
            holdings.append(
                HoldingRecord(
                    constituent_key=normalize_constituent_key("TW", "EQUITY", code or None, None, name),
                    holding_type="EQUITY",
                    name=name,
                    weight_pct=round(weight, 4),
                    ticker=code or None,
                    shares=qty,
                    currency="TWD",
                    country="Taiwan",
                )
            )
        for item in futures:
            code = str(item.get("code") or "").strip().upper()
            base_name = str(item.get("name") or item.get("ename") or code).strip()
            ym = str(item.get("ym") or "").strip()
            name = f"{base_name} {ym}".strip() if ym else base_name
            weight = parse_percent(item.get("weights"))
            qty = parse_number(item.get("qty"))
            if not name or weight is None:
                continue
            ckey = f"DERIV:{code}_{ym}" if ym else f"DERIV:{code}"
            holdings.append(
                HoldingRecord(
                    constituent_key=ckey,
                    holding_type="DERIVATIVE",
                    name=name,
                    weight_pct=round(weight, 4),
                    ticker=code or None,
                    shares=qty,
                    currency="TWD",
                    sector="期貨/衍生性商品",
                    country="Taiwan",
                )
            )
        for item in etf_items:
            code = str(item.get("code") or "").strip().upper()
            name = str(item.get("name") or item.get("ename") or code).strip()
            weight = parse_percent(item.get("weights"))
            qty = parse_number(item.get("qty"))
            if not name or weight is None:
                continue
            holdings.append(
                HoldingRecord(
                    constituent_key=normalize_constituent_key("TW", "EQUITY", code or None, None, name),
                    holding_type="EQUITY",
                    name=name,
                    weight_pct=round(weight, 4),
                    ticker=code or None,
                    shares=qty,
                    currency="TWD",
                    country="Taiwan",
                )
            )
        for item in bonds:
            cusip = str(item.get("code") or "").strip().upper() or None
            name = str(item.get("name") or item.get("ename") or cusip or "").strip()
            weight = parse_percent(item.get("weights"))
            par_val = parse_number(item.get("FACE_AMT"))
            mv = parse_number(item.get("qty"))
            if not name or weight is None:
                continue
            coupon, maturity = extract_bond_info_from_name(name)
            ckey = normalize_constituent_key("TW", "BOND", None, cusip, name, coupon, maturity)
            holdings.append(
                HoldingRecord(
                    constituent_key=ckey,
                    holding_type="BOND",
                    name=name,
                    weight_pct=round(weight, 4),
                    isin_or_cusip=cusip,
                    par_value=par_val,
                    market_value=mv,
                    currency="USD",
                    country="United States" if "US " in name.upper() or "TREASURY" in name.upper() else None,
                    coupon_rate=coupon,
                    maturity_date=maturity,
                )
            )

        holdings.sort(key=lambda h: h.weight_pct, reverse=True)
        return SnapshotResult(
            as_of_date=as_of_date or datetime.now().strftime("%Y-%m-%d"),
            source_name="yuanta_nuxt_daily",
            holdings=holdings,
            aum_native=aum_native,
            status="OK" if holdings else "ERROR",
        )

    def parse_json(self, data: Any, symbol: str, asset_class: str = "EQUITY") -> SnapshotResult:
        items: list[dict[str, Any]] = []
        as_of_date: str | None = None
        if isinstance(data, list):
            items = data
        elif isinstance(data, dict):
            for k in ("data", "Data", "items", "Items", "holdings", "StkWeights"):
                if isinstance(data.get(k), list):
                    items = data[k]
                    break
            as_of_date = parse_date_str(data.get("date") or data.get("Date") or data.get("dataDate"))

        holdings: list[HoldingRecord] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            code = str(item.get("code") or item.get("Code") or item.get("ticker") or item.get("isin") or "").strip()
            name = str(item.get("ymdk") or item.get("name") or item.get("Name") or item.get("cname") or code).strip()
            if not name:
                continue
            if not as_of_date:
                as_of_date = parse_date_str(item.get("date") or item.get("Date"))
            weight = parse_percent(item.get("weights") or item.get("Weights") or item.get("weight") or item.get("ratio"))
            if weight is None:
                continue
            qty = parse_number(item.get("qty") or item.get("Qty") or item.get("shares") or item.get("parValue"))
            isin = code.upper() if re.match(r"^[A-Z]{2}[A-Z0-9]{10}$", code.upper()) else None
            ticker = None if isin else (code.upper() or None)
            htype = infer_holding_type(None, asset_class, name, ticker, isin)
            coupon, maturity = extract_bond_info_from_name(name) if htype == "BOND" else (None, None)
            ckey = normalize_constituent_key("TW", htype, ticker, isin, name, coupon, maturity)
            holdings.append(
                HoldingRecord(
                    constituent_key=ckey,
                    holding_type=htype,
                    name=name,
                    weight_pct=round(weight, 4),
                    ticker=ticker,
                    isin_or_cusip=isin,
                    shares=qty if htype != "BOND" else None,
                    par_value=qty if htype == "BOND" else None,
                    currency="USD" if htype == "BOND" else "TWD",
                    coupon_rate=coupon,
                    maturity_date=maturity,
                )
            )
        holdings.sort(key=lambda h: h.weight_pct, reverse=True)
        return SnapshotResult(
            as_of_date=as_of_date or datetime.now().strftime("%Y-%m-%d"),
            source_name="yuanta_official_api",
            holdings=holdings,
            status="OK" if holdings else "ERROR",
        )


class CathayEtfAdapter(BaseHoldingAdapter):
    """Tier-1 adapter for Cathay SITE ETFs (00878, etc.)."""

    key = "tw_cathay"

    def fetch_latest(self, etf_row: dict[str, Any], settings: dict[str, str]) -> SnapshotResult:
        symbol = str(etf_row["symbol"]).strip().upper()
        asset_class = str(etf_row.get("asset_class", "EQUITY")).upper()
        cfg = etf_row.get("adapter_config", {}) or {}
        fund_code = str(cfg.get("fund_code") or symbol.lstrip("0"))

        url = f"https://www.cathaysite.com.tw/ETF/GetETFPCF?FundCode={fund_code}"
        with httpx.Client(
            timeout=20.0,
            follow_redirects=True,
            headers=default_headers(
                referer=f"https://www.cathaysite.com.tw/ETF/detail/{symbol}",
                accept="application/json, text/plain, */*",
            ),
        ) as client:
            resp = client.get(url)
            resp.raise_for_status()
            data = resp.json()

        items = data.get("data", data) if isinstance(data, dict) else data
        as_of_date = parse_date_str(data.get("date") or data.get("Date")) if isinstance(data, dict) else None
        holdings: list[HoldingRecord] = []
        if isinstance(items, dict):
            stock_list = items.get("StockList") or items.get("stocks") or items.get("Holdings") or []
            nav = parse_number(items.get("NAV") or items.get("Nav"))
            aum = parse_number(items.get("FundSize") or items.get("AUM"))
            shares_out = parse_number(items.get("OutStandingUnits") or items.get("SharesOutstanding"))
            as_of_date = as_of_date or parse_date_str(items.get("DataDate") or items.get("Date"))
            metrics = EtfMetricRecord(
                as_of_date=as_of_date or datetime.now().strftime("%Y-%m-%d"),
                nav=nav,
                shares_outstanding=shares_out,
                aum_native=aum,
                currency="TWD",
                source="cathay_official_api",
            ) if (nav or aum or shares_out) else None
        elif isinstance(items, list):
            stock_list = items
            metrics = None
        else:
            stock_list = []
            metrics = None

        for item in stock_list:
            if not isinstance(item, dict):
                continue
            code = str(item.get("StockCode") or item.get("Code") or item.get("ticker") or "").strip()
            name = str(item.get("StockName") or item.get("Name") or code).strip()
            weight = parse_percent(item.get("Ratio") or item.get("Weight") or item.get("Percent"))
            qty = parse_number(item.get("Share") or item.get("Shares") or item.get("Qty"))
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
                    shares=qty if htype != "BOND" else None,
                    par_value=qty if htype == "BOND" else None,
                    currency="TWD",
                )
            )
        if not holdings:
            raise RuntimeError(f"Cathay Tier-1 returned no holdings for {symbol}")
        return SnapshotResult(
            as_of_date=as_of_date or datetime.now().strftime("%Y-%m-%d"),
            source_name="cathay_official_api",
            holdings=holdings,
            metrics=metrics,
            status="OK",
        )


class CapitalEtfAdapter(BaseHoldingAdapter):
    """Tier-1 adapter for Capital Investment Trust ETFs (00919, 00937B, etc.)."""

    key = "tw_capital"

    def fetch_latest(self, etf_row: dict[str, Any], settings: dict[str, str]) -> SnapshotResult:
        symbol = str(etf_row["symbol"]).strip().upper()
        asset_class = str(etf_row.get("asset_class", "EQUITY")).upper()
        cfg = etf_row.get("adapter_config", {}) or {}
        fund_id = str(cfg.get("fund_id") or "")
        if not fund_id:
            raise RuntimeError(f"Capital fund_id not configured for {symbol}")

        url = f"https://www.capitalfund.com.tw/web/api/etf/Buyback?fundId={fund_id}"
        with httpx.Client(
            timeout=20.0,
            follow_redirects=True,
            headers=default_headers(
                referer=f"https://www.capitalfund.com.tw/etf/product/detail/{fund_id}/portfolio",
                accept="application/json, text/plain, */*",
            ),
        ) as client:
            resp = client.get(url)
            resp.raise_for_status()
            data = resp.json()

        payload = data.get("data", {}) if isinstance(data, dict) else {}
        as_of_date = parse_date_str(payload.get("date") or payload.get("dataDate")) or datetime.now().strftime("%Y-%m-%d")
        rows = payload.get("stocks") or payload.get("bonds") or payload.get("list") or []
        holdings: list[HoldingRecord] = []
        for item in rows:
            if not isinstance(item, dict):
                continue
            code = str(item.get("stno") or item.get("code") or item.get("isin") or "").strip()
            name = str(item.get("stna") or item.get("name") or code).strip()
            weight = parse_percent(item.get("ratio") or item.get("weight"))
            qty = parse_number(item.get("qty") or item.get("shares") or item.get("parValue"))
            if not name or weight is None:
                continue
            isin = code.upper() if re.match(r"^[A-Z]{2}[A-Z0-9]{10}$", code.upper()) else None
            ticker = None if isin else (code.upper() or None)
            htype = infer_holding_type(None, asset_class, name, ticker, isin)
            coupon, maturity = extract_bond_info_from_name(name) if htype == "BOND" else (None, None)
            ckey = normalize_constituent_key("TW", htype, ticker, isin, name, coupon, maturity)
            holdings.append(
                HoldingRecord(
                    constituent_key=ckey,
                    holding_type=htype,
                    name=name,
                    weight_pct=round(weight, 4),
                    ticker=ticker,
                    isin_or_cusip=isin,
                    shares=qty if htype != "BOND" else None,
                    par_value=qty if htype == "BOND" else None,
                    currency="USD" if htype == "BOND" else "TWD",
                    coupon_rate=coupon,
                    maturity_date=maturity,
                )
            )
        if not holdings:
            raise RuntimeError(f"Capital Tier-1 returned no holdings for {symbol}")
        return SnapshotResult(
            as_of_date=as_of_date,
            source_name="capital_official_api",
            holdings=holdings,
            status="OK",
        )


class FubonEtfAdapter(BaseHoldingAdapter):
    """Tier-1 stub/direct adapter for Fubon ETFs (falls back cleanly to MoneyDJ when HTML structure differs)."""

    key = "tw_fubon"

    def fetch_latest(self, etf_row: dict[str, Any], settings: dict[str, str]) -> SnapshotResult:
        symbol = str(etf_row["symbol"]).strip().upper()
        # Fubon official PCF page uses dynamic JS/ASP.NET session; delegate cleanly via exception to MoneyDJ Tier-2
        raise RuntimeError(f"Fubon direct endpoint delegates to MoneyDJ Tier-2 for {symbol}")


class FhTrustEtfAdapter(BaseHoldingAdapter):
    """Tier-1 adapter for Fuh Hwa (復華) ETFs (00929, etc.)."""

    key = "tw_fhtrust"

    def fetch_latest(self, etf_row: dict[str, Any], settings: dict[str, str]) -> SnapshotResult:
        symbol = str(etf_row["symbol"]).strip().upper()
        asset_class = str(etf_row.get("asset_class", "EQUITY")).upper()
        cfg = etf_row.get("adapter_config", {}) or {}
        fund_id = str(cfg.get("fund_id") or "")
        if not fund_id:
            raise RuntimeError(f"FHTrust fund_id not configured for {symbol}")

        url = f"https://www.fhtrust.com.tw/api/EtfHoldings?fundCode={fund_id}"
        with httpx.Client(
            timeout=20.0,
            follow_redirects=True,
            headers=default_headers(
                referer=f"https://www.fhtrust.com.tw/ETF/etf_detail/{fund_id}",
                accept="application/json, text/plain, */*",
            ),
        ) as client:
            resp = client.get(url)
            resp.raise_for_status()
            data = resp.json()

        items = data.get("data", []) if isinstance(data, dict) else []
        if not isinstance(items, list) or not items:
            raise RuntimeError(f"FHTrust Tier-1 returned no holdings for {symbol}")
        holdings: list[HoldingRecord] = []
        as_of_date = parse_date_str(data.get("date")) if isinstance(data, dict) else None
        for item in items:
            code = str(item.get("code") or item.get("ticker") or "").strip()
            name = str(item.get("name") or code).strip()
            weight = parse_percent(item.get("weight") or item.get("ratio"))
            qty = parse_number(item.get("shares") or item.get("qty"))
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
                    shares=qty if htype != "BOND" else None,
                    par_value=qty if htype == "BOND" else None,
                    currency="TWD",
                )
            )
        if not holdings:
            raise RuntimeError(f"FHTrust Tier-1 parsed empty holdings for {symbol}")
        return SnapshotResult(
            as_of_date=as_of_date or datetime.now().strftime("%Y-%m-%d"),
            source_name="fhtrust_official_api",
            holdings=holdings,
            status="OK",
        )
