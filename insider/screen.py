import argparse
import json

import numpy as np
import pandas as pd

from insider import alpaca, best, company, edgar, events, movers, multibagger, sec, shorts, splits, toplist
from insider.paths import RESULTS

RULE = RESULTS / "rule.json"
OUT = RESULTS / "screen_latest.csv"


def recent_bars(tickers, end, adjustment="split"):
    start = (pd.Timestamp(end) - pd.Timedelta(days=400)).strftime("%Y-%m-%d")
    rows = []
    tickers = sorted(set(tickers))
    for i in range(0, len(tickers), 100):
        rows += alpaca.daily_bars(tickers[i:i + 100], start, end, adjustment)
    df = pd.DataFrame(rows, columns=["symbol", "date", "open", "high", "low", "close", "volume", "vwap"])
    df["date"] = pd.to_datetime(df["date"])
    return df


def price_features(bars, asof):
    out = {}
    for s, g in bars[bars["date"] <= asof].groupby("symbol"):
        g = g.sort_values("date")
        c = g["close"].to_numpy()
        if len(c) < 25:
            continue
        px = c[-1]
        out[s] = dict(last_px=px, last_date=g["date"].iloc[-1].date(),
                      pre21=px / c[-22] - 1, pre63=px / c[max(-64, -len(c))] - 1, jump63=float((c[-64:][1:] / c[-64:][:-1]).max()),
                      off_low=px / c[-252:].min() - 1, dv20=float((g["close"] * g["volume"]).tail(20).mean()),
                      trend=("up" if px > c[-200:].mean() else "down") if len(c) >= 150 else "", **movers.shape(c))
    return pd.DataFrame.from_dict(out, orient="index")


def price_check(ev, raw):
    ok = []
    by = {s: g.sort_values("date") for s, g in raw.groupby("symbol")}
    for tk, d, vp in zip(ev["ticker"], ev["trans_last"], ev["vw_price"]):
        g = by.get(tk)
        if g is None:
            ok.append(False)
            continue
        g = g[g["date"] <= d]
        ok.append(bool(len(g)) and 0.67 <= vp / g["close"].iloc[-1] <= 1.5)
    return ok


def apply_rule(ev, rule):
    m = pd.Series(True, index=ev.index)
    for k, v in rule.get("min", {}).items():
        m &= ev[k] >= v
    for k, v in rule.get("max", {}).items():
        m &= ev[k] <= v
    for k in rule.get("true", []):
        m &= ev[k].astype(bool)
    return m


def run(days, since):
    live = edgar.update(since)
    hist = sec.load()
    feed = [pd.read_parquet(edgar.FEED)] if edgar.FEED.exists() else []
    trades = pd.concat([hist, live] + feed, ignore_index=True).drop_duplicates(
        subset=["accession", "trans_date", "code", "shares", "price", "owned_after"])
    trades = trades[trades["filing_date"] >= trades["filing_date"].max() - pd.Timedelta(days=365 * 5)]
    ev = events.build(trades)
    last = ev["filing_date"].max()
    recent = ev[ev["filing_date"] > last - pd.Timedelta(days=days)].copy()
    end = (pd.Timestamp.today() - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    split = recent_bars(recent["ticker"], end, "split")
    pf = price_features(split, pd.Timestamp.today())
    recent = recent.join(pf, on="ticker").join(toplist.price_low(recent["ticker"], end), on="ticker")
    recent["atl_gap"] = recent["last_px"] / recent["atl"] - 1
    recent = recent.join(splits.live(recent["ticker"], end), on="ticker")
    recent = recent.join(shorts.live(recent))
    recent = recent.join(company.live(recent))
    recent["split_n"] = pd.to_numeric(recent["split_n"], errors="coerce").fillna(0).astype(int)
    recent[["split_last", "split_text"]] = recent[["split_last", "split_text"]].fillna("")
    recent["price_check"] = price_check(recent, recent_bars(recent["ticker"], end, "raw"))
    recent["value_mkt"] = recent["shares"] * recent["vw_price"]
    recent["px_vs_insider"] = np.where(recent["price_check"], recent["last_px"] / recent["vw_price"] - 1, np.nan)
    rule = json.loads(RULE.read_text()) if RULE.exists() else {"name": "none validated"}
    recent["passes_rule"] = apply_rule(recent, rule) if "min" in rule or "true" in rule or "max" in rule else False
    cols = ["filing_date", "ticker", "issuer_name", "n_insiders", "cluster_30", "value_mkt", "vw_price", "last_px", "px_vs_insider",
            "any_ceo", "any_cfo", "any_officer", "any_director", "only_10pct", "any_opportunistic", "all_routine", "any_first",
            "max_pct_up", "sells_90", "pre63", "off_low", "dv20", "price_check", "passes_rule", "score", "s_first", "s_conv", "s_role",
            "s_cluster", "s_size", "atl", "atl_month", "atl_gap", "hist_months", "trend", "shortlist", "last_date", "house_30", "big_30", "activist_30", "groups", "age", "best_rank", "early_rank", "best_low_rank", "early_low_rank", "fresh_rank", "fresh_low_rank", "calm_rank", "calm_low_rank", "x5_rank", "split_n", "split_last", "split_text", "off_high", "vol63"] + shorts.COLS + company.COLS
    recent["passes_rule"] = recent["passes_rule"] & recent["price_check"]
    recent = toplist.shortlist(toplist.score(recent))
    recent["trend"] = recent["trend"].fillna("")
    recent = multibagger.mark(best.mark(recent, last), last)
    recent = recent.sort_values(["price_check", "passes_rule", "cluster_30", "value_mkt"], ascending=False)[cols]
    recent.to_csv(OUT, index=False)
    toplist.record(recent)
    day = pd.to_datetime(recent["last_date"]).max()
    best.record_all(recent, day)
    multibagger.record(recent, day)
    best.run_verify(recent, day)
    return recent, rule


def main():
    ap = argparse.ArgumentParser(description="Insider open-market purchase screener (SEC Form 4, code P)")
    ap.add_argument("--days", type=int, default=30, help="list buys filed in the last N calendar days")
    ap.add_argument("--since", default="2026-10-01", help="first EDGAR day to backfill after the last bulk quarter")
    ap.add_argument("--ticker", help="show only this ticker")
    a = ap.parse_args()
    r, rule = run(a.days, a.since)
    if a.ticker:
        r = r[r["ticker"] == a.ticker.upper()]
    bad = int((~r["price_check"]).sum())
    r = r[r["price_check"]] if not a.ticker else r
    pd.set_option("display.width", 250)
    print(f"rule: {rule.get('name')}")
    print(r.head(60).to_string(index=False, float_format=lambda x: f"{x:,.3f}"))
    print(f"\n{len(r)} buy events -> {OUT}")


if __name__ == "__main__":
    main()
