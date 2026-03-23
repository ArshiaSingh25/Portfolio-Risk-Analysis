"""
scrapers/social_scraper.py

Scrapes social sentiment from Reddit's finance communities.
Reddit has a free public JSON API — just add .json to any Reddit URL.

Subreddits targeted:
  - r/IndiaInvestments   (Indian retail investor discussions)
  - r/NSEIndia           (NSE-specific)
  - r/stocks             (global, for broader context)

For Twitter/X: requires a paid API now (~$100/month).
This scraper uses Reddit instead — same signal, free.

Run manually: python3 -m scrapers.social_scraper
"""

import requests
import time
import logging
import uuid
import re
from datetime import date, datetime
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from db.setup import get_connection

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
log = logging.getLogger(__name__)

# Reddit's JSON API — public, no key needed
# Just append .json to any Reddit URL
REDDIT_BASE = "https://www.reddit.com"
SUBREDDITS = [
    "IndiaInvestments",
    "NSEIndia",
    "IndianStockMarket",
    "stocks",
]

# Reddit requires a descriptive User-Agent or it blocks you
HEADERS = {
    "User-Agent": "StockSentimentResearchBot/1.0 (academic project; contact: your@email.com)",
    "Accept": "application/json",
}

POSITIVE_WORDS = [
    "buy", "bullish", "moon", "calls", "profit", "gain", "strong", "up",
    "undervalued", "hold", "growth", "dividend", "long", "rally", "beat",
    "good", "great", "positive", "recommend", "target", "breakout",
]
NEGATIVE_WORDS = [
    "sell", "bearish", "crash", "puts", "loss", "drop", "weak", "down",
    "overvalued", "avoid", "fear", "panic", "short", "dump", "miss",
    "bad", "terrible", "warning", "cut", "problem", "correction",
]


def score_sentiment(text: str) -> float:
    """Simple keyword sentiment. Same logic as news_scraper."""
    text_lower = text.lower()
    pos = sum(1 for w in POSITIVE_WORDS if w in text_lower)
    neg = sum(1 for w in NEGATIVE_WORDS if w in text_lower)
    total = pos + neg
    if total == 0:
        return 0.0
    return max(-1.0, min(1.0, (pos - neg) / total))


def find_mentioned_stocks(text: str, all_stocks: list) -> list[str]:
    """
    Find which stock tickers are mentioned in a Reddit post.
    Returns list of stock_ids.
    """
    text_upper = text.upper()
    found = []
    for stock in all_stocks:
        ticker = stock["ticker"]
        # Look for ticker as a whole word (e.g. "$TCS" or "TCS" but not "LTCS")
        if re.search(r'\b' + re.escape(ticker) + r'\b', text_upper):
            found.append(stock["id"])
        # Also check company name
        name_parts = stock["name"].lower().split()
        if any(part in text.lower() for part in name_parts if len(part) > 4):
            if stock["id"] not in found:
                found.append(stock["id"])
    return found


def scrape_subreddit(subreddit: str, limit: int = 25) -> list[dict]:
    """
    Fetch top posts from a subreddit for today.
    Returns list of {title, selftext, score, num_comments, created_utc}
    """
    url = f"{REDDIT_BASE}/r/{subreddit}/new.json?limit={limit}"
    results = []

    try:
        resp = requests.get(url, headers=HEADERS, timeout=10)
        resp.raise_for_status()
        data = resp.json()

        for post in data.get("data", {}).get("children", []):
            p = post.get("data", {})
            text = (p.get("title", "") + " " + p.get("selftext", "")).strip()
            results.append({
                "text":         text,
                "score":        p.get("score", 0),      # upvotes - downvotes
                "num_comments": p.get("num_comments", 0),
                "created_utc":  p.get("created_utc", 0),
                "subreddit":    subreddit,
            })

        log.info(f"r/{subreddit}: {len(results)} posts fetched")
    except requests.exceptions.HTTPError as e:
        log.warning(f"r/{subreddit} HTTP error: {e}")
    except Exception as e:
        log.error(f"r/{subreddit} failed: {e}")

    return results


def aggregate_signals(posts: list[dict], stock_id: str) -> dict | None:
    """
    For a given stock, aggregate all posts that mention it into:
    - average sentiment score
    - total post volume (weighted by upvotes)
    """
    relevant = []
    for post in posts:
        sentiment = score_sentiment(post["text"])
        # Weight by Reddit score (upvotes) — viral posts count more
        weight = max(1, post["score"])
        relevant.append((sentiment, weight, post))

    if not relevant:
        return None

    total_weight = sum(w for _, w, _ in relevant)
    weighted_sentiment = sum(s * w for s, w, _ in relevant) / total_weight

    return {
        "stock_id":       stock_id,
        "platform":       "reddit",
        "sentiment_score": round(weighted_sentiment, 4),
        "post_volume":    len(relevant),
        "recorded_at":    date.today().isoformat(),
    }


def save_social_signals(signals: list[dict]):
    if not signals:
        return

    conn = get_connection()
    cur = conn.cursor()
    inserted = 0

    for sig in signals:
        try:
            cur.execute("""
                INSERT OR IGNORE INTO social_signal
                    (id, stock_id, platform, sentiment_score, post_volume, recorded_at)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                str(uuid.uuid4()),
                sig["stock_id"],
                sig["platform"],
                sig["sentiment_score"],
                sig["post_volume"],
                sig["recorded_at"],
            ))
            if cur.rowcount > 0:
                inserted += 1
        except Exception as e:
            log.error(f"Social signal insert error: {e}")

    conn.commit()
    conn.close()
    log.info(f"Social signals — inserted: {inserted}")


def run_social_scrape():
    """
    Main function: scrape Reddit posts, match to stocks, save aggregated signals.
    """
    log.info("Starting social sentiment scrape (Reddit)...")

    # Load all tracked stocks
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id, ticker, name, sector FROM stock")
    all_stocks = [dict(row) for row in cur.fetchall()]
    conn.close()

    # Scrape all subreddits
    all_posts = []
    for sub in SUBREDDITS:
        posts = scrape_subreddit(sub, limit=50)
        all_posts.extend(posts)
        time.sleep(2)  # Reddit rate limit: max 60 requests/minute

    log.info(f"Total posts collected: {len(all_posts)}")

    # For each stock, find relevant posts and aggregate
    signals = []
    for stock in all_stocks:
        relevant_posts = [
            p for p in all_posts
            if stock["ticker"].upper() in p["text"].upper()
            or any(part in p["text"].lower() for part in stock["name"].lower().split() if len(part) > 4)
        ]
        if relevant_posts:
            signal = aggregate_signals(relevant_posts, stock["id"])
            if signal:
                signals.append(signal)
                log.info(f"  {stock['ticker']}: {signal['post_volume']} posts, sentiment {signal['sentiment_score']:.2f}")

    save_social_signals(signals)
    log.info(f"Social scrape complete. Signals for {len(signals)} stocks.")


if __name__ == "__main__":
    run_social_scrape()
