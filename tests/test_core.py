import numpy as np
import pandas as pd
import pytest

from insider import panel as P
from insider.edgar import parse_form4
from insider.events import build
from insider.sec import clean
from insider.study import attach, nw_t, stats, valid

FORM4 = """<SEC-DOCUMENT><XML>
<ownershipDocument>
<documentType>4</documentType>
<issuer><issuerCik>0001234567</issuerCik><issuerName>Filana Test Inc</issuerName><issuerTradingSymbol>flna</issuerTradingSymbol></issuer>
<reportingOwner><reportingOwnerId><rptOwnerCik>0000999</rptOwnerCik><rptOwnerName>Doe Jane</rptOwnerName></reportingOwnerId>
<reportingOwnerRelationship><isDirector>1</isDirector><isOfficer>1</isOfficer><officerTitle>President and CEO</officerTitle></reportingOwnerRelationship></reportingOwner>
<aff10b5One>0</aff10b5One>
<nonDerivativeTable>
<nonDerivativeTransaction><securityTitle><value>Common Stock</value></securityTitle><transactionDate><value>2026-11-28</value></transactionDate>
<transactionCoding><transactionCode>P</transactionCode></transactionCoding>
<transactionAmounts><transactionShares><value>90083</value></transactionShares><transactionPricePerShare><value>0.83</value></transactionPricePerShare>
<transactionAcquiredDisposedCode><value>A</value></transactionAcquiredDisposedCode></transactionAmounts>
<postTransactionAmounts><sharesOwnedFollowingTransaction><value>500000</value></sharesOwnedFollowingTransaction></postTransactionAmounts>
<ownershipNature><directOrIndirectOwnership><value>D</value></directOrIndirectOwnership></ownershipNature></nonDerivativeTransaction>
<nonDerivativeTransaction><securityTitle><value>Common Stock</value></securityTitle><transactionDate><value>2026-11-28</value></transactionDate>
<transactionCoding><transactionCode>M</transactionCode></transactionCoding>
<transactionAmounts><transactionShares><value>10</value></transactionShares><transactionPricePerShare><value>0</value></transactionPricePerShare>
<transactionAcquiredDisposedCode><value>A</value></transactionAcquiredDisposedCode></transactionAmounts></nonDerivativeTransaction>
</nonDerivativeTable>
</ownershipDocument></XML></SEC-DOCUMENT>"""


def test_parse_form4_keeps_open_market_buy_only():
    rows = parse_form4(FORM4, "acc1", "2026-12-01")
    assert len(rows) == 1
    r = rows[0]
    assert r["ticker"] == "FLNA" and r["code"] == "P" and r["acq_disp"] == "A"
    assert r["shares"] == 90083 and r["price"] == pytest.approx(0.83)
    assert r["is_ceo"] and r["is_director"] and r["is_officer"] and not r["is_cfo"]
    assert r["plan_10b5_1"] is False and r["owner_cik"] == "999"


def trade(**k):
    base = dict(accession="a", filing_date=pd.Timestamp("2020-03-03"), trans_date=pd.Timestamp("2020-03-02"), issuer_cik="1",
                issuer_name="X", ticker="ABC", security="Common Stock", code="P", shares=1000.0, price=10.0, acq_disp="A",
                owned_after=11000.0, direct="D", plan_10b5_1=None, owner_cik="7", owner_name="A", is_director=True,
                is_officer=False, is_10pct=False, is_ceo=False, is_cfo=False, title="", n_owners=1, quarter="2020q1")
    base.update(k)
    return base


def test_clean_drops_bad_rows():
    df = pd.DataFrame([
        trade(),
        trade(accession="b", ticker="BAD TICKER"),
        trade(accession="c", trans_date=pd.Timestamp("2018-01-01")),
        trade(accession="d", price=0.0),
        trade(accession="e", code="P", acq_disp="D"),
        trade(accession="f", code="S", acq_disp="D"),
    ])
    out = clean(df)
    assert sorted(out["accession"]) == ["a", "f"]
    assert out.loc[out["accession"] == "a", "value"].iloc[0] == 10000.0


def test_events_cluster_routine_and_first_buy():
    rows = []
    for y in (2017, 2018, 2019):
        rows.append(trade(accession=f"r{y}", owner_cik="R", filing_date=pd.Timestamp(f"{y}-03-03"), trans_date=pd.Timestamp(f"{y}-03-02")))
    rows.append(trade(accession="r2020", owner_cik="R", filing_date=pd.Timestamp("2020-03-03"), trans_date=pd.Timestamp("2020-03-02")))
    rows.append(trade(accession="o1", owner_cik="O", filing_date=pd.Timestamp("2020-03-10"), trans_date=pd.Timestamp("2020-03-09"), is_ceo=True, is_officer=True))
    rows.append(trade(accession="s1", owner_cik="Z", code="S", acq_disp="D", filing_date=pd.Timestamp("2020-02-01"), trans_date=pd.Timestamp("2020-01-31")))
    ev = build(clean(pd.DataFrame(rows))).set_index("filing_date")
    e1 = ev.loc[pd.Timestamp("2020-03-03")]
    e2 = ev.loc[pd.Timestamp("2020-03-10")]
    assert bool(e1["all_routine"]) and not bool(e1["any_opportunistic"])
    assert not bool(e1["any_first"])
    assert e2["cluster_30"] == 2 and bool(e2["any_ceo"]) and bool(e2["any_first"])
    assert e1["sells_90"] == pytest.approx(10000.0)
    assert ev.loc[pd.Timestamp("2017-03-03"), "sells_90"] == 0


def make_panel(n=320, k=250, seed=0):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2019-01-01", periods=n)
    syms = [f"S{i:03d}" for i in range(k - 1)] + ["IWM"]
    c = 10 * np.exp(np.cumsum(rng.normal(0, 0.02, (n, k)), axis=0)).astype(np.float32)
    o = (c * np.exp(rng.normal(0, 0.005, (n, k)))).astype(np.float32)
    h = np.maximum(o, c) * 1.01
    l = np.minimum(o, c) * 0.99
    vol = rng.uniform(1e4, 1e6, (n, k)).astype(np.float32)
    dv20 = P.rolling_mean_prev(c * vol, 20, 15)
    z = dict(dates=dates.values.astype("datetime64[D]"), syms=np.array(syms), o=o, h=h.astype(np.float32),
             l=l.astype(np.float32), c=c, cr=c, dv20=dv20, spread=np.full((n, k), 0.002, dtype=np.float32))
    return P.Panel(z)


def test_rolling_mean_prev_excludes_today():
    a = np.arange(30, dtype=np.float32).reshape(-1, 1)
    m = P.rolling_mean_prev(a, 5, 5)
    assert np.isnan(m[4, 0])
    assert m[5, 0] == pytest.approx(2.0)
    assert m[29, 0] == pytest.approx(np.mean(np.arange(24, 29)))


def test_ffill_after_start():
    a = np.array([[np.nan], [1], [np.nan], [3], [np.nan]], dtype=np.float32)
    f = P.ffill_after_start(a)
    assert np.isnan(f[0, 0]) and f[2, 0] == 1 and f[4, 0] == 3


def test_returns_entry_next_open_and_control():
    p = make_panel()
    h = 5
    r = p.ret(h)
    assert r[10, 3] == pytest.approx(min(p.c[14, 3] / p.o[10, 3] - 1, 5.0), rel=1e-5)
    assert p.entry_index(p.dates[10]) == 11
    assert p.entry_index(p.dates[10] + pd.Timedelta(hours=1)) == 11
    ctrl = p.ctrl(h)
    t = 100
    cells = p.cell[t]
    cell = int(np.bincount(cells[cells >= 0]).argmax())
    members = (cells == cell) & ~np.isnan(r[t])
    assert ctrl[t, cell] == pytest.approx(float(r[t][members].mean()), rel=1e-4)


def test_cells_use_only_past_data():
    p1 = make_panel()
    p2 = make_panel()
    t = 200
    p2.cr = p2.cr.copy()
    p2.cr[t:] *= 50
    p2.crf = P.ffill_after_start(p2.cr)
    assert np.array_equal(p1._cells()[t], p2._cells()[t])


def test_attach_no_lookahead_and_price_filter():
    p = make_panel()
    fd = p.dates[150]
    ev = pd.DataFrame([
        dict(ticker="S005", filing_date=fd, trans_last=p.dates[149], vw_price=float(p.cr[149, 5]), shares=100.0),
        dict(ticker="S006", filing_date=fd, trans_last=p.dates[149], vw_price=float(p.cr[149, 6]) * 3, shares=100.0),
        dict(ticker="NOPE", filing_date=fd, trans_last=p.dates[149], vw_price=1.0, shares=1.0),
    ])
    a = attach(ev, p)
    assert list(a["ticker"]) == ["S005", "S006"]
    assert (a["ei"] == 151).all()
    assert a["entry_open"].iloc[0] == pytest.approx(float(p.o[151, 5]))
    assert a["r63"].iloc[0] == pytest.approx(float(p.c[151 + 62, 5] / p.o[151, 5] - 1), rel=1e-5)
    v = valid(a)
    assert list(v["ticker"]) == ["S005"]


def test_random_events_have_zero_abnormal_return():
    p = make_panel(n=700, k=400, seed=3)
    rng = np.random.default_rng(1)
    rows = []
    for _ in range(3000):
        j = int(rng.integers(0, 399))
        t = int(rng.integers(260, 600))
        rows.append(dict(ticker=p.syms[j], filing_date=p.dates[t], trans_last=p.dates[t], vw_price=float(p.cr[t, j]), shares=1.0))
    a = valid(attach(pd.DataFrame(rows), p))
    s = stats(a, 21, net=False)
    assert abs(s["t"]) < 3
    assert abs(s["mean"]) < 0.01


def test_planted_drift_is_found():
    p = make_panel(n=700, k=400, seed=4)
    rng = np.random.default_rng(2)
    rows = []
    for _ in range(600):
        j = int(rng.integers(0, 399))
        t = int(rng.integers(260, 600))
        p.c[t + 1:, j] *= 1.03
        p.o[t + 2:, j] *= 1.03
        p.cf = P.ffill_after_start(p.c)
        rows.append(dict(ticker=p.syms[j], filing_date=p.dates[t], trans_last=p.dates[t], vw_price=float(p.cr[t, j]), shares=1.0))
    p._ret, p._ctrl = {}, {}
    a = valid(attach(pd.DataFrame(rows), p))
    s = stats(a, 5, net=False)
    assert s["mean"] > 0.02 and s["t"] > 5


def test_nw_t_matches_plain_t_for_iid():
    x = np.random.default_rng(5).normal(0.1, 1, 5000)
    t0 = x.mean() / (x.std() / np.sqrt(len(x)))
    assert nw_t(x, 0) == pytest.approx(t0, rel=1e-3)
    assert abs(nw_t(x, 3) - t0) / t0 < 0.15


def test_segment_end_stops_at_ticker_reuse_gap():
    c = np.full((100, 1), np.nan, dtype=np.float32)
    c[0:30, 0] = 10.0
    c[60:100, 0] = 1000.0
    se = P.segment_end(c)
    assert se[0, 0] == 29 and se[29, 0] == 29 and se[45, 0] == 29 and se[60, 0] == 99
    p = make_panel(n=320, k=50)
    p.c[:, 3] = np.nan
    p.c[0:200, 3] = 10.0
    p.c[230:, 3] = 1000.0
    p.o[:, 3] = p.c[:, 3]
    p.cf = P.ffill_after_start(p.c)
    p.seg_end = P.segment_end(p.c)
    p._ret = {}
    assert p.ret(63)[190, 3] == pytest.approx(0.0)
    assert p.ret(5)[240, 3] == pytest.approx(0.0)
    assert np.isnan(p.ret(5)[318, 3])
