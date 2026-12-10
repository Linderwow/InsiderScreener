import json

import numpy as np
import pandas as pd

from insider import alpaca
from insider.paths import DERIVED, RESULTS
from insider.study import HOLDOUT, PRIMARY, stats, window

FROZEN = "2026-12-05"
FIRST_FILING = "2026-12-07"
MIN_SCORE = 4
HOLD = 63
FLAGS = {"s_first": "first buy in 2 years", "s_conv": "holding raised 10%+", "s_role": "CFO or outside director",
         "s_cluster": "2+ insiders in 30 days", "s_size": "$25k or more"}
LEDGER = RESULTS / "toplist_ledger.csv"
HISTORY = RESULTS / "toplist_history.json"
HISTORY_START = "2016-01-01"
PICKS = RESULTS / "picks_study.json"
LEDGER_COLS = ["ticker", "filing_date", "score", "flags", "shortlist", "trend", "vw_price", "dv20", "cost", "entry_date", "entry_open", "exit_date",
               "exit_close", "ret", "iwm", "net_vs_iwm"]
SHORT_GAP, SHORT_VOL, SHORT_CLUSTER = 0.05, 1e6, 3
NEAR_MISS = "P10 stock above its 200-day average"


def score(df):
    out = df.copy()
    out["s_first"] = out["any_first"].astype(bool)
    out["s_conv"] = out["max_pct_up"].fillna(0) >= 0.10
    out["s_role"] = out["any_cfo"].astype(bool) | (out["any_director"].astype(bool) & ~out["any_officer"].astype(bool))
    out["s_cluster"] = out["cluster_30"] >= 2
    out["s_size"] = out["value_mkt"].fillna(0) >= 25e3
    out["score"] = out[list(FLAGS)].sum(axis=1).astype(int)
    return out


def shortlist(df):
    out = df.copy()
    out["shortlist"] = (out["price_check"].astype(bool) & (out["px_vs_insider"] <= SHORT_GAP) & (out["dv20"] >= SHORT_VOL)
                        & (out["cluster_30"] >= SHORT_CLUSTER))
    return out


def picks():
    if not PICKS.exists():
        return {}
    rows = json.loads(PICKS.read_text())["rows"]
    keep = [r for r in rows if r["h"] in (63, 252) and (r["rule"] == NEAR_MISS or r["rule"].startswith("P18"))]
    return dict(tested=len({r["rule"] for r in rows}), passed=int(sum(r["passes"] for r in rows)), near_miss=NEAR_MISS,
                rows=[{k: r[k] for k in ("rule", "h", "n_prim", "net_prim", "t_prim", "n_hold", "net_hold", "median_hold", "hit_hold", "t_hold")}
                      for r in keep])


def history():
    a = score(pd.read_parquet(DERIVED / "events_attached.parquet"))
    rows = []
    for lab, m in [(f"score {k}", a["score"] == k) for k in range(6)] + [(f"score >= {MIN_SCORE}", a["score"] >= MIN_SCORE)]:
        for h in (63, 252):
            r = dict(bucket=lab, h=h)
            for w, win in (("prim", PRIMARY), ("hold", HOLDOUT)):
                s = stats(window(a[m], win), h, net=True, cost="cost_q")
                r.update({f"n_{w}": s.get("n", 0), f"net_{w}": s.get("mean"), f"median_{w}": s.get("median"), f"hit_{w}": s.get("hit"),
                          f"t_{w}": s.get("t"), f"t5_{w}": s.get("t_drop5")})
            rows.append(r)
    t = pd.DataFrame(rows)
    HISTORY.write_text(json.dumps(dict(frozen=FROZEN, min_score=MIN_SCORE, flags=FLAGS, rows=json.loads(t.to_json(orient="records")),
                                       note="Flags were chosen after seeing both windows, so these numbers are in-sample and cannot validate the score."),
                                  indent=1))
    return t


def price_low(tickers, end, start=HISTORY_START):
    tickers, rows = sorted(set(tickers)), []
    for i in range(0, len(tickers), 100):
        rows += alpaca.daily_bars(tickers[i:i + 100], start, end, "split", "1Month")
    b = pd.DataFrame(rows, columns=["symbol", "date", "open", "high", "low", "close", "volume", "vwap"])
    if b.empty:
        return pd.DataFrame(columns=["atl", "atl_month", "hist_months"])
    b = b[b["low"] > 0]
    g = b.groupby("symbol")
    month = b.loc[g["low"].idxmin()].set_index("symbol")["date"].str[:7]
    return pd.DataFrame(dict(atl=g["low"].min(), atl_month=month, hist_months=g.size()))


def cost_table():
    a = pd.read_parquet(DERIVED / "events_attached.parquet", columns=["filing_date", "dv20", "prev_px", "cost_q"])
    a = a[a["filing_date"] >= "2024-01-01"].dropna()
    edges = np.quantile(a["dv20"], np.linspace(0, 1, 11)[1:-1])
    b = np.searchsorted(edges, a["dv20"])
    return edges, a.groupby(b)["cost_q"].median()


def record(rows):
    old = pd.read_csv(LEDGER, parse_dates=["filing_date"]) if LEDGER.exists() else pd.DataFrame(columns=LEDGER_COLS)
    r = rows[(rows["score"] >= MIN_SCORE) & rows["price_check"] & (rows["filing_date"] >= FIRST_FILING)].copy()
    if len(old):
        seen = set(zip(old["ticker"], old["filing_date"].dt.strftime("%Y-%m-%d")))
        r = r[[(t, d.strftime("%Y-%m-%d")) not in seen for t, d in zip(r["ticker"], pd.to_datetime(r["filing_date"]))]]
    if r.empty:
        return old
    edges, med = cost_table()
    r["cost"] = [float(med.get(int(np.searchsorted(edges, v)), med.median())) if pd.notna(v) else float(med.max()) for v in r["dv20"]]
    r["flags"] = [", ".join(v for k, v in FLAGS.items() if x[k]) for _, x in r.iterrows()]
    out = pd.concat([old, r.reindex(columns=LEDGER_COLS)], ignore_index=True)
    out.to_csv(LEDGER, index=False)
    return out


def grade(path=None, key="filing_date", first=None):
    path, first = path or LEDGER, first or FIRST_FILING
    if not path.exists():
        return pd.DataFrame(columns=LEDGER_COLS)
    t = pd.read_csv(path, parse_dates=[key])
    todo = t[t["net_vs_iwm"].isna()]
    if todo.empty:
        return t
    end = (pd.Timestamp.today() - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    syms = sorted(set(todo["ticker"]) | {"IWM"})
    rows = []
    for i in range(0, len(syms), 100):
        rows += alpaca.daily_bars(syms[i:i + 100], first, end, "all")
    b = pd.DataFrame(rows, columns=["symbol", "date", "open", "high", "low", "close", "volume", "vwap"])
    if b.empty:
        return t
    b["date"] = pd.to_datetime(b["date"])
    o, c = b.pivot(index="date", columns="symbol", values="open"), b.pivot(index="date", columns="symbol", values="close")
    for k in todo.index:
        s, f = t.at[k, "ticker"], t.at[k, key]
        if s not in o:
            continue
        i = int(o.index.searchsorted(f, side="right"))
        if i >= len(o.index) or pd.isna(o[s].iloc[i]):
            continue
        t.at[k, "entry_date"], t.at[k, "entry_open"] = o.index[i].strftime("%Y-%m-%d"), o[s].iloc[i]
        j = i + HOLD - 1
        if j < len(o.index) and pd.notna(c[s].iloc[j]):
            ret, iwm = c[s].iloc[j] / o[s].iloc[i] - 1, c["IWM"].iloc[j] / o["IWM"].iloc[i] - 1
            t.at[k, "exit_date"], t.at[k, "exit_close"] = o.index[j].strftime("%Y-%m-%d"), c[s].iloc[j]
            t.at[k, "ret"], t.at[k, "iwm"], t.at[k, "net_vs_iwm"] = ret, iwm, ret - iwm - t.at[k, "cost"]
    t.to_csv(path, index=False)
    return t


def group(t):
    done = t["net_vs_iwm"].dropna()
    return dict(recorded=int(len(t)), entered=int(t["entry_open"].notna().sum()), closed=int(len(done)),
                mean_net_vs_iwm=float(done.mean()) if len(done) else None, hit=float((done > 0).mean()) if len(done) else None)


def summary():
    t = pd.read_csv(LEDGER) if LEDGER.exists() else pd.DataFrame(columns=LEDGER_COLS)
    short = t["shortlist"].astype(str).str.lower().eq("true")
    return dict(frozen=FROZEN, **group(t), shortlist=group(t[short]), uptrend=group(t[t["trend"] == "up"]))


if __name__ == "__main__":
    pd.set_option("display.width", 220)
    print(history().to_string(index=False, float_format=lambda x: f"{x:.3f}"))
    grade()
    print(summary())
