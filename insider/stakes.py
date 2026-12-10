import gzip
import re
import sys

import numpy as np
import pandas as pd

from insider import edgar
from insider.paths import DERIVED

RAW = DERIVED / "stake_index.parquet"
OUT = DERIVED / "stake_filings.parquet"
LINE_RE = re.compile(r"^(SC 13D|SCHEDULE 13D|SC 13G|SCHEDULE 13G)\s{2,}(.+?)\s{2,}(\d+)\s+(\d{4}-\d{2}-\d{2})\s+edgar/data/\d+/([\d-]+)\.txt")
SUBJECT_RE = re.compile(r"<SUBJECT-COMPANY>.*?<CIK>(\d+)", re.S)
FIRST, LAST = (2015, 1), (2026, 3)
NEAR_DAYS = 730
RARE = 5
BUSY = 15


def quarters(first=FIRST, last=LAST):
    y, q = first
    while (y, q) <= last:
        yield y, q
        y, q = (y, q + 1) if q < 4 else (y + 1, 1)


def parse_index(txt):
    rows = []
    for line in txt.splitlines():
        m = LINE_RE.match(line)
        if m:
            rows.append((m.group(5), "13D" if "13D" in m.group(1) else "13G", m.group(4), m.group(3), m.group(2).strip()))
    return pd.DataFrame(rows, columns=["accession", "form", "filing_date", "cik", "name"])


def download():
    old = pd.read_parquet(RAW) if RAW.exists() else pd.DataFrame(columns=["accession", "form", "filing_date", "cik", "name", "quarter"])
    have, parts = set(old["quarter"]), [old]
    for y, q in quarters():
        key = f"{y}Q{q}"
        if key in have:
            continue
        body = edgar.fetch(f"https://www.sec.gov/Archives/edgar/full-index/{y}/QTR{q}/form.gz", raw=True)
        d = parse_index(gzip.decompress(body).decode("latin-1") if body else "").assign(quarter=key)
        print(key, len(d), file=sys.stderr, flush=True)
        parts.append(d)
        pd.concat(parts, ignore_index=True).to_parquet(RAW, index=False)
    return pd.concat(parts, ignore_index=True)


def ticker_table(trades):
    t = trades[["issuer_cik", "ticker", "filing_date"]].copy()
    t["issuer_cik"] = t["issuer_cik"].astype(str).str.lstrip("0")
    t["month"] = t["filing_date"].dt.to_period("M").dt.to_timestamp()
    return t.drop_duplicates(["issuer_cik", "ticker", "month"])[["issuer_cik", "ticker", "month"]].sort_values("month")


def nearest_ticker(ciks, dates, table):
    q = pd.DataFrame({"issuer_cik": ciks, "month": pd.to_datetime(dates)}).reset_index().sort_values("month")
    q["month"], table = q["month"].astype("datetime64[ns]"), table.assign(month=table["month"].astype("datetime64[ns]")).sort_values("month")
    m = pd.merge_asof(q, table, on="month", by="issuer_cik", direction="nearest", tolerance=pd.Timedelta(days=NEAR_DAYS))
    return m.sort_values("index")["ticker"].to_numpy()


def resolve(raw, table, header=None):
    raw = raw.assign(cik=raw["cik"].astype(str).str.lstrip("0"), filing_date=pd.to_datetime(raw["filing_date"]))
    raw["ticker"] = nearest_ticker(raw["cik"], raw["filing_date"], table)
    seen = raw.groupby("cik")["accession"].nunique()
    busy = raw.groupby(["cik", raw["filing_date"].dt.year])["accession"].nunique().groupby("cik").max()
    rows = []
    for acc, g in raw[raw["accession"].isin(set(raw.loc[raw["ticker"].notna(), "accession"]))].groupby("accession", sort=False):
        subj = g[g["ticker"].notna()].drop_duplicates("cik")
        n = subj["cik"].map(seen).sort_values()
        first = subj.loc[n.index[0], "cik"]
        clear = busy[first] <= BUSY and (len(subj) == 1 or n.iloc[0] * RARE <= n.iloc[1])
        cik, read = (first if clear else None), False
        if cik is None and header is not None and g["form"].iloc[0] == "13D":
            m = SUBJECT_RE.search(header(str(g["cik"].iloc[0]), acc) or "")
            cik, read = (m.group(1).lstrip("0") if m else None), True
        subj = subj[subj["cik"] == cik]
        if subj.empty:
            continue
        s = subj.iloc[0]
        others = g[g["cik"] != s["cik"]]
        rows.append(dict(accession=acc, form=s["form"], filing_date=s["filing_date"], subject_cik=s["cik"], subject=s["name"], ticker=s["ticker"],
                         filer_cik=";".join(others["cik"]), filer="; ".join(others["name"]), header_read=read))
    return pd.DataFrame(rows, columns=["accession", "form", "filing_date", "subject_cik", "subject", "ticker", "filer_cik", "filer", "header_read"])


def repeat_filers(d, years=3):
    f = d[d["form"] == "13D"].assign(one=d["filer_cik"].str.split(";")).explode("one")
    f = f[f["one"].fillna("") != ""].sort_values("filing_date")
    prior = np.zeros(len(f), dtype=int)
    for _, idx in f.groupby("one").indices.items():
        t = f["filing_date"].to_numpy()[idx]
        lo = np.searchsorted(t, t - np.timedelta64(365 * years, "D"), side="left")
        prior[idx] = np.arange(len(idx)) - lo
    f["prior"] = prior
    return f.groupby("accession")["prior"].max()


def build(header=None):
    from insider import activist, sec
    raw = download()
    out = resolve(raw, ticker_table(sec.load()), header or activist.header)
    out["filer_prior_13d"] = out["accession"].map(repeat_filers(out)).fillna(0).astype(int)
    out = out.sort_values(["filing_date", "accession"]).reset_index(drop=True)
    out.to_parquet(OUT, index=False)
    return out


def load():
    return pd.read_parquet(OUT)


if __name__ == "__main__":
    d = build()
    print(len(d), d["form"].value_counts().to_dict(), int(d["header_read"].sum()), d["filing_date"].min(), d["filing_date"].max())
    print(d.groupby([d["filing_date"].dt.year, "form"]).size().unstack().to_string())
