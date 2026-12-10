import json

import numpy as np
import pandas as pd

from insider.paths import DERIVED, RESULTS

OUT = RESULTS / "movers_study.json"
HIGH_GAP, MIN_VOL63 = -0.20, 0.40
YEAR, VOL_BARS, VOL_MIN = 252, 63, 40
H = 252
MORE = 1.25
GATES = {
    "none": ("no extra rule", lambda d: pd.Series(True, index=d.index)),
    "H1": ("20%+ below the 52-week high", lambda d: d["off_high"] <= -0.20), "H2": ("30%+ below the 52-week high", lambda d: d["off_high"] <= -0.30),
    "H3": ("50%+ below the 52-week high", lambda d: d["off_high"] <= -0.50),
    "V1": ("volatility 40%+ a year", lambda d: d["vol63"] >= 0.40), "V2": ("volatility 60%+", lambda d: d["vol63"] >= 0.60), "V3": ("volatility 80%+", lambda d: d["vol63"] >= 0.80),
    "HV": ("20%+ below the high and volatility 40%+ (the page rule)", lambda d: (d["off_high"] <= -0.20) & (d["vol63"] >= 0.40)),
    "HV2": ("30%+ below the high and volatility 60%+", lambda d: (d["off_high"] <= -0.30) & (d["vol63"] >= 0.60)),
    "HV3": ("50%+ below the high and volatility 80%+", lambda d: (d["off_high"] <= -0.50) & (d["vol63"] >= 0.80)),
    "S1": ("under $20M traded a day", lambda d: d["dv20"] < 2e7), "P1": ("price under $20", lambda d: d["px"] < 20),
    "C1": ("CEO or CFO among the buyers", lambda d: d["chief"]), "T1": ("above the 200-day average", lambda d: d["trend"] == "up"),
    "T2": ("below the 200-day average", lambda d: d["trend"] == "down"), "B1": ("up over the last 21 days", lambda d: d["pre21"] > 0),
    "L1": ("within 20% of the 52-week low", lambda d: d["off_low"] <= 0.20), "D1": ("50%+ below the highest close since 2016", lambda d: d["off_top"] <= -0.50),
    "HV+T1": ("page rule + above the 200-day average", lambda d: wanted(d) & (d["trend"] == "up")),
    "HV+B1": ("page rule + up over the last 21 days", lambda d: wanted(d) & (d["pre21"] > 0)),
    "HV+C1": ("page rule + CEO or CFO among the buyers", lambda d: wanted(d) & d["chief"]),
    "HV+P1": ("page rule + price under $20", lambda d: wanted(d) & (d["px"] < 20)),
}
EVERY = ("HV", "HV2", "HV3")


def shape(closes):
    c = np.asarray(closes, dtype=float)
    c = c[~np.isnan(c) & (c > 0)]
    if len(c) < 2:
        return dict(off_high=np.nan, vol63=np.nan)
    r = np.diff(np.log(c[-(VOL_BARS + 1):]))
    return dict(off_high=float(c[-1] / c[-YEAR:].max() - 1), vol63=float(r.std() * np.sqrt(YEAR)) if len(r) >= VOL_MIN else np.nan)


def wanted(d):
    if "off_high" not in d or "vol63" not in d:
        return pd.Series(True, index=d.index)
    return ((d["off_high"] <= HIGH_GAP) & (d["vol63"] >= MIN_VOL63)).fillna(False)


def features(p, ei, ci):
    n = len(ei)
    off_high, vol, top = np.full(n, np.nan), np.full(n, np.nan), np.full(n, np.nan)
    for k in range(n):
        t, j = ei[k] - 1, ci[k]
        if t < 1:
            continue
        seg = p.seg_end[:, j]
        start = int(np.argmax(seg == seg[t]))
        c = p.cf[start:t + 1, j]
        s = shape(c[-(YEAR + 1):])
        off_high[k], vol[k] = s["off_high"], s["vol63"]
        with np.errstate(invalid="ignore"):
            top[k] = c[-1] / np.nanmax(c) - 1 if len(c) else np.nan
    return off_high, vol, top


def tails(sel, p, pk, seg):
    from insider import multibagger as mb
    ei, ci, n = sel["ei"].to_numpy(), sel["col"].to_numpy(), len(p.dates)
    entry = p.o[ei, ci]
    peak = pk[H][ei, ci] / entry
    end = np.minimum(ei + H - 1, np.maximum(seg[ei, ci], ei))
    final = p.cf[np.minimum(end, n - 1), ci] / entry - 1
    d = pd.DataFrame(dict(day=p.dates[ei], peak=peak, final=final)).dropna()
    r = {}
    for lab, a, b in (("prim", mb.PRIMARY[0], mb.PRIMARY[1]), ("hold", "2022-01-01", mb.LAST_ENTRY[H])):
        y = d[(d["day"] >= a) & (d["day"] <= b)]
        if len(y) < 30:
            r[f"m_{lab}"] = int(len(y))
            continue
        r.update({f"m_{lab}": int(len(y)), f"up50_{lab}": float((y["peak"] >= 1.5).mean()), f"x2_{lab}": float((y["peak"] >= 2).mean()),
                  f"down30_{lab}": float((y["final"] <= -0.3).mean()), f"down50_{lab}": float((y["final"] <= -0.5).mean()),
                  f"end_{lab}": float(y["final"].median()), f"avg_{lab}": float(y["final"].clip(upper=20).mean())})
    return r


def every(ev):
    from insider import best
    return pd.concat([best.one_per_stock(g[best.eligible(g) & best.calm(g)]) for _, g in ev.groupby("list_date")])


def study():
    from insider import best, multibagger as mb, splits, toplist
    from insider.panel import Panel
    p = Panel()
    hist = splits.History(p.c, p.cr)
    seg = mb.segments(p, False)
    pk = mb.peaks(p, seg, (H,))
    a = toplist.score(pd.read_parquet(DERIVED / "events_attached.parquet"))
    ev = best.candidates(a, p)
    chief = a.assign(chief=a["any_ceo"].astype(bool) | a["any_cfo"].astype(bool))[["ticker", "filing_date", "chief"]].rename(columns={"filing_date": "filed"})
    ev = ev.merge(chief.drop_duplicates(["ticker", "filed"]), on=["ticker", "filed"], how="left")
    ev["chief"] = ev["chief"].fillna(False).astype(bool)
    ei, ci = ev["ei"].to_numpy(), ev["col"].to_numpy()
    ev["off_high"], ev["vol63"], ev["off_top"] = features(p, ei, ci)
    ev = ev[~hist.had(ei, ci, "any", None)]
    rows = []

    def add(order, key, label, sel):
        r = dict(order=order, gate=key, label=label, **best.measure(sel, best.HOLD), **tails(sel, p, pk, seg))
        rows.append(r)
    for order, rule in (("Fresh", best.FRESH), ("Best", best.CALM)):
        for key, (label, f) in GATES.items():
            add(order, key, label, best.picks(ev[f(ev).fillna(False).astype(bool)], rule, best.SIZE))
    for order, rule in (("Fresh, $0.50-$10", best.LOW_FRESH), ("Best, $0.50-$10", best.LOW_CALM)):
        for key in ("none", "HV"):
            label, f = GATES[key]
            add(order, key, label, best.picks(ev[f(ev).fillna(False).astype(bool)], rule, best.SIZE))
    for key in EVERY:
        label, f = GATES[key]
        add("every eligible purchase", key, label, every(ev[f(ev).fillna(False).astype(bool)]))
    add("every eligible purchase", "none", GATES["none"][0], every(ev))
    t = pd.DataFrame(rows)
    ref = t[t["gate"] == "none"].set_index("order")
    t["more_movers"] = [bool(g != "none" and all(pd.notna(r.get(f"up50_{w}")) and r[f"up50_{w}"] >= MORE * ref.at[o, f"up50_{w}"] for w in ("prim", "hold")))
                        for o, g, r in zip(t["order"], t["gate"], t.to_dict("records"))]
    doc = dict(high_gap=HIGH_GAP, min_vol=MIN_VOL63, days=H, trials=int((t["gate"] != "none").sum()), more=int(t["more_movers"].sum()), passes=int(t["passes"].sum()),
               rows=json.loads(t.to_json(orient="records")))
    OUT.write_text(json.dumps(doc, indent=1))
    return doc


def meta():
    if not OUT.exists():
        return dict(high_gap=HIGH_GAP, min_vol=MIN_VOL63)
    j = json.loads(OUT.read_text())
    pick = lambda order, gate: next((r for r in j["rows"] if r["order"] == order and r["gate"] == gate), None)
    return dict(high_gap=j["high_gap"], min_vol=j["min_vol"], days=j["days"], trials=j["trials"], more=j["more"], passes=j["passes"],
                fresh=pick("Fresh", "HV"), best=pick("Best", "HV"), fresh_low=pick("Fresh, $0.50-$10", "HV"), best_low=pick("Best, $0.50-$10", "HV"),
                fresh_plain=pick("Fresh", "none"), best_plain=pick("Best", "none"), fresh_low_plain=pick("Fresh, $0.50-$10", "none"),
                best_low_plain=pick("Best, $0.50-$10", "none"))


if __name__ == "__main__":
    pd.set_option("display.width", 340)
    pd.set_option("display.max_rows", 200)
    d = study()
    t = pd.DataFrame(d["rows"])
    cols = ["order", "gate", "n_prim", "n_hold", "net_prim", "net_hold", "median_prim", "median_hold", "t_prim", "t_hold", "m_prim", "m_hold", "up50_prim", "up50_hold",
            "x2_prim", "x2_hold", "down30_prim", "down30_hold", "down50_prim", "down50_hold", "end_prim", "end_hold", "avg_prim", "avg_hold", "more_movers", "passes"]
    print(t[cols].to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    print("trials", d["trials"], "more movers", d["more"], "pass", d["passes"])
