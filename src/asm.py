"""NSE's ASM list (Additional Surveillance Measure: long-term, short-term, insolvency and inter-creditor lists).

Used only by the Forward test, to check a stock before it is bought. NSE publishes a daily file each evening
with the lists that apply from the next trading day, so the newest file from BEFORE the buying day is used.
The last good list is kept in data/cache/asm_list.json. GSM and ESM lists are not part of this check."""
import io
import json
from datetime import date, timedelta

import pandas as pd

from .config import CACHE
from .nse_eod import HEAD, HOSTS

PATH = CACHE / "asm_list.json"
MAX_AGE = 10                 # days; an older list is not trusted and buys wait
KINDS = {"Long_Term_Additional": "long-term", "Short_Term_Additional": "short-term",
         "Insolvency_Resolution": "insolvency", "ICA": "inter-creditor"}


def parse(raw):
    """{symbol: "long-term" / ...}. In the file 100 (or blank) means the stock is not on that list."""
    df = pd.read_csv(io.BytesIO(raw), dtype=str)
    df.columns = [str(c).strip() for c in df.columns]
    if len(df) < 1000 or "Symbol" not in df:
        raise ValueError("unexpected file")
    out = {}
    for key, name in KINDS.items():
        col = next((c for c in df.columns if (c == key if key == "ICA" else c.startswith(key))), None)
        if col is None:
            raise ValueError(f"column {key} missing")
        v = pd.to_numeric(df[col].str.strip(), errors="coerce")
        for s in df["Symbol"].str.strip()[v.notna() & (v != 100)]:
            out[s] = f"{out[s]}, {name}" if s in out else name
    if not 20 <= len(out) <= 1500:       # the lists have held about 100 to 500 stocks; anything else is a broken file
        raise ValueError(f"{len(out)} stocks on the list")
    return out


_seen = {}


def current(today, get=None):
    """As _current, but asked only once per run (the Buy criteria page and the Forward test both need it)."""
    if get is not None:
        return _current(today, get)
    if today[:10] not in _seen:
        _seen[today[:10]] = _current(today)
    return _seen[today[:10]]


def _current(today, get=None):
    """{"date": file date, "syms": {symbol: list name}} for buying on `today`, or None when no recent list exists."""
    day = date.fromisoformat(today[:10])
    try:
        have = json.loads(PATH.read_text(encoding="utf-8"))
        if not have["date"] < day.isoformat():
            have = None
    except Exception:
        have = None
    if get is None:
        import requests
        ses = requests.Session()
        ses.headers.update(HEAD)
        get = lambda url: ses.get(url, timeout=15)
    errors = 0
    for back in range(1, MAX_AGE + 1):
        d = day - timedelta(days=back)
        if have and d.isoformat() <= have["date"]:
            break
        for name in ("REG1_IND", "REG_IND"):
            if errors >= 3:
                break
            try:
                r = get(f"{HOSTS[0]}/content/cm/{name}{d:%d%m%y}.csv")
                if r.status_code == 404:
                    continue
                if r.status_code != 200:
                    raise ValueError(f"NSE answered {r.status_code}")
                syms = parse(r.content)
            except Exception as e:
                errors += 1
                print(f"  ! ASM list {d}: {str(e)[:80]}")
                continue
            have = {"date": d.isoformat(), "syms": syms}
            try:
                PATH.parent.mkdir(parents=True, exist_ok=True)
                PATH.write_text(json.dumps(have), encoding="utf-8")
            except Exception:
                pass
            break
        else:
            continue
        break
    if not have or (day - date.fromisoformat(have["date"])).days > MAX_AGE:
        print("  ! no recent ASM list, so the RSI rules do not buy in this run")
        return None
    print(f"  ASM list of {have['date']}, {len(have['syms'])} stocks")
    return have
