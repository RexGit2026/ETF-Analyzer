from __future__ import annotations

import io
import openpyxl
import pytest
from fastapi.testclient import TestClient

from backend.adapters.base import EtfMetricRecord, HoldingRecord, SnapshotResult
from backend.database import db_session, init_db
from backend.services.market_data import upsert_etf_metric
from backend.services.sync_service import save_snapshot


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "api_test.db"
    import backend.config as cfg
    import backend.database as dbmod

    monkeypatch.setattr(cfg, "DB_PATH", db_file)
    monkeypatch.setattr(dbmod, "DB_PATH", db_file)
    init_db(db_file, seed=True)

    from backend.main import app

    with TestClient(app) as c:
        yield c


def test_api_crud_import_and_exports(client):
    r = client.get("/api/health")
    assert r.status_code == 200

    etfs = client.get("/api/etfs").json()
    assert len(etfs) == 21

    # Add custom ETF
    created = client.post("/api/etfs", json={
        "symbol": "00940",
        "market": "TW",
        "asset_class": "EQUITY",
        "name": "元大台灣價值高息",
    })
    assert created.status_code == 201
    eid = created.json()["id"]

    # Import CSV snapshot
    csv_data = "代號,名稱,權重%,股數\n2330,台積電,10.0,1000\n2317,鴻海,5.0,2000\n".encode("utf-8-sig")
    imp = client.post(
        f"/api/etfs/{eid}/import",
        files={"file": ("00940.csv", csv_data, "text/csv")},
        data={"as_of_date": "2026-12-20"},
    )
    assert imp.status_code == 200
    assert imp.json()["rows_saved"] == 2

    # Export CSV (UTF-8 BOM)
    r_csv = client.get(f"/api/export/etf/{eid}?format=csv")
    assert r_csv.status_code == 200
    assert r_csv.content.startswith(b"\xef\xbb\xbf")

    # Export XLSX (4 sheets)
    r_xlsx = client.get(f"/api/export/etf/{eid}?format=xlsx")
    assert r_xlsx.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(r_xlsx.content))
    assert set(wb.sheetnames) == {"持股變化明細", "最新完整持股", "規模與資金流拆解", "產業或年期分布"}

    # Portfolio save & lookthrough
    r_pf = client.put("/api/portfolio", json={
        "portfolio_name": "default",
        "items": [{"etf_id": eid, "input_mode": "AMOUNT", "amount_native": 100000, "currency": "TWD"}],
    })
    assert r_pf.status_code == 200
    r_lt = client.post("/api/portfolio/lookthrough", json={
        "items": [{"etf_id": eid, "input_mode": "AMOUNT", "amount_native": 100000, "currency": "TWD"}],
        "display_currency": "TWD",
    })
    assert r_lt.status_code == 200
    assert len(r_lt.json()["holdings"]) == 2

    # Delete custom ETF
    r_del = client.delete(f"/api/etfs/{eid}")
    assert r_del.status_code == 200
