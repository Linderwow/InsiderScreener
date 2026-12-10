import json

import numpy as np
import pandas as pd

from insider.paths import DERIVED, RESULTS
from insider.study import HOLDOUT, PRIMARY, stats, window


def fmt(x, pct=True):
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "-"
    return f"{x * 100:+.2f}%" if pct else f"{x:.2f}"


def rule_table(a, masks, cost, h_list=(5, 21, 63, 126, 252)):
    lines = ["| rule | h | n prim | net prim | t prim | n hold | net hold | t hold | drop-5 t hold | losing yrs P/H |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for name, m in masks.items():
        for h in h_list:
            p = stats(window(a[m], PRIMARY), h, net=True, cost=cost)
            q = stats(window(a[m], HOLDOUT), h, net=True, cost=cost)
            if p.get("n", 0) < 30 or q.get("n", 0) < 30:
                continue
            lines.append(f"| {name} | {h} | {p['n']:,} | {fmt(p['mean'])} | {fmt(p['t'], False)} | {q['n']:,} | {fmt(q['mean'])} | "
                         f"{fmt(q['t'], False)} | {fmt(q['t_drop5'], False)} | {p['neg_years']}/{p['years']} , {q['neg_years']}/{q['years']} |")
    return "\n".join(lines)


def accuracy_section():
    p, q = RESULTS / "accuracy.json", RESULTS / "congress_study.json"
    if not p.exists():
        return ""
    a = json.loads(p.read_text())
    o, par, hr = a["vs_openinsider"], a["parity_total"], a["hit_rates"]
    days = len({r["day"] for r in a["parity_rows"]})
    nl = chr(10)
    rows = nl.join(f"| {w} | {h} | {x['n']:,} | {x['up_raw'] * 100:.1f}% | {x['beat_matched_gross'] * 100:.1f}% | {x['beat_matched_net'] * 100:.1f}% | "
                     f"{fmt(x['median_gross'])} | {fmt(x['mean_gross'])} |" for w, r in hr.items() for h, x in r.items())
    out = f"""
## How accurate is the screener (2026-12-05, `python -m insider.accuracy`)
**Detection (does it catch the filings):**
- Against the SEC's own quarterly file on {days} sampled days of 2026Q3: purchases {par['P']['matched']} of {par['P']['bulk']} rows found, sales
  {par['S']['matched']:,} of {par['S']['bulk']:,}; missed {par['P']['missed'] + par['S']['missed']}; every matched price equal to the cent. The EDGAR reader
  has {par['P']['extra'] + par['S']['extra']} extra rows, mostly prices under half a cent that the SEC file rounds to $0.00. EDGAR keeps 4 decimals; the SEC file 2.
- Against OpenInsider (independent), filings {o['window']}: {o['both']:,} of its {o['openinsider_filings']:,} purchase filings are in the
  screener ({o['recall_vs_openinsider'] * 100:.1f}%). {a.get('openinsider_note', '')} {o['only_ours']} filings are only in the screener (mostly
  closed-end funds, which OpenInsider leaves out).
- Tickers written as "HEI, HEI.A", "NYSE:FLG" or "HBIA.PK" are normalised since 2026-12-05 (0.3-0.6% more purchase rows per quarter; the
  2006-2026Q3 research tables were built before that and are unchanged).

**Prediction (do the picks win), every valid insider buy, entry at the next open, vs size- and price-matched stocks:**

| years | hold (days) | buys | went up | beat similar stocks | beat them after measured cost | median vs similar | mean vs similar |
|---|---|---|---|---|---|---|---|
{rows}

About half of the buys beat similar stocks and fewer than half do after cost. The mean is positive only because a few large winners outweigh
many small losers. As a stock picker the screener is a coin flip; as a filing reader it is complete.
"""
    if q.exists():
        c = json.loads(q.read_text())
        cov = c["coverage"]
        line = lambda r: (f"| {r['h']} | {r['n']:,} | {fmt(r['mean'])} | {fmt(r['median'])} | {r['hit'] * 100:.1f}% | {r['t']:.2f} | {r['t_drop5']:.2f} | "
                          f"{r['negative_years']}/{r['years']} |")
        head = "| hold | n | mean net vs SPY | median | beat SPY | t | drop-5 t | losing years |" + nl + "|---|---|---|---|---|---|---|---|" + nl
        tabs = nl.join(f"{nl}**{k}** ({v['priced']:,} priced events){nl}{nl}" + head + nl.join(line(r) for r in v["rows"] if "mean" in r)
                       for k, v in c.items() if k != "coverage")
        out += f"""
## House members' purchases (pre-registered addendum 14:10, `python -m insider.congress_study`)
Source: official House Clerk Periodic Transaction Reports {cov['first']} .. {cov['last']}: {cov['reports']:,} reports,
{cov['status'].get('scanned paper filing (no text)', 0)} scanned paper forms unreadable, {cov['parsed']:,} of {cov['stock_tags']:,} stock lines parsed
({cov['parsed'] / cov['stock_tags'] * 100:.1f}%), {cov['stock_purchases']:,} stock purchases. Median delay between trade and disclosure:
{cov['median_lag_days']:.0f} days. The Senate is not included (no free machine-readable source without accepting its site terms).
{tabs}

**Dead.** No horizon reaches the t >= 2.4 bar; the full set lags SPY at 21 and 63 days, and the large purchases lose their
positive mean once the 5 best are removed. House trades are shown in the screener as information only. Schedule 13D stakes are
listed too and are not tested.
"""
    return out


def study_table(rows, key, horizons):
    nl = chr(10)
    num = lambda x, p: "-" if x is None else (f"{x * 100:+.1f}%" if p else f"{x:.2f}")
    head = ("| rule | hold | n 2016-21 | net | t | n 2022-26 | net | typical | won | t | drop-5 t | pass |" + nl
            + "|---|---|---|---|---|---|---|---|---|---|---|---|" + nl)
    return head + nl.join(
        f"| {r[key]} | {r['h']} | {r['n_prim']:,} | {num(r['net_prim'], 1)} | {num(r['t_prim'], 0)} | {r['n_hold']:,} | {num(r['net_hold'], 1)} | "
        f"{num(r['median_hold'], 1)} | {num(r['hit_hold'], 1).lstrip('+')} | {num(r['t_hold'], 0)} | {num(r['t5_hold'], 0)} | "
        f"{'yes' if r.get('passes') else 'no'} |" for r in rows if r["h"] in horizons)


def picking_section():
    files = {k: RESULTS / f"{k}.json" for k in ("lows_study", "toplist_history", "picks_study")}
    if not all(f.exists() for f in files.values()):
        return ""
    lows, hist, picks = (json.loads(files[k].read_text()) for k in ("lows_study", "toplist_history", "picks_study"))
    n_pass = sum(r["passes"] for r in lows["rows"]) + sum(r["passes"] for r in picks["rows"])
    return f"""
## Picking the best buys (addenda 14:30, 14:45 and the P1-P18 addendum; net of the measured spread, vs matched stocks)
Question: is there a list of the best buys, such as insider buys near all-time lows? Every lever was written down before
its returns were computed. "typical" = median trade, "won" = share that beat matched stocks after cost. Pass = net t >= 3.0
in both windows with drop-5 t >= 2.0. **{n_pass} of {len({r['rule'] for r in lows['rows']}) + len({r['rule'] for r in picks['rows']})} levers pass.**

### Near the lows and the company's track record (`python -m insider.lows_study`)
{study_table(lows['rows'], 'rule', (63, 252))}

Buys near the all-time low or far below the 252-day high did worse than the average insider buy: the typical trade lost
double digits against similar stocks over a year. A company whose earlier insider buys worked is no better the next time.

### The Top list score (`python -m insider.toplist`, frozen {hist['frozen']})
One point each: {', '.join(hist['flags'].values())}. {hist['note']}
{study_table(hist['rows'], 'bucket', (63, 252))}

The mean is carried by a few large winners; the typical trade loses and fewer than half win. The score orders the list,
it does not predict. It is graded forward only: rows scoring {hist['min_score']}+ filed from 2026-12-07, next open, 63 days, vs IWM,
net of the spread (results/toplist_ledger.csv); no claim before 100 closed trades.

### Narrowing inside score >= {hist['min_score']} (`python -m insider.picks_study`, {picks['events']:,} events)
{study_table(picks['rows'], 'rule', (63, 252))}

Closest: the stock already above its 200-day average (and its twin, up over the previous 63 days); the opposite group,
below the average, is the worst. After 77 rules the honest bar is far above t 3, so this is a watch-list candidate, not a
rule. Price near the insiders' price, low cost, liquidity, more insiders, bigger purchases, the CEO buying, the market's
trend and a House member's purchase add nothing measurable. The page's shortlist (3+ insiders, price within 5% of theirs,
$1M+ traded a day) is a convenience filter: it performed like the rest. The ledger stores the shortlist mark and the trend,
so the three groups are graded apart going forward.
""" + best_section() + band_section() + follow_section() + asap_section() + multibagger_section() + split_section() + rebound_section() + movers_section() + shorts_section() + company_section() + fivex_section()


def best_section():
    f, c = RESULTS / "best20_study.json", RESULTS / "best20_check.json"
    if not f.exists():
        return ""
    b = json.loads(f.read_text())
    shown = next(r for r in b["rows"] if r["shown"] and r["h"] == 63)
    check = json.loads(c.read_text()) if c.exists() else None
    early = next(r for r in b["rows"] if r.get("early") and r["h"] == 63)
    gone = next(r for r in b["rows"] if r["rule"].startswith("M"))
    pick = lambda k: next((r for r in b["rows"] if r["rule"].startswith(k) and r["h"] == 63 and r["n_names"] == 20), None)
    u, v, w, x, y, z = (pick(k) for k in "UVWXYZ")
    two = lambda r, k, d=1: f"{r[k + '_prim'] * 100:+.{d}f}% / {r[k + '_hold'] * 100:+.{d}f}%"
    fresh = "" if not u else f"""
**Fresh 20** (my request 2026-12-05: "the most recent not already pumped stocks"; the page's default list). Rule U = the
Early gate (close no more than 5% above the insiders' price) AND up less than 30% over the prior 63 days, newest filing
first. Fixed before its history was computed and shown whatever the result: {two(u, 'net')} net (t {u['t_prim']:.2f} / {u['t_hold']:.2f}),
typical pick {two(u, 'median')}, {u['hit_prim'] * 100:.0f}% / {u['hit_hold'] * 100:.0f}% of picks won, {u['lists_won_hold'] * 100:.0f}% of hold-out lists won, worst list {two(u, 'worst_list')},
against IWM {two(u, 'vs_iwm')}. **Not proven, and flat to negative.** The stocks the 63-day line removes (Z, {z['n_prim']} + {z['n_hold']}
picks in {z['lists_prim']} + {z['lists_hold']} lists) made {two(z, 'net')} (t {z['t_prim']:.2f} / {z['t_hold']:.2f}, worst list {two(z, 'worst_list', 0)}): in the past, leaving
out what had already run cost money. Variants: inside $0.50-$10 (V) {two(v, 'net')}; 63-day line at 15% (W) {two(w, 'net')};
also up less than 15% in 21 days (X) {two(x, 'net')}; ordered as the Best 20 instead of newest first (Y) {two(y, 'net')}.
0 of 6 pass. The entry indication on the page is display only: the green band is what the insiders paid in the last
30 days, the Entry column is the last close against the filing's price ("moved" above 5%, "ran" at 30%+ in 63 days).
Forward ledgers: results/fresh20_ledger.csv, results/fresh20_low_ledger.csv.
"""
    one = next((r for r in b["rows"] if r.get("low_calm")), None)
    if y and one:
        fresh += f"""
**Best 20 on the page = without run-up stocks** (my objection 2026-12-05: "why do we have the ones that are run up"). The
Best 20 view now shows rule Y: the Best 20 order on the Fresh gate, {two(y, 'net')} net (t {y['t_prim']:.2f} / {y['t_hold']:.2f}), typical pick
{two(y, 'median')}; its $0.50-$10 switch is rule 1: {two(one, 'net')} (t {one['t_prim']:.2f} / {one['t_hold']:.2f}), typical pick {two(one, 'median')}.
With run-up stocks left in, the same ranking made {two(shown, 'net')} (G). My requirement, not an improvement.
Forward ledgers: results/calm20_ledger.csv, results/calm20_low_ledger.csv; the G and O ledgers keep running.
"""
    line = (f"Data check {check['checked']}: {check['all_ok']} of {check['picks']} picks pass every check ({check['independent']})."
            if check else "")
    return f"""
### Best 20 (`python -m insider.best`, {b['lists']} monthly lists 2016-02 .. 2026-08, top {b['size']}, next open, {b['hold']} days)
Eligible: insider filings of the last {b['window_days']} days with score >= 4, an officer or director buying, ${b['min_vol'] / 1e6:.0f}M+ traded a day,
no funds, one row per stock. Order shown on the page: {b['shown'][2:]}. Buyer groups = insiders, a House member's
purchase, a 10% holder buying $1M+, a new 13D (the House group is testable from 2023 only, 13D not at all).
{study_table(b['rows'], 'rule', (21, 63, 252))}

**Not proven.** The shown order: {shown['lists_hold']} hold-out lists, {shown['lists_won_hold'] * 100:.0f}% of them beat matched stocks, worst list
{shown['worst_list_hold'] * 100:+.1f}%, against IWM {shown['vs_iwm_hold'] * 100:+.1f}% per list. Putting the uptrend first is what separates A/G from
B, C and the baseline D; ranking by nearness to the low (E) is the worst order tried. The uptrend lever was found on these
same years, so the history flatters it. Forward ledger: results/best20_ledger.csv (first list 2026-12-04, entry next open).
{line} Purchases at one fixed price by several buyers or for $5M+ are marked "offering?": the Form 4 code P also
covers shares bought in an offering.

**Early 20** (my objection: the Best 20 holds stocks that already ran, e.g. +78% above the insiders' price). Rule H = the
same eligibility and order, only stocks whose close is no more than 5% above the insiders' price. It is the page's default
view because I asked for entries that have not moved, not because it tested better: {early['net_prim'] * 100:+.1f}% / {early['net_hold'] * 100:+.1f}% net
(t {early['t_prim']:.2f} / {early['t_hold']:.2f}), typical pick {early['median_hold'] * 100:+.1f}%, {early['lists_won_hold'] * 100:.0f}% of hold-out lists won, against IWM {early['vs_iwm_hold'] * 100:+.1f}%.
The "already gone" group M (10%+ above the insiders' price) made {gone['net_prim'] * 100:+.1f}% / {gone['net_hold'] * 100:+.1f}%: waiting for an unmoved
price did not pay. Newest-first (I), no trend key (J), last 10 days only (K) and at-or-below the insiders' price (L) are all
weaker or no better. The earliest signal is the filing itself: the alert watcher now prints the 0-5 score of every new
Form 4 purchase about 90 seconds after publication (rule "score >=" in the alert rules); buying at that moment tested dead
too (-0.23% net). Forward ledger: results/early20_ledger.csv (the Early 20 is no longer a view on the page; the Fresh 20
replaced it).
""" + fresh


def band_section():
    f = RESULTS / "best20_study.json"
    b = json.loads(f.read_text()) if f.exists() else {}
    if not b.get("bands"):
        return ""
    nl = chr(10)
    pct = lambda x: "-" if x is None else f"{x * 100:+.1f}%"
    row = lambda k: next(r for r in b["rows"] if r["rule"].startswith(k) and r["h"] == 63)
    n, o, above, q = row("N"), row("O"), row("P"), row("Q")
    lists = [r for r in b["rows"] if r["rule"][0] in "NOPQRST"]
    ev = nl.join(f"| {r['band']} | {r['who']} | {r['n_prim']:,} | {pct(r['net_prim'])} | {pct(r['median_prim'])} | {r['n_hold']:,} | {pct(r['net_hold'])} | "
                 f"{pct(r['median_hold'])} | {pct(r['hit_hold']).lstrip('+')} | {r['t_prim']:.2f} / {r['t_hold']:.2f} | {pct(r['cost_hold']).lstrip('+')} |"
                 for r in b["bands"] if r["h"] == 63)
    return f"""
### Stocks priced $0.50-$10 (addendum 15:24; my question: "would you consider stocks that cost $0.50-$10?")
The Top list has a "$0.50-$10" switch: the Early 20 (rule N) and the Best 20 (rule O) ranked again inside stocks whose last
close is in that band. Same eligibility, order, entry, hold and cost as above.
{study_table(lists, 'rule', (63, 252))}

Every purchase event by price band, 63 days, net of the measured spread, vs matched stocks:

| band | events | n 2016-21 | net | typical | n 2022-26 | net | typical | won | t | cost |
|---|---|---|---|---|---|---|---|---|---|---|
{ev}

**Not proven, and a different kind of bet.** The band's Best 20 made {pct(o['net_prim'])} / {pct(o['net_hold'])} (t {o['t_prim']:.2f} / {o['t_hold']:.2f}) but the
typical pick lost {pct(o['median_hold'])}, the worst list {pct(o['worst_list_hold'])}, and against IWM it is {pct(o['vs_iwm_hold'])}. Its Early 20:
{pct(n['net_prim'])} / {pct(n['net_hold'])} (t {n['t_prim']:.2f} / {n['t_hold']:.2f}), worst list {pct(n['worst_list_hold'])}. Above $10 the same rule made {pct(above['net_prim'])} / {pct(above['net_hold'])}
with a typical pick of {pct(above['median_hold'])} and a worst list of {pct(above['worst_list_hold'])}. Low-priced stocks pay like lottery tickets: a few large
winners carry the mean, most picks lose, and a round trip costs about 1% (1.8% below $2) against 0.4% above $10. Lowering
the volume floor to $250k (Q) changes nothing ({pct(q['net_prim'])} / {pct(q['net_hold'])}, typical {pct(q['median_hold'])}). Forward ledgers:
results/early20_low_ledger.csv and results/best20_low_ledger.csv.
"""


def follow_section():
    f = RESULTS / "follow_study.json"
    if not f.exists():
        return ""
    j = json.loads(f.read_text())
    c, rows = j["coverage"], j["rows"]
    pct = lambda x: "-" if x is None else f"{x * 100:+.1f}%"
    one = lambda k, h=63: next(r for r in rows if r["rule"] == k and r["h"] == h)
    s1, s5 = one("S1"), one("S1", 5)
    n_pass = sum(r["passes"] for r in rows)
    labelled = [dict(r, label=r["rule"] + " " + r["label"]) for r in rows]
    return f"""
## Follow the big buyers (addendum 15:24; `python -m insider.stakes`, `python -m insider.follow_study`)
My goal: insiders + outsiders + Congress, "enter right behind them asap". New data: every first Schedule 13D and 13G filing
{c['first']} .. {c['last']} from the SEC's quarterly form index ({c['index_13d']:,} 13D and {c['index_13g']:,} 13G filings matched to a stock by the
issuer's own Form 4 ticker of that time, {c['headers_read']:,} settled by reading the filing header; {c['priced_13d']:,} 13D stock-days priced).
Entry = the open after the filing date, net of the measured spread, vs matched stocks. House data starts {c['house_first']}.
{study_table(labelled, 'label', (5, 63, 252))}

**{n_pass} of {len(rows)} rule-horizons pass.** A new 13D stake: {pct(s1['gross_prim'])} / {pct(s1['gross_hold'])} before cost and {pct(s1['net_prim'])} / {pct(s1['net_hold'])} after
it at 63 days (t {s1['t_prim']:.2f} / {s1['t_hold']:.2f}), typical event {pct(s1['median_hold'])}. The move happens before a follower can buy: on the
filing day the stock is already {pct(s1['day_move_prim'])} / {pct(s1['day_move_hold'])} against IWM and gaps another {pct(s1['gap_prim'])} / {pct(s1['gap_hold'])} into the next
open; after that open the 5-day net return is {pct(s5['net_prim'])} / {pct(s5['net_hold'])}. Repeat filers (S4) are the only 13D group that does not
lose, and do not win either. Two groups together (C1-C8) add nothing reliable: the best, an insider buy plus a new 13D within
30 days, has a positive mean carried by a few events, a losing typical event and t near 1. The "enter right behind them"
part is tested in the next section.
"""


def asap_section():
    f = RESULTS / "asap_study.json"
    if not f.exists():
        return ""
    j = json.loads(f.read_text())
    nl = chr(10)
    pct = lambda x: "-" if x is None else f"{x * 100:+.2f}%"
    num = lambda x: "-" if x is None else f"{x:.2f}"
    names = {"x0": "sell at the next regular open", "x1": "close, 1 session", "x5": "close, 5 sessions", "x21": "close, 21 sessions", "x63": "close, 63 sessions",
             "b1": "baseline: open after the filing date, 1 day", "b5": "baseline, 5 days", "b21": "baseline, 21 days", "b63": "baseline, 63 days"}
    body = nl.join(f"| {r['rule']} | {names[r['exit']]} | {r.get('n_prim') or 0:,} | {pct(r.get('mean_prim'))} | {pct(r.get('median_prim'))} | {num(r.get('t_prim'))} | "
                   f"{r.get('n_hold') or 0:,} | {pct(r.get('mean_hold'))} | {pct(r.get('median_hold'))} | {num(r.get('t_hold'))} | {num(r.get('t5_hold'))} | "
                   f"{'yes' if r['passes'] else 'no'} |" for r in j["rows"])
    notes = []
    for kind, label in (("insider", "Insider buys (score 4+, $1M+ a day)"), ("13d", "New 13D ($1M+ a day)")):
        i = j["info"].get(kind)
        if not i:
            continue
        share = lambda d, k: f"{d.get(k, 0) * 100:.0f}%"
        notes.append(f"- {label}: {i['sampled']:,} sampled, {i['quoted']:,} with a publication time and a two-sided quote. Published "
                     f"{share(i['published'], 'after')} after the close, {share(i['published'], 'regular')} in regular hours, {share(i['published'], 'pre')} before the open, "
                     f"{share(i['published'], 'closed')} when no market is open. Quoted spread above 5% at that moment (skipped): {i['spread_over_5pct'] * 100:.0f}%; "
                     f"{i['taken']:,} entries taken. Typical spread of those taken: "
                     + ", ".join(f"{k} {v * 100:.2f}%" for k, v in i["median_spread_taken"].items() if k != "closed")
                     + ". Typical ask against the last regular close: "
                     + ", ".join(f"{k} {v * 100:+.2f}%" for k, v in i["median_jump_at_entry"].items() if k != "closed") + ".")
    n_pass = sum(r["passes"] for r in j["rows"] if r["exit"].startswith("x"))
    return f"""
## ASAP: buy at the real ask 2 minutes after publication (addendum 15:42; `python -m insider.asap`)
The earlier publish-time test covered only filings accepted 09:30-15:50. This one takes every session: the entry is the ask of
the first national best quote at or after SEC acceptance + 2 minutes (after-hours and pre-market included), the exit pays half
the regular-hours spread + 0.05%, the benchmark is IWM from its last regular close. Net, per trade:

| rule | exit | n 2016-21 | net | typical | t | n 2022-26 | net | typical | t | drop-5 t | pass |
|---|---|---|---|---|---|---|---|---|---|---|---|
{body}

{nl.join(notes)}

**{n_pass} of {sum(r['exit'].startswith('x') for r in j['rows'])} ASAP rule-exits pass.** A quote is not a fill: the size at the ask after hours is often a
single round lot. The news is in the price before a follower can act: two minutes after publication the after-hours ask
already stands about 2% above the last close, more than the stock then gains by the next open, and almost half of the entries
have no usable quote at all. Buying after hours and selling at the next open is the worst trade of the whole project.
"""


def multibagger_section():
    f = RESULTS / "multibagger_study.json"
    if not f.exists():
        return ""
    j = json.loads(f.read_text())
    nl, h = chr(10), j["main"]
    pc = lambda x: "-" if x is None else f"{x * 100:.1f}%"
    sg = lambda x: "-" if x is None else f"{x * 100:+.1f}%"
    num = lambda x: "-" if x is None else f"{x:.1f}"
    two = lambda r, k, f=pc: f"{f(r.get(k + '_prim'))} / {f(r.get(k + '_hold'))}"
    rows = [r for r in j["rows"] if r["h"] == h]
    line = lambda r: (f"| {r['rule'] if r['rule'] != 'base' else ''} | {r['label']} | {r.get('n_prim') or 0:,} / {r.get('n_hold') or 0:,} | {two(r, 'x2')} | {two(r, 'x5')} | "
                      f"{two(r, 'x10')} | {two(r, 'half')} | {two(r, 'median', sg)} | {two(r, 'basket', sg)} | {two(r, 't', num)} | "
                      f"{'' if r['rule'] == 'base' else 'yes' if r.get('finds_5x') else 'no'} | {'' if r['rule'] == 'base' else 'yes' if r.get('basket_passes') else 'no'} |")
    base = nl.join(line(r) for r in rows if r["rule"] == "base" and "below its high" not in r["label"])
    prof = nl.join(line(r) for r in sorted((r for r in rows if r["rule"] != "base"), key=lambda r: -(r.get("x5_prim") or 0)))
    shown = next(r for r in rows if r["rule"] == j["shown"])
    other = [r for r in j["rows"] if r["rule"] == j["shown"] and r["h"] != h]
    years = ", ".join(f"{y['year']} {y['x5'] * 100:.0f}% ({y['won5']} of {y['stocks']} stocks)" for y in j.get("years", []))
    big = ", ".join(f"{r['ticker']} {r['peak']:.0f}x" for r in j["largest"][:15])
    found = [r["rule"] for r in rows if r.get("finds_5x")]
    return f"""
## Stocks that can do 5-10x (python -m insider.multibagger)

My request: "I want stocks that can do 5-10x." Measured on 2016-2024 entries: how often a stock stayed at 5 or 10 times
the entry price for {j['hold_days']} closes in a row within {h} trading days (2 years), which profiles find such stocks more often, and
what the rest of the basket did. Each cell: entries 2016-21 / entries 2022 to {j['last_entry'][str(h)][:7]}. Basket = buy every case at the
next open, sell at 5x, otherwise hold 2 years; after the measured spread, against IWM.

Base rates, every stock at every month-end ($0.50+, $100k+ traded a day):

| | Group | Cases | Doubled | 5x | 10x | Lost half or more | Typical result | Basket vs IWM | t | Finds 5x | Basket passes |
|---|---|---|---|---|---|---|---|---|---|---|---|
{base}

Profiles (officer or director purchases unless said), sorted by the 2016-21 share of 5x:

| | Profile | Cases | Doubled | 5x | 10x | Lost half or more | Typical result | Basket vs IWM | t | Finds 5x | Basket passes |
|---|---|---|---|---|---|---|---|---|---|---|---|
{prof}

- 5x stocks exist almost only among cheap stocks: above $10 fewer than 1 in 100 did it in 2 years; below $5 about 1 in 15 to
  1 in 20; below $1 up to 1 in 8, and half of those stocks lost half or more.
- "Finds 5x" (5x rate at least 3% and twice the $0.50-$5 base rate in both periods, 300+ cases each): {', '.join(found) or 'none'}.
  Shown on the page: {shown['rule']} ({shown['label']}): 5x {two(shown, 'x5')} of cases, {shown.get('won5_prim')} of {shown.get('stocks_prim')} stocks then
  {shown.get('won5_hold')} of {shown.get('stocks_hold')}. It barely clears the bar in 2022-24, and its typical case ended at {two(shown, 'median', sg)}.
- By entry year ({shown['rule']}, share of cases that reached 5x): {years}. The rate is a bet on the market of the next
  2 years: almost every winner came from the 2020-21 and 2024-25 runs.
- Other windows for {shown['rule']}: """ + "; ".join(f"{r['h']} days 5x {two(r, 'x5')}, 10x {two(r, 'x10')}, basket {two(r, 'basket', sg)} (t {two(r, 't', num)})" for r in other) + f""".
- Basket test (fixed kill criteria): {sum(1 for r in rows if r.get('basket_passes'))} of {sum(1 for r in rows if r['rule'] != 'base')} profiles pass. No profile is proven to make money as a
  basket; the average depends on a handful of winners and on selling them at 5x.
- Insider buying alone adds little: cheap stocks with an insider purchase reached 5x about as often as cheap stocks with
  none (M1 vs M12); what raised the rate was the stock already moving up (M10, M5) or being very cheap (M13, M4, M14),
  and the very cheap ones also lost half or more most often.
- Data repair found by this study: Alpaca's adjusted history contains {j['jumps_cut']:,} one-day close jumps of {j['jump']:.0f}x or more, most of
  them not real (bankruptcy re-issues under the same ticker, reverse splits that were never adjusted, reused tickers).
  Every path here stops the day before such a jump. Keeping the jumps that look real (volume 10x higher afterwards)
  changes the shown profile's 5x rate to {pc(shown.get('x5_prim_spikes'))} / {pc(shown.get('x5_hold_spikes'))}. The same jumps sit in the earlier studies, whose
  returns are capped at +500%: with the cut the all-purchases 252-day excess return moves from +4.0% / +3.3% to
  +4.4% / +3.6% and the Best 20 at 63 days from +1.9% / +1.4% (t 2.2 / 1.3) to +2.1% / +1.5% (t 2.4 / 1.4). No verdict
  changes; those studies were not re-run.
- Largest real cases found (peak multiple within 2 years, from any month-end or insider entry): {big}.
- Forward: results/x5_ledger.csv records every stock that enters the page's 5-10x view and tracks its peak multiple.
"""


def split_section():
    f = RESULTS / "split_study.json"
    if not f.exists():
        return ""
    j = json.loads(f.read_text())
    two = lambda r, k, d=1: f"{r[k + '_prim'] * 100:+.{d}f}% / {r[k + '_hold'] * 100:+.{d}f}%"
    tt = lambda r: f"{r['t_prim']:.1f} / {r['t_hold']:.1f}"
    row = lambda name, gate: next(r for r in j["lists"] if r["list"] == name and r["gate"] == gate)
    page = "no split, since 2016"
    fresh, best, lowf, lowb = row("Fresh 20", page), row("Best 20", page), row("Fresh 20, $0.50-$10", page), row("Best 20, $0.50-$10", page)
    cf, cb = (next(r for r in j["lists"] if r["kind"] == "with" and r["list"] == n) for n in ("Fresh 20", "Best 20"))
    grid = [r for r in j["lists"] if r["kind"] in ("any", "reverse", "forward") and "$" not in r["list"]]
    cheap = [r for r in j["lists"] if "$" in r["list"]]
    table = "\n".join(f"| {r['list']} | {r['gate']} | {r['n_prim']} / {r['n_hold']} | {two(r, 'net')} | {two(r, 'median')} | {tt(r)} | {'yes' if r['passes'] else 'no'} |"
                      for r in grid + [cf, cb] + cheap)
    g = {(r["group"].split(", ")[1], r["h"]): r for r in j["groups"]}
    x = {r["label"]: r for r in j["x5"]}
    pc = lambda r, k: f"{r[k + '_prim'] * 100:.1f}% / {r[k + '_hold'] * 100:.1f}%"
    xrows = "\n".join(f"| {k} | {r['n_prim']} / {r['n_hold']} | {pc(r, 'x5')} | {pc(r, 'half')} | {two(r, 'median', 0)} | {two(r, 'basket', 0)} | {tt(r)} |" for k, r in x.items())
    s = j["share"]
    return f"""
### No stocks that had stock splits (`python -m insider.splits`, my request 2026-12-05)
Page rule, fixed before the history was computed: every Top list view (Fresh 20, Best 20, 5-10x, All), the alerts and by
default the All insider buys tab leave out a stock with any split, forward or reverse, since 2016. A watchlist stock still
alerts. A split = a change of {j['line'] * 100:.0f}%+ in raw close / adjusted close between two consecutive bars. The price panel holds
{j['reverse_events']:,} reverse and {j['forward_events']} forward splits; {s['events_any'] * 100:.1f}% of list candidates had one ({s['events_reverse'] * 100:.1f}% reverse, {s['events_forward'] * 100:.1f}% forward),
and {s['cheap_reverse'] * 100:.0f}% of month-end stocks at $0.50-$5 had a reverse split behind them.

| list | gate | picks | net 63 d | typical pick | t | passes |
|---|---|---|---|---|---|---|
{table}

**The rule does not change the lists' results and nothing passes** (0 of {len(grid) + 2 + len(cheap)}): Fresh 20 under the page rule {two(fresh, 'net')}
(t {tt(fresh)}), Best 20 {two(best, 'net')} (t {tt(best)}). Lists built only from split stocks were worse in 2022-26: Fresh
typical pick {two(cf, 'median')}, worst list {two(cf, 'worst_list', 0)}; Best {two(cb, 'net')}, typical pick {two(cb, 'median')}.
Score 4+ purchases in a stock with a reverse split behind it: typical result {two(g[('reverse split since 2016', 63)], 'median')} at 63 days and
{two(g[('reverse split since 2016', 252)], 'median')} at 252 days, against {two(g[('no reverse split since 2016', 63)], 'median')} and {two(g[('no reverse split since 2016', 252)], 'median')} without one. Forward splits are neutral.

| 5-10x group (504 days) | cases | reached 5x | lost half or more | typical case | sell-at-5x basket | t |
|---|---|---|---|---|---|---|
{xrows}

Reading: a reverse split marks a clearly worse group, most of all among cheap stocks; a forward split does not. The
literal rule also drops well-known names that split forward. Limits: history starts 2016-01, so an older split is not
seen; the history test cannot separate a forward split from a one-day payout of 13%+ (the page uses split-adjusted bars
and can); a split the data vendor did not adjust is not seen. The six list ledgers and the 5-10x ledger were rebuilt under
the rule on 2026-12-05 before any entry (old files in D:\\_to_delete\\20261205_insider_ledgers_before_split_rule).
"""


def rebound_section():
    f = RESULTS / "rebound_study.json"
    if not f.exists():
        return ""
    j = json.loads(f.read_text())
    rows = {r["rule"]: r for r in j["rows"]}
    pc = lambda r, k: "" if r.get(k + "_prim") is None else f"{r[k + '_prim'] * 100:.1f}% / {r[k + '_hold'] * 100:.1f}%"
    sg = lambda r, k: "" if r.get(k + "_prim") is None else f"{r[k + '_prim'] * 100:+.0f}% / {r[k + '_hold'] * 100:+.0f}%"
    line = lambda r: f"| {r['rule']} | {r['label']} | {r['n_prim']} / {r['n_hold']} | {pc(r, 'x5')} | {pc(r, 'band')} | {pc(r, 'half')} | {sg(r, 'median')} | {sg(r, 'basket')} |"
    base = rows["base"]
    combos = "\n".join(line(r) for r in j["rows"] if r["kind"] == "combo")
    plain = "\n".join(line(r) for r in j["rows"] if r["kind"] == "plain")
    lever = "\n".join(line(r) for r in j["rows"] if r["kind"] == "lever" and r["rule"].startswith("B "))
    years = ", ".join(f"{y['year']}: {y['x5'] * 100:.0f}% ({y['won5']} of {y['stocks']} stocks)" for y in j["years"])
    named = "\n".join(f"| {r['ticker']} | {r['date']} | {r['px']:.2f} | {r['low_px']:.2f} on {r['low_date']} | {r['depth'] * 100:.0f}% | "
                      f"{'' if r['peak'] is None else format(r['peak'], '.1f') + 'x'} |" for r in j["named"] if r["trig"] == "B")
    shown = rows[j["shown"]]
    return f"""
### Near the low, then 5x (`python -m insider.rebound`, my request 2026-12-05: "stocks like IOVA, KC, FLNA, JMIA")
What the four share, read off their prices: a fall of 97-99.7% from a 2021 high to an all-time low at $0.43-$1.90, no
reverse split, -52% to -70% in the last 63 days into the low, a first close 30% above the low 4 to 21 bars later. KC and
JMIA are foreign listings without Form 4 filings, so insider buying is not common to them. That shape was then tested on
every stock in the price panel: {j['trials']} sets fixed beforehand (6 triggers x 3 kinds of low, 16 one-factor levers, 12
combinations), 5x = 5 closes in a row at 5 times the entry within {j['main']} days, entries 2016-21 / 2022-01 .. 2024-09.
Base rate, every stock at $0.50-$5 at a month-end: {pc(base, 'x5')}.

| set | rule | events | reached 5x | same-price stocks | lost half or more | typical result | sell-at-5x basket vs IWM |
|---|---|---|---|---|---|---|---|
{combos}

**{j['found']} of {j['trials']} sets clear the bars (twice the base rate and 1.5 times same-price stocks, both windows); {j['baskets']} baskets pass.**
The four stocks' shape does hold more 5x stocks in 2016-21 ({shown['x5_prim'] * 100:.0f}% for {j['shown']}, three times the base rate), but in 2022-24 the
rate is {shown['x5_hold'] * 100:.1f}% against {base['x5_hold'] * 100:.1f}%, half of the events lost half or more, and the typical result was {shown['median_hold'] * 100:.0f}%.
By entry year ({j['shown']}): {years}. The rate is the market of the following two years, as in the 5-10x study: {sum(y['won5'] for y in j['years'] if y['year'] == 2020)}
of the {sum(y['won5'] for y in j['years'] if y['year'] <= 2021)} primary-window winners entered in 2020.

One-factor levers on "30% above an all-time low within 21 bars":

| set | rule | events | reached 5x | same-price stocks | lost half or more | typical result | sell-at-5x basket vs IWM |
|---|---|---|---|---|---|---|---|
{lever}

What moves the 5x rate: the depth of the fall (90%+) and a price under $2; both also raise the share that loses half.
A reverse split behind the stock does not change the 5x rate but makes the typical result far worse. An officer or
director purchase in the prior 90 days adds a little. $5M+ traded a day, a volume
surge, a former high of $20+ and the state of the market add nothing stable. Waiting for the 200-day average instead of
the first bounce gives the same rate in 2022-24 and a lower one before.

Plain sets (no filter):

| set | rule | events | reached 5x | same-price stocks | lost half or more | typical result | sell-at-5x basket vs IWM |
|---|---|---|---|---|---|---|---|
{plain}

The four named stocks, every time "30% above an all-time low within 21 bars" fired (peak = best 5-close multiple of the
next open within {j['main']} days, so far for the recent ones):

| stock | signal day | close | low | fall from the high | peak after |
|---|---|---|---|---|---|
{named}

The same signal fired on IOVA, KC and JMIA one low earlier (2022-23), gave 1.6x to 3.9x and then a lower low. KC needed
559 bars from its low to reach 5x, longer than the 2-year window. {len(j['today'])} stocks matched {j['shown']} in the 30 bars to {j['last_bar']}
(listed in results/rebound_study.json, "today"); the page is not changed.
"""


def movers_section():
    f = RESULTS / "movers_study.json"
    if not f.exists():
        return ""
    j = json.loads(f.read_text())
    pc = lambda r, k: "" if r.get(k + "_prim") is None or r.get(k + "_hold") is None else f"{r[k + '_prim'] * 100:.0f}% / {r[k + '_hold'] * 100:.0f}%"
    sg = lambda r, k: "" if r.get(k + "_prim") is None or r.get(k + "_hold") is None else f"{r[k + '_prim'] * 100:+.1f}% / {r[k + '_hold'] * 100:+.1f}%"
    tt = lambda r: "" if r.get("t_prim") is None or r.get("t_hold") is None else f"{r['t_prim']:.1f} / {r['t_hold']:.1f}"
    line = lambda r: (f"| {r['gate']} | {r['label']} | {r['n_prim']} / {r['n_hold']} | {sg(r, 'net')} | {tt(r)} | {pc(r, 'up50')} | {pc(r, 'x2')} | "
                      f"{pc(r, 'down30')} | {pc(r, 'down50')} | {sg(r, 'end')} | {'yes' if r['more_movers'] else ''} |")
    head = """| gate | rule | picks | 63-day net | t | gained 50%+ in a year | doubled | ended 30%+ down | ended 50%+ down | typical year result | more big movers |
|---|---|---|---|---|---|---|---|---|---|---|"""
    table = lambda order: head + "\n" + "\n".join(line(r) for r in j["rows"] if r["order"] == order)
    get = lambda order, gate: next(r for r in j["rows"] if r["order"] == order and r["gate"] == gate)
    f0, f1, b0, b1 = get("Fresh", "none"), get("Fresh", "HV"), get("Best", "none"), get("Best", "HV")
    t1, mix = get("Fresh", "T1"), get("Fresh", "HV+T1")
    return f"""
### Not near the high, not low volatility (`python -m insider.movers`, my request 2026-12-05)
My words: "I don't want stocks that are already super high and low volatility, I don't want 5-10%". Page rule, fixed
before the test: Fresh 20, Best 20 and the All view leave out a stock that is less than {abs(j['high_gap']) * 100:.0f}% below its 52-week high or
whose 63-day volatility is below {j['min_vol'] * 100:.0f}% a year. {j['trials']} trials: 21 gates on the Fresh order and on the Best order, the page
rule on the two $0.50-$10 lists, and three strengths of it on every eligible purchase. Each gate is applied before the
top-20 cut on 127 month-end lists (no split, not run up). Move sizes are over {j['days']} days from the next open, 2016-21 /
2022-01 .. 2025-09; "more big movers" = the 50%+ share is at least 1.25 times the ungated list's in both windows.

Fresh order:

{table("Fresh")}

Best order:

{table("Best")}

$0.50-$10 lists and every eligible purchase (no top-20 cut):

{head}
{chr(10).join(line(dict(r, label=o + ": " + r["label"])) for o in ("Fresh, $0.50-$10", "Best, $0.50-$10", "every eligible purchase") for r in j["rows"] if r["order"] == o)}

The "every eligible purchase" rows in 2016-21 are one month: the list of 2020-04 (the bottom of the crash) holds 356 of
the 1,595 page-rule purchases and 180 of the 427 under the strongest gate, which is where the +24% to +83% typical results
come from; in 2022-25 the same gates give -1% to -17%. The top-20 lists take at most 20 from any month.

**{j['more']} of {j['trials']} gates hold more big movers; {j['passes']} pass the kill criteria.** The page rule does what I asked: on the Fresh 20
the share of picks that gained 50%+ within a year goes from {pc(f0, 'up50')} to {pc(f1, 'up50')} and the share that doubled from
{pc(f0, 'x2')} to {pc(f1, 'x2')} (Best 20: {pc(b0, 'up50')} to {pc(b1, 'up50')}). The same rule about doubles the large losers: ended 30%+ down
{pc(f0, 'down30')} without it, {pc(f1, 'down30')} with it, and the typical result after a year turns from {sg(f0, 'end')} to {sg(f1, 'end')}. The
63-day list test stays at or below zero ({sg(f1, 'net')}, t {tt(f1)}). Stronger versions (30% / 60%, 50% / 80%) raise both
tails further. Above the 200-day average (T1) is the opposite trade: fewest large losers ({pc(t1, 'down30')}) and fewest big movers
({pc(t1, 'up50')}). The page rule together with T1 has the best mix ({pc(mix, 'up50')} gained 50%+, {pc(mix, 'down30')} ended 30%+ down) on only
{mix['n_prim']} / {mix['n_hold']} picks in ten years, under one a list; not a pass (t {tt(mix)}). CEO or CFO buying and a price under $20 add
nothing on top of the page rule; small daily volume and nearness to the 52-week low add no movers on their own. My requirement, NOT an edge.
"""


def shorts_section():
    f = RESULTS / "shorts_study.json"
    if not f.exists():
        return ""
    j = json.loads(f.read_text())
    pc = lambda r, k: "" if r.get(k + "_prim") is None or r.get(k + "_hold") is None else f"{r[k + '_prim'] * 100:.0f}% / {r[k + '_hold'] * 100:.0f}%"
    sg = lambda r, k: "" if r.get(k + "_prim") is None or r.get(k + "_hold") is None else f"{r[k + '_prim'] * 100:+.1f}% / {r[k + '_hold'] * 100:+.1f}%"
    tt = lambda r: "" if r.get("t_prim") is None or r.get("t_hold") is None else f"{r['t_prim']:.1f} / {r['t_hold']:.1f}"
    line = lambda r: (f"| {r['gate']} | {r['label']} | {r['n_prim']} / {r['n_hold']} | {sg(r, 'net')} | {tt(r)} | {sg(r, 'median')} | {pc(r, 'up50')} | {pc(r, 'x2')} | "
                      f"{pc(r, 'down30')} | {sg(r, 'end')} | {'yes' if r['more_movers'] else ''} |")
    head = """| gate | rule | picks | 63-day net | t | typical pick, 63 days | gained 50%+ in a year | doubled | ended 30%+ down | typical year result | more big movers |
|---|---|---|---|---|---|---|---|---|---|---|"""
    table = lambda order: head + "\n" + "\n".join(line(r) for r in j["rows"] if r["order"] == order)
    rest = [o for o in dict.fromkeys(r["order"] for r in j["rows"]) if o not in ("Fresh", "Best")]
    other = head + "\n" + "\n".join(line(dict(r, label=o + ": " + r["label"])) for o in rest for r in j["rows"] if r["order"] == o)
    q = j["quartiles"]
    get = lambda order, gate: next(r for r in j["rows"] if r["order"] == order and r["gate"] == gate)
    f0, f2, f3, f4, d3, loose0, loose2 = (get("Fresh", "none"), get("Fresh", "S2"), get("Fresh", "S3"), get("Fresh", "S4"), get("Fresh", "D3"),
                                          get("Fresh, without the 20% / 40% rule", "none"), get("Fresh, without the 20% / 40% rule", "S2"))
    return f"""
### Short interest (`python -m insider.shorts`, my question 2026-12-06)
My words: "Would it be smart to add like short interest ... how much % of a stock shorted?" Data: FINRA consolidated short
interest, twice a month from 2018-01 (a report counts 14 days after its settlement date), divided by the SEC share count
(XBRL cover-page shares outstanding; float is not free). Known for {j['coverage'] * 100:.0f}% of the {j['eligible']} eligible, not-run-up purchases
on the monthly lists since {j['first_list'][:7]}; among them a quarter have under {q['0.25'] * 100:.1f}% of shares short, half under {q['0.5'] * 100:.1f}%, a
quarter above {q['0.75'] * 100:.1f}%, a tenth above {q['0.9'] * 100:.1f}%. {j['trials']} trials fixed beforehand, on the lists as the page builds them (no
split, not run up, 20%+ below the 52-week high, volatility 40%+); windows {j['first_list'][:7]} .. 2021-12 / 2022-01 on.

Fresh order:

{table("Fresh")}

Best order:

{table("Best")}

Every eligible purchase (no top-20 cut) and the lists without the 20% / 40% rule:

{other}

**{j['passes']} of {j['trials']} short-interest rules pass the kill criteria; {j['more']} hold more big movers.**
A heavily shorted stock with insider buying is not a buy signal. Fresh 20, 10%+ of shares short: {sg(f2, 'net')} after costs in 3 months
(t {tt(f2)}) against {sg(f0, 'net')} for the whole list, typical pick {sg(f2, 'median')}; 20%+ short: {sg(f3, 'net')} on {f3['n_prim']} / {f3['n_hold']} picks.
The 2018-21 average is carried by a few large winners (the typical pick lost); since 2022 the heavily shorted picks lost more.
Ended a year 30%+ down: {pc(f2, 'down30')} of them against {pc(f0, 'down30')} for the whole list. Little short interest (under 2%) is no better: {sg(f4, 'net')}; under 2
days to cover {sg(d3, 'net')} (t {tt(d3)}). On the lists without the 20% / 40% rule, 10%+ short marks the same group that rule
selects: more picks that gain 50%+ ({pc(loose0, 'up50')} to {pc(loose2, 'up50')}) and more that end 30%+ down ({pc(loose0, 'down30')} to {pc(loose2, 'down30')}).
Rising or falling short interest, days to cover and the "squeeze setup" (10%+ short, 5+ days to cover) add nothing stable.
What the number is good for: it tells how many shares are bet against the insiders, and how crowded that bet is.
The page shows the number (list column "Short", Entry box line "Short interest"); no list or alert is gated by it.
"""


def company_section():
    f = RESULTS / "company_study.json"
    if not f.exists():
        return ""
    j = json.loads(f.read_text())
    rows = j["rows"]
    pc = lambda r, k: "" if r.get(k + "_prim") is None or r.get(k + "_hold") is None else f"{r[k + '_prim'] * 100:.0f}% / {r[k + '_hold'] * 100:.0f}%"
    sg = lambda r, k: "" if r.get(k + "_prim") is None or r.get(k + "_hold") is None else f"{r[k + '_prim'] * 100:+.1f}% / {r[k + '_hold'] * 100:+.1f}%"
    tt = lambda r: "" if r.get("t_prim") is None or r.get("t_hold") is None else f"{r['t_prim']:.1f} / {r['t_hold']:.1f}"
    get = lambda part, order, gate, h: next(r for r in rows if r["part"] == part and r["order"] == order and r["gate"] == gate and r["h"] == h)
    gates = lambda part, order: list(dict.fromkeys(r["gate"] for r in rows if r["part"] == part and r["order"] == order))

    def both(part, order):
        head = """| gate | rule | stocks | 63 days net | t | gross | vs IWM | 252 days net | t | vs IWM |
|---|---|---|---|---|---|---|---|---|---|"""
        out = []
        for g in gates(part, order):
            a, b = get(part, order, g, 63), get(part, order, g, 252)
            out.append(f"| {g} | {a['label']} | {a['n_prim']} / {a['n_hold']} | {sg(a, 'net')} | {tt(a)} | {sg(a, 'gross')} | {sg(a, 'vs_iwm')} | {sg(b, 'net')} | {tt(b)} | {sg(b, 'vs_iwm')} |")
        return head + "\n" + "\n".join(out)

    def insider(order):
        head = """| gate | rule | picks | 63 days net | t | 252 days net | t | gained 50%+ in a year | ended 30%+ down | typical year result |
|---|---|---|---|---|---|---|---|---|---|"""
        out = []
        for g in gates("insider", order):
            a, b = get("insider", order, g, 63), get("insider", order, g, 252)
            out.append(f"| {g} | {a['label']} | {a['n_prim']} / {a['n_hold']} | {sg(a, 'net')} | {tt(a)} | {sg(b, 'net')} | {tt(b)} | {pc(a, 'up50')} | {pc(a, 'down30')} | {sg(a, 'end')} |")
        return head + "\n" + "\n".join(out)
    page = "Fresh 20 as on the page"
    n0, f1, f3, n3, c2, m1, q1 = (get("insider", page, g, 63) for g in ("none", "F1", "F3", "N3", "C2", "M1", "Q1"))
    g1, g1y, g2y, g10y, g13, g13y, g16y = (get("all", "all stocks", "G1", 63), get("all", "all stocks", "G1", 252), get("all", "all stocks", "G2", 252),
                                           get("all", "all stocks", "G10", 252), get("all", "all stocks", "G13", 63), get("all", "all stocks", "G13", 252),
                                           get("all", "all stocks", "G16", 252))
    one = [r for r in rows if r["gate"] != "none" and ((r.get("t_prim") or 0) >= 3 or (r.get("t_hold") or 0) >= 3)]
    return f"""
### The company behind the stock, and any stock at all (`python -m insider.company`, my request 2026-12-06)
My words: "What would be another absolutely significant turn around improvement ... I want absolute golden mine" and "it
doesn't have to be insiders or anybody buy I just want a stock screener golden mine". Two parts, {j['trials']} trials fixed
beforehand. Data: SEC XBRL frames (shares outstanding, equity, cash, assets per quarter; net income and operating cash
flow per fiscal year), each counted only after a publication lag; share counts under 1 million are treated as errors.

**{j['passes']} of {j['trials']} pass the kill criteria. {j['near']} reach even t 2 in both windows.**

Part 1, every stock: {j['universe_lists']} month-end lists 2017-01 .. 2026-08 (the 12-month lookback costs the 2016 lists), about
{j['universe_per_list']:.0f} stocks a list ($1M+ traded a day, $1+, no split in 16 months, no funds), company figures known for
{j['with_company_figures'] * 100:.0f}%. Every stock a gate keeps is bought at the next open, equal weight. Net = against stocks of the same liquidity
and price group, after the spread; 2016-21 / 2022-26.

{both("all", "all stocks")}

The same gates inside my list rules (no split since 2016, up less than 30% in 63 days, 20%+ below the 52-week high,
volatility 40%+; about {j['list_rules_per_list']:.0f} stocks a list; G3 and G26 are empty by construction):

{both("all", "my list rules")}

Reading: the classic screens are worth -1% to +1% a quarter against comparable stocks, before and after costs, so cost
is not what kills them. Momentum is the nearest thing: top fifth {sg(g1, 'net')} in 3 months (t {tt(g1)}); over a year it is
{sg(g1y, 'net')} (t {tt(g1y)}), all of it since 2022. High return on equity is the mirror image: {sg(g10y, 'net')} over a year
(t {tt(g10y)}), all of it before 2022. A result in one window only: {len(one)} of the rows, none in both. The two signs that hold in both
windows are things to avoid, neither significant: companies that grew the share count 20%+ ({sg(g13, 'net')} in 3 months,
{sg(g13y, 'net')} in a year) and market caps under $300M ({sg(g16y, 'net')} in a year).

Part 2, insider purchases with the company figures (known for {j['insider_coverage'] * 100:.0f}% of the {j['insider_eligible']} eligible purchases):

{insider(page)}

Fresh 20 without the 20% / 40% rule:

{insider("Fresh 20 without the 20% / 40% rule")}

Every eligible insider purchase (no top-20 cut):

{insider("every eligible insider purchase")}

Reading: no return edge here either. What the figures do separate on the page's Fresh 20 is the large losers: a loss last
year {pc(f3, 'down30')} ended a year 30%+ down against {pc(f1, 'down30')} for profitable companies; share count up 20%+ {pc(n3, 'down30')};
under a year of cash {pc(c2, 'down30')}; market cap under $300M {pc(m1, 'down30')}; whole list {pc(n0, 'down30')}. Profitable companies with no
dilution (Q1): {pc(q1, 'down30')} ended 30%+ down and {pc(q1, 'up50')} gained 50%+ (whole list {pc(n0, 'up50')}), typical year result
{sg(q1, 'end')} against {sg(n0, 'end')}; its 63-day test is {sg(q1, 'net')} (t {tt(q1)}), not a pass. A description of risk, not an
edge. The page shows it as one Entry box line ("Company": market cap, share count change, profit or loss, cash runway).
"""


def fivex_section():
    f = RESULTS / "fivex_study.json"
    if not f.exists():
        return ""
    j = json.loads(f.read_text())
    rows = j["rows"]
    pc = lambda r, k, d=0: "" if r.get(k + "_prim") is None or r.get(k + "_hold") is None else f"{r[k + '_prim'] * 100:.{d}f}% / {r[k + '_hold'] * 100:.{d}f}%"
    sg = lambda r, k: "" if r.get(k + "_prim") is None or r.get(k + "_hold") is None else f"{r[k + '_prim'] * 100:+.0f}% / {r[k + '_hold'] * 100:+.0f}%"
    nn = lambda r, k, d=1: "" if r.get(k + "_prim") is None or r.get(k + "_hold") is None else f"{r[k + '_prim']:.{d}f} / {r[k + '_hold']:.{d}f}"
    get = lambda u, g, h: next(r for r in rows if r["universe"] == u and r["gate"] == g and r["h"] == h)
    gates = list(dict.fromkeys(r["gate"] for r in rows))

    def two(u):
        out = ["| | profile | events | 2x | 5x | same-price stocks 5x | times | 10x | ended half down | typical end | basket vs IWM | t |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for g in gates:
            r = get(u, g, 504)
            out.append(f"| {g} | {r['label']} | {r['n_prim']} / {r['n_hold']} | {pc(r, 'x2')} | {pc(r, 'x5', 1)} | {pc(r, 'same_px', 1)} | {nn(r, 'lift')} | {pc(r, 'x10', 1)} | {pc(r, 'half')} | {sg(r, 'median')} | {sg(r, 'basket')} | {nn(r, 't')} |")
        return "\n".join(out)

    def five():
        out = ["| | profile | events | 2x | 5x | 10x | ended half down | typical end |", "|---|---|---|---|---|---|---|---|"]
        for g in gates:
            r = get("A", g, 1260)
            out.append(f"| {g} | {r['label']} | {r['n_prim']} / {r['n_hold']} | {pc(r, 'x2')} | {pc(r, 'x5', 1)} | {pc(r, 'x10', 1)} | {pc(r, 'half')} | {sg(r, 'median')} |")
        return "\n".join(out)

    def exits():
        out = ["| set | exit | events | mean result | typical result | ended half down | ended doubled | days held | net vs IWM | t |", "|---|---|---|---|---|---|---|---|---|---|"]
        for r in j["exits"]:
            out.append(f"| {r['set_label']} | {r['label']} | {r['n_prim']} / {r['n_hold']} | {sg(r, 'raw')} | {sg(r, 'median')} | {pc(r, 'half')} | {pc(r, 'x2end')} | {nn(r, 'days', 0)} | {sg(r, 'net')} | {nn(r, 't')} |")
        return "\n".join(out)

    def years(k):
        out = ["| entry year | events | stocks | 5x | ended half down | typical end |", "|---|---|---|---|---|---|"]
        for y in j["years"][k]:
            out.append(f"| {y['year']} | {y['n']} | {y['stocks']} | {y['x5'] * 100:.1f}% | {y['half'] * 100:.0f}% | {y['median'] * 100:+.0f}% |")
        return "\n".join(out)

    def funds():
        out = ["| hold | fund-months | 2x | 5x | 10x | a loss at the end | ended half down | typical end |", "|---|---|---|---|---|---|---|---|"]
        for r in j["funds"]:
            out.append(f"| {r['h']} days | {r['n_prim']} / {r['n_hold']} | {pc(r, 'x2')} | {pc(r, 'x5')} | {pc(r, 'x10')} | {pc(r, 'loss')} | {pc(r, 'half')} | {sg(r, 'median')} |")
        out += ["", "| entry year | fund-months | 5x in 504 days | ended half down | typical end |", "|---|---|---|---|---|"]
        for y in j["fund_years"]:
            out.append(f"| {y['year']} | {y['n']} | {y['x5'] * 100:.0f}% | {y['half'] * 100:.0f}% | {y['median'] * 100:+.0f}% |")
        return "\n".join(out)
    a0, x1, x4, x8, x30, x36, x39, x11 = (get("A", g, 504) for g in ("none", "X1", "X4", "X8", "X30", "X36", "X39", "X11"))
    b0, b1, b8 = (get("A", g, 1260) for g in ("none", "X1", "X8"))
    fu = j["funds"][0]
    lead = ", ".join(f"{g} ({get('A', g, 504)['label']})" for g in j["lead"])
    return f"""
### 5-10x on every stock (`python -m insider.fivex`, my question 2026-12-06)
My words: "You want to explore anything I can do 5-10x with through shares?" Every stock, not only insider purchases:
{j['lists']} month-end lists 2017-01 .. 2024-09, about {j['per_list']:.0f} stocks a list ($0.50+, $100k+ traded a day, no funds, no split in the
prior 330 days), company figures known for {j['with_company'] * 100:.0f}%, revenue for {j['with_revenue'] * 100:.0f}%. 5x = 5 closes in a row at 5 times the entry within
504 trading days. Entries 2017-01 .. 2021-12 / 2022-01 .. 2024-10. {j['trials']} trials fixed beforehand.

**{j['finds']} of {j['profiles']} profiles find 5x stocks under the bars (twice the rate of same-priced stocks in both windows, 300+ events).
{j['baskets']} baskets pass. {j['exits_pass']} of {len(j['exits'])} exit rules pass.**

Base rates over 2 years: of all stocks {pc(a0, 'x2')} doubled at some point, {pc(a0, 'x5', 1)} reached 5x, {pc(a0, 'x10', 1)} reached 10x, {pc(a0, 'half')}
ended half down or worse. The 5x rate is mostly the price: $0.50-$5 {pc(x1, 'x5', 1)} (and {pc(x1, 'half')} ended half down, typical
end {sg(x1, 'median')}), above $20 {pc(x4, 'x5', 1)}, market cap $2B+ {pc(x8, 'x5', 1)}.

Universe A (every stock). "times" = the 5x rate against stocks of the same price band; basket = sell at 5x, else hold
504 days, net of the spread, against IWM:

{two("A")}

Universe B (no stock with a split since 2016, my rule):

{two("B")}

Reading: the profiles that hold the most 5x stocks for their price are {lead}. Heavily shorted stocks
(10%+ short: {pc(x30, 'x5', 1)}, {nn(x30, 'lift')} times same-priced stocks; with an insider purchase {pc(x39, 'x5', 1)}, {nn(x39, 'lift')} times) and beaten-down
stocks with positive cash flow ({pc(x36, 'x5', 1)}, {nn(x36, 'lift')} times) lead in 2017-21 and fade below the bar in 2022-24; their
baskets lost to IWM in 2022-24 ({sg(x30, 'basket')}, {sg(x39, 'basket')}, {sg(x36, 'basket')}). Fast revenue growth is not it: revenue up
30%+ {pc(x11, 'x5', 1)}, {nn(x11, 'lift')} times. By entry year (checked for the whole universe, $0.50-$5, X42 and the three leaders) the 5x
rate peaks for 2019-20 entries and falls to a third of that or less for 2021-22 entries: the year decides more than the profile.

$0.50-$5 by entry year:

{years("X1")}

The leading profile ({get('A', j['lead'][0], 504)['label']}) by entry year:

{years(j['lead'][0])}

5-year hold (1,260 days), entries 2017-01 .. 2019-06 / 2019-07 .. 2021-10; the halves share most of their years, so a
description only. All stocks: {pc(b0, 'x2')} doubled, {pc(b0, 'x5', 1)} reached 5x, typical end {sg(b0, 'median')}. $2B+: {pc(b8, 'x2')} doubled, {pc(b8, 'x5', 1)}
reached 5x, {pc(b8, 'half')} ended half down, typical end {sg(b8, 'median')}. $0.50-$5: {pc(b1, 'x5', 1)} reached 5x, {pc(b1, 'half')} ended half down,
typical end {sg(b1, 'median')}.

{five()}

Exits (universe A; results are raw, "net vs IWM" is against IWM over the same days after the spread):

{exits()}

Reading: on cheap stocks the mean is made by a few very large winners while the typical position loses about a third.
Selling at 2x gives those winners away. A 30% stop takes "ended half down" from about 40% to 3% but most positions hit
it (typical result -31%) and the mean falls. No exit turns the cheap sets positive against IWM in both windows.

3x leveraged index funds ({fu['funds']} that existed before 2016, every month-end 2016-01 on; a description, one market = one bet):

{funds()}

Largest fall from a high inside 2016-2026, per fund: {fu['fall_least'] * 100:.0f}% to {fu['fall_worst'] * 100:.0f}%, median {fu['fall_median'] * 100:.0f}%. The 5-year numbers describe one
decade in which the US index rose strongly; they are not a tested rule.
"""


def main(forward=None):
    from insider.run_study import masks as all_masks
    a = pd.read_parquet(DERIVED / "events_attached.parquet")
    audit = json.loads((RESULTS / "audit.json").read_text())
    trials = pd.read_csv(RESULTS / "trials.csv")
    core = {k: v for k, v in all_masks(a).items()}
    sel = ["base: every insider buy", "cluster: >=3 insiders in 30d", "role: CFO buys", "CMP: opportunistic insider",
           "size: >= $1M", "price < $1 (FLNA type)", "combo: FLNA profile (CEO, cluster>=2, < $1)"]
    t_q = rule_table(a, {k: core[k] for k in sel}, "cost_q", (5, 63, 252))
    t_g = rule_table(a.assign(zero=0.0), {k: core[k] for k in sel[:1]}, "zero")
    t_a = rule_table(a, {"base: every insider buy": core["base: every insider buy"],
                         "C1: cluster>=2 + $vol>=$5M": (a["dv20"] >= 5e6) & (a["cluster_30"] >= 2)}, "cost_auction", (5, 21, 63))
    ctl = trials[trials["rule"].str.startswith("CONTROL")][["window", "h", "n", "gross", "t_gross"]]
    base = trials[(trials["rule"] == "base: every insider buy") & trials["h"].isin([5, 63, 252])]
    q = pd.read_parquet(DERIVED / "quoted_spreads_sample.parquet")
    q["rt"] = (q["spread_open"] + q["spread_close"]) / 2
    au = pd.read_parquet(DERIVED / "auction_sizes_sample.parquet")
    au["cap"] = au[["open_cross_usd", "close_cross_usd"]].min(axis=1)
    cap = au.groupby("dec").agg(dv20=("dv20", "median"), auction=("cap", "median"))
    spr = q.assign(dec=q["cell"] // 3).groupby("dec")["rt"].median()
    caprows = "\n".join(f"| {d} | ${cap.loc[d, 'dv20']:,.0f} | {spr.get(d, np.nan) * 100:.2f}% | ${cap.loc[d, 'auction']:,.0f} | ${cap.loc[d, 'auction'] * 0.1:,.0f} |"
                        for d in cap.index)
    rule_cells = trials[~trials["rule"].str.contains(r"\[")]
    n_rules = rule_cells["rule"].nunique()
    n_cells = len(rule_cells.drop_duplicates(["rule", "h"]))
    piv = rule_cells.pivot_table(index=["rule", "h"], columns="window", values="t", aggfunc="first")
    both = int(((piv["primary"] >= 2) & (piv["holdout"] >= 2)).sum())
    fwd = ""
    if forward is not None:
        fwd = "\n".join(f"- **{k}**: {v['trades']} closed trades over {v['entry_days']} entry days, mean net {fmt(v['mean_net'])}, "
                        f"net vs IWM {fmt(v['mean_net_vs_iwm'])}, hit {v['hit'] * 100:.0f}%, t {fmt(v['t_days'], False)}"
                        for k, v in forward.items())
    text = f"""# Insider-purchase screener - results (2026-12-05)

## Verdict
**The screener works; the trade does not.** It finds every open-market insider purchase (SEC Form 4, code P), FLNA
included. The plan was fixed before any return was computed ([PREREGISTRATION.md](../PREREGISTRATION.md)). Under it,
**no rule makes money after the real cost of buying and selling.** {n_rules} rules x 5 horizons = {n_cells} cells;
**{both}** pass t >= 2 in both 2016-21 and 2022-26 at the measured bid-ask cost.
The same holds for following other big buyers (10 years of new 13D stakes, 10% holders, House members, and every
combination with insiders) and for entering as fast as possible (the real ask 2 minutes after publication, after hours
included): 0 pass, see "Follow the big buyers" and "ASAP" below. About 869 rules have been tried in all.
5-10x on every stock (48 profiles on price, size, company figures, revenue growth, short interest and insiders, in two
universes, a 5-year hold and 15 exit rules): 0 profiles hold 5x stocks at twice the rate of same-priced stocks in both
windows, 0 baskets and 0 exits pass; see "5-10x on every stock" below.
"No stocks that had stock splits" (the page's lists and alerts leave them out): the lists' results do not change and
nothing passes; stocks with a reverse split behind them were a clearly worse group; see that section below.
"Near the low, then 5x" (the shape of IOVA, KC, FLNA, JMIA: a 90%+ fall to an all-time low, no reverse split, then a fast
bounce): more 5x stocks in 2016-21, almost all from 2020; not in 2022-24; 0 of 126 sets pass; see that section below.
"Not near the high, not low volatility" (the page's Fresh 20, Best 20 and All view since 2026-12-06): more picks that gain
50%+ or double within a year, about twice as many that end 30%+ down, a negative typical result; 0 of 47 pass; see that
section below.
Short interest (% of shares short, days to cover, its change; FINRA data from 2018): 0 of 31 pass; heavily shorted stocks
with insider buying lost more since 2022; shown on the page as information only; see that section below.
Any stock, not only insider purchases (32 classic screens on company figures and price history: value, quality,
momentum, buybacks, dilution, size, short interest, combinations) and 20 company gates on the insider lists: 0 of 248
pass, none reaches t 2 in both windows; the company figures separate the large losers (losses, dilution, short cash,
micro caps) without making a tradable rule; see "The company behind the stock" below.
"Most recent, not already pumped" (Fresh 20, the page's default list): flat to negative after costs, and the stocks it
leaves out for having run up did better; see "Fresh 20" below.
"Stocks that can do 5-10x": one profile reaches 5x about twice as often as the average cheap stock (14% / 10% of cases in
2 years against 7% / 5%), but its typical case still loses and its basket is not proven; see that section below.

Why: the information is real but small, and most of it is priced before a screener user can buy.
- Gross (no cost), every buy beats size- and price-matched stocks by about +0.5% in 5 days, +1% in 63 days and +4% in 252
  days. Median 252-day result: -3.5% (a few big winners carry the mean).
- From the insider's trade to the filing-day close the stock gains {fmt(0.0066)} on average. From that close to the next
  open (the earliest a screener user can buy) it gains another {fmt(0.0084)}. The market reads the filing overnight.
- Crossing the quoted bid-ask (sampled from the real tape for 1,866 events) costs a median {q['rt'].median() * 100:.2f}% per
  round trip and a mean {q['rt'].mean() * 100:.2f}%. That is as large as the edge, and largest exactly where the edge lives
  (small, cheap stocks).
- Auction orders (buy in the opening cross, sell in the closing cross) avoid the spread, but the auctions of the stocks
  with the edge are tiny: a median $490 in the least liquid tenth. Where you can trade $5k+, the edge is about +0.2-0.3% a
  week and fails the 2022-26 check.

## Data audit
- SEC Form 4 bulk files 2006Q1-2026Q3 (83 quarters): 733,238 purchase and 2,536,597 sale rows after cleaning; 249,163
  buy events (company x filing day).
- Alpaca daily bars 2016-01-04 .. 2026-12-04 for 8,617 symbols incl. 3,572 that stopped trading (no survivorship bias).
- Events with prices: {audit['events_with_prices']:,}. Valid after the Form-4-price vs market-price check (ticker reuse,
  typos): {audit['valid']:,} ({audit['dropped_price_mismatch']:,} dropped). Primary 2016-21: {audit['primary']:,}; hold-out
  2022-26: {audit['holdout']:,}. Delisted within 63 days: {audit['delisted_before_63']:,} (last close used).
- Control (same stocks, random dates at least 6 months from any insider buy): primary gross 63-day
  {fmt(float(ctl[(ctl.window == 'primary') & (ctl.h == 63)].gross.iloc[0]))}; hold-out
  {fmt(float(ctl[(ctl.window == 'holdout') & (ctl.h == 63)].gross.iloc[0]))} (t
  {float(ctl[(ctl.window == 'holdout') & (ctl.h == 63)].t_gross.iloc[0]):.2f}). The hold-out control is not quite zero:
  2022-26 hold-out gains for these stocks are partly "this kind of stock", not "the insider bought".

## Gross signal (zero-cost diagnostic, abnormal return vs matched stocks)
{t_g}

## Pre-registered grading: net of the measured quoted spread + 5 bps
{t_q}

All {n_rules} rules with every horizon, plus [vs IWM] and other-cost versions: `trials.csv`; per-year 63-day numbers:
`yearly_car63.csv`. Cost-model check: the daily-bar spread estimator (Abdi-Ranaldo) gives a median of 0.72%; the real quotes
give a 0.55% median round trip, so both agree that costs are this large.

## Post-hoc: auction execution (10 bps) and capacity
{t_a}

Capacity = the smaller of the entry-day opening cross and the exit-day closing cross (700 sampled events, 2019-26):

| $-volume decile | median 20-day $ volume | median quoted round trip | median auction $ | 10% of it |
|---|---|---|---|---|
{caprows}

The 5-day edge sits in deciles 0-4, where a position is limited to a few hundred to a few thousand dollars.
In deciles 5+ (a $6k+ position), the edge at auction cost is +0.16% (2016-21, t 3.9) and +0.29% (2022-26, t 2.3, drop-5
t 1.8): kill criterion 5 fails.

## Forward check of the frozen candidate C1 (EDGAR filings after the last bulk quarter, never fitted)
Rule frozen in PREREGISTRATION.md (addendum) before any Q4 return was computed; graded once on filings 2026-10-01 ..
2026-11-25 (19,254 EDGAR purchase/sale rows; parser identical to the bulk file on 2026-09-29: 41/41 purchase rows,
117/117 sales). Pass = mean net vs IWM > 0 and t >= 2.
{fwd or "pending"}

**C1 is dead.** The "every buy" line is also negative over these 8 weeks. Paper ledger: `forward_ledger.csv`; re-grade
with `python -m insider.forward`. A measurement bug was fixed before this final grade: unadjusted bars had turned reverse
splits into fake gains (+3.3% on "every buy"). C1 was unaffected.

## FLNA (Filana Therapeutics, ex-Cassava SAVA)
CEO Richard Barry bought at $23.79 (Aug 2022), ~$26 (Mar 2023), $16.70 (Aug 2023), $2.24 (Sep 2025), $2.75 (Nov 2025),
$0.84 (Sep 2026) and $0.75-0.83 (Nov 2026); directors and the CFO joined. Entry on the open after each filing, 252 days later:
-28%, -35%, -31%, +70%, -68%, -77%; Sep 2026 -34% after 21 days. On 2025-09-23 the open was already +20% above the
CEO's price. As of 2026-12-04, FLNA closed at $0.956: +24% from the Nov 27 open. One stock, one run: anecdote, not
evidence. Q4 2026 (EDGAR, shown by the screener): CEO + CFO + director cluster filed 2026-11-18 at $0.466; the first
possible entry (Nov 19 open $0.58) was already +24% above the insiders' price; Nov 19 open -> Dec 4 close $0.956 = +65%.
The "FLNA profile" rule (CEO buying, >= 2 insiders, price < $1; 275 + 409 events) is in the table above: negative
after cost at 5 and 63 days, positive at 252 days but nowhere near significant (t 0.88 / 0.30, drop-5 t -1.99).

## Tests (python -m pytest -q tests: 67 pass)
No lookahead: entry is the next open; size cells, spreads and price features use only earlier bars. Returns stop at a
ticker-reuse gap. Random dates give ~0 abnormal return, and a planted +3% drift is found. Form 4 XML parsing, cleaning,
cluster / routine / first-buy logic, Newey-West t, auction and quote windows (DST).
House report, feed and 13D parsing, alert rules, de-duplication and price check, score, shortlist, trend, all-time low,
track record without lookahead, ledger groups, web server, price-band lists, 13D index parsing and subject matching, joint
buyer-group events, ASAP entry maths (ask, sessions, exits), the 5x rule (5 closes in a row, one-day jump cut), the 5-10x
list and its ledger, the Fresh 20 (newest first, run-up line, ledger), default alert rules, alerts marked against the
current rules, the insiders' price band, the refresh schedule and the already-running check, the split detector, split counting without lookahead, lists and
alerts without split stocks, low days and bounce triggers without lookahead, the 5x bars, page lists without near-high or low-volatility stocks, all-time high and low (older history joined, bad prints, mismatch rejected), short interest (publication lag, share-count checks), company figures (publication lags, gates). The page itself is checked
with 48 headless clicks (not part of pytest).

## Multiplicity and what was not testable
Rules x horizons: {n_cells} cells at the pre-registered cost, plus 2 more cost models and 7 capacity combos, post-hoc.
At ~35 rules the honest bar is t ~ 3.0. Not testable on free data: short interest, analyst coverage, sectors.

## Last lever: buy the minute the filing is public (2,000 sampled 2022-26 filings, `insider.intraday`)
SEC acceptance time from each filing header: 62% are accepted after 16:00, 29% during market hours, 9% before the open.
For the 470 accepted 09:30-15:50: buy at the open of the 1-minute bar 2 minutes after acceptance, pay half the quoted
spread, and sell at the closing cross on the 4th trading day after the filing day.
- Gain vs simply waiting for the next open: mean +0.20%, median +0.04%. Half-spread paid: 0.54% (0.14% in the liquid half).
- Net vs IWM: -0.23% per trade (t -0.58); liquid half (145 events) -0.24% (t 0.27). **Dead.** Speed does not rescue it.
"""
    text += accuracy_section() + picking_section()
    (RESULTS / "RESULTS.md").write_text(text, encoding="utf-8")
    return text


if __name__ == "__main__":
    from insider.forward import LEDGER, summary
    fw = None
    if LEDGER.exists():
        t = pd.read_csv(LEDGER, parse_dates=["filing_date", "entry_date"])
        fw = json.loads(json.dumps(summary(t[t["filing_date"] <= "2026-11-25"]), default=float))
    print(main(fw)[:3000])
