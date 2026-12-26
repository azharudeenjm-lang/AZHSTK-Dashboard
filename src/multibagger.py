"""Early multibaggers: finds companies whose business is getting better, and says what is changing.

The pattern comes from Neuland Labs in 2023: better-paid work, operating margin up from 15% to 23%,
sales growing, little debt, and still a modest price. Two automatic sources cover every NSE stock:

  1. Results (Yahoo's fundamentals time series, one small call per stock, refreshed on full runs):
     yearly and quarterly sales, operating profit, net profit, debt, cash flow, factories and
     plant under construction. If Yahoo refuses, the last saved figures stay (a starter copy is in
     data/multibagger_seed.json.gz) and the page says how old they are.
  2. NSE company filings (refreshed on every run, also in market hours): capacity additions, start of
     production, new products, long-term contracts, approvals, business deals and orders that are
     large for the company. The text is NSE's own summary when there is one, otherwise a sentence
     from the filing's PDF. For stocks that pass the numbers, the latest earnings-call transcript is
     read too, and sentences about margins, new business and capacity use are quoted.

Sentences are picked by keywords, not understood, so the page always links the source.
Hand-written notes with their date live in data/multibagger_notes.json.
"""
import gzip
import io
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from .config import CACHE, DATA, DOCS, SFX, now_mkt

FUND = CACHE / "mb_fund.json"
SEED = DATA / "multibagger_seed.json.gz"                 # starter copy of the results
SEED_TEXT = DATA / "multibagger_text_seed.json.gz"       # starter copy of the filings and calls already read
NOTES = DATA / "multibagger_notes.json"
FILINGS = CACHE / "mb_filings.json"
CALLS = CACHE / "mb_calls.json"
TRACK = CACHE / "mb_track.json"

RULE = {
    "min_mcap": 300, "max_mcap": 10000,    # Rs crore
    "min_turn": 0.5,                       # average daily traded value, Rs crore
    "margin_up": 3.0,                      # last 12 months' operating margin vs the full year before, points
    "margin": (10, 60),                    # operating margin now, %
    "growth": 10.0,                        # sales growth a year, %
    "max_pe": 35.0,
    "max_de": 1.0,                         # debt / equity
}
FEED_DAYS = 180           # how far back filings are kept
ORDER_SHARE = 0.10        # an order counts when it is at least 10% of a year's sales
PDF_BUDGET, CALL_BUDGET = 80, 60           # documents read per full run (a few at a time)
PDF_SECONDS = 240                          # and never longer than this for each kind
_FIN = re.compile(r"\b(bank|fin\w*|capital|invest\w*|securities|credit|leasing|holdings?|insurance|broking|amc|asset management)\b", re.I)
_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
       "Referer": "https://www.nseindia.com/"}


def _read(p, default):
    try:
        if str(p).endswith(".gz"):
            return json.loads(gzip.decompress(p.read_bytes()).decode("utf-8"))
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write(p, obj):
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(obj, separators=(",", ":")), encoding="utf-8")
    except Exception as e:
        print(f"  ! {p.name} not saved: {str(e)[:80]}")


# ---------------------------------------------------------------- 1. results
ANNUAL = {"OperatingRevenue": "r", "NormalizedEBITDA": "e", "NormalizedIncome": "n", "GrossPPE": "g", "ConstructionInProgress": "w",
          "OperatingCashFlow": "o", "TotalDebt": "d", "StockholdersEquity": "q", "OrdinarySharesNumber": "s"}
QUARTER = {"OperatingRevenue": "r", "NormalizedEBITDA": "e", "NormalizedIncome": "n", "OrdinarySharesNumber": "s"}


def _slim(result):
    """Yahoo's answer -> {"a": {date: {r,e,n,...}}, "q": {...}} (Rs crore; shares in crore)."""
    out = {"a": {}, "q": {}}
    for block in result:
        name = (block.get("meta", {}).get("type") or [""])[0]
        side, keys = ("a", ANNUAL) if name.startswith("annual") else ("q", QUARTER)
        k = keys.get(name[6:] if side == "a" else name[9:])
        for v in (block.get(name) or []) if k else []:
            if v and (v.get("reportedValue") or {}).get("raw") is not None:
                out[side].setdefault(v["asOfDate"], {})[k] = round(v["reportedValue"]["raw"] / 1e7, 4)
    return out


def refresh_results(symbols, max_age_hours):
    """{"at": iso time, "s": {symbol: slim}}. One call per stock, six at a time (about 2 minutes for all of NSE)."""
    store = _read(FUND, None) or _read(SEED, {"at": "", "s": {}})
    try:
        if FUND.exists() and datetime.utcnow() - datetime.fromisoformat(store["at"]) < timedelta(hours=max_age_hours):
            return store
    except Exception:
        pass
    import threading
    from curl_cffi import requests as creq
    types = ",".join(["annual" + k for k in ANNUAL] + ["quarterly" + k for k in QUARTER])
    loc, state = threading.local(), {"bad": 0, "ok": 0, "code": None}
    end = int(time.time())
    t0 = time.time()

    def one(sym):
        if state["bad"] >= 25 or time.time() - t0 > 900:     # Yahoo is refusing: keep the saved figures
            return
        if not hasattr(loc, "s"):
            loc.s = creq.Session(impersonate="chrome")
        for k in range(2):
            try:
                r = loc.s.get("https://query1.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/"
                              + sym.replace("&", "%26") + SFX, params={"type": types, "period1": 1483228800, "period2": end}, timeout=25)
                state["code"] = r.status_code
                if r.status_code == 200:
                    d = _slim(r.json()["timeseries"]["result"])
                    state["bad"] = 0
                    state["ok"] += 1
                    if d["q"] or d["a"]:
                        old = store["s"].get(sym) or {"a": {}, "q": {}}
                        # older quarters are kept, so the history gets longer than Yahoo's five quarters
                        store["s"][sym] = {x: dict(sorted({**old.get(x, {}), **d[x]}.items())[-12:]) for x in ("a", "q")}
                    return
            except Exception as e:
                state["code"] = str(e)[:60]
            time.sleep(2 * (k + 1))
        state["bad"] += 1

    with ThreadPoolExecutor(6) as ex:
        list(ex.map(one, symbols))
    print(f"  results: {state['ok']} of {len(symbols)} stocks refreshed from Yahoo in {time.time() - t0:.0f}s"
          + ("" if state["bad"] < 25 else f" (Yahoo refused, last answer {state['code']}; using figures from {store['at'][:10]})"))
    if state["ok"] >= 0.5 * len(symbols):
        store["at"] = datetime.utcnow().isoformat(timespec="seconds")
        store.pop("fail", None)
    else:
        store["fail"] = now_mkt().strftime("%Y-%m-%d")
    _write(FUND, store)
    return store


def _days(a, b):
    return (datetime.strptime(a, "%Y-%m-%d") - datetime.strptime(b, "%Y-%m-%d")).days


def metrics(d, today):
    """What the results say for one stock, or None when there isn't enough to judge."""
    q, a = d.get("q", {}), d.get("a", {})
    qs = [x for x in sorted(q) if all(q[x].get(k) is not None for k in "ren")]
    if len(qs) < 4:
        return None
    L = qs[-4:]
    if _days(L[-1], L[0]) > 290 or _days(today, L[-1]) > 230:
        return None
    ys = [y for y in sorted(a) if a[y].get("r") and a[y]["r"] > 0 and a[y].get("e") is not None]
    base = [y for y in ys if _days(L[-1], y) >= 355]
    r12, e12, n12 = (sum(q[x][k] for x in L) for k in "ren")
    if not base or r12 <= 0:
        return None
    y0, y1 = base[-1], ys[-1]
    m = lambda x: x["e"] / x["r"] * 100
    now = e12 / r12 * 100
    yrs = _days(L[-1], y0) / 365.25
    ago = [x for x in qs if 350 <= _days(L[-1], x) <= 380]
    ql, qa = q[L[-1]], q[ago[0]] if ago else {}
    eq, gp = a[y1].get("q"), [a[y].get("g") for y in ys if a[y].get("g")]
    qm = [m(q[x]) if q[x]["r"] > 0 else None for x in qs]
    out = {"q": L[-1], "y0": y0, "sales": r12, "m0": m(a[y0]), "m1": now, "g": ((r12 / a[y0]["r"]) ** (1 / yrs) - 1) * 100, "n12": n12,
           "mq": qm[-1], "mqa": m(qa) if qa.get("r") and qa["r"] > 0 else None,
           "sq": (ql["r"] / qa["r"] - 1) * 100 if qa.get("r") and qa["r"] > 0 else None,
           "de": (a[y1].get("d") or 0) / eq if eq and eq > 0 else None,
           "ocf": sum(a[y].get("o") or 0 for y in ys[-2:]),
           "plant2": (gp[-1] / gp[-3] - 1) * 100 if len(gp) >= 3 and gp[-3] > 0 else None,
           "wip": (a[y1].get("w") or 0) / gp[-1] * 100 if gp else None,
           "sh": next((x["s"] for x in [q[z] for z in sorted(q, reverse=True)] + [a[z] for z in sorted(a, reverse=True)] if x.get("s")), None),
           "hist": [[y[:7], round(m(a[y]), 1), round(a[y]["r"])] for y in ys[-5:]],
           "qh": [[x[:7], None if v is None else round(v, 1), round(q[x]["r"])] for x, v in zip(qs[-6:], qm[-6:])]}
    best = max(m(a[y]) for y in ys if y <= y0 or _days(L[-1], y) >= 355)
    out["nh"] = now >= best + 1
    last2, before = [v for v in qm[-2:] if v is not None], [v for v in qm[:-2][-3:] if v is not None]
    out["one"] = bool(n12 > 0 and max(q[x]["n"] for x in L) > 0.5 * n12)      # one quarter made over half the profit: P/E can mislead
    out["jump"] = bool(last2 and before and np.mean(last2) - np.mean(before) >= 6 and (out["sq"] or 0) >= 40)
    return out


# ---------------------------------------------------------------- 2. NSE filings
KIND = {"cap": "New capacity", "prod": "New product or business", "cont": "Contract or tie-up", "appr": "Approval",
        "deal": "Business deal", "ord": "Large order", "bad": "Setback"}
_BY_DESC = {
    "Capacity addition": "cap", "Commencement of commercial production/operations": "cap", "Product launch": "prod",
    "Arrangements for strategic, technical, manufacturing, or marketing tie up": "cont", "Memorandum of Understanding/Agreements": "cont",
    "Agreements": "cont", "Acquisition": "deal", "Demerger": "deal", "Sale or disposal": "deal", "Diversification/Disinvestment": "deal",
    "Bagging/Receiving of orders/contracts": "ord", "Awarding of order(s)/contract(s)": "ord",
    "Closure of operations": "bad", "Disruption of Operations": "bad", "Postponement of commercial production/operations": "bad",
    "Strikes/Lockouts/Disturbances": "bad",
}
_OPEN = {"General Updates", "Updates", "Press Release", "Press Release (Revised)", "Outcome of Board Meeting", "Disclosure of material issue",
         "Granting/withdrawal/surrender/cancellation/suspension of key licenses/ regulatory approvals"}
_TX = [
    ("bad", r"(?:US ?FDA|FDA).{0,80}warning letter|warning letter.{0,80}(?:US ?FDA|FDA)|import alert|official action indicated|\bOAI\b|plant (?:shut|closure)|(?:fire|explosion|blast) (?:at|in|broke)|suspension of (?:production|operations)"),
    ("cap", r"commercial production|commencement of (?:production|operations|commercial)|commissioning of|commissioned (?:its|the|a|new)|capacity (?:addition|expansion|enhancement)|"
            r"(?:enhancement|expansion|addition|increase) (?:of|in) (?:\w+ ){0,3}capacity|green ?field|brown ?field|(?:new|additional) (?:manufacturing |production )(?:plant|facility|unit|line)|setting up (?:of )?(?:a |an )?(?:new )?(?:\w+ ){0,3}(?:plant|facility|unit)"),
    ("appr", r"establishment inspection report|\bEIR\b|voluntary action indicated|no action indicated|zero (?:form )?483|(?:US ?FDA|EMA|EU ?GMP|CDSCO|RDSO|DGCA|WHO|ANVISA)\b.{0,80}(?:approv|clear|certif)|(?:approv|clear)\w* .{0,60}(?:US ?FDA|EMA|CDSCO|RDSO|DGCA|ANVISA)\b"),
    ("cont", r"(?:long[- ]term|multi[- ]year|exclusive|supply|manufacturing|licen[cs]\w*|technology transfer|technology) (?:\w+ ){0,2}(?:agreement|contract|partnership)|strategic (?:partnership|collaboration|alliance)|joint venture"),
    ("prod", r"launch(?:es|ed|ing)? (?:of )?(?:its |a |an |the |new )|foray(?:s|ed|ing)? into|new (?:line of business|business vertical|business segment|product line|product categor)|enter(?:s|ed|ing)? (?:into )?(?:the |a )?new (?:\w+ ){0,3}(?:segment|business|market)"),
    ("deal", r"demerger|slump sale|acquisition of (?:\d|a |an |100|majority|controlling|business)|acquires|divest"),
]
_TX = [(k, re.compile(p, re.I)) for k, p in _TX]
_SKIP = re.compile(r"newspaper|trading window|postal ballot|scrutini[sz]er|loss of share|duplicate|e-voting|record date|dividend|esop|employee stock|"
                   r"analyst|investor meet|schedule of|credit rating|appointment of|resignation|cessation|litigation|\btax\b|\bgst\b|penalt|allotment|warrants? (?:conver|exerc)", re.I)
_VAGUE = re.compile(r"informed the exchange|has submitted to the exchange|regulation 30|intimation|disclosure under|general updates", re.I)
_AMT = re.compile(r"(?:rs\.?|inr|₹|rupees)\s*([\d,]+(?:\.\d+)?)\s*(?:/-)?\s*(crores?|cr\b|lakhs?|lacs?|millions?|mn\b|billions?|bn\b)?", re.I)


# routine agreements and small purchases that do not change the business (loans, leases, power for own use)
_ROUTINE = re.compile(r"captive|power purchase|open access|hybrid power|(?:solar|wind) (?:power )?(?:SPV|project|energy|plant|capacity)|loan agreement|term loan|facility agreement|lease|"
                      r"(?:purchase|sale) of (?:land|immovable)|media agreement|share transfer agent|registrar|incorporat|wholly[- ]owned subsidiar|step[- ]down|does not result in any change in control|"
                      r"further investment|open market|promoter group|employees? welfare|secondary market|rights? (?:issue|basis)|show cause|settlement", re.I)
_POWER = re.compile(r"power|energy|solar|wind|electric|renew|NTPC|NHPC|SJVN|green", re.I)


def amount(text):
    """Largest rupee amount in the text, in Rs crore."""
    best = None
    for num, unit in _AMT.findall(text or ""):
        try:
            v = float(num.replace(",", ""))
        except ValueError:
            continue
        u = unit.lower()
        v *= 1 if u.startswith("cr") else 0.01 if u.startswith(("lakh", "lac")) else 0.1 if u.startswith(("mil", "mn")) else 100 if u.startswith(("bil", "bn")) else 1e-7
        best = v if best is None else max(best, v)
    return best


def _kind(desc, text):
    k = _BY_DESC.get(desc)
    if k:
        return k
    if desc in _OPEN and not _SKIP.search(text):
        return next((c for c, rx in _TX if rx.search(text)), None)
    return None


_KEEP_CALL = re.compile(r"transcript", re.I)


def fetch_filings(days):
    """Raw NSE announcements for the last `days` days, in 15-day windows."""
    from .nse_api import NSE
    today = now_mkt().date()
    spans, back = [], 0
    while back < days:
        n = min(15, days - back)
        spans.append((today - timedelta(days=back + n - 1), today - timedelta(days=back)))
        back += n

    def one(sp):
        j = NSE().get("/api/corporate-announcements", {"index": "equities", "from_date": f"{sp[0]:%d-%m-%Y}", "to_date": f"{sp[1]:%d-%m-%Y}"},
                      referer="/companies-listing/corporate-filings-announcements")
        return j if isinstance(j, list) else (j or {}).get("data") if j else None
    with ThreadPoolExecutor(3) as ex:
        got = list(ex.map(one, spans))
    return [x for g in got if g for x in g], all(g is not None for g in got)


def refresh_filings(raw=None):
    """Store: {"at", "full": date of the 6-month load, "f": {url: item}, "c": {symbol: [date, url, desc]} (latest call transcript)}"""
    st = _read(FILINGS, None) or _read(SEED_TEXT, {}).get("filings") or {"at": "", "full": "", "f": {}, "c": {}}
    ok = True
    if raw is None:
        days = FEED_DAYS
        if st.get("full") and st.get("at"):
            days = min(FEED_DAYS, max(2, _days(now_mkt().strftime("%Y-%m-%d"), st["at"][:10]) + 2))
        raw, ok = fetch_filings(days)
    n = 0
    for x in raw:
        sym, desc, url = str(x.get("symbol") or "").strip(), str(x.get("desc") or "").strip(), x.get("attchmntFile") or ""
        txt, vs = str(x.get("attchmntText") or "").strip(), str(x.get("voiceSummary") or "").strip()
        try:
            t = datetime.strptime(str(x.get("an_dt")), "%d-%b-%Y %H:%M:%S")
        except ValueError:
            continue
        if not sym or not url.startswith("https://"):
            continue
        d = t.strftime("%Y-%m-%d")
        if url.lower().endswith(".pdf") and (_KEEP_CALL.search(txt) or "transcript" in url.lower()):
            if d >= (st["c"].get(sym) or [""])[0]:
                st["c"][sym] = [d, url]
        k = _kind(desc, (txt + " " + vs)[:1500])
        if not k:
            continue
        old = st["f"].get(url)
        if old is None:
            n += 1
        if old is None or (vs and not old.get("v")):
            st["f"][url] = {**(old or {}), "s": sym, "d": d, "k": k, "ds": desc, "t": txt[:400], "v": vs[:1500]}
    cut = (now_mkt() - timedelta(days=FEED_DAYS)).strftime("%Y-%m-%d")
    st["f"] = {u: i for u, i in st["f"].items() if i["d"] >= cut}
    if raw:
        st["at"] = now_mkt().isoformat(timespec="minutes")
        if ok and not st.get("full"):
            st["full"] = st["at"][:10]
    print(f"  NSE filings for early multibaggers: {len(raw)} read, {n} new business changes, {len(st['f'])} kept" + ("" if raw else " (NSE gave nothing; using saved ones)"))
    return st


def _pdf_text(url, pages):
    import requests
    import logging
    from pypdf import PdfReader
    logging.getLogger("pypdf").setLevel(logging.CRITICAL)      # odd fonts are common and harmless
    r = requests.get(url, headers=_UA, timeout=30)
    r.raise_for_status()
    if len(r.content) > 25_000_000:
        return ""
    return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(r.content)).pages[:pages])


def _sentences(t):
    t = re.sub(r"-\n(?=[a-z])", "", t)
    t = re.sub(r"Page \d+ of \d+", " ", t)
    t = re.sub(r"(\w) -(\w)", r"\1-\2", re.sub(r"\s+", " ", t))
    out = re.split(r"(?<=[a-z0-9%)][.!?])\s+(?=[A-Z“\"])", t)
    return [re.sub(r"^(?:[A-Z][\w.']+\s){0,3}[A-Z][\w.']*:\s*", "", s).strip() for s in out]


_NOISE = re.compile(r"\b(?:CIN|DIN|scrip code|dalal street|bandra kurla|registered office|yours (?:faithfully|sincerely|truly)|company secretary|listing department|"
                    r"particulars|nature of interest|arm.?s length|master circular|related part|whether |requisite|industry to which|percentage of shareholding|cost of acquisition|"
                    r"purpose of entering|size of agreement|compliance officer|take (?:the same|this) on (?:your )?record|dear sir|regulation 30|telephone|e-?mail|www\.)", re.I)
_KRX = dict(_TX)
_KRX["cap"] = re.compile(_KRX["cap"].pattern + r"|capacit|commission|commenc|new (?:plant|unit|facility)", re.I)
_KRX["cont"] = re.compile(_KRX["cont"].pattern + r"|agreement|contract|partner|\bMOU\b|memorandum", re.I)
_KRX["prod"] = re.compile(_KRX["prod"].pattern + r"|launch|new product|new business", re.I)
_KRX["deal"] = re.compile(_KRX["deal"].pattern + r"|acqui|stake|shareholding|sale of|transfer", re.I)
_KRX["ord"] = re.compile(r"order|contract|award|letter of (?:intent|award)", re.I)
_KRX["bad"] = re.compile(_KRX["bad"].pattern + r"|clos|disrupt|fire|strike|lockout|postpon|shut|halt|suspend", re.I)


def headline(kind, text, n=2):
    """Up to n sentences of a filing that say what the change is."""
    S = [s for s in _sentences(text) if 40 <= len(s) <= 420 and not _NOISE.search(s)]
    sc = []
    for i, s in enumerate(S):
        if not _KRX[kind].search(s):
            continue
        v = 2 - i / max(1, len(S)) + (1 if re.search(r"\d", s) else 0) + (1 if re.search(r"crore|\bcr\b|MW|tonn|MTPA|%|per cent|million|lakh|square feet|\bKL\b|units", s, re.I) else 0)
        sc.append((v - (2 if _VAGUE.search(s) else 0), i, s))
    top = [x for x in sorted(sc, reverse=True)[:n] if x[0] > 0.5]
    return " ".join(s for _, _, s in sorted(top, key=lambda x: x[1]))


# ---------- sentences from the latest earnings call ----------
_CALL_BAD = re.compile(r"forward[- ]looking|disclaimer|safe harbou?r|regulation 30|question[- ]and|\boperator\b|\bmoderator\b|webcast|audio recording|registered office|\bCIN\b|"
                       r"scrip code|thank you|good (?:morning|afternoon|evening)|ladies and|risks and uncertaint|my (?:first |second |next )?question|wanted to|can you|could you|"
                       r"would you|let.s say|renewable|\bRE\b|solar|we want|\bsir\b|congratulat|you (?:have |had )?(?:also )?(?:mentioned|said|spoke|talked|told|pointed)|as you |you're saying|you are saying|if you|stake in", re.I)
_CALL = {
    "why": ([r"margin|ebitda|profitab", r"because|due to|driven by|\bled by|on account of|owing to|result(?:ed|ing) (?:from|in)|as a result|on the back of|supported by|aided by|helped",
             r"improv|expan|increas|higher|grew|grow|better|record"],
            r"product mix|business mix|value[- ]added|premium|utili[sz]ation|operating leverage|high(?:er)?[- ]margin|efficien|new product"),
    "new": ([r"new (?:product|customer|client|segment|business|geograph|market|platform|molecule|vertical|categor|program|application)s?|foray|CDMO|\bCMS\b|contract manufactur|"
             r"long[- ]term (?:contract|agreement|supply)|value[- ]added", r"revenue|sales|order|contribut|crores?|%|percent|supply|export|customer",
             r"commerciali[sz]|started|begun|secured|\bwon\b|signed|approved|scal|ramp|added|launched|commenced|growing|grew|increas"], r"\d"),
    "cap": ([r"capacit(?:y|ies)|new plant|new facility|greenfield|brownfield|production line|new unit",
             r"commission|commercial production|expan|ramp|additional|doubl|set(?:ting)? up|operational|came on",
             r"\bcrores?\b|\bcr\b|%|percent|tonn|\bMTPA?\b|\bKL\b|FY ?\d\d|quarter|million"], r"\d"),
    "util": ([r"utili[sz]ation|utili[sz]ed|running at|operating at", r"\d\s?(?:%|percent|per cent)", r"capacit|plant|facilit|block|unit \d|unit-|\bline"],
             r"current|today|quarter|now|average"),
}
CALL_NAME = {"why": "Why margins changed", "new": "New business", "cap": "Capacity", "util": "Capacity in use"}


def call_quotes(text):
    S = [s for s in _sentences(text) if 60 <= len(s) <= 360 and "?" not in s and not _CALL_BAD.search(s)]
    out, used = {}, set()
    for k, (must, bonus) in _CALL.items():
        sc = []
        for i, s in enumerate(S):
            if not all(re.search(p, s, re.I) for p in must):
                continue
            v = (2 if re.search(bonus, s, re.I) else 0) + (1 if re.search(r"\d", s) else 0) - i / max(1, len(S))
            v -= 1.5 if re.search(r"\b(hope|may|might|if|would|should|could|believe|expect|think|let's)\b", s, re.I) else 0
            v -= 1.5 if k in ("why", "new") and re.search(r"declin|decreas|lower margin|fell|drop|pressure|volatil|inflation|impacted|loss\b", s, re.I) else 0
            v -= 0.7 if re.match(r"(So|And|But|Yes|No|It|That|This|Which|Because|Again|Now)\b", s) else 0
            v -= 1 if len(s) > 280 else 0
            sc.append((v, i, s))
        for v, i, s in sorted(sc, reverse=True):
            if i not in used and v > 0:
                out[k] = s
                used.add(i)
                break
    return out


_JUNK = re.compile(r"\bHO/\d|circular|annexure|chartered accountants|limited review|common directors|meeting of the board .{0,40}commenced|(?:\b\w ){5,}", re.I)
_LEAD = re.compile(r"^(?:further|in this regard|in continuation (?:there)?to[^,]*|with reference to [^,]*|we (?:wish|would like) to inform you|this is to inform(?: you| the exchange)?)[,\s]+(?:we (?:wish|would like) to (?:inform|update)(?: you)?(?: that)?\s+|this is to inform (?:you|the exchange) that\s+|that\s+)?", re.I)


def _cut(t, n=480):
    """Shortens at a sentence end when there is one, otherwise at a word."""
    if len(t) <= n:
        return t
    i = max(t.rfind(". ", 0, n), t.rfind("; ", 0, n))
    return t[:i + 1] if i > n * 0.4 else t[:n].rsplit(" ", 1)[0] + "…"


def _tidy(t):
    """Drops legal boilerplate from a picked text and trims the usual opening phrase."""
    keep = [x for x in _sentences(t) if len(x) > 25 and not _JUNK.search(x)]
    out = " ".join(_LEAD.sub("", x, count=1) for x in keep).strip()
    return out[:1].upper() + out[1:]


def _read_docs(jobs, fn, budget, seconds):
    """Runs fn(job) for up to `budget` jobs, four at a time, and stops when time is up.
    Background threads, so one PDF that hangs can never hold up the whole update."""
    import queue
    import threading
    todo, end, done = queue.SimpleQueue(), time.time() + seconds, []
    for j in jobs[:budget]:
        todo.put(j)

    def work():
        while time.time() < end:
            try:
                j = todo.get_nowait()
            except queue.Empty:
                return
            try:
                if fn(j):
                    done.append(1)
            except Exception:
                pass
    ts = [threading.Thread(target=work, daemon=True) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(max(0.1, end + 40 - time.time()))
    return len(done)


# ---------------------------------------------------------------- 3. the page
def _load_track():
    t = _read(TRACK, None)
    if t is not None:
        return t
    import os
    repo = os.environ.get("GITHUB_REPOSITORY")
    if repo:                 # the cache was lost: take the copy published with the last page
        try:
            import requests
            r = requests.get(f"https://raw.githubusercontent.com/{repo}/gh-pages/multibagger_track.json", timeout=20)
            if r.ok:
                return r.json()
        except Exception:
            pass
    return {}


def _r(x, n=1):
    return None if x is None or not np.isfinite(x) else round(float(x), n)


def _plain(o):
    """numpy numbers and booleans -> plain Python, so the page's JSON is right."""
    if isinstance(o, dict):
        return {k: _plain(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_plain(v) for v in o]
    return o.item() if isinstance(o, np.generic) else o


def build(px, stocks, fu=None, intraday=False, demo=False, results=None, raw_filings=None):
    """Returns the page payload."""
    now = now_mkt()
    today = now.strftime("%Y-%m-%d")
    info = {s["sym"]: s for s in stocks}
    if demo:
        return {"generated": now.strftime("%d %b %Y"), "rows": [], "feed": [], "kinds": KIND, "rule": RULE, "demo": True, "notes_at": None}
    if results is None:
        # full runs refresh the figures daily; market-hours runs only when no full run has done it for 3 days
        results = refresh_results(list(info), 72 if intraday else 20)
    C = px["Close"].ffill(limit=5)
    last = C.iloc[-1]
    turn = (px["Close"] * px["Volume"]).iloc[-60:].mean() / 1e7
    R, M = RULE, {}
    for sym, d in results["s"].items():
        if sym not in info or sym + SFX not in C.columns:
            continue
        m = metrics(d, today)
        p = last.get(sym + SFX)
        if m is None or not m["sh"] or not np.isfinite(p):
            continue
        mc = p * m["sh"]
        nse_mc = ((fu or {}).get(sym) or {}).get("mc")
        if nse_mc and not 0.7 < mc / nse_mc < 1.4:      # a split or new shares not yet in the results: use NSE's market value
            mc = nse_mc
        m.update(px=p, mc=mc, pe=mc / m["n12"] if m["n12"] > 0 else None, tv=turn.get(sym + SFX))
        M[sym] = m

    st = refresh_filings(raw_filings)
    # keep an order only when it is big for the company; drop filings of stocks we do not know
    feed = []
    for u, it in st["f"].items():
        if it["s"] not in info or (it["k"] in ("deal", "cont", "cap") and _ROUTINE.search(it["t"] + " " + it.get("v", "") + " " + it.get("p", ""))
                                   and not (it["k"] == "cap" and _POWER.search(info[it["s"]].get("name") or ""))):
            continue
        text = it.get("v") or ("" if _VAGUE.search(it["t"]) else it["t"])
        am = amount(" ".join([it["t"], it.get("v", ""), it.get("p", "")])) if it["k"] in ("ord", "cap", "cont", "deal") else None
        sales = (M.get(it["s"]) or {}).get("sales")
        share = am / sales if am and sales else None
        if it["k"] == "ord" and not (share and share >= ORDER_SHARE):
            it["_need"] = not it.get("v") and "p" not in it
            if not it["_need"]:
                continue
        feed.append((u, it, text, am, share))

    def passes(m, pe=True, size=True):
        return (m["m1"] - m["m0"] >= R["margin_up"] and R["margin"][0] <= m["m1"] <= R["margin"][1] and m["m0"] > 0 and m["g"] >= R["growth"]
                and m["n12"] > 0 and m["de"] is not None and m["de"] < R["max_de"] and m["ocf"] > 0 and m["mc"] >= R["min_mcap"]
                and (m["tv"] or 0) >= R["min_turn"] and (m["mq"] is None or m["mqa"] is None or m["mq"] >= m["mqa"] - 1)
                and (not pe or m["pe"] <= R["max_pe"]) and (not size or m["mc"] <= R["max_mcap"]))

    fin = lambda s: "financial" in str(info[s].get("sector") or "").lower() or bool(_FIN.search(info[s].get("name") or ""))
    core = [s for s, m in M.items() if not fin(s) and passes(m, pe=False, size=False)]
    match = {s for s in core if passes(M[s])}

    # documents: matches first, then the newest changes of tradeable companies (only a few in market hours)
    b1, b2, secs = (12, 6, 40) if intraday else (PDF_BUDGET, CALL_BUDGET, PDF_SECONDS)
    need = [(u, it) for u, it, text, _, _ in feed if not it.get("v") and "p" not in it and u.lower().endswith(".pdf")
            and (not text or it["k"] == "ord" or len(text) < 60) and ((M.get(it["s"]) or {}).get("mc") or 0) >= R["min_mcap"]]
    rank = {"cap": 5, "prod": 4, "cont": 4, "appr": 4, "bad": 3, "deal": 1, "ord": 1}
    need.sort(key=lambda x: (x[1]["s"] in match, x[1]["s"] in core, rank[x[1]["k"]], x[1]["d"]), reverse=True)

    def read_filing(job):
        u, it = job
        try:
            t = _pdf_text(u, 6)
        except Exception:
            it["tries"] = it.get("tries", 0) + 1
            if it["tries"] >= 3:
                it["p"] = ""
            return False
        it["p"] = headline(it["k"], t)[:700]      # empty = read, nothing usable
        return bool(it["p"])
    n1 = _read_docs(need, read_filing, b1, secs)
    calls = _read(CALLS, None) or _read(SEED_TEXT, {}).get("calls") or {}
    todo = [(s, st["c"][s]) for s in sorted(core, key=lambda s: s not in match) if s in st["c"] and (calls.get(s) or {}).get("u") != st["c"][s][1]]

    def read_call(job):
        s, (d, u) = job
        try:
            calls[s] = {"d": d, "u": u, "x": call_quotes(_pdf_text(u, 45))}
            return True
        except Exception:
            return False
    n2 = _read_docs(todo, read_call, b2, secs)
    _write(CALLS, calls)
    print(f"  documents read: {n1} filings, {n2} earnings calls")
    calls = _read(CALLS, None) or _read(SEED_TEXT, {}).get("calls") or {}
    for it in st["f"].values():
        it.pop("_need", None)
    _write(FILINGS, st)

    # feed rows
    rows_f, by_sym, seen = [], {}, set()
    for u, it, text, _, _ in feed:
        s, m = it["s"], M.get(it["s"]) or {}
        full = " ".join([it["t"], it.get("v", ""), it.get("p", "")])
        am = amount(full) if it["k"] == "ord" else None
        share = am / m["sales"] if am and m.get("sales") else None
        if it["k"] == "ord" and not (share and ORDER_SHARE <= share <= 5):
            continue
        txt = (headline(it["k"], it["v"]) or it["v"][:300]) if it.get("v") else (it.get("p") or text)
        txt = _tidy(txt)
        if not txt and (it["k"] in ("deal", "cont", "ord") or it["ds"] in _OPEN) and s not in core:
            continue                       # nothing readable yet: listed once its document has been read
        key = (s, it["k"], it["d"])
        if key in seen:
            continue
        seen.add(key)
        r = {"s": s, "n": info[s].get("name"), "d": it["d"], "k": it["k"], "t": _cut(txt) or it["ds"], "u": u, "src": "NSE summary" if it.get("v") else "filing" if it.get("p") else "NSE",
             "vague": 0 if txt else 1, "mc": _r(m.get("mc"), 0), "sh": _r(share * 100, 0) if share else None,
             "up": 1 if m and m["m1"] - m["m0"] >= R["margin_up"] and m["g"] >= R["growth"] else 0, "c": 2 if s in match else 1 if s in core else 0}
        rows_f.append(r)
        by_sym.setdefault(s, []).append(r)
    rows_f.sort(key=lambda r: (r["d"], r["c"], not r["vague"]), reverse=True)

    # the list, with the date and price when each stock first passed
    tr = _load_track()
    for s in match:
        t = tr.get(s)
        if t is None or t.get("out"):
            tr[s] = {"d": today, "p": _r(M[s]["px"], 2), "old": ((t or {}).get("old") or []) + ([{k: t[k] for k in ("d", "p", "out")}] if t else [])}
    for s, t in tr.items():
        if s not in match and not t.get("out"):
            t["out"] = today
    _write(TRACK, tr)
    _write(DOCS / "multibagger_track.json", tr)
    notes = _read(NOTES, {})
    out = []
    for s in core:
        m, t = M[s], tr.get(s) if s in match else None
        cq = calls.get(s) or {}
        news = sorted(by_sym.get(s, []), key=lambda r: (r["vague"], [-ord(c) for c in r["d"]]))
        cap_new = (m["wip"] or 0) >= 10 or (m["plant2"] or 0) >= 20
        good = [r for r in news if r["k"] != "bad" and not r["vague"]]
        signs = [["Margin at its best level in the years we have", m["nh"]], ["Sales growing 15% or more a year", m["g"] >= 15],
                 ["New or unfinished capacity (plant up 20% in 2 years, or 10% under construction)", cap_new],
                 ["Margin rise is steady, not one sudden jump", not m["jump"]], ["Debt under half of equity", m["de"] < 0.5],
                 ["Price is 25 times profit or less", bool(m["pe"] and m["pe"] <= 25)], ["Announced a business change in the last 6 months", bool(good)]]
        f = (fu or {}).get(s) or {}
        out.append({"s": s, "n": info[s].get("name"), "px": _r(m["px"], 2), "mc": _r(m["mc"], 0), "pe": _r(m["pe"]), "m0": _r(m["m0"]), "m1": _r(m["m1"]), "y0": m["y0"], "q": m["q"],
                    "g": _r(m["g"], 0), "sq": _r(m["sq"], 0), "mq": _r(m["mq"]), "mqa": _r(m["mqa"]), "sales": _r(m["sales"], 0), "de": _r(m["de"], 2),
                    "wip": _r(m["wip"], 0), "plant2": _r(m["plant2"], 0), "hist": m["hist"], "qh": m["qh"],
                    "one": m["one"], "st": "jump" if m["jump"] else "high" if m["nh"] else "rec", "ok": s in match, "big": m["mc"] > R["max_mcap"], "dear": m["pe"] > R["max_pe"],
                    "signs": signs, "sc": sum(1 for _, v in signs if v), "ch": news[:6],
                    "call": {"d": cq["d"], "u": cq["u"], "x": [[CALL_NAME[k], v] for k, v in cq["x"].items()]} if cq.get("x") else None,
                    "since": t["d"] if t else None, "sp": t["p"] if t else None, "chg": _r((m["px"] / t["p"] - 1) * 100) if t and t["p"] else None,
                    "asm": f.get("asm"), "plg": f.get("plg") if (f.get("plg") or 0) >= 10 else None, "note": notes.get("stocks", {}).get(s)})
    out.sort(key=lambda r: (not r["ok"], {"high": 0, "rec": 1, "jump": 2}[r["st"]], -r["sc"], r["pe"] or 999))
    qd = pd.Series([m["q"] for m in M.values()])
    return _plain({"generated": now.strftime("%d %b %Y, %I:%M %p IST"), "today": today, "rows": out, "feed": rows_f[:1000], "kinds": KIND, "rule": R,
            "checked": len(M), "listed": len(info), "res_at": results.get("at", "")[:10], "res_fail": results.get("fail"),
            "fil_at": st.get("at", ""), "latest_q": qd.mode().iloc[0] if len(qd) else None, "latest_n": int((qd == qd.mode().iloc[0]).sum()) if len(qd) else 0,
            "notes_at": notes.get("date"), "gone": [{"s": s, "d": t["d"], "p": t["p"], "out": t["out"], "chg": _r((last.get(s + SFX, np.nan) / t["p"] - 1) * 100)}
                                                    for s, t in tr.items() if t.get("out") and t.get("p")][:60]})
