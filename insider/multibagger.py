import json
import re

import numpy as np
import pandas as pd

from insider import splits, stakes, toplist
from insider.paths import DERIVED, RESULTS

OUT = RESULTS / "multibagger_study.json"
LEDGER = RESULTS / "x5_ledger.csv"
LEDGER_COLS = ["ticker", "list_date", "rank", "score", "px", "pre63", "entry_date", "entry_open", "last_date", "last_close", "days", "multiple", "peak", "closed"]
FIRST_LIST = "2026-12-04"
WINDOW_DAYS = 30
HS = (252, 504, 756)
MAIN = 504
HOLD_DAYS = 5
PRIMARY = ("2016-01-01", "2021-12-31")
LAST_ENTRY = {252: "2025-09-30", 504: "2024-09-30", 756: "2023-09-30"}
MIN_PX, MIN_VOL, LOW_BAND = 0.5, 1e5, (0.5, 5.0)
JUMP, SPIKE_VOL = 3.0, 10.0
BIO_RE = re.compile(r"THERAP|PHARMA|BIO|GENETIC|ONCOLOG|MEDICINE|GENOMIC|VACCIN", re.I)
BANDS = {"below $1": (0.5, 1.0), "$1-$2": (1.0, 2.0), "$2-$5": (2.0, 5.0), "$5-$10": (5.0, 10.0), "above $10": (10.0, np.inf)}
NAMES = {
    "M1": "insider buy, price $0.50-$5", "M2": "M1 + 2 or more insiders in 30 days", "M3": "M1 + score 4+",
    "M4": "M1 + stock 70%+ below its 252-day high", "M5": "M1 + above its 200-day average", "M6": "M1 + CEO or CFO buying $100k+",
    "M7": "M1 + drug or biotech name", "M8": "insider buy, any price, score 4+", "M9": "new 13D, price $0.50-$5",
    "M10": "M1 + stock up 30%+ in 63 days", "M11": "M1 + holding raised 10%+", "M12": "no insider buy in 90 days, price $0.50-$5",
    "M13": "M1 + price below $2", "M14": "M1 + 70%+ below its high + 2 or more insiders",
}


def segments(p, keep_spikes=False):
    n, k = p.c.shape
    prev = np.vstack([np.full((1, k), np.nan, dtype=np.float32), p.cf[:-1]])
    with np.errstate(invalid="ignore", divide="ignore"):
        jump = p.c / prev >= JUMP
    seg = p.seg_end.copy()
    for t, j in zip(*np.where(jump)):
        if keep_spikes:
            before, after = p.dv20[t, j], p.dv20[min(t + 21, n - 1), j]
            if before >= MIN_VOL and after >= SPIKE_VOL * before:
                continue
        col = seg[:t, j]
        col[col >= t] = t - 1
    return seg


def forward(x, h, hold=HOLD_DAYS):
    s = pd.Series(x[::-1])
    held = s.rolling(hold, min_periods=hold).min().to_numpy()[::-1]
    held = np.where(np.isnan(held), -np.inf, held)
    return pd.Series(held[::-1]).rolling(h, min_periods=1).max().to_numpy()[::-1]


def peaks(p, seg, hs=HS):
    n, k = p.cf.shape
    out = {h: np.full((n, k), np.nan, dtype=np.float32) for h in hs}
    for j in range(k):
        ends = seg[:, j]
        last = -1
        for b in np.unique(ends[ends >= 0]):
            a = last + 1
            v = np.flatnonzero(~np.isnan(p.c[a:b + 1, j]))
            if len(v):
                a += v[0]
                x = p.cf[a:b + 1, j].astype(np.float64)
                for h in hs:
                    out[h][a:b + 1, j] = forward(x, h)
            last = b
    return out


def features(p, ei, ci):
    hi = np.array([np.nanmax(p.cf[max(e - 252, 0):e, c]) if e > 0 else np.nan for e, c in zip(ei, ci)])
    from insider.panel import rolling_mean_prev
    if not hasattr(p, "_ma200"):
        p._ma200 = rolling_mean_prev(p.cf, 200, 150)
    px = p.cf[ei - 1, ci]
    j = np.maximum(ei - 1 - 63, 0)
    return dict(px=p.crf[ei - 1, ci], off_high=px / hi - 1, up200=px > p._ma200[ei, ci], pre63=px / p.cf[j, ci] - 1, dv20=p.dv20[ei, ci])


def outcomes(ev, p, pk, seg):
    ev = ev[(ev["ei"] >= 1) & (ev["ei"] < len(p.dates))].copy()
    ei, ci, iw, n = ev["ei"].to_numpy(), ev["col"].to_numpy(), p.col["IWM"], len(p.dates)
    entry = p.o[ei, ci]
    ev["entry_date"] = p.dates[ei]
    for k, v in features(p, ei, ci).items():
        ev[k] = v
    for h in HS:
        peak = pk[h][ei, ci] / entry
        end = np.minimum(ei + h - 1, np.maximum(seg[ei, ci], ei))
        final = p.cf[np.minimum(end, n - 1), ci] / entry - 1
        bench = p.cf[np.minimum(ei + h - 1, n - 1), iw] / p.o[ei, iw] - 1
        ev[f"peak{h}"], ev[f"end{h}"] = peak, final
        ev[f"basket{h}"] = np.where(peak >= 5, 4.0, final) - bench - ev["cost_q"].to_numpy()
    return ev[np.isfinite(entry) & (entry > 0) & (ev["px"] >= MIN_PX) & (ev["dv20"] >= MIN_VOL)]


def universe(p):
    from insider.best import month_ends
    from insider.run_study import quoted_cost
    rows = []
    for d in month_ends(p.dates, "2016-01-01", "2025-09-30"):
        i = int(p.dates.get_loc(d))
        ok = np.flatnonzero(~np.isnan(p.c[i]) & (p.crf[i] >= MIN_PX) & (p.dv20[i + 1] >= MIN_VOL) & (p.cell[i + 1] >= 0))
        rows.append(pd.DataFrame(dict(col=ok, ei=i + 1, filing_date=d, cell=p.cell[i + 1, ok], prev_px=p.crf[i, ok])))
    u = pd.concat(rows, ignore_index=True)
    u["ticker"] = np.array(p.syms)[u["col"].to_numpy()]
    u["cost_q"] = quoted_cost(u)
    return u


def stat(x, h, base=None):
    from insider.study import nw_t
    last = LAST_ENTRY[h]
    r = {}
    for lab, a, b in (("prim", PRIMARY[0], PRIMARY[1]), ("hold", "2022-01-01", last)):
        y = x[(x["entry_date"] >= a) & (x["entry_date"] <= b)].dropna(subset=[f"peak{h}", f"end{h}"])
        if len(y) < 30:
            r[f"n_{lab}"] = int(len(y))
            continue
        m = y["entry_date"].dt.to_period("M")
        bk = y[f"basket{h}"]
        top = bk.nlargest(5).index
        r.update({f"n_{lab}": int(len(y)), f"x5_{lab}": float((y[f"peak{h}"] >= 5).mean()), f"x10_{lab}": float((y[f"peak{h}"] >= 10).mean()),
                  f"x2_{lab}": float((y[f"peak{h}"] >= 2).mean()), f"half_{lab}": float((y[f"end{h}"] <= -0.5).mean()),
                  f"median_{lab}": float(y[f"end{h}"].median()), f"mean_{lab}": float(y[f"end{h}"].clip(upper=20).mean()),
                  f"basket_{lab}": float(bk.mean()), f"t_{lab}": float(nw_t(bk.groupby(m).mean().values, max(1, h // 21))),
                  f"t5_{lab}": float(nw_t(bk.drop(top).groupby(m.drop(top)).mean().values, max(1, h // 21))),
                  f"stocks_{lab}": int(y["ticker"].nunique()), f"won5_{lab}": int(y.loc[y[f"peak{h}"] >= 5, "ticker"].nunique())})
    return r


def profiles(a, u, d13):
    low = a["px"].between(*LOW_BAND)
    cut = pd.Timedelta(days=90)
    last = a.sort_values("filing_date").groupby("ticker")["filing_date"].apply(lambda s: s.to_numpy())
    def quiet(row_t, row_d):
        t = last.get(row_t)
        if t is None:
            return True
        k = np.searchsorted(t, np.datetime64(row_d), side="right") - 1
        return k < 0 or (np.datetime64(row_d) - t[k]) > np.timedelta64(90, "D")
    ul = u[u["px"].between(*LOW_BAND)]
    return {
        "M1": a[low], "M2": a[low & (a["cluster_30"] >= 2)], "M3": a[low & (a["score"] >= toplist.MIN_SCORE)], "M4": a[low & (a["off_high"] <= -0.7)],
        "M5": a[low & a["up200"]], "M6": a[low & (a["any_ceo"] | a["any_cfo"]) & (a["value_mkt"] >= 1e5)],
        "M7": a[low & a["issuer_name"].fillna("").str.contains(BIO_RE)], "M8": a[a["score"] >= toplist.MIN_SCORE], "M9": d13[d13["px"].between(*LOW_BAND)],
        "M10": a[low & (a["pre63"] >= 0.3)], "M11": a[low & (a["max_pct_up"] >= 0.10)],
        "M12": ul[[quiet(t, d) for t, d in zip(ul["ticker"], ul["filing_date"])]], "M13": a[a["px"].between(0.5, 2.0)],
        "M14": a[low & (a["off_high"] <= -0.7) & (a["cluster_30"] >= 2)],
    }


def run(p, a0, u0, d0, keep_spikes):
    seg = segments(p, keep_spikes)
    pk = peaks(p, seg)
    a, u, d13 = outcomes(a0, p, pk, seg), outcomes(u0, p, pk, seg), outcomes(d0, p, pk, seg)
    rows = []
    for name, (lo, hi) in BANDS.items():
        g = u[(u["px"] >= lo) & (u["px"] < hi)] if np.isfinite(hi) else u[u["px"] >= lo]
        for label, sub in ((name, g), (name + ", 70%+ below its high", g[g["off_high"] <= -0.7])):
            for h in HS:
                rows.append(dict(rule="base", label="every stock at month-end, " + label, h=h, **stat(sub, h)))
    base = {h: stat(u[u["px"].between(*LOW_BAND)], h) for h in HS}
    for h in HS:
        rows.append(dict(rule="base", label="every stock at month-end, $0.50-$5", h=h, **base[h]))
    prof = profiles(a, u, d13)
    for k, ev in prof.items():
        for h in HS:
            r = dict(rule=k, label=NAMES[k], h=h, **stat(ev, h))
            b = base[h]
            r["finds_5x"] = bool(min(r.get("n_prim", 0), r.get("n_hold", 0)) >= 300 and all(
                r.get(f"x5_{w}", 0) >= 0.03 and r.get(f"x5_{w}", 0) >= 2 * b.get(f"x5_{w}", 1) for w in ("prim", "hold")))
            r["basket_passes"] = bool(r.get("t_prim", 0) >= 3.0 and r.get("t_hold", 0) >= 3.0 and r.get("basket_prim", 0) > 0 and r.get("basket_hold", 0) > 0
                                      and r.get("t5_prim", 0) >= 2.0 and r.get("t5_hold", 0) >= 2.0)
            rows.append(r)
    big = pd.concat([a.assign(src="insider"), u.assign(src="month-end")])
    big = big[big[f"peak{MAIN}"].notna()].sort_values(f"peak{MAIN}", ascending=False).drop_duplicates("ticker").head(30)
    top = [dict(ticker=r.ticker, entry=str(r.entry_date.date()), px=float(r.px), peak=float(getattr(r, f"peak{MAIN}")), src=r.src) for r in big.itertuples()]
    return pd.DataFrame(rows), top, prof


def by_year(ev, h=MAIN):
    y = ev[(ev["entry_date"] <= LAST_ENTRY[h])].dropna(subset=[f"peak{h}"])
    g = y.groupby(y["entry_date"].dt.year)
    return [dict(year=int(k), n=int(len(v)), stocks=int(v["ticker"].nunique()), x5=float((v[f"peak{h}"] >= 5).mean()),
                 won5=int(v.loc[v[f"peak{h}"] >= 5, "ticker"].nunique())) for k, v in g]


LIVE = {"M1": lambda d: True, "M5": lambda d: d["trend"] == "up", "M10": lambda d: d["pre63"] >= 0.3, "M13": lambda d: d["last_px"] <= 2.0}


def mark(recent, asof=None, rule=None):
    out = recent.copy()
    out["x5_rank"] = np.nan
    rule = rule or (json.loads(OUT.read_text())["shown"] if OUT.exists() else None)
    if rule not in LIVE or "last_px" not in out:
        return out
    asof = pd.Timestamp(asof) if asof is not None else pd.to_datetime(out["filing_date"]).max()
    jump = out["jump63"] if "jump63" in out else pd.Series(1.0, index=out.index)
    m = (out["price_check"].astype(bool) & ~out["only_10pct"].astype(bool) & out["last_px"].between(*LOW_BAND) & (out["dv20"] >= MIN_VOL)
         & ~(jump >= JUMP) & ~splits.had(out) & (pd.to_datetime(out["filing_date"]) > asof - pd.Timedelta(days=WINDOW_DAYS)) & LIVE[rule](out).fillna(False))
    top = out[m].sort_values(["filing_date", "score", "value_mkt", "ticker"], ascending=[False, False, False, True], kind="mergesort").drop_duplicates("ticker")
    out.loc[top.index, "x5_rank"] = np.arange(1, len(top) + 1)
    return out


def record(rows, list_date, path=None):
    path = path or LEDGER
    old = pd.read_csv(path, parse_dates=["list_date"]) if path.exists() else pd.DataFrame(columns=LEDGER_COLS)
    if pd.Timestamp(list_date) < pd.Timestamp(FIRST_LIST) or "x5_rank" not in rows:
        return old
    r = rows[rows["x5_rank"].notna()].sort_values("x5_rank").copy()
    r = r[~r["ticker"].isin(set(old.loc[old["closed"].astype(str).str.lower() != "true", "ticker"]) if len(old) else set())]
    if r.empty:
        return old
    r["list_date"], r["rank"], r["px"], r["closed"] = pd.Timestamp(list_date), r["x5_rank"].astype(int), r["last_px"], False
    r = r.drop(columns=[c for c in ("entry_date", "entry_open", "last_date", "last_close", "days", "multiple", "peak") if c in r])
    out = pd.concat([old, r.reindex(columns=LEDGER_COLS)], ignore_index=True)
    out.to_csv(path, index=False)
    return out


def path_stats(opens, closes, hold=HOLD_DAYS, h=MAIN):
    entry = opens[0]
    c = np.asarray(closes[:h], dtype=float)
    cut = np.flatnonzero(c[1:] / c[:-1] >= JUMP)
    if len(cut):
        c = c[:cut[0] + 1]
    m = c / entry
    peak = float(pd.Series(m).rolling(hold, min_periods=hold).min().max()) if len(m) >= hold else np.nan
    return dict(entry=float(entry), days=int(len(c)), multiple=float(m[-1]), peak=peak, closed=bool(len(closes) >= h or len(cut)))


def grade_ledger(path=None, bars=None):
    path = path or LEDGER
    if not path.exists():
        return pd.DataFrame(columns=LEDGER_COLS)
    t = pd.read_csv(path, parse_dates=["list_date"])
    todo = t[t["closed"].astype(str).str.lower() != "true"]
    if todo.empty:
        return t
    if bars is None:
        from insider import alpaca
        end, syms, rows = (pd.Timestamp.today() - pd.Timedelta(days=1)).strftime("%Y-%m-%d"), sorted(set(todo["ticker"])), []
        for i in range(0, len(syms), 100):
            rows += alpaca.daily_bars(syms[i:i + 100], FIRST_LIST, end, "all")
        bars = pd.DataFrame(rows, columns=["symbol", "date", "open", "high", "low", "close", "volume", "vwap"])
    if bars.empty:
        return t
    bars = bars.assign(date=pd.to_datetime(bars["date"])).sort_values("date")
    t["entry_date"], t["last_date"] = t["entry_date"].astype(object), t["last_date"].astype(object)
    for k in todo.index:
        g = bars[(bars["symbol"] == t.at[k, "ticker"]) & (bars["date"] > t.at[k, "list_date"])]
        if g.empty:
            continue
        s = path_stats(g["open"].to_numpy(), g["close"].to_numpy())
        last = g.iloc[s["days"] - 1]
        t.at[k, "entry_date"], t.at[k, "entry_open"] = g["date"].iloc[0].strftime("%Y-%m-%d"), s["entry"]
        t.at[k, "last_date"], t.at[k, "last_close"] = last["date"].strftime("%Y-%m-%d"), float(last["close"])
        t.at[k, "days"], t.at[k, "multiple"], t.at[k, "peak"], t.at[k, "closed"] = s["days"], s["multiple"], s["peak"], s["closed"]
    t.to_csv(path, index=False)
    return t


def summary(path=None):
    path = path or LEDGER
    t = pd.read_csv(path) if path.exists() else pd.DataFrame(columns=LEDGER_COLS)
    e = t[t["entry_open"].notna()]
    return dict(recorded=int(len(t)), entered=int(len(e)), closed=int((t["closed"].astype(str).str.lower() == "true").sum()),
                x2=int((e["peak"] >= 2).sum()), x5=int((e["peak"] >= 5).sum()), x10=int((e["peak"] >= 10).sum()), half=int((e["multiple"] <= 0.5).sum()),
                median=float(e["multiple"].median() - 1) if len(e) else None)


def meta():
    if not OUT.exists():
        return {}
    j = json.loads(OUT.read_text())
    main = [r for r in j["rows"] if r["h"] == j["main"]]
    pick = lambda label: next((r for r in main if r["label"] == label), None)
    return dict(rule=j["shown"], label=NAMES.get(j["shown"]), days=j["main"], hold_days=j["hold_days"], last_entry=j["last_entry"][str(j["main"])],
                shown=next((r for r in main if r["rule"] == j["shown"]), None), base=pick("every stock at month-end, $0.50-$5"),
                above=pick("every stock at month-end, above $10"), years=j.get("years", []), profiles=sum(1 for r in main if r["rule"] != "base"),
                found=sum(1 for r in main if r.get("finds_5x")), baskets=sum(1 for r in main if r.get("basket_passes")), jumps_cut=j["jumps_cut"],
                live=j["shown"] in LIVE, ledger=summary())


def main():
    from insider.panel import Panel
    from insider.run_study import quoted_cost
    from insider.study import attach, valid
    p = Panel()
    a = valid(toplist.score(pd.read_parquet(DERIVED / "events_attached.parquet")))
    a = a[~a["only_10pct"]]
    u = universe(p)
    st = stakes.load()
    d = st[st["form"] == "13D"][["ticker", "filing_date"]].drop_duplicates()
    d = attach(d.assign(trans_last=d["filing_date"], vw_price=np.nan, shares=np.nan), p)
    d = d[d["cell"] >= 0].copy()
    d["cost_q"] = quoted_cost(d)
    t, top, prof = run(p, a, u, d, False)
    hi, _, _ = run(p, a, u, d, True)
    key = ["rule", "label", "h"]
    t = t.merge(hi[key + ["x5_prim", "x5_hold", "x10_prim", "x10_hold"]].rename(columns=lambda c: c if c in key else c + "_spikes"), on=key)
    cand = t[(t["h"] == MAIN) & (t["rule"] != "base") & (t["rule"] != "M12") & (t["n_prim"] >= 300)].sort_values("x5_prim", ascending=False)
    shown = cand["rule"].iloc[0]
    prev = np.vstack([np.full((1, p.c.shape[1]), np.nan, dtype=np.float32), p.cf[:-1]])
    with np.errstate(invalid="ignore", divide="ignore"):
        jumps = int((p.c / prev >= JUMP).sum())
    OUT.write_text(json.dumps(dict(shown=shown, main=MAIN, hold_days=HOLD_DAYS, last_entry=LAST_ENTRY, jump=JUMP, jumps_cut=jumps, largest=top, years=by_year(prof[shown]),
                                   rows=json.loads(t.to_json(orient="records"))), indent=1))
    return t, shown, top


if __name__ == "__main__":
    pd.set_option("display.width", 320)
    t, shown, top = main()
    cols = ["rule", "label", "h", "n_prim", "x2_prim", "x5_prim", "x10_prim", "half_prim", "median_prim", "basket_prim", "t_prim", "n_hold", "x2_hold", "x5_hold",
            "x10_hold", "half_hold", "median_hold", "mean_hold", "basket_hold", "t_hold", "t5_hold", "stocks_hold", "x5_prim_spikes", "x5_hold_spikes", "finds_5x", "basket_passes"]
    print(t[t["h"] == MAIN][cols].to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    print(t[(t["h"] != MAIN) & (t["rule"] != "base")][cols].to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    print("shown:", shown)
    print(pd.DataFrame(top).to_string(index=False))
