from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from backend.config import DEFAULT_USER_AGENT


def default_headers(referer: str | None = None, accept: str | None = None) -> dict[str, str]:
    headers = {
        "User-Agent": DEFAULT_USER_AGENT,
        "Accept": accept or "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-TW,zh;q=0.9,en-US;q=0.8,en;q=0.7",
    }
    if referer:
        headers["Referer"] = referer
    return headers


@dataclass
class HoldingRecord:
    constituent_key: str
    holding_type: str  # EQUITY | BOND | CASH | DERIVATIVE | OTHER
    name: str
    weight_pct: float
    ticker: str | None = None
    isin_or_cusip: str | None = None
    shares: float | None = None
    par_value: float | None = None
    market_value: float | None = None
    currency: str | None = None
    sector: str | None = None
    country: str | None = None
    coupon_rate: float | None = None
    maturity_date: str | None = None
    credit_rating: str | None = None


@dataclass
class EtfMetricRecord:
    as_of_date: str
    nav: float | None = None
    market_price: float | None = None
    shares_outstanding: float | None = None
    unit_change: float | None = None
    aum_native: float | None = None
    premium_discount_pct: float | None = None
    currency: str | None = None
    source: str = ""


@dataclass
class SnapshotResult:
    as_of_date: str
    source_name: str
    holdings: list[HoldingRecord] = field(default_factory=list)
    metrics: EtfMetricRecord | None = None
    aum_native: float | None = None
    nav_native: float | None = None
    status: str = "OK"
    error_message: str | None = None

    @property
    def total_weight_pct(self) -> float:
        return round(sum(h.weight_pct for h in self.holdings), 4)


def parse_number(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        if value != value:  # NaN
            return None
        return float(value)
    s = str(value).strip()
    if not s or s.lower() in {"-", "--", "---", "n/a", "na", "null", "none", "nan", "—", "–"}:
        return None
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg = True
        s = s[1:-1].strip()
    s = s.replace(",", "").replace("NT$", "").replace("US$", "").replace("$", "").replace("€", "").replace("£", "")
    s = s.replace(" ", "").replace("\u00a0", "").replace("股", "").replace("張", "").replace("單位", "")
    # Handle trailing unit multipliers like 1.23M / 4.5B / 3.2K
    mult = 1.0
    if s and s[-1] in {"B", "b"} and re.match(r"^-?\d+(\.\d+)?[Bb]$", s):
        mult = 1e9
        s = s[:-1]
    elif s and s[-1] in {"M", "m"} and re.match(r"^-?\d+(\.\d+)?[Mm]$", s):
        mult = 1e6
        s = s[:-1]
    elif s and s[-1] in {"K", "k"} and re.match(r"^-?\d+(\.\d+)?[Kk]$", s):
        mult = 1e3
        s = s[:-1]
    s = s.replace("%", "")
    try:
        num = float(s) * mult
        return -num if neg else num
    except ValueError:
        return None


def parse_percent(value: Any, decimal_ratio: bool = False) -> float | None:
    raw = str(value).strip() if value is not None else ""
    has_pct_sign = "%" in raw
    num = parse_number(value)
    if num is None:
        return None
    if decimal_ratio and not has_pct_sign:
        return round(num * 100.0, 6)
    return round(num, 6)


def parse_date_str(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    s = str(value).strip()
    if not s or s.lower() in {"-", "--", "n/a", "na", "none", "nat", "null"}:
        return None
    # Strip trailing time or Chinese labels
    s = re.sub(r"^(?:as of|data as of|fund holdings as of|資料日期|更新日期)[:：\s]*", "", s, flags=re.IGNORECASE).strip()
    # ROC year format e.g. 115/12/21 or 1151221
    m_roc = re.match(r"^(\d{2,3})[/\-年.](\d{1,2})[/\-月.](\d{1,2})日?$", s)
    if m_roc:
        yr = int(m_roc.group(1))
        if yr < 1911:
            yr += 1911
        return f"{yr:04d}-{int(m_roc.group(2)):02d}-{int(m_roc.group(3)):02d}"
    m_compact_roc = re.match(r"^(\d{7})$", s)
    if m_compact_roc:
        yr = int(s[:3]) + 1911
        return f"{yr:04d}-{int(s[3:5]):02d}-{int(s[5:7]):02d}"
    m_compact = re.match(r"^(\d{8})$", s)
    if m_compact:
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    # Strip extra date suffix like "2026-12-18 00:00:00"
    s_short = s.split("T")[0].split(" ")[0]
    formats = [
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%m/%d/%Y",
        "%m-%d-%Y",
        "%d-%b-%Y",
        "%d-%b-%y",
        "%b %d, %Y",
        "%B %d, %Y",
        "%d %b %Y",
        "%Y.%m.%d",
        "%Y年%m月%d日",
    ]
    for candidate in (s, s_short):
        for fmt in formats:
            try:
                return datetime.strptime(candidate.strip(), fmt).strftime("%Y-%m-%d")
            except ValueError:
                continue
    # Regex fallback: e.g. "Dec 18, 2026" or "18-Dec-2026" inside longer string
    m_dmy = re.search(r"(\d{1,2}-[A-Za-z]{3}-\d{4})", s)
    if m_dmy:
        try:
            return datetime.strptime(m_dmy.group(1), "%d-%b-%Y").strftime("%Y-%m-%d")
        except ValueError:
            pass
    m_month = re.search(r"([A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})", s)
    if m_month:
        txt = m_month.group(1).replace(",", "")
        for fmt in ("%b %d %Y", "%B %d %Y"):
            try:
                return datetime.strptime(txt, fmt).strftime("%Y-%m-%d")
            except ValueError:
                continue
    m_iso = re.search(r"(\d{4})[/\-](\d{1,2})[/\-](\d{1,2})", s)
    if m_iso:
        return f"{int(m_iso.group(1)):04d}-{int(m_iso.group(2)):02d}-{int(m_iso.group(3)):02d}"
    m_us = re.search(r"(\d{1,2})[/\-](\d{1,2})[/\-](\d{4})", s)
    if m_us:
        return f"{int(m_us.group(3)):04d}-{int(m_us.group(1)):02d}-{int(m_us.group(2)):02d}"
    return None


def extract_bond_info_from_name(name: str) -> tuple[float | None, str | None]:
    """Attempt to extract coupon % and maturity date from common bond display strings."""
    if not name:
        return None, None
    coupon: float | None = None
    maturity: str | None = None

    m_mat = re.search(r"(\d{1,2}/\d{1,2}/\d{4}|\d{4}[/\-]\d{2}[/\-]\d{2})", name)
    if m_mat:
        maturity = parse_date_str(m_mat.group(1))
    else:
        m_mat2 = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{2})\b", name)
        if m_mat2:
            yy = int(m_mat2.group(3))
            yr = 2000 + yy if yy <= 85 else 1900 + yy
            maturity = f"{yr:04d}-{int(m_mat2.group(1)):02d}-{int(m_mat2.group(2)):02d}"

    m_cpn = re.search(r"(?:^|\s)(\d{1,2}\.\d{1,4})\s*%?(?:\s|$)", name)
    if m_cpn:
        val = float(m_cpn.group(1))
        if 0.0 <= val <= 20.0:
            coupon = val
    return coupon, maturity


def infer_holding_type(
    raw_asset_class: str | None,
    etf_asset_class: str,
    name: str,
    ticker: str | None,
    isin_or_cusip: str | None = None,
) -> str:
    ac = (raw_asset_class or "").upper()
    nm = (name or "").upper()
    tk = (ticker or "").upper()

    cash_keywords = ("CASH", "現金", "貨幣", "MONEY MARKET", "DEPOSIT", "TREASURY BILL", "REPO", "RP ", "保證金", "MARGIN", "RECEIVABLE", "PAYABLE", "COLLATERAL", "應收", "應付", "USD CASH", "TWD CASH", "NTD")
    if "CASH" in ac or "MONEY MARKET" in ac or "現金" in ac or "流動資金" in ac:
        return "CASH"
    if any(k in nm for k in cash_keywords) and not (etf_asset_class == "BOND" and "TREASURY" in nm and "BILL" not in nm):
        if "FUTURES" not in nm and "FUTURE" not in nm:
            return "CASH"
    if tk in {"USD", "TWD", "NTD", "CASH", "XTSLA", "JPY", "EUR", "GBP"}:
        return "CASH"

    deriv_keywords = ("FUTURE", "FUTURES", "期貨", "SWAP", "OPTION", "FORWARD", "WARRANT", "選擇權", "遠期外匯", "FX FORWARD")
    if "FUTURE" in ac or "DERIVATIVE" in ac or "FX" in ac or "SWAP" in ac or any(k in nm for k in deriv_keywords):
        return "DERIVATIVE"

    bond_keywords = ("BOND", "FIXED INCOME", "TREASURY", "CORP", "DEBENTURE", "NOTE", "MBS", "ABS", "SOVEREIGN", "MUNICIPAL", "公債", "公司債", "金融債", "債券", "國庫券")
    if any(k in ac for k in ("BOND", "FIXED", "DEBT", "TREASURY", "債")):
        return "BOND"
    if etf_asset_class == "BOND" and not re.match(r"^\d{4}$", tk or ""):
        return "BOND"
    if any(k in nm for k in bond_keywords) and not re.match(r"^\d{4}$", tk or ""):
        if re.search(r"\d{1,2}\.\d+|\d{2}/\d{2}/\d{2,4}", nm):
            return "BOND"

    if etf_asset_class == "EQUITY" or "EQUITY" in ac or "STOCK" in ac or "股票" in ac:
        return "EQUITY"

    return "BOND" if etf_asset_class == "BOND" else "EQUITY"


_EXCHANGE_SUFFIX_MARKET: dict[str, str] = {
    "US": "US",
    "UN": "US",
    "UQ": "US",
    "UW": "US",
    "UP": "US",
    "TT": "TW",
    "TW": "TW",
    "TWO": "TW",
    "JP": "JP",
    "JT": "JP",
    "HK": "HK",
    "KS": "KR",
    "KP": "KR",
    "KR": "KR",
    "CH": "CN",
    "LN": "UK",
    "GY": "DE",
    "GR": "DE",
    "FP": "FR",
    "IN": "IN",
    "IS": "IN",
    "VN": "VN",
    "IM": "IT",
    "NA": "NL",
    "AU": "AU",
    "SQ": "ES",
    "SM": "ES",
    "NO": "NO",
    "SE": "CH",
    "SW": "CH",
    "DC": "DK",
    "FH": "FI",
    "BB": "BE",
    "SP": "SG",
    "SG": "SG",
    "PW": "PL",
}

_EXCHANGE_SUFFIX_RE = re.compile(
    r"^([A-Z0-9./\-]+?)(\s+|\.)(US|UN|UQ|UW|UP|TT|TW|TWO|JP|JT|HK|KS|KP|KR|CH|CN|LN|GY|GR|FP|IN|IS|VN|IM|NA|AU|SQ|SM|NO|SE|SW|SS|SZ|DC|FH|BB|SP|SG|PW)$"
)

_DASH_SUFFIX_RE = re.compile(r"^([A-Z0-9\-]+)-(US|JP|HK|CH|KS|IN|TW|TWO)$")


def parse_exchange_ticker(raw_ticker: str | None) -> tuple[str | None, str | None]:
    """Parse ticker with optional Bloomberg/Yahoo exchange suffix into (market_prefix, normalized_base)."""
    if not raw_ticker:
        return None, None
    t = str(raw_ticker).strip().upper()
    if not t or t in {"-", "--", "N/A", "NONE", "NAN"}:
        return None, None
    t = re.sub(r"\s+EQUITY$", "", t).strip()
    m = _EXCHANGE_SUFFIX_RE.match(t)
    if m:
        raw_base, sep, suf = m.group(1), m.group(2), m.group(3)
        base = raw_base.replace(".", "-").replace("/", "-").strip()
        if suf == "CN":
            mkt = "CN" if re.match(r"^\d{6}$", base) else "CA"
        elif suf == "SS":
            mkt = "CN" if (sep == "." and re.match(r"^\d{6}$", base)) else "SE"
        elif suf == "SZ":
            mkt = "CN" if (sep == "." and re.match(r"^\d{6}$", base)) else None
        else:
            mkt = _EXCHANGE_SUFFIX_MARKET.get(suf)
        if mkt == "HK" and re.match(r"^\d{1,5}$", base):
            base = base.zfill(4)
        return mkt, base
    base = t.replace(".", "-").replace("/", "-").strip()
    return None, base or None


def normalize_ticker(raw_ticker: str | None, market: str) -> str | None:
    if not raw_ticker:
        return None
    t = str(raw_ticker).strip().upper()
    if not t or t in {"-", "--", "N/A", "NONE", "NAN"}:
        return None
    _, base = parse_exchange_ticker(t)
    if not base:
        return None
    if market == "TW":
        m_tw = re.match(r"^(\d{4,6}[A-Z]?)$", base)
        if m_tw:
            return m_tw.group(1)
    return base


def normalize_constituent_key(
    market: str,
    holding_type: str,
    ticker: str | None,
    isin_or_cusip: str | None,
    name: str,
    coupon_rate: float | None = None,
    maturity_date: str | None = None,
) -> str:
    clean_name = re.sub(r"[^A-Z0-9\u4e00-\u9fff]+", "_", (name or "UNKNOWN").upper()).strip("_")
    clean_code = re.sub(r"[^A-Z0-9]", "", (isin_or_cusip or "").upper())

    if holding_type == "CASH":
        cur = ticker.upper() if ticker and len(ticker) <= 5 else "CASH"
        return f"CASH:{cur}" if cur != "CASH" else f"CASH:{clean_name[:24]}"

    if holding_type == "DERIVATIVE":
        code = normalize_ticker(ticker, market) or clean_code or clean_name[:28]
        return f"DERIV:{code}"

    if holding_type == "BOND":
        if clean_code and len(clean_code) >= 8:
            return f"BOND:{clean_code}"
        parts = [clean_name[:28]]
        if coupon_rate is not None:
            parts.append(f"{coupon_rate:.3f}".rstrip("0").rstrip("."))
        if maturity_date:
            parts.append(maturity_date.replace("-", ""))
        return "BOND:" + "_".join(p for p in parts if p)

    # EQUITY / OTHER
    ex_mkt, base = parse_exchange_ticker(ticker)
    if base:
        if ex_mkt:
            return f"{ex_mkt}:{base}"
        if re.match(r"^\d{4,6}[A-Z]?$", base):
            return f"TW:{base}"
        return f"US:{base}"
    if clean_code and len(clean_code) >= 8:
        return f"ISIN:{clean_code}"
    return f"{market}:{clean_name[:32]}"


def canonicalize_holding_key(
    constituent_key: str,
    ticker: str | None,
    holding_type: str = "EQUITY",
) -> str:
    """Canonicalize legacy/mismatched equity constituent_key values across adapters."""
    ck = str(constituent_key or "").strip()
    ht = str(holding_type or "EQUITY").upper()
    if ht in ("CASH", "DERIVATIVE", "BOND") or ck.startswith(("CASH:", "DERIV:", "BOND:", "ISIN:")):
        return ck

    tk_mkt, tk_base = parse_exchange_ticker(ticker)
    if tk_mkt and tk_base:
        return f"{tk_mkt}:{tk_base}"

    if ":" in ck:
        prefix, rest = ck.split(":", 1)
        if len(prefix) == 2 and prefix.isalpha():
            ck_mkt, ck_base = parse_exchange_ticker(rest)
            if ck_mkt and ck_base:
                return f"{ck_mkt}:{ck_base}"
            m_dash = _DASH_SUFFIX_RE.match(rest.strip().upper())
            if m_dash:
                dbase, dsuf = m_dash.group(1), m_dash.group(2)
                dmkt = _EXCHANGE_SUFFIX_MARKET.get(dsuf, dsuf)
                if dmkt == "HK" and re.match(r"^\d{1,5}$", dbase):
                    dbase = dbase.zfill(4)
                return f"{dmkt}:{dbase}"

    if tk_base and " " not in tk_base and "_" not in tk_base:
        if re.match(r"^\d{4,6}[A-Z]?$", tk_base):
            return f"TW:{tk_base}"
        if re.match(r"^[A-Z][A-Z0-9\-]{0,9}$", tk_base):
            return f"US:{tk_base}"

    return ck


class BaseHoldingAdapter(ABC):
    key: str = "base"

    @abstractmethod
    def fetch_latest(self, etf_row: dict[str, Any], settings: dict[str, str]) -> SnapshotResult:
        raise NotImplementedError

    def fetch_historical(
        self, etf_row: dict[str, Any], periods: int, settings: dict[str, str]
    ) -> list[SnapshotResult]:
        return []
