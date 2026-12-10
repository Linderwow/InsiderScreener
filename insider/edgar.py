import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

import pandas as pd

from insider.paths import DERIVED, SEC_UA
from insider.sec import CEO_RE, CFO_RE, clean

CACHE = DERIVED / "edgar_form4"
LIVE = DERIVED / "insider_trades_live.parquet"
FEED = DERIVED / "edgar_feed.parquet"
TICKERS = DERIVED / "company_tickers.json"
ACC_RE = re.compile(r"<ACCEPTANCE-DATETIME>(\d{14})")
FEED_URL = "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type={form}&company=&dateb=&owner=include&start={start}&count=100&output=atom"
ENTRY_RE = re.compile(r"<title>(.*?) - (.*?) \((\d{10})\) \(([^)]*)\)</title>.*?<updated>([^<]+)</updated>.*?accession-number=([\d-]+)</id>", re.S)
PACE = 0.11
_lock = Lock()
_last = [0.0]


def fetch(url, tries=5, raw=False):
    for n in range(tries):
        with _lock:
            w = PACE - (time.time() - _last[0])
            if w > 0:
                time.sleep(w)
            _last[0] = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": SEC_UA, "Accept-Encoding": "identity"})
            with urllib.request.urlopen(req, timeout=60) as r:
                body = r.read()
                return body if raw else body.decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            print(f"  HTTP {e.code} {url}", file=sys.stderr, flush=True)
            time.sleep(min(60, 3 * 2 ** n))
        except Exception as e:
            print(f"  {type(e).__name__} {url}", file=sys.stderr, flush=True)
            time.sleep(min(60, 3 * 2 ** n))
    raise TimeoutError(url)


def daily_index(day):
    d = pd.Timestamp(day)
    q = (d.month - 1) // 3 + 1
    url = f"https://www.sec.gov/Archives/edgar/daily-index/{d.year}/QTR{q}/form.{d:%Y%m%d}.idx"
    try:
        txt = fetch(url, tries=2)
    except TimeoutError:
        print(f"  no daily index for {d:%Y-%m-%d} (holiday?)", file=sys.stderr, flush=True)
        return []
    if txt is None:
        return []
    out = []
    for line in txt.splitlines():
        if not line.startswith("4 ") or line.startswith("4/A"):
            continue
        m = re.search(r"(edgar/data/\d+/[\d-]+\.txt)\s*$", line)
        if m:
            out.append(m.group(1))
    return sorted(set(out))


def _v(node, path):
    x = node.find(path)
    if x is None:
        return None
    v = x.find("value")
    t = (v.text if v is not None else x.text)
    return t.strip() if t else None


def accepted_time(txt):
    m = ACC_RE.search(txt[:4000])
    return pd.Timestamp(m.group(1)) if m else pd.NaT


def parse_feed(txt):
    rows = []
    for block in txt.split("<entry>")[1:]:
        m = ENTRY_RE.search(block)
        if m:
            rows.append(dict(form=m.group(1).strip(), name=m.group(2).strip(), cik=m.group(3).lstrip("0"), role=m.group(4).strip(),
                             updated=pd.Timestamp(m.group(5)).tz_convert("America/New_York").tz_localize(None), accession=m.group(6)))
    return rows


def current(form="4", pages=1, seen=()):
    rows = []
    for p in range(pages):
        try:
            got = parse_feed(fetch(FEED_URL.format(form=form.replace(" ", "%20"), start=p * 100), tries=2) or "")
        except TimeoutError:
            break
        rows += got
        if len(got) < 100 or any(r["accession"] in seen for r in got):
            break
    return pd.DataFrame(rows, columns=["form", "name", "cik", "role", "updated", "accession"])


def filing_text(cik, accession):
    return fetch(f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession}.txt", tries=3)


def acceptance_times(cik):
    import json
    try:
        txt = fetch(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json", tries=2)
    except (TimeoutError, ValueError):
        return {}
    if not txt:
        return {}
    r = json.loads(txt)["filings"]["recent"]
    t = pd.to_datetime(pd.Series(r["acceptanceDateTime"]), utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None)
    return dict(zip(r["accessionNumber"], t))


def ticker_map(max_age_hours=24):
    import json
    if not TICKERS.exists() or time.time() - TICKERS.stat().st_mtime > max_age_hours * 3600:
        try:
            txt = fetch("https://www.sec.gov/files/company_tickers.json", tries=2)
            if txt:
                TICKERS.write_text(txt, encoding="utf-8")
        except TimeoutError:
            pass
    if not TICKERS.exists():
        return {}
    out = {}
    for v in json.loads(TICKERS.read_text(encoding="utf-8")).values():
        out.setdefault(str(v["cik_str"]), v["ticker"].upper().replace("-", "."))
    return out


def parse_form4(txt, accession, filing_date):
    m = re.search(r"<ownershipDocument>.*?</ownershipDocument>", txt, re.S)
    if not m:
        return []
    try:
        root = ET.fromstring(m.group(0))
    except ET.ParseError:
        return []
    if (root.findtext("documentType") or "").strip() != "4":
        return []
    issuer = root.find("issuer")
    ticker = (issuer.findtext("issuerTradingSymbol") or "").strip().upper() if issuer is not None else ""
    owners = root.findall("reportingOwner")
    if not owners:
        return []
    rel = [o.find("reportingOwnerRelationship") for o in owners]

    def flag(tag):
        return any((r is not None and (r.findtext(tag) or "").strip().lower() in ("1", "true")) for r in rel)

    title = next(((r.findtext("officerTitle") or "").strip() for r in rel if r is not None and r.findtext("officerTitle")), "")
    aff = (root.findtext("aff10b5One") or "").strip().lower()
    base = dict(
        accession=accession, filing_date=pd.Timestamp(filing_date), accepted=accepted_time(txt),
        issuer_cik=(issuer.findtext("issuerCik") or "").strip().lstrip("0") if issuer is not None else "",
        issuer_name=(issuer.findtext("issuerName") or "").strip() if issuer is not None else "",
        ticker=ticker,
        plan_10b5_1=True if aff in ("1", "true") else (False if aff in ("0", "false") else None),
        owner_cik=(owners[0].findtext("reportingOwnerId/rptOwnerCik") or "").strip().lstrip("0"),
        owner_name=(owners[0].findtext("reportingOwnerId/rptOwnerName") or "").strip(),
        is_director=flag("isDirector"), is_officer=flag("isOfficer"), is_10pct=flag("isTenPercentOwner"),
        is_ceo=bool(CEO_RE.search(title)), is_cfo=bool(CFO_RE.search(title)), title=title, n_owners=len(owners),
        quarter=f"{pd.Timestamp(filing_date).year}q{(pd.Timestamp(filing_date).month - 1) // 3 + 1}",
    )
    rows = []
    for t in root.findall("nonDerivativeTable/nonDerivativeTransaction"):
        code = (t.findtext("transactionCoding/transactionCode") or "").strip()
        if code not in ("P", "S"):
            continue
        r = dict(base)
        r.update(
            security=_v(t, "securityTitle") or "",
            trans_date=pd.to_datetime(_v(t, "transactionDate"), errors="coerce"),
            code=code,
            shares=pd.to_numeric(_v(t, "transactionAmounts/transactionShares"), errors="coerce"),
            price=pd.to_numeric(_v(t, "transactionAmounts/transactionPricePerShare"), errors="coerce"),
            acq_disp=_v(t, "transactionAmounts/transactionAcquiredDisposedCode"),
            owned_after=pd.to_numeric(_v(t, "postTransactionAmounts/sharesOwnedFollowingTransaction"), errors="coerce"),
            direct=_v(t, "ownershipNature/directOrIndirectOwnership") or "",
        )
        rows.append(r)
    return rows


def day_trades(day):
    CACHE.mkdir(parents=True, exist_ok=True)
    p = CACHE / f"{pd.Timestamp(day):%Y%m%d}.parquet"
    if p.exists():
        return pd.read_parquet(p)
    paths = daily_index(day)

    def one(path):
        acc = path.rsplit("/", 1)[1][:-4]
        txt = fetch("https://www.sec.gov/Archives/" + path)
        return parse_form4(txt, acc, day) if txt else []

    def safe(path):
        try:
            return path, one(path)
        except TimeoutError:
            return path, None

    rows, missing = [], []
    with ThreadPoolExecutor(4) as ex:
        for i, (path, rs) in enumerate(ex.map(safe, paths)):
            if rs is None:
                missing.append(path)
            else:
                rows += rs
            if i % 500 == 499:
                print(f"  {pd.Timestamp(day):%Y-%m-%d} {i + 1}/{len(paths)}", file=sys.stderr, flush=True)
    for path in list(missing):
        try:
            rows += one(path)
            missing.remove(path)
        except TimeoutError:
            pass
    df = pd.DataFrame(rows)
    today = pd.Timestamp.today().normalize()
    if (len(paths) and not missing and pd.Timestamp(day) < today) or (not paths and pd.Timestamp(day) < today - pd.Timedelta(days=4)):
        df.to_parquet(p, index=False)
    print(f"{pd.Timestamp(day):%Y-%m-%d}: {len(paths)} Form 4 filings, {len(df)} P/S rows, {len(missing)} unreadable (day not cached)"
          if missing else f"{pd.Timestamp(day):%Y-%m-%d}: {len(paths)} Form 4 filings, {len(df)} P/S rows", file=sys.stderr, flush=True)
    return df


def update(start, end=None):
    end = pd.Timestamp(end or pd.Timestamp.today().normalize() - pd.Timedelta(days=1))
    days = pd.bdate_range(start, end)
    parts = [day_trades(d) for d in days]
    parts = [p for p in parts if len(p)]
    df = clean(pd.concat(parts, ignore_index=True)) if parts else pd.DataFrame()
    if len(df):
        df.to_parquet(LIVE, index=False)
    return df


if __name__ == "__main__":
    a = sys.argv[1] if len(sys.argv) > 1 else "2026-10-01"
    b = sys.argv[2] if len(sys.argv) > 2 else None
    d = update(a, b)
    print(len(d), d["filing_date"].min() if len(d) else None, d["filing_date"].max() if len(d) else None)
