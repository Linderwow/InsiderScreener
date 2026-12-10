import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

import numpy as np
import pandas as pd

from insider import activist, edgar, stakes, toplist
from insider.alpaca import keys
from insider.panel import CLIP_HI, CLIP_LO
from insider.paths import DERIVED, RESULTS

SAMPLE = DERIVED / "asap_sample.parquet"
OUT = RESULTS / "asap_study.json"
URL = "https://data.alpaca.markets/v2/stocks/{}/quotes?"
SEED, N_INSIDER, N_13D, VOL, DELAY_MIN, MAX_SPREAD, SLIP = 9, 700, 500, 1e6, 2, 0.05, 0.0005
EXITS = (1, 5, 21, 63)
PACE, WORKERS = 0.32, 6
_last = [0.0]
_lock = Lock()


def first_quote(sym, start):
    k, s = keys()
    with _lock:
        w = PACE - (time.time() - _last[0])
        if w > 0:
            time.sleep(w)
        _last[0] = time.time()
    a = start.tz_convert("UTC")
    q = dict(start=a.strftime("%Y-%m-%dT%H:%M:%SZ"), end=(a + pd.Timedelta(days=5)).strftime("%Y-%m-%dT%H:%M:%SZ"), limit=20, feed="sip", sort="asc")
    req = urllib.request.Request(URL.format(sym) + urllib.parse.urlencode(q), headers={"APCA-API-KEY-ID": k, "APCA-API-SECRET-KEY": s})
    for n in range(6):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return pick(json.loads(r.read()).get("quotes") or [])
        except urllib.error.HTTPError as e:
            if e.code in (400, 404, 422):
                return None
            time.sleep(20 if e.code == 429 else 2 ** n)
        except Exception:
            time.sleep(2 ** n)
    return None


def pick(quotes):
    for q in quotes:
        if q.get("ap", 0) > 0 and q.get("bp", 0) > 0 and q["ap"] >= q["bp"]:
            return dict(q_time=pd.Timestamp(q["t"]).tz_convert("America/New_York"), ask=float(q["ap"]), bid=float(q["bp"]), ask_size=float(q.get("as", 0)))
    return None


def session(t):
    m = t.hour * 60 + t.minute
    return "regular" if 570 <= m < 960 else "after" if 960 <= m < 1200 else "pre" if 240 <= m < 570 else "closed"


def insider_accepted(cik, acc):
    try:
        txt = edgar.fetch(f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{acc}-index-headers.html", tries=3)
    except TimeoutError:
        return pd.NaT
    return edgar.accepted_time(txt or "")


def samples(p):
    from insider import follow_study, sec
    from insider.study import HOLDOUT, PRIMARY, valid, window
    a = valid(toplist.score(pd.read_parquet(DERIVED / "events_attached.parquet")))
    a = a[~a["only_10pct"] & (a["score"] >= toplist.MIN_SCORE) & (a["dv20"] >= VOL)]
    tr = sec.load()
    tr = tr[tr["code"] == "P"].sort_values("accession")[["ticker", "filing_date", "accession", "issuer_cik"]].drop_duplicates(["ticker", "filing_date"])
    a = a.drop(columns="issuer_cik").merge(tr, on=["ticker", "filing_date"])
    st = stakes.load()
    d13 = st[st["form"] == "13D"].sort_values("accession").drop_duplicates(["ticker", "filing_date"])
    e = follow_study.priced(d13[["ticker", "filing_date"]], p)
    e = e[e["dv20"] >= VOL].merge(d13[["ticker", "filing_date", "accession", "subject_cik"]].rename(columns={"subject_cik": "issuer_cik"}), on=["ticker", "filing_date"])
    keep = ["ticker", "filing_date", "accession", "issuer_cik", "ei", "col", "cost_q", "dv20", "entry_open"]
    parts = []
    for kind, ev, n in (("insider", a, N_INSIDER), ("13d", e, N_13D)):
        for w in (PRIMARY, HOLDOUT):
            x = window(ev, w)
            parts.append(x.sample(min(n, len(x)), random_state=SEED)[keep].assign(kind=kind))
    return pd.concat(parts, ignore_index=True)


def one(r):
    t = insider_accepted(r.issuer_cik, r.accession)
    rec = dict(r._asdict(), accepted=t, q_time=pd.NaT, ask=np.nan, bid=np.nan, ask_size=np.nan)
    if pd.notna(t):
        q = first_quote(r.ticker, t.tz_localize("America/New_York") + pd.Timedelta(minutes=DELAY_MIN))
        if q:
            rec.update(q, q_time=q["q_time"].tz_localize(None))
    return rec


def collect():
    from insider.panel import Panel
    todo = samples(Panel())
    done = pd.read_parquet(SAMPLE) if SAMPLE.exists() else pd.DataFrame()
    have = set(zip(done["kind"], done["accession"])) if len(done) else set()
    rows = done.to_dict("records")
    left = [r for r in todo.itertuples(index=False) if (r.kind, r.accession) not in have]
    with ThreadPoolExecutor(WORKERS) as ex:
        for rec in ex.map(one, left):
            rows.append(rec)
            if len(rows) % 100 == 0:
                pd.DataFrame(rows).to_parquet(SAMPLE, index=False)
                print(len(rows), len(todo), file=sys.stderr, flush=True)
    out = pd.DataFrame(rows)
    out.to_parquet(SAMPLE, index=False)
    return out


def returns(x, p):
    x = x.dropna(subset=["accepted", "ask"]).copy()
    x["spread"] = (x["ask"] - x["bid"]) / ((x["ask"] + x["bid"]) / 2)
    x["pub"] = [session(t) for t in x["accepted"]]
    x["sess"] = [session(t) for t in x["q_time"]]
    day = x["q_time"].dt.normalize().to_numpy().astype("datetime64[D]")
    idx = p.dates.values.astype("datetime64[D]")
    pos = np.searchsorted(idx, day, side="right") - 1
    on_day = idx[np.clip(pos, 0, len(idx) - 1)] == day
    late = (x["q_time"].dt.hour * 60 + x["q_time"].dt.minute >= 960).to_numpy()
    ref = np.where(on_day & ~late, pos - 1, pos)
    x["ref"] = ref
    x = x[(x["ref"] >= 0) & (x["ref"] + 1 < len(idx))].copy()
    ref, ci, iw, n = x["ref"].to_numpy(), x["col"].to_numpy(), p.col["IWM"], len(idx)
    scale = p.crf[ref, ci] / x["ask"].to_numpy()
    x["jump"] = x["ask"].to_numpy() / p.crf[ref, ci] - 1
    cost = x["cost_q"].to_numpy() / 2 + SLIP
    clip = lambda r: np.clip(r, CLIP_LO, CLIP_HI)
    x["x0"] = np.where(x["sess"] != "regular", clip((p.o[ref + 1, ci] / p.cf[ref, ci]) * scale - 1) - (p.o[ref + 1, iw] / p.cf[ref, iw] - 1) - cost, np.nan)
    for h in EXITS:
        j = np.minimum(ref + h, n - 1)
        ok = (ref + h < n) & (p.seg_end[ref, ci] >= ref + h)
        x[f"x{h}"] = np.where(ok, clip((p.cf[j, ci] / p.cf[ref, ci]) * scale - 1) - (p.cf[j, iw] / p.cf[ref, iw] - 1) - cost, np.nan)
        e, k = x["ei"].to_numpy(), np.minimum(x["ei"].to_numpy() + h - 1, n - 1)
        okb = (e + h - 1 < n) & (p.seg_end[e, ci] >= e + h - 1)
        x[f"b{h}"] = np.where(okb, clip(p.cf[k, ci] / p.o[e, ci] - 1) - (p.cf[k, iw] / p.o[e, iw] - 1) - x["cost_q"].to_numpy(), np.nan)
    x["month"] = x["q_time"].dt.to_period("M")
    return x


def stat(v, month):
    from insider.study import nw_t
    d = pd.DataFrame({"v": v, "m": month}).dropna()
    if len(d) < 30:
        return dict(n=int(len(d)))
    top = d["v"].nlargest(5).index
    return dict(n=int(len(d)), mean=float(d["v"].mean()), median=float(d["v"].median()), hit=float((d["v"] > 0).mean()),
                t=float(nw_t(d.groupby("m")["v"].mean().values, 1)), t5=float(nw_t(d.drop(top).groupby("m")["v"].mean().values, 1)))


def grade(x):
    from insider.study import HOLDOUT, PRIMARY
    rules = {"F1 insider buys, every session": ("insider", None), "F2 insider buys, published outside regular hours": ("insider", False),
             "F3 insider buys, published 09:30-15:50": ("insider", True), "A1 new 13D, every session": ("13d", None),
             "A2 new 13D, published outside regular hours": ("13d", False), "A3 new 13D, published 09:30-15:50": ("13d", True)}
    ok = x[x["spread"] <= MAX_SPREAD]
    rows = []
    for name, (kind, reg) in rules.items():
        g = ok[ok["kind"] == kind]
        g = g if reg is None else g[(g["sess"] == "regular") == reg]
        for col in ["x0"] + [f"x{h}" for h in EXITS] + [f"b{h}" for h in EXITS]:
            if col == "x0" and reg is not False:
                continue
            r = dict(rule=name, exit=col)
            for lab, w in (("prim", PRIMARY), ("hold", HOLDOUT)):
                y = g[(g["filing_date"] >= w[0]) & (g["filing_date"] <= w[1])]
                r.update({f"{k}_{lab}": v for k, v in stat(y[col], y["month"]).items()})
            r["passes"] = bool(r.get("t_prim", 0) >= 3.0 and r.get("t_hold", 0) >= 3.0 and r.get("mean_prim", 0) > 0 and r.get("mean_hold", 0) > 0
                               and r.get("t5_prim", 0) >= 2.0 and r.get("t5_hold", 0) >= 2.0)
            rows.append(r)
    return pd.DataFrame(rows)


def main():
    from insider.panel import Panel
    p = Panel()
    raw = collect()
    x = returns(raw, p)
    t = grade(x)
    info = {}
    for kind, g in raw.groupby("kind"):
        y = x[x["kind"] == kind]
        ok = y[y["spread"] <= MAX_SPREAD]
        info[kind] = dict(sampled=int(len(g)), accepted=int(g["accepted"].notna().sum()), quoted=int(len(y)), spread_over_5pct=float((y["spread"] > MAX_SPREAD).mean()),
                          published=y["pub"].value_counts(normalize=True).round(3).to_dict(), entered=y["sess"].value_counts(normalize=True).round(3).to_dict(),
                          median_spread={k: float(v) for k, v in y.groupby("sess")["spread"].median().items()},
                          taken=int(len(ok)), taken_by_session=ok["sess"].value_counts().to_dict(),
                          median_spread_taken={k: float(v) for k, v in ok.groupby("sess")["spread"].median().items()},
                          median_jump_at_entry={k: float(v) for k, v in ok.groupby("sess")["jump"].median().items()},
                          mean_jump_at_entry={k: float(v) for k, v in ok.groupby("sess")["jump"].apply(lambda v: v.clip(-0.5, 0.5).mean()).items()},
                          median_ask_size={k: float(v) for k, v in ok.groupby("sess")["ask_size"].median().items()},
                          median_minutes_to_quote=float(((y["q_time"] - y["accepted"]).dt.total_seconds() / 60).median()))
    OUT.write_text(json.dumps(dict(info=info, rows=json.loads(t.to_json(orient="records"))), indent=1))
    return t, info


if __name__ == "__main__":
    pd.set_option("display.width", 300)
    t, info = main()
    print(json.dumps(info, indent=1))
    print(t.to_string(index=False, float_format=lambda v: f"{v:.3f}"))
