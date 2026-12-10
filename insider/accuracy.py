import json
import re
from collections import Counter
import sys
import time
import urllib.request

import numpy as np
import pandas as pd

from insider import congress, edgar, sec
from insider.paths import DERIVED, RESULTS, SEC_RAW

OUT = RESULTS / "accuracy.json"
PARITY_CACHE = DERIVED / "edgar_parity"
PARITY_DAYS = ["2026-07-07", "2026-07-21", "2026-08-04", "2026-08-14", "2026-08-27"]
OI_URL = ("http://openinsider.com/screener?s=&o=&pl=&ph=&ll=&lh=&fd=-1&fdr={a}+-+{b}&td=0&tdr=&fdlyl=&fdlyh=&daysago=&xp=1"
          "&vl=&vh=&ocl=&och=&sic1=-1&sicl=100&sich=9999&grp=0&nfl=&nfh=&nil=&nih=&nol=&noh=&v2l=&v2h=&oc2l=&oc2h=&sortcol=0"
          "&cnt=1000&page={p}")
ROW_RE = re.compile(r'<tr style="background:[^"]*"><td align=right>([A-Z]*)</td><td align=right><div><a href="[^"]*/edgar/data/\d+/(\d{10})(\d{2})(\d{6})/'
                    r'[^"]*"[^>]*>([\d\- :]+)</a></div></td><td align=right><div>([\d\-]+)</div></td><td><b>\s*<a href="/([^"]+)"', re.S)


def key(df):
    return (df["accession"] + "|" + df["code"] + "|" + df["trans_date"].dt.strftime("%Y-%m-%d") + "|"
            + df["shares"].round(0).astype("int64").astype(str))


def compare(ed, bk):
    ca, cb = Counter(key(ed)), Counter(key(bk))
    pa, pb = ed.assign(k=key(ed)).groupby("k")["price"].apply(sorted), bk.assign(k=key(bk)).groupby("k")["price"].apply(sorted)
    same_price = sum(sum(abs(x - y) <= 0.0051 for x, y in zip(pa[k], pb[k])) for k in (ca & cb))
    extra = ed[key(ed).isin(set(ca - cb))]
    return dict(bulk=sum(cb.values()), edgar=sum(ca.values()), matched=sum((ca & cb).values()), missed=sum((cb - ca).values()),
                extra=sum((ca - cb).values()), same_price=int(same_price), extra_under_half_cent=int((extra["price"] < 0.005).sum()),
                missed_keys=sorted((cb - ca))[:5], extra_keys=sorted((ca - cb))[:5])


def parity(days=PARITY_DAYS):
    bulk = sec.clean(sec.parse_quarter(SEC_RAW / "2026q3_form345.zip"))
    rows, live = [], edgar.CACHE
    edgar.CACHE = PARITY_CACHE
    try:
        for d in days:
            ed = sec.clean(edgar.day_trades(d))
            bk = bulk[bulk["filing_date"] == pd.Timestamp(d)]
            for code in ("P", "S"):
                rows.append(dict(day=d, code=code, **compare(ed[ed["code"] == code], bk[bk["code"] == code])))
    finally:
        edgar.CACHE = live
    return pd.DataFrame(rows)


def openinsider(a, b):
    out = []
    for p in range(1, 20):
        url = OI_URL.format(a=pd.Timestamp(a).strftime("%m%%2F%d%%2F%Y"), b=pd.Timestamp(b).strftime("%m%%2F%d%%2F%Y"), p=p)
        txt = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 research"}), timeout=90).read().decode("utf-8", "replace")
        rows = ROW_RE.findall(txt)
        out += [dict(flags=f, accession=f"{x}-{y}-{z}", accepted=pd.Timestamp(t), trade_date=pd.Timestamp(td), ticker=tk) for f, x, y, z, t, td, tk in rows]
        if len(rows) < 1000:
            break
        time.sleep(2)
    return pd.DataFrame(out)


def vs_openinsider(a="2026-10-01", b="2026-11-30"):
    oi = openinsider(a, b)
    live = pd.read_parquet(DERIVED / "insider_trades_live.parquet")
    raw = pd.concat([pd.read_parquet(p) for p in sorted(edgar.CACHE.glob("*.parquet"))], ignore_index=True)
    lo, hi = pd.Timestamp(a) + pd.Timedelta(days=3), pd.Timestamp(b) - pd.Timedelta(days=3)
    oi = oi[(oi["accepted"] >= lo) & (oi["accepted"] < hi)]
    ours = live[(live["code"] == "P") & (live["filing_date"] >= lo) & (live["filing_date"] < hi)]
    ours_acc, raw_acc = set(ours["accession"]), set(raw.loc[raw["code"] == "P", "accession"])
    oi_orig = oi[~oi["flags"].str.contains("A")]
    theirs = set(oi_orig["accession"])
    miss = oi_orig[~oi_orig["accession"].isin(ours_acc)].copy()
    first = raw[raw["code"] == "P"].drop_duplicates("accession").set_index("accession")

    def why(acc):
        if acc not in first.index:
            return "not read"
        r = first.loc[acc]
        if not (r["price"] > 0):
            return "no price on the form"
        if not (0 <= (r["filing_date"] - r["trans_date"]).days <= 365):
            return "trade more than a year old"
        if r["acq_disp"] != "A":
            return "marked as a disposal on the form"
        return "ticker not usable"

    miss["why"] = [why(x) for x in miss["accession"]]
    return dict(window=f"{lo.date()} .. {(hi - pd.Timedelta(days=1)).date()}", openinsider_filings=len(theirs),
                openinsider_amendments_skipped=int(oi["flags"].str.contains("A").sum()),
                ours_filings=len(ours_acc), both=len(theirs & ours_acc),
                recall_vs_openinsider=len(theirs & ours_acc) / max(1, len(theirs)),
                only_openinsider=len(theirs - ours_acc), only_ours=len(ours_acc - theirs),
                only_openinsider_why=miss["why"].value_counts().to_dict(),
                only_openinsider_examples=miss.head(8)[["accession", "ticker", "accepted"]].astype(str).to_dict("records"),
                only_ours_examples=ours[~ours["accession"].isin(theirs)].drop_duplicates("accession").head(8)[
                    ["accession", "ticker", "filing_date", "security", "price"]].astype(str).to_dict("records"))


def hit_rates():
    from insider.study import HOLDOUT, PRIMARY, window
    a = pd.read_parquet(DERIVED / "events_attached.parquet")
    a = a[a["valid"]] if "valid" in a else a
    res = {}
    for lab, w in (("2016-21", PRIMARY), ("2022-26", HOLDOUT)):
        x = window(a, w)
        r = {}
        for h in (5, 21, 63, 252):
            c = x[f"car{h}"].dropna()
            n = (x[f"car{h}"] - x["cost_q"]).dropna()
            r[h] = dict(n=int(len(c)), beat_matched_gross=float((c > 0).mean()), beat_matched_net=float((n > 0).mean()),
                        up_raw=float((x[f"r{h}"].dropna() > 0).mean()), median_gross=float(c.median()), mean_gross=float(c.mean()))
        res[lab] = r
    return res


def congress_summary():
    if not congress.DOCS.exists():
        return None
    d, c = pd.read_parquet(congress.DOCS), congress.load()
    n, scanned = len(d), int(d["status"].str.startswith("scanned").sum())
    tags, parsed = int(d["stock_tags"].sum()), int(d["parsed"].sum())
    out = dict(reports=n, scanned=scanned, stock_tags=tags, parsed=parsed,
               note=f"House trade reports {c['filing_date'].min():%Y-%m-%d} to {c['filing_date'].max():%Y-%m-%d}: {n:,} reports; {scanned:,} "
                    f"({scanned / max(1, n):.0%}) are scanned paper forms that cannot be read by machine. In the readable ones the reader "
                    f"captured {parsed:,} of {tags:,} stock lines ({parsed / max(1, tags):.1%}). Amounts are ranges, not exact dollars, and "
                    f"the median report arrives {(c['filing_date'] - c['trans_date']).dt.days.median():.0f} days after the trade.")
    p = RESULTS / "congress_study.json"
    if p.exists():
        st = json.loads(p.read_text())["H1 every purchase"]
        out["study"] = [r for r in st["rows"] if "mean" in r]
        best = max((r["t"] for r in out["study"]), default=float("nan"))
        out["study_note"] = (f"Buying the first open after each disclosure, {st['priced']:,} purchases, net of 10 bps, against SPY. Best t "
                             f"{best:.2f}; the bar fixed in advance was 2.4. " + ("No evidence of an edge." if not best >= 2.4 else
                                                                                 "Passes the first gate only; see RESULTS.md."))
    return out


def main():
    res = {}
    res["hit_rates"] = hit_rates()
    res["vs_openinsider"] = vs_openinsider()
    o = res["vs_openinsider"]
    res["openinsider_note"] = ("The ones it does not have: " + "; ".join(f"{v} {k}" for k, v in o["only_openinsider_why"].items())
                               + ". Those are left out on purpose: they cannot be priced or acted on.") if o["only_openinsider"] else ""
    p = parity()
    res["parity_rows"] = p.drop(columns=["missed_keys", "extra_keys"]).to_dict("records")
    res["parity_total"] = {c: g[["bulk", "edgar", "matched", "missed", "extra", "same_price", "extra_under_half_cent"]].sum().astype(int).to_dict()
                           for c, g in p.groupby("code")}
    res["congress"] = congress_summary()
    OUT.write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({k: v for k, v in res.items() if k != "parity_rows"}, indent=1, default=str))


if __name__ == "__main__":
    main()
