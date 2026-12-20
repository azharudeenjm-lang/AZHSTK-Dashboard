"""Upcoming US earnings dates from Nasdaq's earnings calendar (best effort).

One call per weekday for the next three weeks. If Nasdaq refuses, the last good
list in the cache is used; if there is none, earnings warnings are left out.
"""
import json
import time
from datetime import datetime, timedelta

import requests

from .config import CACHE, EARNINGS_WARN_DAYS
from .universe_us import HEAD, _sym

URL = "https://api.nasdaq.com/api/calendar/earnings?date={d}"
PATH = CACHE / "earnings.json"


def fetch(days=None):
    """Returns {symbol: 'YYYY-MM-DD'} of the next earnings date, or {}."""
    days = days or max(21, EARNINGS_WARN_DAYS + 7)
    out, ok = {}, 0
    today = datetime.now().date()
    for k in range(days):
        d = today + timedelta(days=k)
        if d.weekday() >= 5:
            continue
        try:
            r = requests.get(URL.format(d=d.isoformat()), headers=HEAD, timeout=15)
            rows = (((r.json() or {}).get("data") or {}).get("rows") or []) if r.ok else []
            ok += r.ok
            for x in rows:
                s = _sym(x.get("symbol"))
                if s and s not in out:
                    out[s] = d.isoformat()
        except Exception as e:
            print(f"  ! earnings {d}: {str(e)[:60]}")
            if not ok:                     # unreachable from this server: don't wait on every day
                break
        time.sleep(0.5)
    if out:
        CACHE.mkdir(parents=True, exist_ok=True)
        PATH.write_text(json.dumps({"fetched": datetime.now().isoformat(), "dates": out}))
        print(f"  earnings: {len(out)} upcoming US earnings dates")
        return out
    try:                       # Yahoo's screener (fetched with the stock list) carries the next earnings date
        ys = json.loads((CACHE / "yahoo_screen.json").read_text())
        t, end = today.isoformat(), (today + timedelta(days=days)).isoformat()
        out = {s: v["earn"] for s, v in ys.items() if v.get("earn") and t <= v["earn"] <= end}
        if out:
            print(f"  earnings: {len(out)} upcoming dates from Yahoo (Nasdaq calendar not reachable)")
            return out
    except Exception:
        pass
    print(f"  earnings: Nasdaq gave nothing ({ok} answers); using cache if any")
    if PATH.exists():
        cached = json.loads(PATH.read_text())
        t = today.isoformat()
        return {k: v for k, v in cached.get("dates", {}).items() if v >= t}
    return {}
