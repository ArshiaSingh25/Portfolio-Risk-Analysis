"""
processors/shock_detector.py

After each day's price data is scraped, this runs automatically to detect
whether any stock is experiencing a shock event.

A shock is flagged when:
  - Price dropped more than DROP_THRESHOLD % in one day  (default: 5%)
  - AND volume is more than VOLUME_SPIKE_X times the 30-day average (default: 2.5x)

When a shock is detected, it:
  1. Logs a warning so you can review it
  2. Optionally auto-creates a shock_event entry (disabled by default — you review first)
  3. Calculates and stores shock_impact data for affected stocks

Run manually: python3 -m processors.shock_detector
"""

import logging
import uuid
from datetime import date, datetime, timedelta
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from db.setup import get_connection

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
log = logging.getLogger(__name__)

DROP_THRESHOLD    = 0.05   # 5% single-day drop
VOLUME_SPIKE_X    = 2.5    # 2.5x average volume
LOOKBACK_DAYS     = 30     # days to calculate "normal" average volume
AUTO_CREATE_SHOCK = False  # set True to auto-insert shock events (risky — review manually first)


def get_recent_prices(stock_id: str, days: int, conn) -> list[dict]:
    """Fetch the last N days of price data for a stock."""
    cur = conn.cursor()
    cur.execute("""
        SELECT close, volume, recorded_at
        FROM price_tick
        WHERE stock_id = ?
        ORDER BY recorded_at DESC
        LIMIT ?
    """, (stock_id, days))
    return [dict(row) for row in cur.fetchall()]


def compute_resilience_score(price_drop_pct: float, days_to_stabilize: int) -> float:
    """
    Compute resilience score on the fly from impact data.
    NOT stored in DB — computed whenever needed.

    Formula: higher score = recovered faster and dropped less.
    Score ranges from 0.0 (terrible) to 1.0 (barely affected).

    If the stock went UP during a shock (safe haven), return 1.0.
    """
    if price_drop_pct >= 0:  # stock went up — perfect resilience
        return 1.0
    if days_to_stabilize is None or days_to_stabilize == 0:
        return 0.0

    drop_factor   = abs(price_drop_pct) / 100   # e.g. 0.38 for a 38% drop
    time_factor   = days_to_stabilize / 90       # normalise — 90 days = very slow
    raw_score     = 1.0 - (0.6 * drop_factor + 0.4 * time_factor)
    return round(max(0.0, min(1.0, raw_score)), 3)


def detect_shocks_today() -> list[dict]:
    """
    Check today's prices against 30-day averages.
    Returns list of flagged stocks with shock details.
    """
    conn = get_connection()
    cur = conn.cursor()

    today = date.today().isoformat()
    flagged = []

    cur.execute("SELECT id, ticker FROM stock")
    stocks = cur.fetchall()

    for stock in stocks:
        prices = get_recent_prices(stock["id"], LOOKBACK_DAYS + 1, conn)

        if len(prices) < 2:
            continue  # not enough data yet

        today_data    = prices[0]   # most recent
        previous_data = prices[1]   # day before

        if today_data["recorded_at"] != today:
            continue  # today's data not yet scraped

        # ── Check price drop ──
        if not previous_data["close"] or not today_data["close"]:
            continue

        pct_change = (today_data["close"] - previous_data["close"]) / previous_data["close"]

        # ── Check volume spike ──
        avg_volume = None
        if len(prices) > 1:
            volumes = [p["volume"] for p in prices[1:] if p["volume"]]
            if volumes:
                avg_volume = sum(volumes) / len(volumes)

        volume_ratio = None
        if avg_volume and today_data["volume"]:
            volume_ratio = today_data["volume"] / avg_volume

        # ── Flag if both conditions met ──
        if pct_change <= -DROP_THRESHOLD:
            is_shock = volume_ratio and volume_ratio >= VOLUME_SPIKE_X
            flagged.append({
                "stock_id":     stock["id"],
                "ticker":       stock["ticker"],
                "pct_change":   round(pct_change * 100, 2),
                "volume_ratio": round(volume_ratio, 2) if volume_ratio else None,
                "close":        today_data["close"],
                "is_shock":     is_shock,
                "date":         today,
            })

    conn.close()
    return flagged


def calculate_shock_impact(shock_id: str, stock_id: str, shock_start: str, shock_end: str | None):
    """
    Given a confirmed shock event and a stock, calculate:
      - price_drop_pct:    max % drop from pre-shock price during the shock window
      - days_to_stabilize: how many trading days until price stopped falling
      - recovery_level:    "full" | "partial" | "none" | "went_up"

    Also computes resilience_score (returned but NOT saved — computed on demand).
    """
    conn = get_connection()
    cur = conn.cursor()

    end_date = shock_end or date.today().isoformat()

    # Pre-shock price: closing price 3 days before shock started
    pre_shock_date = (
        datetime.fromisoformat(shock_start) - timedelta(days=3)
    ).date().isoformat()

    cur.execute("""
        SELECT close FROM price_tick
        WHERE stock_id = ? AND recorded_at <= ?
        ORDER BY recorded_at DESC LIMIT 1
    """, (stock_id, pre_shock_date))
    pre_row = cur.fetchone()

    if not pre_row:
        conn.close()
        return None

    pre_price = pre_row["close"]

    # Prices during shock window
    cur.execute("""
        SELECT close, recorded_at FROM price_tick
        WHERE stock_id = ? AND recorded_at BETWEEN ? AND ?
        ORDER BY recorded_at ASC
    """, (stock_id, shock_start, end_date))
    shock_prices = [dict(r) for r in cur.fetchall()]

    if not shock_prices:
        conn.close()
        return None

    closes = [p["close"] for p in shock_prices if p["close"]]
    min_close = min(closes)
    max_close = max(closes)

    price_drop_pct = round((min_close - pre_price) / pre_price * 100, 2)

    # Days to stabilize: index of minimum price (how long it kept falling)
    min_idx = closes.index(min_close)
    days_to_stabilize = min_idx + 1

    # Recovery level: compare last price in window to pre-shock
    last_price = closes[-1]
    recovery_ratio = last_price / pre_price

    if price_drop_pct > 0:
        recovery_level = "went_up"
    elif recovery_ratio >= 0.98:
        recovery_level = "full"
    elif recovery_ratio >= 0.85:
        recovery_level = "partial"
    else:
        recovery_level = "none"

    resilience = compute_resilience_score(price_drop_pct, days_to_stabilize)

    impact = {
        "id":                 str(uuid.uuid4()),
        "shock_id":           shock_id,
        "stock_id":           stock_id,
        "price_drop_pct":     price_drop_pct,
        "days_to_stabilize":  days_to_stabilize,
        "recovery_level":     recovery_level,
        "resilience_score":   resilience,   # computed, not stored
    }

    # Save to DB (without resilience_score — that's computed on demand)
    try:
        cur.execute("""
            INSERT OR IGNORE INTO shock_impact
                (id, shock_id, stock_id, price_drop_pct, days_to_stabilize, recovery_level)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            impact["id"], shock_id, stock_id,
            price_drop_pct, days_to_stabilize, recovery_level
        ))
        conn.commit()
    except Exception as e:
        log.error(f"shock_impact insert error: {e}")

    conn.close()
    return impact


def backfill_shock_impacts():
    """
    For all existing shock_events in the DB, calculate impact for all stocks.
    Run this once after seeding historical price data.
    """
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id, name, started_at, ended_at FROM shock_event")
    shocks = [dict(r) for r in cur.fetchall()]
    cur.execute("SELECT id, ticker FROM stock")
    stocks = [dict(r) for r in cur.fetchall()]
    conn.close()

    log.info(f"Backfilling shock impacts for {len(shocks)} shocks x {len(stocks)} stocks...")

    for shock in shocks:
        for stock in stocks:
            impact = calculate_shock_impact(
                shock["id"], stock["id"],
                shock["started_at"], shock.get("ended_at")
            )
            if impact:
                rs = impact.get("resilience_score", "n/a")
                log.info(
                    f"  {shock['name'][:30]} | {stock['ticker']} | "
                    f"drop: {impact['price_drop_pct']}% | "
                    f"days: {impact['days_to_stabilize']} | "
                    f"resilience: {rs}"
                )


def run_shock_detection():
    """
    Main function: run daily after price scrape.
    Flags stocks with abnormal drops and logs them for review.
    """
    log.info("Running shock detection...")
    flagged = detect_shocks_today()

    if not flagged:
        log.info("No shock signals detected today.")
        return

    log.warning(f"=== {len(flagged)} STOCKS FLAGGED ===")
    for f in flagged:
        shock_label = "SHOCK DETECTED" if f["is_shock"] else "Large drop (no volume spike)"
        log.warning(
            f"  {f['ticker']}: {f['pct_change']}% | "
            f"volume {f['volume_ratio']}x avg | {shock_label}"
        )

    if AUTO_CREATE_SHOCK:
        # Auto-insert a shock event — only use this if you trust the detector
        conn = get_connection()
        cur = conn.cursor()
        shock_id = str(uuid.uuid4())
        cur.execute("""
            INSERT OR IGNORE INTO shock_event (id, name, domain, severity_level, started_at)
            VALUES (?, ?, ?, ?, ?)
        """, (shock_id, f"Auto-detected shock {date.today()}", "unknown", "medium", date.today().isoformat()))
        conn.commit()
        conn.close()
        log.info(f"Auto-created shock event: {shock_id}")


if __name__ == "__main__":
    run_shock_detection()
