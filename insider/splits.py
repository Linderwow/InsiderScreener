import json

import numpy as np
import pandas as pd

from insider import alpaca, toplist
from insider.paths import DERIVED, RESULTS

LINE = 0.15
GAP = 20
START = "2016-01-01"
OUT = RESULTS / "split_study.json"
LOOKS = {"since 2016": None, "5 years": 1260, "2 years": 504, "1 year": 252}
KINDS = ("any", "reverse", "forward")
PAGE = ("any", "since 2016")
COLS = ["split_n", "split_last", "split_text"]
_memo = {}


def label(kind, factor):
    k = round(factor)
    if kind == "reverse":
        return f"1-for-{k if abs(factor - k) < 0.05 * factor else round(factor, 1):g} reverse split"
    return f"{k if abs(factor - k) < 0.05 else round(factor, 2):g}-for-1 split"


def events(dates, raw, adj, line=LINE):
    d = pd.DataFrame(dict(date=list(dates), raw=np.asarray(raw, dtype=float), adj=np.asarray(adj, dtype=float))).dropna()
    d = d[(d["raw"] > 0) & (d["adj"] > 0)].sort_values("date")
    if len(d) < 2:
        return []
    ratio = (d["raw"] / d["adj"]).to_numpy()
    step = ratio[1:] / ratio[:-1]
    out = []
    for i in np.flatnonzero((step >= 1 + line) | (step <= 1 / (1 + line))):
        kind = "reverse" if step[i] > 1 else "forward"
        factor = float(step[i] if kind == "reverse" else 1 / step[i])
        out.append(dict(date=str(d["date"].iloc[i + 1])[:10], kind=kind, factor=factor, text=label(kind, factor)))
    return out


def summary(ev):
    if not ev:
        return dict(split_n=0, split_last="", split_text="")
    last = ev[-1]
    return dict(split_n=len(ev), split_last=last["date"][:7], split_text=f"{last['text']} in {last['date'][:7]}" + (f" ({len(ev)} splits since 2016)" if len(ev) > 1 else ""))


def monthly(tickers, end, adjustment):
    tickers, rows = sorted(set(tickers)), []
    for i in range(0, len(tickers), 100):
        rows += alpaca.daily_bars(tickers[i:i + 100], START, end, adjustment, "1Month")
    return pd.DataFrame(rows, columns=["symbol", "date", "open", "high", "low", "close", "volume", "vwap"])[["symbol", "date", "close"]]


def table(raw, adj):
    m = raw.merge(adj, on=["symbol", "date"], suffixes=("_raw", "_adj"))
    return pd.DataFrame({s: summary(events(g["date"], g["close_raw"], g["close_adj"])) for s, g in m.groupby("symbol")}, index=COLS).T if len(m) else pd.DataFrame(columns=COLS)


def live(tickers, end=None):
    end = end or (pd.Timestamp.today() - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    tickers = sorted(set(tickers))
    if not tickers:
        return pd.DataFrame(columns=COLS)
    return table(monthly(tickers, end, "raw"), monthly(tickers, end, "split"))


def cached(tickers, end=None):
    day = pd.Timestamp.today().strftime("%Y-%m-%d")
    if _memo.get("day") != day:
        _memo.clear()
        _memo["day"] = day
    tickers = sorted(set(tickers))
    need = [s for s in tickers if s not in _memo]
    if need:
        t = live(need, end)
        for s in need:
            _memo[s] = t.loc[s].to_dict() if s in t.index else summary([])
    return pd.DataFrame({s: _memo[s] for s in tickers}, index=COLS).T if tickers else pd.DataFrame(columns=COLS)


def had(rows):
    return (pd.to_numeric(rows["split_n"], errors="coerce").fillna(0) > 0) if "split_n" in rows else pd.Series(False, index=rows.index)


class History:
    def __init__(self, c, cr, line=LINE, gap=GAP):
        n, m = c.shape
        self.rev, self.fwd, self.seg = (np.zeros((n, m), dtype=np.int16) for _ in range(3))
        for j in range(m):
            idx = np.flatnonzero((c[:, j] > 0) & (cr[:, j] > 0))
            if len(idx) < 2:
                continue
            ratio = cr[idx, j].astype(np.float64) / c[idx, j]
            step, near = ratio[1:] / ratio[:-1], (idx[1:] - idx[:-1]) <= gap
            up, down = np.zeros(n, dtype=np.int16), np.zeros(n, dtype=np.int16)
            up[idx[1:][near & (step >= 1 + line)]] = 1
            down[idx[1:][near & (step <= 1 / (1 + line))]] = 1
            self.rev[:, j], self.fwd[:, j] = np.cumsum(up), np.cumsum(down)
            starts = np.concatenate([[idx[0]], idx[1:][~near]])
            self.seg[:, j] = starts[np.clip(np.searchsorted(starts, np.arange(n), side="right") - 1, 0, None)]

    def count(self, ei, ci, kind, look=None):
        ei, ci = np.asarray(ei), np.asarray(ci)
        at = np.maximum(ei - 1, 0)
        lo = self.seg[at, ci].astype(np.int64)
        if look:
            lo = np.maximum(lo, at - look)
        lo = np.minimum(lo, at)
        r = self.rev[at, ci].astype(np.int64) - self.rev[lo, ci]
        f = self.fwd[at, ci].astype(np.int64) - self.fwd[lo, ci]
        return r if kind == "reverse" else f if kind == "forward" else r + f

    def had(self, ei, ci, kind="any", look=None):
        return self.count(ei, ci, kind, look) > 0


def study():
    from insider import best, multibagger
    from insider.panel import Panel
    from insider.study import HOLDOUT, PRIMARY, stats, valid, window
    p = Panel()
    H = History(p.c, p.cr)
    a = toplist.score(pd.read_parquet(DERIVED / "events_attached.parquet"))
    ev = best.candidates(a, p)
    ei, ci = ev["ei"].to_numpy(), ev["col"].to_numpy()
    lists = []
    for kind in KINDS:
        for name, look in LOOKS.items():
            clean = ev[~H.had(ei, ci, kind, look)]
            for tag, rule in (("Fresh 20", best.FRESH), ("Best 20", best.SHOWN)):
                lists.append(dict(list=tag, gate=f"no {'' if kind == 'any' else kind + ' '}split, {name}", kind=kind, look=name,
                                  page=bool((kind, name) == PAGE), **best.measure(best.picks(clean, rule, best.SIZE), best.HOLD)))
    page = ~H.had(ei, ci, "any", None)
    for tag, rule in (("Fresh 20", best.FRESH), ("Best 20", best.SHOWN)):
        lists.append(dict(list=tag, gate="control: only stocks with a split since 2016", kind="with", look="since 2016", page=False,
                          **best.measure(best.picks(ev[~page], rule, best.SIZE), best.HOLD)))
    for tag, rule in (("Fresh 20, $0.50-$10", best.LOW_FRESH), ("Best 20, $0.50-$10", best.LOW_BEST)):
        lists.append(dict(list=tag, gate="no split, since 2016", kind="any", look="since 2016", page=True,
                          **best.measure(best.picks(ev[page], rule, best.SIZE), best.HOLD)))
    for tag, rule in (("Best 20, not run up", best.CALM), ("Best 20, not run up, $0.50-$10", best.LOW_CALM)):
        lists.append(dict(list=tag, gate="no split, since 2016", kind="any", look="since 2016", page=True,
                          **best.measure(best.picks(ev[page], rule, best.SIZE), best.HOLD)))
    b = valid(a)
    b = b[(b["score"] >= toplist.MIN_SCORE) & ~b["only_10pct"].astype(bool)]
    rev = H.had(b["ei"].to_numpy(), b["col"].to_numpy(), "reverse", None)
    groups = []
    for name, sub in (("score 4+ purchases, no reverse split since 2016", b[~rev]), ("score 4+ purchases, reverse split since 2016", b[rev])):
        for h in (63, 252):
            r = dict(group=name, h=h)
            for lab, w in (("prim", PRIMARY), ("hold", HOLDOUT)):
                s = stats(window(sub, w), h, net=True, cost="cost_q")
                r.update({f"n_{lab}": s.get("n", 0), f"net_{lab}": s.get("mean"), f"median_{lab}": s.get("median"), f"hit_{lab}": s.get("hit"),
                          f"t_{lab}": s.get("t")})
            groups.append(r)
    seg = multibagger.segments(p, False)
    pk = multibagger.peaks(p, seg)
    ao = multibagger.outcomes(valid(a)[~valid(a)["only_10pct"].astype(bool)], p, pk, seg)
    uo = multibagger.outcomes(multibagger.universe(p), p, pk, seg)
    m10 = ao[ao["px"].between(*multibagger.LOW_BAND) & (ao["pre63"] >= 0.3)]
    ul = uo[uo["px"].between(*multibagger.LOW_BAND)]
    flag = lambda d, kind: H.had(d["ei"].to_numpy(), d["col"].to_numpy(), kind, None)
    x5 = [dict(label=name, **multibagger.stat(sub, multibagger.MAIN)) for name, sub in (
        ("5-10x profile, no split since 2016", m10[~flag(m10, "any")]), ("5-10x profile, no reverse split since 2016", m10[~flag(m10, "reverse")]),
        ("5-10x profile, reverse split since 2016", m10[flag(m10, "reverse")]),
        ("every stock at $0.50-$5, no reverse split since 2016", ul[~flag(ul, "reverse")]),
        ("every stock at $0.50-$5, reverse split since 2016", ul[flag(ul, "reverse")]))]
    share = dict(events_any=float((~page).mean()), events_reverse=float(H.had(ei, ci, "reverse", None).mean()),
                 events_forward=float(H.had(ei, ci, "forward", None).mean()), cheap_reverse=float(flag(ul, "reverse").mean()))
    n = np.diff(np.vstack([np.zeros((1, H.rev.shape[1]), dtype=np.int16), H.rev]), axis=0).sum(), np.diff(np.vstack([np.zeros((1, H.fwd.shape[1]), dtype=np.int16), H.fwd]), axis=0).sum()
    doc = dict(line=LINE, page=list(PAGE), reverse_events=int(n[0]), forward_events=int(n[1]), share=share,
               lists=json.loads(pd.DataFrame(lists).to_json(orient="records")), groups=json.loads(pd.DataFrame(groups).to_json(orient="records")),
               x5=json.loads(pd.DataFrame(x5).to_json(orient="records")))
    OUT.write_text(json.dumps(doc, indent=1))
    return doc


def meta():
    if not OUT.exists():
        return {}
    j = json.loads(OUT.read_text())
    return dict(page=j["page"], lists=[r for r in j["lists"] if r["page"]], controls=[r for r in j["lists"] if r["kind"] == "with"], x5=j["x5"], share=j["share"])


if __name__ == "__main__":
    pd.set_option("display.width", 320)
    d = study()
    print(d["reverse_events"], "reverse and", d["forward_events"], "forward splits in the panel;", d["share"])
    t = pd.DataFrame(d["lists"])
    print(t[["list", "gate", "lists_prim", "lists_hold", "n_prim", "n_hold", "net_prim", "net_hold", "median_prim", "median_hold", "hit_hold", "t_prim", "t_hold",
             "t5_prim", "t5_hold", "vs_iwm_hold", "worst_list_hold", "passes"]].to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    print(pd.DataFrame(d["groups"]).to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    print(pd.DataFrame(d["x5"])[["label", "n_prim", "n_hold", "x2_prim", "x2_hold", "x5_prim", "x5_hold", "x10_prim", "x10_hold", "half_prim", "half_hold", "median_prim",
                                 "median_hold", "basket_prim", "basket_hold", "t_prim", "t_hold"]].to_string(index=False, float_format=lambda v: f"{v:.3f}"))
