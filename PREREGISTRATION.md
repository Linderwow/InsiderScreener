# Insider-purchase screener - pre-registration (written 2026-12-05, before any return was computed)

## Hypothesis
Stocks in which company insiders (officers, directors) buy shares on the open market (SEC Form 4, code P) earn higher
returns than similar stocks over the following 1-6 months, starting from the day AFTER the filing is public.

## Payer
Sellers without the insider's information: the market under-reacts to a public but little-read filing, mostly in small,
thinly followed stocks (Lakonishok & Lee 2001; Cohen, Malloy & Pomorski 2012: "opportunistic" buys ~+0.8%/month,
"routine" ~0). If the filing is read and priced the same day, there is no payer and the edge is zero after entry delay.

## Data (free)
- SEC Insider Transactions Data Sets, 83 quarterly files 2006Q1-2026Q3 (every Form 4). Q4 2026 (incl. FLNA's November
  buys) from EDGAR Form 4 XML for the live screener only.
- Alpaca daily bars (SIP), 2016-01 .. 2026-12-04, every ticker that filed a Form 4 since mid-2015 (~10,200, incl. delisted).
  Returns use split+dividend adjusted bars; the Form 4 price is checked against the RAW close (ticker-reuse / typo filter).

## Mechanics (fixed)
- Signal = all P filings of one issuer on one filing date. Entry = OPEN of the first trading day after the filing date
  (filings are accepted until 22:00 ET, so the same day is not tradable). Exit = close of trading day h.
- Horizons h = 5, 21, 63, 126 trading days. PRIMARY horizon = 63.
- Abnormal return = event return minus the equal-weighted return of all universe stocks in the same cell over the same
  days; cell = 20-day dollar-volume decile x price bucket (<$1, $1-5, >$5) measured up to the day before entry.
- Cost = round trip at the estimated bid-ask spread (Abdi-Ranaldo from 21 prior daily highs/lows/closes), floored at one
  tick, plus 5 bps slippage. Net = gross - cost.
- Significance: events grouped by entry month (cohort mean), Newey-West t with h/21 lags (overlap), non-overlapping
  enough at monthly sampling.
- Delisted before exit: last available close is used and the count is reported.

## Windows
- Primary (selection): filings 2016-01-01 .. 2021-12-31.
- Held-out (confirm once): filings 2022-01-01 .. 2026-09-30 (last bulk quarter; 126-day horizon ends 2026-12-04).

## Levers (all run in round one; each is one trial)
1. Base: every P event.  2. Role: CEO, CFO, any officer, director-only, 10%-owner-only.
3. Cluster: >=2, >=3 distinct insiders buying within 30 days.  4. Size: >=$25k, >=$100k, >=$1M (shares x market price).
5. Conviction: holding increased >=10%, >=50%.  6. Opportunistic (CMP) vs routine; first buy in 2 years.
7. Contrarian: prior 21-day return < -10%; prior 63-day < -25%; within 10% of the 252-day low.
8. Liquidity / price: price > $5, $1-5, < $1 (FLNA type); dollar-volume top half vs bottom half.
9. No insider sales in the prior 90 days.  10. Entry delay: entry 5 trading days after the filing (does the edge decay?).
11. 10b5-1 plan flag (2023+ only).  12. Composite score from levers fixed in the primary window, graded in the hold-out.
Trial count is reported; with ~35 trials the honest bar is t >= 3.0 (Bonferroni-ish), primary AND hold-out.

## Kill criteria (fixed)
1. primary-window net t < 2.0 -> dead. 2. sign flips (net) in more than one individual year -> dead.
3. fails after cost -> dead. 4. hold-out disagrees in sign or net t < 2.0 -> dead.
5. drop the 5 best events: t must stay >= 2.0. 6. control check: the same cell-matched control on random non-event
   dates of the same stocks must be ~0 (|t| < 2), else the machinery is broken.

## Addendum 2026-12-05 11:00 - written after the primary/hold-out results, BEFORE any Q4 2026 return was computed
All pre-registered rules died at the measured market-order cost. Post-hoc findings (labelled as such):
the 5-day drift survives only at auction cost (10 bps), and only the liquid half is tradable at size (auction capacity
sample). One candidate is frozen here and graded ONCE on filings 2026-10-01 .. 2026-11-25 (EDGAR Form 4 XML, never
seen by any fit) and then forward, paper only (`python -m insider.forward`, ledger results/forward_ledger.csv):
- C1: >= 2 distinct insiders buying within 30 days, 20-day dollar volume >= $5M (about the universe median 2024-26),
  Form 4 price within 0.67-1.5x of the market; buy the next opening auction, sell the closing auction on day 5;
  cost 10 bps; graded against IWM over the same days.
- Pass for the Q4 check: mean net vs IWM > 0 AND t (entry-day means, NW 4 lags) >= 2. Fail -> C1 is dead.
- Expected n: roughly 300-500 trades in 8 weeks (C1 averages ~1,400 a year historically).

## Not testable (no free data)
Short interest, analyst coverage, intraday filing acceptance time in the bulk data (entry uses next open instead),
sector codes (not joined), borrow / short side (the screen is long-only).

## Addendum 2026-12-05 14:10 - House members' purchases, written BEFORE any return was computed
New source added on request: Periodic Transaction Reports of the US House (official House Clerk PDFs, 2023-2026).
The Senate is not included (its site needs a terms acceptance; no free machine-readable copy after 2020).
One test, no variants beyond the two named here (`python -m insider.congress_study`):
- H1: every stock purchase (type P, asset [ST]) by a member, spouse or dependent; one event per ticker per disclosure day.
  Buy the first open after the disclosure date, hold 5, 21 and 63 trading days. Abnormal return = stock minus SPY over
  the same days. Cost 10 bps round trip (large, liquid stocks; auction-fillable). Alpaca bars, split+dividend adjusted.
- H2 (secondary): the same, only purchases of $50,001 or more.
- Statistic: Newey-West t on monthly cohort means; drop-5-best t; share beating SPY; per-year sign.
- Pass: mean net > 0 and t >= 2.4 (3 horizons) with drop-5 t >= 2.0 and no more than one negative year.
  Anything less = no evidence; the source is shown in the screener as information only.
- Sample is 4 years, one market regime: even a pass would be a forward-test candidate, not a validated rule.
- 13D stakes are listed for information; they are NOT tested here (the free daily index holds no stake sizes or
  history joined to prices yet).

## Addendum 2026-12-05 14:30 - "near the lows" levers, written BEFORE any of these returns was computed
My question: are insider buys near all-time lows the best buys? Already graded above and dead: within 10% of the
52-week low, 63-day drop over 25%, 21-day drop over 10%, cluster + 63-day drop. New levers, all of them in this one
round (`python -m insider.lows_study`), same events, entry, matched control, measured cost (cost_q) and windows:
- L1: previous close within 10% of the lowest close since 2016 or listing (adjusted bars), at least 504 bars of history.
- L2: the same within 25%.            - L3: previous close 70% or more below the 252-day high.
- L4: L1 + >= 2 insiders in 30 days.  - L5: L1 + CEO or CFO buying.
- L6: L1 + first buy in 2 years.      - L7: L1 + purchase >= $100k.
- L8: L3 + >= 2 insiders in 30 days.
Horizons 21, 63, 252 days (24 cells). History needs 504 bars, so the primary window is effectively 2018-2021.
Pass: the fixed kill criteria above, net t >= 3.0 in primary AND hold-out (59 rules tried in all by now).
- Ranking score (for the screener's "Top list", NOT a test result): one point each for first buy in 2 years, holding
  raised 10%+, CFO or non-officer director buying, >= 2 insiders in 30 days, purchase >= $25k, plus one point for any
  of L1-L8 that passes. The flags were picked after seeing both windows, so history cannot validate the score; it is
  frozen here and graded only forward: each day's rows with score >= 4, entry next open, 63 days, vs IWM, net of the
  measured spread (`python -m insider.toplist`, ledger results/toplist_ledger.csv). No pass can be claimed before 100
  closed trades.

## Addendum 2026-12-05 14:45 - issuer track record, written BEFORE its returns were computed
One more lever for "picking the best" (`python -m insider.lows_study` prints it with L1-L8; same cost, windows, kill criteria):
- L9: the company's earlier insider-buy filings worked: at least 3 earlier buy events of the same ticker whose 63-day
  result was already known on the filing day (entered 95+ calendar days before), and more than half of them beat
  matched stocks (car63 > 0).
- L10: the opposite (at least 3 known, half or fewer beat) as the comparison group; no pass is claimed for it.

## Addendum 2026-12-05 14:32 - "picking the best" inside the Top list, written BEFORE any of these returns was computed
My request: more features for picking the best of the Top list (334 rows score >= 4 in 30 days). Every narrowing lever
I can build from free data, all in this one round (`python -m insider.picks_study`). Base = events with score >= 4;
same entry (next open), matched control, measured cost (cost_q), windows and kill criteria as above. Horizons 21, 63, 252.
- P1: previous close at or below the insiders' average price.   - P2: no more than 5% above it.
- P3: more than 10% above it (comparison group, the move already ran).
- P4: measured round-trip cost <= 0.5%.   - P5: 20-day dollar volume >= $1M.   - P6: >= $5M.
- P7: >= 3 insiders in 30 days.           - P8: purchase >= $250k.            - P9: score = 5.
- P10: stock above its 200-day average (previous close).        - P11: below it.
- P12: Russell 2000 (IWM) above its 200-day average.            - P13: below it.
- P14: stock up over the previous 63 days.                      - P15: no insider sale in the company in 90 days.
- P16: CEO among the buyers.
- P17: a House member's purchase of the same stock disclosed in the 90 days before the filing (data 2023+, so
  hold-out only; it cannot pass, it is reported as information).
- P18 (the shortlist): P2 + P5 + P7.
Pass: net t >= 3.0 in primary AND hold-out, drop-5 t >= 2.0 in both, mean net > 0 in both (77 rules tried in all by now).
Also reported, no pass claimed: each lever against the rest of the score >= 4 rows (difference of means).
- Display, frozen here whatever the result: the Top list gets a "shortlist" mark = P18 (price not run away, tradable,
  3+ insiders) and a rank = score, then shortlist, then insiders in 30 days, then dollars bought; one row per stock.
  A lever that passes may be added as a ranking point; one that fails is shown only as a filter of convenience (cost,
  liquidity, how much of the move is gone), never as a signal. The forward ledger records the shortlist mark so that
  shortlist and the rest are graded apart after 63 days.

## Addendum 2026-12-05 14:35 - result of P1-P18 and what is tracked forward (post hoc from here on)
Result (results/picks_study.json): 0 of 18 levers pass in any of 54 cells. Closest: P10, stock above its 200-day average
(63 days: primary +2.8% net, t 2.73; hold-out +3.9%, t 2.45, median -1.0%, 47% beat matched stocks; 252 days: t 3.08 /
2.59); P14 (stock up over 63 days) agrees. P11, the opposite, is the worst group. P18, the shortlist, is no better than
the rest (63 days t 1.01 / 1.79). After 77 rules the bar is far above t 3, so P10 is a watch-list candidate, not a rule.
- Display as frozen above: shortlist mark = P18, rank = score, shortlist, insiders in 30 days, dollars bought; nothing
  is added to the score. The 200-day trend is shown as a column and a filter, labelled as unproven.
- Forward: the ledger (results/toplist_ledger.csv) now stores the shortlist mark and the trend of every recorded row,
  so "score >= 4", "score >= 4 + shortlist" and "score >= 4 + uptrend" are graded apart, same entry, 63 days, vs IWM,
  net of the measured spread. No claim for any group before 100 closed trades in that group.

## Addendum 2026-12-05 14:54 - "Best 20": one short list from all the data, written BEFORE its history was computed
My request: "only like 20 absolutely best picks based on all data combined, and verify everything."
The list is rebuilt from what a user sees on a list date D (`python -m insider.best`):
- Eligible: insider-purchase filings of the 30 calendar days up to D that pass the price check; score >= 4 (frozen
  score); at least one officer or director among the buyers (filings by 10% holders alone are dropped); not a fund by
  name; 20-day dollar volume on D >= $1M; one row per stock (its highest-scoring, then latest filing).
- Rank A (the one shown): stock above its 200-day average on D first; then score; then shortlist on D (3+ insiders in
  30 days and the close no more than 5% above the insiders' price); then insiders in 30 days; then dollars bought. Top 20.
- History test: D = last trading day of every month 2016-02 .. 2026-08; buy all 20 at the next open, hold 63 trading
  days; abnormal return vs matched stocks, net of the measured spread (cost_q); also vs IWM. Statistic = the fixed one
  (Newey-West t on monthly list means, drop-5, losing years), plus typical pick, share of picks that won, worst list.
- Pass: the fixed kill criteria (net t >= 3.0 in primary AND hold-out, drop-5 t >= 2.0, mean net > 0 in both). The
  uptrend lever was found today on these same years, so even a pass is a forward-test candidate and nothing more.
- Compared in the same round, no pass claimed: B = score first, then uptrend; C = no trend at all (score, shortlist,
  insiders, dollars); D = every eligible stock (the baseline); E = my intuition, nearest to the lowest close since 2016
  first (504+ bars of history); A with 10 and 40 names; A at 21 and 252 days. About 90 rules tried in all by now.
- Forward: results/best20_ledger.csv records every stock when it enters the Best 20 (list date, rank), entry at the
  next open, 63 trading days, vs IWM, net of the measured spread; first list date 2026-12-04. No claim before 100
  closed trades.
- Verification of the names shown (results/best20_check.json): the Form 4 accessions behind each pick, whether an
  independent site (OpenInsider) lists the same accessions, Form 4 price against the market close of the trade day,
  freshness of the last price, the buyers' roles, and bars behind the 200-day average.

## Addendum 2026-12-05 14:58 - Best 20 result, and my clarification (post hoc from here on)
Result of the addendum above (results/best20_study.json, 127 monthly lists): rank A at 63 days does NOT pass. Primary
+2.1% net vs matched stocks (t 2.34, drop-5 2.00), hold-out +1.4% (t 1.33, drop-5 0.18), typical pick -1.5%, 46% of
picks and 59% of lists won, worst list -16.8%, vs IWM 0.0% in the hold-out. It is still the best order tried: B +0.9%,
C -0.2%, every eligible stock -0.2%, and E (nearest the low first) is the worst, -2.5% / -1.0% (t -2.6 / -0.9).
My clarification, received after that result: the signal does not have to be today's buys; use the last 30 days up to
today (already the rule) and prefer the best COMBINATIONS of buyers: insiders, Congress, "whoever makes big purchases".
Written before these two were computed:
- G (shown from now on, my specification): as A, with the number of buyer groups as the second key. Groups in the
  30 days up to D: officers/directors (always 1), a House member's purchase disclosed, a 10% holder buying $1M or more
  in its own filing, a new Schedule 13D. Order: uptrend, groups, score, shortlist, insiders in 30 days, dollars bought.
  History can test the House group only from 2023 and the 13D group not at all (data starts 2026-10), so G's history
  understates what it does today; it is shown because I asked for it, not because it tested better.
- F (comparison): A with filings by 10% holders alone made eligible.
- Stocks with only a House purchase or only a 13D and no insider buy stay in their own tabs: House purchases alone
  tested negative (-0.8% vs SPY at 63 days) and 13D stakes cannot be tested yet.
- Famous investors' quarterly 13F holdings are not a source here: they are published up to 45 days after the quarter
  ends, so they cannot say what was bought in the last 30 days.

## Addendum 2026-12-05 15:07 - "Early 20": picks that have not moved yet, written BEFORE its history was computed
My objection to the Best 20: "Stocks like OBIO are already gone. I want the early signs and signals." (OBIO stood 78%
above the insiders' price.) Already known and against the idea: P1/P2 (price at or below, or within 5% of, the insiders'
price) were no better than the rest, and P3 (already 10%+ above) was not worse. So "not moved yet" is a practical
requirement of mine, not a tested edge; this round measures what it costs or adds (`python -m insider.best`).
Same lists, entry, hold, cost, statistic and kill criteria as the Best 20 addendum. All at 63 days, H also at 21:
- H (shown as "Early 20", my specification): Best 20 eligibility AND the close on D no more than 5% above the
  insiders' average price; order as G (uptrend, buyer groups, score, shortlist, insiders, dollars).
- I: H's eligibility, newest filing first (then score, insiders, dollars).
- J: H's eligibility without the trend key (buyer groups, score, shortlist, insiders, dollars).
- K: H's eligibility AND filed in the last 10 calendar days; order as G.
- L: the close at or below the insiders' price; order as G.
- M (comparison, the "already gone" group): the close more than 10% above the insiders' price; order as G.
A list may hold fewer than 20 names when fewer are eligible. About 100 rules tried in all by now.
- Earliest possible signal = the filing itself. The alert watcher (SEC feed every 90 s) will compute the same 0-5 score
  for each new Form 4 purchase from the filing and the stored history and show it in the alert; no return is claimed
  for it: buying 2 minutes after publication already tested dead (-0.23% net, t -0.58).
- Forward: results/early20_ledger.csv, same rules as the Best 20 ledger, first list date 2026-12-04.

## Addendum 2026-12-05 15:21 - stocks priced $0.50-$10, written BEFORE its history was computed
My question: "Would you consider stocks that cost 0.50 - 10$?" Today 345 of the stocks in the 30-day window close in
that band, 6 of the Early 20 and 3 of the Best 20. Already known: all purchases below $1 lose at 5 and 63 days after the
measured spread, and the wide spread is the reason; $1-5 and above $5 were in the first table. Not yet measured: the band
as I give it, inside the lists. Price = the raw close on the list date D (history) / the last close (live).
Same lists, entry (next open), hold (63 trading days), cost (measured spread, cost_q), statistic and kill criteria as
the Best 20 addendum (`python -m insider.best`):
- N (shown as the "$0.50-$10" switch on the Early 20, my specification): H's rule among stocks closing $0.50-$10 on D.
- O (shown as the same switch on the Best 20): G's rule among stocks closing $0.50-$10 on D. Also at 252 days.
- P (comparison): G's rule among stocks closing above $10.
- Q (comparison): O with the volume floor lowered from $1M to $250k a day (cheap stocks trade less).
- R, S, T (comparison): G's rule inside $0.50-$2, $2-$5, $5-$10.
A list may hold fewer than 20 names. Event level, every purchase and score >= 4 apart, at 5, 63 and 252 days: the bands
$0.50-$10, $0.50-$2, $2-$5, $5-$10, above $10 (mean and typical net return, share that won, median cost).
The band is my requirement, not a tested edge; a pass would still be post hoc. About 110 rules tried in all by now.
- Forward: results/early20_low_ledger.csv and results/best20_low_ledger.csv, same rules as the other two ledgers, first
  list date 2026-12-04. The data check covers the band's picks too.

## Addendum 2026-12-05 15:24 - $0.50-$10 result (results/best20_study.json)
None passes. N (band Early 20) -0.5% / +1.6% net (t -0.1 / 0.6), typical pick -1.5%, worst list -51%. O (band Best 20)
+1.6% / +2.0% (t 0.5 / 1.0), typical pick -3.9%, 44% of picks won, worst list -26%, vs IWM -1.6%. P (above $10) +1.2% /
+0.1% (t 1.7 / 0.4), typical -1.3%, worst list -12%. Q +2.6% / +3.1% (t 1.7 / 1.6), typical -4.4%. R/S/T: no band stands
out. Event level, score 4+: $0.50-$10 mean +1.9% / +2.7% but typical -3.3% / -3.7% and cost 0.9% a round trip; above $10
mean +0.1% / +0.4%, typical -0.8% / -0.9%, cost 0.4%. Cheap stocks = a few big winners, a worse typical pick.

## Addendum 2026-12-05 15:24 - "follow the big buyers": every group and combination, written BEFORE computing
My goal: "Insider + outsider buying, Congress or whoever big, enter right behind them asap and make profits."
Already tested and dead after cost: officers/directors (about 110 rules), entry 2 minutes after publication, entry at
the same day's closing auction, House purchases alone, a House purchase before an insider buy (P17). Never tested:
Schedule 13D stakes, because the stored 13D data starts 2026-10. This round adds 10 years of them and every combination.
- New data: SEC quarterly form index 2015Q1 .. 2026Q3, forms SC 13D / SCHEDULE 13D and SC 13G / SCHEDULE 13G, first
  filings only (no amendments). Subject company = the CIK of the filing that is an issuer in the stored Form 4 data;
  ticker = that issuer's Form 4 ticker nearest in time (no survivorship: delisted names keep their old ticker). Filings
  where two CIKs qualify are settled by reading the filing header.
- Event = one stock on one filing date; entry = the open after the filing date; holds 5, 21, 63, 252 trading days;
  abnormal return vs matched stocks, net of the measured spread (cost_q); primary 2016-21, hold-out 2022 .. 2026-09;
  the fixed statistic and kill criteria (net t >= 3.0 in both windows, drop-5 t >= 2.0, mean net > 0 in both).
- Single groups: S1 every new 13D; S2 new 13D with no other new 13D on the stock in the prior 365 days; S3 new 13D on a
  stock trading $1M+ a day; S4 new 13D by a repeat filer (5+ first 13D filings in the prior 3 years, counted on the
  filing date); S5 new 13G (comparison, passive holders); B1 a 10% holder's own Form 4 purchase of $1M+; I1 officers and
  directors, score 4+; H1 House purchases (2023 on).
- Combinations, event = the day the second group's filing arrives while the first is at most N days old: C1 insider
  purchase + new 13D, 30 days; C2 the same, 90 days; C3 insider + House, 90 days; C4 insider + 10% holder $1M+, 30 days;
  C5 any 2 of the 4 groups, 30 days; C6 any 2 of the 4 groups, 90 days; C7 score 4+ insider + new 13D, 90 days;
  C8 all C6 events on stocks trading $1M+ a day.
- "ASAP" cannot be traded in history for 13D (no publication times stored); reported instead: the move on the filing day
  and the gap into the next open = what is already gone before the next open (an upper bound, not a result).
- 13F holdings of famous funds are out: published up to 45 days after the quarter, and no free CUSIP-to-ticker map.
  The Senate is out: no free machine-readable source. About 130 rules tried in all by now.

## Addendum 2026-12-05 15:42 - follow-the-big-buyers result (results/follow_study.json)
0 of 16 rules pass at any hold. 10,969 first 13D filings matched to a stock (580 by reading the header), 5,871 stock-days
priced from 2016. S1 every new 13D: -0.8% / -2.7% net at 63 days (t -0.9 / -2.4), -3.7% / -7.1% at 252 days. S4 repeat
filers -0.3% / +1.2% (t -0.5 / 1.2). S5 new 13G 0.0% / -1.6%. B1 10% holders $1M+ +2.5% / -1.5%. C1 insider + 13D in 30
days +1.0% / +2.6% (t 1.0 / 1.2), typical -3.3%. C5 any 2 of 4 groups in 30 days +2.2% / -1.0%. C3 insider + House -1.5%.
Seen in the same output, not a test: the stock has already moved before the next open. New 13D on a $1M+ stock: filing
day +1.0% / +1.9% vs IWM, then a gap of +0.6% / +1.2% into the next open. Insider buys, score 4+ on $1M+ stocks: filing
day +3.0% / +0.8%, gap +1.1% / +1.6% (typical +0.6% / +0.9%), against a round-trip cost of 0.36%.

## Addendum 2026-12-05 15:42 - "ASAP": buy at the real ask 2 minutes after publication, any session; written BEFORE computing
The earlier publish-time test covered only Form 4 filings accepted 09:30-15:50 (29% of them); 62% are accepted after
16:00 and were never tested, and no 13D was. My goal is exactly this entry (`python -m insider.asap`).
- Samples, fixed seed 9: 700 insider events per window (officers/directors, score 4+, stock trading $1M+ a day) and 500
  new-13D events per window (stock trading $1M+ a day); windows 2016-21 and 2022 .. 2026-09.
- Publication time = the SEC acceptance time in the filing header (the earliest accession of that stock and filing date).
- Entry = the ask of the first national best quote at or after acceptance + 2 minutes, whatever the session (regular,
  after-hours 16:00-20:00, pre-market 04:00-09:30). Skipped, as a trader would: quoted spread above 5% of the mid at
  that moment, or no two-sided quote. The skipped share is reported.
- Exits: X0 the next regular open (only for entries outside regular hours); X1, X5, X21, X63 = the close of the 1st, 5th,
  21st, 63rd regular session after the entry. Exit cost = half the measured regular-hours spread + 0.05%. Benchmark = IWM
  from its last regular close before the entry to the same exit. Statistic and kill criteria as always (net t >= 3.0 in
  both windows, drop-5 t >= 2.0, mean net > 0 in both), on monthly cohorts.
- Rules: F1 insider events, every session; F2 insider events published outside regular hours; F3 insider events published
  09:30-15:50; A1 13D, every session; A2 13D outside regular hours; A3 13D 09:30-15:50. Each at X0 (F2, A2 only), X1, X5,
  X21, X63. Baseline on the same events: entry at the open after the filing date.
- Known limit: a quote is not a fill. After-hours size at the ask is small (often 100 shares); no size is claimed.
  About 150 rules tried in all by now.

## Addendum 2026-12-05 16:10 - ASAP result (results/asap_study.json)
0 of 26 rule-exits pass. 2,400 filings sampled, 2,389 with a publication time and a two-sided quote; the quoted spread
was above 5% for 41% of the insider entries and 46% of the 13D entries (skipped), leaving 828 and 538 trades.
Insider buys published outside regular hours, bought at the ask and sold at the next regular open: -0.9% / -1.0% per
trade (t -5.8 / -6.9), 25% won. Held 5 sessions: +0.1% / -0.8%; 63 sessions +0.3% / -2.1%. Every session together, 5
sessions: +0.4% / -0.6% (t 0.8 / -2.0). New 13D outside regular hours, sold at the next open: -1.3% / -1.5%, 18% won.
Why: two minutes after publication the after-hours ask is already about 2% above the last regular close (typical
+2.3% insider, +1.6% 13D) with a typical spread of 1.9% among the entries taken, which is more than the stock gains by
the next open. Entering faster than the next open is worse than waiting for it. Both my levers (more buyer groups,
faster entry) are closed on free data.

## Addendum 2026-12-05 16:23 - "stocks that can do 5-10x", written BEFORE computing
My request: "I want stocks that can do 5-10x." This is a search for rare outcomes, not a mean-return rule, so the
measure is the hit rate of a profile and what the rest of its basket did (`python -m insider.multibagger`).
- Outcome, from the entry (open after the list date or the filing date) over 504 trading days (2 years); also 252 and
  756: "5x" = the adjusted close stays at or above 5 times the entry for 5 closes in a row at some point; "10x" and "2x"
  likewise. The 5-close rule keeps single bad prints out; the 20 largest cases are read by hand. Returns stop at a
  ticker-reuse gap; a stock that stops trading keeps its last close.
- Also per profile: share that lost half or more at the end of the window, typical (median) end result, mean end result,
  and a basket that sells at 5x and otherwise holds to the end (net of the measured spread, vs IWM; Newey-West t on
  monthly cohorts).
- Windows: entries 2016-01 .. 2021-12 (primary) and 2022-01 .. 2024-09 (hold-out: the last entry month whose 2 years
  are over). 252-day outcomes use entries to 2025-09.
- Base rate: every stock at every month-end with a close of $0.50+ and $100k+ traded a day, by price band (below $1,
  $1-2, $2-5, $5-10, above $10) and also split by drawdown from the 252-day high.
- Profiles, all on officer/director purchase events unless said: M1 price $0.50-$5; M2 M1 + 2 or more insiders in 30
  days; M3 M1 + score 4+; M4 M1 + stock 70%+ below its 252-day high; M5 M1 + above its 200-day average; M6 M1 + CEO or
  CFO buying $100k+; M7 M1 + drug or biotech company by name; M8 any price, score 4+ (reference); M9 new 13D on a stock
  at $0.50-$5 (not insider events); M10 M1 + stock up 30%+ in the prior 63 days; M11 M1 + holding raised 10%+;
  M12 month-end stocks at $0.50-$5 with no insider purchase in the prior 90 days (comparison); M13 M1 + price below $2;
  M14 M4 + M2.
- A profile "finds 5x stocks" only if its 2-year 5x rate is at least 3% AND at least twice the base rate of month-end
  stocks in $0.50-$5, in BOTH windows, with 300+ events in each. A profile is "worth owning as a basket" only under the
  fixed kill criteria on the sell-at-5x basket (net t >= 3.0 in both windows, drop-5 t >= 2.0, mean net > 0 in both).
- What is shown on the page: the profile with the highest primary-window 5x rate among those with 300+ events, with its
  hold-out numbers printed beside the list whether or not it passes. No tuning after seeing the hold-out.
  About 165 rules tried in all by now.

## Addendum 2026-12-05 16:40 - "stocks that can do 5-10x" result (results/multibagger_study.json)
One change after the first run, before any profile was compared: the first run's largest "winners" were not real
(100-300x in a day: bankruptcy re-issues under the same ticker such as OAS, GPOR, WLL, VAL, WW; reverse splits Alpaca never
adjusted; reused tickers). Rule added: every path stops the day before a one-day adjusted close jump of 3x or more
(690 such jumps in the panel). This also throws away real one-day triples, so the figure that keeps jumps followed by
10x higher volume is stored beside it (shown profile: 14.3% / 9.8% against 14.2% / 9.8%, no difference).
Results at 504 days, entries 2016-21 / 2022-01 .. 2024-09:
- Base rates, month-end stocks: above $10: 5x 0.7% / 0.9%. $0.50-$5: 5x 6.7% / 4.7%, 10x 2.0% / 1.1%, lost half or more
  39% / 46%, typical result -28% / -43%, sell-at-5x basket vs IWM -3.8% / -27.1% (t -0.9 / -8.0). Below $1: 5x 12.3% /
  6.6%, lost half 47% / 62%.
- "Finds 5x" (pre-registered bar): 1 of 14 profiles, M10 (officer/director purchase, $0.50-$5, stock up 30%+ in 63
  days): 851 / 439 cases, 5x 14.2% / 9.8% (bar: 13.4% / 9.4%, so barely in the hold-out), 10x 7.4% / 1.4%, doubled 45% /
  34%, lost half 22% / 39%, typical result +1.6% / -32.5%. Winners were 36 of 306 stocks, then 18 of 209.
  By entry year the 5x share runs from 0% (2021) and 2% (2016, 2022) to 37% (2019) and 22% (2024): the rate is mostly
  the market of the following 2 years. M10 is also the pre-registered "shown" profile (highest primary 5x rate, 300+).
- Near misses, not passes: M13 below $2 12.7% / 8.3%; M4 70% below the high 13.3% / 6.3%; M14 13.9% / 6.7%; M5 above the
  200-day average 10.1% / 8.9% with the fewest losers (lost half 26% / 28%).
- Insider buying alone: M1 7.7% / 5.8% against 6.7% / 4.5% for cheap stocks with no insider purchase (M12). Drug and
  biotech names (M7) 5.9% / 5.8% with the worst basket (t -4.3 / -5.3). New 13D (M9) 6.2% / 2.5%.
- Basket test under the fixed kill criteria: 0 of 14 pass. M10: +49% (t 1.9) / -5.5% (t -0.3); M5 +28% / +10% (t 1.5 /
  0.0).
- 252 days: M10 5x 11.3% / 5.4%; 756 days 18.6% / 11.3% with 274 hold-out cases (below the 300 bar).
Verdict: a profile that contains more 5x stocks exists; a way to make money from it is not shown. The page lists today's
M10 matches with these odds and results/x5_ledger.csv tracks them forward (peak multiple, 5 closes in a row).
Side finding for the earlier studies: the same jumps are in their returns (capped at +500%). Re-computed with the cut,
not re-run: all purchases, 252-day excess +4.0% / +3.3% -> +4.4% / +3.6%; Best 20 at 63 days +1.9% / +1.4% (t 2.2 /
1.3) -> +2.1% / +1.5% (t 2.4 / 1.4); no rule changes side. About 165 rules tried in all by now.

## Addendum 2026-12-05 19:45 - "most recent, not already pumped" list (Fresh 20), written BEFORE computing
My request: "be able to tell and show the most recent not already pumped stocks", with an indication of the entry, and a
page without anything extra. The list I ask for is fixed here before its history is computed, and it is shown whatever
the result, as the Early 20 was (my requirement, not a claim of an edge).
- Fresh 20 (rule U, the page's default list): Best 20 eligibility (score 4+, an officer or director buying, $1M+ traded a
  day, no funds, price check) AND last close no more than 5% above the insiders' price (the Early gate, unchanged) AND the
  stock up less than 30% over the prior 63 trading days (30% = the "already moving" line fixed for profile M10). Stocks
  without 63 days of history are left out. Order: newest filing first, then score, insiders in 30 days, dollars. 20 names.
- Already tested and not repeated: I (early, newest first) -0.3% / +0.4% (t 0.0 / 0.5); K (early, last 10 days) +0.3% /
  +1.8% (t 0.1 / 0.6); L (at or below the insiders' price) +0.1% / -0.7%; M (already 10%+ above) +2.5% / +1.3%.
- New trials, same test as the Best 20 (monthly lists 2016-02 .. 2026-08, top 20, next open, 63 days, measured spread,
  against matched stocks and IWM), same fixed kill criteria:
  U as above; V = U inside $0.50-$10 (the page's price switch); W = U with the 63-day line at 15%; X = U and up less than
  15% over the prior 21 days; Y = U ordered as the Best 20 (trend, groups, score, ...) instead of newest first;
  Z = control, the stocks the 63-day line removes (early gate, up 30%+ in 63 days, newest first).
- Entry indication on the page (display only, nothing new to test): the price band the insiders paid in the last 30 days
  drawn on the chart, and per row whether the last close is below, inside or above that price. Earlier result that goes
  with it: buying at or below the insiders' price (L) did not beat buying above it (M).
- Alert rules are set from results already on file, no new test: score 4+ filings (63 days +0.8% / +1.3%, 252 days +4.8% /
  +4.0% after costs; scores 0-3 about zero), an officer or director among the buyers (Best 20 eligibility); new 13D
  (-0.8% / -2.7% after the next open) and House purchases (dead) alert only for watchlist stocks.
  About 171 rules tried in all after this.

## Addendum 2026-12-05 20:03 - Fresh 20 result (results/best20_study.json, rules U-Z)
127 monthly lists, top 20, next open, 63 days, measured spread, against matched stocks; 2016-21 / 2022-26:
- U Fresh 20 (shown): -0.1% / -0.7% (t 0.10 / -1.14), typical pick -0.8% / -1.7%, 48% / 45% of picks won, 38% of hold-out
  lists won, against IWM -0.5% / -2.0%. Not proven; flat to negative.
- Z control, the stocks the 63-day line removes (182 + 132 picks): +4.9% / +7.4% (t 1.83 / 1.98, worst list -63% / -43%).
  Few picks and not a pass, but the direction is against my premise: what had already run did better.
- V inside $0.50-$10: -2.6% / -0.3%. W line at 15%: -0.2% / -0.9%. X also under 15% in 21 days: -0.2% / -0.8%.
  Y ordered as the Best 20: +0.4% / -0.4%. 0 of 6 pass.
Shown as fixed above: the Fresh 20 is the page's default list (my requirement), with these numbers in its note. The Early
20 view is removed from the page (same gate without the run-up line); its ledgers keep running. Forward ledgers:
results/fresh20_ledger.csv, results/fresh20_low_ledger.csv (first list 2026-12-04). About 171 rules tried in all.
Not changed after seeing the result: gate, 30% line, order, list size.

## Addendum 2026-12-05 20:21 - "no stocks that had stock splits", written BEFORE computing
My request: "I don't want stocks that had stock splits."
- Split in the history test: a change of 15% or more, between two consecutive bars of one listing (gap of 20 bars or less),
  in the ratio raw close / adjusted close. Ratio up = reverse split (nothing else moves it up). Ratio down = forward split;
  this also catches a one-day cash payout of 13%+ of the price, which is rare and cannot be separated because only raw and
  fully adjusted bars are stored. Stock dividends below 15% do not count. Only splits before the list date are used (no
  lookahead). History starts 2016-01, so "ever" means since 2016 or since the listing began.
- Split on the page: the same 15% line on raw against split-adjusted monthly bars since 2016 (no payout problem there).
- Page rule, fixed now and shown whatever the result (my requirement): every Top list view leaves out a stock with any
  split, forward or reverse, since 2016. The Entry box names the split for any ticker opened.
- Trials, same list test and same kill criteria as before (monthly lists, top 20, next open, 63 days, measured spread):
  Fresh 20 (U) and Best 20 (G) under each gate = kind {any, reverse, forward} x lookback {since 2016, 5 years, 2 years,
  1 year}: 24. Controls, the same two lists built only from stocks WITH a split (any, since 2016): 2. The $0.50-$10 lists
  V and O under the page rule: 2. Score 4+ officer/director purchase events with against without a reverse split since
  2016, 63 and 252 days: 2. 5-10x (504 days): profile M10 without any split, M10 without a reverse split, M10 with a
  reverse split, and the $0.50-$5 month-end base rate with and without a reverse split: 5.
  35 trials, about 206 rules in all after this.
- Forward ledgers: no row of the first lists (2026-12-04) has been entered yet. The list ledgers are rebuilt under the page
  rule before the first entry; the files recorded without it go to D:\_to_delete. The score ledger (toplist_ledger.csv)
  is not a page list and stays as it is.

## Addendum 2026-12-05 20:36 - "no stocks that had stock splits" result (results/split_study.json)
- 0 of 35 trials pass. The panel holds 2,424 reverse and 633 forward splits; 11.8% of list candidates had one.
- Page rule (any split since 2016): Fresh 20 -0.1% / -0.6% net (t 0.2 / -1.3), was -0.1% / -0.7%; Best 20 +2.0% / +1.2%
  (t 2.4 / 1.2), was +1.9% / +1.4%. All 24 kind x lookback gates stay within 0.2 points of the ungated lists.
- Controls, lists built only from split stocks: Fresh +0.3% / -0.1% (typical pick +0.1% / -3.3%, worst list -40%);
  Best +0.7% / -2.0% (typical pick -0.3% / -4.0%). $0.50-$10 under the rule: Fresh -1.9% / -0.6%, Best +1.5% / +3.0% (t 0.4 / 1.3).
- Score 4+ purchases with a reverse split behind the stock: typical result -2.9% / -8.9% at 63 days, -16.7% / -16.8% at 252
  days (without one: -1.4% / -1.1% and -3.8% / -4.1%).
- 5-10x: profile M10 without any split 15.4% / 8.8% reached 5x (typical case +11% / -33%, basket t 2.2 / -0.2, not a pass);
  cheap month-end stocks with a reverse split lost half or more 58.6% / 63.4% of the time (36.0% / 42.3% without one).
- Reading: the rule is my requirement and is applied as fixed above; it is not an edge. A reverse split marks a worse
  group, a forward split is neutral. Applied 2026-12-05 20:33: the six list ledgers and the 5-10x ledger were rebuilt under
  the rule before any entry; the earlier files are in D:\_to_delete\20261205_insider_ledgers_before_split_rule. Today
  151 of 645 price-checked stocks of the last 30 days had a split (47 of the 230 with score 4+).

## Addendum 2026-12-05 21:05 - "near the low, then 5x" (IOVA, KC, FLNA, JMIA), written BEFORE computing
My request: "Check for stocks like IOVA, KC, FLNA, JMIA they were near all time or some year lows and then 5x their price.
Find a pattern." Looked at first, prices only (no rule computed): all four fell 97-99.7% from a 2021 high to an all-time
low at $0.43-$1.90, none had a reverse split, the last 63 days into the low were -52% to -70%, the first close 30% above
the low came 4 to 21 bars later, and the three older ones first closed above the 200-day average at 1.5-2.1 times the low
with 4-6x still ahead. KC and JMIA are foreign listings with no Form 4, so insider buying is not common to the four.
Study `python -m insider.rebound`, every stock in the price panel, same outcome and windows as the 5-10x study (5x = 5
closes in a row at 5 times the entry within 504 days, entry = next open, paths cut at one-day 3x jumps, entries 2016-21 and
2022-01 .. 2024-09; 252-day figures with entries to 2025-09 beside them).
- Low day: a close that is the lowest of the listing since 2016 with 252+ bars of history ("all-time"), the lowest of the
  last 756 bars with 504+ bars of history ("3-year"), or of the last 252 bars ("1-year"). The low price is the close of the
  last low day; nothing later than the event day is used.
- Events (one per stock, trigger and low type in 126 bars; price $0.50+, $100k+ traded a day):
  A close within 15% of the low at a month-end, low 63 bars old or less; B first close 30%+ above the low, low 21 bars old
  or less; C first close 50%+ above the low within 63 bars; D first close above the 50-day average, low 63 bars old or
  less; E first close above the 200-day average, low 252 bars old or less; F first close at 2 times the low within 126 bars.
  6 triggers x 3 low types = 18 plain sets.
- One-factor levers, on the six all-time-low sets (16 x 6 = 96 cells): fell 90%+ from the highest close since 2016 to the
  low; fell 70-90%; fell 50%+ in the 63 bars into the low; no reverse split; reverse split; price $0.50-$2; $2-$5; $5+;
  $5M+ traded a day; under $1M; officer or director purchase filed in the prior 90 days; dollar volume doubled against 63
  bars earlier; small-cap index (IWM) above its 200-day average; below it; highest close since 2016 was $20+; the fall from
  high to low took 252+ bars.
- Combinations = the four stocks' shape. Core = all-time low + fell 90%+ + no reverse split + price $0.50-$5 at the event.
  R1 core + B; R2 core + C; R3 core + D; R4 core + E; R5 core + F; R6 core + A; R7 R1 + fell 50%+ in the last 63 bars;
  R8 R1 + $5M+ traded a day; R9 R1 + officer or director purchase in the prior 90 days; R10 R4 + $5M+ a day; R11 R1 + former
  high $20+; R12 R4 + former high $20+. 12 combinations. 126 trials in all, about 332 rules after this.
- Bars, fixed: a set "finds 5x stocks" only if its 504-day 5x rate is at least 3%, at least twice the rate of all month-end
  stocks at $0.50-$5, AND at least 1.5 times the rate of month-end stocks in the same price bands (below $1, $1-2, $2-5,
  $5-10, above $10, weighted as the set is), in BOTH windows, with 300+ events in each. A set is "worth owning" only under
  the fixed kill criteria on the sell-at-5x basket (net t >= 3.0 in both windows, drop-5 t >= 2.0, mean net > 0 in both).
  With 126 trials some sets clear a rate bar by luck; the count of passes is read against that.
- Also printed whatever the result: the result by entry year for the R set with the highest primary 5x rate (300+ events),
  the day each trigger fired for the four named stocks and what followed, and the stocks that match that R set today.
  The page is not changed.

## Addendum 2026-12-05 21:40 - "near the low, then 5x" result (results/rebound_study.json)
- 0 of 126 sets "find 5x stocks" under the bars; 0 baskets pass. Base rate (month-end, $0.50-$5): 6.7% / 4.7%.
- The four stocks' shape, R1 (all-time low, fell 90%+, no reverse split, $0.50-$5, 30% bounce within 21 bars): 488 / 979
  events, 5x 20.1% / 6.8% (same-price stocks 8.5% / 5.1%), lost half or more 34% / 51%, typical result +1% / -51%, basket vs
  IWM +37% / -25% (t -0.1 / -17.7). R7 (R1 + fell 50%+ in the last 63 bars; highest primary rate with 300+ events):
  21.4% / 7.2%, typical +6% / -59%. With an officer or director purchase in 90 days (R9, 124 / 212 events): 24.2% / 8.0%.
- By entry year (R7): 2018 0%, 2019 10%, 2020 35% (63 of the 78 primary-window winners), 2021 0%, 2022 5%, 2023 9%,
  2024 9%. 252-day 5x rate with entries to 2025-09: 3.5%.
- Levers on the 30% bounce: fell 90%+ 17.6% / 5.8% (70-90%: 10.4% / 2.2%); price under $2 14.8% / 6.5%; reverse split
  9.1% / 4.1% with a typical result of -51% / -77% (no reverse split 9.1% / 4.4%, typical +35% / -43%); insider purchase
  10.0% / 5.8%; $5M+ a day 8.5% / 3.7%; volume doubled 6.7% / 3.7%; market below its 200-day average 11.5% / 3.7%, above
  5.5% / 5.2% (the sign flips between windows).
- The four themselves: the bounce signal fired at the real lows (IOVA 2025-06-09 at 2.21 -> 6.3x, JMIA 2025-04-23 at
  2.27 -> 6.2x, KC 2022-10-21 at 2.50 -> 3.6x within 2 years and 5x only after 559 bars, FLNA 2026-09-22 at 1.03 -> a lower
  low since), and also one low earlier on IOVA (2023), KC (2022-03) and JMIA (2023) with 1.6x to 3.9x and then a new low.
- Reading: the shape is real as a description (deep fall, cheap, no reverse split, sharp bounce) and common: about 30
  such events a month in 2022-24, of which 7 in 100 reached 5x and 51 in 100 lost half or more. What decided the 5x rate
  was the year, not the shape. Not an edge; the page is not changed.

## Addendum 2026-12-05 22:00 - Best 20 without run-up stocks, written BEFORE computing the new numbers
My objection to the Best 20 view: "Why do we have the ones that are run up???" (OBIO moved +78%, PEPG ran +43%).
- Page rule, fixed now (my requirement, shown whatever the result): the Best 20 view becomes the Best 20 order (G) on the
  Fresh gate: last close no more than 5% above the insiders' price AND up less than 30% over the prior 63 days. That is
  rule Y, already tested (+0.4% / -0.4%). Its $0.50-$10 switch is a new rule "1" = Y inside $0.50-$10.
  The All view opens with "Not run up" on. The 5-10x view keeps its tested profile, which requires a 30%+ rise.
- New trials: rule 1 (63 days, same list test and kill criteria); Y and 1 under the no-split page rule: 3. About 335 rules.
- Ledgers: results/calm20_ledger.csv and calm20_low_ledger.csv start with the next list; the Best 20 (G, O) ledgers keep
  running in the background as the Early 20 ledgers do.

## Addendum 2026-12-05 23:15 - Best 20 without run-up stocks, result
- Rule 1 (Y inside $0.50-$10): -1.4% / -0.0% net (t -0.79 / -1.31), typical pick -3.2% / -1.9%. Not a pass.
- Under the no-split page rule: Y -0.1% / -0.4% (t 0.2 / -1.1); rule 1 -1.3% / -0.1% (t -0.7 / -1.2). Not a pass.
- For reference, already on file: Y +0.4% / -0.4%; the same ranking with run-up stocks left in (G) +1.9% / +1.4%, inside
  $0.50-$10 (O) +1.6% / +2.0%. Leaving run-up stocks out lowered the past result in every version; it is applied as my
  requirement. Page rebuilt 23:09: the Best 20 view's largest gap to the insiders' price is 3.9%, largest 63-day rise 20%.

## Addendum 2026-12-05 23:45 - "not already super high, not low volatility, not 5-10%", written BEFORE computing
My words: "What other rules would you implement. I don't want stocks that are already super high and low volatility, I
don't want 5-10%." Read as: the lists should hold stocks that are far from their highs, move a lot, and can make a large
move; a list whose picks move 5-10% is not wanted. Thresholds set from today's lists only (how many stocks remain), no
outcome looked at.
- Features, known at the list date: `off_high` = last close against the highest close of the prior 252 bars; `vol63` =
  standard deviation of the last 63 daily log returns x sqrt(252).
- Page rule, fixed now and shown whatever the result (my requirement): Fresh 20, Best 20 and the All view leave out a
  stock that is less than 20% below its 52-week high or whose volatility is below 40% a year (about 2.5% a day). The
  earlier gates stay (score 4+, officer or director, $1M+ a day, no funds, no split, not run up). The 5-10x view is not
  changed.
- Study `python -m insider.movers`, monthly lists as before (127 lists, top 20, next open, no split, not run up), for the
  Fresh order (U) and the Best order (Y), each gate applied before ranking. Gates (22): H1 20%+ below the 52-week high,
  H2 30%+, H3 50%+; V1 volatility 40%+, V2 60%+, V3 80%+; HV = H1 and V1 (the page rule), HV2 = H2 and V2, HV3 = H3 and
  V3; S1 under $20M traded a day; P1 price under $20; C1 CEO or CFO among the buyers; T1 above the 200-day average; T2
  below it; B1 up over the last 21 days; L1 within 20% of the 52-week low; D1 50%+ below the highest close since 2016;
  HV + T1; HV + B1; HV + C1; HV + P1; and no gate (reference). 42 trials; plus HV, HV2, HV3 on every eligible purchase
  without the top-20 cut: 3; plus HV on the two $0.50-$10 lists (rules V and 1): 2. 47 trials, about 382 rules in all.
  (Count corrected and the two $0.50-$10 trials added at 23:55, still before anything was computed.)
- Outcomes: the 63-day list test with the fixed kill criteria (net t >= 3.0 in both windows, drop-5 t >= 2.0, mean net > 0
  in both), and what I asked about, the size of the moves over 252 days from the next open (entries 2016-21 and
  2022-01 .. 2025-09, paths cut at one-day 3x jumps): share that reached +50% (5 closes in a row at 1.5 times the entry),
  share that doubled, share that ended 30% or more down, share that ended 50% or more down, typical end result.
- A gate "holds more big movers" only if its +50% share is at least 1.25 times the ungated list's in BOTH windows. A gate is
  "worth owning" only under the kill criteria. The share of large losers is printed beside every +50% share.

## Addendum 2026-12-06 00:22 - result of "not near the high, not low volatility"
`python -m insider.movers`, results/movers_study.json, RESULTS.md section "Not near the high, not low volatility".
47 trials as planned, nothing added or dropped. 32 gates hold more big movers (50%+ share at least 1.25 times the ungated
list's in both windows); 0 pass the kill criteria.
- Page rule (HV) on the Fresh 20: gained 50%+ within a year 25% / 22% without it, 38% / 33% with it; doubled 8% / 9% and
  16% / 14%; ended 30%+ down 16% / 20% and 33% / 31%; typical year result +6.2% / +2.1% and -3.9% / -6.6%; 63-day net
  -1.6% / -1.4% (t -1.0 / -2.0). Best 20: 22% / 22% to 38% / 33% gained 50%+, 13% / 16% to 32% / 31% ended 30%+ down.
- Stronger gates raise both tails (HV3: 46% / 42% gained 50%+, 40% / 43% ended 30%+ down, typical -11% / -17.5%).
- Above the 200-day average: fewest losers (11% / 8%) and fewest movers (16% / 16%). Page rule + above the 200-day average:
  47% / 43% and 29% / 14% on 96 / 61 picks, t 0.2 / 1.2: too few cases, not a pass, not put on the page.
- "Every eligible purchase" rows in 2016-21 are dominated by the 2020-04 list (356 of 1,595 page-rule purchases).
The page rule is applied as fixed above (my requirement, not an edge). The four page ledgers (fresh20, fresh20_low,
calm20, calm20_low) held no entered trade and were restarted under the rule on 2026-12-06; the old files are in
D:\_to_delete\20261206_insider_ledgers_before_mover_rule. About 382 rules tried in all.

## Addendum 2026-12-06 07:32 - short interest, written BEFORE computing
My question: "Would it be smart to add like short interest or metrics that is important to see how much % of a stock
shorted?" Nothing below has been computed; only the data sources were checked (file formats, first dates).
- Data, free: FINRA consolidated short interest, twice a month, settlement dates from 2018-01-12 (cdn.finra.org, all
  exchanges); SEC XBRL frames for shares outstanding (dei EntityCommonStockSharesOutstanding, us-gaap
  CommonStockSharesOutstanding where the first is missing), matched by issuer CIK. Float is not free, so "% shorted" is
  short interest / shares outstanding.
- Known at the list date: a FINRA report counts from its settlement date + 14 calendar days (FINRA publishes about 7
  business days after settlement); a share count counts from its date + 15 days. `si_pct` = latest short interest / latest
  share count (dropped when above 100% or the share count is older than 400 days); `dtc` = FINRA days to cover of that
  report; `si_chg` = short interest against the report two before it (about a month).
- Study `python -m insider.shorts`: the monthly lists as the page builds them now (no split, not run up, 20%+ below the
  52-week high, volatility 40%+), top 20, next open, events with si_pct and dtc known only. Windows: 2018-03 .. 2021-12 and
  2022-01 on (63-day test), move sizes over 252 days with entries to 2025-09 as in the movers study.
- Gates (12) on the Fresh order and the Best order: S1 si_pct 5%+, S2 10%+, S3 20%+, S4 under 2%; D1 dtc 5+, D2 10+, D3 under
  2; R1 short interest up 20%+ in a month, R2 down 20%+; X1 = S2 and D1 ("squeeze setup"); X2 = S2 and up over the last 21
  days; X3 = S2 and R1. 24 trials. Plus S2, S3, D2 on every eligible purchase without the top-20 cut: 3. Plus S2 and S4 on
  the Fresh and Best lists without the 20% / 40% rule: 4. 31 trials, about 413 rules in all.
- A gate is "worth owning" only under the fixed kill criteria (net t >= 3.0 in both windows, drop-5 t >= 2.0, mean net > 0
  in both). "More big movers" as in the movers study (50%+ share at least 1.25 times the ungated list's in both windows),
  with the share of large losers beside it.
- Page, fixed now: the short interest is shown whatever the result (% of shares, days to cover, change in a month, report
  date) in the Entry box and as one list column. No list or alert is gated by it unless a gate passes.

## Addendum 2026-12-06 07:43 - result of the short-interest test
`python -m insider.shorts`, results/shorts_study.json, RESULTS.md section "Short interest". 31 trials as planned, nothing
added or dropped. 213 FINRA reports 2018-01-12 .. 2026-11-13, no gap; short interest and share count known for 90% of the
eligible purchases. 0 pass the kill criteria; 2 hold more big movers (10%+ short on the lists without the 20% / 40% rule).
- Fresh 20, 10%+ of shares short: +1.8% / -3.9% net (t -0.6 / -2.1), typical pick -2.0% / -6.0%, against -2.3% / -1.0%
  for the whole list. 20%+ short: +4.4% / -7.2% on 82 / 31 picks. Under 2% short: -2.3% / -2.6%.
- Days to cover 5+: -2.1% / -0.1%; 10+: -2.7% / +1.1%; under 2: -0.4% / +2.3% (t -0.4 / 0.1). Short interest up 20%+ in a
  month: -4.4% / -1.9%; down 20%+: +1.1% / -1.3%. 10%+ short with 5+ days to cover: +2.2% / -2.7% (t 0.6 / -1.1).
- Ended a year 30%+ down, 10%+ short: 35% / 40% against 36% / 31% for the whole list.
Page as fixed above: column "Short" and Entry box line "Short interest", information only. About 413 rules tried in all.

## Addendum 2026-12-06 07:52 - the company behind the purchase (size, dilution, profit, cash, value), written BEFORE computing
My words: "What would be another absolutely significant turn around improvement for the stock screener? I want absolute
golden mine here." Every rule so far used the filing and the price. Not yet used: the company's own figures. Published
work (Lakonishok and Lee 2001; Piotroski and Roulstone 2005; the net-issuance anomaly) puts the insider-purchase effect in
small, cheap, non-diluting companies. Nothing below has been computed.
- Data, free: SEC XBRL frames (one request per figure per period, every filer): shares outstanding and
  StockholdersEquity and CashAndCashEquivalentsAtCarryingValue per quarter 2015-2026; NetIncomeLoss and
  NetCashProvidedByUsedInOperatingActivities per fiscal year 2014-2025. Matched by issuer CIK.
- Known at the list date: a share count 15 days after its date; a quarter-end balance 60 days after the quarter end; a
  fiscal-year figure 100 days after the year end. A figure older than 500 days (annual: 800 days) is unknown.
- Features: `mcap` = shares x last close; `buy_pct` = dollars bought in the filing / mcap; `dil` = share count now against
  the count 9 to 15 months earlier - 1; `bm` = equity / mcap; `profit` = last fiscal year's net income > 0; `cfo` = last
  fiscal year's operating cash flow > 0; `runway` = cash / (- operating cash flow) in years when cfo is negative;
  `ey` = net income / mcap.
- Gates (20): M1 mcap under $300M, M2 $300M-$2B, M3 $2B+; P1 buy_pct 0.05%+, P2 0.2%+; N1 dil at most +2% (no dilution),
  N2 dil at most -2% (buying back), N3 dil 20%+ (diluter); V1 bm 0.5+, V2 bm 1.0+ (below book), V3 bm under 0.2 or negative
  equity; F1 profit, F2 cfo, F3 a loss; C1 cfo positive or runway 2+ years, C2 runway under 1 year; E1 ey 5%+;
  Q1 = F1 and N1; Q2 = F1 and N1 and V1 ("quality value"); Q3 = M1 and F1.
- Sets: (a) the Fresh order as the page builds it now (no split, not run up, 20%+ below the high, volatility 40%+), top
  20; (b) the Fresh order without the 20% / 40% rule, top 20; (c) every eligible, not-run-up purchase, no split, no top-20
  cut. Each set keeps only events with mcap, equity and net income known; "none" = the set without a gate.
- 20 gates x 3 sets x 2 horizons (63 days = the fixed test; 252 days = second reading, same criteria, entries to 2025-09):
  120 trials, about 533 rules in all. Windows 2016-21 / 2022-26 as always.
- Kill criteria unchanged: net t >= 3.0 in BOTH windows, drop-5 t >= 2.0 in both, mean net > 0 in both. Move sizes over
  252 days (gained 50%+, doubled, ended 30%+ down, typical result) are printed beside every row.
- Fixed now, whatever the result: the Entry box gets one line "Company" (market cap, share count change in a year, profit
  or loss last year, cash runway) as information; no list column. A gate that passes gets a forward ledger and a mark on
  the page, and is called proven only after the forward trades; it does not replace my list rules by itself.

## Addendum 2026-12-06 07:54 - any stock, not only insider purchases; written BEFORE computing
My words, right after the addendum above: "IT doesn't have to be insiders or anybody buy I just want a stock screener
golden mine". The insider sets above stay as written (120 trials). Added: the same company figures and the classic
published screens on EVERY stock in the price panel. Nothing has been computed; the figures are not downloaded yet.
- Hypothesis: a fixed screen on public company figures and price history selects stocks that beat comparable stocks after
  trading costs. Payer: for value / quality / issuance, investors who must sell or cannot hold (index and fund flows,
  forced sellers after bad news) and buyers of newly issued shares; for momentum, slow reaction to news. These premia are
  published and widely traded, so the prior that any survives costs in 2016-2026 is low.
- Universe, each month end 2016-02 .. 2026-08 (127 lists), known that day: $1M+ traded a day (20-day average), last close
  $1+, a liquidity / price cell, a next open; (A) no split in the last 330 trading days (the share count and the price must
  be on the same basis); (B) my list rules: no split since 2016, up less than 30% in 63 days, 20%+ below the 52-week high,
  volatility 40%+. Company figures by the CIK of the nearest Form 4 filing under that ticker (within 3 years); lags as in
  the addendum above; assets (quarterly, 60 days) added for two gates. Short interest as in the short-interest addendum
  (2018-03 on).
- Entry at the next open, equal weight, every stock the gate keeps (no top-N cut), hold 63 days (the fixed test) and 252
  days (second reading). Return = stock minus the average of all stocks in the same liquidity and price cell that day
  (`car`, the benchmark of every test here), minus the measured spread cost for a round trip. Monthly cohorts,
  Newey-West t. Printed beside it: gross of cost, against IWM, typical stock, and the 252-day move sizes.
- Gates (32). Price: G1 top fifth of 12-1 month momentum; G2 top tenth; G3 within 5% of the 52-week high; G4 bottom fifth
  of the 21-day return; G5 bottom fifth of 63-day volatility; G6 above the 200-day average. Company: G7 top fifth of
  equity / market cap (equity > 0); G8 top fifth of net income / market cap (income > 0); G9 profitable; G10 top fifth of
  net income / equity; G11 share count down 2%+ in a year; G12 share count up at most 2%; G13 share count up 20%+;
  G14 bottom fifth of asset growth in a year; G15 bottom fifth of (net income - operating cash flow) / assets; G16 market
  cap under $300M; G17 $300M-$2B; G18 $2B+; G19 bottom fifth of % of shares short; G20 10%+ of shares short; G21 an
  officer or director purchase with score 4+ in the last 90 days. Combinations: G22 profitable, top 40% equity / cap, top
  40% momentum; G23 top fifth of G8 and of G10; G24 profitable, cash flow > 0, cash flow > net income, share count up at
  most 2%; G25 G11, profitable, top 40% momentum; G26 G3, profitable, G12; G27 under $2B, profitable, top 40% equity /
  cap, G12; G28 G22 and G21; G29 G27 and G21; G30 top 40% of G8, profitable, % short below the median; G31 top fifth
  equity / cap, 50%+ below the 52-week high, cash flow > 0; G32 30%+ below the 52-week high, profitable, cash flow > 0,
  G12, volatility 40%+. Fifths and medians are taken across universe A on that day.
- 32 gates x 2 universes x 2 horizons = 128 trials; with the 120 above, 248 trials in this round, about 661 rules in all.
- Kill criteria, unchanged and applied to every row: net t >= 3.0 in BOTH windows (2016-21, 2022-26), drop-5 t >= 2.0 in
  both, mean net > 0 in both. For any survivor, before it is called anything: a per-year table (more than one losing year
  = regime, not edge), the same test inside each market-cap group, and the zero-cost reading.
- Fixed now: a failed test adds no list and no ticker names to the page or the answer. A survivor gets its own view, a
  forward ledger from the next list date, and is called proven only after the forward trades.

## Addendum 2026-12-06 08:20 - result: company figures and the all-stock screens

- Run as planned: 248 trials (120 on the insider sets, 128 on every stock), `python -m insider.company`,
  results/company_study.json. **0 pass. 0 reach even t 2 in both windows.** About 661 rules tried in all.
- Deviations from the plan, all decided without looking at which rows they help: (1) 116 month-end lists (2017-01 ..
  2026-08) instead of 127, because the 12-month lookback of momentum, dilution and asset growth has no data before 2016;
  (2) funds and trusts are left out of the all-stock universe by name; (3) share counts under 1 million are treated as
  errors (found after the first run through a live value: one filer reported 100 shares; both this study and the
  short-interest study were re-run, the counts 0 of 248 and 0 of 31 did not change); (4) under my list rules G3 and G26
  are empty by construction (a stock within 5% of its 52-week high cannot be 20%+ below it).
- Every stock, 63 days, net against comparable stocks, 2016-21 / 2022-26: whole universe -0.3% / 0.0%; momentum top fifth
  +0.8% / +0.8% (t 1.4 / 1.3, the best row); momentum top tenth +1.0% / +1.3% (t 1.3 / 1.4); low asset growth +1.0% /
  +0.8% (t 1.3 / 1.6); value +0.3% / +0.9% (t 0.0 / 1.6); profitable 0.0% / -0.1%; buybacks 0.0% / +0.3%; share count up
  20%+ -2.1% / -1.1% (t -1.1 / -0.7); market cap under $300M -0.6% / -0.5%; 10%+ short +0.8% / +0.3%; insider purchase
  -0.2% / +0.5%.
- Every stock, 252 days: momentum top fifth -0.3% / +3.9% (t 0.0 / 3.4); return on equity top fifth +3.6% / -1.1% (t 4.1 /
  -0.6); value +4.2% / +2.4% (t 0.6 / 1.6); share count up 20%+ -8.7% / -0.7%; insider purchase +3.4% / +2.8% (t 0.8 /
  2.8). 7 rows reach t 3 in one window, none in both. Gross numbers show the same picture: cost is not what kills them.
- Insider lists: no gate passes. On the page's Fresh 20 the figures separate the large losers (ended a year 30%+ down:
  whole list 34% / 31%, loss last year 40% / 37%, profitable 21% / 20%, share count up 20%+ 42% / 42%, under a year of
  cash 37% / 41%, market cap under $300M 40% / 44%, profitable without dilution 17% / 17%); the 63-day test of
  "profitable without dilution" is -2.1% / +0.4% (t -1.1 / 0.4), not a pass.
- As fixed beforehand: no list and no ticker names from this test. The page gets one Entry box line, "Company" (market
  cap, share count change, profit or loss, cash runway), as information about risk; nothing is gated on it.

## Addendum 2026-12-06 08:37 - "anything I can do 5-10x with through shares", written BEFORE computing
My question: "You want to explore anything I can do 5-10x with through shares?" The earlier 5-10x work looked only at
insider purchases (14 profiles) and at one price shape (126 sets). This round looks at every stock, with the company
figures, short interest and revenue that were not there before, a 5-year hold, and the ways to exit
(`python -m insider.fivex`, results/fivex_study.json).
- Hypothesis: some profile that can be seen on the day holds 5x stocks at twice the rate of stocks of the same price, and
  owning the whole profile beats the market. Payer: none is forced. The known effect runs the other way (buyers overpay
  for lottery-like stocks), so the prior is that the baskets lose.
- Outcome, as before: from the open after a month-end, "5x" = the split-adjusted close stays at or above 5 times the
  entry for 5 closes in a row within 504 trading days; "2x" and "10x" likewise; paths are cut at 3x one-day jumps and
  ticker-reuse gaps (multibagger.segments). Per profile: 5x / 10x / 2x rate, share that ended half down or worse, typical
  (median) end result, and the basket that sells at 5x and otherwise holds to the end, net of the measured spread, against
  IWM, Newey-West t on monthly cohorts.
- Universe A: every stock at every month-end 2017-01 .. 2024-09 with a close of $0.50+, $100k+ traded a day, no fund by
  name, no split in the prior 330 days. Universe B: A without any stock that had a split since 2016 (my rule). Windows:
  entries 2017-01 .. 2021-12 (primary), 2022-01 .. 2024-10 (hold-out).
- New data: revenue per fiscal year from SEC XBRL frames (Revenues, RevenueFromContractWithCustomerExcludingAssessedTax,
  SalesRevenueNet; the largest of the three), counted 100 days after the year end like net income.
- 48 profiles, fixed. Price and size: X1 $0.50-$5; X2 below $2; X3 $5-$20; X4 above $20; X5 market cap under $50M; X6
  $50M-$300M; X7 $300M-$2B; X8 $2B+. Company: X9 a loss last year; X10 profitable; X11 revenue up 30%+; X12 revenue up
  100%+; X13 revenue under $10M; X14 market cap under 1x revenue; X15 market cap above 10x revenue; X16 under 1 year of
  cash; X17 cash flow positive or 2+ years of cash; X18 share count up 20%+; X19 share count up at most 2%; X20 cash
  above half of the market cap; X21 equity above the market cap; X22 drug or biotech company by name. Price action: X23
  70%+ below the 52-week high; X24 within 20% of it; X25 top fifth of 12-1 month momentum; X26 up 30%+ in 63 days; X27
  volatility 80%+ a year; X28 volatility under 40%; X29 above the 200-day average. Short interest and insiders: X30 10%+
  of shares short; X31 20%+; X32 officer or director purchase with score 4+ in the last 90 days. Combinations: X33 market
  cap under $300M, revenue up 30%+, profitable; X34 market cap under $300M, revenue up 30%+, above the 200-day average;
  X35 $0.50-$5 and revenue up 30%+; X36 70%+ below the high and cash flow positive; X37 70%+ below the high and cash above
  half of the market cap; X38 20%+ short and up 30%+ in 63 days; X39 10%+ short and X32; X40 market cap under $300M, top
  fifth momentum, volatility 80%+; X41 X22, $0.50-$5, 2+ years of cash; X42 $0.50-$5 and up 30%+ in 63 days (the page's
  5-10x profile without the insider); X43 X42 and X32; X44 X42 and cash flow positive or 1+ year of cash; X45 X42 and
  share count up less than 20%; X46 revenue up 30%+ and X32; X47 market cap under $300M, profitable, within 20% of the
  high; X48 revenue up 30%+ and market cap under 2x revenue.
- Bars, fixed. A profile "finds 5x stocks" only if in BOTH windows: 5x rate at least 3%, at least twice the rate that
  universe A stocks of the same price band had in that window (bands below $1, $1-2, $2-5, $5-10, above $10; so a
  profile cannot pass by being cheap), 300+ events and 50+ different stocks. It is "worth owning" only under the fixed
  kill criteria on the sell-at-5x basket: net t >= 3.0 in both windows, drop-5 t >= 2.0 in both, mean > 0 in both.
- 5-year hold (1,260 trading days), same 96 rows, entries 2017-01 .. 2019-06 and 2019-07 .. 2021-10. The two halves
  share most of their years, so this is a description, not a test: no profile is called anything on it.
- Exits, on three fixed sets of universe A (X1, X42, X8): hold 504 days; sell at 5x; sell at 2x; stop (a close 30% under
  the entry sells at the next open, else sell at 5x); trailing stop (a close 50% under the highest close since the entry
  sells at the next open, no target). Net of the spread, against IWM over the same days. 12 trials, same kill criteria.
- Leveraged index funds, description only: TQQQ, UPRO, SPXL, SOXL, TECL, FAS, TNA, UDOW, LABU, CURE (3x funds that existed
  before 2016), every month-end, 504 and 1,260 days. Ten funds on one market are one bet, not ten: no pass or fail.
- Checks before any number is read: 3,000-9,000 stocks a list; the $0.50-$5 base rate of the earlier study (6.7% / 4.7%
  on 2016-21 / 2022-24) must come out within a few points; company figures as of the list date only.
- Trials: 96 + 96 + 12 + 1 = 205; about 866 rules in all.
- Fixed now: a failed test adds no list and no ticker names to the page or the answer; the page's 5-10x view keeps its
  profile. A profile that clears both bars gets a per-entry-year table first (0% years = the market, not the profile),
  then its own view and a forward ledger.

## Addendum 2026-12-06 08:45 - result: 5-10x on every stock (results/fivex_study.json)
- Run as planned, `python -m insider.fivex`. **0 of 96 profiles find 5x stocks under the bars. 0 baskets pass. 0 of 15
  exit rules pass.**
- Deviations: (1) the plan counted 12 exit trials; five exit rules on three sets are 15, so 208 trials, about 869 rules in
  all; (2) the first run stopped before writing anything because the price service refused a bars request ending today;
  the fund download now ends two days back, no number had been read; (3) the funds' largest fall from a high was added
  after their table was seen, as a description of risk; (4) negative revenue values are treated as unknown.
- Checks: 93 lists, 4,203 stocks a list on average (every list inside the 3,000-9,000 band); $0.50-$5 base rate 7.2% / 5.1%
  against 6.7% / 4.7% in the earlier study (which had 2016 and no fund or recent-split exclusion); company figures known
  for 75% of rows, revenue for 72%.
- Base rates, 504 days, 2017-21 / 2022-24: all stocks 2x 17% / 17%, 5x 2.0% / 1.9%, 10x 0.5% / 0.4%, ended half down
  18% / 19%. $0.50-$5: 5x 7.2% / 5.1%, ended half down 40% / 45%, typical end -30% / -39%. Below $2: 5x 9.9% / 6.1%, ended
  half down 46% / 52%. Above $20: 5x 0.4% / 0.7%. Market cap $2B+: 0.4% / 0.8%.
- Nearest to the "finds 5x" bar (times = against same-priced stocks): 10%+ short 5.3% / 3.4% (2.3 / 1.6 times); 10%+
  short with an insider purchase 8.5% / 4.1% (3.1 / 1.8 times); 70%+ below the high with positive cash flow 18.6% / 4.6%
  (2.9 / 1.3 times; 29% for 2020 entries, 1.5% for 2022 entries); 20%+ short and up 30%+ in 63 days 8.7% / 4.5% (3.8 /
  1.9 times, 243 hold-out events). Revenue up 30%+: 3.5% / 2.2% (1.5 / 1.05 times); up 100%+: 4.3% / 3.6% (1.3 / 1.2).
  $0.50-$5 and up 30%+ without an insider: 7.9% / 5.9% (1.1 / 1.2 times); with an insider purchase 8.4% / 7.8% on 427 /
  321 events (1.2 / 1.6 times).
- Baskets against IWM: in 2022-24 only the top fifth of momentum is above zero (+2.3%, t 1.7; in the no-split universe also stocks above $20, +0.2%); every cheap, shorted or
  beaten-down basket lost 12% to 47%.
- Entry year, $0.50-$5: 5x 4.3% (2017), 2.7%, 10.2%, 15.2% (2020), 1.6% (2021), 2.6%, 5.8%, 8.0% (2024).
- 5-year hold, description: all stocks 2x 33% / 38%, 5x 5.6% / 6.7%, typical end +11% / +13%; $2B+ 2x 34% / 37%, 5x 2.9%
  / 3.7%, ended half down 9% / 14%, typical end +32% / +34%; $0.50-$5 5x 12.4% / 13.8%, ended half down 52% / 51%, typical
  end -54% / -52%.
- Exits, $0.50-$5: hold mean +28% / +10% with a typical result of -30% / -39%; sell at 2x mean +17% / +1%; 30% stop mean
  +15% / +3%, ended half down 3% / 3%, typical -31% / -31%; trailing stop +15% / -2%. Net against IWM: every exit positive
  in 2017-21 (t at most 1.0) and negative in 2022-24. $2B+ with the 30% stop: +6.0% / +3.3% (t 4.9 / 2.2), not a pass.
- 3x index funds, description: 504 days 5x 4% / 2%, 2x 50% / 44%, a loss 29% / 20%, typical end +46% / +67%; 1,260 days
  5x 36% / 16%, 10x 14% / 1%, ended half down 10% / 10%, typical end +145% / +146%; largest fall from a high per fund 69%
  to 99%, median 81%; 2021 entries after 2 years: typical -34%, 32% half down.
- As fixed beforehand: no list, no ticker names, the page is unchanged.

