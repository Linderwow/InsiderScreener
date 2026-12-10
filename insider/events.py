import numpy as np
import pandas as pd

from insider.paths import DERIVED

EVENTS = DERIVED / "buy_events.parquet"

EQUITY_OK = r"COMMON|ORDINARY|CLASS A|CLASS B|CLASS C|SHARES|STOCK|ADS|ADR"
EQUITY_BAD = r"PREFERRED|WARRANT|NOTE|DEBENTURE|UNIT|RIGHT|OPTION|BOND|PFD|DEPOSITARY SHARES REPRESENTING"


def equity_only(t):
    s = t["security"].str.upper()
    return t[s.str.contains(EQUITY_OK) & ~s.str.contains(EQUITY_BAD)]


def insider_style(t):
    ym = t[["owner_cik", "trans_date"]].copy()
    ym["y"] = ym["trans_date"].dt.year
    ym["m"] = ym["trans_date"].dt.month
    years = ym.groupby("owner_cik")["y"].apply(lambda s: set(s.unique())).to_dict()
    months = ym.groupby("owner_cik").apply(lambda g: set(zip(g["y"], g["m"])), include_groups=False).to_dict()

    def classify(cik, y, m):
        yrs = years.get(cik, set())
        if not all((y - k) in yrs for k in (1, 2, 3)):
            return "unclassified"
        mos = months.get(cik, set())
        return "routine" if all((y - k, m) in mos for k in (1, 2, 3)) else "opportunistic"

    return classify


def build(trades):
    t = equity_only(trades).copy()
    buys = t[t["code"] == "P"].copy()
    sells = t[t["code"] == "S"].copy()
    classify = insider_style(t)
    buys["style"] = [classify(c, d.year, d.month) for c, d in zip(buys["owner_cik"], buys["trans_date"])]
    held_before = buys["owned_after"] - buys["shares"]
    buys["pct_up"] = np.where(held_before > 0, buys["shares"] / held_before, np.inf)
    buys["pct_up"] = buys["pct_up"].where(buys["owned_after"].notna())

    prior_buy = buys[["ticker", "owner_cik", "filing_date"]].sort_values("filing_date")
    prior_buy["prev"] = prior_buy.groupby(["ticker", "owner_cik"])["filing_date"].shift(1)
    first = prior_buy.drop_duplicates(["ticker", "owner_cik", "filing_date"]).set_index(["ticker", "owner_cik", "filing_date"])["prev"]
    buys = buys.join(first.rename("prev_buy"), on=["ticker", "owner_cik", "filing_date"])
    buys["first_buy_2y"] = buys["prev_buy"].isna() | ((buys["filing_date"] - buys["prev_buy"]).dt.days > 730)

    per_ins = buys.groupby(["ticker", "filing_date", "owner_cik"]).agg(
        value=("value", "sum"), shares=("shares", "sum"), pct_up=("pct_up", "max"),
        is_ceo=("is_ceo", "max"), is_cfo=("is_cfo", "max"), is_officer=("is_officer", "max"),
        is_director=("is_director", "max"), is_10pct=("is_10pct", "max"),
        opportunistic=("style", lambda s: (s == "opportunistic").any()),
        routine=("style", lambda s: (s == "routine").all()),
        first_buy=("first_buy_2y", "max"), plan=("plan_10b5_1", "max"),
        trans_first=("trans_date", "min"), trans_last=("trans_date", "max"),
        issuer_cik=("issuer_cik", "first"), issuer_name=("issuer_name", "first"),
    ).reset_index()
    per_ins["vw_price"] = per_ins["value"] / per_ins["shares"]
    per_ins["insider_only"] = ~(per_ins["is_officer"] | per_ins["is_director"]) & per_ins["is_10pct"]

    ev = per_ins.groupby(["ticker", "filing_date"]).agg(
        n_insiders=("owner_cik", "nunique"), value=("value", "sum"), shares=("shares", "sum"),
        max_pct_up=("pct_up", "max"), any_ceo=("is_ceo", "max"), any_cfo=("is_cfo", "max"),
        any_officer=("is_officer", "max"), any_director=("is_director", "max"),
        only_10pct=("insider_only", "min"), any_opportunistic=("opportunistic", "max"),
        all_routine=("routine", "min"), any_first=("first_buy", "max"), any_plan=("plan", "max"),
        trans_first=("trans_first", "min"), trans_last=("trans_last", "max"),
        issuer_cik=("issuer_cik", "first"), issuer_name=("issuer_name", "first"),
    ).reset_index()
    ev["vw_price"] = ev["value"] / ev["shares"]
    ev["any_plan"] = ev["any_plan"].astype("boolean").fillna(False).astype(bool)

    ev = ev.sort_values(["ticker", "filing_date"]).reset_index(drop=True)
    ev["cluster_30"] = cluster_count(per_ins, ev, 30)
    ev["sells_90"] = window_value(sells, ev, 90)
    ev["buys_prev_365"] = window_count(per_ins, ev, 365)
    return ev


def cluster_count(per_ins, ev, days):
    out = np.zeros(len(ev), dtype=int)
    g = {k: v for k, v in per_ins.groupby("ticker")[["filing_date", "owner_cik"]]}
    for i, (tk, d) in enumerate(zip(ev["ticker"], ev["filing_date"])):
        x = g[tk]
        m = (x["filing_date"] <= d) & (x["filing_date"] > d - pd.Timedelta(days=days))
        out[i] = x.loc[m, "owner_cik"].nunique()
    return out


def window_value(sells, ev, days):
    out = np.zeros(len(ev))
    s = sells.groupby(["ticker", "filing_date"])["value"].sum().reset_index()
    g = {k: v for k, v in s.groupby("ticker")}
    for i, (tk, d) in enumerate(zip(ev["ticker"], ev["filing_date"])):
        x = g.get(tk)
        if x is None:
            continue
        m = (x["filing_date"] < d) & (x["filing_date"] >= d - pd.Timedelta(days=days))
        out[i] = x.loc[m, "value"].sum()
    return out


def window_count(per_ins, ev, days):
    out = np.zeros(len(ev), dtype=int)
    g = {k: v["filing_date"].values for k, v in per_ins.groupby("ticker")}
    for i, (tk, d) in enumerate(zip(ev["ticker"], ev["filing_date"].values)):
        x = g[tk]
        out[i] = int(((x < d) & (x >= d - np.timedelta64(days, "D"))).sum())
    return out


def run():
    from insider.sec import load
    ev = build(load())
    ev.to_parquet(EVENTS, index=False)
    return ev


def load():
    return pd.read_parquet(EVENTS)


if __name__ == "__main__":
    e = run()
    print(len(e), e["filing_date"].min(), e["filing_date"].max())
    print(e.describe(include="all").T.to_string())
