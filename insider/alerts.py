import csv
import json
import sys
import threading
import time
import traceback
import urllib.request

import pandas as pd

from insider import activist, congress, edgar, events, sec, splits, store
from insider.paths import DERIVED, RESULTS, ROOT

CONFIG = ROOT / "alerts.json"
LOG = RESULTS / "alerts_log.csv"
STATE = DERIVED / "alerts_state.json"
FIELDS = ["id", "detected", "source", "ticker", "headline", "detail", "when", "precise", "price", "value", "url", "reason", "pushed"]
DEFAULT = {
    "insider": {"on": True, "min_value": 25000, "min_insiders_30d": 1, "roles": ["ceo", "cfo", "director", "officer"], "max_price": None,
                "min_score": 4, "no_splits": True},
    "congress": {"on": False, "min_amount": 15001},
    "activist": {"on": False},
    "watchlist": ["FLNA"],
    "sound": True,
    "poll_seconds": 90,
    "congress_poll_minutes": 30,
    "auto_refresh": ["08:30", "18:30"],
    "ntfy_server": "https://ntfy.sh",
    "ntfy_topic": "",
}
ROLES = {"ceo": "is_ceo", "cfo": "is_cfo", "director": "is_director", "officer": "is_officer", "10% owner": "is_10pct"}


def load_config():
    cfg = json.loads(json.dumps(DEFAULT))
    if CONFIG.exists():
        try:
            user = json.loads(CONFIG.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            user = {}
        for k, v in user.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            elif k in cfg:
                cfg[k] = v
    cfg["watchlist"] = sorted({str(x).upper().strip() for x in cfg.get("watchlist", []) if str(x).strip()})
    cfg["poll_seconds"] = max(30, int(cfg.get("poll_seconds") or 90))
    return cfg


def save_config(cfg):
    clean = load_config()
    for k, v in cfg.items():
        if isinstance(v, dict) and isinstance(clean.get(k), dict):
            clean[k].update({a: b for a, b in v.items() if a in DEFAULT[k]})
        elif k in DEFAULT:
            clean[k] = v
    clean["watchlist"] = sorted({str(x).upper().strip() for x in clean.get("watchlist", []) if str(x).strip()})
    CONFIG.write_text(json.dumps(clean, indent=1), encoding="utf-8")
    return load_config()


def fmt_px(v):
    return f"{v:,.0f}" if v >= 1000 else f"{v:.2f}" if v >= 10 else f"{v:.3f}" if v >= 1 else f"{v:.4f}"


def role_text(r):
    out = [k for k, c in (("CEO", "is_ceo"), ("CFO", "is_cfo"), ("Director", "is_director"), ("Officer", "is_officer"), ("10% owner", "is_10pct"))
           if bool(r.get(c))]
    if "CEO" in out or "CFO" in out:
        out = [x for x in out if x != "Officer"]
    return ", ".join(out) or "Insider"


def filing_score(g, history, cluster, value):
    r = g.iloc[0]
    fd = r["filing_date"]
    old = history[(history["ticker"] == r["ticker"]) & (history["filing_date"] < fd) & (history["filing_date"] > fd - pd.Timedelta(days=730))]
    before = g["owned_after"] - g["shares"]
    raised = (g["owned_after"].notna() & ((before <= 0) | (g["shares"] / before.where(before > 0) >= 0.10))).any()
    traits = {"first buy in 2 years": bool((~g["owner_cik"].isin(set(old["owner_cik"]))).any()), "holding raised 10%+": bool(raised),
              "CFO or outside director": bool(g["is_cfo"].any() or (g["is_director"].any() and not g["is_officer"].any())),
              "2+ insiders in 30 days": cluster >= 2, "$25k or more": value >= 25e3}
    return [k for k, v in traits.items() if v]


def insider_items(rows, history):
    items = []
    p = rows[rows["code"] == "P"]
    u = p["security"].fillna("").str.upper()
    p = p[u.str.contains(events.EQUITY_OK) & ~u.str.contains(events.EQUITY_BAD)]
    for acc, g in p.groupby("accession"):
        r = g.iloc[0]
        when = r["accepted"] if "accepted" in g and pd.notna(r["accepted"]) else r["filing_date"]
        h = history[(history["ticker"] == r["ticker"]) & (history["filing_date"] > r["filing_date"] - pd.Timedelta(days=30))
                    & (history["filing_date"] <= r["filing_date"])]
        cluster = len(set(h["owner_cik"]) | {r["owner_cik"]})
        shares, value = float(g["shares"].sum()), float(g["value"].sum())
        px = value / shares
        flags = {c: bool(g[c].any()) for c in ROLES.values()}
        traits = filing_score(g, history, cluster, value)
        items.append(dict(
            id=f"insider:{acc}", source="insider", ticker=r["ticker"],
            headline=f"{r['ticker']}: {role_text(flags)} bought ${value:,.0f} at ${fmt_px(px)}, score {len(traits)}/5",
            detail=f"{r['owner_name']} ({r['title'] or role_text(flags)}), {shares:,.0f} shares, {r['issuer_name']}; traded "
                   f"{g['trans_date'].min():%Y-%m-%d}; {cluster} insider(s) buying in 30 days; score {len(traits)}/5"
                   + (f" ({', '.join(traits)})" if traits else ""),
            when=when, precise=bool("accepted" in g and pd.notna(r["accepted"])), price=px, value=value, cluster=cluster, flags=flags,
            score=len(traits),
            url=f"https://www.sec.gov/Archives/edgar/data/{r['issuer_cik']}/{acc.replace('-', '')}/{acc}-index.htm"))
    return items


def congress_items(rows):
    items = []
    p = rows[(rows["code"] == "P") & (rows["asset_type"] == "ST")]
    for (doc, tk), g in p.groupby(["doc_id", "ticker"]):
        r = g.iloc[0]
        low = float(g["amount_low"].sum())
        items.append(dict(
            id=f"congress:{doc}:{tk}", source="congress", ticker=tk,
            headline=f"{tk}: Rep. {r['member']} bought {r['amount'] if len(g) == 1 else f'${low:,.0f}+'}",
            detail=f"{r['asset']} ({r['owner']}), {r['district']}; traded {g['trans_date'].min():%Y-%m-%d}, disclosed {r['filing_date']:%Y-%m-%d} "
                   f"({(r['filing_date'] - g['trans_date'].min()).days} days later)",
            when=r["filing_date"], precise=False, price=None, value=low,
            url=f"{congress.BASE}/ptr-pdfs/{r['filing_date'].year}/{doc}.pdf"))
    return items


def activist_items(rows):
    items = []
    for r in rows.itertuples():
        if not r.ticker:
            continue
        when = r.accepted if pd.notna(r.accepted) else r.filing_date
        items.append(dict(
            id=f"activist:{r.accession}", source="activist", ticker=r.ticker,
            headline=f"{r.ticker}: new 13D stake (over 5%) by {r.filer[:60]}",
            detail=f"{r.subject}; Schedule 13D = a holder above 5% who may seek influence",
            when=when, precise=bool(pd.notna(r.accepted)), price=None, value=None,
            url=f"https://www.sec.gov/Archives/edgar/data/{r.subject_cik}/{r.accession.replace('-', '')}/{r.accession}-index.htm"))
    return items


def matches(item, cfg):
    src = cfg.get(item["source"], {})
    if item["ticker"] in cfg["watchlist"]:
        return "watchlist"
    if not src.get("on", True):
        return None
    if item["source"] == "insider":
        if item["value"] < float(src.get("min_value") or 0):
            return None
        if item["cluster"] < int(src.get("min_insiders_30d") or 1):
            return None
        if item.get("score", 0) < int(src.get("min_score") or 0):
            return None
        if src.get("max_price") and item["price"] > float(src["max_price"]):
            return None
        want = [ROLES[x] for x in src.get("roles", []) if x in ROLES]
        if want and not any(item["flags"].get(c) for c in want):
            return None
        return insider_rule(src)
    if item["source"] == "congress":
        return f"House purchase >= ${float(src.get('min_amount') or 0):,.0f}" if item["value"] >= float(src.get("min_amount") or 0) else None
    return "new 13D stake"


def insider_rule(src):
    parts = []
    if int(src.get("min_score") or 0):
        parts.append(f"score {int(src['min_score'])}+")
    if float(src.get("min_value") or 0):
        parts.append(f"${float(src['min_value']):,.0f}+")
    if int(src.get("min_insiders_30d") or 1) > 1:
        parts.append(f"{int(src['min_insiders_30d'])}+ insiders in 30 days")
    if src.get("max_price"):
        parts.append(f"price up to ${float(src['max_price']):g}")
    roles = [x for x in src.get("roles", []) if x in ROLES]
    if roles:
        parts.append("by " + " / ".join(x.upper() if x in ("ceo", "cfo") else x for x in roles))
    if src.get("no_splits"):
        parts.append("no stock split since 2016")
    return "insider buy" + (": " + ", ".join(parts) if parts else "")


def split_free(pairs, cfg, table=None):
    if not cfg.get("insider", {}).get("no_splits"):
        return pairs
    held = lambda it, why: it["source"] == "insider" and why != "watchlist"
    tickers = sorted({it["ticker"] for it, why in pairs if held(it, why)})
    if not tickers:
        return pairs
    try:
        t = splits.cached(tickers) if table is None else table
    except (SystemExit, Exception):
        return pairs
    bad = set(t.index[splits.had(t)])
    return [(it, why) for it, why in pairs if not (held(it, why) and it["ticker"] in bad)]


def market_closes(tickers):
    from insider import alpaca
    end = (pd.Timestamp.today() - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    start = (pd.Timestamp.today() - pd.Timedelta(days=12)).strftime("%Y-%m-%d")
    out, tickers = {}, sorted(set(tickers))
    for i in range(0, len(tickers), 100):
        for sym, _, _, _, _, close, _, _ in alpaca.daily_bars(tickers[i:i + 100], start, end, "raw"):
            out[sym] = close
    return out


def flag_price_mismatch(items, closes=None):
    if not items:
        return
    try:
        closes = market_closes([it["ticker"] for it in items]) if closes is None else closes
    except (SystemExit, Exception):
        return
    for it in items:
        c = closes.get(it["ticker"])
        if c and not 0.67 <= it["price"] / c <= 1.5:
            it["headline"] += f" (CHECK: market price is ${fmt_px(c)})"
            it["detail"] = "The price on the form does not match the market: typo, other share class or wrong ticker. " + it["detail"]


def push(cfg, item):
    if not cfg.get("ntfy_topic"):
        return False
    url = f"{cfg.get('ntfy_server', 'https://ntfy.sh').rstrip('/')}/{cfg['ntfy_topic']}"
    try:
        req = urllib.request.Request(url, data=item["detail"].encode("utf-8"), method="POST",
                                     headers={"Title": item["headline"].encode("ascii", "replace").decode(), "Tags": "chart_with_upwards_trend",
                                              "Click": item["url"]})
        with urllib.request.urlopen(req, timeout=20):
            return True
    except Exception:
        return False


def read_log():
    if not LOG.exists():
        return []
    with LOG.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


class Engine:
    def __init__(self):
        self.lock = threading.Lock()
        self.rows = read_log()
        self.ids = {r["id"] for r in self.rows}
        self.sigs = {self.sig(r["source"], r["ticker"], r["value"], r["price"]) for r in self.rows}
        st = json.loads(STATE.read_text()) if STATE.exists() else {}
        self.seen = set(st.get("seen", []))
        self.last_poll = None
        self.last_congress = 0.0
        self.error = None
        self.running = False
        self.now = None

    def matching_now(self, days=30):
        cfg = load_config()
        key = (json.dumps({k: cfg[k] for k in ("insider", "congress", "activist", "watchlist")}, sort_keys=True), len(self.rows))
        if self.now and self.now[0] == key:
            return self.now[1]
        since = pd.Timestamp.today().normalize() - pd.Timedelta(days=days)
        p = store.purchases()
        items = insider_items(p[p["filing_date"] >= since], p)
        c, a = congress.load(), activist.load()
        if len(c):
            items += congress_items(c[c["filing_date"] >= since])
        if len(a):
            items += activist_items(a[a["filing_date"] >= since])
        ok = [it for it, _ in split_free([(it, why) for it, why in ((it, matches(it, cfg)) for it in items) if why], cfg)]
        ids = {it["id"] for it in ok} | {self.sig(it["source"], it["ticker"], it["value"], it["price"]) for it in ok if it["source"] == "insider"}
        self.now = (key, ids)
        return ids

    def recent_marked(self, n=300):
        try:
            ids = self.matching_now()
        except Exception:
            ids = None
        return [dict(r, match=ids is None or r["id"] in ids or (r["source"] == "insider" and self.sig(r["source"], r["ticker"], r["value"], r["price"]) in ids))
                for r in self.recent(n)]

    @staticmethod
    def sig(source, ticker, value, price):
        f = lambda v: "" if v in ("", None) else f"{float(v):.2f}"
        return f"{source}|{ticker}|{f(value)}|{f(price)}"

    def save_state(self):
        STATE.write_text(json.dumps({"seen": sorted(self.seen)[-20000:]}))

    def fire(self, item, cfg, reason, allow_push=True):
        sig = self.sig(item["source"], item["ticker"], item["value"], item["price"])
        if item["id"] in self.ids or (item["source"] == "insider" and sig in self.sigs):
            return False
        now = pd.Timestamp.now(tz="America/New_York").tz_localize(None)
        fresh = pd.notna(item["when"]) and now - pd.Timestamp(item["when"]) < pd.Timedelta(hours=3)
        pushed = bool(allow_push and fresh and push(cfg, item))
        when = pd.Timestamp(item["when"])
        row = dict(id=item["id"], detected=now.strftime("%Y-%m-%d %H:%M:%S"), source=item["source"], ticker=item["ticker"],
                   headline=item["headline"], detail=item["detail"],
                   when=when.strftime("%Y-%m-%d %H:%M:%S" if item["precise"] else "%Y-%m-%d"), precise=item["precise"],
                   price="" if item["price"] is None else round(item["price"], 4), value="" if item["value"] is None else round(item["value"]),
                   url=item["url"], reason=reason, pushed=pushed)
        with self.lock:
            new = not LOG.exists()
            with LOG.open("a", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=FIELDS)
                if new:
                    w.writeheader()
                w.writerow(row)
            self.rows.append({k: str(v) for k, v in row.items()})
            self.ids.add(item["id"])
            self.sigs.add(sig)
        return True

    def consider(self, items, cfg, allow_push=True):
        hits = [(it, matches(it, cfg)) for it in items]
        hits = split_free([(it, why) for it, why in hits if why and it["id"] not in self.ids], cfg)
        flag_price_mismatch([it for it, _ in hits if it["source"] == "insider"])
        return sum(self.fire(it, cfg, why, allow_push) for it, why in hits)

    def backfill(self, days=14):
        cfg = load_config()
        since = pd.Timestamp.today().normalize() - pd.Timedelta(days=days)
        p = store.purchases()
        n = self.consider(insider_items(p[p["filing_date"] >= since], p), cfg, False)
        c = congress.load()
        if len(c):
            n += self.consider(congress_items(c[c["filing_date"] >= since]), cfg, False)
        a = activist.load()
        if len(a):
            n += self.consider(activist_items(a[a["filing_date"] >= since]), cfg, False)
        return n

    def poll_insider(self, cfg):
        feed = edgar.current("4", pages=4, seen=self.seen)
        feed = feed[(feed["form"] == "4") & (feed["role"] == "Issuer")].drop_duplicates("accession")
        new = feed[~feed["accession"].isin(self.seen)]
        rows = []
        for r in new.itertuples():
            try:
                txt = edgar.filing_text(r.cik, r.accession)
            except TimeoutError:
                continue
            self.seen.add(r.accession)
            if txt:
                acc = edgar.accepted_time(txt)
                day = (acc if pd.notna(acc) else r.updated).normalize()
                rows += edgar.parse_form4(txt, r.accession, day)
        n = 0
        if rows:
            df = sec.clean(pd.DataFrame(rows))
            if len(df):
                store.append_feed(df)
                n = self.consider(insider_items(df, store.purchases()), cfg)
        return n

    def poll_activist(self, cfg):
        feed = edgar.current("SCHEDULE 13D", pages=1)
        feed = feed[(feed["form"] == "SCHEDULE 13D") & (feed["role"] == "Subject")].drop_duplicates("accession")
        new = feed[~feed["accession"].isin(self.seen)]
        if new.empty:
            return 0
        tickers = edgar.ticker_map()
        rows = []
        for r in new.itertuples():
            rec = activist.record(r.accession, r.form, r.cik, r.updated.normalize(), tickers)
            self.seen.add(r.accession)
            if rec:
                rows.append(rec)
        if not rows:
            return 0
        activist.save(activist.load(), rows)
        return self.consider(activist_items(pd.DataFrame(rows, columns=activist.COLUMNS)), cfg)

    def poll_congress(self, cfg):
        before = set(congress.load()["doc_id"])
        out, _ = congress.update((pd.Timestamp.today().year,))
        new = out[~out["doc_id"].isin(before)]
        return self.consider(congress_items(new), cfg) if len(new) else 0

    def poll_once(self):
        cfg = load_config()
        n = 0
        try:
            n += self.poll_insider(cfg)
            n += self.poll_activist(cfg)
            if time.time() - self.last_congress > 60 * float(cfg.get("congress_poll_minutes") or 30):
                self.last_congress = time.time()
                n += self.poll_congress(cfg)
            self.error = None
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
            traceback.print_exc()
        self.save_state()
        self.last_poll = pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")
        return n

    def loop(self):
        self.running = True
        try:
            self.backfill()
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
            traceback.print_exc()
        while self.running:
            self.poll_once()
            time.sleep(load_config()["poll_seconds"])

    def start(self):
        threading.Thread(target=self.loop, daemon=True).start()

    def recent(self, n=300):
        with self.lock:
            return sorted(self.rows, key=lambda r: r["when"], reverse=True)[:n]

    def status(self):
        cfg = load_config()
        return dict(running=self.running, last_poll=self.last_poll, error=self.error, count=len(self.rows),
                    push="on" if cfg.get("ntfy_topic") else "off", poll_seconds=cfg["poll_seconds"])


if __name__ == "__main__":
    e = Engine()
    print("backfilled", e.backfill(), "alerts;", "polled", e.poll_once(), "new", file=sys.stderr)
    for r in e.recent(15):
        print(r["when"], r["source"], r["headline"], "|", r["reason"])
