import json
import threading
import time
import urllib.parse
import urllib.request

import numpy as np
import pandas as pd

from insider.paths import DERIVED

CACHE = DERIVED / "alltime.json"
URL = "https://query1.finance.yahoo.com/v8/finance/chart/{}?period1=0&period2=9999999999&interval=1d"
KEEP_DAYS, TOL, SPIKE, RETRY, NEAR, MIN_COMMON, EDGE = 30, 0.10, 3.0, 900, 0.10, 5, 20
_fail = {}
_lock = threading.Lock()


def fetch(ticker):
    req = urllib.request.Request(URL.format(urllib.parse.quote(ticker.replace(".", "-"))), headers={"User-Agent": "Mozilla/5.0", "accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        j = json.loads(r.read())["chart"]["result"][0]
    q = j["indicators"]["quote"][0]
    return pd.DataFrame(dict(date=pd.to_datetime(j["timestamp"], unit="s").normalize(), open=q["open"], high=q["high"], low=q["low"], close=q["close"]))


def clean(d):
    d = d.copy()
    for k in ("open", "high", "low", "close"):
        d[k] = pd.to_numeric(d[k], errors="coerce")
    d = d[d["close"] > 0].drop_duplicates("date", keep="last").sort_values("date").reset_index(drop=True)
    o = d["open"].where(d["open"] > 0, d["close"])
    top, bot = np.maximum(o, d["close"]), np.minimum(o, d["close"])
    d["high"] = d["high"].where((d["high"] >= top) & (d["high"] <= SPIKE * top), top)
    d["low"] = d["low"].where((d["low"] > 0) & (d["low"] <= bot) & (d["low"] >= bot / SPIKE), bot)
    return d


def day(x):
    return pd.Timestamp(x).strftime("%Y-%m-%d")


def summarize(old, own):
    if old.empty or own.empty:
        return None
    m = old.merge(own[["date", "close"]], on="date", suffixes=("", "_own"))
    m = m[m["close_own"] > 0]
    if len(m) < MIN_COMMON:
        return None
    ratio = m["close"] / m["close_own"]
    if abs(ratio.head(EDGE).median() - 1) > TOL or abs(ratio.tail(EDGE).median() - 1) > TOL:
        return None
    cut = own["date"].iloc[0]
    pre = old[old["date"] < cut]
    rec = dict(fetched=day(pd.Timestamp.today()), cut=day(cut), first=day(min(old["date"].iloc[0], cut)), ref_date=day(m["date"].iloc[-1]),
               ref_close=float(m["close_own"].iloc[-1]), high=None, high_date=None, low=None, low_date=None)
    if len(pre):
        i, k = pre["high"].idxmax(), pre["low"].idxmin()
        rec.update(high=float(pre.at[i, "high"]), high_date=day(pre.at[i, "date"]), low=float(pre.at[k, "low"]), low_date=day(pre.at[k, "date"]))
    return rec


def usable(rec, own):
    if not rec or rec.get("cut") != day(own["date"].iloc[0]):
        return False
    if (pd.Timestamp.today() - pd.Timestamp(rec["fetched"])).days > KEEP_DAYS:
        return False
    at = own[own["date"] == pd.Timestamp(rec["ref_date"])]
    return len(at) == 1 and abs(float(at["close"].iloc[0]) / rec["ref_close"] - 1) <= TOL


def load():
    try:
        return json.loads(CACHE.read_text())
    except (OSError, ValueError):
        return {}


def prehistory(ticker, own):
    if own.empty:
        return None
    with _lock:
        rec = load().get(ticker)
    if usable(rec, own):
        return rec
    if time.time() - _fail.get(ticker, 0) < RETRY:
        return None
    try:
        rec = summarize(clean(fetch(ticker)), own)
    except Exception:
        rec = None
    if rec is None:
        _fail[ticker] = time.time()
        return None
    with _lock:
        book = load()
        book[ticker] = rec
        tmp = CACHE.with_suffix(".tmp")
        tmp.write_text(json.dumps(book, indent=0))
        tmp.replace(CACHE)
    return rec


def extremes(own, pre=None):
    if own.empty:
        return None
    lows = own[own["low"] > 0]
    if lows.empty:
        return None
    i, k = own["high"].idxmax(), lows["low"].idxmin()
    high, high_date, low, low_date = float(own.at[i, "high"]), day(own.at[i, "date"]), float(lows.at[k, "low"]), day(lows.at[k, "date"])
    since = day(own["date"].iloc[0])
    if pre:
        since = pre["first"]
        if pre.get("high") is not None and pre["high"] > high:
            high, high_date = pre["high"], pre["high_date"]
        if pre.get("low") is not None and pre["low"] < low:
            low, low_date = pre["low"], pre["low_date"]
    last = float(own["close"].iloc[-1])
    off_high, above_low = last / high - 1, last / low - 1
    return dict(high=high, high_date=high_date, low=low, low_date=low_date, since=since, full=bool(pre), last=last, off_high=off_high, above_low=above_low,
                near="high" if off_high >= -NEAR else "low" if above_low <= NEAR else "")


def get(ticker, own):
    try:
        pre = prehistory(ticker, own)
    except Exception:
        pre = None
    return extremes(own, pre)
