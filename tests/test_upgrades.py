from __future__ import annotations

import json
from pathlib import Path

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

