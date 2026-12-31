"""Fundamentals, cached between runs.

Sources:
  India: from_results() reads the quarterly and yearly results that the Early
     multibaggers tab downloads (src/multibagger.py): P/E, sales and profit
     growth vs the same quarter last year, net margin, ROE, debt/equity, P/B.
     NSE's own results feed (refresh_nse below) stopped at the December 2024
     quarter, so it is no longer used.
  Yahoo company info (weekly, Saturday; used for the US): ROE, debt/equity, margins, P/B, dividend yield,
     institutional holding. Yahoo often refuses GitHub's servers; then those
     fields simply stay empty.
"""
import time
from datetime import datetime, timedelta

import pandas as pd

from . import yfx
from .config import CACHE, FUNDAMENTALS_MAX_AGE_DAYS, FUNDAMENTALS_SLEEP_SEC
from .config import MKT, SFX

PATH = CACHE / "fundamentals.parquet"
MAX_CONSECUTIVE_FAILS = 25  # give up early when Yahoo blocks the server
COLS = ["symbol", "fetched", "pe", "pb", "roe", "de", "mcap_cr",
        "margin", "rev_g", "eps_g", "y_sector", "y_industry", "dy", "inst", "qeg"]
NSE_PATH = CACHE / "fund_nse.json"
NSE_BUDGET = 400      # stocks per evening run


def load():
    if PATH.exists():
        df = pd.read_parquet(PATH)
        for c in COLS:
            if c not in df.columns:
                df[c] = None
        return df
    return pd.DataFrame(columns=COLS)


def _num(x, scale=1.0):
    try:
        return round(float(x) * scale, 2)
    except (TypeError, ValueError):
        return None


class Blocked(Exception):
    pass


def _fetch_one(symbol):
    import yfinance as yf
    try:
        info = yfx.ticker(symbol + SFX).info or {}
    except Exception as e:
        raise Blocked(str(e)[:120])
    if len(info) < 5:  # Yahoo answered with nothing useful (401 / blocked)
        raise Blocked("empty response")
    de = _num(info.get("debtToEquity"))
    return {
        "symbol": symbol, "fetched": datetime.utcnow().strftime("%Y-%m-%d"),
        "pe": _num(info.get("trailingPE")),
        "pb": _num(info.get("priceToBook")),
        "roe": _num(info.get("returnOnEquity"), 100),
        "de": round(de / 100, 2) if de is not None else None,  # Yahoo gives %
        "mcap_cr": _num(info.get("marketCap"), 1 / MKT["mcap_div"]),   # Rs crore (India) / $ million (US)
        "margin": _num(info.get("profitMargins"), 100),
        "rev_g": _num(info.get("revenueGrowth"), 100),
        "eps_g": _num(info.get("earningsGrowth"), 100),
        "y_sector": info.get("sector"), "y_industry": info.get("industry"),
        "dy": _num(info.get("trailingAnnualDividendYield"), 100) if info.get("trailingAnnualDividendYield") is not None
        else _num(info.get("dividendYield")),
        "inst": _num(info.get("heldPercentInstitutions"), 100),
        "qeg": _num(info.get("earningsQuarterlyGrowth"), 100),
    }


def refresh(symbols, max_calls=None, force=False):
    """Fetch fundamentals for stale/missing symbols. Returns full table."""
    df = load()
    cutoff = (datetime.utcnow() - timedelta(days=FUNDAMENTALS_MAX_AGE_DAYS)).strftime("%Y-%m-%d")
    fresh = set() if force else set(df.loc[df["fetched"] >= cutoff, "symbol"])
    todo = [s for s in symbols if s not in fresh]
    if max_calls:
        todo = todo[:max_calls]
    print(f"  fundamentals: {len(todo)} to fetch, {len(fresh)} fresh in cache")

    rows, fails = [], 0
    for i, sym in enumerate(todo, 1):
        try:
            rows.append(_fetch_one(sym))
            fails = 0
        except Blocked as e:
            fails += 1
            if fails == 1 or fails % 10 == 0:
                print(f"  ! {sym}: {e}")
            if fails >= MAX_CONSECUTIVE_FAILS:
                print(f"  Yahoo is refusing fundamentals requests ({fails} in a row). "
                      "Skipping fundamentals this run; prices, technicals and zones still update.")
                break
            time.sleep(3)
        time.sleep(FUNDAMENTALS_SLEEP_SEC)
        if i % 100 == 0 or i == len(todo):
            print(f"  fundamentals {i}/{len(todo)}")
            _save(df, rows)  # checkpoint so a crash keeps progress
    return _save(df, rows)


def _save(df, rows):
    if rows:
        new = pd.DataFrame(rows, columns=COLS)
        df = pd.concat([df[~df["symbol"].isin(new["symbol"])], new], ignore_index=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    df.to_parquet(PATH, index=False)
    return df


# ---------------------------------------------------------------- NSE quarterly results
def _parse_results(j):
    """Quarter rows [(period end, sales, profit, eps)] newest first, from NSE's results comparison."""
    import re
    from .nse_api import num
    recs = []

    def scan(o):
        if isinstance(o, dict):
            if any(re.search(r"to_?dt|todate|period_?end", k, re.I) for k in o):
                recs.append(o)
            for v in o.values():
                scan(v)
        elif isinstance(o, list):
            for v in o:
                scan(v)
    scan(j)
    def pick(r, rx):
        for one in rx.split("|"):                 # patterns in priority order
            v = next((r[k] for k in r if re.search(one, k, re.I) and r[k] not in (None, "", "-")), None)
            if v is not None:
                return v
        return None
    # prefer consolidated figures when both are present
    cons = [r for r in recs if any(str(v).strip().lower() in ("consolidated", "c") for k, v in r.items() if re.search(r"con|type", k, re.I))]
    rows = {}
    for r in (cons or recs):
        end = None
        for k in r:
            if re.search(r"to_?dt|todate|period_?end", k, re.I):
                end = r[k]
                break
        d = None
        for fmt in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d", "%d %b %Y"):
            try:
                d = datetime.strptime(str(end).strip()[:11], fmt)
                break
            except ValueError:
                continue
        if not d or d.strftime("%Y-%m-%d") in rows:
            continue
        sales = num(pick(r, r"net_?sale|income_?from_?op|revenue|total_?inc"))
        prof = num(pick(r, r"net_?profit|pro_?loss_?aft|profit_?after|_pat$|netpl"))
        eps = num(pick(r, r"basic_?eps|eps_?basic|eps"))
        rows[d.strftime("%Y-%m-%d")] = (d, sales, prof, eps)
    return sorted(rows.values(), key=lambda x: x[0], reverse=True)


def _metrics(q):
    """Growth vs same quarter last year and trailing-4-quarter EPS."""
    if not q:
        return {}
    L = q[0]
    out = {"res_end": L[0].strftime("%Y-%m-%d")}
    yo = next((r for r in q[1:] if 330 <= (L[0] - r[0]).days <= 400), None)
    if yo:
        if L[1] and yo[1] and yo[1] > 0:
            out["sg"] = round((L[1] / yo[1] - 1) * 100, 1)
        if L[2] is not None and yo[2] not in (None, 0):
            out["pg"] = round((L[2] - yo[2]) / abs(yo[2]) * 100, 1)
    last4 = q[:4]
    if len(last4) == 4 and all(r[3] is not None for r in last4) and (last4[0][0] - last4[3][0]).days <= 300:
        out["eps_ttm"] = round(sum(r[3] for r in last4), 2)
    if L[1] and L[2] is not None and L[1] > 0:
        out["npm_q"] = round(L[2] / L[1] * 100, 1)
    return out


def refresh_nse(symbols, priority=(), budget=NSE_BUDGET):
    """Fetch NSE quarterly results for up to `budget` stocks. Returns {symbol: metrics}."""
    import json
    from .nse_api import NSE
    try:
        store = json.loads(NSE_PATH.read_text(encoding="utf-8"))
    except Exception:
        store = {}
    order = [s for s in priority if s in symbols]
    order += [s for s in symbols if s not in store and s not in order]
    order += sorted([s for s in symbols if s in store and s not in order], key=lambda s: store[s].get("at", ""))
    todo = order[:budget]
    api = NSE()
    ok = 0
    t0 = time.time()
    for i, sym in enumerate(todo, 1):
        j = api.get("/api/results-comparision", {"symbol": sym}, referer=f"/get-quotes/equity?symbol={sym}", tries=1)
        if j is None:
            if api.fails >= 8:
                print("  NSE refused results requests; using cached figures")
                break
            continue
        m = _metrics(_parse_results(j))
        m["at"] = datetime.utcnow().strftime("%Y-%m-%d")
        store[sym] = m
        ok += 1 if len(m) > 1 else 0
        time.sleep(0.25)
        if time.time() - t0 > 900:          # never spend more than 15 minutes here
            break
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        NSE_PATH.write_text(json.dumps(store), encoding="utf-8")
    except Exception:
        pass
    print(f"  NSE results: {ok} of {len(todo)} stocks refreshed, {len(store)} in cache")
    try:
        from .nse_api import DIAG
        DIAG["results_parsed"] = {"with_figures": ok, "tried": len(todo), "cached": len(store),
                                  "example": next(({k: v} for k, v in store.items() if len(v) > 1), None)}
    except Exception:
        pass
    return store


def load_nse():
    import json
    try:
        return json.loads(NSE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


MAX_RESULT_AGE = 230          # days since the quarter ended; older results are not shown at all


def _fill_quarter(q, a):
    """Yahoo sometimes skips one quarter. When the year and its other three quarters are there, the missing
    sales are the difference (skipped when the answer looks unlike its neighbours). Checked on 411 known
    quarters: half were within 0.2%, nine in ten within 14%. Profit is not filled this way, because there it was often 15% off."""
    q = {k: dict(v) for k, v in q.items()}
    for y, yr in a.items():
        d = datetime.strptime(y, "%Y-%m-%d")
        ends = [(pd.Timestamp(d) - pd.offsets.MonthEnd(3 * i)).strftime("%Y-%m-%d") for i in range(4)]
        have = [e for e in ends if (q.get(e) or {}).get("r") is not None]
        if len(have) == 3 and yr.get("r") is not None:
            rest = [q[e]["r"] for e in have]
            v = yr["r"] - sum(rest)
            if 0.5 * min(rest) <= v <= 1.5 * max(rest):
                q.setdefault(next(e for e in ends if e not in have), {})["r"] = round(v, 4)
    return q


def from_results(results, stocks, own_facts=None, today=None):
    """{symbol: figures} from the shared results store ({"s": {sym: {"a": yearly, "q": quarterly}}}, Rs crore).
    Profit is before one-off items. Figures older than MAX_RESULT_AGE are left out rather than shown as current."""
    day = lambda s: datetime.strptime(s, "%Y-%m-%d")
    now = day(today) if today else datetime.utcnow()
    out = {}
    for s in stocks:
        d = (results.get("s") or {}).get(s["sym"])
        if not d:
            continue
        a = d.get("a", {})
        q = _fill_quarter(d.get("q", {}), a)
        qs = [x for x in sorted(q) if q[x].get("r") is not None or q[x].get("n") is not None]
        L, m = {}, {}
        if qs and (now - day(qs[-1])).days <= MAX_RESULT_AGE:
            L, m = q[qs[-1]], {"res_end": qs[-1]}
        ago = next((q[x] for x in qs if L and 350 <= (day(qs[-1]) - day(x)).days <= 380), {})
        if L.get("r") is not None and (ago.get("r") or 0) > 0:
            m["sg"] = round((L["r"] / ago["r"] - 1) * 100, 1)
        if L.get("n") is not None and ago.get("n"):
            m["pg"] = round((L["n"] - ago["n"]) / abs(ago["n"]) * 100, 1)
        if L.get("n") is not None and (L.get("r") or 0) > 0:
            m["npm_q"] = round(L["n"] / L["r"] * 100, 1)
        px = s.get("price")
        sh = next((x[k]["s"] for x in (q, a) for k in sorted(x, reverse=True) if x[k].get("s")), None)
        mc = px * sh if px and sh else None
        own = ((own_facts or {}).get(s["sym"]) or {}).get("mc")
        if own and (mc is None or not 0.7 < mc / own < 1.4):      # split or new shares not in the results yet
            mc = own
        last4 = [x for x in qs if q[x].get("n") is not None][-4:]
        full = len(last4) == 4 and (day(last4[-1]) - day(last4[0])).days <= 290
        n12 = sum(q[x]["n"] for x in last4) if full and L else None
        yn = [y for y in sorted(a) if a[y].get("n") is not None]
        if n12 is None and yn and (now - day(yn[-1])).days <= MAX_RESULT_AGE + 180:      # quarters missing: use the last full year
            n12 = a[yn[-1]]["n"]
        if n12 is None and not L:
            continue
        if mc:
            m["mc"] = round(mc, 1)
            if n12 and n12 > 0:
                m["pe"] = round(mc / n12, 1)
        ys = [y for y in sorted(a) if a[y].get("q")]
        if ys:
            eq = a[ys[-1]]["q"]
            if eq > 0:
                m["de"] = round((a[ys[-1]].get("d") or 0) / eq, 2)
                if mc:
                    m["pb"] = round(mc / eq, 2)
                if n12 is not None:
                    m["roe"] = round(n12 / eq * 100, 1)
        out[s["sym"]] = m
    return out


FIN_SECTORS = ("Financial Services",)


def combine(stocks, fund_df, nse, own_facts):
    """One small dict per stock for the Screener and pop-up (short keys).
    stocks: list of dicts with sym, sector, price."""
    yahoo = {} if fund_df is None or not len(fund_df) else fund_df.set_index("symbol").to_dict("index")
    out = {}
    for s in stocks:
        sym, px = s["sym"], s.get("price")
        y, n, o = yahoo.get(sym, {}), nse.get(sym, {}), own_facts.get(sym, {})
        g = lambda d, k: (None if d.get(k) is None or (isinstance(d.get(k), float) and d.get(k) != d.get(k)) else d.get(k))
        f = {}
        eps = g(n, "eps_ttm")
        f["pe"] = g(n, "pe") if g(n, "pe") is not None else round(px / eps, 1) if px and eps and eps > 0 else g(y, "pe")
        for k in ("pb", "roe", "de"):
            f[k] = g(n, k) if g(n, k) is not None else g(y, k)
        f["mc"] = o.get("mc") or g(n, "mc") or g(y, "mcap_cr")
        f["npm"] = g(n, "npm_q") if g(n, "npm_q") is not None else g(y, "margin")
        f["sg"] = g(n, "sg") if g(n, "sg") is not None else g(y, "rev_g")
        f["pg"] = g(n, "pg") if g(n, "pg") is not None else (g(y, "qeg") if g(y, "qeg") is not None else g(y, "eps_g"))
        f["dy"], f["inst"] = g(y, "dy"), g(y, "inst")
        f["prom"], f["plg"], f["pchg"] = o.get("prom"), o.get("plg"), o.get("pchg")
        f["dlv"], f["dlvx"], f["asm"] = o.get("dlv"), o.get("dlvx"), o.get("asm")
        f["qe"] = g(n, "res_end")
        # quality grade from what is available
        fin = s.get("sector") in FIN_SECTORS
        checks = [("roe", lambda v: v >= 15), ("sg", lambda v: v >= 10), ("pg", lambda v: v >= 10), ("npm", lambda v: v >= 8)]
        if not fin:
            checks.append(("de", lambda v: v <= 1))
        res = [fn(f[k]) for k, fn in checks if f.get(k) is not None]
        if len(res) >= 2:
            frac = sum(res) / len(res)
            grade = 0 if frac >= 0.8 else 1 if frac >= 0.6 else 2 if frac >= 0.4 else 3
            if (f.get("plg") or 0) > 25 or f.get("asm"):
                grade = min(3, grade + 1)
            f["qg"] = "ABCD"[grade]
            f["qs"] = round(frac * 5, 1)
        out[sym] = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in f.items() if v is not None}
    return out
