"""Daily/weekly pipeline.

  python run.py                 # daily: prices, technicals, RRG, news
  python run.py --fundamentals  # also refresh fundamentals (run weekly)
  python run.py --demo          # offline test with synthetic data
  python run.py --market us     # US market (pages go to docs/us/); India is the default
"""
import os
import sys
# the market must be known before src.config is imported, because every module reads it from there
for _i, _a in enumerate(sys.argv):
    if _a == "--market" and _i + 1 < len(sys.argv):
        os.environ["MARKET"] = sys.argv[_i + 1]
    elif _a.startswith("--market="):
        os.environ["MARKET"] = _a.split("=", 1)[1]
import argparse
from datetime import datetime, timedelta, timezone
import math
import sys
import time

import pandas as pd

from src import (analytics, backtest, backtest_page, dashboard, earnings, fib, levels, levels_page, profiles, pwa,
                 screener_page, series, setups, setups_page, signals, strength, watchlist_page, zones, zones_page)
import json
from src.config import BENCHMARK, DATA, DOCS, INDIA, MARKET, MARKETS, MKT, NEWS_TOP_MOVERS
from src.config import SFX, TZ_LABEL, WEEK_END, now_mkt


def clean(o):
    """Replace NaN/inf with None so the JSON is valid."""
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items()}
    if isinstance(o, list):
        return [clean(v) for v in o]
    if isinstance(o, float) and (math.isnan(o) or math.isinf(o)):
        return None
    return o


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fundamentals", action="store_true", help="refresh stale fundamentals")
    ap.add_argument("--max-fund", type=int, default=None, help="cap fundamentals calls this run")
    ap.add_argument("--no-news", action="store_true")
    ap.add_argument("--demo", action="store_true", help="synthetic data, no internet needed")
    ap.add_argument("--backtest", action="store_true", help="rerun the weekly zone backtest (slow, weekly)")
    ap.add_argument("--buy-backtest", action="store_true", help="backtest the Buy criteria from 2020 (downloads ~7 years of daily prices)")
    ap.add_argument("--intraday", action="store_true", help="market-hours refresh: today's prices only, cached history")
    ap.add_argument("--market", default=MARKET, choices=sorted(MARKETS), help="which market to build (default: in)")
    a = ap.parse_args()
    t0 = time.time()
    print(f"market: {MKT['name']} ({MARKET}), benchmark {BENCHMARK}, pages -> {DOCS}")
    DOCS.mkdir(parents=True, exist_ok=True)

    if a.demo:
        from src.demo import make_demo
        universe, px, fund, news, mover_news = make_demo(BENCHMARK)
    else:
        from src import fundamentals, news as newsmod, prices
        if INDIA:
            from src import universe as uni
        else:
            from src import universe_us as uni
        fund = fundamentals.load()
        print("1/5 universe")
        universe = uni.build_universe(fund) if INDIA else uni.build_universe(fund, reuse=a.intraday)
        print(f"  {len(universe)} stocks, {universe['sector'].nunique()} sectors")

        print("2/5 prices")
        if a.intraday:
            px = prices.fetch_intraday(universe["ticker"].tolist(), BENCHMARK)
        else:
            px = prices.fetch_prices(universe["ticker"].tolist(), BENCHMARK)
        close, volume = px["Close"], px["Volume"]
        if BENCHMARK not in close.columns:
            sys.exit("Benchmark prices missing; Yahoo may be down. Try again later.")

        if a.fundamentals and not a.intraday:
            print("3/5 fundamentals")
            # liquid names first, so the useful ones are done if we hit limits
            tv = (close * volume).rolling(20).mean().iloc[-1].sort_values(ascending=False)
            order = [t[:-3] for t in tv.index if t.endswith(SFX)]
            order += [s for s in universe["symbol"] if s not in set(order)]
            fund = fundamentals.refresh(order, max_calls=a.max_fund)
            universe = uni.build_universe(fund)  # re-map sectors with fresh Yahoo data
        else:
            print("3/5 fundamentals: using cache")
        news, mover_news = None, None

    close, volume = px["Close"], px["Volume"]
    print("4/5 analytics")
    sectors, stocks, bench = analytics.build_analytics(close, volume, universe, BENCHMARK)

    fmap = {}
    if fund is not None and len(fund):
        keep = ["pe", "pb", "roe", "de", "mcap_cr", "margin", "rev_g", "eps_g"]
        fmap = fund.set_index("symbol")[keep].to_dict("index")
    for s in stocks:
        s.update(fmap.get(s["sym"], {}))

    liquid_movers = sorted([s for s in stocks if s["liquid"] and s.get("r1d") is not None],
                           key=lambda s: abs(s["r1d"]), reverse=True)[:NEWS_TOP_MOVERS]
    if not a.demo:
        if a.no_news:
            news, mover_news = {}, {}
        else:
            print("5/5 news")
            news = newsmod.sector_news([s["sector"] for s in sectors])
            mover_news = newsmod.stock_news([(m["sym"], m["name"]) for m in liquid_movers])
    movers = [{"sym": m["sym"], "price": m.get("price"), "r1d": m["r1d"], "news": mover_news.get(m["sym"], [])}
              for m in liquid_movers]

    print("   zones (daily + weekly)")
    tick = universe["ticker"].tolist()
    zd, dates_d, lb_d, hd = zones.build_zones(px["Close"], px["High"], px["Low"], tick, "d", history=True, opens=px.get("Open"))
    zw, dates_w, lb_w, hw = zones.build_zones(px["Close"], px["High"], px["Low"], tick, "w", history=True, opens=px.get("Open"))
    today = now_mkt().strftime("%Y-%m-%d")
    asof = px["Close"].index[-1].strftime("%Y-%m-%d")
    partial = bool(dates_w) and dates_w[-1] > today      # this week's Friday hasn't come yet
    zrows = []
    for s in stocks:
        t = s["sym"] + SFX
        if t in zd:
            zrows.append({"sym": s["sym"], "name": s["name"], "sector": s["sector"],
                          "liquid": s["liquid"], "price": s.get("price"), "r1d": s.get("r1d"), "r1w": s.get("r1w"),
                          "r1m": s.get("r1m"), "d": zd[t], "w": zw.get(t)})
    print("   levels (daily + weekly)")
    ld = levels.build_levels(px["Close"], px["High"], px["Low"], px["Volume"], tick, "d")
    lw = levels.build_levels(px["Close"], px["High"], px["Low"], px["Volume"], tick, "w")
    print("   fibonacci, relative strength, regime, earnings")
    fibs = fib.build(px, tick, ld, lw)
    for tf, lv in (("d", ld), ("w", lw)):          # golden-pocket pullbacks become a Levels signal
        for t, f in fibs[tf].items():
            if f["status"] == "Golden pocket" or (f["status"] == "38–50%" and f["conf"]):
                row = lv.setdefault(t, {"sig": []})
                if "At Fibonacci support" not in row["sig"]:
                    row["sig"].append("At Fibonacci support")
    liq = pd.Series({s["sym"] + SFX: bool(s["liquid"]) for s in stocks})
    rs = strength.rs_rank(px["Close"].drop(columns=[BENCHMARK], errors="ignore"), liq)
    reg = strength.regime(px["Close"], BENCHMARK, liq)
    if a.demo:
        earn = {}
    elif INDIA:
        earn = earnings.fetch()
    else:
        from src import earnings_us
        earn = earnings_us.fetch()
    if a.demo:   # a few fake dates so the warning can be seen
        earn = {s["sym"]: (datetime.now() + timedelta(days=5 + i)).strftime("%Y-%m-%d") for i, s in enumerate(stocks[:40:3])}
    print(f"  market regime: {reg['state']} (score {reg['score']})")
    _ist = now_mkt()
    if a.intraday and asof == today and MKT["open"] <= (_ist.hour, _ist.minute) <= (MKT["close"][0], MKT["close"][1] + 15):   # market open: show the refresh time
        reg["live"] = now_mkt().strftime("%I:%M %p " + TZ_LABEL).lstrip("0")
    (DOCS / "regime.json").write_text(json.dumps(clean(reg)), encoding="utf-8")
    volx = {s["sym"]: s.get("vol_x") for s in stocks}
    lrows = []
    for r in zrows:
        t = r["sym"] + SFX
        if t in ld or t in lw:
            lrows.append({**{k: r[k] for k in ("sym", "name", "sector", "liquid", "price", "r1d", "r1w", "r1m")},
                          "zd": r["d"]["zone"], "zw": (r.get("w") or {}).get("zone"),
                          "vx": volx.get(r["sym"]),
                          "d": ld.get(t), "w": lw.get(t)})
    charts = {}
    for r in lrows:
        for tf in ("d", "w"):
            if r.get(tf) and "ch" in r[tf]:
                charts.setdefault(r["sym"], {})[tf] = r[tf].pop("ch")
    levels_page.render(clean({"stocks": lrows, "partial": partial, "asof": asof}), clean(charts))
    print("   trade setups (monthly + weekly + daily)")
    su, mon = setups.build(px, universe, zd, zw, ld, lw, sectors, rs, reg, earn, fibs)
    srows = []
    for s in stocks:
        t = s["sym"] + SFX
        if t in su:
            srows.append({"sym": s["sym"], "name": s["name"], "sector": s["sector"], "liquid": s["liquid"],
                          "price": s.get("price"), **su[t]})
    setups_page.render(clean({"stocks": srows, "regime": reg}))
    watchlist_page.render()
    print("   screener")
    circuit = {}
    if not a.demo and INDIA:          # NSE circuit limits; US stocks have none
        try:
            from src.nse_eod import price_bands
            circuit = price_bands()
        except Exception as e:
            print(f"  ! circuit bands not loaded: {str(e)[:80]}")
    sg = signals.build(px, tick, ld, lw, fibs, circuit)
    geo = {tf: {t: r.pop("_g") for t, r in sg[tf].items() if "_g" in r} for tf in ("d", "w")}
    ewg = {tf: {t: r.pop("_e") for t, r in sg[tf].items() if "_e" in r} for tf in ("d", "w")}
    from src import news as newsmod2
    pairs = [(s_["sym"], s_["name"]) for s_ in stocks]
    if a.demo:
        nws = newsmod2.stock_triggers(pairs, demo=True)
    elif a.no_news:
        nws = newsmod2._load()
    else:
        try:
            nws = newsmod2.stock_triggers(pairs, mover_news)
        except Exception as e:
            print(f"  ! news triggers skipped: {str(e)[:100]}")
            nws = newsmod2._load()
    for tf, rows_ in newsmod2.events(nws, tick, dates_d, dates_w).items():
        for t, r in rows_.items():
            sg[tf].setdefault(t, {}).update(r)
    # ownership alerts (NSE insider trades, pledges, bulk/block deals, surveillance, delivery)
    from src import ownership, fundamentals as fundm
    last_px = {s_["sym"]: s_.get("price") for s_ in stocks}
    try:
        if not INDIA:
            raise RuntimeError("NSE-only (insider, pledge and deal data)")
        own_al, own_ev, own_facts = ownership.build(pairs, dates_d, dates_w, last_px,
                                                    fetch=not a.demo and not a.intraday, demo=a.demo)
    except Exception as e:
        print(f"  ! ownership alerts skipped: {str(e)[:100]}")
        own_al, own_ev, own_facts = {}, {"d": {}, "w": {}}, {}
    for tf, rows_ in own_ev.items():
        for t, r in rows_.items():
            sg[tf].setdefault(t, {}).update(r)
    # fundamentals: quarterly and yearly results for every stock (India), Yahoo company info (US)
    results = None
    if a.demo:
        import random
        rnd = random.Random(5)
        nse_f = {s_["sym"]: {"sg": round(rnd.uniform(-20, 40), 1), "pg": round(rnd.uniform(-50, 80), 1),
                             "eps_ttm": round(rnd.uniform(-5, 80), 2), "npm_q": round(rnd.uniform(-5, 25), 1),
                             "res_end": "2026-06-30"} for s_ in stocks}
    elif not INDIA:
        nse_f = {}                         # US: Yahoo fundamentals only
    else:                                  # same results as the Early multibaggers tab (NSE's own feed stopped at Dec 2024)
        nse_f = {}
        try:
            from src import multibagger
            results = multibagger.refresh_results([s_["sym"] for s_ in stocks], 72 if a.intraday else 20)
            nse_f = fundm.from_results(results, stocks, own_facts)
            print(f"  fundamentals: current results for {len(nse_f)} of {len(stocks)} stocks")
        except Exception as e:
            print(f"  ! results skipped: {str(e)[:100]}")
    fu = fundm.combine(stocks, fund, nse_f, own_facts)
    if INDIA and not a.demo:               # the Fundamentals view on the first page and the small box in the pop-up
        for s_ in stocks:
            f_ = fu.get(s_["sym"]) or {}
            row_ = {k: f_.get(v) for k, v in (("pe", "pe"), ("pb", "pb"), ("roe", "roe"), ("de", "de"), ("mcap_cr", "mc"), ("margin", "npm"), ("rev_g", "sg"), ("eps_g", "pg"))}
            fmap[s_["sym"]] = {**(fmap.get(s_["sym"]) or {}), **row_}
            s_.update(row_)
    hl = {}
    try:            # halal check for the stock pop-up (NIFTY500 Shariah index + business screen)
        if not INDIA:
            raise RuntimeError("India only for now (uses the NIFTY 500 Shariah list)")
        from src import halal
        hl_lists = halal.refresh(demo=a.demo, intraday=a.intraday)
        if a.demo and not hl_lists.get("sh500"):
            n5 = [x["sym"] for x in stocks if x.get("liquid")][:300]
            hl_lists = {"n500": n5, "sh500": n5[::3], "sh50": n5[:30:3], "at": datetime.now().isoformat(timespec="seconds")}
        hl = halal.classify(stocks, fu, hl_lists)
        for sym_, h_ in hl.items():          # screener conditions
            if h_["s"] in ("ok", "unk"):
                for tf_ in ("d", "w"):
                    sg[tf_].setdefault(sym_ + SFX, {}).update({"hl_nofail": 1, **({"hl_ok": 1} if h_["s"] == "ok" else {})})
    except Exception as e:
        print(f"  ! halal check skipped: {str(e)[:120]}")
    by_rec, tp, tt_rec, pf_geo = {}, None, {}, {}
    # Buy criteria tab: weekly momentum breakouts with stop-loss and trailing stop
    from src import buy, buy_page
    try:
        by_page, by_rec, by_sc, by_frames = buy.build(px, stocks, fu, earn)
        try:            # three-touch falling trendline breakouts (weekly)
            from src import trend3
            t3_page, t3_sc, t3_geo = trend3.build(px, stocks, by_frames.get("rs"))
            by_page["t3"] = t3_page
            for t, r in t3_sc.items():
                sg["w"].setdefault(t, {}).update(r)
            for t, g in t3_geo.items():
                geo["w"].setdefault(t, []).append(g)
            print(f"  3-touch trendlines: {len(t3_page['brk'])} breakouts in 26 weeks, {len(t3_page['near'])} near the line")
        except Exception as e:
            print(f"  ! 3-touch trendlines skipped: {str(e)[:120]}")
        try:            # Minervini Trend Template (Stage 2 filter)
            from src import template
            tt_page, tt_rec, tt_sc = template.build(px, stocks, earn, {s_: (f_ or {}).get("asm") for s_, f_ in (fu or {}).items()},
                                                    live=bool(reg.get("live")) if isinstance(reg, dict) else False)
            by_page["tt"] = tt_page
            for tf in ("d", "w"):
                for t, r in tt_sc.items():
                    sg[tf].setdefault(t, {}).update(r)
            print(f"  trend template: {tt_page['n_all']} pass all 8, {len(tt_page['near'])} pass 7")
        except Exception as e:
            print(f"  ! trend template skipped: {str(e)[:120]}")
        try:            # every trade of the last 2 years, loaded by the "All past trades" tab only when opened
            ttl = (by_page.get("tt") or {}).pop("log", None) or {}
            tl = {"generated": by_page.get("generated"), "names": {x["sym"]: x["name"] for x in stocks},
                  "tt8": ttl.get("8", []), "tt7": ttl.get("7", []), "tte": ttl.get("e", []), "by": by_page.pop("log", None) or [], **{"by" + k: v for k, v in (by_page.pop("logs", None) or {}).items() if k != "60"}, "t3": (by_page.get("t3") or {}).pop("log", None) or []}
            (DOCS / "trade_log.json").write_text(json.dumps(clean(tl), separators=(",", ":")), encoding="utf-8")
            print(f"  trade log: {len(tl['tt8'])} (8/8), {len(tl['tt7'])} (7/8), {len(tl['tte'])} (stage 2 start), {len(tl['t3'])} (3-touch), {len(tl['by'])} (weekly momentum) trades")
            if by_page.get("mkt"):
                print(f"  buy criteria market filter: breadth {by_page['mkt']['now']}% ({'entries allowed' if by_page['mkt']['ok'] else 'no new entries'})")
        except Exception as e:
            print(f"  ! trade log skipped: {str(e)[:120]}")
        try:            # A-plus breakout composite (weekly); writes docs/aplus.json for its tab
            from src import aplus
            ap_ = aplus.build(px, stocks, BENCHMARK)
            print(f"  A-plus breakouts: {ap_['n']} base breakouts logged, {ap_['watch']} bases on watch")
        except Exception as e:
            print(f"  ! A-plus breakouts skipped: {str(e)[:120]}")
        try:            # CPR + Camarilla screener (weekly / monthly levels); writes docs/cpr.json for its tab
            from src import cpr
            cp_, cp_sc = cpr.build(px, stocks)
            for tf in ("d", "w"):
                for t, r in cp_sc.items():
                    sg[tf].setdefault(t, {}).update(r)
            by_page["cpr_trig"] = cp_["trig"]
            print(f"  CPR: {cp_['rows']} stocks, trades logged {cp_['n']}, {len(cp_['trig'])} new entries today")
        except Exception as e:
            print(f"  ! CPR skipped: {str(e)[:120]}")
        try:            # weekly SMC (change of character + order block); writes docs/smc.json for its tab
            from src import smc
            sm_ = smc.build(px, stocks)
            print(f"  weekly SMC: {sm_['n']} trades in 2 years, {sm_['setups']} setups waiting, {sm_['open']} open")
        except Exception as e:
            print(f"  ! weekly SMC skipped: {str(e)[:120]}")
        try:            # Schiff Pitchfork (weekly); writes docs/pitchfork.json for its tab
            from src import pitchfork
            pf_, pf_sc, pf_geo = pitchfork.build(px, stocks)
            for tf in ("d", "w"):
                for t, r in pf_sc[tf].items():
                    sg[tf].setdefault(t, {}).update(r)
            print(f"  Schiff Pitchfork: {pf_['now']} liquid stocks with a fork, at a support line {pf_['at']}, trades in 2 years {pf_['trades']}")
        except Exception as e:
            print(f"  ! Schiff Pitchfork skipped: {str(e)[:120]}")
        by_page.pop("logs", None)
        if INDIA:       # stocks that meet the Forward test's RSI rules now, for its "Forward test rules" tab
            try:
                from src import forward as fwd
                (DOCS / "rsi_backtest.json").write_bytes((DATA / "rsi_backtest.json").read_bytes())      # its "Past trades" tab
                by_page["fw"] = fwd.candidates(by_frames, px, stocks, fu, today, demo=a.demo)
                print(f"  forward test rules: {sum(not x['miss'] for x in by_page['fw']['rows'])} of {len(by_page['fw']['rows'])} breakouts pass every stock check")
            except Exception as e:
                print(f"  ! forward test rules list skipped: {str(e)[:120]}")
        buy_page.render(clean(by_page))
        for t, r in by_sc.items():
            sg["w"].setdefault(t, {}).update(r)
        print(f"  buy criteria: {len(by_page['open'])} open signals, {len(by_page['watch'])} on watch")
        from src import forward, forward_page
        try:
            fw = forward.update(by_frames, px, stocks, fu, BENCHMARK, today, full_run=not a.intraday, demo=a.demo)
            forward_page.render(clean(fw))
        except Exception as e:
            print(f"  ! forward test skipped: {str(e)[:120]}")
    except Exception as e:
        print(f"  ! buy criteria skipped: {str(e)[:120]}")
        by_rec = {}
    # TAM screener: seven scanners + strict filter, refreshed on every update
    try:
        if not INDIA:
            raise RuntimeError("India only")
        from src import tam, tam_page
        tp = tam.build(px, stocks, sectors, nws, fu, BENCHMARK, circuit=circuit, intraday=a.intraday,
                       live=reg.get("live"), demo=a.demo)
        tp = tam.track(tp, px, BENCHMARK, demo=a.demo)
        tp.pop("_plans", None)
        tam_page.render(clean(tp))
        print(f"  TAM screener: {len(tp['rows'])} names, {len(tp['strict'])} strict, action: {(tp['action'] or {}).get('sym', 'cash')}")
    except Exception as e:
        print(f"  ! TAM screener skipped: {str(e)[:150]}")
    # Early multibaggers: margins turning up + what the company says is changing
    try:
        if not INDIA:
            raise RuntimeError("India only (uses NSE company filings)")
        from src import multibagger, multibagger_page
        mb_ = multibagger.build(px, stocks, fu, intraday=a.intraday, demo=a.demo, results=results)
        multibagger_page.render(clean(mb_))
        print(f"  early multibaggers: {sum(1 for r in mb_['rows'] if r['ok'])} stocks pass, {len(mb_['feed'])} business changes listed")
    except Exception as e:
        print(f"  ! early multibaggers skipped: {str(e)[:150]}")
    # Turnarounds: companies in trouble that got a new owner, and whether the repair shows in the results
    try:
        if not INDIA:
            raise RuntimeError("India only (uses NSE shareholding reports)")
        from src import turnaround, turnaround_page
        ta_ = turnaround.build(px, stocks, intraday=a.intraday, demo=a.demo)
        turnaround_page.render(clean(ta_))
        print(f"  turnarounds: {len(ta_['rows'])} troubled companies with a new owner, repair showing in {sum(1 for r in ta_['rows'] if r['st'] == 'yes')}")
    except Exception as e:
        print(f"  ! turnarounds skipped: {str(e)[:150]}")
    # Themes tab: structural themes, their baskets, rotation and news history
    th_chips = {}
    try:
        if not INDIA:
            raise RuntimeError("India only (the theme baskets are NSE stocks)")
        from src import themes as themesmod, themes_page
        th_list = themesmod.load_themes()
        if a.demo:          # demo symbols are made up: give each theme a slice of them so the page can be checked
            syms_ = [s_["sym"] for s_ in stocks]
            th_list = [{**t, "stocks": syms_[i * 9:(i + 1) * 9]} for i, t in enumerate(th_list)]
        if a.demo:
            th_news = themesmod.update_news(th_list, demo=True)
        elif a.intraday or a.no_news:
            th_news = themesmod.load_news()
        else:
            th_news = themesmod.update_news(th_list)
        th_page, th_chips, th_sc = themesmod.build(px, stocks, BENCHMARK, th_list, {"d": zd, "w": zw},
                                                     by_rec, (tp or {}).get("rows") or [], th_news)
        themes_page.render(clean(th_page))
        for tf in ("d", "w"):
            for t, r in th_sc.items():
                sg[tf].setdefault(t, {}).update(r)
        print(f"  themes: {len(th_page['themes'])} themes, " + ", ".join(f"{x['name'].split(':')[0]} {x['state']}" for x in th_page["themes"][:4]))
    except Exception as e:
        print(f"  ! themes skipped: {str(e)[:150]}")
    for tf in ("d", "w"):
        sg[tf] = {t: r for t, r in sg[tf].items() if r}
    ser = series.build(px, tick)
    for tf in ("d", "w"):
        for t, r in ser[tf].items():
            if fu.get(t[:-3]):
                r["fu"] = fu[t[:-3]]
    secq = {x["sector"]: x.get("q_w") for x in sectors}
    scr_rows = []
    for s_ in stocks:
        t = s_["sym"] + SFX
        if t not in zd:
            continue
        u = su.get(t, {})
        scr_rows.append({"sym": s_["sym"], "name": s_["name"], "sector": s_["sector"], "liquid": bool(s_["liquid"]),
                         "price": s_.get("price"), "r1d": s_.get("r1d"), "r1m": s_.get("r1m"), "r3m": s_.get("r3m"),
                         "rs": rs.get(t), "zd": zd[t]["zone"], "zw": (zw.get(t) or {}).get("zone"),
                         "bucket": u.get("bucket"), "q": secq.get(s_["sector"]), "hi": s_.get("from_high"),
                         "es": bool(u.get("earn_soon"))})
    sg_sym = {tf: {t[:-3]: v for t, v in sg[tf].items()} for tf in ("d", "w")}
    ser_sym = {tf: {t[:-3]: v for t, v in ser[tf].items()} for tf in ("d", "w")}
    screener_page.render(clean(scr_rows), clean(sg_sym), clean(ser_sym))
    # WhatsApp / Telegram alerts (rules in the ALERTS secret or alerts.txt)
    try:
        if not INDIA:
            raise RuntimeError("India only for now")
        from src import notify
        _bp = locals().get("by_page") or {}
        notify.run(px, stocks, ld, lw, _bp, locals().get("by_rec") or {}, _bp.get("tt") or {}, intraday=a.intraday, demo=a.demo)
    except Exception as e:
        print(f"  ! alerts skipped: {str(e)[:150]}")
    pwa.write()
    print("   stock profiles")
    gen = now_mkt().strftime("%d %b %Y, %I:%M %p " + TZ_LABEL)
    profiles.write(clean(stocks), clean(sectors), clean({"d": zd, "w": zw}), clean({"d": hd, "w": hw}),
                   clean({"d": ld, "w": lw}), fmap, {"d": dates_d, "w": dates_w}, gen,
                   {"partial": partial, "asof": asof}, clean(su), clean(mon),
                   extra={"rs": rs, "earn": earn, "fib": clean(fibs), "sg": sg, "ser": clean(ser), "geo": clean(geo), "ew": clean(ewg), "nw": nws, "fu": clean(fu), "al": own_al, "by": clean(by_rec), "th": th_chips, "tt": clean(tt_rec), "hl": hl, "pf": clean(pf_geo)})
    try:
        profiles.write_long(px, tick, {"d": dates_d, "w": dates_w})
    except Exception as e:
        print(f"  ! long chart history skipped: {str(e)[:100]}")
    zones_page.render(clean({"stocks": zrows,
                             "tf": {"d": {"dates": dates_d, "lb_start": lb_d},
                                    "w": {"dates": dates_w, "lb_start": lb_w,
                                          "partial": partial, "asof": asof}}}))

    out = dashboard.render(clean({"sectors": sectors, "stocks": stocks, "bench": bench,
                                  "news": news, "movers": movers}))
    if a.backtest:
        print("   backtest (weekly, 10 years)")
        if a.demo:
            wk = {f: (px[f].resample(WEEK_END).last() if f == "Close" else
                      px[f].resample(WEEK_END).max() if f == "High" else
                      px[f].resample(WEEK_END).min() if f == "Low" else
                      px[f].resample(WEEK_END).sum()) for f in ("Close", "High", "Low", "Volume")}
        else:
            wk = backtest.download_weekly(universe["ticker"].tolist(), BENCHMARK)
        backtest_page.render(clean(backtest.run(wk, universe, BENCHMARK)))
    backtest_page.publish()
    if a.buy_backtest and not a.demo:
        print("   buy criteria backtest from 2020")
        try:
            from src import buy_backtest
            buy_backtest.run(universe["ticker"].tolist(), BENCHMARK, {s_["sym"]: s_["name"] for s_ in stocks})
        except Exception as e:
            print(f"  ! buy criteria backtest failed: {str(e)[:150]}")
    try:
        from src.nse_api import DIAG
        DIAG["_run"] = {"at": now_mkt().strftime("%Y-%m-%d %H:%M " + TZ_LABEL),
                        "mode": "intraday" if a.intraday else "full", "seconds": round(time.time() - t0)}
        (DOCS / "diag.json").write_text(json.dumps(DIAG, indent=1), encoding="utf-8")
    except Exception:
        pass
    if not INDIA:
        from src import localize
        localize.apply(DOCS)
    print(f"done in {time.time() - t0:.0f}s -> {out}")


if __name__ == "__main__":
    main()
