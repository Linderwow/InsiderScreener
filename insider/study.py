import numpy as np
import pandas as pd

HORIZONS = (5, 21, 63, 126, 252)
SLIP = 0.0005
PRIMARY = ("2016-01-01", "2021-12-31")
HOLDOUT = ("2022-01-01", "2026-09-30")


def nw_t(x, lags):
    x = np.asarray(x, dtype=float)
    x = x[~np.isnan(x)]
    n = len(x)
    if n < 6:
        return np.nan
    e = x - x.mean()
    v = e @ e / n
    for k in range(1, min(lags, n - 1) + 1):
        w = 1 - k / (lags + 1)
        v += 2 * w * (e[k:] @ e[:-k]) / n
    if v <= 0:
        return np.nan
    return x.mean() / np.sqrt(v / n)


def attach(ev, panel, delay=1):
    ev = ev.copy()
    ev["col"] = ev["ticker"].map(panel.col)
    ev = ev[ev["col"].notna()].copy()
    ev["col"] = ev["col"].astype(int)
    ev["ei"] = [panel.entry_index(d, delay) for d in ev["filing_date"].values]
    ev = ev[(ev["ei"] >= 1) & (ev["ei"] < len(panel.dates))].copy()
    ti = panel.dates.searchsorted(ev["trans_last"].values.astype("datetime64[D]"), side="right") - 1
    ev["ti"] = ti
    ev = ev[ev["ti"] >= 0].copy()
    ci, ei = ev["col"].to_numpy(), ev["ei"].to_numpy()
    mkt_at_trade = panel.cr[ev["ti"].to_numpy(), ci]
    ev["mkt_trade_px"] = mkt_at_trade
    ev["px_ratio"] = ev["vw_price"] / mkt_at_trade
    ev["entry_open"] = panel.o[ei, ci]
    ev["prev_px"] = panel.crf[ei - 1, ci]
    ev["dv20"] = panel.dv20[ei, ci]
    ev["cell"] = panel.cell[ei, ci]
    ev["spread"] = panel.spread[ei, ci]
    tick = np.where(ev["prev_px"] < 1, 0.0001, 0.01)
    ev["cost"] = np.maximum(np.nan_to_num(ev["spread"], nan=0.0), tick / ev["prev_px"]) + SLIP
    ev["value_mkt"] = ev["shares"] * mkt_at_trade
    for k in (21, 63, 252):
        j = np.maximum(ei - 1 - k, 0)
        ev[f"pre{k}"] = panel.cf[ei - 1, ci] / panel.cf[j, ci] - 1
    lo252 = np.array([np.nanmin(panel.cf[max(e - 253, 0):e, c]) if e > 1 else np.nan for e, c in zip(ei, ci)])
    ev["off_low"] = panel.cf[ei - 1, ci] / lo252 - 1
    for h in HORIZONS:
        r = panel.ret(h)[ei, ci]
        ctrl = panel.ctrl(h)
        cm = np.where(ev["cell"].to_numpy() >= 0, ctrl[ei, np.clip(ev["cell"].to_numpy(), 0, None)], np.nan)
        ev[f"r{h}"] = r
        ev[f"car{h}"] = r - cm
        ev[f"iwm{h}"] = r - panel.bench("IWM", h)[ei]
        ev[f"alive{h}"] = ~np.isnan(panel.c[np.minimum(ei + h - 1, len(panel.dates) - 1), ci]) & (ei + h - 1 < len(panel.dates))
    ev["entry_date"] = panel.dates[ev["ei"].to_numpy()]
    return ev


def valid(ev):
    ok = ev["entry_open"].notna() & (ev["entry_open"] > 0) & ev["px_ratio"].between(0.67, 1.5) & ev["cell"].ge(0)
    return ev[ok].copy()


def window(ev, w):
    return ev[(ev["filing_date"] >= w[0]) & (ev["filing_date"] <= w[1])]


def stats(ev, h, col="car", net=True, cost="cost"):
    x = ev[f"{col}{h}"] - (ev[cost] if net else 0)
    d = pd.DataFrame({"x": x, "m": ev["entry_date"].dt.to_period("M"), "y": ev["entry_date"].dt.year}).dropna()
    if len(d) < 30:
        return dict(n=len(d))
    coh = d.groupby("m")["x"].mean()
    lags = max(1, h // 21)
    yr = d.groupby("y")["x"].mean()
    top = d["x"].nlargest(5).index
    coh5 = d.drop(top).groupby("m")["x"].mean()
    return dict(n=len(d), months=len(coh), mean=d["x"].mean(), median=d["x"].median(), hit=(d["x"] > 0).mean(),
                t=nw_t(coh.values, lags), t_drop5=nw_t(coh5.values, lags), neg_years=int((yr < 0).sum()),
                years=len(yr), worst_year=yr.min(), cost=ev.loc[d.index, cost].mean())


def control_events(ev, panel, seed=7):
    rng = np.random.default_rng(seed)
    busy = {}
    for c, e in zip(ev["col"], ev["ei"]):
        busy.setdefault(c, []).append(e)
    busy = {c: np.array(sorted(v)) for c, v in busy.items()}
    rows = []
    for _, r in ev.iterrows():
        for _ in range(20):
            e = int(r["ei"] + rng.choice([-1, 1]) * rng.integers(130, 380))
            if e < 260 or e >= len(panel.dates) - 1:
                continue
            b = busy[r["col"]]
            if np.min(np.abs(b - e)) > 130:
                rows.append((r["ticker"], r["col"], e))
                break
    return pd.DataFrame(rows, columns=["ticker", "col", "ei"])
