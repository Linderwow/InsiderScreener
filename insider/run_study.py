import json
import sys

import numpy as np
import pandas as pd

from insider import events
from insider.panel import Panel
from insider.paths import DERIVED, RESULTS
from insider.study import HOLDOUT, HORIZONS, PRIMARY, attach, control_events, stats, valid, window

ATTACHED = DERIVED / "events_attached.parquet"


def masks(e):
    dec = e["cell"] // 3
    return {
        "base: every insider buy": pd.Series(True, index=e.index),
        "role: CEO/president/chair buys": e["any_ceo"],
        "role: CFO buys": e["any_cfo"],
        "role: any officer": e["any_officer"],
        "role: director, not officer": e["any_director"] & ~e["any_officer"],
        "role: 10% owner only": e["only_10pct"],
        "cluster: >=2 insiders in 30d": e["cluster_30"] >= 2,
        "cluster: >=3 insiders in 30d": e["cluster_30"] >= 3,
        "size: >= $25k": e["value_mkt"] >= 25e3,
        "size: >= $100k": e["value_mkt"] >= 1e5,
        "size: >= $1M": e["value_mkt"] >= 1e6,
        "conviction: holding +10%": e["max_pct_up"] >= 0.10,
        "conviction: holding +50%": e["max_pct_up"] >= 0.50,
        "CMP: opportunistic insider": e["any_opportunistic"],
        "CMP: routine only": e["all_routine"],
        "first buy in 2 years": e["any_first"],
        "contrarian: 21d < -10%": e["pre21"] < -0.10,
        "contrarian: 63d < -25%": e["pre63"] < -0.25,
        "contrarian: within 10% of 52w low": e["off_low"] < 0.10,
        "price > $5": e["prev_px"] > 5,
        "price $1-5": e["prev_px"].between(1, 5),
        "price < $1 (FLNA type)": e["prev_px"] < 1,
        "liquidity: top half $ volume": dec >= 5,
        "liquidity: bottom half $ volume": dec < 5,
        "no insider sales prior 90d": e["sells_90"] == 0,
        "combo: officer + opportunistic": e["any_officer"] & e["any_opportunistic"],
        "combo: cluster>=3 + size>=$100k": (e["cluster_30"] >= 3) & (e["value_mkt"] >= 1e5),
        "combo: CEO or CFO + >=$100k + price>$5": (e["any_ceo"] | e["any_cfo"]) & (e["value_mkt"] >= 1e5) & (e["prev_px"] > 5),
        "combo: cluster>=2 + contrarian 63d": (e["cluster_30"] >= 2) & (e["pre63"] < -0.25),
        "combo: FLNA profile (CEO, cluster>=2, < $1)": e["any_ceo"] & (e["cluster_30"] >= 2) & (e["prev_px"] < 1),
    }


FLAGS = ["any_ceo", "any_cfo", "any_officer", "only_10pct", "any_opportunistic", "all_routine", "any_first"]


def design(e):
    x = pd.DataFrame({f: e[f].astype(float) for f in FLAGS})
    x["cl2"] = (e["cluster_30"] >= 2).astype(float)
    x["cl3"] = (e["cluster_30"] >= 3).astype(float)
    x["lv"] = np.log10(e["value_mkt"].clip(1e3, 1e8))
    x["conv"] = (e["max_pct_up"] >= 0.1).astype(float)
    x["dip63"] = (e["pre63"] < -0.25).astype(float)
    x["low"] = (e["off_low"] < 0.10).astype(float)
    x["p_lt1"] = (e["prev_px"] < 1).astype(float)
    x["p_gt5"] = (e["prev_px"] > 5).astype(float)
    x["liq"] = ((e["cell"] // 3) >= 5).astype(float)
    x["nosell"] = (e["sells_90"] == 0).astype(float)
    x["const"] = 1.0
    return x.fillna(0.0)


def composite(prim, hold, h=63):
    y = (prim[f"car{h}"] - prim[COST]).clip(-1, 2)
    ok = y.notna()
    X = design(prim)[ok]
    beta, *_ = np.linalg.lstsq(X.to_numpy(), y[ok].to_numpy(), rcond=None)
    sp = design(prim).to_numpy() @ beta
    cut = np.quantile(sp[ok.to_numpy()], 0.8)
    sh = design(hold).to_numpy() @ beta
    return dict(zip(X.columns, beta.round(5))), cut, pd.Series(sp >= cut, index=prim.index), pd.Series(sh >= cut, index=hold.index)


COST = "cost_q"


def quoted_cost(a):
    from insider.spreads import OUT
    q = pd.read_parquet(OUT)
    q["rt"] = (q["spread_open"] + q["spread_close"]) / 2
    by_cell = q.groupby("cell")["rt"].median()
    rt = a["cell"].map(by_cell).fillna(q["rt"].median())
    tick = np.where(a["prev_px"] < 1, 0.0001, 0.01) / a["prev_px"]
    return np.maximum(rt, tick) + 0.0005


def row(name, sub, h, col="car"):
    s = stats(sub, h, col=col, net=True, cost=COST)
    g = stats(sub, h, col=col, net=False)
    return dict(rule=name, h=h, n=s.get("n"), gross=g.get("mean"), net=s.get("mean"), median=s.get("median"), hit=s.get("hit"),
                t=s.get("t"), t_drop5=s.get("t_drop5"), neg_years=s.get("neg_years"), years=s.get("years"),
                cost=s.get("cost"), t_gross=g.get("t"))


def main():
    p = Panel()
    ev = events.load()
    ev = ev[ev["filing_date"] >= "2016-01-04"]
    a = attach(ev, p)
    n_all = len(a)
    a = valid(a)
    a["cost_ar"] = a["cost"]
    a["cost_q"] = quoted_cost(a)
    a["cost_auction"] = 0.001
    a.to_parquet(ATTACHED, index=False)
    audit = dict(events_with_prices=n_all, valid=len(a), dropped_price_mismatch=n_all - len(a),
                 delisted_before_63=int((~a["alive63"]).sum()))
    prim, hold = window(a, PRIMARY), window(a, HOLDOUT)
    audit.update(primary=len(prim), holdout=len(hold))
    rows = []
    for name, m in masks(a).items():
        for wname, w in (("primary", prim), ("holdout", hold)):
            sub = w[m.loc[w.index]]
            for h in HORIZONS:
                r = row(name, sub, h)
                r["window"] = wname
                rows.append(r)
                r2 = row(name, sub, h, col="iwm")
                r2["window"] = wname
                r2["rule"] = name + " [vs IWM, tradable long]"
                rows.append(r2)
    beta, cut, sp, sh = composite(prim, hold)
    for wname, w, m in (("primary", prim, sp), ("holdout", hold, sh)):
        for h in HORIZONS:
            r = row("composite score top 20% (fit on primary)", w[m], h)
            r["window"] = wname
            rows.append(r)
    plan = hold[hold["filing_date"] >= "2023-04-01"]
    for flag, name in ((True, "10b5-1 plan buys (2023+)"), (False, "non-plan buys (2023+)")):
        for h in HORIZONS:
            r = row(name, plan[plan["any_plan"] == flag], h)
            r["window"] = "holdout"
            rows.append(r)
    d5 = valid(attach(ev, p, delay=5))
    d5["cost_q"] = quoted_cost(d5)
    for wname, w in (("primary", window(d5, PRIMARY)), ("holdout", window(d5, HOLDOUT))):
        for h in HORIZONS:
            r = row("entry delay: 5 days after filing", w, h)
            r["window"] = wname
            rows.append(r)
    ctl = control_events(a, p)
    ctl["filing_date"] = p.dates[ctl["ei"].to_numpy() - 1]
    ctl["trans_last"] = ctl["filing_date"]
    ctl["vw_price"] = p.cr[ctl["ei"].to_numpy() - 1, ctl["col"].to_numpy()]
    ctl["shares"] = 1.0
    ctl = valid(attach(ctl.drop(columns=["col", "ei"]), p))
    ctl["cost_q"] = quoted_cost(ctl)
    for wname, w in (("primary", window(ctl, PRIMARY)), ("holdout", window(ctl, HOLDOUT))):
        for h in HORIZONS:
            r = row("CONTROL: same stocks, random non-event dates", w, h)
            r["window"] = wname
            rows.append(r)
    for cname in ("cost_ar", "cost_auction"):
        for name, m in masks(a).items():
            for wname, w in (("primary", prim), ("holdout", hold)):
                for h in HORIZONS:
                    s = stats(w[m.loc[w.index]], h, net=True, cost=cname)
                    rows.append(dict(rule=f"{name} [cost: {cname}]", h=h, window=wname, n=s.get("n"), net=s.get("mean"), t=s.get("t"),
                                     t_drop5=s.get("t_drop5"), neg_years=s.get("neg_years"), years=s.get("years"), cost=s.get("cost")))
    res = pd.DataFrame(rows)
    res.to_csv(RESULTS / "trials.csv", index=False)
    yearly = []
    for name, m in masks(a).items():
        x = a[m]
        d = (x["car63"] - x[COST]).groupby(x["entry_date"].dt.year).agg(["mean", "count"])
        for y, r in d.iterrows():
            yearly.append(dict(rule=name, year=y, net_car63=r["mean"], n=r["count"]))
    pd.DataFrame(yearly).to_csv(RESULTS / "yearly_car63.csv", index=False)
    (RESULTS / "audit.json").write_text(json.dumps(dict(audit, composite_beta=beta, composite_cut=float(cut)), indent=1, default=float))
    print(json.dumps(audit, indent=1))
    return res


if __name__ == "__main__":
    pd.set_option("display.width", 250)
    res = main()
    v = res[(res["h"] == 63)].pivot_table(index="rule", columns="window", values=["n", "net", "t", "t_drop5", "neg_years"], aggfunc="first")
    print(v.round(4).to_string())
