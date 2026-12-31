"""Turnarounds: companies in trouble that a new owner has taken over, and whether the repair is showing.

The pattern is CG Power in 2020: fraud and debt, a strong new owner (Murugappa group), then debt falling
and operating profit coming back. Everything refreshes by itself on full runs:

  1. New owners. NSE shareholding reports name every member of the controlling ("promoter") group.
     A company counts when people or companies that were not in that group before now hold 20% or more
     and most of the group's shares, and there was an open offer or the group's holding rose by 10 points.
     Reports are opened only for companies with a new offer or a jump in holding, so it is a few calls a day.
  2. In trouble. Before the deal the price had halved from its 3-year high, or the last full year was a loss.
  3. Repair. In the latest full year after the deal: operating profit above zero and at least 20% higher than
     the year before the deal, and debt no more than 3 times that profit (or 30% of shareholders' money).

Starter data (every change of owner since late 2022) is in data/turnaround_seed.json.gz. Hand-written notes, and
companies to leave out with the reason, are in data/turnaround_notes.json. Past cases: data/turnaround_tests.json.
"""
import html
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from .config import CACHE, DATA, SFX, now_mkt
from .multibagger import _FIN, _UA, _plain, _r, _read, _write, fetch_filings

STORE, FUNDS = CACHE / "turnaround.json", CACHE / "turnaround_fund.json"
SEED, NOTES, TESTS = DATA / "turnaround_seed.json.gz", DATA / "turnaround_notes.json", DATA / "turnaround_tests.json"
RULE = {"new": 20, "rise": 10, "fall": -50, "op_up": 1.2, "debt_op": 3.0, "debt_eq": 0.3, "min_turn": 0.5, "min_mcap": 100, "years": 4, "pending_days": 450}
YEAR_AFTER = 330          # a financial year counts when it ends at least this many days after the deal

# ---------------------------------------------------------------- 1. who owns the company
_PUBLIC = re.compile(r"MutualFund|VentureCap|AlternativeInv|InstitutionsForeignPortfolio|InsuranceComp|Provident|NonInstitution|OtherInstitutions|BodiesCorporate|"
                     r"InvestorEducation|ResidentIndividual|KeyManagerial|Director|NBFC|Sovereign|AssetRecon|Clearing|DetailsOfSharesHeldByBanks|ForeignDirect|ForeignCompan|"
                     r"ForeignNational|EmployeeTrust|Custodian|PublicShare|OtherFinancialInst|Unclaimed|Relatives|TrustsWhere|ForeignVenture", re.I)
_WORDS = re.compile(r"\(.*?\)|\bM/S\b|\b(?:PVT|PRIVATE|LTD|LIMITED|LLP|THE|INDIA|CO|COMPANY|MR|MRS|MS|SMT|SHRI|DR|TRUST|HUF|KARTA|OF)\b|[^A-Z0-9 ]")
_TAG = re.compile(r'<[\w-]+:(NameOfTheShareholder|ShareholdingAsAPercentageOfTotalNumberOfShares)\s[^>]*?contextRef="([^"]+)"[^>]*>([^<]*)<')
_OFFER = re.compile(r"open offer|detailed public statement|public announcement", re.I)
_NOT_OFFER = re.compile(r"31\(4\)|buy ?-?back|delist|offer for sale|insolvency|debenture", re.I)


def parse_owners(text):
    """NSE shareholding report (XBRL) -> {"tot": controlling group's %, "h": [[name, %], ...]}"""
    names, pct, tot = [], {}, None
    for tag, ctx, val in _TAG.findall(text):
        if tag[0] == "N":
            names.append((ctx, html.unescape(html.unescape(val)).strip()))
        else:
            pct[ctx] = float(val or 0)
            if ctx.startswith("ShareholdingOfPromoterAndPromoterGroup"):
                tot = pct[ctx]
    newer = any(c.startswith("D_") for c, _ in names)              # newer reports give fractions (0.56), older ones per cent
    k = 100 if (tot is not None and tot <= 1.0) or (tot is None and newer) else 1
    out = []
    for c, n in names:                                             # the controlling group is listed before the public
        if _PUBLIC.search(c):
            break
        p = pct.get(c[2:] if c.startswith("D_") else re.sub("D$", "I", c), pct.get(c, 0)) or 0
        if p:
            out.append([n, round(p * k, 2)])
    return {"tot": None if tot is None else round(tot * k, 2), "h": out}


def fetch_owners(url):
    import requests
    for u in (url, url.replace(".nseindia.in/", ".nseindia.com/")):
        try:
            r = requests.get(u, headers=_UA, timeout=40)
            if r.status_code == 200 and "contextRef" in r.text:
                return parse_owners(r.text)
        except Exception:
            pass
    return None


def _tok(n):
    return set(_WORDS.sub(" ", n.upper()).split())


def same_name(a, b):
    a, b = _tok(a), _tok(b)
    return len(a & b) >= max(1, 0.6 * min(len(a), len(b)))


def new_owners(before, after):
    return [[n, p] for n, p in after["h"] if not any(same_name(n, m) for m, _ in before["h"])]


def judge(sym, before, after, offer, seen, url):
    """An owner-change record, or None when the old owners are still in charge."""
    if not before or not after or after["tot"] is None:
        return None
    F = sorted(new_owners(before, after), key=lambda x: -x[1])
    nw, rise = sum(p for _, p in F), after["tot"] - (before["tot"] or 0)
    if nw < RULE["new"] or nw <= after["tot"] / 2 or not (offer or rise >= RULE["rise"]):
        return None
    return {"s": sym, "d": min(offer, seen) if offer else seen, "seen": seen, "of": offer, "a": before["tot"], "b": after["tot"], "new": round(nw, 1), "by": F[:3],
            "old": sorted(before["h"], key=lambda x: -x[1])[:3], "u": url}


def _date(s, fmt="%d-%b-%Y"):
    try:
        return datetime.strptime(str(s or "").title()[:11], fmt).strftime("%Y-%m-%d")
    except ValueError:
        return None


def _add(day, n):
    return (datetime.strptime(day[:10], "%Y-%m-%d") + timedelta(days=n)).strftime("%Y-%m-%d")


def refresh_owners(st):
    """Looks at shareholding reports and offers filed since the last run and adds new owner changes."""
    from .nse_api import NSE
    api, now = NSE(), now_mkt()
    today = now.strftime("%Y-%m-%d")
    first = max(st["at"][:10], _add(today, -120))
    span = (datetime.strptime(today, "%Y-%m-%d") - datetime.strptime(first, "%Y-%m-%d")).days + 2
    ref = "/companies-listing/corporate-filings-shareholding-pattern"
    raw, ok = fetch_filings(span)
    for x in raw:
        desc, text = str(x.get("desc") or ""), str(x.get("attchmntText") or "")
        if "offer" in desc.lower() and _OFFER.search(desc + " " + text) and not _NOT_OFFER.search(desc + " " + text):
            s, d = str(x.get("symbol") or "").strip(), _date(x.get("an_dt"))
            old = st["offers"].get(s)
            if s and d and (not old or _add(old["d"], RULE["pending_days"]) < d):
                st["offers"][s] = {"d": d, "u": x.get("attchmntFile") or ""}
    check, back = {}, 0
    while back < span:                                             # one call per 15 days covers all of NSE
        n = min(15, span - back)
        a, b = now - timedelta(days=back + n - 1), now - timedelta(days=back)
        j = api.get("/api/corporate-share-holdings-master", {"index": "equities", "from_date": f"{a:%d-%m-%Y}", "to_date": f"{b:%d-%m-%Y}"}, referer=ref)
        ok = ok and j is not None
        for x in j or []:
            s, d = str(x.get("symbol") or "").strip(), _date(x.get("date"))
            try:
                p = float(x.get("pr_and_prgrp"))
            except (TypeError, ValueError):
                continue
            if not s or not d:
                continue
            old = st["tot"].get(s)
            of = st["offers"].get(s)
            if old and d > old[0] and p - old[1] >= RULE["rise"] or of and _add(of["d"], -30) < d and s not in st["ev"]:
                check[s] = max(d, check.get(s, ""))
            if not old or d >= old[0]:
                st["tot"][s] = [d, p]
        back += n
    todo = sorted(set(check) | set(st.get("todo", [])))
    left = []
    for s in todo[:60]:
        try:
            hist = api.get("/api/corporate-share-holdings-master", {"index": "equities", "symbol": s}, referer=ref)
            H = sorted((_date(x["date"]), x["xbrl"], _date(x.get("broadcastDate")) or _date(x["date"])) for x in hist if _date(x.get("date")) and str(x.get("xbrl")).endswith(".xml"))
            of = (st["offers"].get(s) or {}).get("d")
            if of and _add(of, 540) < H[-1][0]:
                of = None
            lim = _add(min(of or H[-1][0], H[-1][0]), -45)
            base = [h for h in H if h[0] <= lim]
            if not base:
                continue
            A, B = fetch_owners(base[-1][1]), fetch_owners(H[-1][1])
            if not A or not B:
                raise ValueError("report not readable")
            e = judge(s, A, B, of, H[-1][2], H[-1][1])
            if e and (s not in st["ev"] or not same_name(st["ev"][s]["by"][0][0], e["by"][0][0])):
                st["ev"][s] = e
                print(f"  turnarounds: {s} has a new owner, {e['by'][0][0]} ({e['new']}%)")
        except Exception:
            left.append(s)
    st["todo"] = (left + todo[60:])[:200]
    if ok:
        st["at"] = now.isoformat(timespec="minutes")
    print(f"  turnarounds: {len(raw)} filings and {len(st['tot'])} companies' holdings read, {len(todo)} checked by owner name, {len(st['ev'])} owner changes kept" + ("" if ok else " (NSE refused part of it; retried next run)"))
    return st


# ---------------------------------------------------------------- 2. results
_T = {"OperatingRevenue": "r", "OperatingIncome": "i", "ReconciledDepreciation": "x", "NetIncome": "n", "TotalDebt": "d", "StockholdersEquity": "q", "OrdinarySharesNumber": "s"}


def refresh_funds(symbols, max_age_hours=20):
    st = _read(FUNDS, {"at": "", "s": {}})
    if st["at"] and datetime.utcnow() - datetime.fromisoformat(st["at"]) < timedelta(hours=max_age_hours) and all(s in st["s"] for s in symbols):
        return st
    from curl_cffi import requests as creq
    loc, ok, t0 = threading.local(), [], time.time()
    types = ",".join([p + k for k in _T for p in ("annual", "quarterly")])

    def one(sym):
        if time.time() - t0 > 180:
            return
        if not hasattr(loc, "s"):
            loc.s = creq.Session(impersonate="chrome")
        for k in range(2):
            try:
                r = loc.s.get("https://query1.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/" + sym.replace("&", "%26") + SFX,
                              params={"type": types, "period1": 1483228800, "period2": int(time.time())}, timeout=25)
                if r.status_code == 200:
                    out = {"a": {}, "q": {}}
                    for b in r.json()["timeseries"]["result"]:
                        name = b["meta"]["type"][0]
                        side, key = ("a", name[6:]) if name.startswith("annual") else ("q", name[9:])
                        for v in b.get(name) or []:
                            if v and (v.get("reportedValue") or {}).get("raw") is not None:
                                out[side].setdefault(v["asOfDate"], {})[_T[key]] = round(v["reportedValue"]["raw"] / 1e7, 3)
                    if out["a"]:
                        old = st["s"].get(sym) or {"a": {}, "q": {}}       # older years are kept as Yahoo drops them
                        st["s"][sym] = {k: dict(sorted({**old[k], **out[k]}.items())[-12:]) for k in ("a", "q")}
                    ok.append(1)
                    return
            except Exception:
                pass
            time.sleep(1.5 * (k + 1))
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(one, symbols))
    if len(ok) >= 0.5 * len(symbols):
        st["at"] = datetime.utcnow().isoformat(timespec="seconds")
    print(f"  turnarounds: results for {len(ok)} of {len(symbols)} companies refreshed")
    _write(FUNDS, st)
    return st


def _op(y):
    """Operating profit before depreciation, without other income."""
    return None if y.get("i") is None else y["i"] + (y.get("x") or 0)


def repair(d, deal, lender=False):
    """Where the business stands against the year before the deal."""
    a = d.get("a", {})
    Y = [y for y in sorted(a) if _op(a[y]) is not None]
    pre, post = [y for y in Y if y < deal], [y for y in Y if y >= _add(deal, YEAR_AFTER)]
    N = [y for y in sorted(a) if a[y].get("n") is not None]
    npre = [y for y in N if y < deal]
    o = {"loss": a[npre[-1]]["n"] if npre and a[npre[-1]]["n"] < 0 else None,
         "hist": [[y, _r(a[y].get("r"), 0), _r(_op(a[y])), _r(a[y].get("n")), _r(a[y].get("d"), 0)] for y in sorted(a)[-6:]], "st": "early"}
    if pre:
        o.update(y0=pre[-1], op0=_op(a[pre[-1]]), d0=a[pre[-1]].get("d"))
    q = {k: dict(v) for k, v in d.get("q", {}).items()}
    dep = next((a[y]["x"] / 4 for y in reversed(sorted(a)) if a[y].get("x")), None)
    for v in q.values():                                           # Yahoo leaves depreciation out of some quarters: use a quarter of the yearly figure
        if v.get("x") is None and dep:
            v["x"] = dep
    Q = [x for x in sorted(q) if _op(q[x]) is not None]
    if len(Q) >= 4 and (pd.Timestamp(Q[-1]) - pd.Timestamp(Q[-4])).days <= 290:
        o["ttm"], o["tq"] = sum(_op(q[x]) for x in Q[-4:]), Q[-1]
    B = [(x, v["d"]) for x, v in sorted({**a, **{k: v for k, v in q.items() if k not in a}}.items()) if v.get("d") is not None]
    if B:
        o["dn"], o["dq"] = B[-1][1], B[-1][0]
    o["sh"] = next((v["s"] for _, v in sorted({**a, **{k: v for k, v in q.items() if v.get("s")}}.items(), reverse=True) if v.get("s")), None)
    if Y:
        o["y1"], o["op1"], o["d1"] = Y[-1], _op(a[Y[-1]]), a[Y[-1]].get("d")
    if lender or not post or not pre:
        o["st"] = "lender" if lender else "early"
        return o
    y = post[-1]
    op, debt, eq = _op(a[y]), a[y].get("d") or 0, a[y].get("q") or 0
    o["c_op"] = bool(op > 0 and op >= RULE["op_up"] * max(o["op0"], 0))
    o["c_debt"] = bool(op > 0 and debt <= RULE["debt_op"] * op or eq > 0 and debt <= RULE["debt_eq"] * eq)
    o["st"] = "yes" if o["c_op"] and o["c_debt"] else "no"
    if o["st"] == "yes" and o.get("ttm") is not None and o.get("tq", "") > y:
        if o["ttm"] <= 0 or o["ttm"] < RULE["op_up"] * o["op0"]:
            o["st"], o["back"] = "no", True                        # it was repaired for a year, then the gain went away
        o["slip"] = bool(o["st"] == "yes" and o["ttm"] < 0.8 * op)
    return o


def _level(b):
    """Prices without one-day moves NSE's price bands do not allow: those are splits, demergers or a restart of trading."""
    r = b / b.shift()
    f = r.where((r < 0.55) | (r > 1.8), 1.0).fillna(1.0)
    return b * f[::-1].cumprod()[::-1].shift(-1).fillna(1.0)


def fall_before(p, deal):
    """Fall from the 3-year high just before the deal."""
    b = p[(p.index < deal) & (p.index >= pd.Timestamp(deal) - pd.Timedelta(days=1095))].dropna()
    if len(b) < 60:
        return None
    b = _level(b)
    return float(b.iloc[-1] / b.max() - 1) * 100


# ---------------------------------------------------------------- 3. the page
def build(px, stocks, intraday=False, demo=False):
    now = now_mkt()
    today = now.strftime("%Y-%m-%d")
    base = {"generated": now.strftime("%d %b %Y, %I:%M %p IST"), "today": today, "rule": RULE, "tests": _read(TESTS, {})}
    if demo:
        return {**base, "rows": [], "demo": True}
    st = _read(STORE, None) or _read(SEED, {"at": _add(today, -30), "ev": {}, "offers": {}, "tot": {}})
    if not intraday:
        try:
            st = refresh_owners(st)
        except Exception as e:
            print(f"  ! turnarounds: owner check skipped: {str(e)[:120]}")
        _write(STORE, st)
    info, notes = {s["sym"]: s for s in stocks}, _read(NOTES, {})
    C, skip = px["Close"], notes.get("leave_out", {})
    last = C.ffill(limit=10).iloc[-1]
    turn = (px["Close"] * px["Volume"]).iloc[-60:].mean() / 1e7
    cut = _add(today, -365 * RULE["years"] - 60)
    ev = {s: e for s, e in st["ev"].items() if e["d"] >= cut}
    for s, o in st["offers"].items():
        if s not in ev and o["d"] >= _add(today, -RULE["pending_days"]):
            ev[s] = {"s": s, "d": o["d"], "of": o["d"], "u": o["u"], "wait": True}
    ev = {s: e for s, e in ev.items() if s in info and s not in skip and s + SFX in C.columns}
    F = refresh_funds(sorted(ev), 96 if intraday else 20)
    rows = []
    for s, e in ev.items():
        nt = notes.get("stocks", {}).get(s) or {}
        deal = nt.get("deal") or e["d"]
        lender = bool(nt.get("lender", _FIN.search(info[s].get("name") or "") or "financial" in str(info[s].get("sector") or "").lower()))
        p, now_p = C[s + SFX], last.get(s + SFX)
        if not np.isfinite(now_p):
            continue
        m = repair(F["s"].get(s) or {}, deal, lender)
        fall = fall_before(p, deal)
        if not ((fall is not None and fall <= RULE["fall"]) or m["loss"] is not None):
            continue
        after = _level(p[p.index >= deal].dropna())
        sh = nt.get("shares") or m.get("sh")                           # a note can correct a wrong share count (crore)
        mc = now_p * sh if sh else None
        tv = turn.get(s + SFX)
        op = m["ttm"] if m.get("ttm") is not None else m.get("op1")
        rows.append({"s": s, "n": info[s].get("name"), "sec": info[s].get("sector"), "px": _r(now_p, 2), "mc": _r(mc, 0), "tv": _r(tv, 2), "d": deal, "wait": bool(e.get("wait")),
                     "by": e.get("by") or [], "old": e.get("old") or [], "a": e.get("a"), "b": e.get("b"), "new": e.get("new"), "u": e.get("u"),
                     "fall": _r(fall, 0), "chg": _r((after.iloc[-1] / after.iloc[0] - 1) * 100, 0) if len(after) > 1 else None,
                     "st": "wait" if e.get("wait") else m["st"], "thin": not (tv and tv >= RULE["min_turn"] and mc and mc >= RULE["min_mcap"]),
                     "court": bool(e.get("b") and e["b"] > 75), "ev": _r((mc + (m.get("dn") or 0)) / op) if mc and op and op > 0 and not lender else None,
                     **{k: (_r(v) if isinstance(v, float) else v) for k, v in m.items() if k not in ("st", "sh")}, "note": nt if nt.get("t") else None})
    order = {"yes": 0, "early": 1, "lender": 2, "wait": 3, "no": 4}
    rows.sort(key=lambda r: (order[r["st"]], r["thin"], r.get("slip") or False, -(r["mc"] or 0)))
    return _plain({**base, "rows": rows, "own_at": st["at"], "res_at": F["at"][:10], "changes": len(st["ev"]), "companies": len(st["tot"]), "out": skip, "notes_at": notes.get("date")})
