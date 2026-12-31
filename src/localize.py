"""Turns the finished pages of a non-India market into that market's wording.

The page templates were written for NSE (₹, NIFTY, IST, TradingView "NSE:" symbols,
Screener.in links). Rather than fork every template, the finished files in the
market's folder get a fixed list of replacements. India pages are never touched.
"""
import re

from .config import MARKET, MKT

# TradingView symbols for the US benchmark, broad indices and the SPDR sector funds
US_IDX = r'''const IDX = {
  broad: [["SP:SPX","S&P 500"],["NASDAQ:NDX","Nasdaq 100"],["DJ:DJI","Dow Jones 30"],["SP:MID","S&P MidCap 400"],["SP:SML","S&P SmallCap 600"],
          ["TVC:RUT","Russell 2000"],["AMEX:RSP","S&P 500 equal weight"],["CBOE:VIX","VIX"]],
  sector: [["AMEX:XLK","Technology"],["AMEX:XLF","Financials"],["AMEX:XLV","Health care"],["AMEX:XLY","Consumer discretionary"],["AMEX:XLP","Consumer staples"],
           ["AMEX:XLI","Industrials"],["AMEX:XLE","Energy"],["AMEX:XLU","Utilities"],["AMEX:XLRE","Real estate"],["AMEX:XLB","Materials"],["AMEX:XLC","Communication services"],
           ["NASDAQ:SMH","Semiconductors"],["AMEX:KRE","Regional banks"],["AMEX:XBI","Biotech"],["AMEX:ITA","Aerospace & defense"],["AMEX:XHB","Homebuilders"]]
};
// dashboard sector -> SPDR sector fund on TradingView (first one is the closest match)
const SEC_IDX = {
  "Technology":[["AMEX:XLK","Technology (XLK)"],["NASDAQ:SMH","Semiconductors (SMH)"]], "Financial Services":[["AMEX:XLF","Financials (XLF)"],["AMEX:KRE","Regional banks (KRE)"]],
  "Healthcare":[["AMEX:XLV","Health care (XLV)"],["AMEX:XBI","Biotech (XBI)"]], "Consumer Cyclical":[["AMEX:XLY","Consumer discretionary (XLY)"]],
  "Consumer Defensive":[["AMEX:XLP","Consumer staples (XLP)"]], "Industrials":[["AMEX:XLI","Industrials (XLI)"]], "Energy":[["AMEX:XLE","Energy (XLE)"]],
  "Utilities":[["AMEX:XLU","Utilities (XLU)"]], "Real Estate":[["AMEX:XLRE","Real estate (XLRE)"]], "Basic Materials":[["AMEX:XLB","Materials (XLB)"]],
  "Communication Services":[["AMEX:XLC","Communication services (XLC)"]]
};
const tvIdx'''

US = [
    # TradingView: US symbols need no exchange prefix
    (r'"NSE:" \+ (\w+)\.replace\(/\[&-\]/g,"_"\)', r'\1'),
    (r'encodeURIComponent\("NSE:" \+ (\w+)\)', r'encodeURIComponent(\1)'),
    (r'NSE:\$\{(\w+)\.sym\.replace\(/\[&-\]/g,"_"\)\}', r'${\1.sym}'),
    (r'title="NSE:\$\{', 'title="${'),
    (r'const IDX = \{.*?\nconst tvIdx', None),          # NSE index lists -> US indices and sector funds
    # company research link: Screener.in -> Stock Analysis
    (r'"https://www\.screener\.in/company/" \+ encodeURIComponent\((\w+)\) \+ "/"',
     r'"https://stockanalysis.com/stocks/" + encodeURIComponent(\1.toLowerCase()) + "/"'),
    (r'on Screener(\.in)?"', 'on Stock Analysis"'),
    (r'>Screener\.in<', '>Stock Analysis<'),
    (r'("[^"]*scr[^"]*"[^>]*>)Screener</a>', r'\1Financials</a>'),
    # money and number formats
    ('en-IN', 'en-US'),
    (r'₹10,00,000', '$1,000,000'),
    (r'₹10 lakh', '$1M'),
    (r'₹1 crore\+ average daily turnover', '$10M+ average daily traded value'),
    (r'turnover of ₹1 crore\+', 'traded value of $10M+'),
    (r'\(₹ cr\)', '($M)'),
    (r'"₹"\+fmt\(f\.mc,0\)\+" cr"', '"$"+fmt(f.mc,0)+"M"'),
    (r'(\d) cr\b', r'\1M'),
    (r'\bRs crore\b|\bcrore\b', 'million'),
    ('₹', '$'),
    # benchmark, exchange and time zone
    (r'NIFTY 50', 'S&P 500'),
    (r'\bNIFTY\b', 'S&P 500'),
    (r'\bNifty 50\b', 'S&P 500'),
    (r'NSE sector rotation', 'US sector rotation'),
    (r'NSE technical zones', 'US technical zones'),
    (r'\bNSE stocks\b', 'US stocks'),
    (r'every NSE-listed stock', 'every US-listed stock'),
    (r'(?<=[\s"\'(>])IST\b', 'ET'),
    (r'official NSE index chart', 'sector fund chart (SPDR)'),
    (r'without an NSE index on TradingView', 'without a sector fund on TradingView'),
    (r'Official NSE indices on TradingView', 'US indices and SPDR sector funds on TradingView'),
    (r'NSE support, resistance', 'US support, resistance'),
    (r'\(NSE gives upcoming dates only\)', '(the calendar gives upcoming dates only)'),
    (r'one grade lower if over 25% of promoter shares are pledged or the stock is under surveillance\. '
     r'Sources: company results from Yahoo \(profit before one-off items; ROE and debt use the latest yearly balance sheet\), NSE insider and pledge filings, bulk/block deals and delivery data\.',
     'Source: Yahoo (refreshed weekly).'),
    (r'From NSE company filings and market news feeds', 'From US market news feeds'),
    (r'e\.g\. KRONOX', 'e.g. NVDA'),
    (r'e\.g\. HFCL', 'e.g. NVDA'),
    (r'0\.15% cost per buy and per sell', '0.05% cost per buy and per sell'),
    (r"Built from what the biggest movers \(like HFCL's April 2026 breakout\) had in common, and tested on this dashboard's own 5 years of weekly prices\.",
     "Built from what India's biggest movers had in common; the track record below is the same rule on US prices.</p>"
     "<p class=\"sub\" style=\"border-left:3px solid #C9780F;padding-left:8px\"><b>Not proven on US stocks.</b> Run as a 10-stock portfolio "
     "on every US-listed stock from 2020 to 2026, this rule lost about 3% a year (worst fall 89%) while the S&P 500 made about 12% a year. "
     "The damage came from small-cap spikes that collapsed the next week; tighter stops, a $5 price floor, higher liquidity and other "
     "push and breadth levels did not fix it. Treat the US list as a watchlist, not as buy signals."),
    # US prices refresh hourly, not every 15 minutes
    (r'checks are about 15 minutes apart', 'checks are about an hour apart'),
    (r'about every 15 minutes while the market is open', 'about every hour while the market is open'),
]


def apply(docs):
    if MARKET == "in":
        return
    if MARKET != "us":
        print(f"  ! no wording list for market {MARKET}; pages keep the India wording")
        return
    n = 0
    for f in sorted(list(docs.glob("*.html")) + list(docs.glob("*.js"))):
        s = orig = f.read_text(encoding="utf-8")
        for pat, rep in US:
            if rep is None:
                s = re.sub(pat, lambda m: US_IDX, s, flags=re.S)
            else:
                s = re.sub(pat, rep, s)
        if s != orig:
            f.write_text(s, encoding="utf-8")
            n += 1
    print(f"  wording for {MKT['name']}: {n} pages adjusted")
