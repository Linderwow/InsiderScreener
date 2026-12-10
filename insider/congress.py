import io
import re
import sys
import time
import urllib.error
import urllib.request
import zipfile

import pandas as pd

from insider.paths import DERIVED

TRADES = DERIVED / "congress_trades.parquet"
DOCS = DERIVED / "congress_docs.parquet"
BASE = "https://disclosures-clerk.house.gov/public_disc"
UA = "Mozilla/5.0 research"
PACE = 0.3
REC_RE = re.compile(
    r"\(([A-Z][A-Z.\-]{0,6})\)\s*\[([A-Z]{2})\]\s*(P|S \(partial\)|S|E)\s+(\d{1,2}/\d{1,2}/\d{4})\s+(\d{1,2}/\d{1,2}/\d{4})\s+"
    r"(\$[\d,]+\s*-\s*\$[\d,]+|Over \$[\d,]+|\$[\d,]+)")
AMOUNT_LOW = re.compile(r"\$([\d,]+)")
HEADER_LINE = re.compile(r"[\d/ ]+|Gains >|Cap\.|Amount|Date|Type|Notification|Transaction|ID|Owner Asset")
COLUMNS = ["ticker", "asset_type", "code", "partial", "trans_date", "notified", "amount", "amount_low", "amount_high", "owner",
           "asset", "doc_id", "member", "district", "filing_date"]


def get(url, tries=4):
    for n in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            time.sleep(3 * 2 ** n)
        except Exception:
            time.sleep(3 * 2 ** n)
    raise TimeoutError(url)


def index(year):
    raw = get(f"{BASE}/financial-pdfs/{year}FD.zip")
    if raw is None:
        return pd.DataFrame(columns=["doc_id", "year", "member", "district", "filing_date"])
    z = zipfile.ZipFile(io.BytesIO(raw))
    txt = z.read(f"{year}FD.txt").decode("utf-8", "replace")
    df = pd.read_csv(io.StringIO(txt), sep="\t", dtype=str).fillna("")
    df = df[df["FilingType"] == "P"].copy()
    df["member"] = (df["First"] + " " + df["Last"] + " " + df["Suffix"]).str.replace(r"\s+", " ", regex=True).str.strip()
    df["filing_date"] = pd.to_datetime(df["FilingDate"], format="%m/%d/%Y", errors="coerce")
    df["year"] = int(year)
    return df.rename(columns={"StateDst": "district", "DocID": "doc_id"})[["doc_id", "year", "member", "district", "filing_date"]]


def pdf_text(raw):
    import pymupdf
    with pymupdf.open(stream=raw, filetype="pdf") as d:
        return "\n".join(p.get_text() for p in d)


def asset_name(segment):
    keep = []
    for line in reversed([x.strip() for x in segment.split("\n") if x.strip()]):
        if ":" in line or "$" in line or "?" in line or HEADER_LINE.fullmatch(line):
            break
        keep.append(line)
        if len(keep) == 3:
            break
    return " ".join(reversed(keep))


def parse_ptr(text):
    flat = re.sub(r"[ \t]+", " ", text.replace(chr(0), ""))
    rows, prev = [], 0
    for m in REC_RE.finditer(flat):
        head = asset_name(flat[prev:m.start()])
        owner = "Self"
        om = re.match(r"^(SP|JT|DC)\s+(.*)$", head)
        if om:
            owner, head = om.group(1), om.group(2)
        low = AMOUNT_LOW.findall(m.group(6))
        rows.append(dict(ticker=m.group(1).replace("-", "."), asset_type=m.group(2), code=m.group(3)[0], partial="partial" in m.group(3),
                         trans_date=pd.to_datetime(m.group(4), format="%m/%d/%Y", errors="coerce"),
                         notified=pd.to_datetime(m.group(5), format="%m/%d/%Y", errors="coerce"),
                         amount=re.sub(r"\s+", " ", m.group(6)), amount_low=float(low[0].replace(",", "")),
                         amount_high=float(low[-1].replace(",", "")), owner=owner, asset=head[:120]))
        prev = m.end()
    return rows


def read_report(r):
    try:
        raw = get(f"{BASE}/ptr-pdfs/{r.year}/{r.doc_id}.pdf")
    except TimeoutError:
        return None, []
    if raw is None:
        return (r.doc_id, "missing", 0, 0), []
    try:
        text = pdf_text(raw)
    except Exception:
        return (r.doc_id, "unreadable", 0, 0), []
    if len(text.strip()) < 200:
        return (r.doc_id, "scanned paper filing (no text)", 0, 0), []
    recs = parse_ptr(text)
    for x in recs:
        x.update(doc_id=r.doc_id, member=r.member, district=r.district, filing_date=r.filing_date)
    return (r.doc_id, "ok" if recs else "no ticker rows", text.count("[ST]"), sum(x["asset_type"] == "ST" for x in recs)), recs


def store(old, docs, rows, status):
    new = pd.DataFrame(rows, columns=COLUMNS)
    out = pd.concat([old, new], ignore_index=True) if len(new) else old
    if len(out):
        for c in ("trans_date", "notified", "filing_date"):
            out[c] = pd.to_datetime(out[c], errors="coerce")
        out = out.dropna(subset=["trans_date", "filing_date"])
        lag = (out["filing_date"] - out["trans_date"]).dt.days
        out = out[(lag >= 0) & (lag <= 730)].reset_index(drop=True)
        out["partial"] = out["partial"].astype(bool)
        out.to_parquet(TRADES, index=False)
    docs = pd.concat([docs, pd.DataFrame(status, columns=["doc_id", "status", "stock_tags", "parsed"])], ignore_index=True)
    docs[["stock_tags", "parsed"]] = docs[["stock_tags", "parsed"]].astype(int)
    docs.to_parquet(DOCS, index=False)
    return out, docs


def update(years=(2023, 2024, 2025, 2026), workers=3):
    from concurrent.futures import ThreadPoolExecutor
    old = pd.read_parquet(TRADES) if TRADES.exists() else pd.DataFrame(columns=COLUMNS)
    docs = pd.read_parquet(DOCS) if DOCS.exists() else pd.DataFrame(columns=["doc_id", "status", "stock_tags", "parsed"])
    idx = pd.concat([index(y) for y in years], ignore_index=True)
    todo = list(idx[~idx["doc_id"].isin(set(docs["doc_id"]))].itertuples())
    for a in range(0, len(todo), 150):
        rows, status = [], []
        with ThreadPoolExecutor(workers) as ex:
            for st, recs in ex.map(read_report, todo[a:a + 150]):
                if st:
                    status.append(st)
                    rows += recs
        old, docs = store(old, docs, rows, status)
        if len(todo) > 150:
            print(f"  congress {min(a + 150, len(todo))}/{len(todo)}", file=sys.stderr, flush=True)
    return old, docs


def load():
    return pd.read_parquet(TRADES) if TRADES.exists() else pd.DataFrame(columns=COLUMNS)


if __name__ == "__main__":
    t, d = update()
    print(len(t), "rows;", d["status"].value_counts().to_dict(), "stock tags", int(d["stock_tags"].sum()), "parsed", int(d["parsed"].sum()))
