from __future__ import annotations

import io
import re
from datetime import datetime
from typing import Any

import pandas as pd

from backend.adapters.base import (
    HoldingRecord,
    SnapshotResult,
    extract_bond_info_from_name,
    infer_holding_type,
    normalize_constituent_key,
    parse_date_str,
    parse_number,
    parse_percent,
)


HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "ticker": ("ticker", "symbol", "code", "代號", "代碼", "股票代號", "股票代碼", "stock_id"),
    "name": ("name", "security", "holding", "description", "名稱", "股票名稱", "投資標的", "標的名稱", "成分股", "債券名稱"),
    "weight": ("weight", "weight%", "pct", "ratio", "allocation", "權重", "比例", "佔比", "占比", "投資比例"),
    "shares": ("shares", "quantity", "qty", "units", "股數", "持有股數", "張數"),
    "par_value": ("par", "parvalue", "facevalue", "nominal", "面額"),
    "market_value": ("marketvalue", "value", "mv", "市值", "金額"),
    "isin": ("isin", "cusip", "sedol"),
    "sector": ("sector", "industry", "產業", "產業別"),
    "country": ("country", "location", "region", "國家", "地區"),
    "currency": ("currency", "ccy", "幣別"),
    "coupon": ("coupon", "couponrate", "票息", "票面利率"),
    "maturity": ("maturity", "maturitydate", "到期日"),
    "rating": ("rating", "creditrating", "信評", "信用評等"),
    "asset_class": ("assetclass", "type", "holdingtype", "資產類別", "類型"),
}


def _match_col(col_name: str, field_key: str) -> bool:
    norm = re.sub(r"[\s_\-()%（）]+", "", str(col_name).lower())
    return any(alias in norm for alias in HEADER_ALIASES[field_key])


def parse_uploaded_file(
    content: bytes,
    filename: str,
    etf_row: dict[str, Any],
    as_of_date_override: str | None = None,
) -> SnapshotResult:
    """Parse user-uploaded CSV or Excel holdings file with smart bilingual header mapping."""
    lower_name = (filename or "").lower()
    if lower_name.endswith((".xlsx", ".xls")):
        df = pd.read_excel(io.BytesIO(content))
    else:
        df = None
        for enc in ("utf-8-sig", "utf-8", "cp950", "big5", "latin-1"):
            try:
                text = content.decode(enc)
                df = pd.read_csv(io.StringIO(text))
                if len(df.columns) >= 2:
                    break
            except Exception:
                continue
        if df is None:
            raise ValueError("無法解析 CSV 編碼，請確認檔案為 UTF-8 或 Big5 格式。")

    if df.empty:
        raise ValueError("上傳的檔案沒有任何資料列。")

    col_map: dict[str, str] = {}
    for field_key in HEADER_ALIASES:
        for c in df.columns:
            if _match_col(str(c), field_key) and c not in col_map.values():
                col_map[field_key] = c
                break

    if "name" not in col_map and "ticker" not in col_map:
        raise ValueError(f"找不到名稱或代號欄位，偵測到的欄位：{list(df.columns)}")
    if "weight" not in col_map:
        raise ValueError(f"找不到權重/比例欄位，偵測到的欄位：{list(df.columns)}")

    market = str(etf_row.get("market", "TW")).upper()
    asset_class = str(etf_row.get("asset_class", "EQUITY")).upper()
    default_ccy = str(etf_row.get("currency", "TWD")).upper()
    shares_col = col_map.get("shares", "")
    is_lots = "張" in str(shares_col)

    holdings: list[HoldingRecord] = []
    for _, row in df.iterrows():
        raw_ticker = str(row[col_map["ticker"]]).strip() if "ticker" in col_map and pd.notna(row[col_map["ticker"]]) else None
        raw_name = str(row[col_map["name"]]).strip() if "name" in col_map and pd.notna(row[col_map["name"]]) else (raw_ticker or "")
        if not raw_name or raw_name.lower() in {"nan", "total", "合計", "總計"}:
            continue
        weight = parse_percent(row[col_map["weight"]])
        if weight is None:
            continue
        isin = str(row[col_map["isin"]]).strip().upper() if "isin" in col_map and pd.notna(row[col_map["isin"]]) else None
        raw_ac = str(row[col_map["asset_class"]]).strip() if "asset_class" in col_map and pd.notna(row[col_map["asset_class"]]) else None
        htype = infer_holding_type(raw_ac, asset_class, raw_name, raw_ticker, isin)

        shares = parse_number(row[col_map["shares"]]) if "shares" in col_map else None
        if shares is not None and is_lots:
            shares *= 1000.0
        par_value = parse_number(row[col_map["par_value"]]) if "par_value" in col_map else None
        if htype == "BOND" and par_value is None and shares is not None:
            par_value = shares
            shares = None

        mv = parse_number(row[col_map["market_value"]]) if "market_value" in col_map else None
        sector = str(row[col_map["sector"]]).strip() if "sector" in col_map and pd.notna(row[col_map["sector"]]) else None
        country = str(row[col_map["country"]]).strip() if "country" in col_map and pd.notna(row[col_map["country"]]) else None
        currency = str(row[col_map["currency"]]).strip().upper() if "currency" in col_map and pd.notna(row[col_map["currency"]]) else default_ccy
        coupon = parse_number(row[col_map["coupon"]]) if "coupon" in col_map else None
        maturity = parse_date_str(row[col_map["maturity"]]) if "maturity" in col_map else None
        rating = str(row[col_map["rating"]]).strip() if "rating" in col_map and pd.notna(row[col_map["rating"]]) else None

        if htype == "BOND" and (coupon is None or maturity is None):
            c2, m2 = extract_bond_info_from_name(raw_name)
            coupon = coupon if coupon is not None else c2
            maturity = maturity or m2

        ckey = normalize_constituent_key(market, htype, raw_ticker, isin, raw_name, coupon, maturity)
        holdings.append(
            HoldingRecord(
                constituent_key=ckey,
                holding_type=htype,
                name=raw_name,
                weight_pct=round(weight, 4),
                ticker=raw_ticker,
                isin_or_cusip=isin,
                shares=shares,
                par_value=par_value,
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
        raise ValueError("解析完成但未取得任何有效持股列。")

    holdings.sort(key=lambda h: h.weight_pct, reverse=True)
    as_of = parse_date_str(as_of_date_override) or datetime.now().strftime("%Y-%m-%d")
    return SnapshotResult(
        as_of_date=as_of,
        source_name=f"manual_import:{filename}",
        holdings=holdings,
        status="OK",
    )
