"""
utils/viewer.py

Quick command-line tool to inspect your database after scraping.
See what's been collected, check for issues, view sample data.

Usage:
    python3 -m utils.viewer stocks          -- list all tracked stocks
    python3 -m utils.viewer prices TCS      -- last 10 prices for TCS
    python3 -m utils.viewer news            -- last 20 news items
    python3 -m utils.viewer social TCS      -- social signals for TCS
    python3 -m utils.viewer shocks          -- all shock events
    python3 -m utils.viewer impact TCS      -- shock impacts for TCS
    python3 -m utils.viewer summary         -- row counts for all tables
"""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from db.setup import get_connection
from processors.shock_detector import compute_resilience_score


def print_table(headers: list, rows: list):
    """Pretty-print a table to terminal."""
    col_widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            col_widths[i] = max(col_widths[i], len(str(cell)))

    fmt = "  ".join(f"{{:<{w}}}" for w in col_widths)
    print(fmt.format(*headers))
    print("  ".join("-" * w for w in col_widths))
    for row in rows:
        print(fmt.format(*[str(c) for c in row]))


def cmd_summary():
    conn = get_connection()
    cur = conn.cursor()
    tables = [
        "stock", "stock_type", "portfolio", "portfolio_stock",
        "price_tick", "shock_event", "shock_impact",
        "news_item", "news_stock_link", "social_signal", "cross_domain_lag"
    ]
    print("\n── Database summary ──────────────────")
    for t in tables:
        cur.execute(f"SELECT COUNT(*) FROM {t}")
        count = cur.fetchone()[0]
        print(f"  {t:<25} {count:>6} rows")
    conn.close()


def cmd_stocks():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT s.ticker, s.name, s.sector,
               GROUP_CONCAT(st.portfolio_type || '(' || ROUND(st.type_weight,1) || ')') as types,
               ROUND(s.risk_score, 2) as risk, ROUND(s.safety_factor, 2) as safety
        FROM stock s
        LEFT JOIN stock_type st ON st.stock_id = s.id
        GROUP BY s.id ORDER BY s.ticker
    """)
    rows = [(r["ticker"], r["name"], r["sector"], r["types"] or "—", r["risk"] or "—", r["safety"] or "—")
            for r in cur.fetchall()]
    conn.close()
    print_table(["Ticker", "Name", "Sector", "Types", "Risk", "Safety"], rows)


def cmd_prices(ticker: str):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT pt.recorded_at, pt.open, pt.high, pt.low, pt.close, pt.volume
        FROM price_tick pt
        JOIN stock s ON s.id = pt.stock_id
        WHERE s.ticker = ?
        ORDER BY pt.recorded_at DESC LIMIT 15
    """, (ticker.upper(),))
    rows = [(r["recorded_at"], r["open"], r["high"], r["low"], r["close"], r["volume"])
            for r in cur.fetchall()]
    conn.close()
    if not rows:
        print(f"No price data found for {ticker}.")
        return
    print_table(["Date", "Open", "High", "Low", "Close", "Volume"], rows)


def cmd_news():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT n.published_at, n.source_name, n.domain,
               ROUND(n.sentiment_score, 2) as sent,
               SUBSTR(n.headline, 1, 60) as headline
        FROM news_item n
        ORDER BY n.published_at DESC, n.scraped_at DESC
        LIMIT 20
    """)
    rows = [(r["published_at"], r["source_name"], r["domain"], r["sent"], r["headline"])
            for r in cur.fetchall()]
    conn.close()
    print_table(["Date", "Source", "Domain", "Sentiment", "Headline"], rows)


def cmd_social(ticker: str):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT ss.recorded_at, ss.platform,
               ROUND(ss.sentiment_score, 3) as sentiment,
               ss.post_volume
        FROM social_signal ss
        JOIN stock s ON s.id = ss.stock_id
        WHERE s.ticker = ?
        ORDER BY ss.recorded_at DESC LIMIT 15
    """, (ticker.upper(),))
    rows = [(r["recorded_at"], r["platform"], r["sentiment"], r["post_volume"])
            for r in cur.fetchall()]
    conn.close()
    if not rows:
        print(f"No social data for {ticker}.")
        return
    print_table(["Date", "Platform", "Sentiment", "Posts"], rows)


def cmd_shocks():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT name, domain, severity_level, started_at, COALESCE(ended_at, 'ongoing') as ended
        FROM shock_event ORDER BY started_at DESC
    """)
    rows = [(r["name"], r["domain"], r["severity_level"], r["started_at"], r["ended"])
            for r in cur.fetchall()]
    conn.close()
    print_table(["Name", "Domain", "Severity", "Started", "Ended"], rows)


def cmd_impact(ticker: str):
    """Shows shock impacts for a stock, with resilience score computed live."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT e.name as shock, e.domain,
               si.price_drop_pct, si.days_to_stabilize, si.recovery_level
        FROM shock_impact si
        JOIN shock_event e ON e.id = si.shock_id
        JOIN stock s ON s.id = si.stock_id
        WHERE s.ticker = ?
        ORDER BY e.started_at DESC
    """, (ticker.upper(),))
    raw = cur.fetchall()
    conn.close()

    if not raw:
        print(f"No shock impact data for {ticker}.")
        return

    rows = []
    for r in raw:
        rs = compute_resilience_score(
            r["price_drop_pct"] or 0,
            r["days_to_stabilize"] or 0
        )
        rows.append((
            r["shock"][:30], r["domain"],
            f"{r['price_drop_pct']}%" if r["price_drop_pct"] else "—",
            r["days_to_stabilize"] or "—",
            r["recovery_level"] or "—",
            rs
        ))

    print_table(
        ["Shock", "Domain", "Drop %", "Days", "Recovery", "Resilience"],
        rows
    )
    print("\n* Resilience score computed on the fly — not stored in DB.")


COMMANDS = {
    "summary": (cmd_summary,    []),
    "stocks":  (cmd_stocks,     []),
    "prices":  (cmd_prices,     ["ticker"]),
    "news":    (cmd_news,       []),
    "social":  (cmd_social,     ["ticker"]),
    "shocks":  (cmd_shocks,     []),
    "impact":  (cmd_impact,     ["ticker"]),
}


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args or args[0] not in COMMANDS:
        print("Usage: python3 -m utils.viewer <command> [args]")
        print("Commands:", ", ".join(COMMANDS.keys()))
        sys.exit(1)

    cmd_name = args[0]
    fn, params = COMMANDS[cmd_name]
    extra = args[1:]

    if len(extra) < len(params):
        print(f"'{cmd_name}' needs: {params}")
        sys.exit(1)

    fn(*extra[:len(params)])
