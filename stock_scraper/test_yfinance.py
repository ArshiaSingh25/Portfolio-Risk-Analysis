'''
import yfinance as yf

# NSE stocks on Yahoo Finance use .NS suffix
tcs = yf.download("TCS.NS", start="2024-01-01", end="2024-03-21")
print(tcs.tail(10))
'''

# test_yfinance.py
import yfinance as yf

ticker = yf.Ticker("TCS.NS")
hist = ticker.history(start="2024-01-01", end="2024-03-21")
print(hist.tail(5))