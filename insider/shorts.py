import io
import json
import sys
import time
import urllib.error
import urllib.request

import numpy as np
import pandas as pd

from insider.paths import DERIVED, RESULTS

FILE = "https://cdn.finra.org/equity/otcmarket/biweekly/shrt{:%Y%m%d}.csv"
FRAME = "https://data.sec.gov/api/xbrl/frames/{}/shares/CY{}Q{}I.json"
TAGS = ("dei/EntityCommonStockSharesOutstanding", "us-gaap/CommonStockSharesOutstanding")
SI = DERIVED / "short_interest.parquet"
SHARES = DERIVED / "shares_outstanding.parquet"
OUT = RESULTS / "shorts_study.json"
FIRST, FIRST_QUARTER, FIRST_LIST = "2018-01-01", (2015, 1), "2018-03-01"
PUB_LAG, SHARE_LAG, SHARE_MAX_AGE, CHG_MAX_GAP, BACK = 14, 15, 400, 50, 5
H, MORE = 252, 1.25
MIN_SHARES = 1e6
COLS = ["short_pct", "short_days", "short_chg", "short_date"]
GATES = {
    "none": ("no extra rule", lambda d: pd.Series(True, index=d.index)),
    "S1": ("5%+ of shares short", lambda d: d["si_pct"] >= 0.05), "S2": ("10%+ of shares short", lambda d: d["si_pct"] >= 0.10),
    "S3": ("20%+ of shares short", lambda d: d["si_pct"] >= 0.20), "S4": ("under 2% of shares short", lambda d: d["si_pct"] < 0.02),
    "D1": ("5+ days to cover", lambda d: d["dtc"] >= 5), "D2": ("10+ days to cover", lambda d: d["dtc"] >= 10),
    "D3": ("under 2 days to cover", lambda d: d["dtc"] < 2),
    "R1": ("short interest up 20%+ in a month", lambda d: d["si_chg"] >= 0.20), "R2": ("short interest down 20%+ in a month", lambda d: d["si_chg"] <= -0.20),
    "X1": ("10%+ short and 5+ days to cover", lambda d: (d["si_pct"] >= 0.10) & (d["dtc"] >= 5)),
    "X2": ("10%+ short and up over the last 21 days", lambda d: (d["si_pct"] >= 0.10) & (d["pre21"] > 0)),
    "X3": ("10%+ short and short interest up 20%+", lambda d: (d["si_pct"] >= 0.10) & (d["si_chg"] >= 0.20)),
}
EVERY = ("S2", "S3", "D2")
LOOSE = ("S2", "S4")


def grab(url):
    for n in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=90) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                return None
            time.sleep(5 * (n + 1))
        except Exception:
            time.sleep(5 * (n + 1))
    return None


def parse(body):
    t = pd.read_csv(io.BytesIO(body), sep="|", dtype=str, quoting=3, on_bad_lines="skip", encoding_errors="replace")
    t.columns = [c.strip('"') for c in t.columns]
    t = t.apply(lambda c: c.str.strip('"'))
    d = pd.DataFrame(dict(symbol=t["symbolCode"].str.strip(), settle=pd.to_datetime(t["settlementDate"], errors="coerce"),
                          short=pd.to_numeric(t["currentShortPositionQuantity"], errors="coerce"),
                          adv=pd.to_numeric(t["averageDailyVolumeQuantity"], errors="coerce"),
                          dtc=pd.to_numeric(t["daysToCoverQuantity"], errors="coerce")))
    return d.dropna(subset=["symbol", "settle", "short"])


def periods(first, last):
    out = []
    for m in pd.period_range(first, last, freq="M"):
        mid, end = pd.Timestamp(m.year, m.month, 15), m.end_time.normalize()
        for anchor in (mid, end):
            days = [d for d in pd.bdate_range(anchor - pd.Timedelta(days=9), anchor)][-BACK:][::-1]
            out.append((anchor, days))
    return [(a, d) for a, d in out if pd.Timestamp(first) <= a <= pd.Timestamp(last)]


def update(last=None, say=None):
    old = pd.read_parquet(SI) if SI.exists() else pd.DataFrame(columns=["symbol", "settle", "short", "adv", "dtc"])
    have = set(pd.DatetimeIndex(old["settle"]).unique()) if len(old) else set()
    start = (max(have) + pd.Timedelta(days=1)) if have else pd.Timestamp(FIRST)
    last = pd.Timestamp(last) if last is not None else pd.Timestamp.today().normalize()
    new, found = [], 0

    def save():
        nonlocal old, new
        if new:
            old = pd.concat([old] + new, ignore_index=True).drop_duplicates(["symbol", "settle"], keep="last").sort_values(["symbol", "settle"])
            old.to_parquet(SI, index=False)
            new = []
    for anchor, days in periods(start, last):
        if any(d in have for d in days):
            continue
        for d in days:
            if d > last:
                continue
            body = grab(FILE.format(d))
            if body:
                part = parse(body)
                new.append(part)
                found += 1
                if len(new) >= 25:
                    save()
                if say:
                    say(f"short interest {d:%Y-%m-%d}: {len(part)} rows")
                break
    save()
    return found


def quarters(first, today):
    y, q = first
    while (y, q) <= (today.year, (today.month - 1) // 3 + 1):
        yield y, q
        y, q = (y, q + 1) if q < 4 else (y + 1, 1)


def update_shares(say=None, recent=2):
    from insider import edgar
    old = pd.read_parquet(SHARES) if SHARES.exists() else pd.DataFrame(columns=["cik", "end", "shares", "q", "src"])
    todo = list(quarters(FIRST_QUARTER, pd.Timestamp.today()))
    have, new = set(old["q"]), []
    for k, (y, q) in enumerate(todo):
        label = f"{y}Q{q}"
        if label in have and k < len(todo) - recent:
            continue
        for src, tag in enumerate(TAGS):
            body = edgar.fetch(FRAME.format(tag, y, q))
            if not body:
                continue
            d = pd.DataFrame(json.loads(body)["data"])
            if d.empty:
                continue
            new.append(pd.DataFrame(dict(cik=d["cik"].astype("int64"), end=pd.to_datetime(d["end"]), shares=d["val"].astype(float), q=label, src=src)))
        if say:
            say(f"shares outstanding {label}")
    if new:
        fresh = pd.concat(new, ignore_index=True)
        old = pd.concat([old[~old["q"].isin(set(fresh["q"]))], fresh], ignore_index=True)
        old = old[old["shares"] > 0].sort_values(["cik", "q", "src"]).drop_duplicates(["cik", "q"], keep="first")
        old.to_parquet(SHARES, index=False)
    return len(new)


def tables():
    si = pd.read_parquet(SI) if SI.exists() else pd.DataFrame(columns=["symbol", "settle", "short", "adv", "dtc"])
    sh = pd.read_parquet(SHARES) if SHARES.exists() else pd.DataFrame(columns=["cik", "end", "shares", "q", "src"])
    return prepare(si, sh)


def prepare(si, sh):
    si = si.sort_values(["symbol", "settle"]).copy()
    g = si.groupby("symbol")
    before, when = g["short"].shift(2), g["settle"].shift(2)
    ok = ((si["settle"] - when).dt.days <= CHG_MAX_GAP) & (before > 0)
    si["si_chg"] = np.where(ok, si["short"] / before - 1, np.nan)
    si["avail"] = si["settle"] + pd.Timedelta(days=PUB_LAG)
    sh = sh[sh["shares"] >= MIN_SHARES]
    sh = sh.assign(cik=sh["cik"].astype("int64"), avail=sh["end"] + pd.Timedelta(days=SHARE_LAG))
    return si.sort_values("avail"), sh.sort_values("avail")


def attach(keys, si=None, sh=None):
    if si is None or sh is None:
        si, sh = tables()
    k = pd.DataFrame(dict(ticker=keys["ticker"].astype(str).to_numpy(), cik=pd.to_numeric(keys["cik"], errors="coerce").fillna(-1).astype("int64").to_numpy(),
                          date=pd.to_datetime(keys["date"]).to_numpy(), row=np.arange(len(keys)))).sort_values("date")
    k["date"] = k["date"].astype("datetime64[ns]")
    a = pd.merge_asof(k, si.assign(avail=si["avail"].astype("datetime64[ns]"))[["symbol", "avail", "settle", "short", "dtc", "si_chg"]],
                      left_on="date", right_on="avail", left_by="ticker", right_by="symbol")
    a = pd.merge_asof(a.drop(columns=["avail"]), sh.assign(avail=sh["avail"].astype("datetime64[ns]"))[["cik", "avail", "end", "shares"]],
                      left_on="date", right_on="avail", by="cik")
    stale = (a["date"] - a["settle"]).dt.days > 2 * CHG_MAX_GAP
    old = (a["date"] - a["end"]).dt.days > SHARE_MAX_AGE
    pct = np.where(stale | old, np.nan, a["short"] / a["shares"])
    a["si_pct"] = np.where(pct > 1, np.nan, pct)
    for c in ("dtc", "si_chg"):
        a[c] = np.where(stale, np.nan, a[c])
    a["si_date"] = a["settle"].where(~stale)
    a = a.sort_values("row")
    return pd.DataFrame({c: a[c].to_numpy() for c in ("si_pct", "dtc", "si_chg", "si_date")}, index=keys.index)


def live(recent, today=None):
    try:
        keys = pd.DataFrame(dict(ticker=recent["ticker"], cik=recent["issuer_cik"], date=pd.Timestamp(today or pd.Timestamp.today()).normalize()), index=recent.index)
        f = attach(keys)
    except Exception:
        return pd.DataFrame(dict(short_pct=np.nan, short_days=np.nan, short_chg=np.nan, short_date=""), index=recent.index)
    return pd.DataFrame(dict(short_pct=f["si_pct"], short_days=f["dtc"], short_chg=f["si_chg"],
                             short_date=pd.to_datetime(f["si_date"]).dt.strftime("%Y-%m-%d").fillna("")), index=recent.index)


def refresh(say=None):
    done = []
    for name, job in (("short interest", update), ("shares outstanding", update_shares)):
        try:
            job(say=say)
        except Exception as e:
            done.append(f"{name}: {type(e).__name__}")
    return done


def study():
    from insider import best, movers, multibagger as mb, splits, toplist
    from insider.panel import Panel
    p = Panel()
    hist = splits.History(p.c, p.cr)
    seg = mb.segments(p, False)
    pk = mb.peaks(p, seg, (H,))
    a = toplist.score(pd.read_parquet(DERIVED / "events_attached.parquet"))
    ev = best.candidates(a, p, first=FIRST_LIST)
    cik = a[["ticker", "filing_date", "issuer_cik"]].rename(columns={"filing_date": "filed"}).drop_duplicates(["ticker", "filed"])
    ev = ev.merge(cik, on=["ticker", "filed"], how="left")
    ei, ci = ev["ei"].to_numpy(), ev["col"].to_numpy()
    ev["off_high"], ev["vol63"], _ = movers.features(p, ei, ci)
    ev = ev[~hist.had(ei, ci, "any", None)]
    f = attach(pd.DataFrame(dict(ticker=ev["ticker"], cik=ev["issuer_cik"], date=ev["list_date"]), index=ev.index))
    ev = ev.assign(si_pct=f["si_pct"], dtc=f["dtc"], si_chg=f["si_chg"])
    plain = ev[best.eligible(ev) & best.calm(ev)]
    known = ev[ev["si_pct"].notna() & ev["dtc"].notna()]
    base = known[movers.wanted(known)]
    rows = []

    def add(order, key, sel):
        rows.append(dict(order=order, gate=key, label=GATES[key][0], **best.measure(sel, best.HOLD), **movers.tails(sel, p, pk, seg)))

    def cut(d, key):
        return d[GATES[key][1](d).fillna(False).astype(bool)]
    for order, rule in (("Fresh", best.FRESH), ("Best", best.CALM)):
        for key in GATES:
            add(order, key, best.picks(cut(base, key), rule, best.SIZE))
    for key in ("none",) + EVERY:
        add("every eligible purchase", key, movers.every(cut(base, key)))
    for order, rule in (("Fresh, without the 20% / 40% rule", best.FRESH), ("Best, without the 20% / 40% rule", best.CALM)):
        for key in ("none",) + LOOSE:
            add(order, key, best.picks(cut(known, key), rule, best.SIZE))
    t = pd.DataFrame(rows)
    ref = t[t["gate"] == "none"].set_index("order")
    t["more_movers"] = [bool(g != "none" and all(pd.notna(r.get(f"up50_{w}")) and pd.notna(ref.at[o, f"up50_{w}"]) and r[f"up50_{w}"] >= MORE * ref.at[o, f"up50_{w}"]
                                                 for w in ("prim", "hold"))) for o, g, r in zip(t["order"], t["gate"], t.to_dict("records"))]
    k = known[best.eligible(known) & best.calm(known)]
    q = k["si_pct"].quantile([0.25, 0.5, 0.75, 0.9]).round(4).to_dict()
    doc = dict(first_list=FIRST_LIST, days=H, trials=int((t["gate"] != "none").sum()), more=int(t["more_movers"].sum()), passes=int(t["passes"].sum()),
               coverage=float(len(k) / max(1, len(plain))), eligible=int(len(plain)), quartiles={str(a): float(b) for a, b in q.items()},
               rows=json.loads(t.to_json(orient="records")))
    OUT.write_text(json.dumps(doc, indent=1))
    return doc


def meta():
    if not OUT.exists():
        return {}
    j = json.loads(OUT.read_text())
    pick = lambda order, gate: next((r for r in j["rows"] if r["order"] == order and r["gate"] == gate), None)
    return dict(trials=j["trials"], more=j["more"], passes=j["passes"], coverage=j["coverage"], first_list=j["first_list"],
                fresh=pick("Fresh", "none"), fresh_high=pick("Fresh", "S2"), fresh_low=pick("Fresh", "S4"))


if __name__ == "__main__":
    say = lambda s: print(s, flush=True)
    if "update" in sys.argv:
        print("new short interest files", update(say=say), "share frames", update_shares(say=say))
    else:
        pd.set_option("display.width", 340)
        pd.set_option("display.max_rows", 200)
        d = study()
        t = pd.DataFrame(d["rows"])
        cols = ["order", "gate", "n_prim", "n_hold", "net_prim", "net_hold", "median_prim", "median_hold", "t_prim", "t_hold", "m_prim", "m_hold", "up50_prim", "up50_hold",
                "x2_prim", "x2_hold", "down30_prim", "down30_hold", "end_prim", "end_hold", "more_movers", "passes"]
        print(t[cols].to_string(index=False, float_format=lambda v: f"{v:.3f}"))
        print({k: v for k, v in d.items() if k != "rows"})
