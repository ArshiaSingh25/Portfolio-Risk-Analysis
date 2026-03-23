# save as export_csv.py inside stock_scraper/
import csv
import os
import sys
sys.path.insert(0, ".")
from db.setup import get_connection

conn = get_connection()
cur = conn.cursor()

exports = {
    "stock":            "SELECT * FROM stock",
    "stock_type":       "SELECT * FROM stock_type",
    "price_tick":       """
                            SELECT s.ticker, pt.open, pt.high, pt.low, pt.close, pt.volume, pt.recorded_at
                            FROM price_tick pt JOIN stock s ON s.id = pt.stock_id
                            ORDER BY s.ticker, pt.recorded_at
                        """,
    "shock_event":      "SELECT * FROM shock_event",
    "shock_impact":     """
                            SELECT e.name as shock, s.ticker, si.price_drop_pct, si.days_to_stabilize, si.recovery_level
                            FROM shock_impact si
                            JOIN shock_event e ON e.id = si.shock_id
                            JOIN stock s ON s.id = si.stock_id
                        """,
    "news_item":        "SELECT * FROM news_item",
    "social_signal":    """
                            SELECT s.ticker, ss.platform, ss.sentiment_score, ss.post_volume, ss.recorded_at
                            FROM social_signal ss JOIN stock s ON s.id = ss.stock_id
                        """,
}

os.makedirs("data/csv", exist_ok=True)

for name, query in exports.items():
    cur.execute(query)
    rows = cur.fetchall()
    if not rows:
        print(f"  {name}: empty, skipping")
        continue
    path = f"data/csv/{name}.csv"
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([d[0] for d in cur.description])  # headers
        writer.writerows(rows)
    print(f"  {name}: {len(rows)} rows → {path}")

conn.close()
print("Done. CSVs saved in data/csv/")