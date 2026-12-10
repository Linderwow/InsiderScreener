import json

import numpy as np
import pandas as pd

from insider import congress, toplist
from insider.panel import Panel, rolling_mean_prev
from insider.paths import DERIVED, RESULTS
from insider.study import HOLDOUT, PRIMARY, stats, window

OUT = RESULTS / "picks_study.json"
HORIZONS = (21, 63, 252)


def trend_features(a, p):
    ma = rolling_mean_prev(p.cf, 200, 150)
    ei, col = a["ei"].to_numpy(), a["col"].to_numpy()
    prev = np.maximum(ei - 1, 0)
    iwm = p.col["IWM"]
    return a.assign(above_200=p.cf[prev, col] > ma[ei, col], has_200=~np.isnan(ma[ei, col]),
                    mkt_above_200=p.cf[prev, iwm] > ma[ei, iwm], mkt_has_200=~np.isnan(ma[ei, iwm]))


def house_before(a, days=90):
    c = congress.load()
    c = c[(c["code"] == "P") & (c["asset_type"] == "ST")].dropna(subset=["filing_date"])
    by = {t: np.sort(g["filing_date"].to_numpy()) for t, g in c.groupby("ticker")}
    out = np.zeros(len(a), dtype=bool)
    span = np.timedelta64(days, "D")
    for k, (t, d) in enumerate(zip(a["ticker"], a["filing_date"].to_numpy())):
        v = by.get(t)
        if v is not None:
            i = np.searchsorted(v, d, side="right")
            out[k] = i > 0 and v[i - 1] >= d - span
    return a.assign(house_90=out)


def masks(a):
    gap = a["prev_px"] / a["vw_price"] - 1
    p2, p5, p7 = gap <= 0.05, a["dv20"] >= 1e6, a["cluster_30"] >= 3
    return {
        "P1 price at or below the insiders' price": gap <= 0,
        "P2 no more than 5% above it": p2,
        "P3 more than 10% above it": gap > 0.10,
        "P4 cost <= 0.5%": a["cost_q"] <= 0.005,
        "P5 $vol >= $1M": p5,
        "P6 $vol >= $5M": a["dv20"] >= 5e6,
        "P7 3+ insiders in 30 days": p7,
        "P8 purchase >= $250k": a["value_mkt"] >= 250e3,
        "P9 score = 5": a["score"] == 5,
        "P10 stock above its 200-day average": a["has_200"] & a["above_200"],
        "P11 stock below its 200-day average": a["has_200"] & ~a["above_200"],
        "P12 Russell 2000 above its 200-day average": a["mkt_has_200"] & a["mkt_above_200"],
        "P13 Russell 2000 below its 200-day average": a["mkt_has_200"] & ~a["mkt_above_200"],
        "P14 stock up over the previous 63 days": a["pre63"] > 0,
        "P15 no insider sale in 90 days": a["sells_90"] == 0,
        "P16 CEO among the buyers": a["any_ceo"].astype(bool),
        "P17 House member bought it in the prior 90 days": a["house_90"],
        "P18 shortlist: P2 + P5 + P7": p2 & p5 & p7,
    }


def diff_t(x, y):
    x, y = x.dropna(), y.dropna()
    if len(x) < 30 or len(y) < 30:
        return None, None
    d = x.mean() - y.mean()
    return float(d), float(d / np.sqrt(x.var() / len(x) + y.var() / len(y)))


def grade(a):
    rows = []
    for name, m in masks(a).items():
        for h in HORIZONS:
            r = dict(rule=name, h=h)
            for lab, w in (("prim", PRIMARY), ("hold", HOLDOUT)):
                inside, rest = window(a[m], w), window(a[~m], w)
                s = stats(inside, h, net=True, cost="cost_q")
                d, dt = diff_t(inside[f"car{h}"] - inside["cost_q"], rest[f"car{h}"] - rest["cost_q"])
                r.update({f"n_{lab}": s.get("n", 0), f"net_{lab}": s.get("mean"), f"median_{lab}": s.get("median"), f"hit_{lab}": s.get("hit"),
                          f"t_{lab}": s.get("t"), f"t5_{lab}": s.get("t_drop5"), f"vs_rest_{lab}": d, f"vs_rest_t_{lab}": dt,
                          f"negyrs_{lab}": f"{s.get('neg_years')}/{s.get('years')}" if "years" in s else None})
            r["passes"] = bool((r["t_prim"] or 0) >= 3.0 and (r["t_hold"] or 0) >= 3.0 and (r["net_prim"] or 0) > 0 and (r["net_hold"] or 0) > 0
                               and (r["t5_prim"] or 0) >= 2.0 and (r["t5_hold"] or 0) >= 2.0)
            rows.append(r)
    return pd.DataFrame(rows)


def main():
    a = toplist.score(pd.read_parquet(DERIVED / "events_attached.parquet"))
    a = house_before(trend_features(a, Panel()))
    base = a[a["score"] >= toplist.MIN_SCORE]
    t = grade(base)
    OUT.write_text(json.dumps(dict(base=f"score >= {toplist.MIN_SCORE}", events=int(len(base)), rows=json.loads(t.to_json(orient="records"))), indent=1))
    pd.set_option("display.width", 280)
    show = t[["rule", "h", "n_prim", "net_prim", "t_prim", "t5_prim", "vs_rest_t_prim", "n_hold", "net_hold", "median_hold", "hit_hold", "t_hold",
              "t5_hold", "vs_rest_t_hold", "negyrs_hold", "passes"]]
    print(show.to_string(index=False, float_format=lambda x: f"{x:.3f}"))
    return t


if __name__ == "__main__":
    main()
