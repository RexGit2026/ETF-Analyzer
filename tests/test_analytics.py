from __future__ import annotations

import pytest

from backend.adapters.base import EtfMetricRecord, HoldingRecord, SnapshotResult
from backend.database import db_session, init_db
from backend.services.analytics import (
    compute_aum_attribution,
    compute_aum_flow_leaderboard,
    compute_breakdown,
    compute_etf_diff,
    compute_overlap_matrix,
    compute_portfolio_lookthrough,
    compute_resonance,
    compute_reverse_lookup,
)
from backend.services.market_data import upsert_etf_metric
from backend.services.sync_service import save_snapshot


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    db_file = tmp_path / "test.db"
    import backend.config as cfg
    import backend.database as dbmod

    monkeypatch.setattr(cfg, "DB_PATH", db_file)
    monkeypatch.setattr(dbmod, "DB_PATH", db_file)
    init_db(db_file, seed=True)
    return db_file


def _id(conn, symbol: str) -> int:
    return int(conn.execute("SELECT id FROM etfs WHERE symbol=?", (symbol,)).fetchone()["id"])


def test_aum_attribution_zero_residual_and_contrarian(tmp_db):
    """Multi-day AUM decomposition must have zero residual: price + flow == total_change."""
    with db_session(tmp_db) as conn:
        eid = _id(conn, "0050")
        # Day 1: NAV 100, Shares 1,000 -> AUM 100,000
        # Day 2: NAV 95 (-5%), Shares 1,100 (+100 units) -> AUM 104,500
        #   flow_2 = (1100 - 1000) * 95 = +9,500
        #   price_2 = (104500 - 100000) - 9500 = -5,000
        # Day 3: NAV 90, Shares 1,200 (+100 units) -> AUM 108,000
        #   flow_3 = (1200 - 1100) * 90 = +9,000
        #   price_3 = (108000 - 104500) - 9000 = -5,500
        # Totals: total_change = +8,000, cum_flow = +18,500, cum_price = -10,500
        for dt, nav, sh in [("2026-12-01", 100.0, 1000.0), ("2026-12-02", 95.0, 1100.0), ("2026-12-03", 90.0, 1200.0)]:
            upsert_etf_metric(conn, eid, EtfMetricRecord(as_of_date=dt, nav=nav, shares_outstanding=sh, aum_native=nav * sh, currency="TWD", source="test"))

        res = compute_aum_attribution(conn, eid)
        assert res["has_data"] is True
        s = res["summary"]
        assert s["total_change_native"] == pytest.approx(8000.0)
        assert s["flow_contrib_native"] == pytest.approx(18500.0)
        assert s["price_contrib_native"] == pytest.approx(-10500.0)
        assert s["residual"] == pytest.approx(0.0)
        assert s["price_contrib_pct"] + s["flow_contrib_pct"] == pytest.approx(s["total_growth_pct"], abs=1e-4)
        assert "越跌越買" in s["behavior_tag"]

        lb = compute_aum_flow_leaderboard(conn, market="TW", lookback_days=365)
        assert len(lb["inflows"]) == 1
        assert lb["inflows"][0]["symbol"] == "0050"


def test_three_factor_diff_classification(tmp_db):
    """Verify NEW, REMOVED, FLOW_DRIVEN, ACTIVE_INCREASED and PRICE_DRIFT_ONLY classification."""
    with db_session(tmp_db) as conn:
        eid = _id(conn, "0050")
        # ETF units grow +10% (1000 -> 1100)
        upsert_etf_metric(conn, eid, EtfMetricRecord(as_of_date="2026-12-01", nav=100.0, shares_outstanding=1000.0, currency="TWD", source="test"))
        upsert_etf_metric(conn, eid, EtfMetricRecord(as_of_date="2026-12-02", nav=100.0, shares_outstanding=1100.0, currency="TWD", source="test"))

        save_snapshot(conn, eid, SnapshotResult(
            as_of_date="2026-12-01",
            source_name="test",
            holdings=[
                HoldingRecord("TW:2330", "EQUITY", "台積電", 50.0, ticker="2330", shares=1000.0, sector="半導體"),
                HoldingRecord("TW:2317", "EQUITY", "鴻海", 20.0, ticker="2317", shares=1000.0, sector="電子代工"),
                HoldingRecord("TW:2454", "EQUITY", "聯發科", 15.0, ticker="2454", shares=1000.0, sector="半導體"),
                HoldingRecord("TW:2881", "EQUITY", "富邦金", 15.0, ticker="2881", shares=1000.0, sector="金融"),
            ],
        ))
        save_snapshot(conn, eid, SnapshotResult(
            as_of_date="2026-12-02",
            source_name="test",
            holdings=[
                # Exact +10% matching ETF unit growth -> FLOW_DRIVEN
                HoldingRecord("TW:2330", "EQUITY", "台積電", 50.0, ticker="2330", shares=1100.0, sector="半導體"),
                # +30% way above ETF unit growth -> ACTIVE_INCREASED
                HoldingRecord("TW:2317", "EQUITY", "鴻海", 22.0, ticker="2317", shares=1300.0, sector="電子代工"),
                # Same shares, different weight -> PRICE_DRIFT_ONLY
                HoldingRecord("TW:2454", "EQUITY", "聯發科", 16.0, ticker="2454", shares=1000.0, sector="半導體"),
                # New entry -> NEW (2881 removed)
                HoldingRecord("TW:3008", "EQUITY", "大立光", 12.0, ticker="3008", shares=200.0, sector="光電"),
            ],
        ))

        diff = compute_etf_diff(conn, eid, "2026-12-01", "2026-12-02")
        by_key = {i["constituent_key"]: i for i in diff["items"]}
        assert diff["has_three_factor"] is True
        assert by_key["TW:2330"]["status"] == "FLOW_DRIVEN"
        assert by_key["TW:2317"]["status"] == "ACTIVE_INCREASED"
        assert by_key["TW:2454"]["status"] == "PRICE_DRIFT_ONLY"
        assert by_key["TW:3008"]["status"] == "NEW"
        assert by_key["TW:2881"]["status"] == "REMOVED"


def test_overlap_portfolio_reverse_resonance_and_bond_breakdown(tmp_db):
    with db_session(tmp_db) as conn:
        conn.execute("INSERT INTO fx_rates (pair, rate_date, rate, source) VALUES ('USD/TWD', '2026-12-20', 30.0, 'test')")
        id_0050 = _id(conn, "0050")
        id_006208 = _id(conn, "006208")
        id_qqq = _id(conn, "QQQ")
        id_tlt = _id(conn, "TLT")

        save_snapshot(conn, id_0050, SnapshotResult("2026-12-19", "test", [
            HoldingRecord("TW:2330", "EQUITY", "台積電", 50.0, ticker="2330", shares=100.0, sector="Tech"),
            HoldingRecord("TW:2317", "EQUITY", "鴻海", 50.0, ticker="2317", shares=100.0, sector="Tech"),
        ]))
        save_snapshot(conn, id_0050, SnapshotResult("2026-12-20", "test", [
            HoldingRecord("TW:2330", "EQUITY", "台積電", 52.0, ticker="2330", shares=120.0, sector="Tech"),
            HoldingRecord("TW:2317", "EQUITY", "鴻海", 48.0, ticker="2317", shares=100.0, sector="Tech"),
        ]))
        save_snapshot(conn, id_006208, SnapshotResult("2026-12-19", "test", [
            HoldingRecord("TW:2330", "EQUITY", "台積電", 48.0, ticker="2330", shares=50.0, sector="Tech"),
            HoldingRecord("TW:2454", "EQUITY", "聯發科", 52.0, ticker="2454", shares=50.0, sector="Tech"),
        ]))
        save_snapshot(conn, id_006208, SnapshotResult("2026-12-20", "test", [
            HoldingRecord("TW:2330", "EQUITY", "台積電", 50.0, ticker="2330", shares=70.0, sector="Tech"),
            HoldingRecord("TW:2454", "EQUITY", "聯發科", 50.0, ticker="2454", shares=50.0, sector="Tech"),
        ]))
        save_snapshot(conn, id_qqq, SnapshotResult("2026-12-20", "test", [
            HoldingRecord("US:NVDA", "EQUITY", "NVIDIA", 100.0, ticker="NVDA", shares=100.0, currency="USD", sector="Tech"),
        ]))
        save_snapshot(conn, id_tlt, SnapshotResult("2026-12-20", "test", [
            HoldingRecord("BOND:US912810TT51", "BOND", "US TREASURY", 100.0, isin_or_cusip="US912810TT51", par_value=1000.0, currency="USD", coupon_rate=4.25, maturity_date="2053-08-15", credit_rating="AA+"),
        ]))

        # Overlap(0050, 006208) = min(52, 50) = 50%
        ov = compute_overlap_matrix(conn, [id_0050, id_006208])
        assert ov["matrix"][0][1] == pytest.approx(50.0)

        # Portfolio: 300,000 TWD in 0050 + 10,000 USD (=300,000 TWD) in QQQ -> 50%/50%
        pf = compute_portfolio_lookthrough(conn, [
            {"etf_id": id_0050, "input_mode": "AMOUNT", "amount_native": 300000, "currency": "TWD"},
            {"etf_id": id_qqq, "input_mode": "AMOUNT", "amount_native": 10000, "currency": "USD"},
        ], display_currency="TWD")
        assert pf["total_value"] == pytest.approx(600000.0)
        assert pf["total_effective_weight_pct"] == pytest.approx(100.0)
        by_k = {h["constituent_key"]: h["effective_weight_pct"] for h in pf["holdings"]}
        assert by_k["US:NVDA"] == pytest.approx(50.0)
        assert by_k["TW:2330"] == pytest.approx(26.0)

        # Reverse lookup
        rev = compute_reverse_lookup(conn, "2330")
        assert rev["total"] == 2

        # Resonance: both 0050 and 006208 increased TW:2330
        res = compute_resonance(conn, market="TW", lookback_days=30)
        assert res["consensus_buys"][0]["constituent_key"] == "TW:2330"
        assert res["consensus_buys"][0]["etf_count"] == 2

        # Bond breakdown
        brk = compute_breakdown(conn, id_tlt)
        assert brk["weighted_avg_coupon_pct"] == pytest.approx(4.25)
        b20 = next(x for x in brk["maturity_buckets"] if x["bucket"] == "20Y+")
        assert b20["weight_pct"] == pytest.approx(100.0)


def test_overlap_and_lookthrough_canonicalize_legacy_exchange_keys(tmp_db):
    with db_session(tmp_db) as conn:
        id_a = _id(conn, "0050")
        id_b = _id(conn, "006208")
        id_c = _id(conn, "QQQ")

        # Legacy ezmoney style keys: TW:PLTR US, TW:581A JP
        save_snapshot(conn, id_a, SnapshotResult("2026-12-31", "ezmoney_official", [
            HoldingRecord("TW:PLTR US", "EQUITY", "PALANTIR", 40.0, ticker="PLTR US"),
            HoldingRecord("TW:581A JP", "EQUITY", "GO INC", 30.0, ticker="581A JP"),
            HoldingRecord("TW:2330", "EQUITY", "台積電", 30.0, ticker="2330"),
        ]))
        # Canonical yuanta style keys: US:PLTR, TW:581A (with ticker 581A JP)
        save_snapshot(conn, id_b, SnapshotResult("2026-12-30", "yuanta_nuxt_daily", [
            HoldingRecord("US:PLTR", "EQUITY", "PALANTIR", 35.0, ticker="PLTR US"),
            HoldingRecord("TW:581A", "EQUITY", "GO INC", 20.0, ticker="581A JP"),
            HoldingRecord("TW:2330", "EQUITY", "台積電", 45.0, ticker="2330"),
        ]))
        # Legacy wantgoo style dash key: US:PLTR-US
        save_snapshot(conn, id_c, SnapshotResult("2026-12-30", "wantgoo_daily", [
            HoldingRecord("US:PLTR-US", "EQUITY", "PALANTIR", 100.0, ticker="PLTR.US", currency="USD"),
        ]))

        ov = compute_overlap_matrix(conn, [id_a, id_b, id_c])
        # A x B: PLTR min(40,35)=35 + 581A JP min(30,20)=20 + 2330 min(30,45)=30 = 85%
        assert ov["matrix"][0][1] == pytest.approx(85.0)
        assert ov["count_matrix"][0][1] == 3
        # A x C: PLTR min(40,100)=40%
        assert ov["matrix"][0][2] == pytest.approx(40.0)
        # B x C: PLTR min(35,100)=35%
        assert ov["matrix"][1][2] == pytest.approx(35.0)

        pf = compute_portfolio_lookthrough(conn, [
            {"etf_id": id_a, "input_mode": "WEIGHT", "weight_pct": 50.0, "currency": "TWD"},
            {"etf_id": id_b, "input_mode": "WEIGHT", "weight_pct": 50.0, "currency": "TWD"},
        ], display_currency="TWD")
        by_k = {h["constituent_key"]: h["effective_weight_pct"] for h in pf["holdings"]}
        assert by_k["US:PLTR"] == pytest.approx(37.5)
        assert by_k["JP:581A"] == pytest.approx(25.0)
        assert by_k["TW:2330"] == pytest.approx(37.5)


def test_leaderboard_short_trading_day_window_no_full_history_fallback(tmp_db):
    with db_session(tmp_db) as conn:
        id_tw = _id(conn, "0050")
        id_monthly = _id(conn, "TLT")
        # Daily TW ETF across 2026-12-21 ~ 2026-12-31 (cumulative +1000 units, last 1d +50 units)
        daily_rows = [
            ("2026-12-21", 10.0, 1000.0),
            ("2026-12-24", 10.0, 1300.0),
            ("2026-12-28", 10.0, 1600.0),
            ("2026-12-30", 10.0, 1950.0),
            ("2026-12-31", 10.0, 2000.0),
        ]
        for dt, nav, sh in daily_rows:
            upsert_etf_metric(conn, id_tw, EtfMetricRecord(as_of_date=dt, nav=nav, shares_outstanding=sh, aum_native=nav * sh, currency="TWD", source="test"))
        # Monthly-only US ETF (31-day span between latest two observations)
        for dt, nav, sh in [("2026-11-30", 100.0, 1000.0), ("2026-12-31", 100.0, 1500.0)]:
            upsert_etf_metric(conn, id_monthly, EtfMetricRecord(as_of_date=dt, nav=nav, shares_outstanding=sh, aum_native=nav * sh, currency="USD", source="test"))

        lb1 = compute_aum_flow_leaderboard(conn, market="ALL", lookback_days=1)
        assert lb1["date_range"] == {"from_date": "2026-12-30", "to_date": "2026-12-31"}
        syms1 = [x["symbol"] for x in lb1["all_items"]]
        assert "0050" in syms1
        assert "TLT" not in syms1  # span guard excludes monthly-only ETF from 1d board
        row_0050 = next(x for x in lb1["all_items"] if x["symbol"] == "0050")
        assert row_0050["flow_contrib_native"] == pytest.approx(500.0)  # +50 * 10, NOT +10000

        lb3 = compute_aum_flow_leaderboard(conn, market="ALL", lookback_days=3)
        row_0050_3d = next(x for x in lb3["all_items"] if x["symbol"] == "0050")
        # 3 trading steps back from 2026-12-31 (idx 4) -> idx 1 (2026-12-24, 1300 -> 2000 = +700 * 10)
        assert row_0050_3d["from_date"] == "2026-12-24"
        assert row_0050_3d["to_date"] == "2026-12-31"
        assert row_0050_3d["flow_contrib_native"] == pytest.approx(7000.0)

        lb60 = compute_aum_flow_leaderboard(conn, market="ALL", lookback_days=60)
        syms60 = [x["symbol"] for x in lb60["all_items"]]
        assert "0050" in syms60
        assert "TLT" in syms60
