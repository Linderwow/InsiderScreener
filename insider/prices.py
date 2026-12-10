import sys

import pandas as pd

from insider import alpaca
from insider.paths import PRICES

START = "2016-01-01"
COLS = ["symbol", "date", "open", "high", "low", "close", "volume", "vwap"]
BENCH = ["SPY", "IWM", "IWC", "QQQ", "MDY", "IJR"]


def universe():
    from insider.sec import load
    d = load()
    d = d[d["filing_date"] >= "2015-06-01"]
    return sorted(set(d["ticker"]) | set(BENCH))


def chunk_path(adj, i):
    return PRICES / f"_chunks_{adj}" / f"{i:04d}.parquet"


def fetch(adj, end, size=100):
    syms = universe()
    (PRICES / f"_chunks_{adj}").mkdir(exist_ok=True)
    groups = [syms[i:i + size] for i in range(0, len(syms), size)]
    for i, g in enumerate(groups):
        p = chunk_path(adj, i)
        if p.exists():
            continue
        rows = alpaca.daily_bars(g, START, end, adj)
        df = pd.DataFrame(rows, columns=COLS)
        df.to_parquet(p, index=False)
        print(adj, i + 1, "/", len(groups), len(df), file=sys.stderr)
    parts = [pd.read_parquet(chunk_path(adj, i)) for i in range(len(groups))]
    df = pd.concat(parts, ignore_index=True)
    df["date"] = pd.to_datetime(df["date"])
    df = df.drop_duplicates(["symbol", "date"]).sort_values(["symbol", "date"]).reset_index(drop=True)
    df.to_parquet(PRICES / f"daily_{adj}.parquet", index=False)
    return df


def load(adj="all"):
    return pd.read_parquet(PRICES / f"daily_{adj}.parquet")


if __name__ == "__main__":
    end = sys.argv[1] if len(sys.argv) > 1 else pd.Timestamp.today().strftime("%Y-%m-%d")
    for adj in ("all", "raw"):
        d = fetch(adj, end)
        print(adj, len(d), d["symbol"].nunique(), d["date"].min(), d["date"].max())
