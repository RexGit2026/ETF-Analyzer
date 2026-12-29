from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.adapters.tw_ezmoney import EzMoneyAdapter
from backend.adapters.tw_issuers import YuantaEtfAdapter
from backend.adapters.tw_moneydj import MoneyDJAdapter
from backend.database import db_session, init_db
from backend.services.analytics import compute_breakdown
from backend.services.static_export import export_static_bundle
from backend.services.sync_service import save_snapshot


def test_ezmoney_parser_stocks_futures_cash_and_metrics():
    payload = [
        {"AssetCode": "NAV", "AssetName": "淨資產", "Value": 1000000000.0, "EditDate": "2026-12-21T16:28:23"},
        {"AssetCode": "OUT_UNIT", "AssetName": "流通在外單位數", "Value": 50000000.0},
        {"AssetCode": "P_UNIT", "AssetName": "每單位淨值", "Value": 20.0},
        {"AssetCode": "CASH", "AssetName": "現金", "MoneyType": "NTD", "Value": 50000000.0},
        {
            "AssetCode": "ST",
            "AssetName": "股票",
            "Details": [
                {"DetailCode": "2330", "DetailName": "台積電", "Share": 20216000.0, "Amount": 400000000.0, "NavRate": 17.37, "TranDate": "2026-12-21T00:00:00"}
            ],
        },
        {
            "AssetCode": "GD",
            "AssetName": "期貨(名目本金)",
            "Details": [
                {"DetailCode": "TX", "DetailName": "台指期貨", "MTH": "2027/01", "Share": 1533.0, "Amount": 120000000.0, "NavRate": 4.79, "TranDate": "2026-12-21T00:00:00"}
            ],
        },
    ]
    res = EzMoneyAdapter().parse_json(payload, "00981A")
    assert res.as_of_date == "2026-12-21"
    assert res.aum_native == 1000000000.0
    assert res.metrics is not None and res.metrics.shares_outstanding == 50000000.0
    by_k = {h.constituent_key: h for h in res.holdings}
    assert by_k["TW:2330"].shares == 20216000.0
    assert by_k["DERIV:TX_202701"].holding_type == "DERIVATIVE"
    assert by_k["CASH:CASH"].weight_pct == 5.0


def test_moneydj_prefers_holdings_date_over_sector_date():
    html = """
    <html><body>
      <div>持股分佈(依產業) 資料日期：2026/12/11</div>
      <div>主動統一台股增長-持股明細 資料日期：2026/11/30</div>
      <table>
        <tr><th>股票名稱</th><th>持股比例(%)</th><th>股數</th></tr>
        <tr><td><a href="/etf/x/basic/Basic0007.xdjhtm?etfid=2330.TW">台積電</a></td><td>17.0</td><td>20,000,000</td></tr>
      </table>
    </body></html>
    """
    res = MoneyDJAdapter().parse_html(html, "00981A", "EQUITY", "Basic0007a")
    assert res.as_of_date == "2026-11-30"


def test_yuanta_nuxt_parser():
    fake_html = (
        '<script>window.__NUXT__=(function(a,b,c,d){return {FundWeights:{'
        'Summary:{fundsize:100000000},'
        'StockWeights:[{code:a,name:b,weights:59.79,qty:685148068}],'
        'FutureWeights:[{code:c,ym:d,name:"臺股期貨",weights:.49,qty:1548}],'
        'ETFWeights:[],BondWeights:[]}}'
        '}("2330","台積電","TX","202701"));</script>'
        '<div>2026/12/21 商品權重</div>'
    )
    res = YuantaEtfAdapter().parse_nuxt_html(fake_html, "0050", "EQUITY")
    assert res.as_of_date == "2026-12-21"
    assert len(res.holdings) == 2
    by_k = {h.constituent_key: h for h in res.holdings}
    assert by_k["TW:2330"].shares == 685148068
    assert by_k["DERIV:TX_202701"].weight_pct == 0.49


def test_asset_summary_and_static_export(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "upg.db"
    import backend.config as cfg
    import backend.database as dbmod

    monkeypatch.setattr(cfg, "DB_PATH", db_file)
    monkeypatch.setattr(dbmod, "DB_PATH", db_file)
    init_db(db_file, seed=True)

    payload = [
        {"AssetCode": "NAV", "Value": 1000.0, "EditDate": "2026-12-21T16:00:00"},
        {"AssetCode": "ST", "Details": [{"DetailCode": "2330", "DetailName": "台積電", "Share": 100.0, "Amount": 800.0, "NavRate": 80.0, "TranDate": "2026-12-21"}]},
        {"AssetCode": "CASH", "AssetName": "現金", "Value": 200.0},
    ]
    snap = EzMoneyAdapter().parse_json(payload, "00981A")
    with db_session(db_file) as conn:
        eid = conn.execute("SELECT id FROM etfs WHERE symbol='00981A'").fetchone()["id"]
        save_snapshot(conn, int(eid), snap)
        brk = compute_breakdown(conn, int(eid))
        types = {a["holding_type"]: a["weight_to"] for a in brk["asset_summary"]}
        assert types["EQUITY"] == 80.0
        assert types["CASH"] == 20.0

    out_dir = tmp_path / "static-data"
    manifest = export_static_bundle(out_dir, db_path=db_file)
    assert manifest["exported_etf_files"] >= 1
    assert (out_dir / "manifest.json").exists()
    assert (out_dir / "etfs.json").exists()
    data = json.loads((out_dir / "etfs" / f"{eid}.json").read_text(encoding="utf-8"))
    assert "2026-12-21" in data["holdings_by_date"]


def test_sync_tw_market_catalog_enables_track_holdings(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "cat.db"
    import backend.config as cfg
    import backend.database as dbmod
    import backend.services.sync_service as ss
    from backend.adapters.base import EtfMetricRecord
    from backend.adapters.tw_metrics import TwEtfCatalogEntry

    monkeypatch.setattr(cfg, "DB_PATH", db_file)
    monkeypatch.setattr(dbmod, "DB_PATH", db_file)
    init_db(db_file, seed=True)

    fake_catalog = {
        "00870B": TwEtfCatalogEntry(
            symbol="00870B",
            name="元大15年EM主權債",
            asset_class="BOND",
            issuer="元大",
            metric=EtfMetricRecord(as_of_date="2026-12-22", nav=27.16, shares_outstanding=500000.0, aum_native=13580000.0, currency="TWD", source="test"),
        ),
        "00999X": TwEtfCatalogEntry(
            symbol="00999X",
            name="測試台股ETF",
            asset_class="EQUITY",
            issuer="測試",
            metric=EtfMetricRecord(as_of_date="2026-12-22", nav=15.0, shares_outstanding=100000.0, aum_native=1500000.0, currency="TWD", source="test"),
        ),
    }
    monkeypatch.setattr(ss, "fetch_tw_all_etf_catalog", lambda: fake_catalog)

    res = ss.sync_tw_market_catalog()
    assert res["total_tw_etfs"] == 2
    assert res["new_added"] == 2

    with db_session(db_file) as conn:
        r1 = conn.execute("SELECT adapter_key, track_holdings FROM etfs WHERE symbol='00870B'").fetchone()
        r2 = conn.execute("SELECT adapter_key, track_holdings FROM etfs WHERE symbol='00999X'").fetchone()
        assert r1["adapter_key"] == "tw_yuanta" and r1["track_holdings"] == 1
        assert r2["adapter_key"] == "tw_moneydj" and r2["track_holdings"] == 1


def test_tw_ticker_resolution_and_repair(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "dir.db"
    import backend.config as cfg
    import backend.database as dbmod
    from backend.adapters.base import HoldingRecord, SnapshotResult
    from backend.services.analytics import compute_reverse_lookup
    from backend.services.market_data import repair_tw_holding_tickers

    monkeypatch.setattr(cfg, "DB_PATH", db_file)
    monkeypatch.setattr(dbmod, "DB_PATH", db_file)
    init_db(db_file, seed=True)

    with db_session(db_file) as conn:
        conn.execute(
            "INSERT INTO tw_stock_directory (ticker, name, norm_name, market, updated_at) VALUES ('6213', '聯茂', '聯茂', 'TWSE', '2026-12-22')"
        )
        id_0050 = int(conn.execute("SELECT id FROM etfs WHERE symbol='0050'").fetchone()["id"])
        id_0056 = int(conn.execute("SELECT id FROM etfs WHERE symbol='0056'").fetchone()["id"])

        # New MoneyDJ snapshot without ticker -> auto-resolved to TW:6213 on save
        save_snapshot(conn, id_0050, SnapshotResult(
            as_of_date="2026-12-22",
            source_name="moneydj_basic0007a",
            holdings=[HoldingRecord("TW:聯茂", "EQUITY", "聯茂", 1.5, ticker=None, shares=10000.0)],
        ))
        h = conn.execute("SELECT ticker, constituent_key FROM holdings WHERE etf_id=?", (id_0050,)).fetchone()
        assert h["ticker"] == "6213" and h["constituent_key"] == "TW:6213"

        # Simulate legacy unresolved row directly in DB and verify repair_tw_holding_tickers fixes it
        save_snapshot(conn, id_0056, SnapshotResult(
            as_of_date="2026-11-30",
            source_name="moneydj_basic0007a",
            holdings=[HoldingRecord("TW:聯茂", "EQUITY", "聯茂", 0.5, ticker="6213", shares=5000.0)],
        ))
        conn.execute("UPDATE holdings SET ticker=NULL, constituent_key='TW:聯茂' WHERE etf_id=?", (id_0056,))
        repaired = repair_tw_holding_tickers(conn)
        assert repaired == 1

        rev = compute_reverse_lookup(conn, "6213")
        assert rev["total"] == 2


def test_watchlists_service_and_futures_flag(tmp_path: Path):
    from backend.routers.etfs import _is_futures_or_leveraged
    from backend.services.watchlist_service import load_watchlists, reset_watchlists, save_watchlists

    assert _is_futures_or_leveraged("00693U", "街口標普高盛黃豆ER") is True
    assert _is_futures_or_leveraged("00706L", "期元大S&P日圓正2") is True
    assert _is_futures_or_leveraged("00707R", "期元大S&P日圓反1") is True
    assert _is_futures_or_leveraged("0050", "元大台灣50") is False
    assert _is_futures_or_leveraged("00981A", "主動統一台股增長") is False

    wl_file = tmp_path / "watchlists.json"
    d0 = load_watchlists(wl_file)
    assert len(d0["groups"]) == 5

    custom = d0["groups"] + [{"id": "g_test", "name": "測試群組", "market": "MIX", "description": "desc", "is_preset": False, "items": [{"symbol": "0050", "market": "TW", "name": "元大台灣50", "category": "核心", "note": "長期"}]}]
    saved = save_watchlists(custom, wl_file)
    assert len(saved["groups"]) == 6
    reloaded = load_watchlists(wl_file)
    assert reloaded["groups"][-1]["items"][0]["note"] == "長期"

    reset = reset_watchlists(wl_file)
    assert len(reset["groups"]) == 5


def test_reverse_lookup_no_bond_cusip_false_positive(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "rev.db"
    import backend.config as cfg
    import backend.database as dbmod
    from backend.adapters.base import HoldingRecord, SnapshotResult
    from backend.services.analytics import compute_reverse_lookup

    monkeypatch.setattr(cfg, "DB_PATH", db_file)
    monkeypatch.setattr(dbmod, "DB_PATH", db_file)
    init_db(db_file, seed=True)

    with db_session(db_file) as conn:
        conn.execute(
            "INSERT INTO tw_stock_directory (ticker, name, norm_name, market, updated_at) VALUES ('3036', '文曄', '文曄', 'TWSE', '2026-12-22')"
        )
        id_0050 = int(conn.execute("SELECT id FROM etfs WHERE symbol='0050'").fetchone()["id"])
        id_0056 = int(conn.execute("SELECT id FROM etfs WHERE symbol='0056'").fetchone()["id"])
        id_agg = int(conn.execute("SELECT id FROM etfs WHERE symbol='AGG'").fetchone()["id"])

        save_snapshot(conn, id_0050, SnapshotResult(
            as_of_date="2026-12-22",
            source_name="test",
            holdings=[
                HoldingRecord("TW:3036", "EQUITY", "文曄", 2.5, ticker="3036", shares=10000.0),
                HoldingRecord("TW:NVDA US", "EQUITY", "NVIDIA CORP(輝達公司)", 5.0, ticker="NVDA US", shares=1000.0),
            ],
        ))
        save_snapshot(conn, id_0056, SnapshotResult(
            as_of_date="2026-12-22",
            source_name="test",
            holdings=[HoldingRecord("BOND:UV4493036", "BOND", "MEDTRONIC INC 4.625% 03/15/2045", 1.2, isin_or_cusip="UV4493036", par_value=150000.0)],
        ))
        save_snapshot(conn, id_agg, SnapshotResult(
            as_of_date="2026-08-31",
            source_name="test",
            holdings=[HoldingRecord("BOND:US030360AD30", "BOND", "AMERICAN UNIVERSITY", 0.0015, isin_or_cusip="US030360AD30", par_value=2830000.0)],
        ))

        by_name = compute_reverse_lookup(conn, "文曄")
        assert by_name["total"] == 1
        assert by_name["matches"][0]["constituent_key"] == "TW:3036"

        by_ticker = compute_reverse_lookup(conn, "3036")
        assert by_ticker["total"] == 1
        assert by_ticker["matches"][0]["constituent_key"] == "TW:3036"

        by_isin = compute_reverse_lookup(conn, "US030360AD30")
        assert by_isin["total"] == 1
        assert by_isin["matches"][0]["etf_symbol"] == "AGG"

        by_bbg = compute_reverse_lookup(conn, "NVDA")
        assert by_bbg["total"] == 1
        assert by_bbg["matches"][0]["constituent_key"] == "TW:NVDA US"


def test_wantgoo_parser_stocks_bonds_futures_and_metrics():
    from backend.adapters.tw_wantgoo import WantGooAdapter

    adapter = WantGooAdapter()
    # 2026-12-23 00:00:00 UTC+8 -> 1797955200000 ms
    sample_eq = {
        "date": 1797955200000,
        "nav": {"navPerUnit": 27.43, "outstandingUnits": 20800790000, "totalNetAssets": 570661775539.0},
        "stockHoldings": [
            {"seq": 1, "stockCode": "2382", "stockName": "廣達", "shares": 186180000, "weight": 9.45},
            {"seq": 2, "stockCode": "2330", "stockName": "台積電", "shares": 1000000, "weight": 3.12},
        ],
        "futuresPositions": [
            {"seq": 1, "contractCode": "TX", "contracts": 1714, "targetName": "台股期貨", "weight": 2.24},
        ],
        "otherAssets": [
            {"seq": 1, "assetType": "現金", "amount": 6456446111.0, "currency": "TWD"},
        ],
    }
    res_eq = adapter.parse_json(sample_eq, "00878", "EQUITY")
    assert res_eq.as_of_date == "2026-12-23"
    assert res_eq.source_name == "wantgoo_daily"
    assert res_eq.metrics is not None and res_eq.metrics.nav == pytest.approx(27.43)
    assert res_eq.metrics.shares_outstanding == pytest.approx(20800790000)
    by_key = {h.constituent_key: h for h in res_eq.holdings}
    assert by_key["TW:2382"].shares == pytest.approx(186180000)
    assert by_key["DERIV:TX"].holding_type == "DERIVATIVE"
    assert by_key["CASH:TWD"].holding_type == "CASH"

    sample_bnd = {
        "date": 1797868800000,
        "nav": {"navPerUnit": 27.3308, "outstandingUnits": 3757380380, "totalNetAssets": 102692067796.0},
        "bondHoldings": [
            {
                "seq": 1, "couponRate": 5.125, "currency": None, "marketValue": 147724599.0,
                "weight": 4.74, "expiryDate": 2733494400000, "isin": "BBG02444V9L9",
                "issuerName": "US TREASURY N/B", "units": 151428000,
            },
        ],
    }
    res_bnd = adapter.parse_json(sample_bnd, "00687B", "BOND")
    assert res_bnd.as_of_date == "2026-12-22"
    b = res_bnd.holdings[0]
    assert b.holding_type == "BOND" and b.isin_or_cusip == "BBG02444V9L9"
    assert b.coupon_rate == pytest.approx(5.125) and b.par_value == pytest.approx(151428000)
    assert b.maturity_date is not None


def test_dashboard_xlsx_export():
    import io
    import openpyxl
    from backend.services.export_service import export_dashboard_xlsx

    items = [
        {
            "symbol": "0050", "name": "元大台灣50", "group_note": "核心", "market": "TW",
            "asset_class": "EQUITY", "is_futures_or_leveraged": False, "issuer": "元大投信",
            "currency": "TWD", "latest_aum_native": 245820600000, "latest_nav": 90.53,
            "latest_premium_discount_pct": 0.09, "latest_daily_flow_native": -4934000000,
            "total_holdings": 52, "latest_date": "2026-12-23", "snapshot_count": 4,
            "source_name": "yuanta_nuxt_daily", "latest_metrics_date": "2026-12-23",
        }
    ]
    fname, raw = export_dashboard_xlsx(items, group_name="核心清單")
    assert fname.endswith(".xlsx")
    wb = openpyxl.load_workbook(io.BytesIO(raw))
    ws = wb["ETF總覽清單"]
    assert ws.cell(row=2, column=1).value == "0050"
    assert ws.cell(row=2, column=1).number_format == "@"
    assert ws.cell(row=2, column=13).value == -4934000000
    assert ws.cell(row=2, column=12).value == pytest.approx(0.0009)


def test_reverse_lookup_total_shares_and_issued_pct(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "own.db"
    import backend.config as cfg
    import backend.database as dbmod
    from backend.adapters.base import EtfMetricRecord, HoldingRecord, SnapshotResult
    from backend.services.analytics import compute_reverse_lookup
    from backend.services.market_data import upsert_etf_metric

    monkeypatch.setattr(cfg, "DB_PATH", db_file)
    monkeypatch.setattr(dbmod, "DB_PATH", db_file)
    init_db(db_file, seed=True)

    with db_session(db_file) as conn:
        conn.execute(
            "INSERT INTO tw_stock_directory (ticker, name, norm_name, market, issued_shares, updated_at) "
            "VALUES ('3036', '文曄', '文曄', 'TWSE', 1000000000, '2026-12-23')"
        )
        conn.execute(
            "INSERT INTO market_prices (constituent_key, price_date, close_price, currency, source) "
            "VALUES ('TW:3036', '2026-12-23', 100.0, 'TWD', 'test')"
        )
        id_0050 = int(conn.execute("SELECT id FROM etfs WHERE symbol='0050'").fetchone()["id"])
        id_0056 = int(conn.execute("SELECT id FROM etfs WHERE symbol='0056'").fetchone()["id"])

        # Exact holding: 5,000,000 shares (0.5%)
        save_snapshot(conn, id_0050, SnapshotResult(
            as_of_date="2026-12-23", source_name="wantgoo_daily",
            holdings=[HoldingRecord("TW:3036", "EQUITY", "文曄", 1.0, ticker="3036", shares=5_000_000.0)],
        ))
        # MoneyDJ holding without shares: AUM=1B * 0.2% / 100 = 20,000 shares estimated (0.002%)
        save_snapshot(conn, id_0056, SnapshotResult(
            as_of_date="2026-11-30", source_name="moneydj_basic0007a",
            holdings=[HoldingRecord("TW:3036", "EQUITY", "文曄", 0.2, ticker="3036", shares=None)],
        ))
        upsert_etf_metric(conn, id_0056, EtfMetricRecord(
            as_of_date="2026-12-23", aum_native=1_000_000_000.0, currency="TWD", source="twse_mis_all_etf"
        ))

        res = compute_reverse_lookup(conn, "文曄")
        s = res["summary"]
        assert s is not None
        assert s["issued_shares"] == pytest.approx(1_000_000_000.0)
        assert s["exact_etf_count"] == 1 and s["estimated_etf_count"] == 1
        assert s["total_exact_shares"] == pytest.approx(5_000_000.0)
        assert s["total_combined_shares"] == pytest.approx(5_020_000.0)
        assert s["exact_pct_of_issued"] == pytest.approx(0.5)
        assert s["combined_pct_of_issued"] == pytest.approx(0.502)


def test_multi_portfolio_crud(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "pf.db"
    import backend.config as cfg
    import backend.database as dbmod
    from fastapi.testclient import TestClient
    from backend.main import app

    monkeypatch.setattr(cfg, "DB_PATH", db_file)
    monkeypatch.setattr(dbmod, "DB_PATH", db_file)
    init_db(db_file, seed=True)

    with db_session(db_file) as conn:
        id_0050 = int(conn.execute("SELECT id FROM etfs WHERE symbol='0050'").fetchone()["id"])
        id_qqq = int(conn.execute("SELECT id FROM etfs WHERE symbol='QQQ'").fetchone()["id"])

    with TestClient(app) as client:
        r1 = client.put("/api/portfolio", json={
            "portfolio_name": "退休領息組",
            "items": [{"etf_id": id_0050, "input_mode": "WEIGHT", "weight_pct": 100, "amount_native": 0, "currency": "TWD"}],
        })
        assert r1.status_code == 200
        r2 = client.put("/api/portfolio", json={
            "portfolio_name": "成長股債組",
            "items": [
                {"etf_id": id_0050, "input_mode": "WEIGHT", "weight_pct": 50, "amount_native": 0, "currency": "TWD"},
                {"etf_id": id_qqq, "input_mode": "WEIGHT", "weight_pct": 50, "amount_native": 0, "currency": "USD"},
            ],
        })
        assert r2.status_code == 200

        names = client.get("/api/portfolio/names").json()
        assert {x["portfolio_name"]: x["item_count"] for x in names} == {"退休領息組": 1, "成長股債組": 2}

        loaded = client.get("/api/portfolio?portfolio_name=成長股債組").json()
        assert len(loaded) == 2

        dres = client.delete("/api/portfolio?portfolio_name=退休領息組")
        assert dres.status_code == 200
        names_after = client.get("/api/portfolio/names").json()
        assert [x["portfolio_name"] for x in names_after] == ["成長股債組"]


def test_metric_priority_and_cleanup(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "prio.db"
    import backend.config as cfg
    import backend.database as dbmod
    from backend.adapters.base import EtfMetricRecord
    from backend.adapters.tw_wantgoo import WantGooAdapter
    from backend.services.market_data import cleanup_corrupted_metrics, upsert_etf_metric

    monkeypatch.setattr(cfg, "DB_PATH", db_file)
    monkeypatch.setattr(dbmod, "DB_PATH", db_file)
    init_db(db_file, seed=True)

    # WantGoo must NOT emit metrics for foreign-currency secondary share classes (*K / *C)
    wg = WantGooAdapter()
    snap_k = wg.parse_json({
        "date": 1797955200000,
        "nav": {"navPerUnit": 195.65, "outstandingUnits": 1983540000, "totalNetAssets": 388087180370.0},
        "stockHoldings": [{"stockCode": "2330", "stockName": "台積電", "shares": 100, "weight": 5.0}],
    }, "00625K", "EQUITY")
    assert snap_k.metrics is None and snap_k.aum_native is None

    with db_session(db_file) as conn:
        id_0050 = int(conn.execute("SELECT id FROM etfs WHERE symbol='0050'").fetchone()["id"])
        # Official TWSE metric
        upsert_etf_metric(conn, id_0050, EtfMetricRecord(
            as_of_date="2026-12-23", nav=90.0, shares_outstanding=1_000_000.0, aum_native=90_000_000.0, currency="TWD", source="twse_mis_all_etf"
        ))
        # Lower-authority WantGoo metric on same day must NOT overwrite official data
        upsert_etf_metric(conn, id_0050, EtfMetricRecord(
            as_of_date="2026-12-23", nav=999.0, shares_outstanding=9_000_000.0, aum_native=8_991_000_000.0, currency="TWD", source="wantgoo_daily"
        ))
        row = conn.execute("SELECT nav, aum_native, source FROM etf_daily_metrics WHERE etf_id=? AND as_of_date='2026-12-23'", (id_0050,)).fetchone()
        assert row["source"] == "twse_mis_all_etf" and row["nav"] == pytest.approx(90.0)

        # Next-day WantGoo >5x spike must be blocked
        upsert_etf_metric(conn, id_0050, EtfMetricRecord(
            as_of_date="2026-12-24", nav=900.0, shares_outstanding=9_000_000.0, aum_native=8_100_000_000.0, currency="TWD", source="wantgoo_daily"
        ))
        assert conn.execute("SELECT COUNT(*) FROM etf_daily_metrics WHERE etf_id=? AND as_of_date='2026-12-24'", (id_0050,)).fetchone()[0] == 0

        # Simulate legacy corrupted row in DB and verify cleanup removes it
        conn.execute(
            "INSERT INTO etf_daily_metrics (etf_id, as_of_date, nav, shares_outstanding, aum_native, currency, source, fetched_at) "
            "VALUES (?, '2026-12-22', 900.0, 9000000.0, 8100000000.0, 'TWD', 'wantgoo_daily', '2026-12-22T00:00:00')",
            (id_0050,),
        )
        removed = cleanup_corrupted_metrics(conn)
        assert removed == 1


def test_reverse_lookup_cross_market_disambiguation(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "xmkt.db"
    import backend.config as cfg
    import backend.database as dbmod
    from backend.adapters.base import HoldingRecord, SnapshotResult
    from backend.services.analytics import compute_reverse_lookup

    monkeypatch.setattr(cfg, "DB_PATH", db_file)
    monkeypatch.setattr(dbmod, "DB_PATH", db_file)
    init_db(db_file, seed=True)

    with db_session(db_file) as conn:
        conn.execute(
            "INSERT INTO tw_stock_directory (ticker, name, norm_name, market, issued_shares, updated_at) "
            "VALUES ('7751', '竑騰', '竑騰', 'TPEX', 100000000, '2026-12-24')"
        )
        conn.execute(
            "INSERT INTO etfs (symbol, market, asset_class, name, issuer, currency, adapter_key, adapter_config_json, update_cadence, is_active, track_holdings, created_at) "
            "VALUES ('00661', 'TW', 'EQUITY', '元大日經225', '元大投信', 'TWD', 'tw_yuanta', '{}', 'DAILY', 1, 1, '2026-12-24')"
        )
        id_0050 = int(conn.execute("SELECT id FROM etfs WHERE symbol='0050'").fetchone()["id"])
        id_00661 = int(conn.execute("SELECT id FROM etfs WHERE symbol='00661'").fetchone()["id"])

        save_snapshot(conn, id_0050, SnapshotResult(
            as_of_date="2026-12-24", source_name="wantgoo_daily",
            holdings=[HoldingRecord("TW:7751", "EQUITY", "竑騰", 1.5, ticker="7751", shares=100000.0)],
        ))
        save_snapshot(conn, id_00661, SnapshotResult(
            as_of_date="2026-12-24", source_name="moneydj_basic0007a",
            holdings=[
                HoldingRecord("TW:7751 JP", "EQUITY", "Canon Inc", 2.0, ticker="7751 JP", shares=5000.0),
                HoldingRecord("TW:7751", "EQUITY", "佳能", 2.0, ticker="7751", shares=5000.0),
            ],
        ))

        auto_res = compute_reverse_lookup(conn, "7751", target_market="AUTO")
        assert auto_res["total"] == 1
        assert auto_res["matches"][0]["etf_symbol"] == "0050"
        assert auto_res["matches"][0]["name"] == "竑騰"

        tw_name_res = compute_reverse_lookup(conn, "竑騰", target_market="TW")
        assert tw_name_res["total"] == 1
        assert tw_name_res["matches"][0]["etf_symbol"] == "0050"

        all_res = compute_reverse_lookup(conn, "7751", target_market="ALL")
        assert all_res["total"] == 2  # TW:7751 竑騰 + TW:7751 佳能 (numeric suffix '7751 JP' still blocked)


def test_resonance_custom_filters_and_static_reverse_index(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "res.db"
    out_dir = tmp_path / "static_out"
    import backend.config as cfg
    import backend.database as dbmod
    from backend.adapters.base import EtfMetricRecord, HoldingRecord, SnapshotResult
    from backend.services.analytics import compute_resonance
    from backend.services.market_data import upsert_etf_metric

    monkeypatch.setattr(cfg, "DB_PATH", db_file)
    monkeypatch.setattr(dbmod, "DB_PATH", db_file)
    init_db(db_file, seed=True)

    with db_session(db_file) as conn:
        id_0050 = int(conn.execute("SELECT id FROM etfs WHERE symbol='0050'").fetchone()["id"])
        id_0056 = int(conn.execute("SELECT id FROM etfs WHERE symbol='0056'").fetchone()["id"])
        for eid, s1, s2 in [(id_0050, 100000.0, 120000.0), (id_0056, 50000.0, 70000.0)]:
            save_snapshot(conn, eid, SnapshotResult(
                as_of_date="2026-12-20", source_name="wantgoo_daily",
                holdings=[HoldingRecord("TW:2330", "EQUITY", "台積電", 10.0, ticker="2330", shares=s1)],
            ))
            save_snapshot(conn, eid, SnapshotResult(
                as_of_date="2026-12-23", source_name="wantgoo_daily",
                holdings=[HoldingRecord("TW:2330", "EQUITY", "台積電", 11.0, ticker="2330", shares=s2)],
            ))
            upsert_etf_metric(conn, eid, EtfMetricRecord(as_of_date="2026-12-20", nav=100.0, shares_outstanding=1e6, aum_native=1e8, currency="TWD", source="twse_mis_all_etf"))
            upsert_etf_metric(conn, eid, EtfMetricRecord(as_of_date="2026-12-23", nav=101.0, shares_outstanding=1e6, aum_native=1.01e8, currency="TWD", source="twse_mis_all_etf"))

        r_all = compute_resonance(conn, market="TW", lookback_days=30, holding_type="EQUITY", min_etf_count=2)
        assert len(r_all["consensus_buys"]) == 1 and r_all["consensus_buys"][0]["etf_count"] == 2

        r_one = compute_resonance(conn, market="TW", lookback_days=30, etf_symbols=["0050"], min_etf_count=1)
        assert r_one["compared_etfs"] == 1 and r_one["consensus_buys"][0]["etf_count"] == 1

        r_miss = compute_resonance(conn, market="TW", lookback_days=30, min_etf_count=3)
        assert len(r_miss["consensus_buys"]) == 0

    export_static_bundle(out_dir, db_path=db_file)
    rev_idx = json.loads((out_dir / "reverse_index.json").read_text(encoding="utf-8"))
    hit = next(x for x in rev_idx["items"] if x["sym"] == "0050" and x["ck"] == "TW:2330")
    assert hit["dw"] == pytest.approx(1.0)
    assert hit["dq"] == pytest.approx(20000.0)

    lb = json.loads((out_dir / "aum_leaderboard.json").read_text(encoding="utf-8"))
    assert "by_days" in lb and "1" in lb["by_days"] and "30" in lb["by_days"] and "90" in lb["by_days"]


def test_reverse_lookup_exact_tw_no_name_substring_collision(tmp_path):
    from backend.adapters.base import HoldingRecord, SnapshotResult
    from backend.services.analytics import compute_reverse_lookup

    db_file = tmp_path / "nan_ya.db"
    init_db(db_file, seed=False)
    with db_session(db_file) as conn:
        conn.executemany(
            "INSERT INTO tw_stock_directory (ticker, name, norm_name, market, issued_shares, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            [
                ("1303", "南亞", "南亞", "TWSE", 7_930_821_589.0, "2026-12-29"),
                ("2408", "南亞科", "南亞科", "TWSE", 3_098_633_041.0, "2026-12-29"),
                ("8046", "南電", "南電", "TWSE", 646_166_537.0, "2026-12-29"),
            ],
        )
        conn.execute(
            "INSERT INTO etfs (symbol, market, asset_class, name, issuer, currency, adapter_key, adapter_config_json, update_cadence, is_active, created_at) "
            "VALUES ('0050', 'TW', 'EQUITY', '元大台灣50', '元大', 'TWD', 'auto', '{}', 'DAILY', 1, '2026-12-29')"
        )
        eid = conn.execute("SELECT id FROM etfs WHERE symbol='0050'").fetchone()["id"]
        save_snapshot(
            conn,
            eid,
            SnapshotResult(
                as_of_date="2026-12-29",
                source_name="test",
                holdings=[
                    HoldingRecord(constituent_key="TW:1303", holding_type="EQUITY", ticker="1303", name="南亞塑膠工業", weight_pct=1.0, shares=10000.0),
                    HoldingRecord(constituent_key="TW:2408", holding_type="EQUITY", ticker="2408", name="南亞科技", weight_pct=0.5, shares=5000.0),
                    HoldingRecord(constituent_key="TW:8046", holding_type="EQUITY", ticker="8046", name="南亞電路", weight_pct=0.3, shares=3000.0),
                    HoldingRecord(constituent_key="US:688519 CH", holding_type="EQUITY", ticker="688519 CH", name="南亞新材", weight_pct=0.2, shares=2000.0),
                    HoldingRecord(constituent_key="TW:南亞科", holding_type="EQUITY", ticker=None, name="南亞科", weight_pct=0.1, shares=1000.0),
                ],
            ),
        )

        for q in ("1303", "南亞", "1303南亞", "1303 南亞"):
            res = compute_reverse_lookup(conn, q)
            tickers = [m["ticker"] for m in res["matches"]]
            assert tickers == ["1303"], f"Query {q!r} returned unexpected matches: {res['matches']}"

        # Searching 8046 or 南亞電路 should still find 8046
        res_8046 = compute_reverse_lookup(conn, "8046")
        assert [m["ticker"] for m in res_8046["matches"]] == ["8046"]
        res_pcb = compute_reverse_lookup(conn, "南亞電路")
        assert [m["ticker"] for m in res_pcb["matches"]] == ["8046"]




