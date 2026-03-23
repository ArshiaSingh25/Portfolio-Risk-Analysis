"""
scrapers/news_scraper.py

Scrapes financial news headlines from:
  - Moneycontrol
  - Economic Times Markets
  - Livemint

After scraping, runs a simple keyword-based sentiment scorer.
(You can later replace this with FinBERT for more accuracy.)

Run manually:  python3 -m scrapers.news_scraper
"""

import requests
from bs4 import BeautifulSoup
import time
import logging
import uuid
import hashlib
import re
from datetime import date
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from db.setup import get_connection

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
log = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-US,en;q=0.9",
}


# ── SENTIMENT SCORER ──────────────────────────────────────────────────────────
# Simple keyword-based scorer. Replace with FinBERT for production accuracy.
# FinBERT install: pip install transformers torch
# FinBERT usage:   from transformers import pipeline
#                  sentiment = pipeline("text-classification", model="ProsusAI/finbert")

POSITIVE_WORDS = [
    "profit", "surge", "record", "growth", "gain", "wins", "deal", "rally",
    "beat", "strong", "rises", "up", "high", "expand", "upgrade", "bullish",
    "acquisition", "partnership", "award", "dividend", "robust", "positive",
    "outperform", "recovery", "bounce", "milestone", "breakthrough",
]

NEGATIVE_WORDS = [
    "loss", "crash", "drop", "fall", "decline", "lawsuit", "breach", "fraud",
    "warning", "cut", "downgrade", "miss", "weak", "concern", "risk", "probe",
    "investigation", "sanction", "ban", "panic", "crisis", "collapse", "debt",
    "default", "plunge", "sell-off", "bearish", "layoff", "delay", "fine",
]

DOMAIN_KEYWORDS = {
    "tech":         ["technology", "software", "ai", "chip", "cyber", "digital", "startup", "app", "data"],
    "geopolitics":  ["war", "sanction", "russia", "ukraine", "china", "us", "nato", "election", "government", "policy"],
    "macro":        ["rbi", "rate", "inflation", "gdp", "economy", "fed", "interest", "recession", "budget", "fiscal"],
    "company":      [],  # default if matches a company name
}


def score_sentiment(text: str) -> float:
    """
    Returns a sentiment score from -1.0 to +1.0.
    Positive = good news, Negative = bad news, ~0 = neutral.

    TO UPGRADE TO FINBERT:
        pip install transformers torch
        from transformers import pipeline
        finbert = pipeline("text-classification", model="ProsusAI/finbert")
        result = finbert(text)[0]
        score = result["score"] if result["label"] == "positive" else -result["score"]
    """
    text_lower = text.lower()
    pos = sum(1 for w in POSITIVE_WORDS if w in text_lower)
    neg = sum(1 for w in NEGATIVE_WORDS if w in text_lower)
    total = pos + neg
    if total == 0:
        return 0.0
    raw = (pos - neg) / total
    # Scale to -1..+1 and clamp
    return max(-1.0, min(1.0, raw))


def detect_domain(text: str) -> str:
    """Guess which domain (tech/geopolitics/macro/company) a headline belongs to."""
    text_lower = text.lower()
    scores = {}
    for domain, keywords in DOMAIN_KEYWORDS.items():
        scores[domain] = sum(1 for kw in keywords if kw in text_lower)
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else "company"


def link_news_to_stocks(news_id: str, headline: str, conn):
    """
    Check if any tracked stock ticker or company name appears in the headline.
    If so, insert a row into news_stock_link.

    relevance_score logic:
        1.0  — ticker directly in headline  (e.g. "TCS wins deal")
        0.85 — company name in headline     (e.g. "Tata Consultancy wins deal")
        0.35 — sector peer                  (e.g. tech news links loosely to all tech stocks)
    """
    cur = conn.cursor()
    cur.execute("SELECT id, ticker, name, sector FROM stock")
    stocks = cur.fetchall()

    headline_lower = headline.lower()
    linked = []

    # First pass: direct ticker or name matches
    for stock in stocks:
        ticker = stock["ticker"].lower()
        name_words = stock["name"].lower().split()

        if ticker in headline_lower:
            linked.append((news_id, stock["id"], 1.0))
        elif any(w in headline_lower for w in name_words if len(w) > 4):
            linked.append((news_id, stock["id"], 0.85))

    # Second pass: sector-level loose links (only if no direct matches)
    if not linked:
        domain = detect_domain(headline)
        sector_map = {
            "tech":        "Technology",
            "macro":       None,       # macro affects all
            "geopolitics": None,
        }
        target_sector = sector_map.get(domain)

        for stock in stocks:
            if target_sector and stock["sector"] == target_sector:
                linked.append((news_id, stock["id"], 0.35))
            elif domain in ["macro", "geopolitics"]:
                # Geopolitical / macro news: link to safe haven stocks loosely
                cur2 = conn.cursor()
                cur2.execute(
                    "SELECT 1 FROM stock_type WHERE stock_id=? AND portfolio_type='safe_haven'",
                    (stock["id"],)
                )
                if cur2.fetchone():
                    linked.append((news_id, stock["id"], 0.50))

    # Insert links (avoid duplicates)
    for news_id_, stock_id, relevance in linked:
        try:
            cur.execute(
                "INSERT OR IGNORE INTO news_stock_link (news_id, stock_id, relevance_score) VALUES (?,?,?)",
                (news_id_, stock_id, relevance)
            )
        except Exception as e:
            log.warning(f"news_stock_link insert error: {e}")


def save_news_item(headline: str, source_name: str, source_url: str, published_at: str, conn) -> str | None:
    """
    Insert a news item into the DB. Returns the new news_id, or None if duplicate.
    Uses a hash of the headline to avoid inserting the same article twice.
    """
    # Use MD5 of headline as a stable ID — same headline = same ID = no duplicate
    news_id = "n-" + hashlib.md5(headline.encode()).hexdigest()[:12]
    sentiment = score_sentiment(headline)
    domain = detect_domain(headline)

    cur = conn.cursor()
    try:
        cur.execute("""
            INSERT OR IGNORE INTO news_item
                (id, headline, source_url, source_name, domain, sentiment_score, published_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (news_id, headline, source_url, source_name, domain, sentiment, published_at))

        if cur.rowcount > 0:
            return news_id
        return None  # already existed
    except Exception as e:
        log.error(f"News insert error: {e}")
        return None


# ── SOURCE SCRAPERS ────────────────────────────────────────────────────────────

def scrape_moneycontrol() -> list[dict]:
    """
    Scrapes latest headlines from Moneycontrol markets section.
    Returns list of {headline, url, source_name}.
    """
    url = "https://www.moneycontrol.com/news/business/markets/"
    results = []

    try:
        resp = requests.get(url, headers=HEADERS, timeout=10)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        # Moneycontrol wraps news items in <li> tags with class "clearfix"
        # Each has an <a> tag with the headline
        for item in soup.select("ul.list_detail li"):
            a_tag = item.find("a")
            if a_tag and a_tag.get_text(strip=True):
                results.append({
                    "headline":    a_tag.get_text(strip=True),
                    "url":         a_tag.get("href", url),
                    "source_name": "Moneycontrol",
                })

        # Fallback: grab any <h2> or <h3> anchor tags on the page
        if not results:
            for tag in soup.select("h2 a, h3 a"):
                text = tag.get_text(strip=True)
                if len(text) > 20:  # filter out short nav links
                    results.append({
                        "headline":    text,
                        "url":         tag.get("href", url),
                        "source_name": "Moneycontrol",
                    })

        log.info(f"Moneycontrol: {len(results)} headlines")
    except Exception as e:
        log.error(f"Moneycontrol scrape failed: {e}")

    return results


def scrape_et_markets() -> list[dict]:
    """
    Scrapes headlines from Economic Times Markets section.
    """
    url = "https://economictimes.indiatimes.com/markets"
    results = []

    try:
        resp = requests.get(url, headers=HEADERS, timeout=10)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        # ET wraps stories in <div class="eachStory"> or similar article cards
        for item in soup.select(".eachStory h3 a, .story-box h3 a, article h2 a, article h3 a"):
            text = item.get_text(strip=True)
            if len(text) > 20:
                href = item.get("href", "")
                if href and not href.startswith("http"):
                    href = "https://economictimes.indiatimes.com" + href
                results.append({
                    "headline":    text,
                    "url":         href or url,
                    "source_name": "Economic Times",
                })

        log.info(f"Economic Times: {len(results)} headlines")
    except Exception as e:
        log.error(f"ET Markets scrape failed: {e}")

    return results


def scrape_livemint() -> list[dict]:
    """
    Scrapes headlines from Livemint markets section.
    """
    url = "https://www.livemint.com/market"
    results = []

    try:
        resp = requests.get(url, headers=HEADERS, timeout=10)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        for item in soup.select("h2.headline a, h3.headline a, .cardBlock h2 a, .cardBlock h3 a"):
            text = item.get_text(strip=True)
            if len(text) > 20:
                href = item.get("href", "")
                if href and not href.startswith("http"):
                    href = "https://www.livemint.com" + href
                results.append({
                    "headline":    text,
                    "url":         href or url,
                    "source_name": "Livemint",
                })

        log.info(f"Livemint: {len(results)} headlines")
    except Exception as e:
        log.error(f"Livemint scrape failed: {e}")

    return results


def run_news_scrape():
    """
    Main function: scrape all news sources and save to DB.
    Called by the scheduler.
    """
    log.info("Starting news scrape...")

    all_headlines = []
    all_headlines.extend(scrape_moneycontrol())
    time.sleep(2)
    all_headlines.extend(scrape_et_markets())
    time.sleep(2)
    all_headlines.extend(scrape_livemint())

    log.info(f"Total headlines collected: {len(all_headlines)}")

    today = date.today().isoformat()
    conn = get_connection()

    inserted = 0
    for item in all_headlines:
        news_id = save_news_item(
            headline=item["headline"],
            source_name=item["source_name"],
            source_url=item["url"],
            published_at=today,
            conn=conn,
        )
        if news_id:
            link_news_to_stocks(news_id, item["headline"], conn)
            inserted += 1

    conn.commit()
    conn.close()
    log.info(f"News scrape complete. New articles inserted: {inserted}")


if __name__ == "__main__":
    run_news_scrape()
