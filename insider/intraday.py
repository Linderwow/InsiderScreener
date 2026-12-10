import re
import sys

import numpy as np
import pandas as pd

from insider import alpaca, edgar, sec
from insider.paths import DERIVED
from insider.study import nw_t

OUT = DERIVED / "intraday_entry_sample.parquet"


def acceptance(cik, acc):
    txt = None
    try:
        txt = edgar.fetch(f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc}.txt", tries=3)
    except TimeoutError:
        return None
    if not txt:
        return None
    m = re.search(r"<ACCEPTANCE-DATETIME>(\d{14})", txt[:5000])
    return pd.Timestamp(m.group(1)).tz_localize("America/New_York") if m else None


def minute_open_after(sym, t):
    a = (t + pd.Timedelta(minutes=2)).tz_convert("UTC")
    b = a + pd.Timedelta(minutes=30)
    rows = alpaca.get(dict(symbols=sym, timeframe="1Min", start=a.strftime("%Y-%m-%dT%H:%M:%SZ"), end=b.strftime("%Y-%m-%dT%H:%M:%SZ"),
                           limit=50, adjustment="all", feed="sip", sort="asc"))
    bars = (rows.get("bars") or {}).get(sym) or []
    return (bars[0]["o"], bars[0]["t"]) if bars else (np.nan, None)


def run(n=2000, seed=3):
    ev = pd.read_parquet(DERIVED / "events_attached.parquet")
    ev = ev[(ev["filing_date"] >= "2022-01-01") & (ev["filing_date"] <= "2026-09-30")].sample(n, random_state=seed)
    tr = sec.load()
    tr = tr[(tr["code"] == "P")][["ticker", "filing_date", "accession", "issuer_cik"]].drop_duplicates(["ticker", "filing_date"])
    ev = ev.merge(tr, on=["ticker", "filing_date"], how="left", suffixes=("", "_t"))
    rows = []
    for i, r in enumerate(ev.itertuples()):
        t = acceptance(r.issuer_cik_t if isinstance(r.issuer_cik_t, str) else r.issuer_cik, r.accession)
        rec = dict(ticker=r.ticker, filing_date=r.filing_date, ei=r.ei, col=r.col, accepted=t, cell=r.cell, cost_q=r.cost_q,
                   entry_open=r.entry_open)
        if t is not None and t.normalize().tz_localize(None) == r.filing_date and (9, 30) <= (t.hour, t.minute) < (15, 50):
            px, ts = minute_open_after(r.ticker, t)
            rec.update(intraday_px=px, intraday_ts=ts)
        rows.append(rec)
        if i % 200 == 199:
            print(i + 1, n, file=sys.stderr, flush=True)
    out = pd.DataFrame(rows)
    out.to_parquet(OUT, index=False)
    return out


def grade(out):
    from insider.panel import Panel
    p = Panel()
    x = out.dropna(subset=["intraday_px"]).copy()
    ci, ei = x["col"].to_numpy(), x["ei"].to_numpy()
    x["exit5"] = p.cf[np.minimum(ei + 3, len(p.dates) - 1), ci]
    x["prev_close"] = p.cf[ei - 2, ci]
    x["iwm5"] = p.cf[np.minimum(ei + 3, len(p.dates) - 1), p.col["IWM"]] / p.cf[ei - 2, p.col["IWM"]] - 1
    x["pre_move"] = x["intraday_px"] / x["prev_close"] - 1
    x["gain_vs_next_open"] = x["entry_open"] / x["intraday_px"] - 1
    x["net_intraday"] = x["exit5"] / x["intraday_px"] - 1 - x["cost_q"] / 2 - 0.0005 - x["iwm5"]
    x["net_next_open"] = x["exit5"] / x["entry_open"] - 1 - 0.001 - x["iwm5"]
    x["dec"] = x["cell"] // 3
    d = x["filing_date"].dt.to_period("M")
    res = {}
    for lab, m in (("all", x["dec"] >= 0), ("liquid half (dec>=5)", x["dec"] >= 5)):
        y = x[m]
        res[lab] = dict(n=len(y), pre_move=y["pre_move"].mean(), gain_vs_next_open=y["gain_vs_next_open"].mean(),
                        half_spread=(y["cost_q"] / 2).mean(),
                        net_intraday_vs_iwm=y["net_intraday"].mean(), t_intraday=nw_t(y.groupby(d[m])["net_intraday"].mean().values, 1),
                        net_next_open_auction_vs_iwm=y["net_next_open"].mean())
    return x, res


if __name__ == "__main__":
    import json
    out = run() if not OUT.exists() else pd.read_parquet(OUT)
    print("accepted times found:", int(out["accepted"].notna().sum()), "intraday (09:30-15:50 on the filing day):", int(out["intraday_px"].notna().sum()))
    _, res = grade(out)
    print(json.dumps(res, indent=1, default=float))
