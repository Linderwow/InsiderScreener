import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import numpy as np
import pandas as pd

from insider.alpaca import keys
from insider.paths import DERIVED

OUT = DERIVED / "quoted_spreads_sample.parquet"
URL = "https://data.alpaca.markets/v2/stocks/{}/quotes?"


_last = [0.0]


def quotes(sym, start, end):
    k, s = keys()
    w = 0.31 - (time.time() - _last[0])
    if w > 0:
        time.sleep(w)
    _last[0] = time.time()
    q = dict(start=start, end=end, limit=1000, feed="sip")
    req = urllib.request.Request(URL.format(sym) + urllib.parse.urlencode(q), headers={"APCA-API-KEY-ID": k, "APCA-API-SECRET-KEY": s})
    for n in range(6):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read()).get("quotes") or []
        except urllib.error.HTTPError as e:
            if e.code in (400, 404, 422):
                return []
            time.sleep(20 if e.code == 429 else 2 ** n)
        except Exception:
            time.sleep(2 ** n)
    return []


def median_spread(qs):
    x = [(q["ap"] - q["bp"]) / ((q["ap"] + q["bp"]) / 2) for q in qs if q.get("ap", 0) > 0 and q.get("bp", 0) > 0 and q["ap"] >= q["bp"]]
    return float(np.median(x)) if x else np.nan


def window_utc(day, hh, mm, secs):
    t = pd.Timestamp(f"{day:%Y-%m-%d} {hh:02d}:{mm:02d}", tz="America/New_York").tz_convert("UTC")
    return t.strftime("%Y-%m-%dT%H:%M:%SZ"), (t + pd.Timedelta(seconds=secs)).strftime("%Y-%m-%dT%H:%M:%SZ")


def sample(ev, per_cell=70, seed=11):
    rng = np.random.default_rng(seed)
    picks = []
    for c, g in ev.groupby("cell"):
        picks.append(g.sample(min(per_cell, len(g)), random_state=int(rng.integers(1e9))))
    s = pd.concat(picks)
    done = pd.read_parquet(OUT) if OUT.exists() else pd.DataFrame(columns=["key"])
    rows = done.to_dict("records")
    have = set(done["key"])
    for i, r in enumerate(s.itertuples()):
        key = f"{r.ticker}|{r.entry_date:%Y-%m-%d}"
        if key in have:
            continue
        a, b = window_utc(r.entry_date, 9, 35, 300)
        c, d = window_utc(r.entry_date, 15, 50, 300)
        se = median_spread(quotes(r.ticker, a, b))
        sx = median_spread(quotes(r.ticker, c, d))
        rows.append(dict(key=key, ticker=r.ticker, entry_date=r.entry_date, cell=r.cell, prev_px=r.prev_px, dv20=r.dv20,
                         est_cost=r.cost, spread_open=se, spread_close=sx))
        if i % 100 == 99:
            pd.DataFrame(rows).to_parquet(OUT, index=False)
            print(i + 1, len(s), file=sys.stderr, flush=True)
    out = pd.DataFrame(rows)
    out.to_parquet(OUT, index=False)
    return out


if __name__ == "__main__":
    ev = pd.read_parquet(DERIVED / "events_attached.parquet")
    out = sample(ev)
    print(len(out), out[["spread_open", "spread_close", "est_cost"]].describe().to_string())
