import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from insider.paths import ALPACA_KEY

BASE = "https://data.alpaca.markets/v2/stocks/bars"
PACE = 0.32
_last = [0.0]


def keys():
    k, s = os.environ.get("APCA_API_KEY_ID"), os.environ.get("APCA_API_SECRET_KEY")
    if not (k and s) and ALPACA_KEY.exists():
        vals = []
        for x in ALPACA_KEY.read_text(encoding="utf-8-sig").splitlines():
            x = x.strip()
            if "=" in x:
                x = x.split("=", 1)[1].strip()
            x = x.strip('"').strip("'").strip()
            if x:
                vals.append(x)
        if len(vals) >= 2:
            k, s = vals[0], vals[1]
    if not (k and s):
        raise SystemExit(f"no Alpaca key: set APCA_API_KEY_ID / APCA_API_SECRET_KEY or write {ALPACA_KEY}")
    return k, s


def get(params):
    k, s = keys()
    wait = PACE - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    _last[0] = time.time()
    req = urllib.request.Request(BASE + "?" + urllib.parse.urlencode(params),
                                 headers={"APCA-API-KEY-ID": k, "APCA-API-SECRET-KEY": s, "accept": "application/json"})
    for n in range(8):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise SystemExit(f"Alpaca refused the request (HTTP {e.code})")
            if e.code == 422:
                return {"bars": {}, "next_page_token": None}
            if e.code == 400:
                raise RuntimeError("Alpaca rejected the request (HTTP 400): " + e.read().decode("utf-8", "replace")[:200].strip())
            time.sleep(20 if e.code == 429 else min(60, 2 ** n))
        except Exception:
            time.sleep(min(60, 2 ** n))
    raise RuntimeError("Alpaca did not answer after 8 tries")


def daily_bars(symbols, start, end, adjustment, timeframe="1Day"):
    params = dict(symbols=",".join(symbols), timeframe=timeframe, start=start, end=end, limit=10000,
                  adjustment=adjustment, feed="sip", sort="asc")
    rows = []
    while True:
        j = get(params)
        for sym, bars in (j.get("bars") or {}).items():
            for b in bars:
                rows.append((sym, b["t"][:10], b["o"], b["h"], b["l"], b["c"], b["v"], b.get("vw")))
        tok = j.get("next_page_token")
        if not tok:
            return rows
        params["page_token"] = tok


def bars(symbol, timeframe, start, end, adjustment="split"):
    params = dict(symbols=symbol, timeframe=timeframe, start=start, end=end, limit=10000, adjustment=adjustment, feed="sip", sort="asc")
    rows = []
    while True:
        j = get(params)
        for b in (j.get("bars") or {}).get(symbol) or []:
            rows.append((b["t"], b["o"], b["h"], b["l"], b["c"], b["v"]))
        tok = j.get("next_page_token")
        if not tok:
            return rows
        params["page_token"] = tok
