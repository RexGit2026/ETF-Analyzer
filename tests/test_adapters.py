from __future__ import annotations

import io
import openpyxl

from backend.adapters.base import (
    canonicalize_holding_key,
    extract_bond_info_from_name,
    normalize_constituent_key,
    parse_date_str,
    parse_number,
    parse_percent,
)
from backend.adapters.csv_importer import parse_uploaded_file
from backend.adapters.tw_moneydj import MoneyDJAdapter
from backend.adapters.us_ark import ArkAdapter
from backend.adapters.us_ishares import ISharesAdapter
from backend.adapters.us_sec_nport import parse_nport_xml
from backend.adapters.us_ssga import SsgaAdapter
from backend.adapters.us_vanguard import VanguardAdapter


def test_parse_helpers():
    assert parse_number("1,234,567.89") == 1234567.89
    assert parse_number("(500)") == -500.0
    assert parse_number("NT$2.5B") == 2.5e9
    assert parse_number("--") is None
    assert parse_percent("12.34%") == 12.34
    assert parse_percent(0.0525, decimal_ratio=True) == 5.25
    assert parse_date_str("115/12/21") == "2026-12-21"
    assert parse_date_str("Dec 18, 2026") == "2026-12-18"
    assert parse_date_str("20261218") == "2026-12-18"


def test_constituent_key_normalization():
    assert normalize_constituent_key("TW", "EQUITY", "2330 TT", None, "台積電") == "TW:2330"
    assert normalize_constituent_key("TW", "EQUITY", "2330.TW", None, "台積電") == "TW:2330"
    assert normalize_constituent_key("US", "EQUITY", "BRK.B", None, "Berkshire Hathaway") == "US:BRK-B"
    assert normalize_constituent_key("US", "BOND", None, "US912810TT51", "US TREASURY", 4.125, "2053-08-15") == "BOND:US912810TT51"
    k1 = normalize_constituent_key("TW", "BOND", None, None, "US TREASURY N/B", 4.25, "2054-02-15")
    k2 = normalize_constituent_key("US", "BOND", None, None, "US TREASURY N/B", 4.25, "2054-02-15")
    assert k1 == k2 and k1.startswith("BOND:")

    # Exchange-aware normalization for global holdings inside TW/US ETFs
    assert normalize_constituent_key("TW", "EQUITY", "PLTR US", None, "PALANTIR") == "US:PLTR"
    assert normalize_constituent_key("TW", "EQUITY", "AVGO.US", None, "BROADCOM") == "US:AVGO"
    assert normalize_constituent_key("TW", "EQUITY", "BRK/B US", None, "BERKSHIRE") == "US:BRK-B"
    assert normalize_constituent_key("TW", "EQUITY", "6787 JP", None, "IRISO") == "JP:6787"
    assert normalize_constituent_key("TW", "EQUITY", "1332 JT", None, "NISSUI") == "JP:1332"
    assert normalize_constituent_key("TW", "EQUITY", "1332.JP", None, "NISSUI") == "JP:1332"
    assert normalize_constituent_key("TW", "EQUITY", "581A JP", None, "GO INC") == "JP:581A"
    assert normalize_constituent_key("TW", "EQUITY", "700.HK", None, "TENCENT") == "HK:0700"
    assert normalize_constituent_key("TW", "EQUITY", "0700 HK", None, "TENCENT") == "HK:0700"
    assert normalize_constituent_key("TW", "EQUITY", "000660 KP", None, "SK HYNIX") == "KR:000660"
    assert normalize_constituent_key("TW", "EQUITY", "000660.KS", None, "SK HYNIX") == "KR:000660"
    assert normalize_constituent_key("TW", "EQUITY", "000001 CH", None, "PING AN") == "CN:000001"
    assert normalize_constituent_key("TW", "EQUITY", "000001.CH", None, "PING AN") == "CN:000001"
    assert normalize_constituent_key("US", "EQUITY", "ABX CN", None, "BARRICK") == "CA:ABX"
    assert normalize_constituent_key("US", "EQUITY", "AAK SS", None, "AAK AB") == "SE:AAK"
    assert normalize_constituent_key("TW", "EQUITY", "2330", None, "台積電") == "TW:2330"

    # Canonicalization of legacy mismatched keys stored in SQLite
    assert canonicalize_holding_key("TW:PLTR US", "PLTR US", "EQUITY") == "US:PLTR"
    assert canonicalize_holding_key("US:NVDA-US", "NVDA.US", "EQUITY") == "US:NVDA"
    assert canonicalize_holding_key("US:NVDA-US", None, "EQUITY") == "US:NVDA"
    assert canonicalize_holding_key("TW:581A JP", "581A JP", "EQUITY") == "JP:581A"
    assert canonicalize_holding_key("TW:6787", "6787 JP", "EQUITY") == "JP:6787"
    assert canonicalize_holding_key("US:1332-JP", None, "EQUITY") == "JP:1332"
    assert canonicalize_holding_key("US:700-HK", None, "EQUITY") == "HK:0700"
    assert canonicalize_holding_key("US:000001-CH", None, "EQUITY") == "CN:000001"
    assert canonicalize_holding_key("US:000660-KS", None, "EQUITY") == "KR:000660"
    assert canonicalize_holding_key("US:600519-SS", "600519.SS", "EQUITY") == "CN:600519"
    assert canonicalize_holding_key("BOND:US912810TT51", None, "BOND") == "BOND:US912810TT51"
    assert canonicalize_holding_key("CASH:CASH", "CASH", "CASH") == "CASH:CASH"


def test_bond_info_extraction():
    coupon, maturity = extract_bond_info_from_name("US TREASURY N/B 4.25 02/15/2054")
    assert coupon == 4.25
    assert maturity == "2054-02-15"


def test_ishares_csv_equity_and_bond():
    equity_csv = """iShares Semiconductor ETF
Fund Holdings as of,"Dec 18, 2026"
Net Assets,"$12,000,000,000.00"
Shares Outstanding,"50,000,000.00"

Ticker,Name,Sector,Asset Class,Market Value,Weight (%),Notional Value,Shares,Price,Location,Exchange,Currency,FX Rate,Market Currency,Accrual Date
"NVDA","NVIDIA CORP","Information Technology","Equity","1,200,000,000.00","10.00","1,200,000,000.00","8,000,000","150.00","United States","NASDAQ","USD","1.00","USD","-"
"AMD","ADVANCED MICRO DEVICES INC","Information Technology","Equity","960,000,000.00","8.00","960,000,000.00","6,000,000","160.00","United States","NASDAQ","USD","1.00","USD","-"
"USD","USD CASH","-","Cash","60,000,000.00","0.50","60,000,000.00","60,000,000","1.00","United States","-","USD","1.00","USD","-"
"""
    adapter = ISharesAdapter()
    res = adapter.parse_csv(equity_csv, "SOXX", "EQUITY")
    assert res.as_of_date == "2026-12-18"
    assert res.aum_native == 12e9
    assert res.metrics is not None and res.metrics.shares_outstanding == 50e6
    assert res.metrics.nav == 240.0
    assert len(res.holdings) == 3
    assert res.holdings[0].constituent_key == "US:NVDA"

    bond_csv = """iShares 20+ Year Treasury Bond ETF
Fund Holdings as of,"Dec 18, 2026"
Net Assets,"$50,000,000,000.00"
Shares Outstanding,"500,000,000.00"

Name,Sector,Asset Class,Market Value,Weight (%),Par Value,ISIN,Coupon (%),Maturity,Location,Currency
"TREASURY BOND","Treasury","Fixed Income","2,500,000,000.00","5.00","2,800,000,000.00","US912810TT51","4.125","Aug 15, 2053","United States","USD"
"""
    res_b = adapter.parse_csv(bond_csv, "TLT", "BOND")
    assert len(res_b.holdings) == 1
    b = res_b.holdings[0]
    assert b.holding_type == "BOND"
    assert b.constituent_key == "BOND:US912810TT51"
    assert b.coupon_rate == 4.125
    assert b.maturity_date == "2053-08-15"
    assert b.par_value == 2.8e9


def test_ssga_xlsx_parser():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Fund Name:", "SPDR S&P 500 ETF Trust"])
    ws.append(["Holdings:", "As of 18-Dec-2026"])
    ws.append([])
    ws.append(["Name", "Ticker", "Identifier", "SEDOL", "Weight", "Sector", "Shares Held", "Local Currency"])
    ws.append(["Apple Inc.", "AAPL", "037833100", "2046251", 7.15, "Information Technology", 170000000, "USD"])
    ws.append(["Microsoft Corp", "MSFT", "594918104", "2588173", 6.50, "Information Technology", 85000000, "USD"])
    buf = io.BytesIO()
    wb.save(buf)

    res = SsgaAdapter().parse_xlsx(buf.getvalue(), "SPY", "EQUITY")
    assert res.as_of_date == "2026-12-18"
    assert len(res.holdings) == 2
    assert res.holdings[0].constituent_key == "US:AAPL"
    assert res.holdings[0].weight_pct == 7.15


def test_ark_and_vanguard_and_sec_nport_parsers():
    ark_csv = """date,fund,company,ticker,cusip,shares,market value ($),weight (%)
12/18/2026,ARKK,TESLA INC,TSLA,88160R101,1000000,"$250,000,000.00",10.50
"""
    res_ark = ArkAdapter().parse_csv(ark_csv, "ARKK")
    assert res_ark.as_of_date == "2026-12-18"
    assert res_ark.holdings[0].constituent_key == "US:TSLA"

    vg_json = {
        "asOfDate": "2026-11-30",
        "fund": {
            "entity": [
                {"longName": "Apple Inc.", "ticker": "AAPL", "percentWeight": 7.1, "sharesHeld": 1000000, "marketValue": 230000000, "sectorName": "Technology"}
            ]
        },
    }
    res_vg = VanguardAdapter().parse_json(vg_json, "VOO", "EQUITY")
    assert res_vg.as_of_date == "2026-11-30"
    assert res_vg.holdings[0].constituent_key == "US:AAPL"

    nport_xml = """<?xml version="1.0" encoding="UTF-8"?>
<edgarSubmission xmlns="http://www.sec.gov/edgar/nport">
  <formData>
    <genInfo><repPdDate>2026-10-31</repPdDate></genInfo>
    <fundInfo><netAssets>100000000</netAssets></fundInfo>
    <invstOrSecs>
      <invstOrSec>
        <name>US TREASURY N/B</name>
        <cusip>912810TT5</cusip>
        <balance>10000000</balance>
        <units>PA</units>
        <curCd>USD</curCd>
        <valUSD>9500000</valUSD>
        <pctVal>9.50</pctVal>
        <assetCat>DBT</assetCat>
        <invCountry>US</invCountry>
        <identifiers><isin value="US912810TT51"/></identifiers>
        <debtSec><maturityDt>2053-08-15</maturityDt><couponRt>4.125</couponRt></debtSec>
      </invstOrSec>
    </invstOrSecs>
  </formData>
</edgarSubmission>
"""
    res_np = parse_nport_xml(nport_xml, "TLT", "BOND")
    assert res_np.as_of_date == "2026-10-31"
    assert res_np.aum_native == 100000000.0
    assert res_np.holdings[0].constituent_key == "BOND:US912810TT51"
    assert res_np.holdings[0].coupon_rate == 4.125
    assert res_np.holdings[0].maturity_date == "2053-08-15"


def test_moneydj_and_csv_importer():
    html = """
    <html><body>
      <div>資料日期：2026/12/18</div>
      <table>
        <tr><th>股票名稱</th><th>持股比例(%)</th><th>股數</th></tr>
        <tr><td><a href="/etf/x/basic/Basic0007.xdjhtm?etfid=2330.TW">台積電</a></td><td>55.20</td><td>100,000,000</td></tr>
        <tr><td><a href="/etf/x/basic/Basic0007.xdjhtm?etfid=2317.TW">鴻海</a></td><td>6.30</td><td>50,000,000</td></tr>
      </table>
    </body></html>
    """
    res = MoneyDJAdapter().parse_html(html, "0050", "EQUITY", "Basic0007a")
    assert res.as_of_date == "2026-12-18"
    assert len(res.holdings) == 2
    assert res.holdings[0].constituent_key == "TW:2330"
    assert res.holdings[0].shares == 100000000.0

    csv_bytes = "代號,名稱,權重%,張數\n2330,台積電,55.0,10000\n2454,聯發科,5.0,2000\n".encode("utf-8-sig")
    res_up = parse_uploaded_file(csv_bytes, "test.csv", {"market": "TW", "asset_class": "EQUITY", "currency": "TWD"}, "2026-12-20")
    assert res_up.as_of_date == "2026-12-20"
    assert res_up.holdings[0].shares == 10000000.0  # 10000 張 -> 10,000,000 股


def test_nport_series_name_guard():
    import pytest
    bad_xml = """<?xml version="1.0" encoding="UTF-8"?>
<edgarSubmission xmlns="http://www.sec.gov/edgar/nport">
  <formData>
    <genInfo><seriesName>iShares Core S&amp;P 500 ETF</seriesName><repPdDate>2026-09-30</repPdDate></genInfo>
    <fundInfo><netAssets>100</netAssets></fundInfo>
    <invstOrSecs/>
  </formData>
</edgarSubmission>
"""
    with pytest.raises(ValueError, match="does not match"):
        parse_nport_xml(bad_xml, "SOXX", "EQUITY", expected_name="iShares Semiconductor ETF")
    # Matching series passes
    res = parse_nport_xml(bad_xml, "IVV", "EQUITY", expected_name="iShares Core S&P 500 ETF")
    assert res.as_of_date == "2026-09-30"

