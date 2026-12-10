import re
import sys

import pandas as pd

from insider import edgar
from insider.paths import DERIVED

OUT = DERIVED / "activist_13d.parquet"
COLUMNS = ["accession", "form", "filing_date", "accepted", "subject_cik", "subject", "ticker", "filer"]
IDX_RE = re.compile(r"^(SC 13D|SCHEDULE 13D)\s{2,}.+?\s{2,}(\d+)\s+(\d{8})\s+edgar/data/\d+/([\d-]+)\.txt")
SUBJECT_RE = re.compile(r"<SUBJECT-COMPANY>.*?<CONFORMED-NAME>([^\n<]+).*?<CIK>(\d+)", re.S)
FILER_RE = re.compile(r"<FILED-BY>.*?<CONFORMED-NAME>([^\n<]+)", re.S)


def parse_header(txt):
    s = SUBJECT_RE.search(txt)
    if not s:
        return None
    filers = [x.strip() for x in FILER_RE.findall(txt)]
    return dict(subject=s.group(1).strip(), subject_cik=s.group(2).lstrip("0"), filer="; ".join(dict.fromkeys(filers)),
                accepted=edgar.accepted_time(txt))


def day(d):
    d = pd.Timestamp(d)
    q = (d.month - 1) // 3 + 1
    try:
        txt = edgar.fetch(f"https://www.sec.gov/Archives/edgar/daily-index/{d.year}/QTR{q}/form.{d:%Y%m%d}.idx", tries=2)
    except TimeoutError:
        return None
    if txt is None:
        return None
    seen = {}
    for line in txt.splitlines():
        m = IDX_RE.match(line)
        if m:
            seen.setdefault(m.group(4), (m.group(1), m.group(2)))
    return seen


def header(cik, accession):
    try:
        return edgar.fetch(f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}/{accession}-index-headers.html", tries=3)
    except TimeoutError:
        return None


def record(accession, form, cik, filing_date, tickers):
    h = parse_header(header(cik, accession) or "")
    if not h:
        return None
    return dict(accession=accession, form=form, filing_date=pd.Timestamp(filing_date), accepted=h["accepted"], subject_cik=h["subject_cik"],
                subject=h["subject"], ticker=tickers.get(h["subject_cik"], ""), filer=h["filer"])


def load():
    return pd.read_parquet(OUT) if OUT.exists() else pd.DataFrame(columns=COLUMNS)


def save(old, rows):
    if not rows:
        return old
    out = pd.concat([old, pd.DataFrame(rows, columns=COLUMNS)], ignore_index=True).drop_duplicates("accession").sort_values("filing_date")
    out.to_parquet(OUT, index=False)
    return out.reset_index(drop=True)


def update(start="2026-10-01", end=None):
    old = load()
    done = set(old["accession"])
    tickers = edgar.ticker_map()
    end = pd.Timestamp(end or pd.Timestamp.today().normalize() - pd.Timedelta(days=1))
    have = set(old["filing_date"].dt.normalize()) if len(old) else set()
    rows = []
    for d in pd.bdate_range(start, end):
        if d in have and d < end - pd.Timedelta(days=3):
            continue
        seen = day(d)
        if not seen:
            continue
        for acc, (form, cik) in seen.items():
            if acc in done:
                continue
            r = record(acc, form, cik, d, tickers)
            if r:
                rows.append(r)
        print(f"  13D {d:%Y-%m-%d}: {len(seen)} filings", file=sys.stderr, flush=True)
    return save(old, rows)


if __name__ == "__main__":
    a = update(*sys.argv[1:3])
    print(len(a), "13D filings;", int((a["ticker"] != "").sum()), "with a ticker")
    print(a.tail(8).to_string())
