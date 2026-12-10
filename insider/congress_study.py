import json

import numpy as np
import pandas as pd

from insider import alpaca, congress
from insider.paths import DERIVED, RESULTS
from insider.study import nw_t

PRICES = DERIVED / "congress_prices.parquet"
OUT = RESULTS / "congress_study.json"
HORIZONS = (5, 21, 63)
COST = 0.001


def events(min_amount=0):
    c = congress.load()
    c = c[(c["code"] == "P") & (c["asset_type"] == "ST") & (c["amount_low"] >= min_amount)]
    return c.groupby(["ticker", "filing_date"]).agg(members=("member", "nunique"), amount_low=("amount_low", "sum"),
                                                    trans_last=("trans_date", "max")).reset_index()


def prices(tickers, start="2022-12-01"):
    if PRICES.exists():
        return pd.read_parquet(PRICES)
    end = (pd.Timestamp.today() - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    tickers = sorted(set(tickers) | {"SPY"})
    rows = []
    for i in range(0, len(tickers), 100):
        rows += alpaca.daily_bars(tickers[i:i + 100], start, end, "all")
    df = pd.DataFrame(rows, columns=["symbol", "date", "open", "high", "low", "close", "volume", "vwap"])
    df["date"] = pd.to_datetime(df["date"])
    df.to_parquet(PRICES, index=False)
    return df


def attach(ev, px):
    o = px.pivot(index="date", columns="symbol", values="open")
    c = px.pivot(index="date", columns="symbol", values="close")
    dates = o.index
    out = []
    for r in ev.itertuples():
        rec = {f"x{h}": np.nan for h in HORIZONS}
        if r.ticker in o:
            i = int(dates.searchsorted(r.filing_date, side="right"))
            if i < len(dates) and pd.notna(o[r.ticker].iloc[i]):
                for h in HORIZONS:
                    j = i + h - 1
                    if j < len(dates) and pd.notna(c[r.ticker].iloc[j]):
                        rec[f"x{h}"] = (c[r.ticker].iloc[j] / o[r.ticker].iloc[i] - 1) - (c["SPY"].iloc[j] / o["SPY"].iloc[i] - 1) - COST
        out.append(rec)
    return pd.concat([ev.reset_index(drop=True), pd.DataFrame(out)], axis=1)


def grade(a, h):
    x = a.dropna(subset=[f"x{h}"])
    v = x[f"x{h}"]
    if len(v) < 30:
        return dict(h=h, n=int(len(v)))
    month = x["filing_date"].dt.to_period("M")
    drop = x.drop(v.nlargest(5).index)
    year = v.groupby(x["filing_date"].dt.year).mean()
    return dict(h=h, n=int(len(v)), mean=float(v.mean()), median=float(v.median()), hit=float((v > 0).mean()),
                t=float(nw_t(v.groupby(month).mean().values, 1)),
                t_drop5=float(nw_t(drop[f"x{h}"].groupby(drop["filing_date"].dt.to_period("M")).mean().values, 1)),
                negative_years=int((year < 0).sum()), years=int(len(year)), by_year={int(k): float(val) for k, val in year.items()})


def main():
    res = {}
    px = prices(events()["ticker"])
    for name, floor in (("H1 every purchase", 0), ("H2 purchases of $50,001+", 50001)):
        a = attach(events(floor), px)
        res[name] = dict(events=int(len(a)), priced=int(a["x5"].notna().sum()), rows=[grade(a, h) for h in HORIZONS])
    c, d = congress.load(), pd.read_parquet(congress.DOCS)
    res["coverage"] = dict(reports=int(len(d)), status=d["status"].value_counts().to_dict(), stock_tags=int(d["stock_tags"].sum()),
                           parsed=int(d["parsed"].sum()), rows=int(len(c)),
                           stock_purchases=int(((c["code"] == "P") & (c["asset_type"] == "ST")).sum()),
                           first=str(c["filing_date"].min().date()), last=str(c["filing_date"].max().date()),
                           median_lag_days=float((c["filing_date"] - c["trans_date"]).dt.days.median()))
    OUT.write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))
    return res


if __name__ == "__main__":
    main()
