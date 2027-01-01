"""Forward test: paper-trades the Buy criteria rule from the day it is switched on.

Two portfolios, each starting with ₹10,00,000:
  "rsi" - India: Buy criteria signals (liquid stocks), but only when the stock's daily RSI (14)
          is 78 or more at the moment of buying
  "gold" - India: same as "rsi", and idle cash is held in the gold ETF GOLDBEES while the market
          condition blocks new stock buys and GOLDBEES is above its 200-day average (see _gold_buy)
          Both of these also: sell when the price is 20% below the highest price since buying, skip a
          stock whose first stop is more than 20% below the buy price, and skip a stock that is on NSE's
          ASM list, at its upper circuit or in the trade-to-trade group when it would be bought.
          These are checked only at buying: a stock that joins such a list later is kept.
  "all" - other markets: every Buy criteria signal
  "ab"  - other markets: only stocks graded Quality A or B at the time of the signal
India's "all" and "ab" ended when "rsi" and "gold" started (31 Dec 2026).
A portfolio that is no longer in BOOKS stops trading and is kept, with its value history,
under "archive" in forward.json. A new one starts with the full capital on the day it is added.
Rules (same as the Buy criteria tab):
  * Checked on every run, also the 15-minute ones while the market is open.
  * Exits first: sell when the price is below the trailing stop
    (higher of the breakout-week low and the 10-week average of completed weeks).
  * No new buys while the market condition is not met (buy.BREADTH_MIN).
  * Then entries: new signals, strongest relative strength first, up to 10
    stocks, each about 10% of the portfolio value, whole shares only.
  * Costs 0.15% on every buy and sell. Prices are the latest price at the check.
  * Every run (also the intraday ones) values the open positions at the
    latest price, so the curve moves daily.
State is kept in data/cache/forward.json and published as docs/forward.json;
if the cache is ever lost, the published copy is read back, so the test
never restarts by accident.
"""
import json
import os

import numpy as np
import pandas as pd

from .config import PAGES_PREFIX
from .config import CACHE, DOCS
from .config import INDIA, SFX, TZ

CAPITAL = 1_000_000
SLOTS = 10
COST = 0.0015
PATH = CACHE / "forward.json"
RSI_MIN, RSI_N = 78, 14      # the "rsi" portfolio: daily RSI at the moment of buying
BOOKS = {"rsi": f"RSI {RSI_MIN}+", "gold": f"RSI {RSI_MIN}+ with GOLDBEES"} if INDIA else {"all": "All Buy criteria signals", "ab": "Quality A or B only"}

RSI_BOOKS = ("rsi", "gold")
TRAIL, MAX_STOP = 0.20, 0.20     # RSI portfolios: sell this far below the highest price since buying; skip a stock whose stop is further away
GOLD, GOLD_MA, GOLD_MIN = "GOLDBEES", 200, 0.02     # gold ETF, its trend average (days), smallest cash share worth moving


def gold_now(closes=None):
    """{"price", "ma", "up", "date"} for the gold ETF, or None when prices are missing, old or look wrong
    (then the gold position is simply left as it is until the next check)."""
    try:
        if closes is None:
            from . import yfx
            df = yfx.download([GOLD + SFX], period="2y", interval="1d", auto_adjust=True, group_by="column", timeout=30, progress=False)
            closes = df["Close"]
            closes = closes.iloc[:, 0] if isinstance(closes, pd.DataFrame) else closes
            closes = closes.dropna()
            closes.index = pd.to_datetime(closes.index).tz_localize(None)
            if len(closes) and pd.Timestamp.now(tz=TZ).tz_localize(None) - closes.index[-1] > pd.Timedelta(days=6):
                raise ValueError(f"last price is from {closes.index[-1]:%d %b}")
        if len(closes) < GOLD_MA:
            raise ValueError(f"only {len(closes)} days of prices")
        x = closes.iloc[-GOLD_MA:]
        if (x / x.shift(1) - 1).abs().max() > 0.25:      # an unadjusted split would fake a trend change
            raise ValueError("price jump over 25%")
        px_, ma = float(x.iloc[-1]), float(x.mean())
        return {"price": px_, "ma": round(ma, 2), "up": px_ > ma, "date": f"{closes.index[-1]:%Y-%m-%d}"}
    except Exception as e:
        print(f"  ! forward test: gold price skipped: {str(e)[:100]}")
        return None


def _gold_sell(book, g, paused, when, week_id):
    """Sell the gold when stock buying is allowed again or gold is no longer above its average. Runs before stock buys."""
    p = book.get("gold")
    if not p or not g:
        return 0
    p["last"] = g["price"]
    if paused and g["up"]:
        return 0
    got, paid = p["q"] * g["price"] * (1 - COST), p["q"] * p["ep"] * (1 + COST)
    book["cash"] += got
    book.setdefault("gold_log", []).append({
        "sym": GOLD, "gold": True, "ed": p["ed"], "ep": round(p["ep"], 2), "q": p["q"], "xd": when, "xp": round(g["price"], 2),
        "why": "Stock buying is on again" if not paused else f"Gold below its {GOLD_MA}-day average",
        "pnl": round(got - paid, 0), "pct": round((got / paid - 1) * 100, 1),
        "weeks": int((pd.Timestamp(when[:10]) - pd.Timestamp(p["ed"][:10])).days // 7), "wk": week_id})
    book["gold"] = None
    return 1


def _gold_buy(book, g, paused, when, value):
    """Put idle cash into gold; also adds cash freed later by stock sales. Never on a day gold was sold,
    so a price hovering around the limit cannot trigger several round trips a day."""
    if not g or not paused or not g["up"] or book["cash"] <= GOLD_MIN * value:
        return 0
    if any(x["xd"][:10] == when[:10] for x in book.get("gold_log", [])[-3:]):
        return 0
    q = int(book["cash"] // (g["price"] * (1 + COST)))
    if q < 1:
        return 0
    book["cash"] -= q * g["price"] * (1 + COST)
    p = book.get("gold")
    if p:
        p["ep"] = (p["ep"] * p["q"] + g["price"] * q) / (p["q"] + q)
        p["q"] += q
        p["last"] = g["price"]
    else:
        book["gold"] = {"ed": when, "ep": g["price"], "q": q, "last": g["price"]}
    return 1


def daily_rsi(close):
    """Wilder RSI on daily closes; the last row uses the latest price."""
    ch = close.ffill(limit=10).diff()
    avg = lambda x: x.ewm(alpha=1 / RSI_N, adjust=False, min_periods=RSI_N, ignore_na=True).mean()
    return 100 - 100 / (1 + avg(ch.clip(lower=0)) / avg((-ch).clip(lower=0)))


def _migrate(st, today):
    """Bring a saved state in line with BOOKS: archive portfolios that ended, start new ones at full capital."""
    old = list(st["books"])
    if old == list(BOOKS):
        return st
    col = {k: i + 1 for i, k in enumerate(old)}
    for k in old:
        if k not in BOOKS:
            st.setdefault("archive", {})[k] = {"ended": today, "book": st["books"][k], "hist": [[h[0], h[col[k]]] for h in st["hist"]]}
            print(f"  forward test: portfolio '{k}' closed and archived")
    st["hist"] = [[h[0]] + [h[col[k]] if k in col else None for k in BOOKS] + [h[len(old) + 1]] for h in st["hist"]]
    for k in BOOKS:
        if k not in col:
            st.setdefault("starts", {})[k] = today
            print(f"  forward test: portfolio '{k}' started {today} with ₹{CAPITAL:,}")
    st["books"] = {k: st["books"].get(k) or {"cash": float(CAPITAL), "pos": {}, "closed": []} for k in BOOKS}
    return st


def _load():
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))
    except Exception:
        pass
    repo = os.environ.get("GITHUB_REPOSITORY")
    if repo:                     # cache lost: read back the last published copy
        try:
            import requests
            r = requests.get(f"https://raw.githubusercontent.com/{repo}/gh-pages/{PAGES_PREFIX}forward.json", timeout=20)
            if r.ok and r.text.startswith("{"):
                print("  forward test: restored from the published copy")
                return r.json()
        except Exception:
            pass
    return None


def _new(today, last_week):
    return {"start": today, "capital": CAPITAL, "last_week": last_week, "hist": [],
            "books": {k: {"cash": float(CAPITAL), "pos": {}, "closed": []} for k in BOOKS}}


def _val(book, price):
    g = book.get("gold")
    return book["cash"] + sum(p["q"] * (price.get(s) or p["last"]) for s, p in book["pos"].items()) + (g["q"] * g["last"] if g else 0)


def _far(price, stop):
    """True when the first stop is too far below the price for the RSI portfolios."""
    return 1 - stop / price > MAX_STOP


def _step(st, fu, c, l, sma, sig, rs, w, w_done, price, when, week_id, rsi=None, gold=None, paused=False, blocked=None):
    """One check: exits first (price below the trailing stop), then new buys.
    w: weekly bar (index label) whose signals and low are used (the week in progress during the week);
    w_done: last COMPLETED week, whose 10-week average sets the trailing stop; price: {sym: price now};
    rsi: {sym: daily RSI now}; gold: gold_now(); paused: the market condition blocks new stock buys;
    blocked: symbols the RSI portfolios must not buy now (see buy_checks), None when a list is missing (then they do not buy)."""
    rsi = rsi or {}
    sig_now = [t for t in sig.columns[sig.loc[w].fillna(False).values.astype(bool)]]
    sig_now.sort(key=lambda t: -(rs.at[w, t] if np.isfinite(rs.at[w, t]) else 0))
    srow = sma.loc[w_done] if w_done is not None else None
    acted = 0
    for key, book in st["books"].items():
        for s in list(book["pos"]):
            p = book["pos"][s]
            px_ = price.get(s)
            if px_ is None:
                continue
            sm = srow.get(s + SFX) if srow is not None else None
            trail = max(p["sl"], sm if sm is not None and np.isfinite(sm) else -1)
            p["best"] = max(p.get("best", p["ep"]), px_)
            why = "Stop-loss" if trail == p["sl"] else "Trailing stop"
            if key in RSI_BOOKS and p["best"] * (1 - TRAIL) > trail:
                trail, why = p["best"] * (1 - TRAIL), f"{TRAIL * 100:.0f}% below its highest price"
            p["trail"] = round(float(trail), 2)
            p["last"] = px_
            if px_ < trail:
                proceeds = p["q"] * px_ * (1 - COST)
                book["cash"] += proceeds
                cost_in = p["q"] * p["ep"] * (1 + COST)
                book["closed"].append({"sym": s, "ed": p["ed"], "ep": p["ep"], "q": p["q"], "xd": when, "xp": round(px_, 2),
                                       "why": why,
                                       "pnl": round(proceeds - cost_in, 0), "pct": round((proceeds / cost_in - 1) * 100, 1),
                                       "weeks": int((pd.Timestamp(when[:10]) - pd.Timestamp(p["ed"][:10])).days // 7), "wk": week_id})
                del book["pos"][s]
                acted += 1
        if key == "gold":
            acted += _gold_sell(book, gold, paused, when, week_id)
        value = _val(book, price)
        sold_this_week = {x["sym"] for x in book["closed"] if x.get("wk") == week_id}
        for t in sig_now:
            s = t[:-3]
            if len(book["pos"]) >= SLOTS:
                break
            if s in book["pos"] or s in sold_this_week:      # no re-buying a stock sold the same week
                continue
            if key == "ab" and (fu.get(s) or {}).get("qg") not in ("A", "B"):
                continue
            if key in RSI_BOOKS and (not (rsi.get(s) or 0) >= RSI_MIN or blocked is None or s in blocked):
                continue
            px_ = price.get(s)
            sl = float(l.at[w, t])
            if px_ is None or not np.isfinite(sl) or px_ <= sl:
                continue
            if key in RSI_BOOKS and _far(px_, sl):
                continue
            amt = min(value / SLOTS, book["cash"])
            q = int(amt // (px_ * (1 + COST)))
            if q < 1:
                continue
            book["cash"] -= q * px_ * (1 + COST)
            book["pos"][s] = {"ed": when, "ep": round(px_, 2), "q": q, "sl": round(sl, 2), "trail": round(sl, 2),
                              "best": px_, "last": px_, "rs": round(float(rs.at[w, t]) * 100) if np.isfinite(rs.at[w, t]) else None,
                              "grade": (fu.get(s) or {}).get("qg"), "rsi": round(rsi[s], 1) if rsi.get(s) else None}
            acted += 1
        if key == "gold":
            acted += _gold_buy(book, gold, paused, when, value)
    return acted


def buy_checks(px, cols, today):
    """The stock checks made only at buying, for the tickers in cols:
    {"asm": NSE's ASM list or None, "sec": security list available, "why": {symbol: [reasons]}}."""
    from . import asm as asm_list, nse_eod
    asm, sec, why = asm_list.current(today), nse_eod.security_list(), {}
    for t in cols:
        s, w = t[:-3], []
        on = ((asm or {}).get("syms") or {}).get(s)
        if on:
            w.append(f"on the ASM list ({on})")
        if s in sec["t2t"]:
            w.append(f"trade-to-trade group ({sec['t2t'][s]})")
        c = px["Close"][t].dropna()
        if len(c) > 1:
            h = px["High"][t].get(c.index[-1], np.nan)
            h = float(h) if np.isfinite(h) else float(c.iloc[-1])
            if nse_eod.at_upper(float(c.iloc[-1]), h, float(c.iloc[-2]), sec["band"].get(s)):
                w.append("at its upper circuit")
        if w:
            why[s] = w
    return {"asm": asm, "sec": bool(sec["fresh"]), "why": why}


def candidates(frames, px, stocks, fu, today, demo=False):
    """For the Buy criteria page: every stock that meets the weekly breakout rules now, WITHOUT the 60% market condition,
    with the reasons ("miss") why the RSI portfolios would not buy it. An empty "miss" means only the market condition,
    a free slot and cash are needed."""
    c, l, rs, sig = frames["c"], frames["l"], frames["rs"], frames["sig_raw"]
    info, out = {s["sym"]: s for s in stocks}, []
    chk = {"asm": None, "sec": True, "why": {}}
    if len(c.index):
        w = c.index[-1]
        cols = [t for t in sig.columns[sig.loc[w].fillna(False).values.astype(bool)] if t in px["Close"].columns]
        if not demo:
            chk = buy_checks(px, cols, today)
        latest = px["Close"][cols].ffill().iloc[-1]
        rsi = daily_rsi(px["Close"][cols]).iloc[-1] if cols else {}
        for t in cols:
            s, p, sl, r = t[:-3], float(latest[t]), float(l.at[w, t]), float(rsi[t])
            if not (np.isfinite(p) and np.isfinite(sl)) or p <= sl:
                continue
            miss = []
            if not r >= RSI_MIN:
                miss.append(f"RSI {r:.1f} (needs {RSI_MIN})" if np.isfinite(r) else "no RSI")
            miss += chk["why"].get(s, [])
            if not demo:
                miss += _no_list(chk)
            if _far(p, sl):
                miss.append(f"stop {(1 - sl / p) * 100:.1f}% below the price (limit {MAX_STOP * 100:.0f}%)")
            prev, hi = float(c[t].iloc[-2]) if len(c.index) > 1 else np.nan, float(frames["hi52"].at[w, t])
            out.append({"sym": s, "name": (info.get(s) or {}).get("name"), "sector": (info.get(s) or {}).get("sector"),
                        "grade": (fu.get(s) or {}).get("qg"), "price": round(p, 2), "rsi": round(r, 1) if np.isfinite(r) else None,
                        "wk": round((p / prev - 1) * 100, 1) if np.isfinite(prev) and prev else None,
                        "rs": round(float(rs.at[w, t]) * 100) if np.isfinite(rs.at[w, t]) else None,
                        "hi": round((p / hi - 1) * 100, 1) if np.isfinite(hi) and hi else None,
                        "sl": round(sl, 2), "risk": round((1 - sl / p) * 100, 1), "miss": miss,
                        "flags": [x for x in (frames.get("flags") or {}).get(s, []) if not x.startswith("Surveillance: ASM")]})
    out.sort(key=lambda x: -(x["rs"] or 0))
    return {"rows": out, "week": w.strftime("%Y-%m-%d") if len(c.index) else None,
            **_lists(chk)}


def _no_list(chk):
    return ([] if chk["asm"] else ["ASM list not available"]) + ([] if chk["sec"] else ["price band list not available"])


def _lists(chk):
    a = chk["asm"]
    return {"asm": {"date": a["date"], "n": len(a["syms"])} if a else None, "sec": chk["sec"]}


def update(frames, px, stocks, fu, benchmark, today, full_run=True, demo=False):
    """Called on every run (also the 30-minute market-hours ones). frames: weekly frames from buy.build.
    fu: {sym: fundamentals incl. 'qg'}. Returns the page payload."""
    c, l, sma, sig, rs = frames["c"], frames["l"], frames["sma"], frames["sig"], frames["rs"]
    done = [d for d in c.index if d.strftime("%Y-%m-%d") <= today]       # completed weekly bars
    w_done = done[-1] if done else None
    chk = None
    w = c.index[-1]                                                        # this week (in progress or just completed)
    info = {s["sym"]: s for s in stocks}
    latest = px["Close"].ffill().iloc[-1]
    price = {t[:-3]: float(v) for t, v in latest.items() if t.endswith(SFX) and np.isfinite(v)}
    rsi_d = daily_rsi(px["Close"][[t for t in c.columns if t in px["Close"].columns]])
    rsi_at = lambda row: {t[:-3]: float(v) for t, v in row.items() if np.isfinite(v)}
    rsi = rsi_at(rsi_d.iloc[-1])
    now = pd.Timestamp.now(tz=TZ)
    when = f"{today} {now:%H:%M}"
    st = None if demo else _load()
    if demo:                     # demo: replay the last 30 weeks, one check per week, so the page has trades to show
        st = _new(done[-31].strftime("%Y-%m-%d"), None)
        st["hist"] = []
        for k in range(len(done) - 30, len(done)):
            wk = done[k]
            pr = c.loc[wk]
            pmap = {t[:-3]: float(v) for t, v in pr.items() if np.isfinite(v)}
            _step(st, fu, c, l, sma, sig, rs, wk, done[k - 1], pmap, wk.strftime("%Y-%m-%d") + " 15:30", wk.strftime("%Y-%m-%d"),
                  rsi_at(rsi_d.loc[:wk].iloc[-1]), blocked=())
            st["hist"].append([wk.strftime("%Y-%m-%d")] + [round(_val(b, pmap), 0) for b in st["books"].values()] +
                              [round(float(px["Close"][benchmark].asof(wk)), 2) if benchmark in px["Close"] else None])
    if not st:
        st = _new(today, None)
        print(f"  forward test: started {today} with ₹{CAPITAL:,} per portfolio")
    st = _migrate(st, today)
    if not demo:
        # if a completed week is used for signals (Friday evening / weekend), the trailing stop uses that week's average too
        w_ref = w_done if w_done is not None and w_done == w else (done[-1] if done else None)
        mkt = frames.get("mkt") or {}
        gold = gold_now() if "gold" in st["books"] else None
        if any(k in RSI_BOOKS for k in st["books"]):
            raw = frames.get("sig_raw", sig)
            chk = buy_checks(px, [t for t in raw.columns[raw.loc[w].fillna(False).values.astype(bool)] if t in px["Close"].columns], today)
        paused = mkt.get("now") is not None and not mkt.get("ok")
        acted = _step(st, fu, c, l, sma, sig, rs, w, w_ref, price, when, w.strftime("%Y-%m-%d"), rsi, gold, paused,
                      blocked=chk["why"] if chk and not _no_list(chk) else None)
        if gold:
            st["gold"] = gold
        st["last_week"] = when
        print(f"  forward test: checked at {when}, {acted} trade(s)")

    # ---------- daily valuation ----------
    for book in st["books"].values():
        for s, p in book["pos"].items():
            if s in price:
                p["last"] = price[s]
    bpx = latest.get(benchmark)
    point = [today] + [round(_val(b, price), 0) for b in st["books"].values()] + [round(float(bpx), 2) if bpx is not None and np.isfinite(bpx) else None]
    if not demo:
        st["hist"] = [h for h in st["hist"] if h[0] != today] + [point]
    st["hist"] = st["hist"][-800:]
    try:
        if demo:
            raise RuntimeError("demo: not saved")
        CACHE.mkdir(parents=True, exist_ok=True)
        PATH.write_text(json.dumps(st), encoding="utf-8")
        DOCS.mkdir(parents=True, exist_ok=True)
        (DOCS / "forward.json").write_text(json.dumps(st), encoding="utf-8")
    except Exception:
        pass

    # ---------- page payload ----------
    out = {"start": st["start"], "capital": CAPITAL, "last_week": st["last_week"], "hist": st["hist"], "books": {},
           "mkt": frames.get("mkt"),
           "gold": st.get("gold") if "gold" in st["books"] else None,
           **(_lists(chk) if chk else {"asm": None, "sec": False})}
    pending = []
    if len(c.index):
        d = c.index[-1]
        pending = [{"sym": t[:-3], "name": (info.get(t[:-3]) or {}).get("name"), "price": round(float(c.at[d, t]), 2),
                    "rsi": round(rsi[t[:-3]], 1) if t[:-3] in rsi else None,
                    "sl": round(float(l.at[d, t]), 2), "grade": (fu.get(t[:-3]) or {}).get("qg"),
                    "chk": (chk["why"].get(t[:-3], []) + _no_list(chk)) if chk else [], "far": _far(float(c.at[d, t]), float(l.at[d, t]))}
                   for t in sig.columns[sig.loc[d].fillna(False).values.astype(bool)]]
    for key, book in st["books"].items():
        val = _val(book, price)
        pos = []
        for s, p in book["pos"].items():
            last = p.get("last", p["ep"])
            pos.append({"sym": s, "name": (info.get(s) or {}).get("name"), **p, "last": round(last, 2),
                        "inv": round(p["q"] * p["ep"], 0), "now": round(p["q"] * last, 0),
                        "pct": round((last / p["ep"] - 1) * 100, 1), "room": round((last / p["trail"] - 1) * 100, 1) if p.get("trail") else None})
        cl, gl, g = book["closed"], book.get("gold_log") or [], book.get("gold")
        gold_row = {"sym": GOLD, "ed": g["ed"], "ep": round(g["ep"], 2), "q": g["q"], "last": round(g["last"], 2),
                    "inv": round(g["q"] * g["ep"], 0), "now": round(g["q"] * g["last"], 0),
                    "pct": round((g["last"] / g["ep"] - 1) * 100, 1)} if g else None
        wins = [x for x in cl if x["pnl"] > 0]
        out["books"][key] = {"name": BOOKS[key], "start": (st.get("starts") or {}).get(key, st["start"]),
                             "value": round(val, 0), "cash": round(book["cash"], 0),
                             "ret": round((val / CAPITAL - 1) * 100, 2), "pos": sorted(pos, key=lambda x: x["ed"]),
                             "gold": gold_row, "n_gold": len(gl),
                             "closed": sorted(cl[-200:] + gl[-200:], key=lambda x: x["xd"], reverse=True) if gl else list(reversed(cl[-200:])), "n_closed": len(cl),
                             "win": round(len(wins) / len(cl) * 100, 0) if cl else None,
                             "realised": round(sum(x["pnl"] for x in cl + gl), 0)}
    out["pending"] = pending
    return out
