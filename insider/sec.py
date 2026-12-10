import re
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from insider.paths import DERIVED, SEC_RAW

TRADES = DERIVED / "insider_trades.parquet"

SUB_COLS = ["ACCESSION_NUMBER", "FILING_DATE", "DOCUMENT_TYPE", "ISSUERCIK", "ISSUERNAME", "ISSUERTRADINGSYMBOL", "AFF10B5ONE"]
OWN_COLS = ["ACCESSION_NUMBER", "RPTOWNERCIK", "RPTOWNERNAME", "RPTOWNER_RELATIONSHIP", "RPTOWNER_TITLE"]
TRN_COLS = ["ACCESSION_NUMBER", "SECURITY_TITLE", "TRANS_DATE", "TRANS_CODE", "TRANS_SHARES", "TRANS_PRICEPERSHARE",
            "TRANS_ACQUIRED_DISP_CD", "SHRS_OWND_FOLWNG_TRANS", "DIRECT_INDIRECT_OWNERSHIP"]

CEO_RE = re.compile(r"\bCEO\b|CHIEF EXECUTIVE|PRESIDENT|\bCHAIR", re.I)
CFO_RE = re.compile(r"\bCFO\b|CHIEF FINANCIAL", re.I)


def parse_date(s):
    return pd.to_datetime(s, format="%d-%b-%Y", errors="coerce")


def owner_flags(own):
    rel = own["RPTOWNER_RELATIONSHIP"].fillna("")
    title = own["RPTOWNER_TITLE"].fillna("")
    out = pd.DataFrame({
        "ACCESSION_NUMBER": own["ACCESSION_NUMBER"],
        "owner_cik": own["RPTOWNERCIK"],
        "owner_name": own["RPTOWNERNAME"],
        "is_director": rel.str.contains("Director"),
        "is_officer": rel.str.contains("Officer"),
        "is_10pct": rel.str.contains("TenPercentOwner"),
        "is_ceo": title.str.contains(CEO_RE),
        "is_cfo": title.str.contains(CFO_RE),
        "title": title,
    })
    agg = out.groupby("ACCESSION_NUMBER").agg(
        owner_cik=("owner_cik", "first"), owner_name=("owner_name", "first"),
        is_director=("is_director", "max"), is_officer=("is_officer", "max"), is_10pct=("is_10pct", "max"),
        is_ceo=("is_ceo", "max"), is_cfo=("is_cfo", "max"), title=("title", "first"), n_owners=("owner_cik", "size"))
    return agg.reset_index()


def parse_quarter(path):
    z = zipfile.ZipFile(path)
    sub = pd.read_csv(z.open("SUBMISSION.tsv"), sep="\t", dtype=str, usecols=lambda c: c in SUB_COLS, quoting=3)
    own = pd.read_csv(z.open("REPORTINGOWNER.tsv"), sep="\t", dtype=str, usecols=lambda c: c in OWN_COLS, quoting=3)
    trn = pd.read_csv(z.open("NONDERIV_TRANS.tsv"), sep="\t", dtype=str, usecols=lambda c: c in TRN_COLS, quoting=3)
    sub = sub[sub["DOCUMENT_TYPE"] == "4"]
    trn = trn[trn["TRANS_CODE"].isin(["P", "S"])]
    df = trn.merge(sub, on="ACCESSION_NUMBER", how="inner").merge(owner_flags(own), on="ACCESSION_NUMBER", how="left")
    if "AFF10B5ONE" not in df:
        df["AFF10B5ONE"] = np.nan
    out = pd.DataFrame({
        "accession": df["ACCESSION_NUMBER"],
        "filing_date": parse_date(df["FILING_DATE"]),
        "trans_date": parse_date(df["TRANS_DATE"]),
        "issuer_cik": df["ISSUERCIK"].str.lstrip("0"),
        "issuer_name": df["ISSUERNAME"],
        "ticker": df["ISSUERTRADINGSYMBOL"].fillna("").str.upper().str.strip(),
        "security": df["SECURITY_TITLE"].fillna(""),
        "code": df["TRANS_CODE"],
        "shares": pd.to_numeric(df["TRANS_SHARES"], errors="coerce"),
        "price": pd.to_numeric(df["TRANS_PRICEPERSHARE"], errors="coerce"),
        "acq_disp": df["TRANS_ACQUIRED_DISP_CD"],
        "owned_after": pd.to_numeric(df["SHRS_OWND_FOLWNG_TRANS"], errors="coerce"),
        "direct": df["DIRECT_INDIRECT_OWNERSHIP"].fillna("").str.strip(),
        "plan_10b5_1": df["AFF10B5ONE"].map({"1": True, "true": True, "0": False, "false": False}),
        "owner_cik": df["owner_cik"].fillna("").str.lstrip("0"),
        "owner_name": df["owner_name"],
        "is_director": df["is_director"].fillna(False).astype(bool),
        "is_officer": df["is_officer"].fillna(False).astype(bool),
        "is_10pct": df["is_10pct"].fillna(False).astype(bool),
        "is_ceo": df["is_ceo"].fillna(False).astype(bool),
        "is_cfo": df["is_cfo"].fillna(False).astype(bool),
        "title": df["title"].fillna(""),
        "n_owners": df["n_owners"].fillna(1).astype(int),
        "quarter": Path(path).name[:6],
    })
    return out


US_VENUE = r"^(?:NYSE ?AMERICAN|NYSE ?ARCA|NYSE ?MKT|NYSE|NASDAQ(?:GS|GM|CM)?|AMEX|OTC(?:QB|QX|BB)?|CBOE)\s*:\s*"


def normalize_ticker(s):
    s = s.fillna("").astype(str).str.upper().str.strip().str.replace(r"^\$", "", regex=True)
    s = s.str.replace(US_VENUE, "", regex=True)
    s = s.str.split(r"[,;/]|\s+OR\s+|\s+AND\s+", regex=True).str[0].str.strip()
    s = s.str.replace(r"\.(PK|OB|OTC|US)$", "", regex=True)
    return s.str.replace(r"\s+", "", regex=True)


def clean(df):
    df = df.dropna(subset=["filing_date", "trans_date", "shares"])
    df = df.assign(ticker=normalize_ticker(df["ticker"]))
    df = df[(df["shares"] > 0) & (df["price"] > 0)]
    df = df[(df["code"] == "P") & (df["acq_disp"] == "A") | (df["code"] == "S") & (df["acq_disp"] == "D")]
    lag = (df["filing_date"] - df["trans_date"]).dt.days
    df = df[(lag >= 0) & (lag <= 365)]
    df = df[df["ticker"].str.fullmatch(r"[A-Z]{1,5}(\.[A-Z])?")]
    df = df[~df["ticker"].isin(["NONE", "NA", "N/A"])]
    df["value"] = df["shares"] * df["price"]
    return df.drop_duplicates(subset=["accession", "trans_date", "code", "shares", "price", "owned_after"]).reset_index(drop=True)


def build():
    zips = sorted(SEC_RAW.glob("*_form345.zip"))
    assert len(zips) >= 80, len(zips)
    parts = []
    for z in zips:
        q = parse_quarter(z)
        parts.append(q)
        print(z.name, len(q), (q["code"] == "P").sum(), file=sys.stderr)
    df = clean(pd.concat(parts, ignore_index=True))
    df.to_parquet(TRADES, index=False)
    return df


def load():
    return pd.read_parquet(TRADES)


if __name__ == "__main__":
    d = build()
    print(len(d), d["code"].value_counts().to_dict(), d["filing_date"].min(), d["filing_date"].max())
