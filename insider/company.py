import json
import sys

import numpy as np
import pandas as pd

from insider.paths import DERIVED, RESULTS

FUND = DERIVED / "fundamentals.parquet"
OUT = RESULTS / "company_study.json"
FRAME = "https://data.sec.gov/api/xbrl/frames/us-gaap/{}/USD/CY{}.json"
QUARTERLY = {"equity": "StockholdersEquity", "cash": "CashAndCashEquivalentsAtCarryingValue", "assets": "Assets"}
ANNUAL = {"ni": "NetIncomeLoss", "cfo": "NetCashProvidedByUsedInOperatingActivities", "rev_a": "Revenues",
          "rev_b": "RevenueFromContractWithCustomerExcludingAssessedTax", "rev_c": "SalesRevenueNet"}
REVENUE = ("rev_a", "rev_b", "rev_c")
FIRST_Q, FIRST_Y = (2015, 1), 2014
Q_LAG, Y_LAG, SH_LAG, Q_AGE, Y_AGE = 60, 100, 15, 500, 800
YEAR_GAP = (270, 460)
MIN_VOL, MIN_PX, RECENT_SPLIT, CIK_REACH = 1e6, 1.0, 330, 365 * 3
MIN_SHARES = 1e6
FIRST_LIST, LAST_LIST = "2016-02-01", "2026-08-31"
HORIZONS = (63, 252)
SMALL, MID = 3e8, 2e9
COLS = ["mcap", "dil", "profit", "runway", "bm"]


def top(s, cut):
    return (s > cut).fillna(False)


def low(s, cut):
    return (s <= cut).fillna(False)


INSIDER_GATES = {
    "none": ("no extra rule", lambda d: pd.Series(True, index=d.index)),
    "M1": ("market cap under $300M", lambda d: d["mcap"] < SMALL), "M2": ("market cap $300M-$2B", lambda d: (d["mcap"] >= SMALL) & (d["mcap"] < MID)),
    "M3": ("market cap $2B+", lambda d: d["mcap"] >= MID),
    "P1": ("bought 0.05%+ of the company", lambda d: d["buy_pct"] >= 0.0005), "P2": ("bought 0.2%+ of the company", lambda d: d["buy_pct"] >= 0.002),
    "N1": ("share count up at most 2% in a year", lambda d: d["dil"] <= 0.02), "N2": ("share count down 2%+ (buying back)", lambda d: d["dil"] <= -0.02),
    "N3": ("share count up 20%+ (diluter)", lambda d: d["dil"] >= 0.20),
    "V1": ("equity 0.5+ of market cap", lambda d: d["bm"] >= 0.5), "V2": ("equity above market cap (below book)", lambda d: d["bm"] >= 1.0),
    "V3": ("equity under 0.2 of market cap or negative", lambda d: d["bm"] < 0.2),
    "F1": ("profitable last year", lambda d: d["ni"] > 0), "F2": ("operating cash flow positive", lambda d: d["cfo"] > 0), "F3": ("a loss last year", lambda d: d["ni"] <= 0),
    "C1": ("cash flow positive or 2+ years of cash", lambda d: (d["cfo"] > 0) | (d["runway"] >= 2)), "C2": ("under 1 year of cash", lambda d: d["runway"] < 1),
    "E1": ("net income 5%+ of market cap", lambda d: d["ey"] >= 0.05),
    "Q1": ("profitable and no dilution", lambda d: (d["ni"] > 0) & (d["dil"] <= 0.02)),
    "Q2": ("profitable, no dilution, equity 0.5+ of cap", lambda d: (d["ni"] > 0) & (d["dil"] <= 0.02) & (d["bm"] >= 0.5)),
    "Q3": ("under $300M and profitable", lambda d: (d["mcap"] < SMALL) & (d["ni"] > 0)),
}
GATES = {
    "none": ("every stock in the universe", lambda d: pd.Series(True, index=d.index)),
    "G1": ("top fifth of 12-1 month momentum", lambda d: top(d["mom_r"], 0.8)), "G2": ("top tenth of 12-1 month momentum", lambda d: top(d["mom_r"], 0.9)),
    "G3": ("within 5% of the 52-week high", lambda d: d["off_high"] >= -0.05), "G4": ("bottom fifth of the 21-day return", lambda d: low(d["rev_r"], 0.2)),
    "G5": ("bottom fifth of volatility", lambda d: low(d["vol_r"], 0.2)), "G6": ("above the 200-day average", lambda d: d["up200"] == 1),
    "G7": ("top fifth of equity / market cap", lambda d: top(d["bm_r"], 0.8)), "G8": ("top fifth of net income / market cap", lambda d: top(d["ey_r"], 0.8)),
    "G9": ("profitable last year", lambda d: d["ni"] > 0), "G10": ("top fifth of net income / equity", lambda d: top(d["roe_r"], 0.8)),
    "G11": ("share count down 2%+ in a year", lambda d: d["dil"] <= -0.02), "G12": ("share count up at most 2%", lambda d: d["dil"] <= 0.02),
    "G13": ("share count up 20%+", lambda d: d["dil"] >= 0.20), "G14": ("bottom fifth of asset growth", lambda d: low(d["ag_r"], 0.2)),
    "G15": ("bottom fifth of accruals", lambda d: low(d["accr_r"], 0.2)),
    "G16": ("market cap under $300M", lambda d: d["mcap"] < SMALL), "G17": ("market cap $300M-$2B", lambda d: (d["mcap"] >= SMALL) & (d["mcap"] < MID)),
    "G18": ("market cap $2B+", lambda d: d["mcap"] >= MID),
    "G19": ("bottom fifth of % of shares short", lambda d: low(d["si_r"], 0.2)), "G20": ("10%+ of shares short", lambda d: d["si_pct"] >= 0.10),
    "G21": ("officer or director bought in the last 90 days (score 4+)", lambda d: d["ins"] == 1),
    "G22": ("profitable, top 40% equity / cap, top 40% momentum", lambda d: (d["ni"] > 0) & top(d["bm_r"], 0.6) & top(d["mom_r"], 0.6)),
    "G23": ("top fifth of income / cap and of income / equity", lambda d: top(d["ey_r"], 0.8) & top(d["roe_r"], 0.8)),
    "G24": ("profitable, cash flow above income, no dilution", lambda d: (d["ni"] > 0) & (d["cfo"] > 0) & (d["cfo"] > d["ni"]) & (d["dil"] <= 0.02)),
    "G25": ("buying back, profitable, top 40% momentum", lambda d: (d["dil"] <= -0.02) & (d["ni"] > 0) & top(d["mom_r"], 0.6)),
    "G26": ("near the 52-week high, profitable, no dilution", lambda d: (d["off_high"] >= -0.05) & (d["ni"] > 0) & (d["dil"] <= 0.02)),
    "G27": ("under $2B, profitable, top 40% equity / cap, no dilution", lambda d: (d["mcap"] < MID) & (d["ni"] > 0) & top(d["bm_r"], 0.6) & (d["dil"] <= 0.02)),
    "G28": ("G22 with an insider purchase", lambda d: (d["ni"] > 0) & top(d["bm_r"], 0.6) & top(d["mom_r"], 0.6) & (d["ins"] == 1)),
    "G29": ("G27 with an insider purchase", lambda d: (d["mcap"] < MID) & (d["ni"] > 0) & top(d["bm_r"], 0.6) & (d["dil"] <= 0.02) & (d["ins"] == 1)),
    "G30": ("top 40% income / cap, profitable, % short below the median", lambda d: top(d["ey_r"], 0.6) & (d["ni"] > 0) & low(d["si_r"], 0.5)),
    "G31": ("top fifth equity / cap, 50%+ below the high, cash flow positive", lambda d: top(d["bm_r"], 0.8) & (d["off_high"] <= -0.5) & (d["cfo"] > 0)),
    "G32": ("30%+ below the high, profitable, cash flow positive, no dilution, volatility 40%+",
            lambda d: (d["off_high"] <= -0.3) & (d["ni"] > 0) & (d["cfo"] > 0) & (d["dil"] <= 0.02) & (d["vol63"] >= 0.4)),
}


def quarters(first, today):
    y, q = first
    while (y, q) <= (today.year, (today.month - 1) // 3 + 1):
        yield y, q
        y, q = (y, q + 1) if q < 4 else (y + 1, 1)


def download(say=None, recent=3):
    from insider import edgar
    old = pd.read_parquet(FUND) if FUND.exists() else pd.DataFrame(columns=["cik", "name", "end", "val", "label"])
    today = pd.Timestamp.today()
    qs = [f"{y}Q{q}I" for y, q in quarters(FIRST_Q, today)]
    ys = [str(y) for y in range(FIRST_Y, today.year)]
    todo = [(n, t, lab, k >= len(qs) - recent) for n, t in QUARTERLY.items() for k, lab in enumerate(qs)]
    todo += [(n, t, lab, k >= len(ys) - 1) for n, t in ANNUAL.items() for k, lab in enumerate(ys)]
    have, new, done = set(zip(old["name"], old["label"])), [], 0

    def save():
        nonlocal old, new
        if new:
            fresh = pd.concat(new, ignore_index=True)
            keys = set(zip(fresh["name"], fresh["label"]))
            keep = [k not in keys for k in zip(old["name"], old["label"])]
            old = pd.concat([old[keep], fresh], ignore_index=True)
            old.to_parquet(FUND, index=False)
            new = []
    for name, tag, label, again in todo:
        if (name, label) in have and not again:
            continue
        body = edgar.fetch(FRAME.format(tag, label))
        if not body:
            continue
        d = pd.DataFrame(json.loads(body)["data"])
        if d.empty:
            continue
        new.append(pd.DataFrame(dict(cik=d["cik"].astype("int64"), name=name, end=pd.to_datetime(d["end"]), val=d["val"].astype(float), label=label)))
        done += 1
        if say:
            say(f"{name} {label}: {len(d)} companies")
        if len(new) >= 40:
            save()
    save()
    return done


def asof(keys, table, lag, age):
    t = table.assign(avail=(table["end"] + pd.Timedelta(days=lag)).astype("datetime64[ns]"), cik=table["cik"].astype("int64")).sort_values("avail")
    m = pd.merge_asof(keys[["cik", "date", "row"]], t[["cik", "avail", "end", "val"]], left_on="date", right_on="avail", by="cik")
    old = (m["date"] - m["end"]).dt.days > age
    m["val"] = np.where(old, np.nan, m["val"])
    m["end"] = m["end"].where(~old)
    return m.set_index("row")[["val", "end"]]


def tables():
    from insider import shorts
    f = pd.read_parquet(FUND)
    sh = pd.read_parquet(shorts.SHARES).rename(columns={"shares": "val"})[["cik", "end", "val"]]
    sh = sh[sh["val"] >= MIN_SHARES]
    t = {"shares": sh, **{n: g[["cik", "end", "val"]] for n, g in f.groupby("name") if n not in REVENUE}}
    rev = f[f["name"].isin(REVENUE) & (f["val"] >= 0)]
    if len(rev):
        t["rev"] = rev.groupby(["cik", "end"], as_index=False)["val"].max()
    return t


def features(keys, tabs=None):
    tabs = tabs or tables()
    k = pd.DataFrame(dict(cik=pd.to_numeric(keys["cik"], errors="coerce").fillna(-1).astype("int64").to_numpy(),
                          date=pd.to_datetime(keys["date"]).to_numpy().astype("datetime64[ns]"), row=np.arange(len(keys)))).sort_values("date")
    back = k.assign(date=k["date"] - pd.Timedelta(days=365))
    px = pd.Series(pd.to_numeric(keys["px"], errors="coerce").to_numpy(), index=np.arange(len(keys)))

    def pair(name, lag, age):
        now, then = asof(k, tabs[name], lag, age), asof(back, tabs[name], lag, age)
        gap = (now["end"] - then["end"]).dt.days
        ok = gap.between(*YEAR_GAP) & (then["val"] > 0)
        return now["val"], pd.Series(np.where(ok, now["val"] / then["val"] - 1, np.nan), index=now.index)
    shares, dil = pair("shares", SH_LAG, Q_AGE)
    assets, ag = pair("assets", Q_LAG, Q_AGE)
    equity, cash = asof(k, tabs["equity"], Q_LAG, Q_AGE)["val"], asof(k, tabs["cash"], Q_LAG, Q_AGE)["val"]
    ni, cfo = asof(k, tabs["ni"], Y_LAG, Y_AGE)["val"], asof(k, tabs["cfo"], Y_LAG, Y_AGE)["val"]
    o = pd.DataFrame(dict(shares=shares, dil=dil, assets=assets, ag=ag, equity=equity, cash=cash, ni=ni, cfo=cfo)).reindex(np.arange(len(keys)))
    if "rev" in tabs:
        rev, rev_g = pair("rev", Y_LAG, Y_AGE)
        o["sales"], o["sales_g"] = rev.reindex(o.index), rev_g.reindex(o.index)
    else:
        o["sales"], o["sales_g"] = np.nan, np.nan
    with np.errstate(divide="ignore", invalid="ignore"):
        o["mcap"] = np.where(o["shares"] > 0, o["shares"] * px, np.nan)
        o["bm"] = o["equity"] / o["mcap"]
        o["ey"] = o["ni"] / o["mcap"]
        o["roe"] = np.where(o["equity"] > 0, o["ni"] / o["equity"], np.nan)
        o["accr"] = np.where(o["assets"] > 0, (o["ni"] - o["cfo"]) / o["assets"], np.nan)
        o["runway"] = np.where(o["cfo"].isna(), np.nan, np.where(o["cfo"] < 0, o["cash"] / -o["cfo"], np.inf))
    o.index = keys.index
    return o


def live(recent, today=None):
    try:
        keys = pd.DataFrame(dict(cik=recent["issuer_cik"], date=pd.Timestamp(today or pd.Timestamp.today()).normalize(), px=recent["last_px"]), index=recent.index)
        f = features(keys)
        return pd.DataFrame(dict(mcap=f["mcap"], dil=f["dil"], profit=np.where(f["ni"].isna(), np.nan, (f["ni"] > 0).astype(float)),
                                 runway=f["runway"].replace(np.inf, 99.0), bm=f["bm"]), index=recent.index)
    except Exception:
        return pd.DataFrame({c: np.nan for c in COLS}, index=recent.index)


def refresh(say=None):
    try:
        download(say=say)
    except Exception as e:
        return [f"company figures: {type(e).__name__}"]
    return []


def cik_map(p):
    t = pd.read_parquet(DERIVED / "insider_trades.parquet", columns=["ticker", "issuer_cik", "filing_date"]).dropna()
    t = t[t["ticker"].isin(set(p.syms))]
    t = t.assign(m=t["filing_date"].dt.to_period("M")).drop_duplicates(["ticker", "issuer_cik", "m"])
    t = t.assign(cik=pd.to_numeric(t["issuer_cik"], errors="coerce")).dropna(subset=["cik"])
    return t.assign(cik=t["cik"].astype("int64"), filing_date=t["filing_date"].astype("datetime64[ns]"), ticker=t["ticker"].astype(str))[
        ["ticker", "filing_date", "cik"]].sort_values("filing_date")


def universe(p, hist, a, min_vol=MIN_VOL, min_px=MIN_PX, last=LAST_LIST):
    from insider import best, shorts
    from insider.panel import rolling_mean_prev
    from insider.spreads import OUT as SPREADS
    q = pd.read_parquet(SPREADS)
    q["rt"] = (q["spread_open"] + q["spread_close"]) / 2
    by_cell = q.groupby("cell")["rt"].median()
    rt = np.full(int(p.cell.max()) + 1, float(q["rt"].median()))
    for c, v in by_cell.items():
        if 0 <= int(c) < len(rt):
            rt[int(c)] = v
    ma = rolling_mean_prev(p.cf, 200, 150)
    n, syms = len(p.dates), np.array(p.syms)
    ret = {h: p.ret(h) for h in HORIZONS}
    ctrl = {h: p.ctrl(h) for h in HORIZONS}
    iwm = {h: p.bench("IWM", h) for h in HORIZONS}
    parts = []
    for d in best.month_ends(p.dates, FIRST_LIST, last):
        t = int(p.dates.get_loc(d))
        ei = t + 1
        if ei >= n or t < 253:
            continue
        px, cell = p.crf[t], p.cell[ei]
        with np.errstate(invalid="ignore"):
            ok = (p.dv20[ei] >= min_vol) & (px >= min_px) & (cell >= 0) & (p.o[ei] > 0)
        j = np.flatnonzero(ok)
        if not len(j):
            continue
        start = hist.seg[t, j].astype(np.int64)
        w = p.cf[t - 252:t + 1, j].astype(np.float64)
        rows = np.arange(t - 252, t + 1)[:, None]
        w[rows < start[None, :]] = np.nan
        with np.errstate(invalid="ignore", divide="ignore", all="ignore"):
            last = w[-1]
            mom = w[-22] / w[0] - 1
            rev = last / w[-22] - 1
            pre63 = last / w[-64] - 1
            off_high = last / np.nanmax(w[1:], axis=0) - 1
            lr = np.diff(np.log(w[-64:]), axis=0)
            vol = np.where((~np.isnan(lr)).sum(axis=0) >= 40, np.nanstd(lr, axis=0) * np.sqrt(252), np.nan)
            avg = ma[ei, j]
            up = np.where(np.isnan(avg), np.nan, (last > avg).astype(float))
        e = np.full(len(j), ei)
        cost = np.maximum(rt[cell[j]], np.where(px[j] < 1, 0.0001, 0.01) / px[j]) + 0.0005
        g = dict(ticker=syms[j], col=j, ei=ei, list_date=d, filing_date=d, entry_date=p.dates[ei], px=px[j].astype(np.float64), dv20=p.dv20[ei, j].astype(np.float64),
                 cost_q=cost, mom=mom, rev=rev, pre63=pre63, off_high=off_high, vol63=vol, up200=up,
                 split_recent=hist.had(e, j, "any", RECENT_SPLIT), split_ever=hist.had(e, j, "any", None))
        for h in HORIZONS:
            r = ret[h][ei, j].astype(np.float64)
            g[f"r{h}"], g[f"car{h}"], g[f"iwm{h}"] = r, r - ctrl[h][ei, cell[j]], r - iwm[h][ei]
        parts.append(pd.DataFrame(g))
    u = pd.concat(parts, ignore_index=True)
    names = a.dropna(subset=["issuer_name"]).drop_duplicates("ticker", keep="last").set_index("ticker")["issuer_name"]
    funds = set(names[names.str.contains(best.FUND_RE)].index)
    u = u[~u["ticker"].isin(funds) & ~u["split_recent"]].reset_index(drop=True)
    left = u[["ticker", "list_date"]].assign(row=np.arange(len(u)), list_date=u["list_date"].astype("datetime64[ns]"), ticker=u["ticker"].astype(str)).sort_values("list_date")
    m = pd.merge_asof(left, cik_map(p), left_on="list_date", right_on="filing_date", by="ticker", direction="nearest", tolerance=pd.Timedelta(days=CIK_REACH))
    u["cik"] = m.set_index("row")["cik"].reindex(np.arange(len(u))).to_numpy()
    f = features(pd.DataFrame(dict(cik=u["cik"], date=u["list_date"], px=u["px"]), index=u.index))
    u = pd.concat([u, f], axis=1)
    s = shorts.attach(pd.DataFrame(dict(ticker=u["ticker"], cik=u["cik"], date=u["list_date"]), index=u.index))
    u["si_pct"] = s["si_pct"]
    b = a[(a["score"] >= 4) & (a["any_officer"].astype(bool) | a["any_director"].astype(bool))][["ticker", "filing_date"]]
    b = b.assign(filing_date=b["filing_date"].astype("datetime64[ns]"), ticker=b["ticker"].astype(str)).sort_values("filing_date").rename(columns={"filing_date": "bought"})
    m = pd.merge_asof(left, b, left_on="list_date", right_on="bought", by="ticker", tolerance=pd.Timedelta(days=90))
    u["ins"] = m.set_index("row")["bought"].reindex(np.arange(len(u))).notna().astype(int).to_numpy()
    pos = lambda col, cond=None: (u[col] if cond is None else u[col].where(cond)).groupby(u["list_date"]).rank(pct=True)
    u["mom_r"], u["rev_r"], u["vol_r"] = pos("mom"), pos("rev"), pos("vol63")
    u["bm_r"], u["ey_r"], u["roe_r"] = pos("bm", u["equity"] > 0), pos("ey", u["ni"] > 0), pos("roe")
    u["ag_r"], u["accr_r"], u["si_r"] = pos("ag"), pos("accr"), pos("si_pct")
    return u


def list_rules(u):
    return ~u["split_ever"] & (u["pre63"] < 0.30) & (u["off_high"] <= -0.20) & (u["vol63"] >= 0.40)


def measure(sel, h, p=None, pk=None, seg=None):
    from insider import best, movers
    from insider.study import HOLDOUT, PRIMARY, stats, window
    r = best.measure(sel, h)
    for lab, w in (("prim", PRIMARY), ("hold", HOLDOUT)):
        x = window(sel, w)
        g, raw = stats(x, h, net=False, cost="cost_q"), x[f"r{h}"].dropna()
        r[f"gross_{lab}"] = g.get("mean")
        r[f"raw_{lab}"] = float(raw.mean()) if len(raw) else None
    if p is not None:
        r.update(movers.tails(sel, p, pk, seg))
    return r


def cut(d, gates, key):
    return d[gates[key][1](d).fillna(False).astype(bool)]


def by_year(sel, h):
    x = (sel[f"car{h}"] - sel["cost_q"]).groupby(sel["entry_date"].dt.year).agg(["mean", "size"]).dropna()
    return [dict(year=int(y), net=float(r["mean"]), n=int(r["size"])) for y, r in x.iterrows()]


def study():
    from insider import best, movers, multibagger as mb, splits, toplist
    from insider.panel import Panel
    p = Panel()
    hist = splits.History(p.c, p.cr)
    seg = mb.segments(p, False)
    pk = mb.peaks(p, seg, (movers.H,))
    a = toplist.score(pd.read_parquet(DERIVED / "events_attached.parquet"))
    rows, extra = [], {}

    def add(part, order, key, label, sel, h):
        rows.append(dict(part=part, order=order, gate=key, label=label, h=h, **measure(sel, h, p, pk, seg)))
    ev = best.candidates(a, p)
    cik = a[["ticker", "filing_date", "issuer_cik"]].rename(columns={"filing_date": "filed"}).drop_duplicates(["ticker", "filed"])
    ev = ev.merge(cik, on=["ticker", "filed"], how="left")
    ei, ci = ev["ei"].to_numpy(), ev["col"].to_numpy()
    ev["off_high"], ev["vol63"], _ = movers.features(p, ei, ci)
    ev = ev[~hist.had(ei, ci, "any", None)]
    f = features(pd.DataFrame(dict(cik=ev["issuer_cik"], date=ev["list_date"], px=ev["px"]), index=ev.index))
    ev = pd.concat([ev, f], axis=1)
    ev["buy_pct"] = ev["value_mkt"] / ev["mcap"]
    plain = ev[best.eligible(ev) & best.calm(ev)]
    known = ev[ev["mcap"].notna() & ev["equity"].notna() & ev["ni"].notna()]
    sets = (("Fresh 20 as on the page", lambda d: best.picks(d[movers.wanted(d)], best.FRESH, best.SIZE)),
            ("Fresh 20 without the 20% / 40% rule", lambda d: best.picks(d, best.FRESH, best.SIZE)),
            ("every eligible insider purchase", lambda d: movers.every(d)))
    for order, pick in sets:
        for key, (label, _) in INSIDER_GATES.items():
            sel = pick(cut(known, INSIDER_GATES, key))
            for h in HORIZONS:
                add("insider", order, key, label, sel, h)
    k = known[best.eligible(known) & best.calm(known)]
    extra["insider_coverage"], extra["insider_eligible"] = float(len(k) / max(1, len(plain))), int(len(plain))
    u = universe(p, hist, a)
    extra["universe_rows"], extra["universe_lists"] = int(len(u)), int(u["list_date"].nunique())
    extra["universe_per_list"] = float(len(u) / max(1, u["list_date"].nunique()))
    extra["with_company_figures"] = float((u["mcap"].notna() & u["equity"].notna() & u["ni"].notna()).mean())
    extra["list_rules_per_list"] = float(list_rules(u).sum() / max(1, u["list_date"].nunique()))
    for order, base in (("all stocks", u), ("my list rules", u[list_rules(u)])):
        for key, (label, _) in GATES.items():
            sel = cut(base, GATES, key)
            for h in HORIZONS:
                add("all", order, key, label, sel, h)
    t = pd.DataFrame(rows)
    t["passes"] = t["passes"].astype(bool) & (t["gate"] != "none")
    years, sizes = [], []
    near = t[(t["gate"] != "none") & (t["t_prim"].fillna(0) >= 2) & (t["t_hold"].fillna(0) >= 2) & (t["net_prim"].fillna(0) > 0) & (t["net_hold"].fillna(0) > 0)]
    for r in near.to_dict("records"):
        if r["part"] != "all":
            continue
        base = u if r["order"] == "all stocks" else u[list_rules(u)]
        sel = cut(base, GATES, r["gate"])
        years.append(dict(order=r["order"], gate=r["gate"], h=r["h"], years=by_year(sel, r["h"])))
        for name, m in (("under $300M", sel["mcap"] < SMALL), ("$300M-$2B", (sel["mcap"] >= SMALL) & (sel["mcap"] < MID)), ("$2B+", sel["mcap"] >= MID)):
            sizes.append(dict(order=r["order"], gate=r["gate"], h=r["h"], size=name, **best.measure(sel[m.fillna(False)], r["h"])))
    doc = dict(trials=int((t["gate"] != "none").sum()), passes=int(t["passes"].sum()), near=int(len(near)), **extra, rows=json.loads(t.to_json(orient="records")),
               near_years=years, near_sizes=json.loads(pd.DataFrame(sizes).to_json(orient="records")) if sizes else [])
    OUT.write_text(json.dumps(doc, indent=1))
    return doc


def meta():
    if not OUT.exists():
        return {}
    j = json.loads(OUT.read_text())
    keep = ("n_prim", "n_hold", "net_prim", "net_hold", "up50_prim", "up50_hold", "down30_prim", "down30_hold", "end_prim", "end_hold")
    pick = lambda gate: next(({k: r.get(k) for k in keep} for r in j["rows"]
                              if r["part"] == "insider" and r["order"] == "Fresh 20 as on the page" and r["gate"] == gate and r["h"] == 63), None)
    return dict(trials=j["trials"], passes=j["passes"], near=j["near"], page={g: pick(g) for g in ("none", "F1", "F3", "N3", "C2", "M1", "Q1")})


if __name__ == "__main__":
    say = lambda s: print(s, flush=True)
    if "update" in sys.argv:
        from insider import shorts
        print("share frames", shorts.update_shares(say=say), "figure frames", download(say=say))
    else:
        pd.set_option("display.width", 360)
        pd.set_option("display.max_rows", 400)
        d = study()
        t = pd.DataFrame(d["rows"])
        cols = ["part", "order", "gate", "h", "n_prim", "n_hold", "net_prim", "net_hold", "gross_prim", "gross_hold", "median_prim", "median_hold", "t_prim", "t_hold",
                "t5_prim", "t5_hold", "vs_iwm_prim", "vs_iwm_hold", "up50_prim", "up50_hold", "down30_prim", "down30_hold", "end_prim", "end_hold", "passes"]
        print(t[cols].to_string(index=False, float_format=lambda v: f"{v:.3f}"))
        print({k: v for k, v in d.items() if k not in ("rows", "near_years", "near_sizes")})
        print(json.dumps(d["near_years"])[:3000])
