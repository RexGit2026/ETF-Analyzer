from __future__ import annotations

import logging
import sqlite3
from datetime import datetime
from typing import Any

import httpx

from backend.adapters.base import EtfMetricRecord, default_headers, parse_date_str, parse_number
from backend.database import get_settings_map

logger = logging.getLogger(__name__)

TWSE_PRICES_URL = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"
TPEX_PRICES_URL = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes"
TWSE_ISSUED_SHARES_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap03_L"
TPEX_ISSUED_SHARES_URL = "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O"
FX_FALLBACK_URL = "https://open.er-api.com/v6/latest/USD"


def normalize_tw_stock_name(name: str) -> str:
    """Normalize Taiwan stock display name for matching across MoneyDJ, TWSE and TPEx."""
    import re as _re

    s = (name or "").strip().replace("\u3000", "").replace(" ", "").replace("臺", "台")
    s = _re.sub(r"[*＊]+$", "", s)
    return s.upper()


def sync_tw_prices(conn: sqlite3.Connection) -> int:
    """Bulk-fetch closing prices and company name directory for all TWSE & TPEx listed stocks."""
    saved = 0
    ts = datetime.now().isoformat(timespec="seconds")
    dir_batch: list[tuple[str, str, str, str, str]] = []
    with httpx.Client(timeout=25.0, follow_redirects=True, headers=default_headers()) as client:
        # TWSE listed
        try:
            resp = client.get(TWSE_PRICES_URL)
            if resp.status_code == 200:
                rows = resp.json()
                batch = []
                for item in rows:
                    code = str(item.get("Code") or "").strip().upper()
                    name = str(item.get("Name") or "").strip()
                    price = parse_number(item.get("ClosingPrice"))
                    date_str = parse_date_str(item.get("Date")) or datetime.now().strftime("%Y-%m-%d")
                    if code and name:
                        dir_batch.append((code, name, normalize_tw_stock_name(name), "TWSE", ts))
                    if code and price is not None and price > 0:
                        batch.append((f"TW:{code}", date_str, price, "TWD", "twse_openapi"))
                if batch:
                    conn.executemany(
                        """
                        INSERT INTO market_prices (constituent_key, price_date, close_price, currency, source)
                        VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT(constituent_key, price_date) DO UPDATE SET
                            close_price=excluded.close_price, source=excluded.source
                        """,
                        batch,
                    )
                    saved += len(batch)
        except Exception as exc:
            logger.warning("TWSE OpenAPI prices fetch failed: %s", exc)

        # TPEx OTC
        try:
            resp = client.get(TPEX_PRICES_URL)
            if resp.status_code == 200:
                rows = resp.json()
                batch = []
                for item in rows:
                    code = str(item.get("SecuritiesCompanyCode") or "").strip().upper()
                    name = str(item.get("CompanyName") or "").strip()
                    price = parse_number(item.get("Close"))
                    date_str = parse_date_str(item.get("Date")) or datetime.now().strftime("%Y-%m-%d")
                    if code and name:
                        dir_batch.append((code, name, normalize_tw_stock_name(name), "TPEX", ts))
                    if code and price is not None and price > 0:
                        batch.append((f"TW:{code}", date_str, price, "TWD", "tpex_openapi"))
                if batch:
                    conn.executemany(
                        """
                        INSERT INTO market_prices (constituent_key, price_date, close_price, currency, source)
                        VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT(constituent_key, price_date) DO UPDATE SET
                            close_price=excluded.close_price, source=excluded.source
                        """,
                        batch,
                    )
                    saved += len(batch)
        except Exception as exc:
            logger.warning("TPEx OpenAPI prices fetch failed: %s", exc)

    if dir_batch:
        conn.executemany(
            """
            INSERT INTO tw_stock_directory (ticker, name, norm_name, market, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(ticker) DO UPDATE SET
                name=excluded.name, norm_name=excluded.norm_name, market=excluded.market, updated_at=excluded.updated_at
            """,
            dir_batch,
        )
    try:
        sync_tw_issued_shares(conn)
    except Exception as exc:
        logger.warning("TW issued shares sync skipped: %s", exc)
    return saved


def sync_tw_issued_shares(conn: sqlite3.Connection) -> int:
    """Sync total issued ordinary shares for TWSE & TPEx stocks into tw_stock_directory.issued_shares."""
    ts = datetime.now().isoformat(timespec="seconds")
    batch: list[tuple[str, str, str, str, float, str]] = []
    with httpx.Client(timeout=25.0, follow_redirects=True, headers=default_headers()) as client:
        # TWSE listed
        try:
            resp = client.get(TWSE_ISSUED_SHARES_URL)
            if resp.status_code == 200:
                for item in resp.json():
                    code = str(item.get("公司代號") or "").strip().upper()
                    name = str(item.get("公司簡稱") or item.get("公司名稱") or "").strip()
                    shares = parse_number(item.get("已發行普通股數或TDR原股發行股數") or item.get("已發行普通股數"))
                    if code and shares and shares > 0:
                        batch.append((code, name or code, normalize_tw_stock_name(name or code), "TWSE", float(shares), ts))
        except Exception as exc:
            logger.warning("TWSE issued shares fetch failed: %s", exc)

        # TPEx OTC
        try:
            resp = client.get(TPEX_ISSUED_SHARES_URL)
            if resp.status_code == 200:
                for item in resp.json():
                    code = str(item.get("SecuritiesCompanyCode") or "").strip().upper()
                    name = str(item.get("CompanyAbbreviation") or item.get("CompanyName") or "").strip()
                    shares = parse_number(item.get("IssueShares"))
                    if code and shares and shares > 0:
                        batch.append((code, name or code, normalize_tw_stock_name(name or code), "TPEX", float(shares), ts))
        except Exception as exc:
            logger.warning("TPEx issued shares fetch failed: %s", exc)

    if batch:
        conn.executemany(
            """
            INSERT INTO tw_stock_directory (ticker, name, norm_name, market, issued_shares, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(ticker) DO UPDATE SET
                issued_shares=COALESCE(excluded.issued_shares, tw_stock_directory.issued_shares),
                updated_at=excluded.updated_at
            """,
            batch,
        )
    return len(batch)


def get_stock_issued_shares_map(conn: sqlite3.Connection) -> dict[str, float]:
    """Return {TICKER_UPPER: issued_shares} for stocks with positive issued shares."""
    try:
        rows = conn.execute(
            "SELECT ticker, issued_shares FROM tw_stock_directory WHERE issued_shares IS NOT NULL AND issued_shares > 0"
        ).fetchall()
        return {str(r["ticker"]).strip().upper(): float(r["issued_shares"]) for r in rows}
    except Exception:
        return {}


def load_tw_name_to_ticker_map(conn: sqlite3.Connection) -> dict[str, str]:
    """Build normalized Chinese stock name -> TW ticker code map from TWSE/TPEx directory and known holdings."""
    import re as _re

    mapping: dict[str, str] = {}
    # 1) Supplement from already-resolved holdings (covers ETFs/stocks not in daily equity quotes)
    hrows = conn.execute(
        """
        SELECT DISTINCT name, ticker
        FROM holdings
        WHERE holding_type = 'EQUITY' AND ticker IS NOT NULL AND ticker != '' AND constituent_key LIKE 'TW:%'
        """
    ).fetchall()
    for r in hrows:
        tk = str(r["ticker"]).strip().upper()
        if _re.match(r"^\d{4,6}[A-Z]?$", tk):
            nm = normalize_tw_stock_name(str(r["name"]))
            if nm:
                mapping[nm] = tk

    # 2) Authoritative TWSE / TPEx official directory overrides any heuristic entries
    drows = conn.execute("SELECT ticker, name, norm_name FROM tw_stock_directory").fetchall()
    for r in drows:
        tk = str(r["ticker"]).strip().upper()
        nn = str(r["norm_name"] or normalize_tw_stock_name(str(r["name"]))).strip()
        if nn:
            mapping[nn] = tk
        # Also register raw name without trailing -KY if unambiguous
        if nn.endswith("-KY") and nn[:-3] not in mapping:
            mapping[nn[:-3]] = tk
    return mapping


def repair_tw_holding_tickers(conn: sqlite3.Connection) -> int:
    """Backfill missing ticker & normalize constituent_key ('TW:聯茂' -> 'TW:6213') for existing TW equity holdings."""
    name_map = load_tw_name_to_ticker_map(conn)
    if not name_map:
        return 0
    rows = conn.execute(
        """
        SELECT id, snapshot_id, name, constituent_key
        FROM holdings
        WHERE holding_type = 'EQUITY'
          AND (ticker IS NULL OR ticker = '')
          AND constituent_key LIKE 'TW:%'
        """
    ).fetchall()
    updated = 0
    updates: list[tuple[str, str, int]] = []
    for r in rows:
        nn = normalize_tw_stock_name(str(r["name"]))
        code = name_map.get(nn)
        if not code:
            continue
        new_key = f"TW:{code}"
        if r["constituent_key"] != new_key:
            updates.append((code, new_key, int(r["id"])))
    if updates:
        conn.executemany(
            "UPDATE holdings SET ticker = ?, constituent_key = ? WHERE id = ?",
            updates,
        )
        updated = len(updates)
    return updated


def _ensure_ascii_ca_bundle() -> None:
    """Copy certifi CA bundle to an ASCII temp path so curl_cffi works when workspace path contains CJK chars."""
    import os
    import shutil
    import tempfile

    try:
        import certifi

        src = certifi.where()
        if src.isascii():
            return
        dst = os.path.join(tempfile.gettempdir(), "etf_analyzer_cacert.pem")
        if not os.path.exists(dst) or os.path.getsize(dst) != os.path.getsize(src):
            shutil.copyfile(src, dst)
        os.environ["CURL_CA_BUNDLE"] = dst
        os.environ["SSL_CERT_FILE"] = dst
    except Exception as exc:
        logger.debug("ASCII CA bundle workaround skipped: %s", exc)


def sync_fx_rate(conn: sqlite3.Connection) -> float | None:
    """Fetch USD/TWD exchange rate via yfinance with open.er-api.com fallback."""
    today = datetime.now().strftime("%Y-%m-%d")
    rate: float | None = None
    source = ""
    try:
        _ensure_ascii_ca_bundle()
        import yfinance as yf

        hist = yf.Ticker("TWD=X").history(period="5d")
        if not hist.empty:
            rate = float(hist["Close"].dropna().iloc[-1])
            dt = hist.index[-1]
            today = dt.strftime("%Y-%m-%d")
            source = "yfinance"
    except Exception as exc:
        logger.debug("yfinance FX fetch failed: %s", exc)

    if rate is None or rate <= 0:
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.get(FX_FALLBACK_URL)
                resp.raise_for_status()
                rates = resp.json().get("rates", {})
                val = parse_number(rates.get("TWD"))
                if val and val > 0:
                    rate = val
                    source = "open_er_api"
        except Exception as exc:
            logger.warning("FX fallback fetch failed: %s", exc)

    if rate and rate > 0:
        conn.execute(
            """
            INSERT INTO fx_rates (pair, rate_date, rate, source)
            VALUES ('USD/TWD', ?, ?, ?)
            ON CONFLICT(pair, rate_date) DO UPDATE SET rate=excluded.rate, source=excluded.source
            """,
            (today, round(rate, 4), source),
        )
        return round(rate, 4)
    return None


def get_effective_fx_rate(conn: sqlite3.Connection) -> tuple[float, str, str]:
    """Return (usd_twd_rate, rate_date, source), honoring manual override if configured."""
    settings = get_settings_map(conn)
    override = parse_number(settings.get("fx_override"))
    if override and override > 0:
        return override, datetime.now().strftime("%Y-%m-%d"), "manual_override"

    row = conn.execute(
        "SELECT rate, rate_date, source FROM fx_rates WHERE pair='USD/TWD' ORDER BY rate_date DESC LIMIT 1"
    ).fetchone()
    if row:
        return float(row["rate"]), str(row["rate_date"]), str(row["source"])
    # Sensible default fallback when offline / before first sync
    return 32.0, datetime.now().strftime("%Y-%m-%d"), "default_fallback"


def sync_us_prices_and_metrics(
    conn: sqlite3.Connection,
    us_etfs: list[dict[str, Any]],
    constituent_tickers: list[str] | None = None,
) -> tuple[int, int]:
    """Fetch US ETF market price/AUM/shares via yfinance and close prices for top US holdings."""
    prices_saved = 0
    metrics_saved = 0
    today = datetime.now().strftime("%Y-%m-%d")

    try:
        _ensure_ascii_ca_bundle()
        import yfinance as yf
    except Exception as exc:
        logger.warning("yfinance not available: %s", exc)
        return 0, 0

    for etf in us_etfs:
        sym = str(etf["symbol"]).upper()
        etf_id = int(etf["id"])
        try:
            tk = yf.Ticker(sym)
            hist = tk.history(period="5d")
            mkt_price = None
            metric_date = today
            if not hist.empty:
                mkt_price = float(hist["Close"].dropna().iloc[-1])
                metric_date = hist.index[-1].strftime("%Y-%m-%d")
                conn.execute(
                    """
                    INSERT INTO market_prices (constituent_key, price_date, close_price, currency, source)
                    VALUES (?, ?, ?, 'USD', 'yfinance')
                    ON CONFLICT(constituent_key, price_date) DO UPDATE SET close_price=excluded.close_price
                    """,
                    (f"US:{sym}", metric_date, round(mkt_price, 4)),
                )
                prices_saved += 1

            aum = None
            shares_out = None
            nav = mkt_price
            try:
                fi = tk.fast_info
                shares_out = parse_number(getattr(fi, "shares", None))
                if mkt_price is None:
                    mkt_price = parse_number(getattr(fi, "last_price", None))
                    nav = mkt_price
            except Exception:
                pass
            if aum is None and shares_out and nav:
                aum = round(shares_out * nav, 2)
            prem_disc = None
            if mkt_price and nav and nav > 0:
                prem_disc = round((mkt_price - nav) / nav * 100.0, 4)

            if aum or shares_out or nav or mkt_price:
                existing = conn.execute(
                    "SELECT nav, shares_outstanding, aum_native, market_price, source FROM etf_daily_metrics WHERE etf_id=? AND as_of_date=?",
                    (etf_id, metric_date),
                ).fetchone()
                if existing:
                    # Preserve official issuer AUM/shares/NAV if already present, only fill missing fields
                    final_nav = existing["nav"] if existing["nav"] else nav
                    final_shares = existing["shares_outstanding"] if existing["shares_outstanding"] else shares_out
                    final_aum = existing["aum_native"] if existing["aum_native"] else aum
                    final_mkt = mkt_price if mkt_price else existing["market_price"]
                    final_prem = round((final_mkt - final_nav) / final_nav * 100.0, 4) if (final_mkt and final_nav and final_nav > 0) else prem_disc
                    conn.execute(
                        """
                        UPDATE etf_daily_metrics
                        SET nav=?, market_price=?, shares_outstanding=?, aum_native=?, premium_discount_pct=?
                        WHERE etf_id=? AND as_of_date=?
                        """,
                        (final_nav, final_mkt, final_shares, final_aum, final_prem, etf_id, metric_date),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO etf_daily_metrics
                            (etf_id, as_of_date, nav, market_price, shares_outstanding, unit_change, aum_native, premium_discount_pct, currency, source, fetched_at)
                        VALUES (?, ?, ?, ?, ?, NULL, ?, ?, 'USD', 'yfinance', ?)
                        """,
                        (etf_id, metric_date, nav, mkt_price, shares_out, aum, prem_disc, datetime.now().isoformat(timespec="seconds")),
                    )
                metrics_saved += 1
        except Exception as exc:
            logger.debug("yfinance metric fetch skipped for %s: %s", sym, exc)

    # Batch fetch prices for top tracked US constituent tickers (cap at 40 for fast sync)
    if constituent_tickers:
        uniq = sorted({t.strip().upper().replace(".", "-") for t in constituent_tickers if t and len(t) <= 6})[:40]
        if uniq:
            try:
                df = yf.download(uniq, period="5d", progress=False, threads=True, auto_adjust=False, timeout=15)
                if not df.empty and "Close" in df.columns:
                    closes = df["Close"]
                    batch = []
                    if len(uniq) == 1:
                        series = closes.dropna()
                        if not series.empty:
                            dt_str = series.index[-1].strftime("%Y-%m-%d")
                            batch.append((f"US:{uniq[0]}", dt_str, float(series.iloc[-1]), "USD", "yfinance"))
                    else:
                        dt_str = closes.index[-1].strftime("%Y-%m-%d")
                        last_row = closes.iloc[-1]
                        for col in closes.columns:
                            val = last_row[col]
                            if val == val and val is not None:  # not NaN
                                batch.append((f"US:{str(col).upper()}", dt_str, round(float(val), 4), "USD", "yfinance"))
                    if batch:
                        conn.executemany(
                            """
                            INSERT INTO market_prices (constituent_key, price_date, close_price, currency, source)
                            VALUES (?, ?, ?, ?, ?)
                            ON CONFLICT(constituent_key, price_date) DO UPDATE SET close_price=excluded.close_price
                            """,
                            batch,
                        )
                        prices_saved += len(batch)
            except Exception as exc:
                logger.debug("yfinance batch holdings download failed: %s", exc)

    return prices_saved, metrics_saved


METRIC_SOURCE_PRIORITY: dict[str, int] = {
    "twse_mis_all_etf": 100,
    "ezmoney_official": 90,
    "yuanta_nuxt_daily": 85,
    "ishares_csv": 85,
    "ssga_xlsx": 85,
    "vanguard_json": 85,
    "ark_csv": 85,
    "wantgoo_daily": 40,
    "sec_nport": 30,
    "yfinance": 20,
}


def upsert_etf_metric(conn: sqlite3.Connection, etf_id: int, metric: EtfMetricRecord) -> None:
    nav = metric.nav
    shares = metric.shares_outstanding
    aum = metric.aum_native
    if aum is None and nav and shares and nav > 0 and shares > 0:
        aum = round(nav * shares, 2)
    elif nav is None and aum and shares and shares > 0:
        nav = round(aum / shares, 4)

    prem_disc = metric.premium_discount_pct
    if prem_disc is None and metric.market_price and nav and nav > 0:
        prem_disc = round((metric.market_price - nav) / nav * 100.0, 4)

    new_prio = METRIC_SOURCE_PRIORITY.get(metric.source, 50)

    # 1) Never allow a lower-authority source (e.g. wantgoo_daily) to overwrite official metrics (e.g. twse_mis_all_etf)
    existing = conn.execute(
        "SELECT source, aum_native FROM etf_daily_metrics WHERE etf_id = ? AND as_of_date = ?",
        (etf_id, metric.as_of_date),
    ).fetchone()
    if existing:
        old_prio = METRIC_SOURCE_PRIORITY.get(str(existing["source"] or ""), 50)
        if old_prio > new_prio:
            return

    # 2) Guard against >5x single-day AUM spikes from non-official sources (e.g. parent-fund AUM on *K/*C share classes)
    if new_prio < 90 and aum and aum > 0:
        prev_row = conn.execute(
            """
            SELECT aum_native, source FROM etf_daily_metrics
            WHERE etf_id = ? AND as_of_date != ? AND aum_native IS NOT NULL AND aum_native > 0
            ORDER BY ABS(julianday(as_of_date) - julianday(?)) ASC
            LIMIT 1
            """,
            (etf_id, metric.as_of_date, metric.as_of_date),
        ).fetchone()
        if prev_row and prev_row["aum_native"]:
            ratio = float(aum) / float(prev_row["aum_native"])
            if ratio > 5.0 or ratio < 0.2:
                logger.warning(
                    "Skipping outlier metric for etf_id=%s date=%s source=%s aum=%.2f (prev=%.2f, ratio=%.2fx)",
                    etf_id, metric.as_of_date, metric.source, aum, prev_row["aum_native"], ratio,
                )
                return

    conn.execute(
        """
        INSERT INTO etf_daily_metrics
            (etf_id, as_of_date, nav, market_price, shares_outstanding, unit_change, aum_native, premium_discount_pct, currency, source, fetched_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(etf_id, as_of_date) DO UPDATE SET
            nav = COALESCE(excluded.nav, etf_daily_metrics.nav),
            market_price = COALESCE(excluded.market_price, etf_daily_metrics.market_price),
            shares_outstanding = COALESCE(excluded.shares_outstanding, etf_daily_metrics.shares_outstanding),
            unit_change = COALESCE(excluded.unit_change, etf_daily_metrics.unit_change),
            aum_native = COALESCE(excluded.aum_native, etf_daily_metrics.aum_native),
            premium_discount_pct = COALESCE(excluded.premium_discount_pct, etf_daily_metrics.premium_discount_pct),
            source = excluded.source,
            fetched_at = excluded.fetched_at
        """,
        (
            etf_id,
            metric.as_of_date,
            nav,
            metric.market_price,
            shares,
            metric.unit_change,
            aum,
            prem_disc,
            metric.currency,
            metric.source,
            datetime.now().isoformat(timespec="seconds"),
        ),
    )


def cleanup_corrupted_metrics(conn: sqlite3.Connection) -> int:
    """Remove known corrupted secondary-source metrics (e.g. WantGoo parent AUM on *K/*C share classes and >5x outliers)."""
    import statistics

    removed = 0
    # 1) Remove all wantgoo_daily metrics on foreign-currency secondary share classes (*K / *C)
    cur = conn.execute(
        """
        DELETE FROM etf_daily_metrics
        WHERE source = 'wantgoo_daily'
          AND etf_id IN (SELECT id FROM etfs WHERE symbol LIKE '%K' OR symbol LIKE '%C')
        """
    )
    removed += cur.rowcount or 0

    # 2) Remove non-official metric rows whose AUM diverges >5x from the ETF's median AUM across other dates
    rows = conn.execute(
        "SELECT id, etf_id, aum_native, source FROM etf_daily_metrics WHERE aum_native IS NOT NULL AND aum_native > 0"
    ).fetchall()
    by_etf: dict[int, list[sqlite3.Row]] = {}
    for r in rows:
        by_etf.setdefault(int(r["etf_id"]), []).append(r)

    bad_ids: list[int] = []
    for eid, erows in by_etf.items():
        if len(erows) < 2:
            continue
        official_aums = [float(r["aum_native"]) for r in erows if METRIC_SOURCE_PRIORITY.get(str(r["source"] or ""), 50) >= 85]
        ref_vals = official_aums if official_aums else [float(r["aum_native"]) for r in erows]
        med = statistics.median(ref_vals)
        if med <= 0:
            continue
        for r in erows:
            prio = METRIC_SOURCE_PRIORITY.get(str(r["source"] or ""), 50)
            if prio < 90:
                ratio = float(r["aum_native"]) / med
                if ratio > 5.0 or ratio < 0.2:
                    bad_ids.append(int(r["id"]))

    if bad_ids:
        conn.executemany("DELETE FROM etf_daily_metrics WHERE id = ?", [(i,) for i in bad_ids])
        removed += len(bad_ids)
    return removed


def get_latest_price_map(conn: sqlite3.Connection, as_of_date: str | None = None) -> dict[str, tuple[float, str]]:
    """Return map of constituent_key -> (close_price, currency) using most recent price <= as_of_date."""
    if as_of_date:
        rows = conn.execute(
            """
            SELECT mp.constituent_key, mp.close_price, mp.currency
            FROM market_prices mp
            INNER JOIN (
                SELECT constituent_key, MAX(price_date) AS max_dt
                FROM market_prices
                WHERE price_date <= ?
                GROUP BY constituent_key
            ) latest ON mp.constituent_key = latest.constituent_key AND mp.price_date = latest.max_dt
            """,
            (as_of_date,),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT mp.constituent_key, mp.close_price, mp.currency
            FROM market_prices mp
            INNER JOIN (
                SELECT constituent_key, MAX(price_date) AS max_dt
                FROM market_prices
                GROUP BY constituent_key
            ) latest ON mp.constituent_key = latest.constituent_key AND mp.price_date = latest.max_dt
            """
        ).fetchall()
    return {str(r["constituent_key"]): (float(r["close_price"]), str(r["currency"])) for r in rows}
