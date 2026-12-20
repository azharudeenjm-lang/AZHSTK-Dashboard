"""US stock universe: every common stock listed on NYSE, Nasdaq and NYSE American.

Sources, in order:
  1. Nasdaq's stock screener download (one call): symbol, name, sector, industry, market cap
  2. Nasdaq Trader symbol directory (nasdaqlisted.txt + otherlisted.txt): symbols and names only
  3. The last good list in the cache
ETFs, funds, warrants, rights, units, preferred shares, notes and test issues are left out.

Sectors use Yahoo's eleven names (Technology, Financial Services, Healthcare, ...) so they
match the fundamentals: data/sector_overrides_us.csv first, then Yahoo's sector once
fundamentals have been fetched, then Nasdaq's sector mapped onto Yahoo's names.
"""
import io
import re
import time

import pandas as pd
import requests

from .config import CACHE, DATA, SFX

HEAD = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                      "Chrome/124.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*", "Accept-Language": "en-US,en;q=0.9",
        "Origin": "https://www.nasdaq.com", "Referer": "https://www.nasdaq.com/"}
SCREENER = "https://api.nasdaq.com/api/screener/stocks?tableonly=true&download=true"
SYMDIR = ["https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt",
          "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt"]

# Nasdaq sector -> Yahoo sector
NASDAQ_SECTOR = {
    "Technology": "Technology", "Finance": "Financial Services", "Health Care": "Healthcare",
    "Consumer Discretionary": "Consumer Cyclical", "Consumer Staples": "Consumer Defensive",
    "Industrials": "Industrials", "Energy": "Energy", "Utilities": "Utilities", "Real Estate": "Real Estate",
    "Basic Materials": "Basic Materials", "Telecommunications": "Communication Services",
}
# Nasdaq's industry names sometimes say more than its sector (it files Visa under Consumer Discretionary)
INDUSTRY_HINTS = [
    (("real estate investment trust", "reit"), "Real Estate"),
    (("major banks", "savings institutions", "commercial banks", "investment bankers", "finance:",
      "finance companies", "investment managers", "life insurance", "property-casualty", "accident &health",
      "specialty insurers"), "Financial Services"),
    (("semiconductors", "computer software", "edp services", "computer manufacturing", "computer peripheral",
      "computer communications"), "Technology"),
    (("biotechnology", "pharmaceutical", "medical", "hospital", "health"), "Healthcare"),
    (("oil", "natural gas", "coal mining", "integrated oil"), "Energy"),
    (("electric utilities", "water supply", "power generation"), "Utilities"),
    (("broadcasting", "cable & other pay television", "telecommunications equipment", "radio and television",
      "movies/entertainment", "newspapers/magazines", "advertising"), "Communication Services"),
]
SECTORS = ["Technology", "Financial Services", "Healthcare", "Consumer Cyclical", "Consumer Defensive",
           "Industrials", "Energy", "Utilities", "Real Estate", "Basic Materials", "Communication Services"]

_JUNK = re.compile(r"\b(?:warrants?|rights?|units?|preferred|depositary shares? representing|notes? due|debentures?|"
                   r"subordinated|% (?:fixed|senior|series)|trust preferred|etf|etn|exchange traded|index fund|"
                   r"closed[- ]end|municipal|income fund|bond fund|acquisition corp(?:oration)?\b.*\bunit)", re.I)
_NAME_TAIL = re.compile(r"\s+(common stock|common shares|ordinary shares|class [a-c] (common stock|ordinary shares|shares)|"
                        r"class [a-c]|american depositary shares?|ads|sponsored adr|new|\(the\)).*$", re.I)


def _clean_name(n):
    n = str(n or "").strip()
    n2 = _NAME_TAIL.sub("", n).strip(" ,.-")
    return n2 or n


def _sym(s):
    """Nasdaq writes class shares as BRK/B or BRK.B; keep one form (BRK.B)."""
    return str(s or "").strip().upper().replace("/", ".")


def _ok_symbol(s):
    return bool(re.fullmatch(r"[A-Z]{1,5}(\.[A-Z])?", s))


def fetch_screener():
    for i in range(2):
        try:
            r = requests.get(SCREENER, headers=HEAD, timeout=20)
            rows = ((r.json() or {}).get("data") or {}).get("rows") if r.ok else None
            if rows:
                df = pd.DataFrame(rows)
                out = pd.DataFrame({
                    "symbol": df["symbol"].map(_sym), "raw": df["name"].astype(str),
                    "n_sector": df.get("sector", ""), "n_industry": df.get("industry", ""),
                    "mcap": pd.to_numeric(df.get("marketCap"), errors="coerce"),
                    "country": df.get("country", "")})
                return out
            print(f"  ! Nasdaq screener answered {r.status_code}")
        except Exception as e:
            print(f"  ! Nasdaq screener: {str(e)[:100]}")
        time.sleep(3 * (i + 1))
    return None


def fetch_symdir():
    frames = []
    for url in SYMDIR:
        try:
            r = requests.get(url, headers={"User-Agent": HEAD["User-Agent"]}, timeout=40)
            if not r.ok:
                continue
            df = pd.read_csv(io.StringIO(r.text), sep="|", dtype=str)
            df = df[~df.iloc[:, 0].str.startswith("File Creation Time", na=False)]
            sym_col = "Symbol" if "Symbol" in df.columns else "ACT Symbol"
            if "Test Issue" in df.columns:
                df = df[df["Test Issue"] != "Y"]
            if "ETF" in df.columns:
                df = df[df["ETF"] != "Y"]
            frames.append(pd.DataFrame({"symbol": df[sym_col].map(_sym), "raw": df["Security Name"].astype(str)}))
        except Exception as e:
            print(f"  ! {url}: {str(e)[:80]}")
    if not frames:
        return None
    out = pd.concat(frames).drop_duplicates("symbol")
    out["n_sector"], out["n_industry"], out["mcap"], out["country"] = "", "", float("nan"), ""
    return out


YAHOO_EXCH = ["NMS", "NYQ", "ASE", "NGM", "NCM", "PCX", "BTS"]   # Nasdaq tiers, NYSE, NYSE American, Arca, Cboe BZX


def fetch_yahoo_screen():
    """{symbol: {"sector", "mc", "earn"}} for every US-listed stock Yahoo files under a sector.
    About 25 calls (11 sectors x pages of 250). Also gives the next earnings date, which is used
    when Nasdaq's calendar is out of reach. Cached; the cache is used if Yahoo refuses."""
    import json
    from datetime import datetime, timezone
    path = CACHE / "yahoo_screen.json"
    out = {}
    try:
        import yfinance as yf
        from yfinance import EquityQuery as Q
        for sec in SECTORS:
            off = 0
            while True:
                q = Q("and", [Q("eq", ["sector", sec]), Q("is-in", ["exchange"] + YAHOO_EXCH)])
                r = yf.screen(q, size=250, offset=off, sortField="intradaymarketcap", sortAsc=False)
                qs = (r or {}).get("quotes") or []
                for x in qs:
                    if x.get("quoteType", "EQUITY") != "EQUITY":
                        continue
                    ts = x.get("earningsTimestamp") or x.get("earningsTimestampStart")
                    out[_sym(str(x.get("symbol", "")).replace("-", "."))] = {
                        "sector": sec, "mc": x.get("marketCap"),
                        "earn": datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d") if ts else None}
                off += len(qs)
                if not qs or off >= (r.get("total") or 0) or off >= 5000:
                    break
                time.sleep(0.5)
        if len(out) > 2000:
            path.write_text(json.dumps(out))
            print(f"  Yahoo sectors: {len(out)} stocks")
            return out
        print(f"  ! Yahoo screener gave only {len(out)} stocks")
    except Exception as e:
        print(f"  ! Yahoo screener: {str(e)[:100]}")
    if path.exists():
        print("  using cached Yahoo sectors")
        return json.loads(path.read_text())
    return out


def load_overrides():
    path = DATA / "sector_overrides_us.csv"
    if not path.exists():
        return {}
    df = pd.read_csv(path, comment="#")
    return dict(zip(df["symbol"].str.strip(), df["sector"].str.strip()))


def map_nasdaq(sector, industry):
    ind = str(industry or "").lower()
    for keys, sec in INDUSTRY_HINTS:
        if any(k in ind for k in keys):
            return sec
    return NASDAQ_SECTOR.get(str(sector or "").strip())


def build_universe(yahoo_meta=None, reuse=False):
    """Return DataFrame: symbol, name, ticker, sector, industry (same shape as the India builder)."""
    CACHE.mkdir(parents=True, exist_ok=True)
    final = CACHE / "universe_us_final.csv"
    if reuse:
        try:                     # built in the last 20 hours (e.g. by the evening run): intraday refreshes reuse it
            if time.time() - final.stat().st_mtime < 20 * 3600:
                u = pd.read_csv(final, dtype=str)
                print(f"  US list: {len(u)} stocks from today's saved list")
                return u
        except Exception:
            pass
    cached = CACHE / "universe_us.csv"
    eq, src = fetch_symdir(), "Nasdaq Trader directory"
    if eq is None or len(eq) < 2000:
        eq, src = fetch_screener(), "Nasdaq screener"
    if eq is None or len(eq) < 2000:
        if not cached.exists():
            raise RuntimeError("Could not download the US stock list and no cache exists.")
        print("  using cached US stock list")
        eq, src = pd.read_csv(cached, dtype={"symbol": str}), "cache"
    else:
        eq.to_csv(cached, index=False)
    n0 = len(eq)
    eq = eq[eq["symbol"].map(_ok_symbol) & ~eq["raw"].str.contains(_JUNK, na=False)]
    eq = eq[~eq["n_industry"].fillna("").str.contains("Blank Check", case=False)]     # SPAC shells
    eq = eq.drop_duplicates("symbol").copy()
    eq["name"] = eq["raw"].map(_clean_name)
    print(f"  US list from {src}: {n0} listings, {len(eq)} common stocks kept")

    overrides = load_overrides()
    ymeta = {}
    if yahoo_meta is not None and len(yahoo_meta):
        ymeta = {r.symbol: (r.y_sector, r.y_industry) for r in yahoo_meta.itertuples()}
    yscr = fetch_yahoo_screen()
    sectors, industries = [], []
    for sym, ns, ni in zip(eq["symbol"], eq["n_sector"], eq["n_industry"]):
        ys, yi = ymeta.get(sym, (None, None))
        ys = ys if isinstance(ys, str) and ys in SECTORS else None
        sec = overrides.get(sym) or ys or (yscr.get(sym) or {}).get("sector") or map_nasdaq(ns, ni) or "Unclassified"
        sectors.append(sec)
        industries.append(yi if isinstance(yi, str) and yi else (ni if isinstance(ni, str) and ni else sec))
    eq["sector"] = sectors
    eq["industry"] = industries
    eq["ticker"] = eq["symbol"] + SFX
    out = eq[["symbol", "name", "ticker", "sector", "industry"]].reset_index(drop=True)
    try:
        out.to_csv(final, index=False)
    except Exception:
        pass
    return out
