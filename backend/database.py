import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from backend.config import DATA_DIR, DB_PATH, DEFAULT_ETFS, DEFAULT_SETTINGS


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS etfs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL UNIQUE,
    market TEXT NOT NULL CHECK(market IN ('TW', 'US')),
    asset_class TEXT NOT NULL DEFAULT 'EQUITY' CHECK(asset_class IN ('EQUITY', 'BOND', 'MULTI')),
    name TEXT NOT NULL,
    issuer TEXT NOT NULL DEFAULT '',
    currency TEXT NOT NULL DEFAULT 'TWD',
    adapter_key TEXT NOT NULL DEFAULT 'auto',
    adapter_config_json TEXT NOT NULL DEFAULT '{}',
    update_cadence TEXT NOT NULL DEFAULT 'DAILY' CHECK(update_cadence IN ('DAILY', 'MONTHLY')),
    is_active INTEGER NOT NULL DEFAULT 1,
    track_holdings INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    etf_id INTEGER NOT NULL,
    as_of_date TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    source_name TEXT NOT NULL DEFAULT '',
    total_holdings INTEGER NOT NULL DEFAULT 0,
    total_weight_pct REAL NOT NULL DEFAULT 0.0,
    aum_native REAL,
    nav_native REAL,
    status TEXT NOT NULL DEFAULT 'OK' CHECK(status IN ('OK', 'PARTIAL', 'ERROR')),
    error_message TEXT,
    FOREIGN KEY (etf_id) REFERENCES etfs(id) ON DELETE CASCADE,
    UNIQUE(etf_id, as_of_date)
);

CREATE TABLE IF NOT EXISTS holdings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_id INTEGER NOT NULL,
    etf_id INTEGER NOT NULL,
    as_of_date TEXT NOT NULL,
    constituent_key TEXT NOT NULL,
    holding_type TEXT NOT NULL DEFAULT 'EQUITY' CHECK(holding_type IN ('EQUITY', 'BOND', 'CASH', 'DERIVATIVE', 'OTHER')),
    ticker TEXT,
    isin_or_cusip TEXT,
    name TEXT NOT NULL,
    shares REAL,
    par_value REAL,
    weight_pct REAL NOT NULL DEFAULT 0.0,
    market_value REAL,
    currency TEXT,
    sector TEXT,
    country TEXT,
    coupon_rate REAL,
    maturity_date TEXT,
    credit_rating TEXT,
    FOREIGN KEY (snapshot_id) REFERENCES snapshots(id) ON DELETE CASCADE,
    FOREIGN KEY (etf_id) REFERENCES etfs(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS etf_daily_metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    etf_id INTEGER NOT NULL,
    as_of_date TEXT NOT NULL,
    nav REAL,
    market_price REAL,
    shares_outstanding REAL,
    unit_change REAL,
    aum_native REAL,
    premium_discount_pct REAL,
    currency TEXT,
    source TEXT NOT NULL DEFAULT '',
    fetched_at TEXT NOT NULL,
    FOREIGN KEY (etf_id) REFERENCES etfs(id) ON DELETE CASCADE,
    UNIQUE(etf_id, as_of_date)
);

CREATE TABLE IF NOT EXISTS market_prices (
    constituent_key TEXT NOT NULL,
    price_date TEXT NOT NULL,
    close_price REAL NOT NULL,
    currency TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (constituent_key, price_date)
);

CREATE TABLE IF NOT EXISTS fx_rates (
    pair TEXT NOT NULL,
    rate_date TEXT NOT NULL,
    rate REAL NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (pair, rate_date)
);

CREATE TABLE IF NOT EXISTS portfolio_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    portfolio_name TEXT NOT NULL DEFAULT 'default',
    etf_id INTEGER NOT NULL,
    input_mode TEXT NOT NULL DEFAULT 'AMOUNT' CHECK(input_mode IN ('WEIGHT', 'AMOUNT')),
    weight_pct REAL NOT NULL DEFAULT 0.0,
    amount_native REAL NOT NULL DEFAULT 0.0,
    currency TEXT NOT NULL DEFAULT 'TWD',
    FOREIGN KEY (etf_id) REFERENCES etfs(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS alert_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    etf_id INTEGER,
    trigger_new_entry INTEGER NOT NULL DEFAULT 1,
    trigger_removed INTEGER NOT NULL DEFAULT 1,
    weight_delta_threshold_pct REAL NOT NULL DEFAULT 0.5,
    shares_delta_threshold_pct REAL NOT NULL DEFAULT 10.0,
    is_enabled INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY (etf_id) REFERENCES etfs(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS alert_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule_id INTEGER,
    etf_id INTEGER NOT NULL,
    from_date TEXT NOT NULL,
    to_date TEXT NOT NULL,
    constituent_key TEXT NOT NULL,
    constituent_name TEXT NOT NULL,
    event_type TEXT NOT NULL CHECK(event_type IN ('NEW', 'REMOVED', 'WEIGHT_SPIKE', 'SHARES_SPIKE')),
    weight_delta REAL,
    shares_delta_pct REAL,
    message TEXT NOT NULL,
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY (rule_id) REFERENCES alert_rules(id) ON DELETE SET NULL,
    FOREIGN KEY (etf_id) REFERENCES etfs(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS sync_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    trigger_type TEXT NOT NULL DEFAULT 'MANUAL',
    etf_symbol TEXT,
    source_used TEXT,
    status TEXT NOT NULL,
    rows_saved INTEGER NOT NULL DEFAULT 0,
    message TEXT
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tw_stock_directory (
    ticker TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    norm_name TEXT NOT NULL,
    market TEXT NOT NULL DEFAULT 'TWSE',
    issued_shares REAL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_snapshots_etf_date ON snapshots(etf_id, as_of_date DESC);
CREATE INDEX IF NOT EXISTS idx_holdings_snapshot ON holdings(snapshot_id);
CREATE INDEX IF NOT EXISTS idx_holdings_etf_date ON holdings(etf_id, as_of_date);
CREATE INDEX IF NOT EXISTS idx_holdings_constituent_date ON holdings(constituent_key, as_of_date);
CREATE INDEX IF NOT EXISTS idx_metrics_etf_date ON etf_daily_metrics(etf_id, as_of_date DESC);
CREATE INDEX IF NOT EXISTS idx_alert_events_read_created ON alert_events(is_read, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_alert_events_dedup ON alert_events(rule_id, etf_id, from_date, to_date, constituent_key, event_type);
CREATE INDEX IF NOT EXISTS idx_tw_stock_norm_name ON tw_stock_directory(norm_name);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def get_connection(db_path: Path | str | None = None) -> sqlite3.Connection:
    target = Path(db_path) if db_path else DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), check_same_thread=False, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


@contextmanager
def db_session(db_path: Path | str | None = None) -> Iterator[sqlite3.Connection]:
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | str | None = None, seed: bool = True) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with db_session(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        # Idempotent migration for existing databases
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(etfs)").fetchall()}
        if "track_holdings" not in cols:
            conn.execute("ALTER TABLE etfs ADD COLUMN track_holdings INTEGER NOT NULL DEFAULT 1")
        # Enable full holdings tracking for all Taiwan ETFs
        conn.execute("UPDATE etfs SET track_holdings = 1 WHERE market = 'TW' AND track_holdings = 0")
        dir_cols = {row["name"] for row in conn.execute("PRAGMA table_info(tw_stock_directory)").fetchall()}
        if "issued_shares" not in dir_cols:
            conn.execute("ALTER TABLE tw_stock_directory ADD COLUMN issued_shares REAL")
        # Clean up known corrupted secondary-source metrics (e.g. WantGoo parent AUM on *K/*C share classes)
        try:
            from backend.services.market_data import cleanup_corrupted_metrics
            cleanup_corrupted_metrics(conn)
        except Exception:
            pass
        if seed:
            _seed_defaults(conn)


def _seed_defaults(conn: sqlite3.Connection) -> None:
    ts = now_iso()
    for etf in DEFAULT_ETFS:
        conn.execute(
            """
            INSERT OR IGNORE INTO etfs
                (symbol, market, asset_class, name, issuer, currency, adapter_key, adapter_config_json, update_cadence, is_active, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                etf["symbol"],
                etf["market"],
                etf["asset_class"],
                etf["name"],
                etf["issuer"],
                etf["currency"],
                etf["adapter_key"],
                json.dumps(etf.get("adapter_config", {}), ensure_ascii=False),
                etf.get("update_cadence", "DAILY"),
                ts,
            ),
        )

    # Auto-upgrade preset EzMoney ETFs if user previously added them with generic tw_moneydj adapter
    conn.execute(
        """
        UPDATE etfs
        SET adapter_key = 'tw_ezmoney', adapter_config_json = '{"fund_code": "49YTW"}', issuer = '統一投信'
        WHERE symbol = '00981A' AND adapter_key = 'tw_moneydj' AND adapter_config_json = '{}'
        """
    )

    existing_rules = conn.execute("SELECT COUNT(*) AS cnt FROM alert_rules").fetchone()["cnt"]
    if existing_rules == 0:
        conn.execute(
            """
            INSERT INTO alert_rules
                (name, etf_id, trigger_new_entry, trigger_removed, weight_delta_threshold_pct, shares_delta_threshold_pct, is_enabled)
            VALUES (?, NULL, 1, 1, 0.5, 10.0, 1)
            """,
            ("預設全域異動警示（新納入/剔除/權重≥0.5%/股數≥10%）",),
        )

    for key, val in DEFAULT_SETTINGS.items():
        conn.execute(
            "INSERT OR IGNORE INTO app_settings (key, value) VALUES (?, ?)",
            (key, val),
        )


def get_settings_map(conn: sqlite3.Connection) -> dict[str, str]:
    rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
    result = dict(DEFAULT_SETTINGS)
    for row in rows:
        result[row["key"]] = row["value"]
    return result
