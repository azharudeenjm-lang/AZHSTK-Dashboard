"""Schiff Pitchfork, drawn automatically from the latest swings.

Drawing (same as TradingView's "Schiff Pitchfork" tool on a log chart; checked against a hand-drawn one
on PINELABS daily and SETL weekly, Dec 2026):
  A, B, C are three swings in a row. Rising fork: low, high, higher low. Falling fork: high, low, lower high.
  A is where the move into B began: it steps back to an earlier, more extreme swing while the pullback in
  between gave back less than 61.8% of the leg before it (just a pause inside the same move).
  The handle keeps A's week but sits at the price halfway between A and B. The median line runs from the
  handle through the midpoint of B and C; the outer lines run parallel to it through B and C, the 0.5 lines
  halfway between. Everything is worked out in log prices.
  A swing beats 3 weeks each side and counts only once confirmed (3 weeks later), so past signals use only
  what was visible at the time. The latest rising and the latest falling fork are both followed; the chart
  shows the rising one while price holds its lower line.

The five lines have names (change them in LINES below):
  R2 upper line, R1 upper 0.5 line, median, S1 lower 0.5 line, S2 lower line.
  The median is called Support while price is above it and Resistance while price is below it.
  At a line       price is 0-3% above it, and the bar before also closed above it
  Crossed a line  a close moved from below to above it and price is still above it (a crossed median
                  is reported as Resistance, its name before the cross)
  Both use the fork shown on the chart, on weekly and on daily bars.

Weekly signals:
  Median reclaim         rising fork, weekly close moves from below to above the median line
  Bounce off lower line  rising fork, the low comes within 3% of the lower line, the close holds above it, up week
  Falling-fork breakout  falling fork, weekly close moves above the upper line
  Exits are the Buy criteria's: first weekly close below the signal week's low or the 10-week average.
"With momentum filters" adds: RS 80+, week up 8% or more, market breadth above 60%.

Tested on NSE prices, Jan 2020 - Dec 2026 (today's stock list, 0.3% costs):
  on its own the fork adds little: +5.4% per trade, +0.3% since 2024;
  median reclaim with the momentum filters: 1,346 trades, 47% won, +13.1% per trade against +10.2% for the
  Buy criteria rule, but no better since 2024 (+2.2% against +3.0%).
  Weekly line filters, 2020-2026: buying at a support line made +0.9% to +1.6% per trade (about nothing
  since 2024); crossing R1 or R2 +4.2% to +4.8%, or +11% to +12% with the momentum filters.
  So it is a separate tab and screener conditions, not part of the Buy criteria rule.
"""
import json

import numpy as np
import pandas as pd

from .config import DOCS, SCREENER_EVENT_BARS as NB, SFX, TZ, TZ_LABEL
from .zones import weekly_bars

META = [
    ("pf_med", "Price crossed above the median line of a rising Schiff Pitchfork (weekly)", "e"),
    ("pf_best", "Schiff median reclaim with momentum filters: RS 80+, week up 8%+, breadth above 60%", "e"),
    ("pf_bnc", "Bounced off the lower line of a rising Schiff Pitchfork (weekly)", "e"),
    ("pf_dnb", "Broke above a falling Schiff Pitchfork (weekly)", "e"),
    ("pf_los", "Closed below the lower line of a rising Schiff Pitchfork (weekly)", "e"),
    ("pf_abv", "Inside a rising Schiff Pitchfork, above its median line (weekly)", "s"),
]
# the fork's five lines, top to bottom: id, name while price is above it, name while price is below it, what it is
LINES = [("r2", "R2", "R2", "upper line"), ("r1", "R1", "R1", "upper 0.5 line"), ("md", "Support", "Resistance", "median line"),
         ("s1", "S1", "S1", "lower 0.5 line"), ("s2", "S2", "S2", "lower line")]
_AT = {"r2": " after breaking above it", "r1": " after breaking above it"}
META = [("pf_at", "Pitchfork: at support (Support, S1 or S2)", "s"),
        *[(f"pf_at_{k}", f"Pitchfork: at {up} ({what}){_AT.get(k, '')}", "s") for k, up, dn, what in LINES[2:] + LINES[1::-1]],
        ("pf_x", "Pitchfork: crossed above resistance (Resistance, R1 or R2)", "e"),
        *[(f"pf_x_{k}", f"Pitchfork: crossed above {dn} ({what})", "e") for k, up, dn, what in LINES[2::-1] + LINES[3:]],
        ("pf_rise", "Pitchfork: the fork is rising", "s"), ("pf_fall", "Pitchfork: the fork is falling", "s")] + META
SETUPS = {"med": "pf_med", "bnc": "pf_bnc", "dnb": "pf_dnb"}
RS_MIN, WK_MIN, BR_MIN, NEAR = 0.80, 0.08, 0.60, 0.03

K = 3                 # a swing high / low beats this many weeks on each side (so it is confirmed K weeks later)
MIN_SPAN = 6          # weeks from A to C
MAX_AGE = 52          # a fork is dropped this many weeks after C
MAX_SPAN = 100        # weeks from A to C at most
DEEP = 0.618          # a pullback that gives back this much of the leg before it (in log prices) starts a new move


def _start(piv, max_span):
    """Which swing the move into B started from: position of A in piv (B is piv[-2], C is piv[-1]).
    Starts at the swing just before B and steps back to an earlier, more extreme one as long as the pullback
    between them was shallow: it gave back less than DEEP of the leg before it, so it was a pause inside
    the same move. A deep pullback means a new move, so A stays there."""
    i, s = len(piv) - 3, 1 if piv[-1][0] == "L" else -1
    while i >= 2:
        far, turn, near = piv[i - 2], piv[i - 1], piv[i]
        if not (0 < s * far[2] < s * near[2] if s > 0 else far[2] > near[2] > 0) or s * turn[2] >= s * piv[-2][2]:
            break
        if piv[-1][1] - far[1] > max_span:
            break
        if np.log(turn[2] / near[2]) / np.log(turn[2] / far[2]) >= DEEP:
            break
        i -= 2
    return i


def forks_by_bar(c, h, l, k=K, min_span=MIN_SPAN, max_age=MAX_AGE, max_span=MAX_SPAN):
    """The forks in force on every bar, using only swings confirmed by then.
    Returns a list of (rising, falling); each is None or (direction, A, B, C) with bar numbers.
    A rising fork stays in force, even after a lower high starts a falling one, until a newer rising
    fork replaces it, it gets too old, or a close below A breaks it (falling: a close above A)."""
    n = len(h)
    out, piv, cur = [(None, None)] * n, [], {"up": None, "dn": None}
    for i in range(n):
        p = i - k
        if p >= k:
            found = []
            if np.isfinite(h[p]) and h[p] >= np.nanmax(h[p - k:i + 1]):
                found.append(("H", p, h[p]))
            if np.isfinite(l[p]) and l[p] <= np.nanmin(l[p - k:i + 1]):
                found.append(("L", p, l[p]))
            if len(found) == 2 and piv and piv[-1][0] == "H":      # one wide bar is both: keep highs and lows alternating
                found.reverse()
            for q in found:
                if piv and piv[-1][0] == q[0]:                      # two highs (lows) in a row: keep the more extreme one
                    if (q[2] >= piv[-1][2]) if q[0] == "H" else (q[2] <= piv[-1][2]):
                        piv[-1] = q
                    else:
                        continue
                else:
                    piv.append(q)
                if len(piv) >= 3:
                    a, b, z = piv[_start(piv, max_span)], piv[-2], piv[-1]
                    if z[1] - a[1] >= min_span and a[1] < b[1] < z[1]:
                        if z[0] == "L" and 0 < a[2] < z[2] < b[2]:
                            cur["up"] = ("up", a[1], b[1], z[1])
                        elif z[0] == "H" and 0 < b[2] < z[2] < a[2]:
                            cur["dn"] = ("dn", a[1], b[1], z[1])
        for d, f in cur.items():
            if f and (i - f[3] > max_age or (np.nanmin(c[f[3] + 1:i + 1]) < l[f[1]] if d == "up"
                                             else np.nanmax(c[f[3] + 1:i + 1]) > h[f[1]])):
                cur[d] = None
        out[i] = (cur["up"], cur["dn"])
    return out


def fork_lines(f, h, l, kind="schiff", log=True):
    """(slope, median line at bar 0, offset of the upper line, offset of the lower line), all in log prices:
    price = exp(value). That makes the lines straight and parallel on a log chart, as TradingView draws them there.
    Schiff: the handle keeps A's week but moves to the price halfway between A and B (halfway on the log scale)."""
    d, a, b, c = f
    pa, pb, pc = (l[a], h[b], l[c]) if d == "up" else (h[a], l[b], h[c])
    if log:
        pa, pb, pc = np.log(pa), np.log(pb), np.log(pc)
    x0, y0 = float(a), pa
    if kind in ("schiff", "modified"):
        y0 = (pa + pb) / 2
    if kind == "modified":
        x0 = (a + b) / 2
    xm, ym = (b + c) / 2, (pb + pc) / 2
    m = (ym - y0) / (xm - x0)
    q = y0 - m * x0
    ob, oc = pb - (q + m * b), pc - (q + m * c)
    return m, q, max(ob, oc), min(ob, oc)


def _num(x, sig=5):
    return None if x is None or not np.isfinite(x) else float(f"{x:.{sig}g}")


def _geo(f, h, l, n):
    """What the pop-up chart needs. Bars are counted back from the last one; m, v, u, l are log prices."""
    m, q, up, lo = fork_lines(f, h, l)
    d, a, b, c = f
    pts = [(a, l[a] if d == "up" else h[a]), (b, h[b] if d == "up" else l[b]), (c, l[c] if d == "up" else h[c])]
    return {"d": d, "m": _num(m, 7), "v": _num(q + m * (n - 1), 7), "u": _num(up, 6), "l": _num(lo, 6),
            "p": [[int(n - 1 - i), _num(v)] for i, v in pts]}


def pick(pair, c, h, l):
    """The fork to draw: the rising one while price holds its lower line, else the falling one."""
    up, dn = pair
    if up and dn:
        m, q, _, lo = fork_lines(up, h, l)
        return up if np.log(c[-1]) >= q + m * (len(c) - 1) + lo else dn
    return up or dn


def line_state(f, c, h, l, k):
    """Where price stands against the fork's five lines on the last bar.
    Returns (line prices, lines price is sitting on, {line: bars since price crossed above it})."""
    m, q, up, lo = fork_lines(f, h, l)
    n = len(c)
    i = np.arange(n)
    now, at, crossed = [], [], {}
    for (key, *_), off in zip(LINES, (up, up / 2, 0.0, lo / 2, lo)):
        v = np.exp(q + m * i + off)
        now.append(_num(v[-1]))
        if v[-1] <= c[-1] <= v[-1] * (1 + NEAR) and c[-2] >= v[-2]:
            at.append(key)
        if c[-1] > v[-1]:
            for t in range(n - 1, max(n - 1 - NB, f[3] + k - 1, 0), -1):     # only bars on which this fork was already known
                if c[t] > v[t] and c[t - 1] <= v[t - 1]:
                    crossed[key] = n - 1 - t
                    break
    return now, at, crossed


def _line_conds(f, at, crossed):
    row = {"pf_rise" if f[0] == "up" else "pf_fall": 1, **{f"pf_at_{k}": 1 for k in at}}
    row.update({f"pf_x_{k}": a for k, a in crossed.items()})
    if {"md", "s1", "s2"} & set(at):
        row["pf_at"] = 1
    res = [a for k, a in crossed.items() if k in ("r2", "r1", "md")]
    if res:
        row["pf_x"] = min(res)
    return row


def _clean(c, h, l):
    """One stock's bars from its first price, gaps filled. Returns (first bar, c, h, l) or None."""
    ok = np.isfinite(c)
    if ok.sum() < 30:
        return None
    f0 = int(np.argmax(ok))
    c = pd.Series(c[f0:]).ffill().to_numpy()
    h, l = h[f0:], l[f0:]
    return f0, c, np.where(np.isfinite(h), h, c), np.where(np.isfinite(l), l, c)


def _daily(px, cols, look=250, k=15):
    """The daily chart's fork, from swings that beat 15 days each side (about the weekly swings).
    Returns ({ticker: chart geometry}, {ticker: (fork, line state, change on the day %, date of A, date of C)})."""
    out, state = {}, {}
    ds = [d.strftime("%Y-%m-%d") for d in px["Close"].index[-look:]]
    C, H, L = (px[f][cols].tail(look).to_numpy(float) for f in ("Close", "High", "Low"))
    for j, t in enumerate(cols):
        r = _clean(C[:, j], H[:, j], L[:, j])
        if r:
            f0, c, h, l = r
            f = pick(forks_by_bar(c, h, l, k, 30, look, look)[-1], c, h, l)
            if f:
                out[t] = _geo(f, h, l, len(c))
                state[t] = (f, line_state(f, c, h, l, k), c[-1], (c[-1] / c[-2] - 1) * 100, ds[f0 + f[1]], ds[f0 + f[3]])
    return out, state


def _stats(rows):
    """rows: (gain %, closed?) of one setup."""
    cl = np.array([g for g, x in rows if x])
    return {"n": len(rows), "closed": len(cl), "win": round(float((cl > 0).mean()) * 100) if len(cl) else None,
            "avg": round(float(cl.mean()), 1) if len(cl) else None,
            "avg_all": round(float(np.mean([g for g, _ in rows])), 1) if rows else None}


def build(px, stocks, today=None):
    """Writes docs/pitchfork.json (the Buy criteria page's tab).
    Returns (summary, {ticker: screener conditions}, {"d"/"w": {ticker: chart geometry}}).
    Screener conditions are {"d"/"w": {ticker: {...}}}."""
    info = {s["sym"]: s for s in stocks}
    cols = [s["sym"] + SFX for s in stocks if s["sym"] + SFX in px["Close"].columns]
    liquid = np.array([bool(info[t[:-3]].get("liquid")) for t in cols])
    c_, h_, l_ = weekly_bars(px["Close"][cols], px["High"][cols], px["Low"][cols])
    c_ = c_.ffill(limit=2)
    n = len(c_.index)
    today = pd.Timestamp(today or pd.Timestamp.now(tz=TZ).date())
    forming = bool(n) and c_.index[-1] > today
    ds = [d.strftime("%Y-%m-%d") for d in c_.index]
    since = (today - pd.Timedelta(days=730)).strftime("%Y-%m-%d")
    start = max(1, int(np.searchsorted(ds, since)))
    sma_ = c_.rolling(10, min_periods=10).mean().to_numpy(float)
    rs_ = (c_ / c_.shift(26) - 1).loc[:, liquid].rank(axis=1, pct=True).reindex(columns=cols).to_numpy(float)
    dc = px["Close"][[t for t, q in zip(cols, liquid) if q]]
    d50 = dc.rolling(50, min_periods=50).mean()
    br_d = (dc > d50).sum(axis=1) / d50.notna().sum(axis=1).replace(0, np.nan)
    br = br_d.reindex(c_.index, method="ffill").to_numpy(float)          # the week in progress uses the latest day
    C, H, L = c_.to_numpy(float), h_.to_numpy(float), l_.to_numpy(float)
    conds, geo, now, lv = {"d": {}, "w": {}}, {}, [], {"d": [], "w": []}
    geo["w"] = {}

    def level_row(t, f, st, price, chg, da, dc, rs):
        """sym, rising/falling, price, change %, RS, week/day of A and of C, five line prices, lines price sits on, bars since each cross"""
        return [t[:-3], f[0], _num(price), round(float(chg), 1), None if not np.isfinite(rs) else round(rs * 100), da, dc,
                st[0], st[1], [st[2].get(x[0]) for x in LINES]]

    logs, raw = {k: [] for k in SETUPS}, {k: [] for k in SETUPS}
    for j, t in enumerate(cols):
        r = _clean(C[:, j], H[:, j], L[:, j])
        if not r:
            continue
        f0, c, h, l = r
        sma, rs, nn = sma_[f0:, j], rs_[f0:, j], len(c)
        forks = forks_by_bar(c, h, l)
        sig = {k: [] for k in ("pf_med", "pf_bnc", "pf_dnb", "pf_los", "pf_best")}
        lines, lc = {}, np.log(c)
        for i in range(max(1, min(start - f0, nn - NB)), nn):
            wk = c[i] / c[i - 1] - 1
            for f in forks[i]:
                if f is None:
                    continue
                if f not in lines:
                    lines[f] = fork_lines(f, h, l)
                m, q, up, lo = lines[f]
                med, was = q + m * i, q + m * (i - 1)
                if f[0] == "dn":
                    if lc[i] > med + up and lc[i - 1] <= was + up:
                        sig["pf_dnb"].append(i)
                    continue
                if lc[i] > med and lc[i - 1] <= was:
                    sig["pf_med"].append(i)
                    if wk >= WK_MIN and rs[i] >= RS_MIN and br[f0 + i] > BR_MIN:
                        sig["pf_best"].append(i)
                if l[i] <= np.exp(med + lo) * (1 + NEAR) and lc[i] > med + lo and wk > 0:
                    sig["pf_bnc"].append(i)
                if lc[i] < med + lo and lc[i - 1] >= was + lo:
                    sig["pf_los"].append(i)
        row = {k: int(nn - 1 - v[-1]) for k, v in sig.items() if v and nn - 1 - v[-1] < NB}
        show = pick(forks[-1], c, h, l)
        if show:
            geo["w"][t] = _geo(show, h, l, nn)
            st = line_state(show, c, h, l, K)
            row.update(_line_conds(show, st[1], st[2]))
            if liquid[j]:
                lv["w"].append(level_row(t, show, st, c[-1], (c[-1] / c[-2] - 1) * 100, ds[f0 + show[1]], ds[f0 + show[3]], rs[-1]))
        for f in forks[-1]:
            if f is None:
                continue
            g = _geo(f, h, l, nn)
            med, up, lo = (float(np.exp(g["v"] + x)) for x in (0, g["u"], g["l"]))
            if f[0] == "up" and med < c[-1] <= up:
                row["pf_abv"] = 1
            if liquid[j]:
                s = info[t[:-3]]
                now.append([t[:-3], s["name"], s.get("sector"), f[0], _num(c[-1]), _num(up), _num(med), _num(lo),
                            None if not np.isfinite(rs[-1]) else round(rs[-1] * 100),
                            round(float(c[-1] / c[-2] - 1) * 100, 1), ds[f0 + f[1]], ds[f0 + f[3]],
                            *[row.get(k) if (k == "pf_dnb") == (f[0] == "dn") else None for k in ("pf_med", "pf_bnc", "pf_dnb")]])
        if row:
            conds["w"][t] = row
        if not liquid[j]:
            continue
        # trades of the last 2 years, one at a time per stock, with and without the momentum filters
        for key, sid in SETUPS.items():
            for filt in (False, True):
                busy = -1
                for i in sig[sid]:
                    if i < busy or f0 + i < start:
                        continue
                    wk = c[i] / c[i - 1] - 1
                    if filt and not (wk >= WK_MIN and rs[i] >= RS_MIN and br[f0 + i] > BR_MIN):
                        continue
                    x = why = None
                    for z in range(i + 1, nn):
                        if c[z] < max(l[i], sma[z] if np.isfinite(sma[z]) else -1):
                            x, why = z, "Stop-loss" if c[z] < l[i] else "Trailing stop"
                            break
                    e = x if x is not None else nn - 1
                    busy = e if x is not None else nn
                    gain = (c[e] / c[i] - 1) * 100
                    if not filt:
                        raw[key].append((gain, x is not None))
                        continue
                    # same first 9 columns as the page's other trade lists, then RS, week gain, breadth, stop
                    logs[key].append([t[:-3], ds[f0 + i], _num(c[i]), ds[f0 + x] if x is not None else None, _num(c[e]), round(gain, 1),
                                      round(float(np.nanmax(h[i + 1:e + 1]) / c[i] - 1) * 100, 1) if e > i else 0.0, why, int(e - i),
                                      round(rs[i] * 100), round(wk * 100, 1), round(br[f0 + i] * 100), _num(l[i])])
    geo["d"], dst = _daily(px, cols)
    for j, t in enumerate(cols):
        if t in dst:
            f, st, price, chg, da, dc_ = dst[t]
            conds["d"][t] = _line_conds(f, st[1], st[2])
            if liquid[j]:
                lv["d"].append(level_row(t, f, st, price, chg, da, dc_, rs_[-1, j]))
    names = {r[0]: [info[r[0]]["name"], info[r[0]].get("sector")] for v in (*logs.values(), *lv.values()) for r in v}
    out = {"generated": pd.Timestamp.now(tz=TZ).strftime("%d %b %Y, %I:%M %p " + TZ_LABEL), "since": ds[start] if n else None,
           "week": ds[-1] if n else None, "forming": forming, "br": round(float(br[-1]) * 100) if n and np.isfinite(br[-1]) else None,
           "logs": logs, "raw": {k: _stats(v) for k, v in raw.items()}, "now": now, "names": names,
           "lines": LINES, "near": NEAR * 100, "lv": lv, "day": px["Close"].index[-1].strftime("%Y-%m-%d")}
    DOCS.mkdir(parents=True, exist_ok=True)
    (DOCS / "pitchfork.json").write_text(json.dumps(out, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    return {"now": len({r[0] for r in now}), "trades": {k: len(v) for k, v in logs.items()},
            "at": {tf: sum(bool({"md", "s1", "s2"} & set(r[8])) for r in v) for tf, v in lv.items()}}, conds, geo
