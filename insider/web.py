import argparse
import json
import math
import re
import threading
import time
import traceback
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import numpy as np
import pandas as pd

from insider import activist, alerts, alltime, alpaca, best, company, congress, edgar, movers, multibagger, screen, shorts, splits, store, toplist
from insider.paths import RESULTS, ROOT

WEB = ROOT / "web"
PORT = 8765
TICKER_RE = re.compile(r"[A-Z]{1,5}(\.[A-Z])?")
HORIZONS = (5, 21, 63, 252)
FRAMES = {"1M": ("ME", None), "1W": ("W-FRI", None), "1D": ("1Day", None), "1H": ("1Hour", 365), "15m": ("15Min", 60), "5m": ("5Min", 20)}
HISTORY_START = "2016-01-01"
LOW_SPANS = (("52-week low", 252), ("5-year low", 1260), ("10-year low", 2520))
_bars = {}
BOOLS = ("price_check", "passes_rule", "any_ceo", "any_cfo", "any_officer", "any_director", "only_10pct", "any_opportunistic",
         "all_routine", "any_first", "s_first", "s_conv", "s_role", "s_cluster", "s_size", "shortlist", "big_30", "activist_30")
STATE = {"running": False, "message": "", "error": None, "started": None, "finished": None}
ENGINE = {"e": None}
_accept = {}
_lock = threading.Lock()


def jsonable(v):
    if v is None or v is pd.NaT:
        return None
    if isinstance(v, (np.bool_, bool)):
        return bool(v)
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, (float, np.floating)):
        return None if math.isnan(v) or math.isinf(v) else float(v)
    if isinstance(v, pd.Timestamp):
        return v.strftime("%Y-%m-%d") if v == v.normalize() else v.strftime("%Y-%m-%dT%H:%M:%S")
    return v


def records(df):
    return [{k: jsonable(v) for k, v in r.items()} for r in df.to_dict("records")]


def congress_recent(days=90):
    c = congress.load()
    if c.empty:
        return c
    c = c[(c["code"] == "P") & (c["asset_type"] == "ST") & (c["filing_date"] >= pd.Timestamp.today().normalize() - pd.Timedelta(days=days))].copy()
    c["lag_days"] = (c["filing_date"] - c["trans_date"]).dt.days
    return c.sort_values(["filing_date", "amount_low"], ascending=False)


def activist_recent(days=90):
    a = activist.load()
    if a.empty:
        return a
    a = a[(a["ticker"] != "") & (a["filing_date"] >= pd.Timestamp.today().normalize() - pd.Timedelta(days=days))]
    return a.sort_values("filing_date", ascending=False)


def screen_rows():
    if not screen.OUT.exists():
        return [], None
    df = pd.read_csv(screen.OUT)
    df["fund_like"] = df["issuer_name"].fillna("").str.contains(best.FUND_RE)
    for c in BOOLS:
        if c in df:
            df[c] = df[c].astype(str).str.lower().eq("true")
    if "dv20" in df:
        edges, med = toplist.cost_table()
        df["est_cost"] = [float(med.get(int(np.searchsorted(edges, v)), med.median())) if pd.notna(v) else None for v in df["dv20"]]
    if "trend" in df:
        df["trend"] = df["trend"].fillna("")
    cg, av = congress_recent(), activist_recent()
    df["congress_buys_90"] = df["ticker"].map(cg.groupby("ticker").size()).fillna(0).astype(int) if len(cg) else 0
    df["activist_90"] = df["ticker"].isin(set(av["ticker"])) if len(av) else False
    updated = pd.Timestamp(screen.OUT.stat().st_mtime, unit="s", tz="UTC").tz_convert("America/New_York").strftime("%Y-%m-%d %H:%M ET")
    return records(df), updated


def top_meta():
    h = json.loads(toplist.HISTORY.read_text()) if toplist.HISTORY.exists() else {}
    rows = [r for r in h.get("rows", []) if r["bucket"].startswith("score >=")]
    return dict(min_score=toplist.MIN_SCORE, frozen=toplist.FROZEN, flags=toplist.FLAGS, history=rows, ledger=toplist.summary(),
                picks=toplist.picks(), best=best.meta(), x5=multibagger.meta(), splits=splits.meta(), movers=movers.meta(), shorts=shorts.meta(), company=company.meta(), shortlist=dict(gap=toplist.SHORT_GAP, vol=toplist.SHORT_VOL, cluster=toplist.SHORT_CLUSTER))


def acceptance_for(cik):
    with _lock:
        hit = _accept.get(cik)
        if hit and time.time() - hit[0] < 600:
            return hit[1]
    m = edgar.acceptance_times(cik)
    with _lock:
        _accept[cik] = (time.time(), m)
    return m


def daily_frame(symbols, start, end, adjustment):
    df = pd.DataFrame(alpaca.daily_bars(symbols, start, end, adjustment), columns=["symbol", "date", "open", "high", "low", "close", "volume", "vwap"])
    df["date"] = pd.to_datetime(df["date"])
    return df


def history(t, end):
    key = (t, end)
    with _lock:
        if key in _bars:
            return _bars[key]
    daily = daily_frame([t, "IWM"], HISTORY_START, end, "split")
    own = daily[daily["symbol"] == t].sort_values("date").reset_index(drop=True)
    iwm = daily[daily["symbol"] == "IWM"].sort_values("date").reset_index(drop=True)
    raw = daily_frame([t], HISTORY_START, end, "raw")
    with _lock:
        if len(_bars) >= 60:
            _bars.pop(next(iter(_bars)))
        _bars[key] = (own, iwm, raw)
    return own, iwm, raw


def resample(own, rule):
    if own.empty:
        return own
    g = own.groupby(own["date"].dt.to_period(rule))
    return pd.DataFrame(dict(date=g["date"].first(), open=g["open"].first(), high=g["high"].max(), low=g["low"].min(), close=g["close"].last(),
                             volume=g["volume"].sum())).reset_index(drop=True)


def low_marks(own):
    if own.empty:
        return []
    last, n, found = float(own["close"].iloc[-1]), len(own), {}
    spans = [(name, k) for name, k in LOW_SPANS if n > k] + [(f"low since {own['date'].iloc[0]:%b %Y}", n)]
    for name, k in spans:
        part = own.tail(k)
        i = part["low"].idxmin()
        key = (float(part.at[i, "low"]), part.at[i, "date"])
        found.setdefault(key, []).append(name)
    return [dict(label=names[-1], price=px, t=d, gap=last / px - 1 if px > 0 else None, days_ago=int(n - 1 - own.index[own["date"] == d][0]))
            for (px, d), names in found.items()]


def intraday_frame(symbol, frame, days, end):
    start = (pd.Timestamp(end) - pd.Timedelta(days=days)).strftime("%Y-%m-%d")
    df = pd.DataFrame(alpaca.bars(symbol, frame, start, end), columns=["t", "open", "high", "low", "close", "volume"])
    if df.empty:
        return df
    df["t"] = pd.to_datetime(df["t"], utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None)
    m = df["t"].dt.hour * 60 + df["t"].dt.minute
    return df[(m >= (540 if frame == "1Hour" else 570)) & (m < 960)].reset_index(drop=True)


def entry_after(dates, opens, filing_date):
    i = int(dates.searchsorted(pd.Timestamp(filing_date).normalize(), side="right"))
    return (i, dates[i], float(opens[i])) if i < len(dates) else (None, None, None)


def outcomes(ev, own, iwm):
    dates = pd.DatetimeIndex(own["date"])
    o, c = own["open"].to_numpy(), own["close"].to_numpy()
    b = iwm.set_index("date").reindex(dates)
    bo, bc = b["open"].to_numpy(), b["close"].to_numpy()
    out = []
    for f in ev["filing_date"]:
        rec = {"entry_date": None, "entry_open": np.nan, **{f"r{h}": np.nan for h in HORIZONS}, **{f"x{h}": np.nan for h in HORIZONS}}
        i, d, px = entry_after(dates, o, f) if len(dates) else (None, None, None)
        if i is not None:
            rec.update(entry_date=d, entry_open=px)
            for h in HORIZONS:
                j = i + h - 1
                if j < len(dates):
                    rec[f"r{h}"] = c[j] / px - 1
                    rec[f"x{h}"] = rec[f"r{h}"] - (bc[j] / bo[i] - 1)
        out.append(rec)
    return pd.concat([ev.reset_index(drop=True), pd.DataFrame(out)], axis=1)


def entry_zone(prices, shares, dates, owners, last, today=None, max_age=45, window=30):
    t = pd.DataFrame(dict(px=list(prices), sh=list(shares), d=pd.to_datetime(list(dates)), who=list(owners))).dropna(subset=["px", "sh", "d"])
    t = t[(t["px"] > 0) & (t["sh"] > 0)]
    if t.empty or last is None or not last > 0:
        return None
    newest = t["d"].max()
    today = pd.Timestamp(today) if today is not None else pd.Timestamp.today().normalize()
    if (today - newest).days > max_age:
        return None
    t = t[t["d"] > newest - pd.Timedelta(days=window)]
    avg = float((t["px"] * t["sh"]).sum() / t["sh"].sum())
    if not 0.4 < last / avg < 2.5:
        return None
    lo, hi = float(t["px"].min()), float(t["px"].max())
    return dict(lo=lo, hi=hi, avg=avg, last=float(last), gap=float(last / avg - 1), state="under" if last < lo else "over" if last > hi else "inside",
                start=t["d"].min().strftime("%Y-%m-%d"), newest=newest.strftime("%Y-%m-%d"), insiders=int(t["who"].nunique()), trades=int(len(t)))


def roles(r):
    return alerts.role_text({c: r[c] for c in ("is_ceo", "is_cfo", "is_director", "is_officer", "is_10pct")})


def ticker_detail(t, tf="1D"):
    t = t.upper().strip()
    if not TICKER_RE.fullmatch(t) or tf not in FRAMES:
        raise ValueError("bad ticker or timeframe")
    p = store.purchases()
    x = p[p["ticker"] == t]
    if len(x):
        x = p[p["issuer_cik"].astype(str) == str(x.sort_values("filing_date")["issuer_cik"].iloc[-1])]
    x = x.sort_values(["filing_date", "trans_date"]).copy()
    cg = congress.load()
    cg = cg[(cg["ticker"] == t) & (cg["asset_type"] == "ST")].sort_values("filing_date")
    av = activist.load()
    av = av[av["ticker"] == t].sort_values("filing_date")
    end = (pd.Timestamp.today() - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    own, iwm, raw = history(t, end)
    factor = pd.Series(dtype=float)
    if len(own) and len(raw):
        factor = (raw.set_index("date")["close"].reindex(own["date"]) / own.set_index("date")["close"]).replace([np.inf, -np.inf], np.nan).ffill().bfill()

    def split_adj(d, px):
        if factor.empty or pd.isna(px):
            return px
        f = factor.asof(pd.Timestamp(d)) if pd.Timestamp(d) >= factor.index[0] else factor.iloc[0]
        return float(px / f) if f and not pd.isna(f) else px

    closes = own.set_index("date")["close"] if len(own) else pd.Series(dtype=float)

    def on_market(d, adj):
        if closes.empty or pd.isna(adj) or pd.Timestamp(d) < closes.index[0]:
            return False
        c = closes.asof(pd.Timestamp(d))
        return bool(pd.notna(c) and c > 0 and 0.67 <= adj / c <= 1.5)

    if len(x):
        acc = acceptance_for(str(x["issuer_cik"].iloc[-1]))
        x["accepted"] = [a if pd.notna(a) else acc.get(n, pd.NaT) for a, n in zip(x["accepted"], x["accession"])]
    dates = pd.DatetimeIndex(own["date"])
    opens = own["open"].to_numpy()
    markers, levels = [], []
    for acc_no, g in x.groupby("accession", sort=False):
        r = g.iloc[0]
        shares, value = float(g["shares"].sum()), float(g["value"].sum())
        px = value / shares
        adj = split_adj(g["trans_date"].max(), px)
        fair = on_market(g["trans_date"].max(), adj)
        who = f"{r['owner_name']} ({roles(r)})"
        public = r["accepted"] if pd.notna(r["accepted"]) else r["filing_date"]
        precise = bool(pd.notna(r["accepted"]))
        markers.append(dict(kind="trade", source="insider", t=g["trans_date"].max(), price=adj if fair else None,
                            text=f"BUY {shares:,.0f} @ {alerts.fmt_px(px)}",
                            sub=f"{who} - ${value:,.0f}" + ("" if fair else " - the price on the form is far from the market price (other share class or typo)"),
                            precise=False, group=acc_no))
        markers.append(dict(kind="public", source="insider", t=public, price=None, text="PUBLIC" + (f" {public:%H:%M} ET" if precise else ""),
                            sub=f"Form 4 published by the SEC - {who}", precise=precise, group=acc_no))
        i, d, eo = entry_after(dates, opens, r["filing_date"]) if len(dates) else (None, None, None)
        if i is not None:
            markers.append(dict(kind="entry", source="insider", t=d + pd.Timedelta(hours=9, minutes=30), price=eo, text=f"ENTRY {alerts.fmt_px(eo)}",
                                sub=f"first open after the filing ({eo / adj - 1:+.1%} vs the insider's price)" if fair else "first open after the filing",
                                precise=True, group=acc_no))
        if fair:
            levels.append(dict(t=g["trans_date"].max(), price=adj, text=f"{r['owner_name'].split()[0]} {alerts.fmt_px(px)}", source="insider"))
    for (doc, code), g in cg.groupby(["doc_id", "code"], sort=False):
        r = g.iloc[0]
        verb = {"P": "BUY", "S": "SELL", "E": "EXCHANGE"}.get(code, code)
        markers.append(dict(kind="trade" if code == "P" else "sell", source="congress", t=g["trans_date"].max(), price=None,
                            text=f"{verb} {r['amount']}", sub=f"Rep. {r['member']} ({r['district']}, {r['owner']})", precise=False, group=doc))
        markers.append(dict(kind="public", source="congress", t=r["filing_date"], price=None, text="DISCLOSED",
                            sub=f"Rep. {r['member']} {verb.lower()} disclosed {(r['filing_date'] - g['trans_date'].max()).days} days after the trade",
                            precise=False, group=doc))
        if code == "P":
            i, d, eo = entry_after(dates, opens, r["filing_date"]) if len(dates) else (None, None, None)
            if i is not None:
                markers.append(dict(kind="entry", source="congress", t=d + pd.Timedelta(hours=9, minutes=30), price=eo, text=f"ENTRY {alerts.fmt_px(eo)}",
                                    sub="first open after the disclosure", precise=True, group=doc))
    for r in av.itertuples():
        public = r.accepted if pd.notna(r.accepted) else r.filing_date
        markers.append(dict(kind="public", source="activist", t=public, price=None,
                            text="13D" + (f" {public:%H:%M} ET" if pd.notna(r.accepted) else ""), sub=f"new stake over 5%: {r.filer[:80]}",
                            precise=bool(pd.notna(r.accepted)), group=r.accession))
    if FRAMES[tf][1] is None:
        shown = own if tf == "1D" else resample(own, FRAMES[tf][0][0])
        bars = [[d.strftime("%Y-%m-%d"), o, h, l, c, v] for d, o, h, l, c, v in
                zip(shown["date"], shown["open"], shown["high"], shown["low"], shown["close"], shown["volume"])]
    else:
        frame, days = FRAMES[tf]
        intr = intraday_frame(t, frame, days, (pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        bars = [[d.strftime("%Y-%m-%dT%H:%M"), o, h, l, c, v] for d, o, h, l, c, v in
                zip(intr["t"], intr["open"], intr["high"], intr["low"], intr["close"], intr["volume"])] if len(intr) else []
    ev = x.groupby("filing_date").agg(n_insiders=("owner_cik", "nunique"), shares=("shares", "sum"), value=("value", "sum"),
                                      trans_last=("trans_date", "max"), accepted=("accepted", "min"),
                                      names=("owner_name", lambda s: ", ".join(sorted(set(s))))).reset_index()
    ev["vw_price"] = ev["value"] / ev["shares"]
    ev["price_check"] = screen.price_check(ev.assign(ticker=t), raw) if len(ev) else []
    ev["paid_adj"] = [split_adj(d, px) for d, px in zip(ev["trans_last"], ev["vw_price"])]
    ev = outcomes(ev, own, iwm) if len(own) else ev
    tx = x[["filing_date", "accepted", "trans_date", "owner_name", "title", "shares", "price", "value", "owned_after", "plan_10b5_1", "accession",
            "issuer_cik"]].copy()
    tx["role"] = [roles(r) for _, r in x.iterrows()]
    hit = {}
    for h in HORIZONS:
        col = ev[f"x{h}"].dropna() if f"x{h}" in ev else pd.Series(dtype=float)
        hit[f"beat_iwm_{h}"] = float((col > 0).mean()) if len(col) else None
        hit[f"n_{h}"] = int(len(col))
    zx = x.assign(adj=[split_adj(d, px) for d, px in zip(x["trans_date"], x["price"])]) if len(x) else x
    zx = zx[[on_market(d, a) for d, a in zip(zx["trans_date"], zx["adj"])]] if len(zx) else zx
    zone = entry_zone(zx["adj"], zx["shares"], zx["trans_date"], zx["owner_cik"], float(own["close"].iloc[-1])) if len(zx) and len(own) else None
    had = splits.events(own["date"], raw.set_index("date")["close"].reindex(own["date"]).to_numpy(), own["close"]) if len(own) and len(raw) else []
    return dict(ticker=t, tf=tf, zone=zone, splits=had, name=jsonable(x["issuer_name"].iloc[-1]) if len(x) else (cg["asset"].iloc[-1] if len(cg) else None),
                bars=[[jsonable(v) for v in b] for b in bars], markers=records(pd.DataFrame(markers)) if markers else [],
                levels=records(pd.DataFrame(levels)) if levels else [], lows=records(pd.DataFrame(low_marks(own))) if len(own) else [],
                history_from=own["date"].iloc[0].strftime("%Y-%m-%d") if len(own) else None, alltime=alltime.get(t, own) if len(own) else None,
                events=records(ev.sort_values("filing_date", ascending=False)) if len(ev) else [],
                transactions=records(tx.sort_values(["trans_date", "filing_date"], ascending=False)),
                congress=records(cg.sort_values("filing_date", ascending=False)), activist=records(av.sort_values("filing_date", ascending=False)),
                summary=dict(n_events=int(len(ev)), **hit))


def refresh(days):
    try:
        STATE.update(running=True, error=None, message=f"Reading new filings from SEC EDGAR and the House Clerk, then prices (last {days} days)",
                     started=pd.Timestamp.now().strftime("%H:%M:%S"), finished=None)
        shorts.refresh()
        company.refresh()
        screen.run(days, "2026-10-01")
        congress.update((pd.Timestamp.today().year,))
        activist.update("2026-10-01")
        toplist.grade()
        best.grade_ledger()
        multibagger.grade_ledger()
        store.invalidate()
        STATE.update(message="Done", finished=pd.Timestamp.now().strftime("%H:%M:%S"))
    except (SystemExit, Exception) as e:
        STATE.update(error=f"{type(e).__name__}: {e}", message="Failed")
        traceback.print_exc()
    finally:
        STATE["running"] = False


def now_et():
    return pd.Timestamp.now(tz="America/New_York").tz_localize(None)


def slot_times(day, slots):
    out = []
    for x in slots or []:
        try:
            h, m = (int(v) for v in str(x).split(":"))
        except ValueError:
            continue
        if 0 <= h < 24 and 0 <= m < 60:
            out.append(pd.Timestamp(day).normalize() + pd.Timedelta(hours=h, minutes=m))
    return sorted(out)


def last_slot(now, slots):
    for back in range(8):
        day = now.normalize() - pd.Timedelta(days=back)
        past = [t for t in slot_times(day, slots) if t <= now] if day.weekday() < 5 else []
        if past:
            return past[-1]
    return None


def next_slot(now, slots):
    for ahead in range(8):
        day = now.normalize() + pd.Timedelta(days=ahead)
        later = [t for t in slot_times(day, slots) if t > now] if day.weekday() < 5 else []
        if later:
            return later[0]
    return None


def list_built():
    if not screen.OUT.exists():
        return None
    return pd.Timestamp(screen.OUT.stat().st_mtime, unit="s", tz="UTC").tz_convert("America/New_York").tz_localize(None)


def auto_due(now, built, slots, tried=None):
    due = last_slot(now, slots)
    return due if due is not None and due != tried and (built is None or built < due) else None


def list_status():
    slots = alerts.load_config().get("auto_refresh") or []
    built, nxt = list_built(), next_slot(now_et(), slots)
    return dict(built=built.strftime("%Y-%m-%d %H:%M") if built is not None else None, next=nxt.strftime("%Y-%m-%d %H:%M") if nxt is not None else None)


def auto_loop():
    tried = None
    while True:
        time.sleep(60)
        try:
            due = auto_due(now_et(), list_built(), alerts.load_config().get("auto_refresh") or [], tried)
            if due is not None and not STATE["running"]:
                tried = due
                refresh(30)
        except Exception:
            traceback.print_exc()


def accuracy():
    p = RESULTS / "accuracy.json"
    return json.loads(p.read_text()) if p.exists() else {}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8"):
        b = body if isinstance(body, bytes) else json.dumps(body, default=jsonable).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        e = ENGINE["e"]
        try:
            if u.path in ("/", "/index.html"):
                return self.send(200, (WEB / "index.html").read_bytes(), "text/html; charset=utf-8")
            if u.path == "/api/screen":
                rows, updated = screen_rows()
                rule = json.loads(screen.RULE.read_text()) if screen.RULE.exists() else {}
                return self.send(200, dict(rows=rows, updated=updated, rule=rule.get("name"), status=STATE, top=top_meta(),
                                           congress=records(congress_recent()), activist=records(activist_recent())))
            if u.path == "/api/status":
                return self.send(200, dict(refresh=STATE, alerts=e.status() if e else None, list=list_status()))
            if u.path == "/api/ticker":
                return self.send(200, ticker_detail(q.get("t", [""])[0], q.get("tf", ["1D"])[0]))
            if u.path == "/api/alerts":
                return self.send(200, dict(alerts=e.recent_marked() if e else alerts.read_log()[-300:], status=e.status() if e else None,
                                           config={k: v for k, v in alerts.load_config().items() if k != "ntfy_topic"},
                                           push_configured=bool(alerts.load_config().get("ntfy_topic"))))
            if u.path == "/api/accuracy":
                return self.send(200, accuracy())
            return self.send(404, {"error": "not found"})
        except ValueError as err:
            return self.send(400, {"error": str(err)})
        except SystemExit as err:
            return self.send(502, {"error": str(err)})
        except Exception as err:
            traceback.print_exc()
            return self.send(500, {"error": f"{type(err).__name__}: {err}"})

    def do_POST(self):
        u = urlparse(self.path)
        try:
            if u.path == "/api/refresh":
                days = int(parse_qs(u.query).get("days", ["30"])[0])
                if STATE["running"]:
                    return self.send(409, STATE)
                threading.Thread(target=refresh, args=(max(1, min(days, 90)),), daemon=True).start()
                return self.send(202, {"started": True})
            if u.path == "/api/alerts/config":
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                body.pop("ntfy_topic", None)
                cfg = alerts.save_config(body)
                return self.send(200, {k: v for k, v in cfg.items() if k != "ntfy_topic"})
            return self.send(404, {"error": "not found"})
        except (ValueError, json.JSONDecodeError) as err:
            return self.send(400, {"error": str(err)})


class Server(ThreadingHTTPServer):
    allow_reuse_address = False


def make_server(port=PORT, poll=True):
    httpd = Server(("127.0.0.1", port), Handler)
    if poll:
        ENGINE["e"] = alerts.Engine()
        ENGINE["e"].start()
        threading.Thread(target=auto_loop, daemon=True).start()
    return httpd


def answers(url):
    try:
        with urllib.request.urlopen(url + "api/status", timeout=5) as r:
            return "refresh" in json.loads(r.read())
    except Exception:
        return False


def serve(port=PORT, open_browser=False, poll=True):
    url = f"http://127.0.0.1:{port}/"
    if answers(url):
        print(f"Insider screener is already running at {url}", flush=True)
        if open_browser:
            webbrowser.open(url)
        return
    httpd = make_server(port, poll)
    print(f"Insider screener at {url}  (Ctrl+C to stop)", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Local web front end for the insider-purchase screener")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--open", action="store_true", help="open the page in the default browser")
    ap.add_argument("--no-poll", action="store_true", help="do not poll SEC EDGAR / the House Clerk for alerts")
    a = ap.parse_args()
    serve(a.port, a.open, not a.no_poll)
