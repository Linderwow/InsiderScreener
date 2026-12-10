import numpy as np
import pandas as pd

from insider.paths import DERIVED
from insider import prices

PANEL = DERIVED / "panel.npz"
CLIP_LO, CLIP_HI = -1.0, 5.0
N_DEC = 10


def wide(df, col, dates, syms):
    p = df.pivot(index="date", columns="symbol", values=col)
    return p.reindex(index=dates, columns=syms).to_numpy(dtype=np.float32)


def ffill_after_start(a):
    out = a.copy()
    idx = np.where(~np.isnan(out), np.arange(out.shape[0])[:, None], 0)
    np.maximum.accumulate(idx, axis=0, out=idx)
    filled = out[idx, np.arange(out.shape[1])[None, :]]
    started = np.maximum.accumulate(~np.isnan(a), axis=0)
    return np.where(started, filled, np.nan).astype(np.float32)


def segment_end(c, gap=20):
    n, k = c.shape
    out = np.full((n, k), -1, dtype=np.int32)
    for j in range(k):
        v = np.flatnonzero(~np.isnan(c[:, j]))
        if len(v) == 0:
            continue
        brk = np.flatnonzero(np.diff(v) > gap)
        ends = np.append(v[brk], v[-1])
        starts = np.insert(v[brk + 1], 0, v[0])
        for a, b in zip(starts, ends):
            out[a:b + 1, j] = b
        for b, a2 in zip(ends[:-1], starts[1:]):
            out[b + 1:a2, j] = b
        out[v[-1] + 1:, j] = v[-1]
    return out


def rolling_mean_prev(a, n, min_n):
    v = np.nan_to_num(a, nan=0.0).astype(np.float64)
    c = np.nan_to_num(np.ones_like(a), nan=0.0)
    c[np.isnan(a)] = 0
    cv = np.cumsum(np.vstack([np.zeros((1, a.shape[1])), v]), axis=0)
    cc = np.cumsum(np.vstack([np.zeros((1, a.shape[1])), c]), axis=0)
    out = np.full(a.shape, np.nan, dtype=np.float32)
    for t in range(n, a.shape[0] + 1):
        if t >= a.shape[0]:
            break
        s = cv[t] - cv[t - n]
        k = cc[t] - cc[t - n]
        out[t] = np.where(k >= min_n, s / np.maximum(k, 1), np.nan)
    return out


def build():
    a = prices.load("all")
    r = prices.load("raw")
    spy = a[a["symbol"] == "SPY"]["date"]
    dates = pd.DatetimeIndex(sorted(spy.unique()))
    syms = sorted(set(a["symbol"]) & set(r["symbol"]))
    o = wide(a, "open", dates, syms)
    h = wide(a, "high", dates, syms)
    lo = wide(a, "low", dates, syms)
    c = wide(a, "close", dates, syms)
    cr = wide(r, "close", dates, syms)
    vr = wide(r, "volume", dates, syms)
    dv = cr * vr
    dv20 = rolling_mean_prev(dv, 20, 15)
    with np.errstate(invalid="ignore", divide="ignore"):
        lc = np.log(c)
        eta = (np.log(h) + np.log(lo)) / 2
        s2 = 4 * (lc - eta) * (lc - np.vstack([eta[1:], np.full((1, eta.shape[1]), np.nan, dtype=np.float32)]))
    s2 = np.vstack([np.full((1, s2.shape[1]), np.nan, dtype=np.float32), s2[:-1]])
    spread = np.sqrt(np.clip(rolling_mean_prev(s2, 21, 15), 0, None))
    np.savez_compressed(PANEL, dates=dates.values.astype("datetime64[D]"), syms=np.array(syms), o=o, h=h, l=lo, c=c,
                        cr=cr, dv20=dv20, spread=spread)


class Panel:
    def __init__(self, z=None):
        z = np.load(PANEL, allow_pickle=False) if z is None else z
        self.dates = pd.DatetimeIndex(z["dates"])
        self.syms = list(z["syms"])
        self.col = {s: i for i, s in enumerate(self.syms)}
        self.o, self.c, self.cr = z["o"], z["c"], z["cr"]
        self.h, self.l = z["h"], z["l"]
        self.dv20, self.spread = z["dv20"], z["spread"]
        self.cf = ffill_after_start(self.c)
        self.crf = ffill_after_start(self.cr)
        self.seg_end = segment_end(self.c)
        self.cell = self._cells()
        self._ret = {}
        self._ctrl = {}

    def _cells(self):
        prevp = np.vstack([np.full((1, self.crf.shape[1]), np.nan, dtype=np.float32), self.crf[:-1]])
        pb = np.where(prevp < 1, 0, np.where(prevp < 5, 1, 2))
        dec = np.full(self.dv20.shape, -1, dtype=np.int16)
        for t in range(self.dv20.shape[0]):
            x = self.dv20[t]
            ok = ~np.isnan(x) & (x > 0) & ~np.isnan(prevp[t])
            if ok.sum() < 200:
                continue
            q = np.quantile(x[ok], np.linspace(0, 1, N_DEC + 1)[1:-1])
            dec[t, ok] = np.searchsorted(q, x[ok])
        cell = np.where(dec >= 0, dec * 3 + pb, -1).astype(np.int16)
        return cell

    def ret(self, h):
        if h not in self._ret:
            n = self.c.shape[0]
            rows = np.arange(n)[:, None]
            idx = np.minimum(rows + h - 1, self.seg_end)
            idx = np.where((rows + h - 1 < n) & (self.seg_end >= rows), idx, -1)
            end = np.where(idx >= 0, self.cf[np.clip(idx, 0, None), np.arange(self.c.shape[1])[None, :]], np.nan)
            with np.errstate(invalid="ignore", divide="ignore"):
                r = (end / self.o - 1).astype(np.float32)
            self._ret[h] = np.clip(r, CLIP_LO, CLIP_HI)
        return self._ret[h]

    def ctrl(self, h):
        if h not in self._ctrl:
            r = self.ret(h)
            n_cells = N_DEC * 3
            ok = ~np.isnan(r) & (self.cell >= 0)
            rows = np.broadcast_to(np.arange(r.shape[0])[:, None], r.shape)
            flat = rows[ok].astype(np.int64) * n_cells + self.cell[ok]
            s = np.bincount(flat, weights=r[ok].astype(np.float64), minlength=r.shape[0] * n_cells)
            k = np.bincount(flat, minlength=r.shape[0] * n_cells)
            m = np.where(k >= 10, s / np.maximum(k, 1), np.nan).reshape(r.shape[0], n_cells)
            self._ctrl[h] = m
        return self._ctrl[h]

    def entry_index(self, d, delay=1):
        i = self.dates.searchsorted(np.datetime64(d, "D"), side="right")
        return i + delay - 1

    def bench(self, sym, h):
        j = self.col[sym]
        return self.ret(h)[:, j]


if __name__ == "__main__":
    build()
    p = Panel()
    print(len(p.dates), len(p.syms), p.dates[0], p.dates[-1])
