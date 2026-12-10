import json

import numpy as np
import pandas as pd

from insider import congress, stakes, toplist
from insider.paths import DERIVED, RESULTS

OUT = RESULTS / "follow_study.json"
HS = (5, 21, 63, 252)
BIG, VOL, REPEAT, FRESH = 1e6, 1e6, 5, 365
KEYS = ["ticker", "filing_date"]
NAMES = {
    "S1": "every new 13D stake", "S2": "new 13D, none on the stock in the prior year", "S3": "new 13D, stock trades $1M+ a day",
    "S4": "new 13D by a repeat filer (5+ in 3 years)", "S5": "new 13G (passive holder, comparison)", "B1": "10% holder buys $1M+ (Form 4)",
    "I1": "officers and directors, score 4+", "H1": "House purchase disclosed (2023 on)", "C1": "insider buy + new 13D within 30 days",
    "C2": "insider buy + new 13D within 90 days", "C3": "insider buy + House purchase within 90 days",
    "C4": "insider buy + 10% holder $1M+ within 30 days", "C5": "any 2 of the 4 groups within 30 days",
    "C6": "any 2 of the 4 groups within 90 days", "C7": "score 4+ insider + new 13D within 90 days", "C8": "C6 on stocks trading $1M+ a day",
}


def priced(ev, p):
    from insider.run_study import quoted_cost
    from insider.study import attach
    a = attach(ev.assign(trans_last=ev["filing_date"], vw_price=np.nan, shares=np.nan), p)
    a = a[a["entry_open"].notna() & (a["entry_open"] > 0) & (a["cell"] >= 0)].copy()
    a["cost_q"] = quoted_cost(a)
    ei, ci, iwm = a["ei"].to_numpy(), a["col"].to_numpy(), p.col["IWM"]
    back = np.maximum(ei - 2, 0)
    a["day_move"] = (p.cf[ei - 1, ci] / p.cf[back, ci] - 1) - (p.cf[ei - 1, iwm] / p.cf[back, iwm] - 1)
    a["gap"] = (p.o[ei, ci] / p.cf[ei - 1, ci] - 1) - (p.o[ei, iwm] / p.cf[ei - 1, iwm] - 1)
    return a


def first_in(d, days=FRESH):
    d = d.sort_values(["subject_cik", "filing_date"])
    prev = d.groupby("subject_cik")["filing_date"].shift()
    return d[prev.isna() | ((d["filing_date"] - prev).dt.days > days)]


def joint(groups, days, need=2):
    f = pd.concat([g[KEYS].drop_duplicates().assign(g=k) for k, g in groups.items()], ignore_index=True).sort_values(KEYS + ["g"])
    out, step = [], np.timedelta64(days, "D")
    for tk, d in f.groupby("ticker", sort=False):
        dates, gs, last = d["filing_date"].to_numpy(), d["g"].to_numpy(), None
        for i in range(len(d)):
            lo = np.searchsorted(dates, dates[i] - step, side="left")
            if len(set(gs[lo:i + 1])) >= need and (last is None or dates[i] - last > step):
                out.append((tk, dates[i]))
                last = dates[i]
    return pd.DataFrame(out, columns=KEYS)


def grade(name, ev):
    from insider.study import HOLDOUT, PRIMARY, stats, window
    rows = []
    for h in HS:
        r = dict(rule=name, label=NAMES[name], h=h)
        for lab, w in (("prim", PRIMARY), ("hold", HOLDOUT)):
            x = window(ev, w)
            s, g, b = stats(x, h, net=True, cost="cost_q"), stats(x, h, net=False), stats(x, h, col="iwm", net=True, cost="cost_q")
            r.update({f"n_{lab}": s.get("n", 0), f"gross_{lab}": g.get("mean"), f"net_{lab}": s.get("mean"), f"median_{lab}": s.get("median"),
                      f"hit_{lab}": s.get("hit"), f"t_{lab}": s.get("t"), f"t5_{lab}": s.get("t_drop5"), f"vs_iwm_{lab}": b.get("mean"),
                      f"negyrs_{lab}": f"{s.get('neg_years')}/{s.get('years')}" if "years" in s else None,
                      f"cost_{lab}": float(x["cost_q"].median()) if len(x) else None,
                      f"day_move_{lab}": float(x["day_move"].mean()) if "day_move" in x and len(x) else None,
                      f"gap_{lab}": float(x["gap"].mean()) if "gap" in x and len(x) else None})
        r["passes"] = bool((r["t_prim"] or 0) >= 3.0 and (r["t_hold"] or 0) >= 3.0 and (r["net_prim"] or 0) > 0 and (r["net_hold"] or 0) > 0
                           and (r["t5_prim"] or 0) >= 2.0 and (r["t5_hold"] or 0) >= 2.0)
        rows.append(r)
    return rows


def main():
    from insider.panel import Panel
    from insider.study import valid
    p = Panel()
    a = valid(toplist.score(pd.read_parquet(DERIVED / "events_attached.parquet")))
    st = stakes.load()
    d13, g13 = st[st["form"] == "13D"], st[st["form"] == "13G"]
    cg = congress.load()
    house = cg[(cg["code"] == "P") & (cg["asset_type"] == "ST")][KEYS].drop_duplicates()
    ins, big = a[~a["only_10pct"]], a[a["only_10pct"] & (a["value_mkt"] >= BIG)]
    e13 = priced(d13[KEYS].drop_duplicates(), p)
    rep = d13.groupby(KEYS)["filer_prior_13d"].max().reset_index()
    sets = {
        "S1": e13, "S2": priced(first_in(d13)[KEYS].drop_duplicates(), p), "S3": e13[e13["dv20"] >= VOL],
        "S4": e13.merge(rep[rep["filer_prior_13d"] >= REPEAT][KEYS], on=KEYS), "S5": priced(g13[KEYS].drop_duplicates(), p),
        "B1": big, "I1": ins[ins["score"] >= toplist.MIN_SCORE], "H1": priced(house, p),
    }
    four = dict(insider=ins, d13=d13, big=big, house=house)
    c6 = priced(joint(four, 90), p)
    sets.update({
        "C1": priced(joint(dict(insider=ins, d13=d13), 30), p), "C2": priced(joint(dict(insider=ins, d13=d13), 90), p),
        "C3": priced(joint(dict(insider=ins, house=house), 90), p), "C4": priced(joint(dict(insider=ins, big=big), 30), p),
        "C5": priced(joint(four, 30), p), "C6": c6,
        "C7": priced(joint(dict(insider=ins[ins["score"] >= toplist.MIN_SCORE], d13=d13), 90), p), "C8": c6[c6["dv20"] >= VOL],
    })
    rows = [r for k, ev in sets.items() for r in grade(k, ev)]
    cover = dict(index_13d=int((st["form"] == "13D").sum()), index_13g=int((st["form"] == "13G").sum()), stock_days_13d=int(len(d13[KEYS].drop_duplicates())),
                 priced_13d=int(len(e13)), headers_read=int(st["header_read"].sum()), first=str(st["filing_date"].min().date()),
                 last=str(st["filing_date"].max().date()), house_first=str(house["filing_date"].min().date()))
    OUT.write_text(json.dumps(dict(coverage=cover, rows=json.loads(pd.DataFrame(rows).to_json(orient="records"))), indent=1))
    return pd.DataFrame(rows), cover


if __name__ == "__main__":
    pd.set_option("display.width", 320)
    t, cover = main()
    print(cover)
    print(t[["rule", "h", "n_prim", "gross_prim", "net_prim", "median_prim", "t_prim", "t5_prim", "n_hold", "gross_hold", "net_hold", "median_hold", "hit_hold",
             "t_hold", "t5_hold", "vs_iwm_hold", "negyrs_hold", "cost_hold", "day_move_hold", "gap_hold", "passes"]].to_string(
        index=False, float_format=lambda x: f"{x:.3f}"))
