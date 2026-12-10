import numpy as np
import pandas as pd
import pytest

from insider.screen import apply_rule, price_features
from insider.spreads import median_spread, window_utc


def test_apply_rule_min_max_true():
    ev = pd.DataFrame(dict(cluster_30=[1, 3, 4], value_mkt=[5e5, 5e4, 2e5], any_cfo=[True, True, False], last_px=[3.0, 8.0, 2.0]))
    m = apply_rule(ev, {"min": {"cluster_30": 2}, "max": {"last_px": 10}, "true": ["any_cfo"]})
    assert m.tolist() == [False, True, False]


def test_price_features_uses_only_bars_up_to_asof():
    d = pd.bdate_range("2025-01-01", periods=300)
    c = np.linspace(10, 20, 300)
    bars = pd.DataFrame(dict(symbol="X", date=d, open=c, high=c * 1.01, low=c * 0.99, close=c, volume=1000.0, vwap=c))
    f = price_features(bars, d[199]).loc["X"]
    assert f["last_px"] == pytest.approx(c[199])
    assert f["pre21"] == pytest.approx(c[199] / c[178] - 1)
    assert f["off_low"] == pytest.approx(c[199] / c[199 - 251:200].min() - 1 if 199 >= 251 else c[199] / c[:200].min() - 1)
    bars2 = bars.copy()
    bars2.loc[bars2["date"] > d[199], "close"] *= 100
    assert price_features(bars2, d[199]).loc["X"]["last_px"] == pytest.approx(c[199])


def test_median_spread_and_dst_windows():
    qs = [dict(ap=10.02, bp=10.00), dict(ap=10.04, bp=10.00), dict(ap=0, bp=10.0), dict(ap=9.0, bp=10.0)]
    assert median_spread(qs) == pytest.approx(np.median([0.02 / 10.01, 0.04 / 10.02]))
    assert window_utc(pd.Timestamp("2021-01-15"), 9, 35, 300)[0] == "2021-01-15T14:35:00Z"
    assert window_utc(pd.Timestamp("2021-07-15"), 9, 35, 300)[0] == "2021-07-15T13:35:00Z"
