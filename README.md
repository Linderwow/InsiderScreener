# InsiderScreener

Screener for company insiders' open-market stock purchases (SEC Form 4, transaction code P), and the test of whether
following them makes money. Started 2026-12-05 from the FLNA (Filana Therapeutics, ex-Cassava) example.
Verdict and numbers: `results/RESULTS.md`. Plan fixed before testing: `PREREGISTRATION.md`.

## Use

```
screener.cmd                             # front end: starts the local server and opens http://127.0.0.1:8765/
                                         # (if it is already running it only opens the page; alerts need it running)
python -m insider.web                    # the same without opening a browser (--no-poll = no live watcher)
python -m insider.screen                 # command line: list buys filed in the last 30 days
python -m insider.screen --ticker FLNA
python -m pytest -q tests                # 67 tests
python tests/ui_check.py <folder>        # 48 headless clicks through the running page, screenshots into <folder>
```

### Front end (http://127.0.0.1:8765/)
The page opens on the Top list, Fresh 20, with the first stock's chart; it remembers the last tab, view, bar size and range.
- **Top list, Fresh 20** (default): the 20 newest insider buys that have not run up. Eligible as the Best 20, and the last close
  is no more than 5% above the insiders' price, and the stock is up less than 30% in 63 trading days; newest filing first.
  My requirement, tested: flat to negative after costs, and the stocks left out for having run up did better (RESULTS.md,
  "Fresh 20"). Columns: #, watch star, Ticker, Entry, Filed (date and days ago), Price, 3 mo, Bought, Who, Ins (30 days), Score,
  Trend, Also (House / big holder / 13D / "offering?" / failed data check), Company.
- **Entry column** (every Top list view): the last close against the price paid in the filing. Blue "2.8% under" / "3.3% over" /
  "at their price" = not run up; grey "moved +12%" = more than 5% above their price; orange "ran +52%" = up 30%+ in 63 days.
- **Top list, Best 20**: the 20 highest-ranked insider buys that have NOT run up (my rule 2026-12-05; same gate as the Fresh 20:
  last close within 5% of the insiders' price, up less than 30% in 63 days; columns calm_rank / calm_low_rank). Eligible: insider
  score 4+, an officer or director buying, $1M+ traded a day, no funds. Order: stock above its 200-day average, number of buyer
  groups, score, shortlist, insiders, dollars. Not proven, and weaker than the same ranking with run-up stocks left in
  (+0.4% / -0.4% against +1.9% / +1.4%; RESULTS.md). The 5-10x view is the one list that needs a 30%+ rise.
- **Top list, 5-10x**: stocks matching the one profile that held 5x stocks about twice as often as the average cheap stock, with
  its odds table. Not proven as a way to make money (RESULTS.md, "Stocks that can do 5-10x").
- **Top list, All**: every ranked stock of the last 30 days, best score first, with Score >= and the chips Not run up (on when the page opens), Uptrend,
  Last 7 days, Watched.
- **No split stocks** (my rule 2026-12-05): every Top list view, the alerts and by default All insider buys ("Hide stocks with
  a split") leave out a stock with any split, forward or reverse, since 2016; a watchlist stock still alerts. The Entry box
  shows "Splits: none since 2016" or the split. Tested: the lists' results do not change, nothing passes; reverse-split
  stocks were a clearly worse group (results/split_study.json).
- **Not near the high, not low volatility** (my rule 2026-12-06): Fresh 20, Best 20 and All leave out a stock that is less
  than 20% below its 52-week high or whose 63-day volatility is below 40% a year; the 5-10x view is not changed. The Entry
  box line "Range" shows both numbers for any stock and says when it is left out. Tested: more picks that gain 50%+ or double
  within a year, about twice as many that end 30%+ down, nothing passes (results/movers_study.json).
- **$0.50-$10 switch**: ranks the Fresh 20 or the Best 20 again inside that price band (in All it filters). Not proven.
- Each list has a one-line note with its test result; **Details** opens the full numbers. **Copy tickers** copies the list.
- **Alerts**: the watcher reads the SEC's current-filings feed every 90 s and the House Clerk every 30 min. The tab shows the
  filings of the last 30 days that match the alert rules as they are now; "All logged" shows everything. Rules live in
  `alerts.json` and under Alert rules. Defaults, set from the tests: insider purchase with score 4+, $25k+, an officer or
  director among the buyers; new 13D stakes and House purchases alert only for watchlist stocks (their data is still collected);
  a watchlist stock always alerts. Sound in the page, desktop notification, phone push when `alerts.json` holds an `ntfy_topic`.
- **All insider buys**: every purchase event of the last 30 days, sortable, with filters.
- **Politicians**: House members' stock purchases of the last 90 days, newest report first (no Senate data; tested: no edge). The
  Entry box of every stock has a "Politicians" line: the House purchases since 2023, or that there are none.
- **More**: 13D stakes and the accuracy report (tested: no edge in them).
- **All-time high and low** (my request 2026-12-06): every opened stock shows two highlighted pills above the chart and in
  the Entry box line "All-time" (price, month, how far the last close is from it), and two levels on the chart: a yellow line
  for the all-time high, a red one for the all-time low, or a pill pinned to the top / bottom edge with an arrow when the level
  is outside the visible prices. The chart switch "High / Low" hides them with the other low lines. Prices before 2016 come
  from Yahoo's chart history (insider/alltime.py, one request per stock, kept 30 days in data/derived/alltime.json, used only
  when its closes match the chart's within 10%); without it the pills say "High since Jan 2016" / "Low since Jan 2016".
- **Short interest** (my question 2026-12-06): list column "Short" = shares sold short as % of shares outstanding (orange at
  10%+), Entry box line "Short interest" = that %, days to cover, the change in a month and the report date. FINRA publishes
  it twice a month, about 11 days after the count; the share count is the SEC cover-page number, so it is % of all shares, not
  of the float. Stocks without a usable share count (several share classes, foreign filers) show days to cover only. Tested:
  0 of 31 rules pass, heavily shorted stocks with insider buying lost more since 2022 (results/shorts_study.json). Shown as
  information; no list or alert uses it.
- **Company line** (2026-12-06): the Entry box line "Company" shows market cap, the share count change in a year ("diluting"
  at 20%+), profit or loss last fiscal year, and how long the cash lasts at last year's burn. From SEC XBRL filings, so it
  lags by up to a quarter (annual figures by up to a year). Tested as rules on the insider lists and as 32 classic screens
  on every stock (value, quality, momentum, buybacks, size, short interest): 0 of 248 pass (results/company_study.json).
  Information about risk only: loss-making, diluting, cash-short and micro-cap picks were the large losers more often.
- **Chart**: dark candlesticks, 1M / 1W / 1D bars back to January 2016 and 1H / 15m / 5m; Back 3M / 1Y / 5Y / Max. Wheel = zoom,
  drag = move, double-click = reset. No grid. Green band = the prices the insiders paid in the last 30 days (trades whose Form 4
  price is far from the market are left out of the band and the scale). Green arrow "BUY shares @ price" = insider trade at the
  exact price; blue arrow "ENTRY price" with a highlighted candle = the first open after the filing (the rule the research
  graded); diamond = the minute the SEC published the filing; red dotted lines = lows; EMA 50/200. House and 13D toggles appear
  only when the stock has such markers.
- **Under the chart**: the Entry box (what the insiders paid, the last close against it, filing date and age, 3-month change,
  score and its traits, list positions, trading cost, notes), a Watch button, then every insider filing with the entry price and
  what a buyer got against IWM after 5 / 21 / 63 / 252 days, and all transactions with a link to the SEC filing.
- **Refresh**: the lists rebuild by themselves on weekdays at the times in `alerts.json` (`auto_refresh`, Eastern time, default
  08:30 and 18:30; a slot missed while the PC was off runs when the server is next up); "Refresh now" does it at once. The top
  bar shows when the list was built and the next refresh.
- Link options: `?tab=top&view=fresh`, `?view=best&price=low`, `?view=all&narrow=calm,up`, `?tab=alerts&alerts=all`,
  `?details=1`, `?t=GNL&tf=1W&range=5Y`.

Screener CSV: `results/screen_latest.csv`, one row per company per filing day (all insiders who filed that day together).

| column | meaning |
|---|---|
| n_insiders / cluster_30 | insiders buying in this filing / distinct insiders buying in the last 30 days (counts every Form 4 buyer, also ones whose price fails the check, e.g. ADR filings priced in local shares) |
| value_mkt, vw_price | dollars bought, average price paid |
| last_px, px_vs_insider | latest close and how far it already is from the insiders' price |
| any_ceo / any_cfo / any_officer / any_director / only_10pct | who bought |
| any_opportunistic / all_routine | Cohen-Malloy-Pomorski: routine = bought in the same month for 3 years running |
| any_first | first purchase by that insider in 2 years |
| max_pct_up | largest increase of one insider's holding |
| sells_90 | dollars of insider sales in the prior 90 days |
| pre63, off_low | 63-day return, distance from the 52-week low |
| dv20 | 20-day dollar volume (split-adjusted bars) |
| price_check | Form 4 price within 0.67-1.5x of the market close on the trade day; failing rows are hidden (wrong ticker, typo) |
| passes_rule | the validated rule from `results/rule.json` (none passed: always False) |
| score, s_first / s_conv / s_role / s_cluster / s_size | Top list score 0-5 and its five traits (frozen 2026-12-05) |
| shortlist | cluster_30 >= 3, px_vs_insider <= 5%, dv20 >= $1M (convenience filter, tested: no edge) |
| house_30, big_30, activist_30, groups | buyer groups in the last 30 days (House purchases, 10% holder buying $1M+, new 13D) and their count incl. insiders |
| calm_rank, calm_low_rank | 1-20 in the page's Best 20 (Best 20 order, no run-up stocks) and the same inside $0.50-$10 |
| best_rank, early_rank, age | 1-20 in the Best 20 / Early 20, empty otherwise; days since the filing |
| best_low_rank, early_low_rank | 1-20 in the same two lists ranked inside stocks closing $0.50-$10 |
| off_high, vol63 | last close against the highest close of the last 252 bars (-0.35 = 35% below the 52-week high); standard deviation of the last 63 daily log returns x sqrt(252) (0.60 = 60% a year); a stock with off_high above -0.20 or vol63 below 0.40 gets no Fresh / Best rank |
| mcap, dil, profit, runway, bm | SEC shares outstanding x last close; share count against a year earlier (0.25 = 25% more shares); 1 = net income above zero last fiscal year, 0 = a loss; years of cash at last year's operating cash burn (99 = cash flow positive); equity / market cap |
| short_pct, short_days, short_chg, short_date | FINRA short interest of the latest published report / SEC shares outstanding (0.12 = 12% of shares short); FINRA days to cover; short interest against the report a month earlier; settlement date of the report |
| split_n, split_last, split_text | number of splits since 2016 (raw against split-adjusted monthly closes, 15%+ step), month of the last one, and its text, e.g. "1-for-10 reverse split in 2024-06"; a stock with split_n > 0 gets no list rank |
| fresh_rank, fresh_low_rank | 1-20 in the Fresh 20 (newest filing first, within 5% of the insiders' price, up less than 30% in 63 days) and the same inside $0.50-$10 |
| x5_rank | position in the 5-10x view (newest filing first), empty when the stock does not match the profile |
| trend | last close above ("up") or below ("down") the 200-day average; empty under 150 bars |
| atl, atl_month, atl_gap, hist_months | lowest price since 2016 or listing (split-adjusted, from monthly bars; the chart's red Lows line), its month, the last close above it, months of history |

## Rebuild the research (all free data)

```
python -m insider.sec           # 83 SEC quarterly files in data/sec_raw -> data/derived/insider_trades.parquet
python -m insider.events        # one event per company per filing day + features -> data/derived/buy_events.parquet
python -m insider.prices        # Alpaca daily bars 2016+, every Form 4 ticker incl. delisted -> data/prices
python -m insider.panel         # wide arrays -> data/derived/panel.npz
python -m insider.spreads       # real quoted bid/ask at 09:35 and 15:50 for ~1,900 sampled events
python -m insider.run_study     # every pre-registered rule -> results/trials.csv, yearly_car63.csv, audit.json
python -m insider.edgar 2026-10-01 2026-12-04   # Form 4 XML from EDGAR after the last bulk quarter
python -m insider.auction       # opening/closing cross sizes for 700 sampled events (capacity)
python -m insider.forward       # frozen candidate C1, paper ledger results/forward_ledger.csv (dead 2026-12-05)
python -m insider.intraday      # last lever: buy 2 min after SEC acceptance (2,000 sampled filings)
python -m insider.congress      # House Clerk trade reports 2023+ (PDF) -> data/derived/congress_trades.parquet
python -m insider.congress_study  # pre-registered test of House purchases -> results/congress_study.json (dead)
python -m insider.activist      # new Schedule 13D filings since 2026-10-01 -> data/derived/activist_13d.parquet
python -m insider.stakes        # first 13D / 13G filings 2015-2026 from the SEC form index -> data/derived/stake_filings.parquet
python -m insider.follow_study  # every buyer group and combination (13D, 10% holders, insiders, House) -> results/follow_study.json (0 pass)
python -m insider.asap          # buy at the real ask 2 min after publication, any session (2,400 sampled filings) -> results/asap_study.json (0 pass)
python -m insider.accuracy      # detection vs the SEC file and OpenInsider, hit rates -> results/accuracy.json
python -m insider.lows_study    # buys near all-time lows + company track record -> results/lows_study.json (dead)
python -m insider.picks_study   # 18 narrowing levers inside score >= 4 -> results/picks_study.json (0 pass)
python -m insider.multibagger   # how often stocks did 5x / 10x in 2 years, 14 profiles -> results/multibagger_study.json (1 finds 5x, 0 baskets pass)
python -m insider.company update # SEC XBRL frames (equity, cash, assets, net income, operating cash flow) -> data/derived/fundamentals.parquet (stop the server first)
python -m insider.fivex         # 5-10x on every stock: 48 profiles x 2 universes, 2 and 5 years, exits, 3x index funds, 208 trials -> results/fivex_study.json
python -m insider.company       # company figures on the insider lists + 32 classic screens on every stock, 248 trials -> results/company_study.json
python -m insider.shorts update # FINRA short interest 2018+ and SEC share counts -> data/derived/short_interest.parquet, shares_outstanding.parquet (stop the server first)
python -m insider.shorts        # short interest on the monthly lists, 31 trials -> results/shorts_study.json
python -m insider.movers        # "not near the high, not low volatility": 22 gates, 47 trials -> results/movers_study.json
python -m insider.rebound       # "near the low, then 5x" (IOVA, KC, FLNA, JMIA shape), 126 sets -> results/rebound_study.json
python -m insider.splits        # "no stocks that had splits" history test (35 trials) -> results/split_study.json
python -m insider.best          # Best 20 / Fresh 20 / Early 20 / $0.50-$10 history test -> results/best20_study.json; grades the eight list ledgers
python -m insider.toplist       # score history -> results/toplist_history.json; grades the forward ledger
python -m insider.report        # writes results/RESULTS.md from the tables above
```

The SEC download uses a generic user agent; the Alpaca key is read from `D:\nt_logs\alpaca_key.txt` (never printed).

## Layout

```
insider/    sec.py edgar.py events.py prices.py alpaca.py panel.py study.py run_study.py spreads.py auction.py intraday.py forward.py
            report.py screen.py paths.py | congress.py congress_study.py activist.py alerts.py store.py accuracy.py web.py
            lows_study.py picks_study.py toplist.py best.py stakes.py follow_study.py asap.py multibagger.py
web/        index.html (one page, no external libraries; the chart is drawn on a canvas)
tests/      unit tests: no-lookahead entry and cells, ticker-reuse gaps, null control, planted drift, Form 4 / House report / feed /
            13D parsing, alert rules and de-duplication, entry and outcome maths, web server, score / shortlist / trend / ledger
data/       sec_raw (SEC zips), prices (daily bars), derived (tables built from them)
results/    RESULTS.md, trials.csv, yearly_car63.csv, audit.json, screen_latest.csv, forward_ledger.csv, rule.json, accuracy.json,
            congress_study.json, alerts_log.csv, lows_study.json, picks_study.json, toplist_history.json, toplist_ledger.csv, best20_study.json, split_study.json, rebound_study.json, movers_study.json, shorts_study.json, company_study.json, fivex_study.json, calm20_ledger.csv, calm20_low_ledger.csv, best20_check.json, best20_ledger.csv, early20_ledger.csv, best20_low_ledger.csv, multibagger_study.json, x5_ledger.csv, early20_low_ledger.csv, fresh20_ledger.csv, fresh20_low_ledger.csv, follow_study.json, asap_study.json
            (forward paper test of the Top list, starts with filings of 2026-12-07)
alerts.json alert rules, auto_refresh times (ET) and the optional ntfy topic
```

Limits: House only (the Senate site needs a terms acceptance; no free machine-readable copy after 2020); 13% of House reports
are scanned paper and unreadable; House amounts are ranges; 13D history has filing dates only (no publication minute before 2026-10); Alpaca's free feed is 15 minutes late.
