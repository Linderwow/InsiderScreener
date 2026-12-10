import json

import numpy as np
import pandas as pd

from insider import company, multibagger as mb
from insider.company import top
from insider.paths import DERIVED, RESULTS

OUT = RESULTS / "fivex_study.json"
HS = (504, 1260)
MAIN = 504
WINDOWS = {504: (("prim", "2017-01-01", "2021-12-31"), ("hold", "2022-01-01", "2024-10-31")),
           1260: (("prim", "2017-01-01", "2019-06-30"), ("hold", "2019-07-01", "2021-10-31"))}
FUND_WINDOWS = {504: (("prim", "2016-01-01", "2021-12-31"), ("hold", "2022-01-01", "2024-10-31")),
                1260: (("prim", "2016-01-01", "2019-06-30"), ("hold", "2019-07-01", "2021-10-31"))}
MIN_PX, MIN_VOL, LAST_LIST = 0.5, 1e5, "2024-09-30"
MIN_N, MIN_STOCKS, MIN_RATE, MIN_LIFT = 300, 50, 0.03, 2.0
EDGES = [0.5, 1.0, 2.0, 5.0, 10.0, np.inf]
TINY, SMALL, MID = 5e7, 3e8, 2e9
LEVERED = ["TQQQ", "UPRO", "SPXL", "SOXL", "TECL", "FAS", "TNA", "UDOW", "LABU", "CURE"]
EXIT_SETS = ("X1", "X42", "X8")
EXITS = {"hold": "hold 504 days", "x5": "sell at 5x", "x2": "sell at 2x", "stop": "stop 30% under the entry, else sell at 5x",
         "trail": "trailing stop 50% under the highest close"}
STOP, TRAIL = 0.7, 0.5


def cheap(d):
    return d["px"].between(0.5, 5.0)


def ran(d):
    return d["pre63"] >= 0.3


GATES = {
    "none": ("every stock in the universe", lambda d: pd.Series(True, index=d.index)),
    "X1": ("$0.50-$5", cheap), "X2": ("below $2", lambda d: d["px"] < 2), "X3": ("$5-$20", lambda d: (d["px"] > 5) & (d["px"] <= 20)),
    "X4": ("above $20", lambda d: d["px"] > 20),
    "X5": ("market cap under $50M", lambda d: d["mcap"] < TINY), "X6": ("market cap $50M-$300M", lambda d: (d["mcap"] >= TINY) & (d["mcap"] < SMALL)),
    "X7": ("market cap $300M-$2B", lambda d: (d["mcap"] >= SMALL) & (d["mcap"] < MID)), "X8": ("market cap $2B+", lambda d: d["mcap"] >= MID),
    "X9": ("a loss last year", lambda d: d["ni"] <= 0), "X10": ("profitable last year", lambda d: d["ni"] > 0),
    "X11": ("revenue up 30%+", lambda d: d["sales_g"] >= 0.3), "X12": ("revenue up 100%+", lambda d: d["sales_g"] >= 1.0),
    "X13": ("revenue under $10M", lambda d: d["sales"] < 1e7), "X14": ("market cap under 1x revenue", lambda d: (d["sales"] > 0) & (d["mcap"] < d["sales"])),
    "X15": ("market cap above 10x revenue", lambda d: (d["sales"] > 0) & (d["mcap"] > 10 * d["sales"])),
    "X16": ("under 1 year of cash", lambda d: d["runway"] < 1), "X17": ("cash flow positive or 2+ years of cash", lambda d: (d["cfo"] > 0) | (d["runway"] >= 2)),
    "X18": ("share count up 20%+", lambda d: d["dil"] >= 0.20), "X19": ("share count up at most 2%", lambda d: d["dil"] <= 0.02),
    "X20": ("cash above half of the market cap", lambda d: d["cash"] >= 0.5 * d["mcap"]), "X21": ("equity above the market cap", lambda d: d["bm"] >= 1.0),
    "X22": ("drug or biotech company by name", lambda d: d["bio"]),
    "X23": ("70%+ below the 52-week high", lambda d: d["off_high"] <= -0.7), "X24": ("within 20% of the 52-week high", lambda d: d["off_high"] >= -0.2),
    "X25": ("top fifth of 12-1 month momentum", lambda d: top(d["mom_r"], 0.8)), "X26": ("up 30%+ in 63 days", ran),
    "X27": ("volatility 80%+ a year", lambda d: d["vol63"] >= 0.8), "X28": ("volatility under 40%", lambda d: d["vol63"] < 0.4),
    "X29": ("above the 200-day average", lambda d: d["up200"] == 1),
    "X30": ("10%+ of shares short", lambda d: d["si_pct"] >= 0.10), "X31": ("20%+ of shares short", lambda d: d["si_pct"] >= 0.20),
    "X32": ("officer or director bought in the last 90 days (score 4+)", lambda d: d["ins"] == 1),
    "X33": ("under $300M, revenue up 30%+, profitable", lambda d: (d["mcap"] < SMALL) & (d["sales_g"] >= 0.3) & (d["ni"] > 0)),
    "X34": ("under $300M, revenue up 30%+, above the 200-day average", lambda d: (d["mcap"] < SMALL) & (d["sales_g"] >= 0.3) & (d["up200"] == 1)),
    "X35": ("$0.50-$5 and revenue up 30%+", lambda d: cheap(d) & (d["sales_g"] >= 0.3)),
    "X36": ("70%+ below the high and cash flow positive", lambda d: (d["off_high"] <= -0.7) & (d["cfo"] > 0)),
    "X37": ("70%+ below the high and cash above half of the market cap", lambda d: (d["off_high"] <= -0.7) & (d["cash"] >= 0.5 * d["mcap"])),
    "X38": ("20%+ short and up 30%+ in 63 days", lambda d: (d["si_pct"] >= 0.20) & ran(d)),
    "X39": ("10%+ short with an insider purchase", lambda d: (d["si_pct"] >= 0.10) & (d["ins"] == 1)),
    "X40": ("under $300M, top fifth momentum, volatility 80%+", lambda d: (d["mcap"] < SMALL) & top(d["mom_r"], 0.8) & (d["vol63"] >= 0.8)),
    "X41": ("biotech at $0.50-$5 with 2+ years of cash", lambda d: d["bio"] & cheap(d) & ((d["cfo"] > 0) | (d["runway"] >= 2))),
    "X42": ("$0.50-$5 and up 30%+ in 63 days", lambda d: cheap(d) & ran(d)),
    "X43": ("$0.50-$5, up 30%+, insider purchase", lambda d: cheap(d) & ran(d) & (d["ins"] == 1)),
    "X44": ("$0.50-$5, up 30%+, cash flow positive or 1+ year of cash", lambda d: cheap(d) & ran(d) & ((d["cfo"] > 0) | (d["runway"] >= 1))),
    "X45": ("$0.50-$5, up 30%+, share count up less than 20%", lambda d: cheap(d) & ran(d) & (d["dil"] < 0.20)),
    "X46": ("revenue up 30%+ with an insider purchase", lambda d: (d["sales_g"] >= 0.3) & (d["ins"] == 1)),
    "X47": ("under $300M, profitable, within 20% of the high", lambda d: (d["mcap"] < SMALL) & (d["ni"] > 0) & (d["off_high"] >= -0.2)),
    "X48": ("revenue up 30%+ and market cap under 2x revenue", lambda d: (d["sales_g"] >= 0.3) & (d["sales"] > 0) & (d["mcap"] < 2 * d["sales"])),
}


def build(p, hist, a):
    u = company.universe(p, hist, a, min_vol=MIN_VOL, min_px=MIN_PX, last=LAST_LIST)
    names = a.dropna(subset=["issuer_name"]).drop_duplicates("ticker", keep="last").set_index("ticker")["issuer_name"]
    u["bio"] = u["ticker"].map(names).fillna("").str.contains(mb.BIO_RE).to_numpy()
    u["band"] = pd.cut(u["px"], EDGES, right=False, labels=False)
    return u


def outcomes(u, p, pk, seg):
    ei, ci, n, iw = u["ei"].to_numpy(), u["col"].to_numpy(), len(p.dates), p.col["IWM"]
    entry = p.o[ei, ci].astype(np.float64)
    for h in HS:
        peak = pk[h][ei, ci] / entry
        end = np.minimum(ei + h - 1, np.maximum(seg[ei, ci], ei))
        final = p.cf[np.minimum(end, n - 1), ci] / entry - 1
        bench = p.cf[np.minimum(ei + h - 1, n - 1), iw] / p.o[ei, iw] - 1
        u[f"peak{h}"], u[f"end{h}"] = peak, final
        u[f"basket{h}"] = np.where(peak >= 5, 4.0, final) - bench - u["cost_q"].to_numpy()
    return u


def inside(x, a, b):
    return x[(x["entry_date"] >= a) & (x["entry_date"] <= b)]


def rates(u):
    out = {}
    for h in HS:
        for lab, a, b in WINDOWS[h]:
            y = inside(u, a, b).dropna(subset=[f"peak{h}", f"end{h}"])
            out[(h, lab)] = (y[f"peak{h}"] >= 5).groupby(y["band"]).mean()
    return out


def stat(x, h, base=None, windows=None):
    from insider.study import nw_t
    r = {}
    for lab, a, b in (windows or WINDOWS)[h]:
        y = inside(x, a, b).dropna(subset=[f"peak{h}", f"end{h}"])
        r[f"n_{lab}"] = int(len(y))
        if len(y) < 30:
            continue
        m = y["entry_date"].dt.to_period("M")
        bk = y[f"basket{h}"]
        best5 = bk.nlargest(5).index
        hit = y[f"peak{h}"] >= 5
        r.update({f"x5_{lab}": float(hit.mean()), f"x10_{lab}": float((y[f"peak{h}"] >= 10).mean()), f"x2_{lab}": float((y[f"peak{h}"] >= 2).mean()),
                  f"half_{lab}": float((y[f"end{h}"] <= -0.5).mean()), f"median_{lab}": float(y[f"end{h}"].median()),
                  f"mean_{lab}": float(y[f"end{h}"].clip(upper=20).mean()), f"basket_{lab}": float(bk.mean()),
                  f"t_{lab}": float(nw_t(bk.groupby(m).mean().values, max(1, h // 21))),
                  f"t5_{lab}": float(nw_t(bk.drop(best5).groupby(m.drop(best5)).mean().values, max(1, h // 21))),
                  f"stocks_{lab}": int(y["ticker"].nunique()), f"won5_{lab}": int(y.loc[hit, "ticker"].nunique())})
        if base is not None:
            want = float(y["band"].map(base[(h, lab)]).mean())
            r[f"same_px_{lab}"] = want
            r[f"lift_{lab}"] = float(hit.mean() / want) if want > 0 else None
    return r


def finds(r):
    return bool(all(r.get(f"n_{w}", 0) >= MIN_N and r.get(f"stocks_{w}", 0) >= MIN_STOCKS and r.get(f"x5_{w}", 0) >= MIN_RATE
                    and (r.get(f"lift_{w}") or 0) >= MIN_LIFT for w in ("prim", "hold")))


def owned(r, key="basket"):
    return bool(all((r.get(f"t_{w}") or 0) >= 3.0 and (r.get(f"t5_{w}") or 0) >= 2.0 and (r.get(f"{key}_{w}") or 0) > 0 for w in ("prim", "hold")))


def by_year(x, h=MAIN):
    y = inside(x, WINDOWS[h][0][1], WINDOWS[h][1][2]).dropna(subset=[f"peak{h}"])
    return [dict(year=int(k), n=int(len(v)), stocks=int(v["ticker"].nunique()), x5=float((v[f"peak{h}"] >= 5).mean()),
                 half=float((v[f"end{h}"] <= -0.5).mean()), median=float(v[f"end{h}"].median())) for k, v in y.groupby(y["entry_date"].dt.year)]


def held(x, level):
    if len(x) < mb.HOLD_DAYS:
        return None
    r = x[mb.HOLD_DAYS - 1:].copy()
    for k in range(1, mb.HOLD_DAYS):
        r = np.minimum(r, x[mb.HOLD_DAYS - 1 - k:len(x) - k])
    k = np.flatnonzero(r >= level)
    return int(k[0]) + mb.HOLD_DAYS - 1 if len(k) else None


def first(mask):
    k = np.flatnonzero(mask)
    return int(k[0]) if len(k) else None


def simulate(sel, p, seg, h=MAIN):
    n, iw = len(p.dates), p.col["IWM"]
    io, ic = p.o[:, iw].astype(np.float64), p.cf[:, iw].astype(np.float64)
    raw = {k: np.full(len(sel), np.nan) for k in EXITS}
    exc = {k: np.full(len(sel), np.nan) for k in EXITS}
    days = {k: np.full(len(sel), np.nan) for k in EXITS}
    for i, (e, c) in enumerate(zip(sel["ei"].to_numpy(), sel["col"].to_numpy())):
        end = int(min(e + h - 1, max(seg[e, c], e), n - 1))
        entry = float(p.o[e, c])
        if not np.isfinite(entry) or entry <= 0 or e + h - 1 > n - 1:
            continue
        cl = p.cf[e:end + 1, c].astype(np.float64) / entry
        op = p.o[e:end + 1, c].astype(np.float64) / entry
        m = len(cl)
        if not m or not np.isfinite(cl[-1]):
            continue
        k5, k2 = held(cl, 5.0), held(cl, 2.0)
        ks = first(cl <= STOP)
        kt = first(cl <= TRAIL * np.maximum.accumulate(np.maximum(cl, 1.0)))
        for name, k in (("hold", None), ("x5", k5), ("x2", k2), ("stop", ks if k5 is None or (ks is not None and ks < k5) else k5), ("trail", kt)):
            if k is None or k + 1 >= m:
                v, b, bench = cl[-1], m - 1, ic[e + m - 1] / io[e] - 1
            else:
                v = op[k + 1] if np.isfinite(op[k + 1]) and op[k + 1] > 0 else cl[k]
                b, bench = k + 1, io[e + k + 1] / io[e] - 1
            raw[name][i], exc[name][i], days[name][i] = v - 1, v - 1 - bench, b
    return raw, exc, days


def exit_rows(u, p, seg):
    from insider.study import nw_t
    rows = []
    for key in EXIT_SETS:
        sel = company.cut(u, GATES, key).reset_index(drop=True)
        raw, exc, days = simulate(sel, p, seg)
        for name, label in EXITS.items():
            r = dict(set=key, set_label=GATES[key][0], exit=name, label=label)
            d = pd.DataFrame(dict(entry_date=sel["entry_date"], raw=raw[name], net=exc[name] - sel["cost_q"].to_numpy(), days=days[name])).dropna()
            for lab, a, b in WINDOWS[MAIN]:
                y = inside(d, a, b)
                r[f"n_{lab}"] = int(len(y))
                if len(y) < 30:
                    continue
                m = y["entry_date"].dt.to_period("M")
                best5 = y["net"].nlargest(5).index
                r.update({f"net_{lab}": float(y["net"].mean()), f"raw_{lab}": float(y["raw"].mean()), f"median_{lab}": float(y["raw"].median()),
                          f"half_{lab}": float((y["raw"] <= -0.5).mean()), f"x2end_{lab}": float((y["raw"] >= 1.0).mean()), f"days_{lab}": float(y["days"].mean()),
                          f"t_{lab}": float(nw_t(y["net"].groupby(m).mean().values, MAIN // 21)),
                          f"t5_{lab}": float(nw_t(y["net"].drop(best5).groupby(m.drop(best5)).mean().values, MAIN // 21))})
            r["passes"] = owned(r, "net")
            rows.append(r)
    return rows


def levered():
    from insider import alpaca
    from insider.best import month_ends
    bars = pd.DataFrame(alpaca.daily_bars(LEVERED, "2016-01-01", str((pd.Timestamp.today() - pd.Timedelta(days=2)).date()), "all"), columns=["sym", "date", "o", "h", "l", "c", "v", "vw"])
    ev, jumps, falls = [], 0, []
    for sym, g in bars.groupby("sym"):
        g = g.sort_values("date").reset_index(drop=True)
        dates, o, c = pd.DatetimeIndex(pd.to_datetime(g["date"])), g["o"].to_numpy(float), g["c"].to_numpy(float)
        step = c[1:] / c[:-1]
        jumps += int(((step >= mb.JUMP) | (step <= 1 / mb.JUMP)).sum())
        falls.append(float((c / np.maximum.accumulate(c) - 1).min()))
        pk = {h: mb.forward(c, h) for h in HS}
        for d in month_ends(dates, "2016-01-01", LAST_LIST):
            e = int(dates.get_loc(d)) + 1
            if e >= len(c):
                continue
            row = dict(ticker=sym, entry_date=dates[e])
            for h in HS:
                done = e + h - 1 < len(c)
                row[f"peak{h}"] = pk[h][e] / o[e] if done else np.nan
                row[f"end{h}"] = c[e + h - 1] / o[e] - 1 if done else np.nan
            ev.append(row)
    ev = pd.DataFrame(ev)
    rows = []
    for h in HS:
        r = dict(h=h, funds=int(ev["ticker"].nunique()), jumps=jumps, fall_least=float(max(falls)), fall_median=float(np.median(falls)), fall_worst=float(min(falls)))
        for lab, a, b in FUND_WINDOWS[h]:
            y = inside(ev, a, b).dropna(subset=[f"peak{h}"])
            r.update({f"n_{lab}": int(len(y)), f"months_{lab}": int(y["entry_date"].dt.to_period("M").nunique()), f"x5_{lab}": float((y[f"peak{h}"] >= 5).mean()),
                      f"x2_{lab}": float((y[f"peak{h}"] >= 2).mean()), f"x10_{lab}": float((y[f"peak{h}"] >= 10).mean()),
                      f"half_{lab}": float((y[f"end{h}"] <= -0.5).mean()), f"loss_{lab}": float((y[f"end{h}"] < 0).mean()), f"median_{lab}": float(y[f"end{h}"].median())})
        rows.append(r)
    y = ev.dropna(subset=[f"peak{MAIN}"])
    years = [dict(year=int(k), n=int(len(v)), x5=float((v[f"peak{MAIN}"] >= 5).mean()), half=float((v[f"end{MAIN}"] <= -0.5).mean()), median=float(v[f"end{MAIN}"].median()))
             for k, v in y.groupby(y["entry_date"].dt.year)]
    return rows, years


def study():
    from insider import splits, toplist
    from insider.panel import Panel
    funds, fund_years = levered()
    p = Panel()
    hist = splits.History(p.c, p.cr)
    seg = mb.segments(p, False)
    pk = mb.peaks(p, seg, HS)
    a = toplist.score(pd.read_parquet(DERIVED / "events_attached.parquet"))
    u = outcomes(build(p, hist, a), p, pk, seg)
    per = u.groupby("list_date").size()
    assert per.between(3000, 9000).all(), (int(per.min()), int(per.max()))
    base = rates(u)
    rows, sets = [], {}
    for name, d in (("A", u), ("B", u[~u["split_ever"]])):
        for key, (label, _) in GATES.items():
            sel = company.cut(d, GATES, key)
            sets[(name, key)] = sel
            for h in HS:
                r = dict(universe=name, gate=key, label=label, h=h, **stat(sel, h, base))
                r["finds_5x"] = finds(r) if h == MAIN and key != "none" else False
                r["basket_passes"] = owned(r) if h == MAIN and key != "none" else False
                rows.append(r)
    t = pd.DataFrame(rows)
    ref = t[(t["universe"] == "A") & (t["gate"] == "X1") & (t["h"] == MAIN)].iloc[0]
    assert 0.03 <= ref["x5_prim"] <= 0.11 and 0.02 <= ref["x5_hold"] <= 0.09, (ref["x5_prim"], ref["x5_hold"])
    main = t[(t["h"] == MAIN) & (t["gate"] != "none")]
    found = main[main["finds_5x"]]
    lead = main[(main["universe"] == "A") & (main["n_prim"] >= MIN_N) & (main["n_hold"] >= MIN_N)].sort_values("lift_prim", ascending=False).head(3)["gate"].tolist()
    years = {k: by_year(sets[("A", k)]) for k in dict.fromkeys(["none", "X1", "X42"] + lead + found["gate"].tolist())}
    ex = exit_rows(u, p, seg)
    doc = dict(trials=int(len(t[t["gate"] != "none"]) + len(ex) + 1), profiles=int(len(main)), finds=int(main["finds_5x"].sum()),
               baskets=int(main["basket_passes"].sum()), both=int((main["finds_5x"] & main["basket_passes"]).sum()), exits_pass=int(sum(r["passes"] for r in ex)),
               lists=int(u["list_date"].nunique()), per_list=float(per.mean()), with_company=float((u["mcap"].notna() & u["ni"].notna()).mean()),
               with_revenue=float(u["sales"].notna().mean()), lead=lead, rows=json.loads(t.to_json(orient="records")), years=years, exits=ex, funds=funds,
               fund_years=fund_years)
    OUT.write_text(json.dumps(doc, indent=1))
    return doc


def meta():
    if not OUT.exists():
        return {}
    j = json.loads(OUT.read_text())
    return {k: j[k] for k in ("trials", "profiles", "finds", "baskets", "both", "exits_pass")}


if __name__ == "__main__":
    pd.set_option("display.width", 400)
    pd.set_option("display.max_rows", 500)
    d = study()
    t = pd.DataFrame(d["rows"])
    cols = ["universe", "gate", "n_prim", "n_hold", "stocks_hold", "x2_prim", "x2_hold", "x5_prim", "x5_hold", "same_px_prim", "same_px_hold", "lift_prim", "lift_hold",
            "x10_prim", "x10_hold", "half_prim", "half_hold", "median_prim", "median_hold", "basket_prim", "basket_hold", "t_prim", "t_hold", "finds_5x", "basket_passes"]
    for h in HS:
        print("days", h)
        print(t[t["h"] == h][cols].to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    print(pd.DataFrame(d["exits"]).drop(columns=["set_label", "label"]).to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    print(pd.DataFrame(d["funds"]).to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    print(pd.DataFrame(d["fund_years"]).to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    for k, v in d["years"].items():
        print(k, GATES[k][0])
        print(pd.DataFrame(v).to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    print({k: v for k, v in d.items() if k not in ("rows", "years", "exits", "funds", "fund_years")})
