import json
import re

import numpy as np
import pandas as pd

from insider import movers, splits, toplist
from insider.paths import DERIVED, RESULTS

SIZE = 20
MIN_VOL = 1e6
WINDOW_DAYS = 30
HOLD = 63
FIRST_LIST = "2026-12-04"
FUND_RE = re.compile(r"\bFUND\b|MUNICIPAL|\bETF\b|INCOME TRUST|OPPORTUNITIES TRUST|STRATEGIES TRUST", re.I)
OUT = RESULTS / "best20_study.json"
LEDGER = RESULTS / "best20_ledger.csv"
CHECK = RESULTS / "best20_check.json"
LEDGER_COLS = ["ticker", "list_date", "rank", "score", "trend", "shortlist", "cost", "entry_date", "entry_open", "exit_date", "exit_close",
               "ret", "iwm", "net_vs_iwm"]
ORDERS = {
    "A uptrend, score, shortlist, insiders, dollars": (["up", "score", "short", "cluster_30", "value_mkt"], [False] * 5),
    "B score, uptrend, shortlist, insiders, dollars": (["score", "up", "short", "cluster_30", "value_mkt"], [False] * 5),
    "C score, shortlist, insiders, dollars (no trend)": (["score", "short", "cluster_30", "value_mkt"], [False] * 4),
    "E nearest the low since 2016 first": (["atl_gap"], [True]),
    "F as A, 10% holders' own filings eligible": (["up", "score", "short", "cluster_30", "value_mkt"], [False] * 5),
    "G uptrend, buyer groups, score, shortlist, insiders, dollars": (["up", "groups", "score", "short", "cluster_30", "value_mkt"], [False] * 6),
    "H early: within 5% of the insiders' price, then as G": (["up", "groups", "score", "short", "cluster_30", "value_mkt"], [False] * 6),
    "I early, newest filing first": (["filing_date", "score", "cluster_30", "value_mkt"], [False] * 4),
    "J early, no trend key": (["groups", "score", "short", "cluster_30", "value_mkt"], [False] * 5),
    "K early and filed in the last 10 days, then as G": (["up", "groups", "score", "short", "cluster_30", "value_mkt"], [False] * 6),
    "L at or below the insiders' price, then as G": (["up", "groups", "score", "short", "cluster_30", "value_mkt"], [False] * 6),
    "M already 10%+ above the insiders' price, then as G": (["up", "groups", "score", "short", "cluster_30", "value_mkt"], [False] * 6),
    "N low-priced early: $0.50-$10 and within 5% of the insiders' price, then as G": (["up", "groups", "score", "short", "cluster_30", "value_mkt"], [False] * 6),
    "O low-priced: $0.50-$10, then as G": (["up", "groups", "score", "short", "cluster_30", "value_mkt"], [False] * 6),
    "P above $10, then as G": (["up", "groups", "score", "short", "cluster_30", "value_mkt"], [False] * 6),
    "Q low-priced, $250k+ traded a day, then as G": (["up", "groups", "score", "short", "cluster_30", "value_mkt"], [False] * 6),
    "R $0.50-$2, then as G": (["up", "groups", "score", "short", "cluster_30", "value_mkt"], [False] * 6),
    "S $2-$5, then as G": (["up", "groups", "score", "short", "cluster_30", "value_mkt"], [False] * 6),
    "T $5-$10, then as G": (["up", "groups", "score", "short", "cluster_30", "value_mkt"], [False] * 6),
    "U fresh: within 5% of the insiders' price, up less than 30% in 63 days, newest filing first": (["filing_date", "score", "cluster_30", "value_mkt"], [False] * 4),
    "V fresh inside $0.50-$10": (["filing_date", "score", "cluster_30", "value_mkt"], [False] * 4),
    "W fresh with the 63-day line at 15%": (["filing_date", "score", "cluster_30", "value_mkt"], [False] * 4),
    "X fresh and up less than 15% in 21 days": (["filing_date", "score", "cluster_30", "value_mkt"], [False] * 4),
    "Y fresh, ordered as the Best 20": (["up", "groups", "score", "short", "cluster_30", "value_mkt"], [False] * 6),
    "Z control: early but up 30%+ in 63 days, newest filing first": (["filing_date", "score", "cluster_30", "value_mkt"], [False] * 4),
    "1 fresh inside $0.50-$10, ordered as the Best 20": (["up", "groups", "score", "short", "cluster_30", "value_mkt"], [False] * 6),
}
BAND = (0.5, 10.0)
LOW_VOL = 2.5e5
LOW_EARLY = "N low-priced early: $0.50-$10 and within 5% of the insiders' price, then as G"
LOW_BEST = "O low-priced: $0.50-$10, then as G"
BANDS = {"$0.50-$10": BAND, "$0.50-$2": (0.5, 2.0), "$2-$5": (2.0, 5.0), "$5-$10": (5.0, 10.0), "above $10": (10.0, np.inf)}
EARLY = "H early: within 5% of the insiders' price, then as G"
EARLY_GAP, FRESH_DAYS, GONE_GAP = 0.05, 10, 0.10
RUN_CAP, RUN_TIGHT, RUN_21 = 0.30, 0.15, 0.15
FRESH = "U fresh: within 5% of the insiders' price, up less than 30% in 63 days, newest filing first"
LOW_FRESH = "V fresh inside $0.50-$10"
PUMPED = "Z control: early but up 30%+ in 63 days, newest filing first"
CALM = "Y fresh, ordered as the Best 20"
LOW_CALM = "1 fresh inside $0.50-$10, ordered as the Best 20"


def calm(d, cap=RUN_CAP):
    run = d["pre63"] if "pre63" in d else pd.Series(np.nan, index=d.index)
    return (d["px_vs_insider"] <= EARLY_GAP) & (run < cap)



GATES = {"H": lambda d: d["px_vs_insider"] <= EARLY_GAP, "I": lambda d: d["px_vs_insider"] <= EARLY_GAP, "J": lambda d: d["px_vs_insider"] <= EARLY_GAP,
         "K": lambda d: (d["px_vs_insider"] <= EARLY_GAP) & (d["age"] <= FRESH_DAYS), "L": lambda d: d["px_vs_insider"] <= 0,
         "M": lambda d: d["px_vs_insider"] > GONE_GAP,
         "N": lambda d: d["px"].between(*BAND) & (d["px_vs_insider"] <= EARLY_GAP), "O": lambda d: d["px"].between(*BAND),
         "P": lambda d: d["px"] > BAND[1], "Q": lambda d: d["px"].between(*BAND), "R": lambda d: d["px"].between(0.5, 2.0),
         "S": lambda d: (d["px"] > 2.0) & (d["px"] <= 5.0), "T": lambda d: (d["px"] > 5.0) & (d["px"] <= 10.0),
         "U": calm, "V": lambda d: calm(d) & d["px"].between(*BAND), "W": lambda d: calm(d, RUN_TIGHT),
         "X": lambda d: calm(d) & (d["pre21"] < RUN_21), "Y": calm,
         "Z": lambda d: (d["px_vs_insider"] <= EARLY_GAP) & (d["pre63"] >= RUN_CAP), "1": lambda d: calm(d) & d["px"].between(*BAND)}
CALM_LEDGER = RESULTS / "calm20_ledger.csv"
LOW_CALM_LEDGER = RESULTS / "calm20_low_ledger.csv"
EARLY_LEDGER = RESULTS / "early20_ledger.csv"
LOW_EARLY_LEDGER = RESULTS / "early20_low_ledger.csv"
LOW_BEST_LEDGER = RESULTS / "best20_low_ledger.csv"
FRESH_LEDGER = RESULTS / "fresh20_ledger.csv"
LOW_FRESH_LEDGER = RESULTS / "fresh20_low_ledger.csv"
LISTS = (("best_rank", "SHOWN", "LEDGER"), ("early_rank", "EARLY", "EARLY_LEDGER"), ("best_low_rank", "LOW_BEST", "LOW_BEST_LEDGER"),
         ("early_low_rank", "LOW_EARLY", "LOW_EARLY_LEDGER"), ("fresh_rank", "FRESH", "FRESH_LEDGER"),
         ("fresh_low_rank", "LOW_FRESH", "LOW_FRESH_LEDGER"), ("calm_rank", "CALM", "CALM_LEDGER"), ("calm_low_rank", "LOW_CALM", "LOW_CALM_LEDGER"))
RANKS = [x[0] for x in LISTS]
PAGE = ("fresh_rank", "fresh_low_rank", "calm_rank", "calm_low_rank")
PLAN_A = "A uptrend, score, shortlist, insiders, dollars"
SHOWN = "G uptrend, buyer groups, score, shortlist, insiders, dollars"
BIG = 1e6


def eligible(df, holders=False, min_vol=MIN_VOL):
    return (df["price_check"].astype(bool) & (df["score"] >= toplist.MIN_SCORE) & (holders | ~df["only_10pct"].astype(bool))
            & ~df["issuer_name"].fillna("").str.contains(FUND_RE) & (df["dv20"] >= min_vol))


def groups(df):
    extra = sum((df[c].fillna(0).astype(float) > 0).astype(int) if c in df else 0 for c in ("house_30", "big_30", "activist_30"))
    return 1 + extra


def sources(recent, asof, congress_trades=None, stakes=None):
    cut = pd.Timestamp(asof) - pd.Timedelta(days=WINDOW_DAYS)
    out, fd = recent.copy(), pd.to_datetime(recent["filing_date"])
    big = recent[(fd > cut) & recent["only_10pct"].astype(bool) & (recent["value_mkt"] >= BIG) & recent["price_check"].astype(bool)]
    out["big_30"] = out["ticker"].isin(set(big["ticker"]))
    cg = congress_trades if congress_trades is not None else pd.DataFrame(columns=["ticker", "code", "asset_type", "filing_date"])
    cg = cg[(cg["code"] == "P") & (cg["asset_type"] == "ST") & (cg["filing_date"] > cut) & (cg["filing_date"] <= pd.Timestamp(asof) + pd.Timedelta(days=3))]
    out["house_30"] = out["ticker"].map(cg.groupby("ticker").size()).fillna(0).astype(int)
    av = stakes if stakes is not None else pd.DataFrame(columns=["ticker", "filing_date"])
    out["activist_30"] = out["ticker"].isin(set(av.loc[av["filing_date"] > cut, "ticker"]))
    return out


def one_per_stock(df):
    return df.sort_values(["score", "filing_date"], ascending=False).drop_duplicates("ticker")


def ranked(df, order=SHOWN, clean=False, lively=False):
    cols, asc = ORDERS[order]
    d = df[eligible(df, order.startswith("F"), LOW_VOL if order.startswith("Q") else MIN_VOL)]
    if clean:
        d = d[~splits.had(d)]
    if lively:
        d = d[movers.wanted(d)]
    if order[0] in GATES:
        d = d[GATES[order[0]](d)]
    d = one_per_stock(d).assign(up=lambda x: (x["trend"] == "up").astype(int), short=lambda x: x["shortlist"].astype(int), groups=groups)
    if order.startswith("E"):
        d = d[d["atl_gap"].notna() & (d["hist_bars"] >= 504)]
    return d.sort_values(cols + ["ticker"], ascending=asc + [True], kind="mergesort")


def mark(recent, asof=None):
    asof = pd.Timestamp(asof) if asof is not None else pd.to_datetime(recent["filing_date"]).max()
    if "house_30" not in recent:
        from insider import activist, congress
        recent = sources(recent, asof, congress.load(), activist.load())
    recent = recent.assign(age=(asof.normalize() - pd.to_datetime(recent["filing_date"])).dt.days, px=recent["last_px"] if "last_px" in recent else np.nan)
    live = recent[pd.to_datetime(recent["filing_date"]) > asof - pd.Timedelta(days=WINDOW_DAYS)]
    out = recent.drop(columns="px")
    out["groups"] = groups(out)
    for col, name, _ in LISTS:
        top = ranked(live, globals()[name], True, col in PAGE).head(SIZE)
        out[col] = np.nan
        out.loc[top.index, col] = np.arange(1, len(top) + 1)
    return out


def month_ends(dates, first, last):
    s = pd.Series(dates, index=dates)
    ends = s.groupby([s.index.year, s.index.month]).max()
    return [d for d in ends if pd.Timestamp(first) <= d <= pd.Timestamp(last)]


def candidates(a, p, first="2016-02-01", last="2026-08-31"):
    from insider.lows_study import low_features
    from insider.panel import rolling_mean_prev
    from insider.run_study import quoted_cost
    from insider.study import attach, valid
    from insider import congress
    base = ["ticker", "filing_date", "issuer_name", "only_10pct", "trans_last", "shares", "vw_price", "cluster_30", "score", "value_mkt",
            "price_check"]
    a, cg, parts = a.assign(price_check=True), congress.load(), []
    for d in month_ends(p.dates, first, last):
        c = sources(a.loc[(a["filing_date"] > d - pd.Timedelta(days=WINDOW_DAYS)) & (a["filing_date"] <= d), base], d, cg)
        c["house_30"] = np.where(c["filing_date"] <= d, c["house_30"], 0)
        parts.append(c.assign(filed=c["filing_date"], filing_date=d))
    ev = valid(attach(pd.concat(parts, ignore_index=True), p))
    ei, col = ev["ei"].to_numpy(), ev["col"].to_numpy()
    ma = rolling_mean_prev(p.cf, 200, 150)
    px, avg = p.cf[ei - 1, col], ma[ei, col]
    gap, _, bars = low_features(col, ei, p.c, p.cf, p.seg_end)
    since = ev["prev_px"] / ev["vw_price"] - 1
    ev = ev.assign(price_check=True, trend=np.where(np.isnan(avg), "", np.where(px > avg, "up", "down")), px_vs_insider=since,
                   age=(ev["filing_date"] - ev["filed"]).dt.days,
                   shortlist=(since <= toplist.SHORT_GAP) & (ev["dv20"] >= toplist.SHORT_VOL) & (ev["cluster_30"] >= toplist.SHORT_CLUSTER),
                   atl_gap=gap, hist_bars=bars, list_date=ev["filing_date"], px=ev["prev_px"])
    ev["cost_q"] = quoted_cost(ev)
    return ev


def picks(ev, order, n):
    if order.startswith("D"):
        return pd.concat([one_per_stock(g[eligible(g)]) for _, g in ev.groupby("list_date")])
    return pd.concat([ranked(g.assign(filing_date=g["filed"]), order).head(n).assign(filing_date=g["list_date"].iloc[0]) for _, g in ev.groupby("list_date")])


def measure(sel, h):
    from insider.study import HOLDOUT, PRIMARY, stats, window
    r = {}
    for lab, w in (("prim", PRIMARY), ("hold", HOLDOUT)):
        x = window(sel, w)
        s, b = stats(x, h, net=True, cost="cost_q"), stats(x, h, col="iwm", net=True, cost="cost_q")
        per = (x[f"car{h}"] - x["cost_q"]).groupby(x["list_date"]).mean().dropna()
        r.update({f"n_{lab}": s.get("n", 0), f"lists_{lab}": int(len(per)), f"net_{lab}": s.get("mean"), f"median_{lab}": s.get("median"),
                  f"hit_{lab}": s.get("hit"), f"t_{lab}": s.get("t"), f"t5_{lab}": s.get("t_drop5"), f"vs_iwm_{lab}": b.get("mean"),
                  f"vs_iwm_t_{lab}": b.get("t"), f"negyrs_{lab}": f"{s.get('neg_years')}/{s.get('years')}" if "years" in s else None,
                  f"worst_list_{lab}": float(per.min()) if len(per) else None, f"lists_won_{lab}": float((per > 0).mean()) if len(per) else None})
    r["passes"] = bool((r["t_prim"] or 0) >= 3.0 and (r["t_hold"] or 0) >= 3.0 and (r["net_prim"] or 0) > 0 and (r["net_hold"] or 0) > 0
                       and (r["t5_prim"] or 0) >= 2.0 and (r["t5_hold"] or 0) >= 2.0)
    return r


def grade(ev):
    plan = [(PLAN_A, 20, 63), (PLAN_A, 20, 21), (PLAN_A, 20, 252), (PLAN_A, 10, 63), (PLAN_A, 40, 63)]
    plan += [(k, 20, 63) for k in ORDERS if k != PLAN_A] + [(SHOWN, 20, 252), (EARLY, 20, 21), (LOW_BEST, 20, 252), ("D every eligible stock", 0, 63), ("D every eligible stock", 0, 252)]
    rows = []
    for order, n, h in plan:
        sel = picks(ev, order, n)
        r = dict(rule=order, n_names=n or None, h=h, shown=bool(order == SHOWN and n == 20), early=bool(order == EARLY), low_best=bool(order == LOW_BEST), low_early=bool(order == LOW_EARLY), fresh=bool(order == FRESH), calm=bool(order == CALM), low_calm=bool(order == LOW_CALM), low_fresh=bool(order == LOW_FRESH), planned=bool(order == PLAN_A and n == 20 and h == 63))
        r.update(measure(sel, h))
        rows.append(r)
    return pd.DataFrame(rows)


def band_events(a):
    from insider.study import HOLDOUT, PRIMARY, stats, valid, window
    a, rows = valid(a), []
    for name, (lo, hi) in BANDS.items():
        inside = (a["prev_px"] > lo) & (a["prev_px"] <= hi) if lo >= 2 else a["prev_px"].between(lo, hi)
        for who, m in (("every purchase", inside), ("score 4+", inside & (a["score"] >= toplist.MIN_SCORE))):
            for h in (5, 63, 252):
                r = dict(band=name, who=who, h=h)
                for lab, w in (("prim", PRIMARY), ("hold", HOLDOUT)):
                    x = window(a[m], w)
                    s = stats(x, h, net=True, cost="cost_q")
                    r.update({f"n_{lab}": s.get("n", 0), f"net_{lab}": s.get("mean"), f"median_{lab}": s.get("median"), f"hit_{lab}": s.get("hit"),
                              f"t_{lab}": s.get("t"), f"t5_{lab}": s.get("t_drop5"), f"cost_{lab}": float(x["cost_q"].median()) if len(x) else None})
                rows.append(r)
    return pd.DataFrame(rows)


def study():
    from insider.panel import Panel
    a = toplist.score(pd.read_parquet(DERIVED / "events_attached.parquet"))
    ev = candidates(a, Panel())
    t, b = grade(ev), band_events(a)
    OUT.write_text(json.dumps(dict(size=SIZE, min_vol=MIN_VOL, window_days=WINDOW_DAYS, hold=HOLD, shown=SHOWN, band=list(BAND),
                                   lists=int(ev["list_date"].nunique()), rows=json.loads(t.to_json(orient="records")),
                                   bands=json.loads(b.to_json(orient="records"))), indent=1))
    return t


def meta():
    if not OUT.exists():
        return {}
    j = json.loads(OUT.read_text())
    return dict(size=j["size"], shown=[r for r in j["rows"] if r["shown"]], early=[r for r in j["rows"] if r.get("early")],
                gone=[r for r in j["rows"] if r["rule"].startswith("M")], early_ledger=summary(EARLY_LEDGER), band=j.get("band"),
                low_best=[r for r in j["rows"] if r.get("low_best")], low_early=[r for r in j["rows"] if r.get("low_early")],
                above=[r for r in j["rows"] if r["rule"].startswith("P")], low_best_ledger=summary(LOW_BEST_LEDGER),
                low_early_ledger=summary(LOW_EARLY_LEDGER), fresh=[r for r in j["rows"] if r.get("fresh")],
                low_fresh=[r for r in j["rows"] if r.get("low_fresh")], pumped=[r for r in j["rows"] if r["rule"] == PUMPED],
                fresh_ledger=summary(FRESH_LEDGER), low_fresh_ledger=summary(LOW_FRESH_LEDGER), calm=[r for r in j["rows"] if r.get("calm")],
                low_calm=[r for r in j["rows"] if r.get("low_calm")], calm_ledger=summary(CALM_LEDGER), low_calm_ledger=summary(LOW_CALM_LEDGER), run_cap=RUN_CAP, early_gap=EARLY_GAP, planned=[r for r in j["rows"] if r.get("planned")], base=[r for r in j["rows"] if r["rule"].startswith("D") and r["h"] == 63],
                ledger=summary(), checked=json.loads(CHECK.read_text()) if CHECK.exists() else None)


def record(rows, list_date, col="best_rank", path=None):
    path = path or LEDGER
    old = pd.read_csv(path, parse_dates=["list_date"]) if path.exists() else pd.DataFrame(columns=LEDGER_COLS)
    if pd.Timestamp(list_date) < pd.Timestamp(FIRST_LIST) or col not in rows:
        return old
    r = rows[rows[col].notna()].sort_values(col).copy()
    open_now = set(old.loc[old["net_vs_iwm"].isna(), "ticker"]) if len(old) else set()
    r = r[~r["ticker"].isin(open_now)]
    if r.empty:
        return old
    edges, med = toplist.cost_table()
    r["cost"] = [float(med.get(int(np.searchsorted(edges, v)), med.median())) for v in r["dv20"]]
    r["list_date"], r["rank"] = pd.Timestamp(list_date), r[col].astype(int)
    out = pd.concat([old, r.reindex(columns=LEDGER_COLS)], ignore_index=True)
    out.to_csv(path, index=False)
    return out


def record_all(rows, list_date):
    return [record(rows, list_date, col, globals()[path]) for col, _, path in LISTS]


def grade_ledger():
    for path in (EARLY_LEDGER, LOW_BEST_LEDGER, LOW_EARLY_LEDGER, FRESH_LEDGER, LOW_FRESH_LEDGER, CALM_LEDGER, LOW_CALM_LEDGER):
        toplist.grade(path, "list_date", FIRST_LIST)
    return toplist.grade(LEDGER, "list_date", FIRST_LIST)


def summary(path=None):
    path = path or LEDGER
    t = pd.read_csv(path) if path.exists() else pd.DataFrame(columns=LEDGER_COLS)
    return toplist.group(t)


def listed(rows):
    rows = rows.assign(**{c: np.nan for c in RANKS if c not in rows})
    return rows[rows[RANKS].notna().any(axis=1)].sort_values(RANKS)


def sec_matches(f, txt):
    codes = set(re.findall(r"<transactionCode>\s*([A-Z])", txt))
    shares = {round(float(x)) for x in re.findall(r"<transactionShares>\s*<value>\s*([0-9.]+)", txt)}
    return "P" in codes and {round(float(x)) for x in f["shares"]} <= shares


def verify(rows, purchases, external=None, last_trading_day=None, reread=None):
    top = listed(rows)
    seen = None if external is None else {e["accession"] for e in external}
    out = []
    for r in top.itertuples():
        f = purchases[(purchases["ticker"] == r.ticker) & (purchases["filing_date"] == pd.Timestamp(r.filing_date))]
        acc = sorted(set(f["accession"]))
        ext = None if seen is None else int(sum(a in seen for a in acc))
        sec = None
        if reread is not None and len(acc) and ext != len(acc):
            try:
                sec = all(sec_matches(f[f["accession"] == a], reread(str(f.loc[f["accession"] == a, "issuer_cik"].iloc[0]), a))
                          for a in acc if seen is None or a not in seen)
            except Exception:
                sec = None
        px = float(f["value"].sum() / f["shares"].sum()) if len(f) and f["shares"].sum() > 0 else None
        one_price = len(f) > 0 and f["price"].round(4).nunique() == 1 and (f["owner_name"].nunique() >= 2 or f["value"].sum() >= 5e6)
        checks = dict(
            form4_on_file=len(acc) > 0 and bool((f["code"] == "P").all()) and bool((f["price"] > 0).all()),
            independent_source=True if sec or (ext is not None and ext == len(acc) and ext > 0) else (None if ext is None and sec is None else False),
            price_matches_market=bool(r.price_check),
            form4_price_is_the_list_price=px is not None and abs(px / r.vw_price - 1) < 0.005,
            price_is_fresh=None if last_trading_day is None else str(r.last_date)[:10] == str(last_trading_day)[:10],
            officer_or_director=bool(r.any_officer) or bool(r.any_director),
            enough_history_for_trend=r.trend in ("up", "down"))
        bad = [k for k, v in checks.items() if v is False]
        out.append(dict(ticker=r.ticker, rank=None if pd.isna(r.best_rank) else int(r.best_rank),
                        early_rank=None if pd.isna(r.early_rank) else int(r.early_rank),
                        best_low_rank=None if pd.isna(r.best_low_rank) else int(r.best_low_rank),
                        early_low_rank=None if pd.isna(r.early_low_rank) else int(r.early_low_rank),
                        fresh_rank=None if pd.isna(r.fresh_rank) else int(r.fresh_rank),
                        fresh_low_rank=None if pd.isna(r.fresh_low_rank) else int(r.fresh_low_rank),
                        calm_rank=None if pd.isna(r.calm_rank) else int(r.calm_rank),
                        calm_low_rank=None if pd.isna(r.calm_low_rank) else int(r.calm_low_rank), filing_date=str(r.filing_date)[:10], accessions=acc, filings=len(acc),
                        buyers=sorted(set(f["owner_name"])) if len(f) else [], independent_found=ext, reread_from_sec=sec,
                        note=f"all bought at one price ({toplist_px(f['price'].iloc[0])}): likely a share offering, not open-market buying" if one_price else "",
                        checks=checks, failed=bad, ok=not bad))
    return out


def toplist_px(v):
    return f"{v:,.2f}" if v >= 10 else f"{v:.4g}"


def run_verify(rows, last_trading_day=None):
    from insider import accuracy, edgar, store
    store.invalidate()
    p = store.purchases()
    top = listed(rows)
    note, ext = "OpenInsider read", None
    if len(top):
        try:
            a, b = pd.to_datetime(top["filing_date"]).min() - pd.Timedelta(days=4), pd.Timestamp.today()
            ext = accuracy.openinsider(a, b)
            ext = ext.to_dict("records") if isinstance(ext, pd.DataFrame) else ext
        except Exception as e:
            note = f"OpenInsider not reachable ({type(e).__name__})"
    res = verify(rows, p, ext, last_trading_day, edgar.filing_text)
    n_sec = sum(1 for x in res if x["reread_from_sec"])
    doc = dict(checked=pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"), independent=note + (f", {n_sec} re-read from the SEC" if n_sec else ""),
               picks=len(res), all_ok=int(sum(x["ok"] for x in res)), rows=res)
    CHECK.write_text(json.dumps(doc, indent=1, default=str))
    return doc


if __name__ == "__main__":
    pd.set_option("display.width", 300)
    t = study()
    print(t[["rule", "n_names", "h", "lists_prim", "net_prim", "t_prim", "t5_prim", "lists_hold", "n_hold", "net_hold", "median_hold", "hit_hold",
             "t_hold", "t5_hold", "vs_iwm_hold", "worst_list_hold", "lists_won_hold", "negyrs_hold", "passes"]].to_string(
        index=False, float_format=lambda x: f"{x:.3f}"))
    grade_ledger()
    print(summary())
