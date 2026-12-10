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
from insider.spreads import window_utc

OUT = DERIVED / "auction_sizes_sample.parquet"
_last = [0.0]


def trades(sym, start, end):
    k, s = keys()
    w = 0.31 - (time.time() - _last[0])
    if w > 0:
        time.sleep(w)
    _last[0] = time.time()
    q = dict(start=start, end=end, limit=1000, feed="sip")
    req = urllib.request.Request(f"https://data.alpaca.markets/v2/stocks/{sym}/trades?" + urllib.parse.urlencode(q),
                                 headers={"APCA-API-KEY-ID": k, "APCA-API-SECRET-KEY": s})
    for n in range(6):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read()).get("trades") or []
        except urllib.error.HTTPError as e:
            if e.code in (400, 404, 422):
                return []
            time.sleep(20 if e.code == 429 else 2 ** n)
        except Exception:
            time.sleep(2 ** n)
    return []


def cross(ts, code):
    c = [t for t in ts if code in t.get("c", [])]
    if not c:
        return np.nan, np.nan
    big = max(c, key=lambda t: t["s"])
    return big["p"], big["p"] * big["s"]


def sample(ev, dates, per_dec=70, seed=5):
    ev = ev.copy()
    ev["dec"] = ev["cell"] // 3
    s = ev.groupby("dec", group_keys=False).apply(lambda g: g.sample(min(per_dec, len(g)), random_state=seed))
    rows = []
    for i, r in enumerate(s.itertuples()):
        xi = r.ei + 4
        if xi >= len(dates):
            continue
        exit_day = dates[xi]
        a, b = window_utc(r.entry_date, 9, 30, 20)
        po, vo = cross(trades(r.ticker, a, b), "O")
        a, b = window_utc(exit_day, 16, 0, 30)
        pc, vc = cross(trades(r.ticker, a, b), "6")
        rows.append(dict(ticker=r.ticker, entry_date=r.entry_date, exit_date=exit_day, dec=r.cell // 3, cell=r.cell, dv20=r.dv20,
                         prev_px=r.prev_px, open_cross_px=po, open_cross_usd=vo, close_cross_px=pc, close_cross_usd=vc))
        if i % 100 == 99:
            print(i + 1, len(s), file=sys.stderr, flush=True)
    out = pd.DataFrame(rows)
    out.to_parquet(OUT, index=False)
    return out


if __name__ == "__main__":
    from insider.panel import Panel
    ev = pd.read_parquet(DERIVED / "events_attached.parquet")
    ev = ev[ev["entry_date"] >= "2019-01-01"]
    p = Panel()
    out = sample(ev, p.dates)
    out["cap"] = out[["open_cross_usd", "close_cross_usd"]].min(axis=1)
    print(out.groupby("dec")[["dv20", "open_cross_usd", "close_cross_usd", "cap"]].median().round(0).to_string())
    print("share with an opening cross:", out["open_cross_usd"].notna().mean().round(3))
