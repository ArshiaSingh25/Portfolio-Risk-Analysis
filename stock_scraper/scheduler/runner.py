"""
scheduler/runner.py

The master scheduler. Run this once and it handles everything automatically.
Every day at 4:00 PM (after NSE market close at 3:30 PM), it:
  1. Scrapes today's prices from NSE
  2. Scrapes news headlines from Moneycontrol, ET, Livemint
  3. Scrapes Reddit social sentiment
  4. Runs shock detection on today's prices

How to run:
  python3 -m scheduler.runner

To run in background (Linux/Mac):
  nohup python3 -m scheduler.runner &

To run as a one-off (no scheduling, just runs now):
  python3 -m scheduler.runner --now
"""

import time
import logging
import sys
import os
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(
            os.path.join(os.path.dirname(__file__), "..", "data", "scraper.log"),
            encoding="utf-8"
        )
    ]
)
log = logging.getLogger(__name__)

# Run time: 4:05 PM every weekday (markets close at 3:30 PM)
RUN_HOUR   = 16
RUN_MINUTE = 5


def run_all_scrapers():
    """Execute all scrapers in the correct order."""
    log.info("=" * 60)
    log.info("DAILY SCRAPE STARTED")
    log.info("=" * 60)

    # ── Step 1: Prices (most important — do first) ──────────────────
    log.info("STEP 1/4 — Price data (NSE)")
    try:
        from scrapers.price_scraper import run_daily_scrape
        run_daily_scrape()
    except Exception as e:
        log.error(f"Price scraper failed: {e}")

    time.sleep(5)

    # ── Step 2: News ─────────────────────────────────────────────────
    log.info("STEP 2/4 — News headlines")
    try:
        from scrapers.news_scraper import run_news_scrape
        run_news_scrape()
    except Exception as e:
        log.error(f"News scraper failed: {e}")

    time.sleep(5)

    # ── Step 3: Social sentiment ──────────────────────────────────────
    log.info("STEP 3/4 — Social sentiment (Reddit)")
    try:
        from scrapers.social_scraper import run_social_scrape
        run_social_scrape()
    except Exception as e:
        log.error(f"Social scraper failed: {e}")

    time.sleep(5)

    # ── Step 4: Shock detection ──────────────────────────────────────
    log.info("STEP 4/4 — Shock detection")
    try:
        from processors.shock_detector import run_shock_detection
        run_shock_detection()
    except Exception as e:
        log.error(f"Shock detector failed: {e}")

    log.info("=" * 60)
    log.info("DAILY SCRAPE COMPLETE")
    log.info("=" * 60)


def is_weekday() -> bool:
    return datetime.now().weekday() < 5  # 0=Mon, 4=Fri, 5=Sat, 6=Sun


def should_run_now() -> bool:
    now = datetime.now()
    return (
        now.hour == RUN_HOUR
        and now.minute == RUN_MINUTE
        and is_weekday()
    )


def run_scheduler():
    """
    Loop forever, checking every minute whether it's time to run.
    Skips weekends (markets are closed).
    """
    log.info(f"Scheduler started. Will run daily at {RUN_HOUR:02d}:{RUN_MINUTE:02d} on weekdays.")
    last_run_date = None

    while True:
        now = datetime.now()

        if should_run_now() and last_run_date != now.date():
            last_run_date = now.date()
            run_all_scrapers()

        time.sleep(60)  # check every minute


if __name__ == "__main__":
    if "--now" in sys.argv:
        # Run immediately without waiting for scheduled time
        log.info("Running immediately (--now flag detected)")
        run_all_scrapers()
    else:
        run_scheduler()
