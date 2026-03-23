# seed_portfolios.py
from db.setup import get_connection

conn = get_connection()
cur = conn.cursor()

portfolios = [
    ("p-001", "Pure Tech",   "TCS, INFY, WIPRO — tech sector only"),
    ("p-002", "Pure Energy", "RELIANCE, ONGC — energy sector only"),
    ("p-003", "Safe Haven",  "GOLDBEES, HDFCBANK, NIFTYBEES — crash resistant"),
]

holdings = [
    ("p-001", "s-001", 0.34),  # TCS
    ("p-001", "s-005", 0.33),  # INFY
    ("p-001", "s-006", 0.33),  # WIPRO
    ("p-002", "s-002", 0.60),  # RELIANCE
    ("p-002", "s-008", 0.40),  # ONGC
    ("p-003", "s-004", 0.40),  # GOLDBEES
    ("p-003", "s-003", 0.35),  # HDFCBANK
    ("p-003", "s-010", 0.25),  # NIFTYBEES
]

cur.executemany(
    "INSERT OR IGNORE INTO portfolio (id, name, description) VALUES (?,?,?)",
    portfolios
)
cur.executemany(
    "INSERT OR IGNORE INTO portfolio_stock (portfolio_id, stock_id, weight_in_portfolio) VALUES (?,?,?)",
    holdings
)

conn.commit()
conn.close()
print("Portfolios seeded.")