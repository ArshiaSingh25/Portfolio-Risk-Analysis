"""
db/setup.py
Creates the SQLite database and all tables from the schema.
Run this ONCE at the start: python3 -m db.setup
"""

import sqlite3
import os

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "stocks.db")


def get_connection():
    """Returns a database connection. Use this everywhere else in the project."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row  # lets you access columns by name e.g. row["ticker"]
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def create_tables():
    conn = get_connection()
    cur = conn.cursor()

    cur.executescript("""

    -- ── STOCK ──────────────────────────────────────────────────────────────
    -- Master list of every company you are tracking.
    CREATE TABLE IF NOT EXISTS stock (
        id              TEXT PRIMARY KEY,          -- e.g. "s-001"
        ticker          TEXT NOT NULL UNIQUE,      -- e.g. "TCS"
        name            TEXT NOT NULL,             -- e.g. "Tata Consultancy Services"
        sector          TEXT NOT NULL,             -- e.g. "Technology"
        risk_score      REAL,                      -- 0.0–1.0, computed by ML later
        safety_factor   REAL,                      -- 0.0–1.0, computed by ML later
        created_at      TEXT DEFAULT (datetime('now'))
    );

    -- ── STOCK_TYPE ─────────────────────────────────────────────────────────
    -- Many-to-many: one stock can belong to multiple portfolio types.
    -- e.g. TCS is both "tech" (weight 0.95) and "balanced" (weight 0.60)
    CREATE TABLE IF NOT EXISTS stock_type (
        stock_id        TEXT NOT NULL REFERENCES stock(id),
        portfolio_type  TEXT NOT NULL,             -- "tech" | "safe_haven" | "energy" | "balanced"
        type_weight     REAL NOT NULL DEFAULT 1.0, -- how strongly it fits this type (0.0–1.0)
        PRIMARY KEY (stock_id, portfolio_type)
    );

    -- ── PORTFOLIO ──────────────────────────────────────────────────────────
    -- A named collection of stocks a user has created.
    CREATE TABLE IF NOT EXISTS portfolio (
        id              TEXT PRIMARY KEY,
        name            TEXT NOT NULL,
        description     TEXT,
        created_at      TEXT DEFAULT (datetime('now'))
    );

    -- ── PORTFOLIO_STOCK ────────────────────────────────────────────────────
    -- Which stocks are in which portfolio, and what % weight.
    CREATE TABLE IF NOT EXISTS portfolio_stock (
        portfolio_id        TEXT NOT NULL REFERENCES portfolio(id),
        stock_id            TEXT NOT NULL REFERENCES stock(id),
        weight_in_portfolio REAL NOT NULL,         -- e.g. 0.30 means 30% of portfolio
        added_at            TEXT DEFAULT (datetime('now')),
        PRIMARY KEY (portfolio_id, stock_id)
    );

    -- ── PRICE_TICK ─────────────────────────────────────────────────────────
    -- Daily OHLCV price data scraped from NSE/BSE.
    -- One row per stock per day.
    CREATE TABLE IF NOT EXISTS price_tick (
        id              TEXT PRIMARY KEY,
        stock_id        TEXT NOT NULL REFERENCES stock(id),
        open            REAL,                      -- opening price
        high            REAL,                      -- day's highest price
        low             REAL,                      -- day's lowest price
        close           REAL NOT NULL,             -- closing price (most important)
        volume          INTEGER,                   -- number of shares traded
        buy_rate        REAL,                      -- bid price at close
        sell_rate       REAL,                      -- ask price at close
        recorded_at     TEXT NOT NULL,             -- "2024-02-21"
        UNIQUE (stock_id, recorded_at)             -- no duplicates per stock per day
    );

    -- ── SHOCK_EVENT ────────────────────────────────────────────────────────
    -- Major market shock events. Added manually or auto-detected.
    CREATE TABLE IF NOT EXISTS shock_event (
        id              TEXT PRIMARY KEY,
        name            TEXT NOT NULL,             -- e.g. "Russia-Ukraine war"
        domain          TEXT NOT NULL,             -- "geopolitics" | "tech" | "macro"
        severity_level  TEXT NOT NULL,             -- "low" | "medium" | "high" | "critical"
        started_at      TEXT NOT NULL,             -- "2022-02-24"
        ended_at        TEXT                       -- NULL means still ongoing
    );

    -- ── SHOCK_IMPACT ───────────────────────────────────────────────────────
    -- For each shock, how did each stock actually behave?
    -- resilience_score is NOT stored — it's computed on the fly.
    CREATE TABLE IF NOT EXISTS shock_impact (
        id                  TEXT PRIMARY KEY,
        shock_id            TEXT NOT NULL REFERENCES shock_event(id),
        stock_id            TEXT NOT NULL REFERENCES stock(id),
        price_drop_pct      REAL,                  -- negative = drop, positive = safe haven rise
        days_to_stabilize   INTEGER,               -- how many days before price stopped falling
        recovery_level      TEXT,                  -- "full" | "partial" | "none" | "went_up"
        UNIQUE (shock_id, stock_id)
    );

    -- ── NEWS_ITEM ──────────────────────────────────────────────────────────
    -- Each scraped news headline with its sentiment score.
    CREATE TABLE IF NOT EXISTS news_item (
        id              TEXT PRIMARY KEY,
        headline        TEXT NOT NULL,
        source_url      TEXT,                      -- where it was scraped from
        source_name     TEXT,                      -- e.g. "Moneycontrol"
        domain          TEXT,                      -- "tech" | "geopolitics" | "macro" | "company"
        sentiment_score REAL,                      -- -1.0 (very negative) to +1.0 (very positive)
        published_at    TEXT NOT NULL,
        scraped_at      TEXT DEFAULT (datetime('now'))
    );

    -- ── NEWS_STOCK_LINK ────────────────────────────────────────────────────
    -- Which news articles are relevant to which stocks?
    -- One article can link to many stocks.
    CREATE TABLE IF NOT EXISTS news_stock_link (
        news_id         TEXT NOT NULL REFERENCES news_item(id),
        stock_id        TEXT NOT NULL REFERENCES stock(id),
        relevance_score REAL NOT NULL DEFAULT 1.0, -- 0.0–1.0
        PRIMARY KEY (news_id, stock_id)
    );

    -- ── SOCIAL_SIGNAL ─────────────────────────────────────────────────────
    -- Aggregated social media sentiment per stock per day.
    CREATE TABLE IF NOT EXISTS social_signal (
        id              TEXT PRIMARY KEY,
        stock_id        TEXT NOT NULL REFERENCES stock(id),
        platform        TEXT NOT NULL,             -- "twitter" | "reddit"
        sentiment_score REAL,                      -- daily average sentiment
        post_volume     INTEGER,                   -- number of posts that day
        recorded_at     TEXT NOT NULL,
        UNIQUE (stock_id, platform, recorded_at)
    );

    -- ── CROSS_DOMAIN_LAG ──────────────────────────────────────────────────
    -- How many days does it take for a shock in one domain to hit another?
    -- Computed analytically from shock_impact data — not scraped.
    CREATE TABLE IF NOT EXISTS cross_domain_lag (
        id              TEXT PRIMARY KEY,
        shock_id        TEXT NOT NULL REFERENCES shock_event(id),
        source_domain   TEXT NOT NULL,             -- where shock originated
        target_domain   TEXT NOT NULL,             -- where it spread to
        avg_lag_days    REAL                       -- negative = target moved BEFORE source
    );

    """)

    conn.commit()
    conn.close()
    print(f"Database created at: {os.path.abspath(DB_PATH)}")
    print("All tables created successfully.")


def seed_stocks():
    """Insert the initial list of stocks to track."""
    conn = get_connection()
    cur = conn.cursor()

    stocks = [
        ("s-001", "TCS",       "Tata Consultancy Services", "Technology"),
        ("s-002", "RELIANCE",  "Reliance Industries",        "Energy"),
        ("s-003", "HDFCBANK",  "HDFC Bank",                  "Banking"),
        ("s-004", "GOLDBEES",  "Nippon India Gold ETF",       "Commodities"),
        ("s-005", "INFY",      "Infosys Ltd",                 "Technology"),
        ("s-006", "WIPRO",     "Wipro Ltd",                   "Technology"),
        ("s-007", "SBIN",      "State Bank of India",         "Banking"),
        ("s-008", "ONGC",      "Oil & Natural Gas Corp",      "Energy"),
        ("s-009", "SUNPHARMA", "Sun Pharmaceutical",          "Pharma"),
        ("s-010", "NIFTYBEES", "Nippon India Nifty ETF",      "Index"),
    ]

    stock_types = [
        ("s-001", "tech",       0.95), ("s-001", "balanced", 0.60),
        ("s-002", "energy",     0.85), ("s-002", "balanced", 0.55),
        ("s-003", "safe_haven", 0.70), ("s-003", "balanced", 0.65),
        ("s-004", "safe_haven", 0.97),
        ("s-005", "tech",       0.93), ("s-005", "balanced", 0.58),
        ("s-006", "tech",       0.88),
        ("s-007", "safe_haven", 0.60), ("s-007", "balanced", 0.50),
        ("s-008", "energy",     0.90),
        ("s-009", "balanced",   0.65),
        ("s-010", "balanced",   0.80), ("s-010", "safe_haven", 0.55),
    ]

    shock_events = [
        ("e-001", "Covid-19 market crash",       "macro",        "critical", "2020-03-09", "2020-05-15"),
        ("e-002", "Russia-Ukraine war",           "geopolitics",  "high",     "2022-02-24", "2022-04-10"),
        ("e-003", "SVB Bank collapse",            "macro",        "high",     "2023-03-10", "2023-03-24"),
        ("e-004", "US chip export ban on China",  "tech",         "high",     "2022-10-07", "2022-10-20"),
        ("e-005", "India election volatility",    "geopolitics",  "medium",   "2024-06-04", "2024-06-07"),
    ]

    cur.executemany(
        "INSERT OR IGNORE INTO stock (id, ticker, name, sector) VALUES (?,?,?,?)",
        stocks
    )
    cur.executemany(
        "INSERT OR IGNORE INTO stock_type (stock_id, portfolio_type, type_weight) VALUES (?,?,?)",
        stock_types
    )
    cur.executemany(
        "INSERT OR IGNORE INTO shock_event (id, name, domain, severity_level, started_at, ended_at) VALUES (?,?,?,?,?,?)",
        shock_events
    )

    conn.commit()
    conn.close()
    print(f"Seeded {len(stocks)} stocks, {len(stock_types)} stock types, {len(shock_events)} shock events.")


if __name__ == "__main__":
    create_tables()
    seed_stocks()
