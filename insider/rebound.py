import json

import numpy as np
import pandas as pd

from insider import multibagger as mb
from insider import splits, toplist
from insider.paths import DERIVED, RESULTS

OUT = RESULTS / "rebound_study.json"
LOWS = {"all-time": (None, 252), "3-year": (756, 504), "1-year": (252, 252)}
TRIGGERS = {
    "A": "within 15% of the low at a month-end", "B": "first close 30%+ above the low within 21 bars", "C": "first close 50%+ above the low within 63 bars",
    "D": "first close above the 50-day average within 63 bars", "E": "first close above the 200-day average within 252 bars",
    "F": "first close at 2 times the low within 126 bars",
}
RULES = {"B": (1.3, 21), "C": (1.5, 63), "F": (2.0, 126)}
AVERAGES = {"D": (50, 40, 63), "E": (200, 150, 252)}
NEAR, NEAR_AGE, GAP = 0.15, 63, 126
DEEP, MID, CAPIT, CAPIT_BARS = -0.9, -0.7, -0.5, 63
CORE_BAND, LIQUID, THIN, BIG_HIGH, SLOW, SURGE, INSIDER_DAYS = (0.5, 5.0), 5e6, 1e6, 20.0, 252, 2.0, 90
NAMED = ("IOVA", "KC", "FLNA", "JMIA")
MIN_N, MIN_RATE, TIMES_BASE, TIMES_BAND = 300, 0.03, 2.0, 1.5
LEVERS = {
    "fell 90%+ from the high": lambda d: d["depth"] <= DEEP, "fell 70-90% from the high": lambda d: (d["depth"] > DEEP) & (d["depth"] <= MID),
    "fell 50%+ in the last 63 bars": lambda d: d["capit"] <= CAPIT, "no reverse split": lambda d: ~d["rev"], "reverse split": lambda d: d["rev"],
    "price $0.50-$2": lambda d: d["px"] < 2, "price $2-$5": lambda d: (d["px"] >= 2) & (d["px"] < 5), "price $5+": lambda d: d["px"] >= 5,
    "$5M+ traded a day": lambda d: d["dv20"] >= LIQUID, "under $1M traded a day": lambda d: d["dv20"] < THIN,
    "officer or director bought in 90 days": lambda d: d["insider"], "dollar volume doubled": lambda d: d["surge"] >= SURGE,
    "market above its 200-day average": lambda d: d["mkt_up"], "market below its 200-day average": lambda d: ~d["mkt_up"],
    "former high $20+": lambda d: d["high"] >= BIG_HIGH, "fall took 252+ bars": lambda d: d["fall_bars"] >= SLOW,
}
COMBOS = {
    "R1": ("B", ()), "R2": ("C", ()), "R3": ("D", ()), "R4": ("E", ()), "R5": ("F", ()), "R6": ("A", ()),
    "R7": ("B", ("fell 50%+ in the last 63 bars",)), "R8": ("B", ("$5M+ traded a day",)), "R9": ("B", ("officer or director bought in 90 days",)),
    "R10": ("E", ("$5M+ traded a day",)), "R11": ("B", ("former high $20+",)), "R12": ("E", ("former high $20+",)),
}


def low_index(x, window, need):
    s = pd.Series(x)
    floor = s.cummin() if window is None else s.rolling(window, min_periods=need).min()
    low = (x <= floor.to_numpy()) & (np.arange(len(x)) >= need - 1)
    return np.maximum.accumulate(np.where(low, np.arange(len(x)), -1))


def first_in_episode(cond, li):
    cnt = np.cumsum(cond)
    return cond & (cnt - cnt[np.maximum(li, 0)] == 1)


def spaced(idx, gap=GAP):
    keep, last = [], -10 ** 9
    for t in idx:
        if t - last >= gap:
            keep.append(t)
            last = t
    return keep


def segment_events(x, avg, month_end):
    n = len(x)
    idx = np.arange(n)
    top = np.maximum.accumulate(x)
    top_idx = np.maximum.accumulate(np.where(x >= top, idx, 0))
    out = []
    for name, (window, need) in LOWS.items():
        li = low_index(x, window, need)
        has = li >= 0
        if not has.any():
            continue
        at = np.maximum(li, 0)
        low, since = x[at], idx - at
        live = has & (since >= 1)
        hits = {"A": np.flatnonzero(has & month_end & (since <= NEAR_AGE) & (x <= (1 + NEAR) * low))}
        for k, (mult, age) in RULES.items():
            hits[k] = np.flatnonzero(first_in_episode(live & (since <= age) & (x >= mult * low), li))
        for k, (_, _, age) in AVERAGES.items():
            with np.errstate(invalid="ignore"):
                hits[k] = np.flatnonzero(first_in_episode(live & (since <= age) & (x > avg[k]), li))
        for k, where in hits.items():
            for t in spaced(where):
                a = at[t]
                out.append((k, name, t, a, low[t], low[t] / top[a] - 1, a - top_idx[a], low[t] / x[a - CAPIT_BARS] - 1 if a >= CAPIT_BARS else np.nan, top[a]))
    return out


def find(p, seg):
    from insider.best import month_ends
    from insider.panel import rolling_mean_prev
    avgs = {k: rolling_mean_prev(p.cf, n, m) for k, (n, m, _) in AVERAGES.items()}
    ends = np.zeros(len(p.dates), dtype=bool)
    ends[[int(p.dates.get_loc(d)) for d in month_ends(p.dates, "2016-01-01", str(p.dates[-1].date()))]] = True
    rows = []
    for j in range(p.cf.shape[1]):
        col, last = seg[:, j], -1
        for b in np.unique(col[col >= 0]):
            a = last + 1
            last = b
            v = np.flatnonzero(~np.isnan(p.c[a:b + 1, j]))
            if len(v) == 0:
                continue
            a += v[0]
            if b - a + 1 < 252:
                continue
            x = p.cf[a:b + 1, j].astype(np.float64)
            for k, name, t, li, low, depth, fall, capit, high in segment_events(x, {m: avgs[m][a:b + 1, j] for m in avgs}, ends[a:b + 1]):
                rows.append((j, k, name, a + t, a + li, low, depth, fall, capit, high))
    return pd.DataFrame(rows, columns=["col", "trig", "low_type", "t", "low_t", "low_px", "depth", "fall_bars", "capit", "high"])


def describe(ev, p, H, bought):
    n = len(p.dates)
    ev = ev.copy()
    t, ci = ev["t"].to_numpy(), ev["col"].to_numpy()
    ei = t + 1
    at = np.minimum(ei, n - 1)
    ev["ei"], ev["filing_date"], ev["ticker"] = ei, p.dates[t], np.array(p.syms)[ci]
    ev["low_date"] = p.dates[ev["low_t"].to_numpy()]
    ev["cell"], ev["prev_px"] = p.cell[at, ci], p.crf[t, ci]
    ev["rev"], ev["split"] = H.had(ei, ci, "reverse"), H.had(ei, ci, "any")
    with np.errstate(invalid="ignore", divide="ignore"):
        ev["surge"] = p.dv20[at, ci] / p.dv20[np.maximum(at - 63, 0), ci]
    iwm = p.cf[:, p.col["IWM"]]
    from insider.panel import rolling_mean_prev
    avg = rolling_mean_prev(iwm[:, None], 200, 150)[:, 0]
    ev["mkt_up"] = iwm[t] > avg[t]
    day = np.timedelta64(INSIDER_DAYS, "D")
    flag = np.zeros(len(ev), dtype=bool)
    for i, (s, d) in enumerate(zip(ev["ticker"], ev["filing_date"].to_numpy())):
        f = bought.get(s)
        if f is not None:
            k = np.searchsorted(f, d, side="right") - 1
            flag[i] = k >= 0 and d - f[k] <= day
    ev["insider"] = flag
    return ev


def band_rates(u, h=mb.MAIN):
    out = {}
    for lab, a, b in (("prim", mb.PRIMARY[0], mb.PRIMARY[1]), ("hold", "2022-01-01", mb.LAST_ENTRY[h])):
        y = u[(u["entry_date"] >= a) & (u["entry_date"] <= b)].dropna(subset=[f"peak{h}", f"end{h}"])
        out[lab] = {k: float((y.loc[(y["px"] >= lo) & (y["px"] < hi), f"peak{h}"] >= 5).mean()) for k, (lo, hi) in mb.BANDS.items()}
    return out


def matched(x, rates, h=mb.MAIN):
    out = {}
    for lab, a, b in (("prim", mb.PRIMARY[0], mb.PRIMARY[1]), ("hold", "2022-01-01", mb.LAST_ENTRY[h])):
        y = x[(x["entry_date"] >= a) & (x["entry_date"] <= b)].dropna(subset=[f"peak{h}", f"end{h}"])
        if len(y) == 0:
            out[f"band_{lab}"] = None
            continue
        share = {k: float(((y["px"] >= lo) & (y["px"] < hi)).mean()) for k, (lo, hi) in mb.BANDS.items()}
        out[f"band_{lab}"] = float(sum(share[k] * rates[lab][k] for k in share if share[k] > 0))
    return out


def judge(r, base):
    ok = min(r.get("n_prim", 0), r.get("n_hold", 0)) >= MIN_N
    for w in ("prim", "hold"):
        x5, band = r.get(f"x5_{w}"), r.get(f"band_{w}")
        ok = ok and x5 is not None and band is not None and x5 >= MIN_RATE and x5 >= TIMES_BASE * base[f"x5_{w}"] and x5 >= TIMES_BAND * band
    basket = bool(r.get("t_prim", 0) >= 3.0 and r.get("t_hold", 0) >= 3.0 and r.get("basket_prim", 0) > 0 and r.get("basket_hold", 0) > 0
                  and r.get("t5_prim", 0) >= 2.0 and r.get("t5_hold", 0) >= 2.0)
    return dict(finds_5x=bool(ok), basket_passes=basket)


def core(d):
    return (d["low_type"] == "all-time") & (d["depth"] <= DEEP) & ~d["rev"] & d["px"].between(*CORE_BAND)


def combo(d, name):
    trig, extra = COMBOS[name]
    m = core(d) & (d["trig"] == trig)
    for k in extra:
        m &= LEVERS[k](d)
    return d[m]


def combo_label(name):
    trig, extra = COMBOS[name]
    return "all-time low, fell 90%+, no reverse split, $0.50-$5, " + TRIGGERS[trig] + "".join(", " + k for k in extra)


def study():
    from insider.panel import Panel
    from insider.run_study import quoted_cost
    from insider.study import valid
    p = Panel()
    H = splits.History(p.c, p.cr)
    seg = mb.segments(p, False)
    pk = mb.peaks(p, seg)
    a = valid(toplist.score(pd.read_parquet(DERIVED / "events_attached.parquet")))
    a = a[~a["only_10pct"].astype(bool)]
    bought = {s: np.sort(g.to_numpy().astype("datetime64[ns]")) for s, g in a.groupby("ticker")["filing_date"]}
    raw = describe(find(p, seg), p, H, bought)
    ev = raw[(raw["ei"] < len(p.dates)) & (raw["cell"] >= 0)].copy()
    ev["cost_q"] = quoted_cost(ev)
    ev = mb.outcomes(ev, p, pk, seg)
    u = mb.outcomes(mb.universe(p), p, pk, seg)
    rates = band_rates(u)
    base = mb.stat(u[u["px"].between(*CORE_BAND)], mb.MAIN)
    rows = [dict(kind="base", rule="base", label="every stock at month-end, $0.50-$5", **base)]

    def add(kind, rule, label, sub):
        r = dict(kind=kind, rule=rule, label=label, **mb.stat(sub, mb.MAIN), **matched(sub, rates))
        r.update(judge(r, base))
        s = mb.stat(sub, 252)
        r.update({f"{k}_252": s.get(k) for k in ("n_prim", "x5_prim", "n_hold", "x5_hold", "median_hold")})
        rows.append(r)
    for trig in TRIGGERS:
        for low in LOWS:
            add("plain", f"{trig} {low}", f"{low} low, {TRIGGERS[trig]}", ev[(ev["trig"] == trig) & (ev["low_type"] == low)])
    alltime = ev[ev["low_type"] == "all-time"]
    for trig in TRIGGERS:
        d = alltime[alltime["trig"] == trig]
        for name, f in LEVERS.items():
            add("lever", f"{trig} + {name}", f"all-time low, {TRIGGERS[trig]}, {name}", d[f(d).fillna(False).astype(bool)])
    sets = {k: combo(ev, k) for k in COMBOS}
    for k, d in sets.items():
        add("combo", k, combo_label(k), d)
    t = pd.DataFrame(rows)
    cand = t[(t["kind"] == "combo") & (t["n_prim"] >= MIN_N)].sort_values("x5_prim", ascending=False)
    shown = cand["rule"].iloc[0] if len(cand) else None
    n = len(p.dates)
    named = []
    for s in NAMED:
        d = raw[(raw["ticker"] == s) & (raw["low_type"] == "all-time")].sort_values("t")
        for r in d.itertuples():
            e = min(r.ei, n - 1)
            entry = float(p.o[e, r.col]) if r.ei < n else None
            peak = float(pk[mb.MAIN][e, r.col] / entry) if entry else None
            named.append(dict(ticker=s, trig=r.trig, date=str(r.filing_date.date()), low_date=str(r.low_date.date()), low_px=float(r.low_px), px=float(r.prev_px),
                              depth=float(r.depth), entry=entry, peak=peak, core=bool(r.depth <= DEEP and not r.rev and CORE_BAND[0] <= r.prev_px <= CORE_BAND[1])))
    today = []
    if shown:
        trig, extra = COMBOS[shown]
        d = raw[(raw["t"] >= n - 1 - 30) & (raw["low_type"] == "all-time") & (raw["trig"] == trig)].copy()
        d["px"], d["dv20"] = d["prev_px"], p.dv20[np.minimum(d["ei"].to_numpy(), n - 1), d["col"].to_numpy()]
        m = (d["depth"] <= DEEP) & ~d["rev"] & d["px"].between(*CORE_BAND) & (d["dv20"] >= mb.MIN_VOL)
        for k in extra:
            m &= LEVERS[k](d)
        today = [dict(ticker=r.ticker, date=str(r.filing_date.date()), px=float(r.px), low_px=float(r.low_px), low_date=str(r.low_date.date()), depth=float(r.depth),
                      high=float(r.high), dv20=float(r.dv20), insider=bool(r.insider)) for r in d[m].sort_values("t", ascending=False).itertuples()]
    doc = dict(main=mb.MAIN, shown=shown, trials=int((t["kind"] != "base").sum()), found=int(t["finds_5x"].fillna(False).sum()), baskets=int(t["basket_passes"].fillna(False).sum()),
               band_rates=rates, years=mb.by_year(sets[shown]) if shown else [], named=named, today=today, last_bar=str(p.dates[-1].date()),
               rows=json.loads(t.to_json(orient="records")))
    OUT.write_text(json.dumps(doc, indent=1))
    return doc


if __name__ == "__main__":
    pd.set_option("display.width", 340)
    pd.set_option("display.max_rows", 400)
    pd.set_option("display.max_colwidth", 90)
    d = study()
    t = pd.DataFrame(d["rows"])
    cols = ["rule", "n_prim", "n_hold", "x5_prim", "x5_hold", "band_prim", "band_hold", "x10_prim", "x10_hold", "x2_hold", "half_prim", "half_hold", "median_prim", "median_hold",
            "basket_prim", "basket_hold", "t_prim", "t_hold", "x5_hold_252", "n_hold_252", "finds_5x", "basket_passes"]
    for kind in ("base", "plain", "lever", "combo"):
        print(t[t["kind"] == kind][cols].to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    print("trials", d["trials"], "find 5x", d["found"], "baskets", d["baskets"], "shown", d["shown"], "band rates", d["band_rates"])
    print(pd.DataFrame(d["years"]).to_string(index=False))
    print(pd.DataFrame(d["named"]).to_string(index=False))
    print(pd.DataFrame(d["today"]).to_string(index=False))
