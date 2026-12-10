import json

import numpy as np
import pandas as pd

from insider.panel import Panel
from insider.paths import DERIVED, RESULTS
from insider.study import HOLDOUT, PRIMARY, stats, window

OUT = RESULTS / "lows_study.json"
HORIZONS = (21, 63, 252)
MIN_BARS = 504


def low_features(col, ei, c, cf, seg_end):
    n = len(col)
    atl_gap, off_high, bars = np.full(n, np.nan), np.full(n, np.nan), np.zeros(n, dtype=int)
    for k in range(n):
        j, prev = col[k], ei[k] - 1
        if prev < 1:
            continue
        seg = seg_end[:, j]
        start = int(np.argmax(seg == seg[prev]))
        hist = c[start:prev + 1, j]
        ok = ~np.isnan(hist)
        bars[k] = int(ok.sum())
        px = cf[prev, j]
        if bars[k] == 0 or np.isnan(px):
            continue
        atl_gap[k] = px / np.nanmin(hist) - 1
        off_high[k] = px / np.nanmax(hist[-252:]) - 1
    return atl_gap, off_high, bars


def attach_lows(a, p):
    g, h, b = low_features(a["col"].to_numpy(), a["ei"].to_numpy(), p.c, p.cf, p.seg_end)
    return a.assign(atl_gap=g, off_high=h, hist_bars=b)


def track_record(a, lag_days=95, min_n=3):
    n, share = np.zeros(len(a), dtype=int), np.full(len(a), np.nan)
    pos = {k: i for i, k in enumerate(a.index)}
    for _, g in a.sort_values("entry_date").groupby("ticker"):
        d, win, idx = g["entry_date"].to_numpy(), (g["car63"] > 0).to_numpy(), g.index.to_numpy()
        known = g["car63"].notna().to_numpy()
        for k in range(len(g)):
            past = known[:k] & (d[:k] <= d[k] - np.timedelta64(lag_days, "D"))
            m = int(past.sum())
            n[pos[idx[k]]] = m
            if m >= min_n:
                share[pos[idx[k]]] = win[:k][past].mean()
    return a.assign(past_n=n, past_win=share)


def masks(a):
    old = a["hist_bars"] >= MIN_BARS
    l1 = old & (a["atl_gap"] <= 0.10)
    l3 = (a["hist_bars"] >= 252) & (a["off_high"] <= -0.70)
    return {
        "L1 within 10% of the all-time low": l1,
        "L2 within 25% of the all-time low": old & (a["atl_gap"] <= 0.25),
        "L3 70%+ below the 252-day high": l3,
        "L4 L1 + >=2 insiders in 30d": l1 & (a["cluster_30"] >= 2),
        "L5 L1 + CEO or CFO": l1 & (a["any_ceo"] | a["any_cfo"]),
        "L6 L1 + first buy in 2 years": l1 & a["any_first"],
        "L7 L1 + >= $100k": l1 & (a["value_mkt"] >= 1e5),
        "L8 L3 + >=2 insiders in 30d": l3 & (a["cluster_30"] >= 2),
        "L9 company's earlier buys mostly won (3+ known)": a["past_win"] > 0.5,
        "L10 company's earlier buys mostly lost (3+ known)": a["past_win"] <= 0.5,
    }


def grade(a):
    rows = []
    for name, m in masks(a).items():
        for h in HORIZONS:
            r = dict(rule=name, h=h)
            for lab, w in (("prim", PRIMARY), ("hold", HOLDOUT)):
                s = stats(window(a[m], w), h, net=True, cost="cost_q")
                g = stats(window(a[m], w), h, net=False)
                r.update({f"n_{lab}": s.get("n", 0), f"net_{lab}": s.get("mean"), f"gross_{lab}": g.get("mean"), f"median_{lab}": s.get("median"),
                          f"hit_{lab}": s.get("hit"), f"t_{lab}": s.get("t"), f"t5_{lab}": s.get("t_drop5"),
                          f"negyrs_{lab}": f"{s.get('neg_years')}/{s.get('years')}" if "years" in s else None})
            r["passes"] = bool((r["t_prim"] or 0) >= 3.0 and (r["t_hold"] or 0) >= 3.0 and (r["net_prim"] or 0) > 0 and (r["net_hold"] or 0) > 0
                               and (r["t5_prim"] or 0) >= 2.0 and (r["t5_hold"] or 0) >= 2.0)
            rows.append(r)
    return pd.DataFrame(rows)


def main():
    a = track_record(attach_lows(pd.read_parquet(DERIVED / "events_attached.parquet"), Panel()))
    t = grade(a)
    OUT.write_text(json.dumps(dict(rows=json.loads(t.to_json(orient="records")), events_with_history=int((a["hist_bars"] >= MIN_BARS).sum()),
                                   events=int(len(a))), indent=1))
    pd.set_option("display.width", 260)
    show = t[["rule", "h", "n_prim", "net_prim", "t_prim", "t5_prim", "negyrs_prim", "n_hold", "net_hold", "median_hold", "hit_hold", "t_hold",
              "t5_hold", "negyrs_hold", "passes"]]
    print(show.to_string(index=False, float_format=lambda x: f"{x:.3f}"))
    return t


if __name__ == "__main__":
    main()
