import yfinance as yf
import time
import logging
import uuid
from datetime import datetime, date, timedelta
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from db.setup import get_connection

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

def to_yf_ticker(nse_ticker):
    return f"{nse_ticker}.NS"

def fetch_ohlcv(nse_ticker, start, end):
    try:
        df = yf.Ticker(to_yf_ticker(nse_ticker)).history(start=start, end=end)
        if df.empty:
            log.warning(f"{nse_ticker}: no data returned")
            return []
        rows = []
        for dt, row in df.iterrows():
            rows.append({
                "ticker": nse_ticker,
                "date":   dt.date().isoformat(),
                "open":   round(float(row["Open"]),  2),
                "high":   round(float(row["High"]),  2),
                "low":    round(float(row["Low"]),   2),
                "close":  round(float(row["Close"]), 2),
                "volume": int(row["Volume"]),
                "buy_rate": None, "sell_rate": None,
            })
        log.info(f"{nse_ticker}: {len(rows)} rows")
        return rows
    except Exception as e:
        log.error(f"{nse_ticker}: {e}")
        return []

def save_price_ticks(rows):
    if not rows:
        return
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id, ticker FROM stock")
    ticker_to_id = {r["ticker"]: r["id"] for r in cur.fetchall()}
    inserted = skipped = 0
    for row in rows:
        stock_id = ticker_to_id.get(row["ticker"])
        if not stock_id:
            skipped += 1
            continue
        cur.execute("""
            INSERT OR IGNORE INTO price_tick
                (id, stock_id, open, high, low, close, volume, buy_rate, sell_rate, recorded_at)
            VALUES (?,?,?,?,?,?,?,?,?,?)
        """, (str(uuid.uuid4()), stock_id, row["open"], row["high"], row["low"],
              row["close"], row["volume"], row["buy_rate"], row["sell_rate"], row["date"]))
        if cur.rowcount > 0: inserted += 1
        else: skipped += 1
    conn.commit()
    conn.close()
    log.info(f"Inserted: {inserted}, skipped: {skipped}")

def run_backfill(start="2020-01-01", end=None):
    if end is None:
        end = date.today().isoformat()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT ticker FROM stock ORDER BY ticker")
    tickers = [r["ticker"] for r in cur.fetchall()]
    conn.close()
    log.info(f"Backfill: {len(tickers)} stocks from {start} to {end}")
    for ticker in tickers:
        rows = fetch_ohlcv(ticker, start, end)
        save_price_ticks(rows)
        time.sleep(1)
    log.info("Backfill complete.")

def run_daily_scrape():
    end   = (date.today() + timedelta(days=1)).isoformat()
    start = (date.today() - timedelta(days=2)).isoformat()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT ticker FROM stock")
    tickers = [r["ticker"] for r in cur.fetchall()]
    conn.close()
    all_rows = []
    for ticker in tickers:
        all_rows.extend(fetch_ohlcv(ticker, start, end))
        time.sleep(0.5)
    save_price_ticks(all_rows)

if __name__ == "__main__":
    run_daily_scrape()