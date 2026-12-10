import threading

import pandas as pd

from insider import edgar, sec

KEY = ["accession", "trans_date", "code", "shares", "price", "owned_after"]
_cache = {}
_lock = threading.Lock()


def recent_parts():
    parts = []
    for p in (edgar.LIVE, edgar.FEED):
        if p.exists():
            parts.append(pd.read_parquet(p))
    return parts


def all_trades():
    t = pd.concat([sec.load()] + recent_parts(), ignore_index=True)
    return t.drop_duplicates(subset=KEY)


def purchases():
    with _lock:
        if "p" not in _cache:
            t = all_trades()
            t = t[(t["code"] == "P") & (t["filing_date"] >= "2016-01-01")].copy()
            if "accepted" not in t:
                t["accepted"] = pd.NaT
            _cache["p"] = t
        return _cache["p"]


def invalidate():
    with _lock:
        _cache.clear()


def append_feed(rows):
    if not len(rows):
        return
    old = pd.read_parquet(edgar.FEED) if edgar.FEED.exists() else pd.DataFrame()
    out = pd.concat([old, rows], ignore_index=True).drop_duplicates(subset=KEY)
    out = out[out["filing_date"] >= out["filing_date"].max() - pd.Timedelta(days=10)]
    out.to_parquet(edgar.FEED, index=False)
    invalidate()
