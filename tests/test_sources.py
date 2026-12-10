import json
import threading
import urllib.error
import urllib.request

import pandas as pd
import pytest

from insider import activist, alerts, congress, edgar, sec, splits, web

REAL_CACHED = splits.cached


@pytest.fixture(autouse=True)
def offline_splits(monkeypatch):
    monkeypatch.setattr(splits, "cached", lambda tickers, end=None: pd.DataFrame(columns=splits.COLS))


@pytest.fixture(autouse=True)
def offline_alltime(monkeypatch, tmp_path):
    from insider import alltime

    def no_network(ticker):
        raise OSError("offline")
    monkeypatch.setattr(alltime, "fetch", no_network)
    monkeypatch.setattr(alltime, "CACHE", tmp_path / "alltime.json")
    alltime._fail.clear()

PTR = """Name:
Hon. Jane Q. Example
Status:
Member
State/District: ZZ01
ID
Owner Asset
Transaction
Type
Date
Notification
Date
Amount
Cap.
Gains >
$200?
SP
Lam Research Corporation - Common
Stock (LRCX) [ST]
P
11/24/2026 11/25/2026
$1,001 -
$15,000
F\u0000\u0000\u0000\u0000\u0000 S\u0000\u0000\u0000\u0000\u0000: New
Home Depot, Inc. (HD) [ST]
S (partial)
11/20/2026 11/25/2026
$15,001 - $50,000
F\u0000\u0000\u0000\u0000\u0000 S\u0000\u0000\u0000\u0000\u0000: New
JT Berkshire Hathaway Inc. New Common Stock (BRK-B) [ST]
P
11/03/2026 11/25/2026
Over $50,000,000
Treasury Bill (6-Week) [GS]
P
10/20/2026 10/20/2026
$15,001 -
$50,000
"""

FEED = """<feed><entry>
<title>4 - KAO MIN H (0001134100) (Reporting)</title>
<link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/1134100/000119312526488725/0001193125-26-488725-index.htm"/>
<summary type="html"> Filed: 2026-12-04 AccNo: 0001193125-26-488725 </summary>
<updated>2026-12-04T21:55:04-05:00</updated>
<category scheme="https://www.sec.gov/" label="form type" term="4"/>
<id>urn:tag:sec.gov,2008:accession-number=0001193125-26-488725</id>
</entry><entry>
<title>4 - GARMIN LTD (0001121788) (Issuer)</title>
<link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/1121788/000119312526488725/0001193125-26-488725-index.htm"/>
<updated>2026-07-04T10:15:00-04:00</updated>
<category scheme="https://www.sec.gov/" label="form type" term="4"/>
<id>urn:tag:sec.gov,2008:accession-number=0001193125-26-488725</id>
</entry></feed>"""

HEADER = """<SEC-HEADER>0001193125-26-488716.hdr.sgml : 20261204
<ACCEPTANCE-DATETIME>20261204213145
<TYPE>SCHEDULE 13D
<SUBJECT-COMPANY>
<COMPANY-DATA>
<CONFORMED-NAME>Red Violet, Inc.
<CIK>0001720116
</COMPANY-DATA>
</SUBJECT-COMPANY>
<FILED-BY>
<COMPANY-DATA>
<CONFORMED-NAME>Dubner Derek
<CIK>0001636349
</COMPANY-DATA>
</FILED-BY>
</SEC-HEADER>"""


def trade(**kw):
    base = dict(accession="0000000001-26-000001", filing_date=pd.Timestamp("2026-12-01"), accepted=pd.Timestamp("2026-12-01 16:05:00"),
                trans_date=pd.Timestamp("2026-11-30"), issuer_cik="123", issuer_name="Example Corp", ticker="EXM", security="Common Stock",
                code="P", shares=1000.0, price=2.0, acq_disp="A", owned_after=5000.0, direct="D", plan_10b5_1=False, owner_cik="900",
                owner_name="Doe Jane", is_director=False, is_officer=True, is_10pct=False, is_ceo=True, is_cfo=False, title="CEO",
                n_owners=1, quarter="2026q4", value=2000.0)
    base.update(kw)
    return base


def test_ptr_parser_reads_ticker_type_dates_amount_and_owner():
    r = pd.DataFrame(congress.parse_ptr(PTR.replace("\u0000", "?")))
    assert r["ticker"].tolist() == ["LRCX", "HD", "BRK.B"]
    assert r["code"].tolist() == ["P", "S", "P"]
    assert r["partial"].tolist() == [False, True, False]
    assert r["owner"].tolist() == ["SP", "Self", "JT"]
    assert r["trans_date"].iloc[0] == pd.Timestamp("2026-11-24") and r["notified"].iloc[0] == pd.Timestamp("2026-11-25")
    assert r["amount_low"].tolist() == [1001.0, 15001.0, 50000000.0]
    assert r["amount_high"].tolist() == [15000.0, 50000.0, 50000000.0]
    assert "Lam Research" in r["asset"].iloc[0] and r["asset"].iloc[1].startswith("Home Depot")


def test_ptr_parser_skips_assets_without_a_ticker():
    assert not any(x["asset_type"] == "GS" for x in congress.parse_ptr(PTR))


def test_feed_parser_converts_to_eastern_time_in_winter_and_summer():
    r = pd.DataFrame(edgar.parse_feed(FEED))
    assert r["role"].tolist() == ["Reporting", "Issuer"]
    assert r["cik"].tolist() == ["1134100", "1121788"]
    assert r["accession"].nunique() == 1
    assert r["updated"].tolist() == [pd.Timestamp("2026-12-04 21:55:04"), pd.Timestamp("2026-07-04 10:15:00")]


def test_acceptance_time_from_filing_header():
    assert edgar.accepted_time("<SEC-HEADER>\n<ACCEPTANCE-DATETIME>20261118160512\n") == pd.Timestamp("2026-11-18 16:05:12")
    assert pd.isna(edgar.accepted_time("no header"))


def test_13d_header_gives_subject_filer_and_time():
    h = activist.parse_header(HEADER)
    assert h["subject"] == "Red Violet, Inc." and h["subject_cik"] == "1720116" and h["filer"] == "Dubner Derek"
    assert h["accepted"] == pd.Timestamp("2026-12-04 21:31:45")
    assert activist.parse_header("<SEC-HEADER></SEC-HEADER>") is None


def test_ticker_normalization_keeps_real_tickers_and_fixes_decorated_ones():
    got = sec.normalize_ticker(pd.Series(["HEI, HEI.A", "NYSE:FLG", "HBIA.PK", "N O G", "ASX:CRN", "BRK.B", "nasdaq: dhc", None])).tolist()
    assert got == ["HEI", "FLG", "HBIA", "NOG", "ASX:CRN", "BRK.B", "DHC", ""]
    kept = sec.clean(pd.DataFrame([trade(ticker="NYSE:FLG"), trade(ticker="ASX:CRN", accession="0000000001-26-000002")]))
    assert kept["ticker"].tolist() == ["FLG"]


def open_rules():
    cfg = json.loads(json.dumps(alerts.DEFAULT))
    cfg["insider"].update(min_value=100000, min_score=0, roles=[], min_insiders_30d=1, max_price=None)
    cfg["congress"]["on"] = cfg["activist"]["on"] = True
    return cfg


def test_insider_alert_item_and_rules():
    rows = pd.DataFrame([trade(), trade(shares=500.0, value=1000.0, owned_after=5500.0)])
    hist = pd.DataFrame([trade(accession="0000000001-26-000009", owner_cik="901", filing_date=pd.Timestamp("2026-11-20")),
                         trade(accession="0000000001-26-000008", owner_cik="902", filing_date=pd.Timestamp("2026-09-01"))])
    it = alerts.insider_items(rows, hist)
    assert len(it) == 1
    a = it[0]
    assert a["ticker"] == "EXM" and a["value"] == 3000.0 and a["price"] == 2.0 and a["cluster"] == 2 and a["precise"]
    assert a["when"] == pd.Timestamp("2026-12-01 16:05:00")
    cfg = open_rules()
    cfg["watchlist"] = []
    assert alerts.matches(a, cfg) is None
    cfg["insider"]["min_value"] = 3000
    assert alerts.matches(a, cfg)
    cfg["insider"]["min_insiders_30d"] = 3
    assert alerts.matches(a, cfg) is None
    cfg["insider"]["min_insiders_30d"] = 2
    cfg["insider"]["roles"] = ["cfo"]
    assert alerts.matches(a, cfg) is None
    cfg["insider"]["roles"] = ["ceo"]
    cfg["insider"]["max_price"] = 1.5
    assert alerts.matches(a, cfg) is None
    cfg["watchlist"] = ["EXM"]
    assert alerts.matches(a, cfg) == "watchlist"
    cfg["insider"]["on"] = False
    assert alerts.matches(a, cfg) == "watchlist"
    cfg["watchlist"] = []
    assert alerts.matches(a, cfg) is None


def test_congress_and_13d_alert_items():
    rows = pd.DataFrame(congress.parse_ptr(PTR))
    rows["doc_id"], rows["member"], rows["district"], rows["filing_date"] = "20030001", "Jane Q. Example", "ZZ01", pd.Timestamp("2026-11-25")
    it = alerts.congress_items(rows)
    assert sorted(x["ticker"] for x in it) == ["BRK.B", "LRCX"]
    cfg = open_rules()
    cfg["watchlist"] = []
    assert [bool(alerts.matches(x, cfg)) for x in sorted(it, key=lambda x: x["ticker"])] == [True, False]
    a = pd.DataFrame([dict(accession="0001193125-26-488716", form="SCHEDULE 13D", filing_date=pd.Timestamp("2026-12-04"),
                           accepted=pd.Timestamp("2026-12-04 21:31:45"), subject_cik="1720116", subject="Red Violet, Inc.", ticker="RDVT",
                           filer="Dubner Derek"),
                      dict(accession="0001193125-26-488717", form="SCHEDULE 13D", filing_date=pd.Timestamp("2026-12-04"), accepted=pd.NaT,
                           subject_cik="1", subject="No Ticker Co", ticker="", filer="X")])
    it = alerts.activist_items(a)
    assert len(it) == 1 and it[0]["precise"] and alerts.matches(it[0], cfg) == "new 13D stake"
    cfg["activist"]["on"] = False
    assert alerts.matches(it[0], cfg) is None
    cfg["watchlist"] = ["RDVT"]
    assert alerts.matches(it[0], cfg) == "watchlist"


def test_alert_fires_once_and_is_logged(tmp_path, monkeypatch):
    monkeypatch.setattr(alerts, "LOG", tmp_path / "alerts_log.csv")
    monkeypatch.setattr(alerts, "STATE", tmp_path / "state.json")
    e = alerts.Engine()
    cfg = open_rules()
    cfg["insider"]["min_value"] = 0
    it = alerts.insider_items(pd.DataFrame([trade()]), pd.DataFrame([trade()]))
    assert e.consider(it, cfg) == 1
    assert e.consider(it, cfg) == 0
    rows = alerts.read_log()
    assert len(rows) == 1 and rows[0]["ticker"] == "EXM" and rows[0]["when"] == "2026-12-01 16:05:00" and rows[0]["pushed"] == "False"
    assert alerts.Engine().consider(it, cfg) == 0


def test_entry_is_the_first_open_after_the_filing_date():
    dates = pd.DatetimeIndex(["2026-11-17", "2026-11-18", "2026-11-19"])
    opens = [1.0, 2.0, 3.0]
    assert web.entry_after(dates, opens, "2026-11-18")[1:] == (pd.Timestamp("2026-11-19"), 3.0)
    assert web.entry_after(dates, opens, pd.Timestamp("2026-11-15 20:00"))[1:] == (pd.Timestamp("2026-11-17"), 1.0)
    assert web.entry_after(dates, opens, "2026-11-19") == (None, None, None)


def test_outcomes_use_only_bars_after_the_filing():
    d = pd.bdate_range("2026-01-01", periods=30)
    own = pd.DataFrame(dict(date=d, open=[10.0 + i for i in range(30)], close=[10.5 + i for i in range(30)]))
    iwm = pd.DataFrame(dict(date=d, open=100.0, close=100.0))
    ev = pd.DataFrame(dict(filing_date=[d[3], d[28]]))
    out = web.outcomes(ev, own, iwm)
    assert out["entry_open"].iloc[0] == 14.0 and out["entry_date"].iloc[0] == d[4]
    assert out["r5"].iloc[0] == pytest.approx(18.5 / 14.0 - 1) and out["x5"].iloc[0] == pytest.approx(18.5 / 14.0 - 1)
    assert out["entry_open"].iloc[1] == 39.0 and pd.isna(out["r5"].iloc[1])


def test_web_server_serves_page_and_rejects_bad_ticker(tmp_path, monkeypatch):
    monkeypatch.setattr(alerts, "LOG", tmp_path / "alerts_log.csv")
    httpd = web.make_server(0, poll=False)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        assert httpd.server_address[0] == "127.0.0.1"
        page = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=10).read().decode("utf-8")
        assert "Insider Screener" in page and "<canvas" in page
        j = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/alerts", timeout=10).read())
        assert j["alerts"] == [] and "ntfy_topic" not in j["config"]
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ticker?t=../etc", timeout=10)
        assert err.value.code == 400
    finally:
        httpd.shutdown()


def test_score_counts_the_five_frozen_traits():
    from insider import toplist
    base = dict(any_first=False, max_pct_up=0.0, any_cfo=False, any_director=False, any_officer=False, cluster_30=1, value_mkt=1000.0)
    rows = pd.DataFrame([base, dict(base, any_first=True, max_pct_up=0.10, any_cfo=True, cluster_30=2, value_mkt=25000.0),
                         dict(base, any_director=True, any_officer=True), dict(base, any_director=True, max_pct_up=None)])
    s = toplist.score(rows)
    assert s["score"].tolist() == [0, 5, 0, 1]
    assert s["s_role"].tolist() == [False, True, False, True]


def test_price_low_is_the_lowest_monthly_low_per_symbol(monkeypatch):
    from insider import alpaca, toplist
    calls = []

    def fake(symbols, start, end, adjustment, timeframe):
        calls.append((tuple(symbols), start, adjustment, timeframe))
        return [("AAA", "2016-01-01", 5.0, 6.0, 4.0, 5.5, 10, 5.0), ("AAA", "2020-03-01", 3.0, 3.5, 1.25, 2.0, 10, 2.0),
                ("AAA", "2026-12-01", 2.0, 2.6, 1.9, 2.5, 10, 2.2), ("NEW", "2026-11-01", 9.0, 9.5, 8.0, 9.0, 10, 9.0),
                ("NEW", "2026-12-01", 9.0, 9.9, 8.5, 9.0, 10, 9.0), ("BAD", "2026-12-01", 0.0, 0.0, 0.0, 0.0, 0, 0.0)]

    monkeypatch.setattr(alpaca, "daily_bars", fake)
    out = toplist.price_low(["NEW", "AAA", "AAA", "BAD"], "2026-12-04")
    assert calls == [(("AAA", "BAD", "NEW"), "2016-01-01", "split", "1Month")]
    assert out.loc["AAA"].tolist() == [1.25, "2020-03", 3] and out.loc["NEW"].tolist() == [8.0, "2026-11", 2] and "BAD" not in out.index


def test_alert_price_that_does_not_match_the_market_is_flagged():
    assert [alerts.fmt_px(v) for v in (90890.0, 43.036, 2.7136, 0.4662)] == ["90,890", "43.04", "2.714", "0.4662"]
    items = [dict(ticker="LOMA", price=90890.0, headline="LOMA: Director bought", detail="x"),
             dict(ticker="EXM", price=2.0, headline="EXM: CEO bought", detail="y"),
             dict(ticker="NOPX", price=1.0, headline="NOPX: CEO bought", detail="z")]
    alerts.flag_price_mismatch(items, {"LOMA": 9.1, "EXM": 2.1})
    assert "CHECK" in items[0]["headline"] and "9.100" in items[0]["headline"] and items[0]["detail"].startswith("The price on the form")
    assert items[1]["headline"] == "EXM: CEO bought" and items[2]["headline"] == "NOPX: CEO bought"


def test_issuer_track_record_uses_only_results_known_before_the_filing():
    from insider import lows_study
    d = pd.to_datetime(["2020-01-02", "2020-02-03", "2020-03-02", "2020-09-01", "2020-09-10"])
    a = pd.DataFrame(dict(ticker="AAA", entry_date=d, car63=[0.1, 0.2, -0.1, 0.5, None]))
    out = lows_study.track_record(a)
    assert out["past_n"].tolist() == [0, 0, 0, 3, 3]
    assert out["past_win"].iloc[3] == pytest.approx(2 / 3) and pd.isna(out["past_win"].iloc[2])


def test_shortlist_needs_price_liquidity_and_three_insiders():
    from insider import toplist
    base = dict(price_check=True, px_vs_insider=0.03, dv20=2e6, cluster_30=3)
    rows = pd.DataFrame([base, dict(base, px_vs_insider=0.06), dict(base, dv20=9e5), dict(base, cluster_30=2), dict(base, price_check=False),
                         dict(base, px_vs_insider=None)])
    assert toplist.shortlist(rows)["shortlist"].tolist() == [True, False, False, False, False, False]


def test_trend_is_last_close_against_the_200_day_average():
    from insider import screen
    d = pd.bdate_range("2026-01-01", periods=220)
    up = pd.DataFrame(dict(symbol="UP", date=d, close=[10.0 + 0.01 * i for i in range(220)], volume=1000.0))
    down = pd.DataFrame(dict(symbol="DN", date=d, close=[10.0 - 0.01 * i for i in range(220)], volume=1000.0))
    new = pd.DataFrame(dict(symbol="NEW", date=d[:60], close=5.0, volume=1000.0))
    f = screen.price_features(pd.concat([up, down, new]), d[-1])
    assert f.loc["UP", "trend"] == "up" and f.loc["DN", "trend"] == "down" and f.loc["NEW", "trend"] == ""


def test_ledger_records_shortlist_and_trend_and_grades_the_groups_apart(tmp_path, monkeypatch):
    from insider import toplist
    monkeypatch.setattr(toplist, "LEDGER", tmp_path / "ledger.csv")
    monkeypatch.setattr(toplist, "cost_table", lambda: ([1e6], pd.Series({0: 0.02, 1: 0.004})))
    base = dict(filing_date=pd.Timestamp("2026-12-08"), score=4, price_check=True, vw_price=10.0, dv20=5e6, s_first=True, s_conv=True,
                s_role=True, s_cluster=True, s_size=False)
    rows = pd.DataFrame([dict(base, ticker="AAA", shortlist=True, trend="up"), dict(base, ticker="BBB", shortlist=False, trend="down"),
                         dict(base, ticker="CCC", shortlist=False, trend="up", score=3),
                         dict(base, ticker="DDD", shortlist=True, trend="up", filing_date=pd.Timestamp("2026-12-04"))])
    out = toplist.record(rows)
    assert out["ticker"].tolist() == ["AAA", "BBB"] and out["cost"].tolist() == [0.004, 0.004]
    assert len(toplist.record(rows)) == 2
    t = pd.read_csv(toplist.LEDGER)
    t.loc[t["ticker"] == "AAA", ["entry_open", "net_vs_iwm"]] = [10.0, 0.05]
    t.to_csv(toplist.LEDGER, index=False)
    s = toplist.summary()
    assert s["recorded"] == 2 and s["closed"] == 1 and s["shortlist"]["recorded"] == 1 and s["shortlist"]["mean_net_vs_iwm"] == pytest.approx(0.05)
    assert s["uptrend"]["recorded"] == 1 and s["uptrend"]["hit"] == 1.0


def test_narrowing_study_masks_and_house_lookup(monkeypatch):
    from insider import congress as cg, picks_study
    monkeypatch.setattr(cg, "load", lambda: pd.DataFrame(dict(ticker=["AAA", "AAA", "BBB"], code=["P", "S", "P"], asset_type=["ST"] * 3,
                                                               filing_date=pd.to_datetime(["2026-03-01", "2026-05-20", "2025-01-01"]))))
    a = pd.DataFrame(dict(ticker=["AAA", "AAA", "BBB", "AAA"], filing_date=pd.to_datetime(["2026-05-25", "2026-02-27", "2026-05-25", "2026-06-15"])))
    assert picks_study.house_before(a)["house_90"].tolist() == [True, False, False, False]
    e = pd.DataFrame(dict(prev_px=[10.0, 10.4, 12.0], vw_price=[10.0] * 3, dv20=[2e6, 2e6, 2e6], cluster_30=[3, 3, 3], cost_q=[0.004] * 3,
                          value_mkt=[3e5] * 3, score=[5, 4, 4], has_200=[True] * 3, above_200=[True, False, True], mkt_has_200=[True] * 3,
                          mkt_above_200=[True] * 3, pre63=[0.1, -0.1, 0.1], sells_90=[0, 1, 0], any_ceo=[True, False, False],
                          house_90=[False] * 3))
    m = picks_study.masks(e)
    assert m["P1 price at or below the insiders' price"].tolist() == [True, False, False]
    assert m["P18 shortlist: P2 + P5 + P7"].tolist() == [True, True, False]
    assert m["P3 more than 10% above it"].tolist() == [False, False, True]
    assert m["P11 stock below its 200-day average"].tolist() == [False, True, False]


def test_low_marks_merge_equal_lows_and_name_the_widest_span():
    own = pd.DataFrame(dict(date=pd.bdate_range("2016-01-04", periods=2700), open=10.0, high=11.0, low=9.0, close=10.0, volume=100.0))
    own.loc[100, "low"], own.loc[2000, "low"], own.loc[2690, "low"] = 2.0, 4.0, 6.0
    m = web.low_marks(own)
    assert [(r["label"], r["price"], r["days_ago"]) for r in m] == [("52-week low", 6.0, 9), ("10-year low", 4.0, 699), ("low since Jan 2016", 2.0, 2599)]
    assert m[0]["gap"] == pytest.approx(10.0 / 6.0 - 1)
    young = own.tail(300).reset_index(drop=True)
    assert [r["label"] for r in web.low_marks(young)] == ["low since Mar 2025"]
    assert web.low_marks(own.head(0)) == []


def test_weekly_and_monthly_bars_keep_first_open_last_close_and_extremes():
    d = pd.bdate_range("2026-03-02", periods=10)
    own = pd.DataFrame(dict(date=d, open=range(10, 20), high=range(20, 30), low=range(0, 10), close=range(30, 40), volume=[100.0] * 10))
    w = web.resample(own, "W")
    assert w["date"].dt.strftime("%Y-%m-%d").tolist() == ["2026-03-02", "2026-03-09"]
    assert w[["open", "high", "low", "close", "volume"]].values.tolist() == [[10, 24, 0, 34, 500.0], [15, 29, 5, 39, 500.0]]
    m = web.resample(own, "M")
    assert len(m) == 1 and m["open"].iloc[0] == 10 and m["close"].iloc[0] == 39 and m["volume"].iloc[0] == 1000.0


def best_rows():
    base = dict(price_check=True, score=4, only_10pct=False, issuer_name="ACME CORP", dv20=5e6, trend="down", shortlist=False, cluster_30=1,
                value_mkt=1e5, filing_date=pd.Timestamp("2026-12-01"), any_officer=True, any_director=False, vw_price=10.0,
                last_date="2026-12-04", px_vs_insider=0.5)
    return pd.DataFrame([
        dict(base, ticker="DOWN5", score=5, cluster_30=9, px_vs_insider=-0.03),
        dict(base, ticker="UP4", trend="up", px_vs_insider=0.02),
        dict(base, ticker="UP4", trend="up", score=5, filing_date=pd.Timestamp("2026-11-20")),
        dict(base, ticker="UPHOUSE", trend="up"),
        dict(base, ticker="FUND", trend="up", score=5, issuer_name="ACME MUNICIPAL INCOME FUND"),
        dict(base, ticker="THIN", trend="up", score=5, dv20=9e5),
        dict(base, ticker="HOLDER", trend="up", score=5, only_10pct=True, value_mkt=5e6),
        dict(base, ticker="LOW3", trend="up", score=3),
        dict(base, ticker="OLD", trend="up", score=5, filing_date=pd.Timestamp("2026-10-30")),
        dict(base, ticker="BADPX", trend="up", score=5, price_check=False),
        dict(base, ticker="UPHOUSE", only_10pct=True, value_mkt=2e6, trend="up", filing_date=pd.Timestamp("2026-11-25"))])


def test_best_20_ranks_uptrend_then_buyer_groups_and_drops_what_is_not_eligible():
    from insider import best
    house = pd.DataFrame(dict(ticker=["UPHOUSE", "DOWN5", "UP4"], code=["P", "S", "P"], asset_type=["ST"] * 3,
                              filing_date=pd.to_datetime(["2026-11-28", "2026-11-28", "2026-10-01"])))
    stakes = pd.DataFrame(dict(ticker=["DOWN5"], filing_date=pd.to_datetime(["2026-11-30"])))
    rows = best.sources(best_rows(), "2026-12-04", house, stakes)
    assert rows.loc[rows["ticker"] == "UPHOUSE", ["house_30", "big_30"]].values.tolist() == [[1, True], [1, True]]
    assert rows.loc[rows["ticker"] == "UP4", "house_30"].tolist() == [0, 0] and rows.loc[rows["ticker"] == "DOWN5", "activist_30"].all()
    out = best.mark(rows, "2026-12-04")
    top = out[out["best_rank"].notna()].sort_values("best_rank")
    assert top["ticker"].tolist() == ["UPHOUSE", "UP4", "DOWN5"] and top["groups"].tolist() == [3, 1, 2]
    assert top.loc[top["ticker"] == "UP4", "score"].iloc[0] == 5
    assert best.ranked(rows[rows["filing_date"] > "2026-11-04"], "F as A, 10% holders' own filings eligible")["ticker"].iloc[0] == "HOLDER"
    early = out[out["early_rank"].notna()].sort_values("early_rank")
    assert early["ticker"].tolist() == ["UP4", "DOWN5"] and early["score"].tolist() == [4, 5] and early["age"].tolist() == [3, 3]
    aged = out.assign(age=[3, 12] + [3] * 9)
    assert best.ranked(aged, "K early and filed in the last 10 days, then as G")["ticker"].tolist() == ["DOWN5"]
    assert best.ranked(aged, "L at or below the insiders' price, then as G")["ticker"].tolist() == ["DOWN5"]
    assert "UP4" in best.ranked(aged, "M already 10%+ above the insiders' price, then as G")["ticker"].tolist()


def test_best_20_verification_flags_each_failed_check():
    from insider import best
    rows = best.mark(best.sources(best_rows(), "2026-12-04"), "2026-12-04")
    buys = pd.DataFrame(dict(ticker=["UP4", "UP4", "DOWN5"], filing_date=pd.to_datetime(["2026-11-20", "2026-11-20", "2026-12-01"]),
                             accession=["0001-26-000001", "0001-26-000002", "0001-26-000003"], code=["P"] * 3, price=[10.0, 10.0, 12.0],
                             shares=[100.0, 300.0, 50.0], value=[1000.0, 3000.0, 600.0], owner_name=["Ann Lee", "Bo Chen", "Cy Diaz"]))
    res = {r["ticker"]: r for r in best.verify(rows, buys, [dict(ticker="UP4", accession="0001-26-000001"),
                                                            dict(ticker="UP4", accession="0001-26-000002")], "2026-12-04") if r["rank"]}
    assert res["UP4"]["ok"] and res["UP4"]["filings"] == 2 and res["UP4"]["buyers"] == ["Ann Lee", "Bo Chen"] and res["UP4"]["independent_found"] == 2
    assert res["DOWN5"]["failed"] == ["independent_source", "form4_price_is_the_list_price"]
    assert res["UPHOUSE"]["failed"] == ["form4_on_file", "independent_source", "form4_price_is_the_list_price"]
    both = best.verify(rows, buys, None, "2026-12-07")
    assert [(r["ticker"], r["filing_date"], r["rank"], r["early_rank"]) for r in both][-1] == ("UP4", "2026-12-01", None, 1)
    unchecked = both[1]
    assert unchecked["checks"]["independent_source"] is None and unchecked["failed"] == ["price_is_fresh"]


def test_best_20_ledger_records_a_stock_once_while_its_trade_is_open(tmp_path, monkeypatch):
    from insider import best, toplist
    monkeypatch.setattr(best, "LEDGER", tmp_path / "best.csv")
    monkeypatch.setattr(toplist, "cost_table", lambda: ([1e6], pd.Series({0: 0.02, 1: 0.004})))
    rows = best.mark(best.sources(best_rows(), "2026-12-04"), "2026-12-04")
    assert len(best.record(rows, "2026-12-03")) == 0
    out = best.record(rows, "2026-12-04")
    assert out["ticker"].tolist() == ["UPHOUSE", "UP4", "DOWN5"] and out["rank"].tolist() == [1, 2, 3] and out["cost"].tolist() == [0.004] * 3
    assert len(best.record(rows, "2026-12-07")) == 3
    t = pd.read_csv(best.LEDGER)
    t.loc[t["ticker"] == "UP4", ["entry_open", "net_vs_iwm"]] = [10.0, -0.02]
    t.to_csv(best.LEDGER, index=False)
    again = best.record(rows, "2026-12-08")
    assert again["ticker"].tolist() == ["UPHOUSE", "UP4", "DOWN5", "UP4"] and best.summary()["closed"] == 1
    early = best.record(rows, "2026-12-04", "early_rank", tmp_path / "early.csv")
    assert early["ticker"].tolist() == ["UP4", "DOWN5"] and early["rank"].tolist() == [1, 2] and best.summary(tmp_path / "early.csv")["recorded"] == 2


def test_month_end_lists_use_the_last_trading_day_of_each_month():
    from insider import best
    d = pd.bdate_range("2026-01-28", "2026-03-10")
    assert [x.strftime("%Y-%m-%d") for x in best.month_ends(d, "2026-01-01", "2026-02-28")] == ["2026-01-30", "2026-02-27"]


def test_best_20_check_falls_back_to_the_sec_filing_and_notes_fixed_price_blocks():
    from insider import best
    rows = best.mark(best.sources(best_rows(), "2026-12-04"), "2026-12-04")
    buys = pd.DataFrame(dict(ticker=["UP4", "UP4", "DOWN5"], filing_date=pd.to_datetime(["2026-11-20", "2026-11-20", "2026-12-01"]),
                             accession=["0001-26-000001", "0001-26-000002", "0001-26-000003"], code=["P"] * 3, price=[10.0, 10.0, 10.0],
                             shares=[100.0, 300.0, 50.0], value=[1000.0, 3000.0, 500.0], owner_name=["Ann Lee", "Bo Chen", "Cy Diaz"],
                             issuer_cik=["11", "11", "22"]))
    asked = []

    def reread(cik, acc):
        asked.append((cik, acc))
        n = {"0001-26-000002": 300, "0001-26-000003": 51}[acc]
        return f"<transactionCode>P</transactionCode><transactionShares><value>{n}</value></transactionShares>"

    res = {r["ticker"]: r for r in best.verify(rows, buys, [dict(accession="0001-26-000001")], "2026-12-04", reread) if r["rank"]}
    assert asked == [("11", "0001-26-000002"), ("22", "0001-26-000003")]
    assert res["UP4"]["ok"] and res["UP4"]["reread_from_sec"] is True and res["UP4"]["independent_found"] == 1
    assert "one price (10.00)" in res["UP4"]["note"] and res["DOWN5"]["note"] == "" and res["DOWN5"]["early_rank"] == 2
    assert res["DOWN5"]["reread_from_sec"] is False and res["DOWN5"]["failed"] == ["independent_source"]


def test_alert_carries_the_score_of_the_filing_and_obeys_the_minimum_score_rule():
    rows = pd.DataFrame([trade(), trade(shares=500.0, value=1000.0, owned_after=5500.0)])
    hist = pd.DataFrame([trade(accession="0000000001-26-000009", owner_cik="901", filing_date=pd.Timestamp("2026-11-20")),
                         trade(accession="0000000001-26-000008", owner_cik="902", filing_date=pd.Timestamp("2026-09-01"))])
    a = alerts.insider_items(rows, hist)[0]
    assert a["score"] == 3 and a["headline"].endswith(", score 3/5")
    assert "(first buy in 2 years, holding raised 10%+, 2+ insiders in 30 days)" in a["detail"]
    earlier = pd.concat([hist, pd.DataFrame([trade(accession="0000000001-25-000001", filing_date=pd.Timestamp("2025-06-01"))])])
    assert alerts.insider_items(rows, earlier)[0]["score"] == 2
    big = alerts.insider_items(pd.DataFrame([trade(shares=20000.0, value=40000.0, owned_after=900000.0, is_officer=False, is_ceo=False,
                                                   is_director=True, title="Director")]), hist.head(0))[0]
    assert big["score"] == 3 and "CFO or outside director" in big["detail"] and "$25k or more" in big["detail"]
    cfg = open_rules()
    cfg["watchlist"], cfg["insider"]["min_value"] = [], 0
    assert alerts.matches(a, cfg)
    cfg["insider"]["min_score"] = 4
    assert alerts.matches(a, cfg) is None


def test_price_band_lists_rank_only_stocks_closing_between_50_cents_and_10_dollars(tmp_path, monkeypatch):
    from insider import best, toplist
    rows = best.sources(best_rows().assign(last_px=[4.0, 10.0, 10.0, 0.4, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 0.4]), "2026-12-04")
    out = best.mark(rows, "2026-12-04")
    assert "px" not in out and out[out["best_rank"].notna()].sort_values("best_rank")["ticker"].tolist() == ["UPHOUSE", "UP4", "DOWN5"]
    assert out[out["best_low_rank"].notna()].sort_values("best_low_rank")["ticker"].tolist() == ["UP4", "DOWN5"]
    low = out[out["early_low_rank"].notna()].sort_values("early_low_rank")
    assert low["ticker"].tolist() == ["UP4", "DOWN5"] and low["score"].tolist() == [4, 5]
    px = rows.assign(px=rows["last_px"])
    assert best.ranked(px, "P above $10, then as G").empty and best.ranked(px, "R $0.50-$2, then as G").empty
    assert best.ranked(px, "S $2-$5, then as G")["ticker"].tolist() == ["OLD", "DOWN5"] and "UP4" in best.ranked(px, "T $5-$10, then as G")["ticker"].tolist()
    thin = px.assign(dv20=[3e5] * len(px))
    assert best.ranked(thin, best.LOW_BEST).empty and "DOWN5" in best.ranked(thin, "Q low-priced, $250k+ traded a day, then as G")["ticker"].tolist()
    for name in [x[2] for x in best.LISTS]:
        monkeypatch.setattr(best, name, tmp_path / (name + ".csv"))
    monkeypatch.setattr(toplist, "cost_table", lambda: ([1e6], pd.Series({0: 0.02, 1: 0.004})))
    best.record_all(out, "2026-12-04")
    assert pd.read_csv(best.LOW_BEST_LEDGER)["ticker"].tolist() == ["UP4", "DOWN5"] and len(pd.read_csv(best.LEDGER)) == 3
    assert {r["ticker"]: r["best_low_rank"] for r in best.verify(out, pd.DataFrame(columns=["ticker", "filing_date", "accession", "code", "price", "shares",
                                                                                              "value", "owner_name"])) if r["rank"]} == {"UP4": 1, "UPHOUSE": None, "DOWN5": 2}


def stake_index():
    rows = [("a1", "13D", "2020-03-02", "0000111", "TARGET CO"), ("a1", "13D", "2020-03-02", "999", "SOME FUND LP"),
            ("a7", "13D", "2020-03-05", "111", "TARGET CO"), ("a7", "13D", "2020-03-05", "222", "OTHER CO"),
            ("a2", "13G", "2020-03-03", "111", "TARGET CO"), ("a2", "13G", "2020-03-03", "555", "BIG MANAGER INC"),
            ("d9", "13D", "2020-03-03", "777", "NO TICKER CO"), ("d9", "13D", "2020-03-03", "555", "BIG MANAGER INC")]
    rows += [(f"g{i}", "13G", "2020-03-03", str(300 + i), "X") for i in range(20)] + [(f"g{i}", "13G", "2020-03-03", "555", "BIG MANAGER INC") for i in range(20)]
    return pd.DataFrame(rows, columns=["accession", "form", "filing_date", "cik", "name"])


def test_stake_index_lines_keep_first_filings_only_and_the_subject_is_never_the_fund_manager():
    from insider import stakes
    txt = ("SC 13D          TARGET CO                         111         2020-03-02  edgar/data/111/0001-20-000001.txt\n"
           "SC 13D/A        TARGET CO                         111         2020-03-02  edgar/data/111/0001-20-000002.txt\n"
           "SCHEDULE 13G    OTHER CO                          222         2025-02-14  edgar/data/222/0001-25-000003.txt\n"
           "4               TARGET CO                         111         2020-03-02  edgar/data/111/0001-20-000004.txt\n")
    assert stakes.parse_index(txt)[["accession", "form", "cik"]].values.tolist() == [["0001-20-000001", "13D", "111"], ["0001-25-000003", "13G", "222"]]
    assert list(stakes.quarters((2015, 3), (2016, 2))) == [(2015, 3), (2015, 4), (2016, 1), (2016, 2)]
    table = pd.DataFrame({"issuer_cik": ["111", "222", "555"], "ticker": ["TGT", "OTH", "BIG"], "month": pd.to_datetime(["2020-01-01", "2019-06-01", "2020-02-01"])})
    read = []
    out = stakes.resolve(stake_index(), table, lambda cik, acc: read.append(acc) or "<SUBJECT-COMPANY> x <CIK>0000000222 </SUBJECT-COMPANY>")
    assert out[["accession", "ticker", "filer", "header_read"]].values.tolist() == [["a1", "TGT", "SOME FUND LP", False], ["a7", "OTH", "TARGET CO", True],
                                                                                    ["a2", "TGT", "BIG MANAGER INC", False]]
    assert read == ["a7", "d9"] and "BIG" not in set(out["ticker"])
    old = stakes.nearest_ticker(pd.Series(["111"]), pd.Series(["2023-06-01"]), table)
    assert pd.isna(old[0])
    d = pd.DataFrame(dict(accession=list("abcdefg"), form=["13D"] * 7, filer_cik=["9"] * 6 + ["9;8"],
                          filing_date=pd.to_datetime(["2016-01-05", "2019-02-01", "2019-03-01", "2019-04-01", "2019-05-01", "2019-06-01", "2019-07-01"])))
    assert stakes.repeat_filers(d).reindex(list("abcdefg")).tolist() == [0, 0, 1, 2, 3, 4, 5]


def test_joint_events_fire_once_when_the_second_buyer_group_arrives():
    from insider import follow_study
    day = lambda *d: pd.to_datetime(list(d))
    ins = pd.DataFrame(dict(ticker=["AAA", "AAA", "AAA", "BBB", "CCC"], filing_date=day("2020-01-06", "2020-02-03", "2020-02-10", "2020-01-06", "2020-01-06")))
    d13 = pd.DataFrame(dict(ticker=["AAA", "BBB", "CCC"], filing_date=day("2020-01-20", "2020-06-01", "2020-01-06")))
    out = follow_study.joint(dict(insider=ins, d13=d13), 30)
    assert [(t, str(d.date())) for t, d in out.itertuples(index=False)] == [("AAA", "2020-01-20"), ("CCC", "2020-01-06")]
    assert len(follow_study.joint(dict(insider=ins, d13=d13), 10)) == 1
    st = pd.DataFrame(dict(subject_cik=["1", "1", "1", "2"], filing_date=day("2020-01-06", "2020-06-01", "2021-08-01", "2020-01-06")))
    assert [str(x.date()) for x in follow_study.first_in(st)["filing_date"]] == ["2020-01-06", "2021-08-01", "2020-01-06"]


def test_asap_entry_pays_the_ask_and_counts_sessions_from_the_last_regular_close():
    import types
    import numpy as np
    from insider import asap
    stamp = lambda s: pd.Timestamp(s)
    assert [asap.session(stamp(t)) for t in ("2024-05-02 09:30", "2024-05-02 15:59", "2024-05-02 16:00", "2024-05-02 08:00", "2024-05-02 21:00")] == [
        "regular", "regular", "after", "pre", "closed"]
    q = asap.pick([dict(t="2024-05-02T20:30:00Z", ap=0, bp=9.9), dict(t="2024-05-02T20:31:00Z", ap=10.5, bp=10.4, **{"as": 3})])
    assert (q["ask"], q["bid"], q["ask_size"]) == (10.5, 10.4, 3.0) and str(q["q_time"])[:16] == "2024-05-02 16:31" and asap.pick([dict(ap=1, bp=0)]) is None
    dates = pd.bdate_range("2024-05-01", periods=8)
    close = np.array([[10, 100], [10, 100], [10, 100], [11.5, 100], [12, 100], [12, 100], [12, 100], [12, 100]], dtype=float)
    opens = np.array([[10, 100], [10, 100], [10, 100], [11, 100], [12, 100], [12, 100], [12, 100], [12, 100]], dtype=float)
    p = types.SimpleNamespace(dates=dates, col={"XYZ": 0, "IWM": 1}, cf=close, crf=close, o=opens, seg_end=np.full(close.shape, 7))
    base = dict(ticker="XYZ", kind="insider", filing_date=stamp("2024-05-03"), col=0, ei=3, cost_q=0.01, ask=10.5, bid=10.4, ask_size=1.0, dv20=5e6)
    raw = pd.DataFrame([dict(base, accepted=stamp("2024-05-03 16:28"), q_time=stamp("2024-05-03 16:30")),
                        dict(base, accepted=stamp("2024-05-03 10:58"), q_time=stamp("2024-05-03 11:00")),
                        dict(base, accepted=stamp("2024-05-03 21:00"), q_time=stamp("2024-05-06 04:05")),
                        dict(base, accepted=pd.NaT, q_time=pd.NaT, ask=np.nan)])
    x = asap.returns(raw, p)
    assert x["sess"].tolist() == ["after", "regular", "pre"] and x["pub"].tolist() == ["after", "regular", "closed"] and x["ref"].tolist() == [2, 1, 2]
    assert x["x0"].iloc[0] == pytest.approx(11 / 10.5 - 1 - 0.0055) and pd.isna(x["x0"].iloc[1]) and x["x0"].iloc[2] == pytest.approx(11 / 10.5 - 1 - 0.0055)
    assert x["x1"].tolist() == pytest.approx([11.5 / 10.5 - 1 - 0.0055, 10 / 10.5 - 1 - 0.0055, 11.5 / 10.5 - 1 - 0.0055])
    assert x["b1"].iloc[0] == pytest.approx(11.5 / 11 - 1 - 0.01) and x["jump"].iloc[0] == pytest.approx(0.05) and x["spread"].iloc[0] == pytest.approx(0.1 / 10.45)
    wide = pd.concat([x.assign(spread=0.2)] * 20, ignore_index=True)
    assert asap.grade(wide)["n_hold"].fillna(0).sum() == 0


def test_5x_needs_five_closes_in_a_row_and_a_one_day_triple_ends_the_path():
    import types

    import numpy as np

    from insider import multibagger as mb
    f = mb.forward(np.array([1.0, 6.0, 1.0, 5.0, 5.0, 5.5, 5.0, 5.0, 1.0, 1.0]), 10)
    assert f[0] == 5.0 and f[3] == 5.0 and f[4] == 1.0 and np.isnan(f[6])
    c = np.array([[1.0, 1.0], [1.0, 1.1], [4.0, 1.2], [4.0, 1.3], [4.0, 1.4], [4.0, 1.5]], dtype=np.float32)
    dv = np.array([[2e5, 2e5]] * 3 + [[5e6, 2e5]] * 3)
    p = types.SimpleNamespace(c=c, cf=c, dv20=dv, seg_end=np.full(c.shape, 5))
    seg = mb.segments(p)
    assert seg[:, 0].tolist() == [1, 1, 5, 5, 5, 5] and seg[:, 1].tolist() == [5] * 6
    assert mb.segments(p, keep_spikes=True)[:, 0].tolist() == [5] * 6
    pk = mb.peaks(p, seg, hs=(4,))[4]
    assert np.isnan(pk[0, 0]) and np.isnan(pk[2, 0]) and abs(pk[0, 1] - 1.1) < 1e-6
    s = mb.path_stats(np.array([2.0] * 8), np.array([2.0, 4.0, 10.0, 10.0, 11.0, 12.0, 10.0, 3.0]))
    assert s["peak"] == 5.0 and s["multiple"] == 1.5 and s["days"] == 8 and not s["closed"]
    s = mb.path_stats(np.array([2.0] * 4), np.array([2.0, 2.2, 8.0, 9.0]))
    assert s["days"] == 2 and abs(s["multiple"] - 1.1) < 1e-9 and s["closed"] and np.isnan(s["peak"])


def test_5_10x_list_follows_the_tested_profile_and_its_ledger_tracks_the_peak(tmp_path):
    import numpy as np

    from insider import multibagger as mb
    rows = pd.DataFrame(dict(
        ticker=["RUN", "RUN", "FLAT", "DEAR", "THIN", "FUND", "FAKE", "OLD", "BADPX", "NEW"],
        filing_date=pd.to_datetime(["2026-12-01", "2026-11-20", "2026-12-02", "2026-12-02", "2026-12-02", "2026-12-02", "2026-12-02", "2026-10-20",
                                    "2026-12-02", "2026-12-03"]),
        last_px=[2.0, 2.0, 2.0, 7.0, 2.0, 2.0, 2.0, 2.0, 2.0, 0.6], pre63=[0.5, 0.5, 0.1, 0.9, 0.9, 0.9, 9.0, 0.9, 0.9, 0.31],
        dv20=[5e5, 5e5, 5e5, 5e5, 5e4, 5e5, 5e5, 5e5, 5e5, 2e5], jump63=[1.2, 1.2, 1.1, 1.1, 1.1, 1.1, 10.0, 1.1, 1.1, 1.3],
        price_check=[True] * 8 + [False, True], only_10pct=[False] * 5 + [True] + [False] * 4, score=[3, 4, 5, 5, 5, 5, 5, 5, 5, 1],
        value_mkt=[1e5] * 10, trend=["up"] * 10, last_date="2026-12-04"))
    out = mb.mark(rows, "2026-12-04", rule="M10")
    got = out[out["x5_rank"].notna()].sort_values("x5_rank")
    assert got["ticker"].tolist() == ["NEW", "RUN"] and got["filing_date"].iloc[1] == pd.Timestamp("2026-12-01")
    assert mb.mark(rows, "2026-12-04", rule="M4")["x5_rank"].isna().all()
    assert mb.mark(rows, "2026-12-04", rule="M13")["x5_rank"].notna().sum() == 3
    path = tmp_path / "x5.csv"
    assert len(mb.record(out, "2026-12-04", path)) == 2 and len(mb.record(out, "2026-12-05", path)) == 2
    assert pd.read_csv(path)["last_date"].isna().all()
    assert len(mb.record(out, "2026-12-01", tmp_path / "early.csv")) == 0
    days = pd.bdate_range("2026-12-04", periods=9)
    bars = pd.concat([
        pd.DataFrame(dict(symbol="RUN", date=days, open=2.0, high=0.0, low=0.0, close=[2.0, 2.0, 4.0, 10.0, 10.0, 11.0, 12.0, 10.0, 6.0], volume=1, vwap=0.0)),
        pd.DataFrame(dict(symbol="NEW", date=days, open=1.0, high=0.0, low=0.0, close=[1.0, 0.9, 0.8, 0.7, 0.6, 0.5, 0.45, 0.4, 0.4], volume=1, vwap=0.0))])
    t = mb.grade_ledger(path, bars).set_index("ticker")
    assert t.at["RUN", "entry_date"] == "2026-12-07" and t.at["RUN", "entry_open"] == 2.0 and t.at["RUN", "peak"] == 5.0 and t.at["RUN", "multiple"] == 3.0
    assert t.at["RUN", "days"] == 8 and not t.at["RUN", "closed"] and abs(t.at["NEW", "multiple"] - 0.4) < 1e-9
    assert mb.summary(path) == dict(recorded=2, entered=2, closed=0, x2=1, x5=1, x10=0, half=1, median=mb.summary(path)["median"])
    assert abs(mb.summary(path)["median"] - 0.7) < 1e-9
    ev = pd.DataFrame(dict(ticker=["A", "A", "B", "C"], entry_date=pd.to_datetime(["2020-01-02", "2020-03-02", "2020-05-01", "2021-01-04"]),
                           peak504=[6.0, 5.5, 1.2, 2.0]))
    assert mb.by_year(ev) == [dict(year=2020, n=3, stocks=2, x5=2 / 3, won5=1), dict(year=2021, n=1, stocks=1, x5=0.0, won5=0)]


def test_fresh_list_is_newest_first_and_leaves_out_what_already_ran(tmp_path, monkeypatch):
    from insider import best, toplist
    base = best_rows()
    n = len(base)
    rows = best.sources(base.assign(pre63=[0.0] * n), "2026-12-04")
    out = best.mark(rows, "2026-12-04")
    early = out[out["early_rank"].notna()]
    fresh = out[out["fresh_rank"].notna()].sort_values("fresh_rank")
    assert set(fresh["ticker"]) == set(early["ticker"]) and len(fresh) > 1
    assert fresh["filing_date"].astype(str).tolist() == sorted(fresh["filing_date"].astype(str), reverse=True)
    later = base.assign(pre63=[0.0] * n)
    later.loc[1, "filing_date"] = pd.Timestamp("2026-12-03")
    newest = best.mark(best.sources(later, "2026-12-04"), "2026-12-04")
    assert newest[newest["fresh_rank"].notna()].sort_values("fresh_rank")["ticker"].tolist() == ["UP4", "DOWN5"]
    assert newest[newest["early_rank"].notna()].sort_values("early_rank")["ticker"].tolist() == ["UP4", "DOWN5"] and fresh["ticker"].tolist() == ["DOWN5", "UP4"]
    first = fresh["ticker"].iloc[0]
    ran = best.mark(best.sources(base.assign(pre63=[0.31 if t == first else 0.29 for t in base["ticker"]]), "2026-12-04"), "2026-12-04")
    assert first not in ran.loc[ran["fresh_rank"].notna(), "ticker"].tolist() and first in ran.loc[ran["early_rank"].notna(), "ticker"].tolist()
    assert ran["fresh_rank"].notna().sum() == len(fresh) - 1
    assert best.mark(best.sources(base, "2026-12-04"), "2026-12-04")["fresh_rank"].notna().sum() == 0
    px = rows.assign(px=rows["last_px"] if "last_px" in rows else 20.0)
    assert best.ranked(px, best.PUMPED).empty
    assert best.ranked(px.assign(pre63=0.5), best.PUMPED)["ticker"].tolist() == best.ranked(px, best.FRESH)["ticker"].tolist()
    for name in [x[2] for x in best.LISTS]:
        monkeypatch.setattr(best, name, tmp_path / (name + ".csv"))
    monkeypatch.setattr(toplist, "cost_table", lambda: ([1e6], pd.Series({0: 0.02, 1: 0.004})))
    best.record_all(out, "2026-12-04")
    assert pd.read_csv(best.FRESH_LEDGER)["ticker"].tolist() == fresh["ticker"].tolist()


def test_default_alert_rules_are_score_4_officer_or_director_and_watchlist_only_for_13d_and_house():
    cfg = json.loads(json.dumps(alerts.DEFAULT))
    cfg["watchlist"] = []
    assert cfg["insider"]["min_score"] == 4 and not cfg["congress"]["on"] and not cfg["activist"]["on"]
    hist = pd.DataFrame([trade(accession="0000000001-26-000009", owner_cik="901", filing_date=pd.Timestamp("2026-11-20"))]).head(0)
    strong = dict(shares=20000.0, value=40000.0, owned_after=30000.0)
    director = alerts.insider_items(pd.DataFrame([trade(is_officer=False, is_ceo=False, is_director=True, title="Director", **strong)]), hist)[0]
    assert director["score"] == 4 and alerts.matches(director, cfg) == "insider buy: score 4+, $25,000+, by CEO / CFO / director / officer, no stock split since 2016"
    holder = alerts.insider_items(pd.DataFrame([trade(is_officer=False, is_ceo=False, is_10pct=True, title="", **strong)]), hist)[0]
    assert holder["score"] >= 3 and alerts.matches(holder, cfg) is None
    weak = alerts.insider_items(pd.DataFrame([trade(shares=20000.0, value=40000.0, owned_after=900000.0)]), hist)[0]
    assert weak["score"] < 4 and alerts.matches(weak, cfg) is None
    cfg["watchlist"] = ["EXM"]
    assert alerts.matches(weak, cfg) == "watchlist"
    assert alerts.insider_rule(dict(min_score=0, min_value=0, roles=[])) == "insider buy"


def test_logged_alerts_are_marked_against_the_rules_as_they_are_now(tmp_path, monkeypatch):
    from insider import store
    monkeypatch.setattr(alerts, "LOG", tmp_path / "alerts_log.csv")
    monkeypatch.setattr(alerts, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(alerts, "CONFIG", tmp_path / "alerts.json")
    today = pd.Timestamp.today().normalize()
    strong = trade(filing_date=today, accepted=today + pd.Timedelta(hours=16), trans_date=today, shares=20000.0, value=40000.0, owned_after=30000.0,
                   is_officer=False, is_ceo=False, is_director=True, title="Director")
    weak = trade(filing_date=today, accepted=today + pd.Timedelta(hours=16), trans_date=today, accession="0000000001-26-000002", ticker="WEAK",
                 owned_after=900000.0)
    p = pd.DataFrame([strong, weak])
    monkeypatch.setattr(store, "purchases", lambda: p)
    monkeypatch.setattr(congress, "load", lambda: pd.DataFrame())
    monkeypatch.setattr(activist, "load", lambda: pd.DataFrame())
    e = alerts.Engine()
    assert e.consider(alerts.insider_items(p, p), open_rules() | {"watchlist": []}, False) == 0
    loose = open_rules()
    loose["insider"]["min_value"], loose["watchlist"] = 0, []
    assert e.consider(alerts.insider_items(p, p), loose, False) == 2
    marks = {r["ticker"]: r["match"] for r in e.recent_marked()}
    assert marks == {"EXM": True, "WEAK": False}


def test_insiders_price_band_uses_the_last_30_days_and_only_recent_buying():
    T = pd.Timestamp
    z = web.entry_zone([2.0, 2.2, 1.0], [100, 100, 50], [T("2026-12-01"), T("2026-12-02"), T("2026-09-01")], ["a", "b", "a"], 1.9, today="2026-12-05")
    assert (z["lo"], z["hi"], z["insiders"], z["trades"], z["state"], z["start"], z["newest"]) == (2.0, 2.2, 2, 2, "under", "2026-12-01", "2026-12-02")
    assert z["avg"] == pytest.approx(2.1) and z["gap"] == pytest.approx(1.9 / 2.1 - 1)
    assert web.entry_zone([2.0, 2.2], [100, 100], [T("2026-12-01"), T("2026-12-02")], ["a", "b"], 2.1, today="2026-12-05")["state"] == "inside"
    assert web.entry_zone([2.0], [100], [T("2026-12-01")], ["a"], 2.4, today="2026-12-05")["state"] == "over"
    assert web.entry_zone([2.0], [100], [T("2026-09-01")], ["a"], 1.9, today="2026-12-05") is None
    assert web.entry_zone([2.0], [100], [T("2026-12-01")], ["a"], 9.0, today="2026-12-05") is None
    assert web.entry_zone([], [], [], [], 2.0) is None


def test_list_refresh_runs_once_per_weekday_slot_and_catches_up_after_a_missed_one(monkeypatch):
    T, slots = pd.Timestamp, ["08:30", "18:30"]
    assert web.last_slot(T("2026-12-05 19:50"), slots) == T("2026-12-04 18:30") and web.next_slot(T("2026-12-05 19:50"), slots) == T("2026-12-07 08:30")
    assert web.last_slot(T("2026-12-07 08:29"), slots) == T("2026-12-04 18:30") and web.next_slot(T("2026-12-07 08:31"), slots) == T("2026-12-07 18:30")
    assert web.auto_due(T("2026-12-07 09:00"), T("2026-12-05 16:42"), slots) == T("2026-12-07 08:30")
    assert web.auto_due(T("2026-12-07 09:00"), T("2026-12-07 08:33"), slots) is None
    assert web.auto_due(T("2026-12-07 09:00"), T("2026-12-05 16:42"), slots, tried=T("2026-12-07 08:30")) is None
    assert web.auto_due(T("2026-12-06 12:00"), T("2026-12-04 17:00"), slots) == T("2026-12-04 18:30")
    assert web.auto_due(T("2026-12-07 09:00"), None, slots) == T("2026-12-07 08:30")
    assert web.last_slot(T("2026-12-07 09:00"), ["bad", "25:00"]) is None and web.auto_due(T("2026-12-07 09:00"), None, []) is None
    opened = []
    monkeypatch.setattr(web, "answers", lambda url: True)
    monkeypatch.setattr(web.webbrowser, "open", opened.append)
    monkeypatch.setattr(web, "make_server", lambda *a: pytest.fail("a second server was started"))
    web.serve(8765, True, True)
    assert opened == ["http://127.0.0.1:8765/"]
    monkeypatch.undo()
    assert web.answers("http://127.0.0.1:9/") is False


def split_table(**rows):
    from insider import splits
    return pd.DataFrame({k: splits.summary(v) for k, v in rows.items()}, index=splits.COLS).T


def test_split_detector_names_forward_and_reverse_splits_and_ignores_small_steps():
    from insider import splits
    days = pd.to_datetime(["2020-01-31", "2020-02-28", "2020-03-31", "2020-04-30"])
    fwd = splits.events(days, [400.0, 420.0, 110.0, 100.0], [100.0, 105.0, 110.0, 100.0])
    assert [(e["date"], e["kind"], e["text"]) for e in fwd] == [("2020-03-31", "forward", "4-for-1 split")] and abs(fwd[0]["factor"] - 4) < 1e-9
    rev = splits.events(days, [1.0, 0.8, 9.0, 10.0], [10.0, 8.0, 9.0, 10.0])
    assert [(e["date"], e["kind"], e["text"]) for e in rev] == [("2020-03-31", "reverse", "1-for-10 reverse split")]
    assert splits.events(days, [10.0, 11.0, 12.0, 13.0], [10.0, 11.0, 12.0, 13.0]) == []
    assert splits.events(days, [10.5, 10.5, 10.0, 10.0], [10.0, 10.0, 10.0, 10.0]) == []
    assert splits.events(days[:1], [10.0], [5.0]) == []
    assert splits.events(days, [3.0, 3.0, 2.0, 2.0], [2.0, 2.0, 2.0, 2.0])[0]["text"] == "1.5-for-1 split"
    assert splits.summary([]) == dict(split_n=0, split_last="", split_text="")
    assert splits.summary(rev) == dict(split_n=1, split_last="2020-03", split_text="1-for-10 reverse split in 2020-03")
    assert splits.summary(fwd + rev)["split_text"] == "1-for-10 reverse split in 2020-03 (2 splits since 2016)"
    raw = pd.DataFrame(dict(symbol=["A"] * 4 + ["B"] * 4, date=list(days) * 2, close=[400.0, 420.0, 110.0, 100.0, 5.0, 6.0, 7.0, 8.0]))
    adj = pd.DataFrame(dict(symbol=["A"] * 4 + ["B"] * 4, date=list(days) * 2, close=[100.0, 105.0, 110.0, 100.0, 5.0, 6.0, 7.0, 8.0]))
    t = splits.table(raw, adj)
    assert t.at["A", "split_n"] == 1 and t.at["B", "split_n"] == 0 and t.at["A", "split_text"] == "4-for-1 split in 2020-03"
    assert splits.had(t).to_dict() == {"A": True, "B": False}
    assert not splits.had(pd.DataFrame(dict(ticker=["A", "B"]))).any()
    assert splits.had(pd.DataFrame(dict(split_n=[None, 2, 0]))).tolist() == [False, True, False]


def test_split_history_counts_only_splits_before_the_entry_inside_the_lookback_and_the_same_listing():
    import numpy as np

    from insider import splits
    n = 60
    c = np.full((n, 4), 10.0, dtype=np.float32)
    cr = np.full((n, 4), 10.0, dtype=np.float32)
    cr[:5, 0] = 1.0
    cr[:3, 1] = 40.0
    cr[:5, 2] = 1.0
    c[10:40, 2] = cr[10:40, 2] = 0.0
    cr[40:, 2] = 30.0
    H = splits.History(c, cr)
    assert not H.had([5], [0])[0] and H.had([6], [0])[0]
    assert H.had([6], [0], "reverse")[0] and not H.had([6], [0], "forward")[0]
    assert H.had([4], [1], "forward")[0] and not H.had([4], [1], "reverse")[0] and not H.had([3], [1])[0]
    assert H.had([50], [0], "any", None)[0] and not H.had([50], [0], "any", 20)[0] and H.had([20], [0], "any", 20)[0]
    assert H.had([9], [2])[0] and not H.had([45], [2])[0] and not H.had([59], [2])[0]
    assert not H.had([59], [3])[0]
    assert H.count([59, 59, 59, 59], [0, 1, 2, 3], "any").tolist() == [1, 1, 0, 0]


def test_lists_leave_out_stocks_that_had_a_split_and_the_plain_ranking_does_not():
    from insider import best
    from insider import multibagger as mb
    base = best_rows()
    rows = best.sources(base.assign(pre63=[0.0] * len(base)), "2026-12-04")
    plain = best.mark(rows, "2026-12-04")
    assert {"DOWN5", "UP4"} <= set(plain.loc[plain["fresh_rank"].notna(), "ticker"]) and "UP4" in set(plain.loc[plain["best_rank"].notna(), "ticker"])
    marked = best.mark(rows.assign(split_n=[1 if t == "UP4" else 0 for t in rows["ticker"]]), "2026-12-04")
    for col in ("fresh_rank", "best_rank", "early_rank"):
        assert "UP4" not in set(marked.loc[marked[col].notna(), "ticker"])
        assert set(marked.loc[marked[col].notna(), "ticker"]) == set(plain.loc[plain[col].notna(), "ticker"]) - {"UP4"}
    split = rows.assign(split_n=[1 if t == "UP4" else 0 for t in rows["ticker"]])
    assert "UP4" in best.ranked(split, best.SHOWN)["ticker"].tolist() and "UP4" not in best.ranked(split, best.SHOWN, True)["ticker"].tolist()
    x = pd.DataFrame(dict(
        ticker=["RUN", "NEW"], filing_date=pd.to_datetime(["2026-12-01", "2026-12-03"]), last_px=[2.0, 0.6], pre63=[0.5, 0.31], dv20=[5e5, 2e5],
        jump63=[1.2, 1.3], price_check=[True, True], only_10pct=[False, False], score=[3, 1], value_mkt=[1e5, 1e5], trend=["up", "up"],
        last_date="2026-12-04", any_officer=[True, True], any_director=[False, False]))
    got = mb.mark(x, "2026-12-04", rule="M10")
    both = got.loc[got["x5_rank"].notna(), "ticker"].tolist()
    one = mb.mark(x.assign(split_n=[1, 0]), "2026-12-04", rule="M10")
    assert sorted(both) == ["NEW", "RUN"] and one.loc[one["x5_rank"].notna(), "ticker"].tolist() == ["NEW"]


def test_alerts_skip_split_stocks_unless_watched_and_never_block_on_a_data_error(tmp_path, monkeypatch):
    from insider import splits
    cfg = open_rules()
    assert alerts.DEFAULT["insider"]["no_splits"] is True and cfg["insider"]["no_splits"] is True
    a = dict(source="insider", ticker="EXM", id="1")
    b = dict(source="insider", ticker="OK", id="2")
    h = dict(source="congress", ticker="EXM", id="3")
    pairs = [(a, "insider buy"), (b, "insider buy"), (h, "House"), (dict(a, id="4"), "watchlist")]
    t = split_table(EXM=[dict(date="2024-05-01", kind="reverse", factor=10.0, text="1-for-10 reverse split")], OK=[])
    assert [it["id"] for it, _ in alerts.split_free(pairs, cfg, t)] == ["2", "3", "4"]
    off = open_rules()
    off["insider"]["no_splits"] = False
    assert alerts.split_free(pairs, off, t) == pairs
    assert "no stock split since 2016" in alerts.insider_rule(cfg["insider"]) and "split" not in alerts.insider_rule(off["insider"])

    def broken(tickers, end=None):
        raise SystemExit("no key")
    monkeypatch.setattr(splits, "cached", broken)
    assert alerts.split_free(pairs, cfg) == pairs
    monkeypatch.setattr(splits, "cached", lambda tickers, end=None: t.reindex(sorted(set(tickers))))
    monkeypatch.setattr(alerts, "LOG", tmp_path / "alerts_log.csv")
    monkeypatch.setattr(alerts, "STATE", tmp_path / "state.json")
    cfg["insider"]["min_value"] = 0
    it = alerts.insider_items(pd.DataFrame([trade()]), pd.DataFrame([trade()]))
    assert it[0]["ticker"] == "EXM" and alerts.Engine().consider(it, cfg, False) == 0
    assert alerts.Engine().consider(it, cfg | {"watchlist": ["EXM"]}, False) == 1


def test_split_lookup_asks_once_a_day_per_ticker(monkeypatch):
    from insider import splits
    calls = []

    def live(tickers, end=None):
        calls.append(list(tickers))
        return split_table(**{s: ([dict(date="2021-07-01", kind="forward", factor=4.0, text="4-for-1 split")] if s == "AA" else []) for s in tickers if s != "GONE"})
    monkeypatch.setattr(splits, "live", live)
    monkeypatch.setattr(splits, "_memo", {})
    t = REAL_CACHED(["BB", "AA", "GONE"])
    assert t.index.tolist() == ["AA", "BB", "GONE"] and t["split_n"].tolist() == [1, 0, 0]
    assert REAL_CACHED(["AA", "CC"]).index.tolist() == ["AA", "CC"] and calls == [["AA", "BB", "GONE"], ["CC"]]
    assert REAL_CACHED([]).empty and len(calls) == 2


def test_low_days_use_only_the_past_and_a_bounce_fires_once_per_low():
    import numpy as np

    from insider import rebound as rb
    x = np.array([5.0, 4.0, 6.0, 3.0, 7.0])
    assert rb.low_index(x, None, 1).tolist() == [0, 1, 1, 3, 3]
    assert rb.low_index(x, None, 3).tolist() == [-1, -1, -1, 3, 3]
    assert rb.low_index(x, 2, 2).tolist() == [-1, 1, 1, 3, 3]
    cond = np.array([False, False, True, True, False, True])
    assert rb.first_in_episode(cond, np.array([0, 0, 0, 0, 4, 4])).tolist() == [False, False, True, False, False, True]
    assert rb.spaced([0, 50, 126, 130, 260]) == [0, 126, 260]
    x = np.concatenate([np.full(260, 100.0), [5.0, 5.5, 6.6, 7.6, 10.5, 10.6]])
    nan = np.full(len(x), np.nan)
    ev = rb.segment_events(x, {"D": nan, "E": nan}, np.zeros(len(x), dtype=bool))
    got = {(k, name): (t, li, low) for k, name, t, li, low, *_ in ev}
    assert got == {("B", "all-time"): (262, 260, 5.0), ("C", "all-time"): (263, 260, 5.0), ("F", "all-time"): (264, 260, 5.0),
                   ("B", "1-year"): (262, 260, 5.0), ("C", "1-year"): (263, 260, 5.0), ("F", "1-year"): (264, 260, 5.0)}
    k, name, t, li, low, depth, fall, capit, high = ev[0]
    assert abs(depth + 0.95) < 1e-9 and fall == 1 and abs(capit + 0.95) < 1e-9 and high == 100.0
    ends = np.zeros(len(x), dtype=bool)
    ends[[261, 265]] = True
    near = [(k, name, t) for k, name, t, *_ in rb.segment_events(x, {"D": nan, "E": nan}, ends) if k == "A" and name == "all-time"]
    assert near == [("A", "all-time", 261)]
    avg = np.full(len(x), 6.0)
    d = [(k, t) for k, name, t, *_ in rb.segment_events(x, {"D": avg, "E": nan}, np.zeros(len(x), dtype=bool)) if name == "all-time" and k == "D"]
    assert d == [("D", 262)]


def test_a_set_finds_5x_only_above_every_bar_in_both_windows():
    from insider import rebound as rb
    base = dict(x5_prim=0.06, x5_hold=0.04)
    good = dict(n_prim=400, n_hold=300, x5_prim=0.13, x5_hold=0.09, band_prim=0.08, band_hold=0.06)
    assert rb.judge(good, base) == dict(finds_5x=True, basket_passes=False)
    assert not rb.judge(dict(good, n_hold=299), base)["finds_5x"]
    assert not rb.judge(dict(good, x5_hold=0.079), base)["finds_5x"]
    assert not rb.judge(dict(good, band_hold=0.061), base)["finds_5x"]
    assert not rb.judge(dict(good, band_prim=None), base)["finds_5x"]
    basket = dict(good, t_prim=3.1, t_hold=3.0, basket_prim=0.1, basket_hold=0.05, t5_prim=2.0, t5_hold=2.2)
    assert rb.judge(basket, base)["basket_passes"] and not rb.judge(dict(basket, t5_hold=1.9), base)["basket_passes"]
    assert rb.combo_label("R7").endswith("first close 30%+ above the low within 21 bars, fell 50%+ in the last 63 bars")


def test_best_20_on_the_page_keeps_the_best_order_and_drops_what_ran_up(tmp_path, monkeypatch):
    from insider import best, toplist
    base = best_rows()
    n = len(base)
    rows = best.sources(base.assign(pre63=[0.0] * n, last_px=[20.0] * n), "2026-12-04")
    out = best.mark(rows, "2026-12-04")
    calm = out[out["calm_rank"].notna()].sort_values("calm_rank")["ticker"].tolist()
    old = out[out["best_rank"].notna()].sort_values("best_rank")["ticker"].tolist()
    fresh = set(out.loc[out["fresh_rank"].notna(), "ticker"])
    assert set(calm) == fresh and calm == [t for t in old if t in fresh] and len(old) > len(calm) > 1
    assert out["calm_low_rank"].isna().all()
    cheap = best.mark(best.sources(base.assign(pre63=[0.0] * n, last_px=[4.0] * n), "2026-12-04"), "2026-12-04")
    assert cheap[cheap["calm_low_rank"].notna()].sort_values("calm_low_rank")["ticker"].tolist() == calm
    ran = best.mark(best.sources(base.assign(pre63=[0.31 if t == calm[0] else 0.0 for t in base["ticker"]], last_px=[20.0] * n), "2026-12-04"), "2026-12-04")
    assert calm[0] not in set(ran.loc[ran["calm_rank"].notna(), "ticker"]) and calm[0] in set(ran.loc[ran["best_rank"].notna(), "ticker"])
    assert best.GATES["1"](pd.DataFrame(dict(px_vs_insider=[0.0, 0.0, 0.2], pre63=[0.1, 0.1, 0.1], px=[4.0, 12.0, 4.0]))).tolist() == [True, False, False]
    assert ("calm_rank", "CALM", "CALM_LEDGER") in best.LISTS and best.ORDERS[best.CALM] == best.ORDERS[best.SHOWN] == best.ORDERS[best.LOW_CALM]


def test_page_lists_leave_out_stocks_near_their_high_or_with_low_volatility():
    import numpy as np

    from insider import best, movers
    flat = np.full(300, 10.0)
    assert movers.shape(flat) == dict(off_high=0.0, vol63=0.0)
    fell = np.concatenate([np.full(200, 20.0), np.full(100, 10.0)])
    assert abs(movers.shape(fell)["off_high"] + 0.5) < 1e-12
    wild = 10.0 * np.exp(np.cumsum(np.tile([0.05, -0.05], 150)))
    assert abs(movers.shape(wild)["vol63"] - 0.05 * np.sqrt(252)) < 0.02
    assert np.isnan(movers.shape(np.full(20, 5.0))["vol63"]) and np.isnan(movers.shape([5.0])["off_high"])
    d = pd.DataFrame(dict(off_high=[-0.5, -0.1, -0.5, None, -0.2], vol63=[0.8, 0.8, 0.3, 0.8, 0.4]))
    assert movers.wanted(d).tolist() == [True, False, False, False, True] and movers.wanted(d[["vol63"]]).all()
    base = best_rows()
    n = len(base)
    rows = best.sources(base.assign(pre63=[0.0] * n, last_px=[4.0] * n, off_high=[-0.5] * n, vol63=[0.8] * n), "2026-12-04")
    full = best.mark(rows, "2026-12-04")
    calm = full[full["calm_rank"].notna()].sort_values("calm_rank")["ticker"].tolist()
    assert len(calm) > 1 and set(calm) == set(full.loc[full["fresh_rank"].notna(), "ticker"]) == set(full.loc[full["calm_low_rank"].notna(), "ticker"])
    for change in (dict(off_high=-0.1), dict(vol63=0.2)):
        r = rows.copy()
        for k, v in change.items():
            r.loc[r["ticker"] == calm[0], k] = v
        out = best.mark(r, "2026-12-04")
        for col in best.PAGE:
            assert calm[0] not in set(out.loc[out[col].notna(), "ticker"]) and len(out[out[col].notna()]) == len(calm) - 1
        assert calm[0] in set(out.loc[out["best_rank"].notna(), "ticker"]) and calm[0] in set(out.loc[out["early_rank"].notna(), "ticker"])
    assert movers.GATES["HV"][1](d).fillna(False).tolist() == movers.wanted(d).tolist()


def test_all_time_high_and_low_join_older_history_and_reject_a_mismatch(monkeypatch):
    import numpy as np
    from insider import alltime
    days = pd.bdate_range("2016-01-04", periods=300)
    px = np.linspace(10, 20, 300)
    own = pd.DataFrame(dict(date=days, open=px, high=px * 1.02, low=px * 0.98, close=px, volume=1000.0))
    older = pd.bdate_range("2010-01-04", periods=200)
    opx = np.linspace(40, 3, 200)
    old = pd.concat([pd.DataFrame(dict(date=older, open=opx, high=opx * 1.01, low=opx * 0.99, close=opx)),
                     pd.DataFrame(dict(date=days, open=px, high=px * 1.02, low=px * 0.98, close=px * 1.01))], ignore_index=True)
    old.loc[5, "high"] = 5000.0
    old.loc[150, "low"] = 0.001
    c = alltime.clean(old)
    assert c["high"].max() < 41 and c["low"].min() > 2.9
    alone = alltime.extremes(own)
    assert alone["full"] is False and alone["since"] == "2016-01-04" and abs(alone["high"] - 20.4) < 1e-9 and abs(alone["low"] - 9.8) < 1e-9
    assert alone["near"] == "high" and alone["high_date"] == days[-1].strftime("%Y-%m-%d")
    rec = alltime.summarize(c, own)
    assert rec["first"] == "2010-01-04" and rec["cut"] == "2016-01-04" and abs(rec["high"] - 40.4) < 1e-9 and abs(rec["low"] - 2.97) < 1e-9
    both = alltime.extremes(own, rec)
    assert both["full"] is True and both["since"] == "2010-01-04" and abs(both["high"] - 40.4) < 1e-9 and both["high_date"] == "2010-01-04"
    assert abs(both["low"] - 2.97) < 1e-9 and both["near"] == "" and abs(both["off_high"] - (20 / 40.4 - 1)) < 1e-9
    wrong = c.assign(close=c["close"] * 4)
    assert alltime.summarize(wrong, own) is None
    assert alltime.summarize(c[c["date"] < "2016-01-01"], own) is None
    assert alltime.get("ZZZZ", own)["full"] is False
    monkeypatch.setattr(alltime, "fetch", lambda t: old)
    alltime._fail.clear()
    got = alltime.get("ZZZZ", own)
    assert got["full"] is True and abs(got["high"] - 40.4) < 1e-9
    monkeypatch.setattr(alltime, "fetch", lambda t: 1 / 0)
    assert alltime.get("ZZZZ", own)["full"] is True
    split = own.assign(close=own["close"] / 10, high=own["high"] / 10, low=own["low"] / 10)
    assert alltime.get("ZZZZ", split)["full"] is False


def test_short_interest_counts_only_after_publication_and_drops_bad_share_counts():
    import numpy as np
    from insider import shorts
    quoted = '"accountingYearMonthNumber"|"symbolCode"|"issueName"|"currentShortPositionQuantity"|"averageDailyVolumeQuantity"|"daysToCoverQuantity"|"settlementDate"\n' \
             '"20240115"|"AAA"|"Alpha "Best" Corp"|"1000"|"200"|"5.00"|"2024-01-15"\n'
    plain = 'accountingYearMonthNumber|symbolCode|issueName|currentShortPositionQuantity|averageDailyVolumeQuantity|daysToCoverQuantity|settlementDate\n' \
            '20240115|AAA|Alpha "Best Corp|1000|200|5.00|2024-01-15\n20240115|BBB|Beta|x|1|1|2024-01-15\n'
    for text in (quoted, plain):
        t = shorts.parse(text.encode())
        assert t.to_dict("records") == [dict(symbol="AAA", settle=pd.Timestamp("2024-01-15"), short=1000.0, adv=200, dtc=5.0)]
    days = pd.to_datetime(["2023-12-15", "2023-12-29", "2024-01-15", "2024-01-31"])
    si = pd.DataFrame(dict(symbol="AAA", settle=days, short=[500e3, 800e3, 1000e3, 1200e3], adv=200.0, dtc=[2.5, 4.0, 5.0, 6.0]))
    si = pd.concat([si, pd.DataFrame(dict(symbol="BIG", settle=days[2:3], short=[9000e3], adv=1.0, dtc=[9.0]))], ignore_index=True)
    sh = pd.DataFrame(dict(cik=[1, 1, 2], end=pd.to_datetime(["2023-10-31", "2024-01-20", "2023-10-31"]), shares=[10000e3, 20000e3, 5000e3], q="x", src=0))
    sh = pd.concat([sh, pd.DataFrame(dict(cik=[1], end=pd.to_datetime(["2024-01-25"]), shares=[100.0], q="y", src=0))], ignore_index=True)
    a, b = shorts.prepare(si, sh)
    keys = pd.DataFrame(dict(ticker=["AAA", "AAA", "AAA", "BIG", "NONE", "AAA"], cik=[1, 1, 1, 2, 3, 1],
                             date=pd.to_datetime(["2024-01-20", "2024-01-29", "2024-02-14", "2024-02-14", "2024-02-14", "2025-06-01"])), index=list("abcdef"))
    f = shorts.attach(keys, a, b)
    assert list(f.index) == list("abcdef")
    assert abs(f.at["a", "si_pct"] - 0.08) < 1e-12 and f.at["a", "dtc"] == 4.0 and pd.isna(f.at["a", "si_chg"])
    assert abs(f.at["b", "si_pct"] - 0.10) < 1e-12 and f.at["b", "dtc"] == 5.0 and abs(f.at["b", "si_chg"] - 1.0) < 1e-12
    assert abs(f.at["c", "si_pct"] - 0.06) < 1e-12 and abs(f.at["c", "si_chg"] - 0.5) < 1e-12 and f.at["c", "si_date"] == pd.Timestamp("2024-01-31")
    assert np.isnan(f.at["d", "si_pct"]) and f.at["d", "dtc"] == 9.0
    assert f.loc["e"].isna().all() and f.loc["f"].isna().all()


def test_company_figures_count_only_after_their_publication_lag():
    import numpy as np
    from insider import company
    d = pd.to_datetime
    tabs = dict(
        shares=pd.DataFrame(dict(cik=1, end=d(["2022-12-31", "2023-12-31"]), val=[100.0, 130.0])),
        equity=pd.DataFrame(dict(cik=1, end=d(["2023-09-30", "2023-12-31"]), val=[500.0, 650.0])),
        cash=pd.DataFrame(dict(cik=1, end=d(["2023-12-31"]), val=[300.0])),
        assets=pd.DataFrame(dict(cik=1, end=d(["2022-12-31", "2023-12-31"]), val=[1000.0, 1100.0])),
        ni=pd.DataFrame(dict(cik=1, end=d(["2022-12-31", "2023-12-31"]), val=[50.0, -100.0])),
        cfo=pd.DataFrame(dict(cik=1, end=d(["2022-12-31", "2023-12-31"]), val=[60.0, -150.0])))
    keys = pd.DataFrame(dict(cik=[1, 1, 1, 2, 1], date=d(["2024-01-10", "2024-01-20", "2024-04-15", "2024-04-15", "2026-09-01"]), px=10.0), index=list("abcde"))
    f = company.features(keys, tabs)
    assert f.at["a", "mcap"] == 1000.0 and np.isnan(f.at["a", "dil"]) and f.at["a", "equity"] == 500.0 and f.at["a", "ni"] == 50.0
    assert f.at["b", "mcap"] == 1300.0 and abs(f.at["b", "dil"] - 0.30) < 1e-12 and f.at["b", "equity"] == 500.0 and np.isinf(f.at["b", "runway"])
    assert f.at["c", "equity"] == 650.0 and f.at["c", "ni"] == -100.0 and abs(f.at["c", "runway"] - 2.0) < 1e-12 and abs(f.at["c", "bm"] - 0.5) < 1e-12
    assert abs(f.at["c", "ag"] - 0.10) < 1e-12 and abs(f.at["c", "accr"] - 50.0 / 1100.0) < 1e-12 and abs(f.at["c", "ey"] + 100.0 / 1300.0) < 1e-12
    assert f.loc["d", ["mcap", "equity", "ni", "dil"]].isna().all() and f.loc["e", ["mcap", "equity", "ni"]].isna().all()
    u = pd.DataFrame(dict(split_ever=[False, True, False], pre63=[0.1, 0.1, 0.5], off_high=[-0.3, -0.3, -0.3], vol63=[0.5, 0.5, 0.5]))
    assert list(company.list_rules(u)) == [True, False, False]
    g = pd.DataFrame(dict(ni=[5.0, -1.0, np.nan], dil=[0.0, 0.5, 0.0], mcap=[1e8, 1e9, 5e9], bm=[0.6, np.nan, 0.1], cfo=[1.0, -1.0, 1.0], runway=[np.inf, 0.5, np.inf], ey=[0.05, -0.001, np.nan], buy_pct=[0.001, 0.0, 0.0]))
    hit = lambda k: list(company.cut(g, company.INSIDER_GATES, k).index)
    assert hit("Q1") == [0] and hit("N3") == [1] and hit("C2") == [1] and hit("M1") == [0] and hit("F3") == [1] and hit("V3") == [2] and hit("none") == [0, 1, 2]


def test_five_times_study_pieces():
    import numpy as np
    from insider import company, fivex
    d = pd.to_datetime
    one = lambda v: pd.DataFrame(dict(cik=1, end=d(["2023-12-31"]), val=[v]))
    tabs = dict(shares=one(1e7), equity=one(1e8), cash=one(5e7), assets=one(2e8), ni=one(1e6), cfo=one(2e6),
                rev=pd.DataFrame(dict(cik=1, end=d(["2022-12-31", "2023-12-31"]), val=[100.0, 150.0])))
    keys = pd.DataFrame(dict(cik=[1, 1, 2], date=d(["2024-03-01", "2024-04-15", "2024-04-15"]), px=10.0), index=list("abc"))
    f = company.features(keys, tabs)
    assert f.at["a", "sales"] == 100.0 and np.isnan(f.at["a", "sales_g"])
    assert f.at["b", "sales"] == 150.0 and abs(f.at["b", "sales_g"] - 0.5) < 1e-12 and np.isnan(f.at["c", "sales"])
    del tabs["rev"]
    assert company.features(keys, tabs)["sales"].isna().all()
    assert fivex.held(np.array([1.0, 5, 5, 5, 5, 5, 1]), 5.0) == 5 and fivex.held(np.array([1.0, 5, 5, 5, 5, 4, 5, 5]), 5.0) is None
    assert fivex.held(np.array([5.0, 5]), 5.0) is None

    class P:
        pass
    p, n = P(), 14
    p.dates, p.col = pd.date_range("2020-01-01", periods=n), {"IWM": 1}
    p.o, p.cf = np.full((n, 2), 100.0), np.full((n, 2), 100.0)
    p.cf[1:11, 0] = [100, 90, 65, 200, 200, 200, 200, 200, 90, 90]
    p.o[1:11, 0] = [100, 100, 90, 70, 200, 200, 200, 200, 190, 95]
    seg = np.full((n, 2), n - 1)
    sel = pd.DataFrame(dict(ei=[1], col=[0]))
    raw, exc, days = fivex.simulate(sel, p, seg, h=10)
    assert abs(raw["hold"][0] + 0.10) < 1e-12 and days["hold"][0] == 9
    assert abs(raw["stop"][0] + 0.30) < 1e-12 and days["stop"][0] == 3
    assert abs(raw["x2"][0] - 0.90) < 1e-12 and days["x2"][0] == 8
    assert abs(raw["trail"][0] + 0.05) < 1e-12 and days["trail"][0] == 9
    assert abs(raw["x5"][0] + 0.10) < 1e-12 and abs(exc["x2"][0] - 0.90) < 1e-12
    good = dict(n_prim=400, n_hold=400, stocks_prim=60, stocks_hold=60, x5_prim=0.1, x5_hold=0.1, lift_prim=2.1, lift_hold=2.0)
    assert fivex.finds(good) and not fivex.finds({**good, "lift_hold": 1.9}) and not fivex.finds({**good, "stocks_hold": 49}) and not fivex.finds({**good, "x5_prim": 0.02})
    own = dict(t_prim=3.1, t_hold=3.0, t5_prim=2.0, t5_hold=2.5, basket_prim=0.1, basket_hold=0.1)
    assert fivex.owned(own) and not fivex.owned({**own, "t_hold": 2.9}) and not fivex.owned({**own, "basket_prim": -0.1})
    g = pd.DataFrame(dict(px=[3.0, 3.0, 30.0], pre63=[0.5, 0.1, 0.5], ins=[1, 0, 0], sales=[5e6, np.nan, 1e9], sales_g=[0.4, np.nan, 0.1], mcap=[4e7, 1e8, 5e9],
                          ni=[-1.0, 1.0, 1.0], cfo=[-1.0, 1.0, 1.0], runway=[0.5, np.inf, np.inf], dil=[0.5, 0.0, 0.0]))
    hit = lambda k: list(company.cut(g, fivex.GATES, k).index)
    assert hit("X42") == [0] and hit("X43") == [0] and hit("X44") == [] and hit("X45") == [] and hit("X8") == [2] and hit("X5") == [0]
    assert hit("X11") == [0] and hit("X13") == [0] and hit("X15") == [] and hit("X14") == [] and hit("X35") == [0] and hit("X33") == []

