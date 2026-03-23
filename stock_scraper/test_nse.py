# save as test_nse.py inside stock_scraper/
import requests
import time

session = requests.Session()
session.headers.update({
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Referer": "https://www.nseindia.com",
    "Accept": "application/json",
})

# Step 1: get session cookie
print("Visiting homepage...")
session.get("https://www.nseindia.com", timeout=10)
time.sleep(3)

# Step 2: try the historical API
url = "https://www.nseindia.com/api/historical/cm/equity?symbol=TCS&series=[%22EQ%22]&from=01-01-2024&to=21-03-2024"
print("Fetching TCS data...")
resp = session.get(url, timeout=10)
print("Status:", resp.status_code)
print("Response:", resp.text[:500])