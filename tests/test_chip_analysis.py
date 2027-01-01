from __future__ import annotations

import io
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from backend.main import app
from backend.services.chip_analysis import (
    _parse_moneydj_basic0003_nav,
    _parse_moneydj_djbcd_nav,
    build_aligned_series,
    build_chip_payload,
    build_chip_workbook_bytes,
    build_creation_map,
    compute_frvp,
    compute_moving_averages,
    compute_summary_tables,
)


def _sample_dataset() -> dict:
    dates = [f"2026-12-{d:02d}" for d in range(1, 11)]
    price_map = {}
    nav_map = {}
    insti_map = {}
    margin_map = {}
    sbl_map = {}
    fm_issued = {}
    db_metrics = {}
    for i, dt in enumerate(dates):
        px = 100.0 + i * 2.0
        price_map[dt] = {
            "open": px - 1.0,
            "high": px + 1.5,
            "low": px - 1.5,
            "close": px,
            "spread": 2.0 if i > 0 else 0.0,
            "volume": 10000.0 + i * 500.0,
            "amount_yi": round((10000.0 + i * 500.0) * px / 1e5, 4),
        }
        nav_map[dt] = round(px - 0.5, 4)
        insti_map[dt] = {
            "foreign": {"buy": 3000.0, "sell": 1000.0, "net": 2000.0 if i % 2 == 0 else -500.0},
            "dealer": {"buy": 1500.0, "sell": 900.0, "net": 600.0, "self_net": 200.0, "hedge_net": 400.0},
            "dealer_self": {"buy": 500.0, "sell": 300.0, "net": 200.0},
            "dealer_hedge": {"buy": 1000.0, "sell": 600.0, "net": 400.0},
        }
        margin_map[dt] = {
            "margin": {"buy": 400.0, "sell": 250.0, "repay": 10.0, "net": 150.0, "balance": 5000.0 + i * 150.0},
            "short": {"buy": 20.0, "sell": 30.0, "repay": 0.0, "net": 10.0, "balance": 300.0 + i * 10.0},
        }
        sbl_map[dt] = {
            "balance": 2000.0 + i * 100.0,
            "short_balance": 500.0 + i * 50.0,
            "short_net": 50.0,
        }
        fm_issued[dt] = 1_000_000_000.0 + i * 5_000_000.0
    # Add an official TWSE metric override on the last day
    db_metrics[dates[-1]] = {
        "shares_outstanding": 1_050_000_000.0,
        "unit_change": 3_000_000.0,
        "source": "twse_mis_all_etf",
    }
    creation_map = build_creation_map(fm_issued, db_metrics, unit_divisor=1000.0)
    return {
        "etf_id": 1,
        "target": "0050",
        "name": "元大台灣50",
        "market": "TW",
        "asset_class": "EQUITY",
        "primary_unit": "lots",
        "start_date": dates[0],
        "end_date": dates[-1],
        "price_by_date": price_map,
        "nav_by_date": nav_map,
        "insti_by_date": insti_map,
        "creation_by_date": creation_map,
        "margin_by_date": margin_map,
        "sbl_by_date": sbl_map,
        "sources_meta": {
            "token_tier": "free",
            "missing_official_dates": 0,
            "price": "mock",
            "insti": "mock",
            "creation": "mock",
            "margin": "mock",
            "sbl": "mock",
            "coverage": {},
            "updated_at": "2026-12-29T12:00:00+00:00",
        },
    }


def test_compute_moving_averages():
    vals = [float(i) for i in range(1, 251)]
    mas = compute_moving_averages(vals, (5, 10, 20, 60, 120, 240))
    assert mas[5][3] is None
    assert mas[5][4] == 3.0
    assert mas[240][238] is None
    assert mas[240][239] == 120.5


def test_build_creation_map_split_guard_and_db_override():
    fm = {
        "2026-06-10": 1_000_000_000.0,
        "2026-06-11": 4_000_000_000.0,  # 1:4 split jump -> must be clamped to 0
        "2026-06-12": 4_010_000_000.0,  # +10,000 lots creation
    }
    db = {
        "2026-06-13": {
            "shares_outstanding": 4_008_000_000.0,
            "unit_change": -2_000_000.0,  # -2,000 lots redemption from official TWSE
            "source": "twse_mis_all_etf",
        }
    }
    cm = build_creation_map(fm, db, unit_divisor=1000.0)
    assert cm["2026-06-11"]["net"] == 0.0
    assert cm["2026-06-11"]["buy"] == 0.0
    assert cm["2026-06-11"]["sell"] == 0.0
    assert cm["2026-06-12"]["net"] == 10000.0
    assert cm["2026-06-12"]["buy"] == 10000.0
    assert cm["2026-06-13"]["net"] == -2000.0
    assert cm["2026-06-13"]["sell"] == 2000.0


def test_aligned_series_and_frvp_and_summary():
    ds = _sample_dataset()
    rows = build_aligned_series(ds)
    assert len(rows) == 10
    # Cumulative foreign check: 5 even indices (+2000) and 5 odd indices (-500) => +7500
    assert rows[-1]["foreign_cum"] == 7500.0
    # Dealer sub-views cumulative
    assert rows[-1]["dealer_cum"] == 6000.0
    assert rows[-1]["dealer_self_cum"] == 2000.0
    assert rows[-1]["dealer_hedge_cum"] == 4000.0
    # Creation override on last day (+3000 lots)
    assert rows[-1]["creation_net"] == 3000.0
    # SBL ratio = sbl_short_balance / sbl_balance * 100
    expected_ratio = round(rows[-1]["sbl_short_balance"] / rows[-1]["sbl_balance"] * 100.0, 2)
    assert rows[-1]["sbl_ratio_pct"] == expected_ratio
    # NAV and premium/discount alignment
    assert rows[-1]["nav"] == 117.5
    assert rows[-1]["premium_discount_pct"] == round((118.0 - 117.5) / 117.5 * 100.0, 2)

    frvp = compute_frvp(rows, 0, len(rows) - 1, bins=20)
    assert frvp["val"] <= frvp["poc_price"] <= frvp["vah"]
    assert len(frvp["bins"]) == 20

    summary = compute_summary_tables(rows, custom_start_idx=2, custom_end_idx=8)
    ids1 = [r["id"] for r in summary["table1"]]
    assert "creation" in ids1
    assert "dealer_self" in ids1
    assert "dealer_hedge" in ids1
    assert "sbl_balance" in ids1
    assert "sbl_short" in ids1
    assert any(r["id"] == "creation_avg" for r in summary["table2"])


def test_export_chip_workbook():
    payload = build_chip_payload(_sample_dataset(), frvp_bins=20)
    xlsx_bytes = build_chip_workbook_bytes(payload, unit="lots", frvp_bins=20)
    wb = load_workbook(io.BytesIO(xlsx_bytes))
    assert wb.sheetnames == ["籌碼統計摘要", "每日價量與籌碼明細", "FRVP價位分布"]
    assert wb["每日價量與籌碼明細"].max_row == 11


def test_chip_api_endpoint(monkeypatch):
    from backend.routers import chip as chip_router

    monkeypatch.setattr(chip_router, "fetch_chip_dataset", lambda *args, **kwargs: _sample_dataset())
    client = TestClient(app)
    resp = client.get("/api/chip/data?symbol=0050")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["target"] == "0050"
    assert len(data["rows"]) == 10
    assert "creation_net" in data["rows"][0]
    assert "sbl_ratio_pct" in data["rows"][0]
    assert "nav" in data["rows"][0]
    assert "premium_discount_pct" in data["rows"][0]


def test_moneydj_nav_parsers_and_split_guard():
    # .djbcd format: whitespace-separated comma lists (YYYYMMDD + floats)
    djbcd_txt = "20261221,20261222,20261223 190.15,191.20,192.05"
    parsed_dj = _parse_moneydj_djbcd_nav(djbcd_txt)
    assert parsed_dj == {
        "2026-12-21": 190.15,
        "2026-12-22": 191.20,
        "2026-12-23": 192.05,
    }

    # Basic0003 HTML table format
    html = """
    <html><body>
      <table>
        <tr><th>日期</th><th>淨值</th><th>淨值漲跌</th><th>市價</th></tr>
        <tr><td>2026/12/23</td><td>192.10</td><td>+0.85</td><td>192.30</td></tr>
        <tr><td>2026/12/24</td><td>193.00</td><td>+0.90</td><td>192.80</td></tr>
      </table>
    </body></html>
    """
    parsed_html = _parse_moneydj_basic0003_nav(html)
    assert parsed_html == {"2026-12-23": 192.10, "2026-12-24": 193.00}

    # Side-by-side multi-pair table with ROC dates (115/12/xx -> 2026-12-xx)
    multi_html = """
    <html><body>
      <table>
        <tr><th>日期</th><th>淨值</th><th>日期</th><th>淨值</th></tr>
        <tr><td>115/12/21</td><td>22.10</td><td>115/12/28</td><td>22.40</td></tr>
        <tr><td>115/12/22</td><td>22.25</td><td>115/12/29</td><td>22.55</td></tr>
      </table>
    </body></html>
    """
    parsed_multi = _parse_moneydj_basic0003_nav(multi_html)
    assert parsed_multi == {
        "2026-12-21": 22.10,
        "2026-12-22": 22.25,
        "2026-12-28": 22.40,
        "2026-12-29": 22.55,
    }

    # Split/unit mismatch guard (0.3 <= nav/close <= 3.0)
    ds = _sample_dataset()
    ds["nav_by_date"]["2026-12-01"] = 500.0  # 5x close -> rejected
    rows = build_aligned_series(ds)
    assert rows[0]["nav"] is None
    assert rows[0]["premium_discount_pct"] is None
    assert rows[-1]["nav"] == 117.5


def test_ensure_twt72u_dates_error_not_cached(tmp_path, monkeypatch):
    from datetime import date, timedelta
    from backend.services import chip_analysis

    monkeypatch.setattr(chip_analysis, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(chip_analysis.time, "sleep", lambda *_: None)

    target = (date.today() - timedelta(days=2)).isoformat()
    calls: list[str] = []

    def fake_fetch(iso_date: str):
        calls.append(iso_date)
        return None, "error"

    monkeypatch.setattr(chip_analysis, "_fetch_one_twt72u", fake_fetch)

    chip_analysis.ensure_twt72u_dates([target], max_fetch=5)
    chip_analysis.ensure_twt72u_dates([target], max_fetch=5)
    assert calls == [target, target]
    cache = chip_analysis._read_shared_cache("daily_twt72u")
    assert target not in cache["empty_dates"]
    assert target not in cache["empty_checked_at"]


def test_ensure_twt72u_dates_recent_empty_cooldown_and_retry(tmp_path, monkeypatch):
    from datetime import date, timedelta
    from backend.services import chip_analysis

    monkeypatch.setattr(chip_analysis, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(chip_analysis.time, "sleep", lambda *_: None)

    target = (date.today() - timedelta(days=2)).isoformat()
    calls: list[str] = []
    mode = {"status": "empty"}

    def fake_fetch(iso_date: str):
        calls.append(iso_date)
        if mode["status"] == "empty":
            return None, "empty"
        return {"stocks": {"0050": 1234.5}}, "ok"

    monkeypatch.setattr(chip_analysis, "_fetch_one_twt72u", fake_fetch)

    # First call: recent empty goes to empty_checked_at, not empty_dates
    chip_analysis.ensure_twt72u_dates([target], max_fetch=5, retry_empty=False)
    cache = chip_analysis._read_shared_cache("daily_twt72u")
    assert target not in cache["empty_dates"]
    assert target in cache["empty_checked_at"]
    assert calls == [target]

    # Within 30 min cooldown, retry_empty=False skips it
    chip_analysis.ensure_twt72u_dates([target], max_fetch=5, retry_empty=False)
    assert calls == [target]

    # retry_empty=True retries immediately and clears checked_at once ok
    mode["status"] = "ok"
    dates_map, remaining = chip_analysis.ensure_twt72u_dates([target], max_fetch=5, retry_empty=True)
    assert calls == [target, target]
    assert remaining == 0
    assert dates_map[target]["stocks"]["0050"] == 1234.5
    cache = chip_analysis._read_shared_cache("daily_twt72u")
    assert target not in cache["empty_dates"]
    assert target not in cache["empty_checked_at"]


def test_ensure_twt72u_dates_legacy_recent_empty_auto_retried(tmp_path, monkeypatch):
    import json
    from datetime import date, timedelta
    from backend.services import chip_analysis

    monkeypatch.setattr(chip_analysis, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(chip_analysis.time, "sleep", lambda *_: None)

    target = (date.today() - timedelta(days=3)).isoformat()
    cache_path = tmp_path / "daily_twt72u.json"
    cache_path.write_text(
        json.dumps({"dates": {}, "empty_dates": [target]}),
        encoding="utf-8",
    )

    calls: list[str] = []

    def fake_fetch(iso_date: str):
        calls.append(iso_date)
        return {"stocks": {"0050": 5678.0}}, "ok"

    monkeypatch.setattr(chip_analysis, "_fetch_one_twt72u", fake_fetch)

    dates_map, _ = chip_analysis.ensure_twt72u_dates([target], max_fetch=5, retry_empty=False)
    assert calls == [target]
    assert dates_map[target]["stocks"]["0050"] == 5678.0
    cache = chip_analysis._read_shared_cache("daily_twt72u")
    assert target not in cache["empty_dates"]
    assert target not in cache["empty_checked_at"]


def test_ensure_twt72u_dates_old_empty_cached_and_manual_retry(tmp_path, monkeypatch):
    from datetime import date, timedelta
    from backend.services import chip_analysis

    monkeypatch.setattr(chip_analysis, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(chip_analysis.time, "sleep", lambda *_: None)

    target = (date.today() - timedelta(days=30)).isoformat()
    calls: list[str] = []
    mode = {"status": "empty"}

    def fake_fetch(iso_date: str):
        calls.append(iso_date)
        if mode["status"] == "empty":
            return None, "empty"
        return {"stocks": {"0050": 999.0}}, "ok"

    monkeypatch.setattr(chip_analysis, "_fetch_one_twt72u", fake_fetch)

    chip_analysis.ensure_twt72u_dates([target], max_fetch=5, retry_empty=False)
    cache = chip_analysis._read_shared_cache("daily_twt72u")
    assert target in cache["empty_dates"]
    assert target not in cache["empty_checked_at"]
    assert calls == [target]

    # Old empty is skipped when retry_empty=False
    chip_analysis.ensure_twt72u_dates([target], max_fetch=5, retry_empty=False)
    assert calls == [target]

    # Old empty is retried when retry_empty=True
    mode["status"] = "ok"
    dates_map, _ = chip_analysis.ensure_twt72u_dates([target], max_fetch=5, retry_empty=True)
    assert calls == [target, target]
    assert dates_map[target]["stocks"]["0050"] == 999.0
    cache = chip_analysis._read_shared_cache("daily_twt72u")
    assert target not in cache["empty_dates"]
