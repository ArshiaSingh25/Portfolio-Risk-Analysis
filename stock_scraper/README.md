# Stock Shock Analytics — Scraper

Complete data collection system for the Information Shock-Driven Portfolio Risk project.

## Project structure

```
stock_scraper/
├── db/
│   └── setup.py              ← creates database + all tables + seeds initial data
├── scrapers/
│   ├── price_scraper.py      ← NSE India daily OHLCV prices
│   ├── news_scraper.py       ← Moneycontrol, ET Markets, Livemint headlines
│   └── social_scraper.py     ← Reddit sentiment (r/IndiaInvestments etc.)
├── processors/
│   └── shock_detector.py     ← auto-flags shock events from price data
├── scheduler/
│   └── runner.py             ← runs everything daily at 4:05 PM automatically
├── utils/
│   └── viewer.py             ← inspect the database from command line
└── data/
    ├── stocks.db             ← SQLite database (created on first run)
    └── scraper.log           ← daily log file
```

## Setup (run once)

```bash
# 1. Install dependencies
pip install requests beautifulsoup4 pandas

# 2. Create database and seed initial stocks + shock events
python3 -m db.setup

# 3. Verify tables were created
python3 -m utils.viewer summary

# 4. Backfill 5 years of historical price data (takes ~20 min)
python3 -c "
from scrapers.price_scraper import run_backfill
run_backfill('01-01-2020', '21-03-2026')
"

# 5. Backfill shock impact data using historical prices
python3 -c "
from processors.shock_detector import backfill_shock_impacts
backfill_shock_impacts()
"
```

## Daily usage

```bash
# Option A: Run scheduler (keeps running, fires at 4:05 PM every weekday)
python3 -m scheduler.runner

# Option B: Run right now manually
python3 -m scheduler.runner --now

# Option C: Run individual scrapers
python3 -m scrapers.price_scraper    ← prices only
python3 -m scrapers.news_scraper     ← news only
python3 -m scrapers.social_scraper   ← Reddit only
```

## Inspect your data

```bash
python3 -m utils.viewer summary          # row counts for all tables
python3 -m utils.viewer stocks           # all tracked stocks
python3 -m utils.viewer prices TCS       # last 15 prices for TCS
python3 -m utils.viewer news             # last 20 news items
python3 -m utils.viewer social TCS       # Reddit sentiment for TCS
python3 -m utils.viewer shocks           # all shock events
python3 -m utils.viewer impact TCS       # shock impacts + resilience score for TCS
```

## What each scraper collects → which table

| Scraper            | Source              | Table populated        |
|--------------------|---------------------|------------------------|
| price_scraper.py   | NSE India JSON API  | price_tick             |
| news_scraper.py    | Moneycontrol, ET, Livemint | news_item + news_stock_link |
| social_scraper.py  | Reddit (.json API)  | social_signal          |
| shock_detector.py  | Computed from prices | shock_impact          |

## Add more stocks

Edit the `seed_stocks()` function in `db/setup.py` and add rows to:
- the `stocks` list (ticker, name, sector)
- the `stock_types` list (which portfolio categories it fits)

Then re-run: `python3 -m db.setup`

## Upgrade sentiment to FinBERT (more accurate)

```bash
pip install transformers torch
```

In `news_scraper.py`, replace `score_sentiment()` with:
```python
from transformers import pipeline
_finbert = pipeline("text-classification", model="ProsusAI/finbert")

def score_sentiment(text: str) -> float:
    result = _finbert(text[:512])[0]   # FinBERT has 512 token limit
    score = result["score"]
    if result["label"] == "negative":
        return -score
    elif result["label"] == "positive":
        return score
    return 0.0
```

## Notes on NSE scraping

NSE requires you to first visit their homepage to get a session cookie.
The `NSEPriceScraper` class handles this automatically. If you get blocked:
- Add longer delays between requests (increase `time.sleep()` values)
- Rotate User-Agent strings
- Consider scraping at off-peak hours (early morning)

NSE blocks aggressive scrapers. The 1.5 second delay between stocks
is the minimum — do not reduce it.

## Resilience score formula

Not stored in DB — computed on demand from shock_impact data:

```
resilience = 1.0 - (0.6 × |drop%|/100 + 0.4 × days/90)
```

- 1.0 = perfect (stock went up during shock, i.e. safe haven)
- 0.7+ = good resilience (small drop, recovered quickly)
- 0.4–0.7 = moderate
- Below 0.4 = poor resilience

Use `compute_resilience_score(price_drop_pct, days_to_stabilize)` from
`processors/shock_detector.py` anywhere you need it.
