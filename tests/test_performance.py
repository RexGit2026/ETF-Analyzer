from __future__ import annotations

from datetime import date, timedelta

from fastapi.testclient import TestClient

from backend.main import app
from backend.services.performance import (
    BENCHMARKS,
    build_relative_performance,
    compute_period_returns,
)


def _make_daily_series(start: date, end: date, start_px: float = 100.0, daily_step: float = 0.1):
    dates: list[str] = []
    closes: list[float] = []
    cur = start
    px = start_px
    while cur <= end:
        if cur.weekday() < 5:
            dates.append(cur.isoformat())
            closes.append(round(px, 4))
            px += daily_step
        cur += timedelta(days=1)
    return dates, closes


def test_compute_period_returns_and_inception_guard():
    # 6 years of history ending 2026-12-29
    dates, closes = _make_daily_series(date(2020, 12, 1), date(2026, 12, 29), start_px=100.0, daily_step=0.05)
    rets = compute_period_returns(dates, closes)
    assert rets["latest_date"] == dates[-1]
    for k in ("r_1m", "r_3m", "r_6m", "r_ytd", "r_1y", "r_2y", "r_3y", "r_5y"):
        assert rets[k] is not None and rets[k] > 0
    assert rets["r_5y"] > rets["r_3y"] > rets["r_2y"] > rets["r_1y"] > rets["r_6m"] > rets["r_3m"] > rets["r_1m"]

    # Newly listed ETF (only ~4 months of history)
    short_dates, short_closes = _make_daily_series(date(2026, 8, 25), date(2026, 12, 29), start_px=10.0, daily_step=0.02)
    s_rets = compute_period_returns(short_dates, short_closes)
    assert s_rets["r_1m"] is not None
    assert s_rets["r_3m"] is not None
    assert s_rets["r_6m"] is None
    assert s_rets["r_ytd"] is None
    assert s_rets["r_1y"] is None
    assert s_rets["r_2y"] is None
    assert s_rets["r_3y"] is None
    assert s_rets["r_5y"] is None


def test_build_relative_performance_cross_calendar_and_metrics():
    # Simulate TW and US having non-overlapping holiday dates
    meta = [
        {
            "code": "TAIEX",
            "name": "台指 (TAIEX)",
            "kind": "benchmark",
            "dates": ["2026-10-01", "2026-10-02", "2026-10-05", "2026-10-07"],
            "closes": [20000.0, 20200.0, 19800.0, 20400.0],
        },
        {
            "code": "SP500",
            "name": "S&P500",
            "kind": "benchmark",
            "dates": ["2026-10-01", "2026-10-05", "2026-10-06", "2026-10-07"],
            "closes": [5000.0, 5100.0, 5050.0, 5200.0],
        },
    ]
    res = build_relative_performance(meta, "2026-10-01", "2026-10-07")
    assert res["dates"] == ["2026-10-01", "2026-10-02", "2026-10-05", "2026-10-06", "2026-10-07"]
    tw = res["series"][0]
    us = res["series"][1]
    assert tw["values"][0] == 0.0
    assert us["values"][0] == 0.0
    # Forward-fill across holiday: SP500 on 2026-10-02 carries 2026-10-01 (0.0%)
    assert us["values"][1] == 0.0
    # TAIEX on 2026-10-06 carries 2026-10-05 (-1.0%)
    assert tw["values"][3] == -1.0
    assert tw["total_return_pct"] == 2.0
    assert us["total_return_pct"] == 4.0
    assert tw["max_drawdown_pct"] < 0
    assert tw["volatility_pct"] is not None and tw["volatility_pct"] > 0


def test_performance_api_endpoints(monkeypatch):
    from backend.services import performance as perf_svc

    dates, closes = _make_daily_series(date(2025, 1, 1), date(2026, 12, 29), start_px=100.0, daily_step=0.05)

    def fake_fetch(targets, tw_mkt_map, force=False):
        return {
            key.strip().upper(): {
                "symbol": key.strip().upper(),
                "yf_ticker": key,
                "updated_at": "2026-12-29T12:00:00+00:00",
                "dates": dates,
                "closes": closes,
            }
            for key, _ in targets
        }

    monkeypatch.setattr(perf_svc, "fetch_or_load_series_map", fake_fetch)

    client = TestClient(app)
    r_tbl = client.get("/api/performance/table?scope=default&symbols=0050,QQQ")
    assert r_tbl.status_code == 200
    tbl = r_tbl.json()
    assert len(tbl["benchmarks"]) == len(BENCHMARKS)
    row_0050 = next(r for r in tbl["rows"] if r["symbol"] == "0050")
    assert row_0050["has_data"] is True
    assert row_0050["r_1y"] is not None

    r_cmp = client.post(
        "/api/performance/compare",
        json={"benchmarks": ["TAIEX", "SOX", "NASDAQ", "SP500", "DJI"], "symbols": ["0050"], "period": "6M"},
    )
    assert r_cmp.status_code == 200
    cmp_data = r_cmp.json()
    assert len(cmp_data["series"]) == 6
    assert all(s["values"][0] == 0.0 for s in cmp_data["series"])
