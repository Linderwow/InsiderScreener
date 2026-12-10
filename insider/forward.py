import json
import sys

import numpy as np
import pandas as pd

from insider import edgar, events, sec
from insider.paths import RESULTS
from insider.screen import recent_bars

RULE = {"name": "C1: >=2 insiders buying within 30 days, 20-day dollar volume >= $5M, buy next opening auction, sell closing auction on day 5",
        "min": {"cluster_30": 2, "dv20": 5e6}, "hold_days": 5, "cost": 0.001, "frozen": "2026-12-05"}
LEDGER = RESULTS / "forward_ledger.csv"
START = "2026-10-01"


def trades_for(ev, bars, rule, raw=None):
    from insider.screen import price_check
    out = []
    checks = dict(zip(ev.index, price_check(ev, raw if raw is not None else bars)))
    by = {s: g.sort_values("date").reset_index(drop=True) for s, g in bars.groupby("symbol")}
    iwm = by.get("IWM")
    for r in ev.itertuples():
        px_ok = checks[r.Index]
        g = by.get(r.ticker)
        if g is None:
            continue
        d = g["date"].to_numpy()
        i = int(np.searchsorted(d, np.datetime64(r.filing_date), side="right"))
        if i >= len(g) or i < 20:
            continue
        dv20 = float((g["close"] * g["volume"]).iloc[i - 20:i].mean())
        x = i + rule["hold_days"] - 1
        done = x < len(g)
        entry = float(g["open"].iloc[i])
        exit_px = float(g["close"].iloc[x]) if done else float(g["close"].iloc[-1])
        ret = exit_px / entry - 1
        b = np.nan
        if iwm is not None:
            di = iwm.set_index("date")
            e_d, x_d = g["date"].iloc[i], g["date"].iloc[min(x, len(g) - 1)]
            if e_d in di.index and x_d in di.index:
                b = di.loc[x_d, "close"] / di.loc[e_d, "open"] - 1
        out.append(dict(filing_date=r.filing_date.date(), ticker=r.ticker, issuer=r.issuer_name, n_insiders=r.n_insiders,
                        cluster_30=r.cluster_30, value=r.value, insider_px=r.vw_price, dv20=dv20, price_check=px_ok,
                        entry_date=g["date"].iloc[i].date(), entry_open=entry,
                        exit_date=g["date"].iloc[x].date() if done else None, exit_close=exit_px if done else None,
                        status="closed" if done else "open", ret=ret, iwm=b, net=ret - rule["cost"], net_vs_iwm=ret - b - rule["cost"]))
    t = pd.DataFrame(out)
    if len(t):
        t["passes"] = (t["cluster_30"] >= rule["min"]["cluster_30"]) & (t["dv20"] >= rule["min"]["dv20"]) & t["price_check"]
    return t


def run(end=None):
    live = edgar.update(START, end)
    hist = sec.load()
    hist = hist[hist["filing_date"] >= pd.Timestamp(START) - pd.Timedelta(days=365 * 4)]
    tr = pd.concat([hist, live], ignore_index=True).drop_duplicates(subset=["accession", "trans_date", "code", "shares", "price", "owned_after"])
    ev = events.build(tr)
    ev = ev[ev["filing_date"] >= START]
    end = (pd.Timestamp.today() - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    syms = list(ev["ticker"]) + ["IWM"]
    t = trades_for(ev, recent_bars(syms, end, "split"), RULE, recent_bars(syms, end, "raw"))
    t.to_csv(LEDGER, index=False)
    return t


def summary(t):
    from insider.study import nw_t
    out = {}
    for lab, m in (("C1 rule", t["passes"]), ("every buy (reference)", t["price_check"])):
        c = t[m & (t["status"] == "closed")]
        daily = c.groupby("entry_date")["net_vs_iwm"].mean()
        out[lab] = dict(trades=len(c), entry_days=len(daily), mean_net=c["net"].mean(), mean_net_vs_iwm=c["net_vs_iwm"].mean(),
                        hit=(c["net_vs_iwm"] > 0).mean(), t_days=nw_t(daily.values, 4))
    return out


if __name__ == "__main__":
    t = run(sys.argv[1] if len(sys.argv) > 1 else None)
    print(json.dumps(RULE, indent=1))
    print(json.dumps(summary(t), indent=1, default=float))
