"""Central settings. Edit these to tune the dashboard.

One code base serves several markets. Pick one with `python run.py --market us`
(or the MARKET environment variable); India ("in") is the default. Everything that
differs between markets lives in MARKETS below, so adding a market (for example
Saudi Arabia) means adding one entry there plus a universe builder for it.
"""
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

MARKETS = {
    "in": {
        "name": "India", "short": "India", "exchange": "NSE",
        "suffix": ".NS",              # Yahoo ticker suffix (internal tickers always end in a 3-letter suffix)
        "benchmark": "^NSEI", "bench_name": "NIFTY 50",   # use "^CRSLDX" for NIFTY 500
        "tz": "Asia/Kolkata", "tz_label": "IST",
        "open": (9, 15), "close": (15, 30),
        "week_end": "W-FRI",          # last trading day of the week
        "currency": "₹", "locale": "en-IN",
        "turn_div": 1e7, "turn_unit": "Rs crore",   # traded value is shown in this unit
        "min_turn": 1.0,              # liquid = 20-day average traded value at least this (in turn_unit)
        "mcap_div": 1e7,              # market cap shown in Rs crore
        "cost_pct": 0.3,              # round-trip costs used by the backtests
        "subdir": "",                 # India pages stay at the site root
        "nse_features": True,         # NSE-only features (ownership, halal list, circuit bands, TAM, themes)
    },
    "us": {
        "name": "US", "short": "US", "exchange": "NYSE / Nasdaq",
        "suffix": ".US",              # internal only: Yahoo uses the bare symbol (BRK.B.US -> BRK-B)
        "benchmark": "^GSPC", "bench_name": "S&P 500",
        "tz": "America/New_York", "tz_label": "ET",
        "open": (9, 30), "close": (16, 0),
        "week_end": "W-FRI",
        "currency": "$", "locale": "en-US",
        "turn_div": 1e6, "turn_unit": "$ million",
        "min_turn": 10.0,             # $10M average daily traded value
        "mcap_div": 1e6,              # market cap shown in $ million
        "cost_pct": 0.1,
        "subdir": "us",
        "nse_features": False,
    },
    # Saudi Arabia, when added: suffix ".SR", benchmark "^TASI.SR", tz "Asia/Riyadh",
    # open (10, 0), close (15, 0), week_end "W-THU" (Sunday-Thursday week), currency "SAR ".
}

MARKET = os.environ.get("MARKET", "in").lower()
if MARKET not in MARKETS:
    raise SystemExit(f"Unknown market {MARKET!r}; choose one of {', '.join(MARKETS)}")
MKT = MARKETS[MARKET]
SFX = MKT["suffix"]
TZ = MKT["tz"]
MKT_TZ = ZoneInfo(TZ)
TZ_LABEL = MKT["tz_label"]
WEEK_END = MKT["week_end"]
TURN_DIV = MKT["turn_div"]
INDIA = MARKET == "in"

CACHE = DATA / "cache" / MKT["subdir"] if MKT["subdir"] else DATA / "cache"
DOCS = ROOT / "docs" / MKT["subdir"] if MKT["subdir"] else ROOT / "docs"   # GitHub Pages serves docs/
PAGES_PREFIX = MKT["subdir"] + "/" if MKT["subdir"] else ""                # where this market sits on the site


# Markets shown in the India | US switch on every page. Add "ksa" here once it has its own run.
LIVE_MARKETS = ["in", "us"]
NSE_ONLY_PAGES = ["themes.html", "tam.html", "multibagger.html", "turnaround.html"]      # tabs that exist only where nse_features is on


def market_nav():
    """What the page navigation needs to know: this market and where the others live."""
    lst = [{"code": k, "short": m["short"], "name": m["name"], "subdir": m["subdir"],
            "skip": [] if m["nse_features"] else NSE_ONLY_PAGES}
           for k, m in MARKETS.items() if k in LIVE_MARKETS]
    return {"code": MARKET, "subdir": MKT["subdir"], "list": lst,
            "skip": [] if MKT["nse_features"] else NSE_ONLY_PAGES}


def now_mkt():
    """Current time in the market's own time zone."""
    return datetime.now(MKT_TZ)


def yahoo(t):
    """Internal ticker -> Yahoo ticker. US tickers carry a ".US" tag internally so every
    module can strip a 3-letter suffix the same way; Yahoo wants the bare symbol."""
    if t.endswith(".US"):
        return t[:-3].replace(".", "-").replace("/", "-")
    return t


BENCHMARK = MKT["benchmark"]
PRICE_HISTORY = "5y"          # weekly Ichimoku needs ~80 weeks of warm-up
BATCH_SIZE = 150              # tickers per yfinance download call

# RRG settings (JdK-style approximation; the original formula is proprietary)
RRG_WINDOW = 14               # smoothing window for RS-Ratio / RS-Momentum
TAIL_DAILY = 10               # points of tail on the daily RRG
TAIL_WEEKLY = 8               # points of tail on the weekly RRG

# A stock enters sector indices and RRGs only if it is liquid enough
MIN_AVG_TURNOVER_CR = MKT["min_turn"]   # 20-day average traded value, in the market's turn_unit (Rs crore / $ million)
MIN_HISTORY_DAYS = 120

# Sectors with fewer liquid stocks than this are left off the sector RRG
MIN_STOCKS_PER_SECTOR = 5

# Fundamentals are slow to fetch for 2000+ stocks, so refresh weekly
FUNDAMENTALS_MAX_AGE_DAYS = 7
FUNDAMENTALS_SLEEP_SEC = 0.6  # politeness delay between Yahoo calls

NEWS_PER_SECTOR = 6
NEWS_TOP_MOVERS = 10          # also fetch headlines for the biggest movers

# ---------- Zone classifier (zones.html) ----------
# Indicator settings are standard on both timeframes (RSI 14, MACD 12/26/9,
# ADX 14, Choppiness 14, Ichimoku 9/26/52). What changes is every rule that
# counts bars, because one weekly bar is about five daily bars.
RSI_OVERBOUGHT = 70
RSI_OVERSOLD = 30
ADX_TREND = 20               # ADX at or above this = trending
CHOP_TRENDING = 61.8         # Choppiness below this = trending
CHOP_RANGE = 55              # Choppiness at or above this = range-bound / basing

ZONE_PARAMS = {
    "d": {
        "label": "Daily", "unit": "session", "units": "sessions",
        "lookback": 120,          # bars of zone history kept
        "confirm": 2,             # trend zones must hold this many bars
        "new_bars": 5,            # "new entry" window
        "hist_rise_bars": 5,      # accumulation: MACD histogram higher than N bars ago
        "trend_window": 60, "trend_bars": 40,   # danger: above cloud on 40 of last 60
        "ob_window": 20, "ob_bars": 8,          # danger: RSI>=70 on 8 of last 20
        "ma": 50, "stretch": 20,                # danger: 20%+ above 50-day average
        "rsi_floor": 60,                        # danger ends when RSI cools below this
        "div_pivot": 5, "div_window": 60,       # divergence: compare swing highs up to 60 sessions apart
        "div_active": 20, "div_rsi_min": 60,    # stays on up to 20 sessions; first peak needs RSI 60+
    },
    "w": {
        "label": "Weekly", "unit": "week", "units": "weeks",
        "lookback": 104,          # two years of weekly zones
        "confirm": 1,             # a weekly close is already a filter
        "new_bars": 2,
        "hist_rise_bars": 3,
        "trend_window": 26, "trend_bars": 20,   # above cloud on 20 of last 26 weeks
        "ob_window": 10, "ob_bars": 4,          # weekly RSI>=70 on 4 of last 10 weeks
        "ma": 30, "stretch": 30,                # 30%+ above 30-week average
        "rsi_floor": 60,
        "div_pivot": 3, "div_window": 26,       # weekly: swing highs up to 26 weeks apart
        "div_active": 8, "div_rsi_min": 60,     # stays on up to 8 weeks
    },
}

# ---------- Support / resistance / trendlines (levels.html) ----------
LEVEL_PARAMS = {
    "d": {"label": "Daily", "unit": "session", "units": "sessions",
          "lookback": 250,   # bars searched for swing points
          "pivot": 5,        # a swing high/low beats this many bars each side
          "tol_min": 0.015,  # levels within 1.5% (or half an ATR) are one level
          "recent": 5,       # a breakout counts if it happened in the last 5 bars
          "retest": 20,      # breakouts 6-20 bars ago can be retested
          "brk": 0.01,       # close at least 1% through the level/line
          "near": 0.03,      # "near" support/resistance = within 3%
          "near_tl": 0.025,  # "at trendline support" = within 2.5% above the line
          "vol_x": 1.5,      # breakout volume vs 20-bar average
          "chart": 120},     # bars shown in the mini chart
    "w": {"label": "Weekly", "unit": "week", "units": "weeks",
          "lookback": 156, "pivot": 3, "tol_min": 0.025, "recent": 2,
          "retest": 8, "brk": 0.015, "near": 0.05, "near_tl": 0.04,
          "vol_x": 1.5, "chart": 104},
}

# Weekly views (zones, levels, profiles) include the week in progress, so a
# stock that enters a zone on Monday shows up the same day. The weekly zone can
# still change until Friday's close. Set False to use completed weeks only.
# (The backtest always uses completed weeks.)
WEEKLY_LIVE = True

# ---------- Backtest (backtest.html) ----------
BACKTEST = {
    "history": "10y",          # weekly bars downloaded straight from Yahoo
    "floors": [55, 60, 65],    # Extended-zone RSI floors to compare
    "cost_pct": MKT["cost_pct"],   # round-trip brokerage + taxes + slippage, in %
    "min_turnover_cr": MKT["min_turn"],   # liquid at entry: avg daily traded value, turn_unit
}

# ---------- Trade setups (setups.html): monthly filter, weekly setup, daily timing ----------
SETUP = {
    "monthly_ma": 10,          # price above its 10-month average
    "monthly_rsi": 50,         # monthly RSI at or above this
    "fresh_weeks": 4,          # "fresh trend" = entered weekly Bullish from Accumulation within this many weeks
    "daily_rsi_hot": 70,       # daily RSI at or above this = wait for a dip
    "min_stop_pct": 1.5,       # ignore stop levels closer than this
    "max_stop_pct": 15,        # cap: stops further than this make the trade too wide
    "good_rr": 2.0,            # reward-to-risk to the next weekly resistance
}

# ---------- Relative strength rank, market regime, earnings, Fibonacci ----------
RS_WEIGHTS = {63: 0.4, 126: 0.2, 189: 0.2, 252: 0.2}   # 3/6/9/12-month returns, recent months count double
EARNINGS_WARN_DAYS = 14        # warn when results are due within this many days
FIB = {
    "d": {"lookback": 120, "min_move": 0.10, "pivot": 5},   # daily: swing of 10%+ within ~6 months
    "w": {"lookback": 52, "min_move": 0.15, "pivot": 3},    # weekly: swing of 15%+ within a year
    "confluence": 0.02,        # a fib level within 2% of support / Kijun counts as confluence
}

# ---------- Screener (screener.html) ----------
SCREENER_EVENT_BARS = 10    # crossovers/patterns are remembered for this many bars ("within N bars")
