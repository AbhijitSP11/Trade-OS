"""Commands for the paper desk, alerts and inbox, breadth, the explorer, seasonality, stock
comparison, replay practice, Monte Carlo and saved screens. Registered by cli.main()."""
from __future__ import annotations

import json
import re
import sys

from .config import Settings
from .files import write_text

_COND = re.compile(r"^\s*([a-z0-9_]+)\s*(>=|<=|==)\s*(\S+)\s*$")


def _pct(v, d=1):
    return "–" if v is None else f"{v:+.{d}f}%"


# ---- paper desk -----------------------------------------------------------------------------

def cmd_paper(st: Settings, args) -> None:
    from .paper import desk
    try:
        v = desk.view(st)
    except desk.DeskError as e:
        sys.exit(str(e))
    print(f"Paper desk as of {v['as_of']} (started {v['started']}). Simulation only: no real orders.")
    print(f"Equity Rs {v['equity']:,.0f} ({_pct(v['total_return_pct'])}), cash Rs {v['cash']:,.0f}, "
          f"Nifty 50 over the same days {_pct(v['benchmark_return_pct'])}, max drawdown {v['max_drawdown_pct']:.1f}%\n")
    if v["positions"]:
        print(f"{'Stock':<12} {'Qty':>6} {'Entry':>10} {'Last':>10} {'P&L':>9} {'Stop':>10} {'Target':>10} {'Left':>5}")
        for p in v["positions"]:
            print(f"{p['symbol']:<12} {p['qty']:>6} {p['entry_price']:>10,.2f} {p['last_close']:>10,.2f} "
                  f"{_pct(p['unrealised_pct']):>9} {p['stop']:>10,.2f} {p['target']:>10,.2f} {p['sessions_left']:>5}")
    else:
        print("No open positions.")
    for p in v["positions"]:
        if p.get("hold"):
            h = p["hold"]
            jumped = h.get("kind") == "jump"
            what = f"opened on {h['date']} at" if jumped else f"stored close for {h['price_date']} moved"
            print(f"ON HOLD {p['symbol']} ({p['id']}): {what} {h['stored_close']:,.2f}, from {h['recorded_close']:,.2f}; "
                  f"{_pct(h['unadjusted_pct'])} against your entry if nothing is adjusted. Stop and target are paused.")
            print(f"  split or bonus: tradeos paper-resolve {p['id']} split --new-per-old 2 --ex-date YYYY-MM-DD")
            print(f"  {'a real move' if jumped else 'price correction'}: tradeos paper-resolve {p['id']} {'real' if jumped else 'correction'}")
        if p.get("renamed_to"):
            print(f"{p['symbol']} trades as {p['renamed_to']} now.")
        if p.get("stopped_since"):
            print(f"STOPPED TRADING {p['symbol']} ({p['id']}): no price since {p['stopped_since']}, still counted at it. Half of that would "
                  f"cost Rs {-p['if_half']:,.0f}, nothing Rs {-p['if_nothing']:,.0f}. It takes up no slot.")
            print(f"  once you know what was paid: tradeos paper-settle {p['id']} PRICE --date YYYY-MM-DD --why \"where you know it from\"")
        elif p.get("waiting_for"):
            print(f"WAITING {p['symbol']} ({p['id']}): no price for {p['waiting_for']}, stop not checked since. {p.get('waiting_note', '')}")
            print(f"  fetch prices again, or if it did not trade: tradeos paper-no-trade {p['id']}")
    for o in v["pending"]:
        late = ", price not here yet" if o.get("waiting_for") else ""
        print(f"waiting: {o['side']} {o['symbol']} (order {o['id']}, fills at the open of {o['fills_on']}{late})")
    s = v["stats"]
    if s["trades"]:
        print(f"\nClosed trades: {s['trades']}, won {s['win_rate_pct']:.0f}%, average {_pct(s['expectancy_pct'])}, "
              f"realised Rs {s['realised_pnl']:,.0f}")


def cmd_paper_buy(st: Settings, args) -> None:
    from .paper import desk
    try:
        if args.preview:
            pv = desk.preview_buy(st, args.symbol, ignore_stale=args.ignore_stale)
            for c in pv["checks"]:
                print(f"[{'ok' if c['ok'] else 'NO'}] {c['check']} {c['detail']}")
            if pv.get("est_qty"):
                print(f"about {pv['est_qty']} shares at ~{pv['est_price']:,.2f}, stop {pv['est_stop']:,.2f}, target {pv['est_target']:,.2f}; "
                      f"about Rs {pv['est_loss_at_stop']:,.0f} lost if the stop is hit ({pv['size_mode']} sizing)")
            return
        o = desk.place_buy(st, args.symbol, source=args.source, note=args.note, ignore_stale=args.ignore_stale)
    except desk.DeskError as e:
        sys.exit(str(e))
    if o["status"] == "rejected":
        sys.exit(f"Rejected: {o['reason']}")
    pv = o["preview"]
    print(f"Paper buy {o['symbol']} queued (order {o['id']}): about {pv['est_qty']} shares, fills at the open of {o['fills_on']}. "
          f"Stop {pv['est_stop']:,.2f}, target {pv['est_target']:,.2f} (reset from the fill price).")


def cmd_paper_sell(st: Settings, args) -> None:
    from .paper import desk
    try:
        o = desk.place_sell(st, args.position, note=args.note)
    except desk.DeskError as e:
        sys.exit(str(e))
    print(f"Paper sell {o['symbol']} queued (order {o['id']}); fills at the open of {o['fills_on']}.")


def cmd_paper_resolve(st: Settings, args) -> None:
    from .paper import desk
    try:
        p = desk.resolve(st, args.position, args.action, args.new_per_old, args.ex_date)
    except desk.DeskError as e:
        sys.exit(str(e))
    print(f"{p['symbol']}: resolved. Now {p['qty']:g} shares, stop {p['stop']:,.2f}, target {p['target']:,.2f}, {p['status']}.")


def cmd_reconcile(st: Settings, args) -> None:
    from .accounting import reconcile
    from .paper import desk
    if desk.load(st, create=False):
        desk.update(st)
    out = reconcile.everything(st)
    for r in out:
        print(f"{'OK ' if r['clean'] else '-- ' if r['clean'] is None else 'NOT EQUAL '}{r['book']}: {r['text']}")
        for x in r["lines"]:
            if args.all or not x["ok"] or x["explained"]:
                print(f"    {'ok' if x['ok'] else 'DIFFERENT'}  {x['what']}: {x['old']} | {x['new']}" + (f"  ({x['explained']})" if x["explained"] else ""))
    if any(r["clean"] is False for r in out):
        sys.exit(1)


def cmd_paper_dividend(st: Settings, args) -> None:
    from .paper import desk
    try:
        if args.event is None:
            due = desk.dividends_due(st, desk.update(st)["ledger"])
            for d in due:
                print(f"{d['event']:<6} {d['symbol']:<12} ex-date {d['ex_date']}  Rs {d['amount']:,.2f} due")
            print("" if due else "No dividends are due.")
            return
        if args.amount is None or args.date is None:
            sys.exit("Give --amount and --date as well")
        r = desk.dividend_paid(st, args.event, args.amount, args.date)
    except desk.DeskError as e:
        sys.exit(str(e))
    print(f"{r['symbol']}: Rs {r['paid']:,.2f} received.")


def cmd_actions(st: Settings, args) -> None:
    import pandas as pd
    from .data import actions, entered
    a = actions.recorded(st, [args.symbol.upper()] if args.symbol else None)
    rows = a if args.all or args.symbol else a[(a["problem"] != "") & (a["ex_date"] >= pd.Timestamp.now() - pd.Timedelta(days=365))]
    for r in rows.itertuples():
        what = r.problem or (f"{r.value:g} shares for 1" if r.kind == "shares" else f"Rs {r.value:g} a share")
        print(f"{r.ex_date.date()}  {r.symbol:<12} {r.kind:<9} {what} ({r.source})")
    if rows.empty:
        print("Nothing listed is unclear." if not (args.all or args.symbol) else "Nothing listed.")
    for e in entered.load(st):
        print(f"{e['ex_date']}  {e['symbol']:<12} {e['kind']:<9} entered by you, {e['id']}: " + ", ".join(
            f"{k} {e[k]}" for k in ("ratio", "amount", "cost_pct", "new_symbol") if k in e) + f" ({e['source']})")


def cmd_action_add(st: Settings, args) -> None:
    from .data import entered
    try:
        r = entered.add(st, {k: getattr(args, k) for k in ("symbol", "kind", "ex_date", "ratio", "amount", "cost_pct", "new_symbol", "source", "books")})
    except entered.ActionError as e:
        sys.exit(str(e))
    print(f"Saved {r['kind']} for {r['symbol']} on {r['ex_date']} ({r['id']}).")


def cmd_action_drop(st: Settings, args) -> None:
    from .data import entered
    try:
        r = entered.drop(st, args.id)
    except entered.ActionError as e:
        sys.exit(str(e))
    print(f"Dropped {r['kind']} for {r['symbol']} on {r['ex_date']}.")


def cmd_paper_settle(st: Settings, args) -> None:
    from .paper import desk
    try:
        p = desk.settle(st, args.position, args.price, args.date, args.why)
    except desk.DeskError as e:
        sys.exit(str(e))
    print(f"{p['symbol']}: closed at {p['exit_price']:,.2f} a share, P&L Rs {p['pnl']:,.0f}.")


def cmd_paper_no_trade(st: Settings, args) -> None:
    from .paper import desk
    try:
        p = desk.confirm_no_trade(st, args.position)
    except desk.DeskError as e:
        sys.exit(str(e))
    print(f"{p['symbol']}: checked through {p['checked_through']}, {p['status']}.")


def cmd_paper_cancel(st: Settings, args) -> None:
    from .paper import desk
    try:
        o = desk.cancel(st, args.order)
    except desk.DeskError as e:
        sys.exit(str(e))
    print(f"Cancelled {o['side']} {o['symbol']} ({o['id']}).")


def cmd_paper_reset(st: Settings, args) -> None:
    from .paper import desk
    if not args.yes:
        sys.exit("This starts a fresh paper desk. The old ledger is kept as a dated file. Add --yes to confirm.")
    kept = desk.reset(st)
    print(f"Fresh desk. Old ledger kept at {kept}" if kept else "No desk yet; nothing to reset.")


# ---- alerts and inbox -----------------------------------------------------------------------

def cmd_alerts(st: Settings, args) -> None:
    from .alerts import inbox
    rs = inbox.rules(st)
    if not rs:
        print("No alerts set. Example: tradeos alert-add price_above TCS --level 4200")
    for r in rs:
        print(f"{r['id']}  {'on ' if r.get('active', True) else 'off'}  {inbox.describe(r)}" + (f"  ({r['note']})" if r.get("note") else ""))
    a = inbox.settings(st)
    print("\nAutomatic: " + ", ".join(f"{k} {'on' if a[k] else 'off'}" for k in inbox.AUTO)
          + f"; Telegram {'on' if a['telegram'] else 'off'}")


def cmd_alert_add(st: Settings, args) -> None:
    from .alerts import inbox
    raw = {"kind": args.kind, "symbol": args.symbol, "level": args.level, "pct": args.pct, "ratio": args.ratio,
           "screen": args.screen, "note": args.note}
    if args.kind.startswith("screen_"):
        raw["screen"] = args.screen or args.symbol
    try:
        r = inbox.add_rule(st, raw)
    except inbox.AlertError as e:
        sys.exit(str(e))
    print(f"Alert {r['id']} set: {inbox.describe(r)}. Checked after each tradeos daily.")


def cmd_alert_drop(st: Settings, args) -> None:
    from .alerts import inbox
    print("removed" if inbox.drop_rule(st, args.id) else f"no alert {args.id}")


def cmd_inbox(st: Settings, args) -> None:
    from .alerts import inbox
    if args.check:
        r = inbox.run(st)
        print(f"{len(r['new'])} new alert(s)")
    items = inbox.inbox(st)
    show = items if args.all else [i for i in items if not i["read"]]
    if not show:
        print("Inbox empty." if args.all else "No unread alerts (tradeos inbox --all for everything).")
    for i in sorted(show, key=lambda x: (x["date"], x["created"]), reverse=True)[: args.top]:
        print(f"{i['date']}  {i['source']:<9} {i['title']}" + (f"\n{'':>22}{i['detail']}" if i.get("detail") else ""))
    if args.read:
        print(f"marked {inbox.mark_read(st)} as read")


# ---- breadth, explorer, seasonality, compare --------------------------------------------------

def cmd_breadth(st: Settings, args) -> None:
    from .market.breadth import breadth
    b = breadth(st)
    if not b["date"] or not b.get("today"):
        sys.exit("No NSE data stored yet. Run: tradeos eod --backfill")
    t = b["today"]
    print(f"Market breadth on {b['date']} ({b['universe']} stocks)")
    print(t["reading"])
    print(f"advancers {t['advancers']:.0f}, decliners {t['decliners']:.0f}; above 50-day "
          f"{t['above_50d_pct'] or 0:.0f}% (week ago {t['above_50d_week_ago'] or 0:.0f}%), above 200-day {t['above_200d_pct'] or 0:.0f}%")
    for k, label in (("gainers", "Top gainers"), ("losers", "Top losers"), ("volume", "Volume spikes")):
        rows = b["movers"].get(k, [])[:5]
        parts = []
        for r in rows:
            vr = f" {r['volume_ratio']:.1f}x" if k == "volume" and r["volume_ratio"] else ""
            parts.append(f"{r['symbol']} {_pct(r['day_pct'])}{vr}")
        print(f"{label}: " + ", ".join(parts))


def _conditions(items: list[str]) -> list[dict]:
    out = []
    for raw in items:
        m = _COND.match(raw)
        if not m:
            sys.exit(f"Bad condition {raw!r}. Write it like ret_3d<=-10 or deliv_pct>=60")
        f, op, v = m.groups()
        val = {"true": True, "false": False}.get(v.lower())
        out.append({"field": f, "op": op, "value": val if val is not None else float(v)})
    return out


def cmd_next(st: Settings, args) -> None:
    from .explore.behaviour import FIELDS, ExploreError, explore
    if args.fields:
        for k, v in FIELDS.items():
            print(f"{k:<20} {v}")
        return
    if not args.cond:
        sys.exit("Give at least one condition, e.g. tradeos next ret_3d<=-10 deliv_pct>=60 (tradeos next --fields)")
    try:
        r = explore(st, _conditions(args.cond), symbols=args.symbols.split(",") if args.symbols else None,
                    sector=args.sector, start=args.start, end=args.to, include_holdout=args.holdout, cooldown=args.cooldown)
    except ExploreError as e:
        sys.exit(str(e))
    print(f"{r['events']} matches in {r['stocks']} stocks, {r['start']} to {r['end']} "
          f"({r['matches_before_cooldown']} before the {r['cooldown']}-session cooldown)\n")
    print(f"{'After':>8} {'Avg':>8} {'Median':>8} {'Up %':>6} {'Any day':>9} {'Edge':>8}")
    for s in r["summary"]:
        print(f"{s['horizon']:>5} d  {_pct(s['event_mean']):>8} {_pct(s['event_median']):>8} "
              f"{(s['event_up_pct'] or 0):>5.0f}% {_pct(s['base_mean']):>9} {_pct(s['edge']):>8}")
    fh = r["first_hit"]
    if fh["target_first_pct"] is not None:
        print(f"\n{fh['target_pct']:.0f}% target before {fh['stop_pct']:.0f}% stop within {fh['window']} sessions: "
              f"{fh['target_first_pct']:.0f}% of decided cases ({fh['target']} target, {fh['stop']} stop, {fh['neither']} neither)")
    for n in r["notes"]:
        print(f"note: {n}")


def cmd_time_machine(st: Settings, args) -> None:
    from .explore.timemachine import TimeMachineError, run
    try:
        r = run(st, args.symbol, entry=args.entry, stop_pct=None if args.stop is None else args.stop / 100,
                target_pct=None if args.target is None else args.target / 100, horizon=args.days, as_of=args.as_of,
                lookback=args.lookback)
    except TimeMachineError as e:
        sys.exit(str(e))
    o, v = r["odds"], r["verdict"]
    print(f"Time Machine: {r['symbol']} as of {r['as_of']}, entry {r['entry']:,.2f}, stop {r['stop']:,.2f} "
          f"(-{r['stop_pct']:.0%}), target {r['target']:,.2f} (+{r['target_pct']:.0%}), time exit {r['horizon']} sessions")
    print(f"{r['runs']:,} replays from {r['pool']['sessions']} real sessions ({r['pool']['from']} to {r['pool']['to']})\n")
    print(f"Target first {o['target_first_pct']:.1f}%   stop first {o['stop_first_pct']:.1f}%   "
          f"neither (time exit) {o['neither_pct']:.1f}%   ended green {o['green_pct']:.1f}%")
    win = "–" if o["win_of_decided_pct"] is None else f"{o['win_of_decided_pct']:.1f}%"
    print(f"Wins among decided trades {win} vs break-even {r['breakeven_win_pct']:.1f}%: {v['label']}")
    rt = r["returns"]
    print(f"Average {_pct(rt['avg_pct'], 2)} ({rt['avg_r']:+.2f}R), held {rt['avg_days']:.0f} sessions on average; "
          f"5th to 95th percentile {_pct(rt['p5_pct'])} to {_pct(rt['p95_pct'])}")
    h = r["history"]
    if h.get("tries"):
        hw = "–" if h["win_of_decided_pct"] is None else f"{h['win_of_decided_pct']:.1f}%"
        print(f"\nHistory, same rule from every close {h['from']} to {h['to']} ({h['tries']} tries, about "
              f"{h['independent_about']} independent): target {h['target_pct']:.0f}%, stop {h['stop_pct']:.0f}%, "
              f"time {h['time_pct']:.0f}%, wins among decided {hw}: {r['history_verdict']['label']}")
    for n in r["notes"]:
        print(f"note: {n}")


def cmd_regime(st: Settings, args) -> None:
    from .market import regime
    if args.test:
        r = regime.test_gates(st, start=args.start, demo=args.demo)
        print(f"Market mood gate, {r['strategy']} strategy, {r['start']} to {r['end']} (before the held-back period)"
              + (" - SYNTHETIC DATA" if r["synthetic"] else ""))
        print(f"{'Gate':<9} {'Blocked':>8} {'CAGR':>8} {'Sharpe':>7} {'Max DD':>8} {'Trades':>7} {'Won':>6}  Report")
        for x in r["rows"]:
            f = lambda v, d=1: "–" if v is None else f"{v:.{d}f}"  # noqa: E731
            print(f"{x['gate']:<9} {x['blocked_evenings']:>8} {f(x['cagr_pct']):>7}% {f(x['sharpe'], 2):>7} "
                  f"{f(x['max_drawdown_pct']):>7}% {x['trades'] or 0:>7} {f(x['win_rate_pct'], 0):>5}%  {x['report']}")
        print("Keep a gate only if it lowers the drawdown without giving up most of the return, and check it on "
              "the held-back period once before trusting it. Set it in settings.toml [regime] gate.")
        return
    m = regime.today(st)
    if m["date"] is None:
        sys.exit("No stored prices yet.")
    yn = lambda v: "–" if v is None else ("yes" if v else "no")  # noqa: E731
    print(f"Market mood on {m['date']}: {m['mood'].upper()} (gate '{m['gate']}': "
          f"{'new buys BLOCKED' if m['blocked'] else 'new buys allowed'})")
    if m["index_label"]:
        print(f"  {m['index_label']} {m['index_close']:,.2f} vs {m['index_sma_days']}-day average {m['index_sma'] or 0:,.2f}: above? {yn(m['index_up'])}")
    print(f"  {m['above_200d_pct'] if m['above_200d_pct'] is not None else '–'}% of {m['stocks']} stocks above their 200-day average "
          f"(need {m['breadth_min']:.0f}%): {yn(m['breadth_ok'])}")
    print(f"  last {len(m['series'])} sessions: " + ", ".join(f"{k} {v}" for k, v in m["days_by_mood"].items()))


def cmd_levels(st: Settings, args) -> None:
    from .screener.levels import levels_for
    r = levels_for(st, args.symbol)
    if not r["levels"]:
        sys.exit(f"No levels for {args.symbol.upper()} (needs stored prices).")
    print(f"{r['symbol']} on {r['date']}, close {r['close']:,.2f}. Swing highs/lows over {r['lookback']} sessions, "
          f"{r['pivot']} each side, merged within {r['tolerance_pct']}%")
    for lv in r["levels"]:
        mark = " <- nearest" if lv in (r["support"], r["resistance"]) else ""
        print(f"  {lv['kind']:<10} {lv['price']:>10,.2f} {lv['distance_pct']:>+7.1f}%  {lv['touches']} touch(es), last {lv['last_touch']}{mark}")
    if r["stop"]:
        print(f"Stop just under support: {r['stop']:,.2f} ({(r['stop'] / r['close'] - 1) * 100:+.1f}%)")


def cmd_seasonality(st: Settings, args) -> None:
    from .explore.compare import MONTHS, CompareError, seasonality
    try:
        s = seasonality(st, symbol=args.symbol, sector=args.sector)
    except CompareError as e:
        sys.exit(str(e))
    print(f"Seasonality: {s['label']} ({s['first']} to {s['last']})")
    print("Year  " + " ".join(f"{m:>6}" for m in MONTHS) + "   Year")
    for y in s["years"]:
        print(f"{y['year']}  " + " ".join("     –" if y[m] is None else f"{y[m]:>+6.1f}" for m in MONTHS) + f" {y['year_ret']:>+6.1f}")
    print("Avg   " + " ".join("     –" if m["avg"] is None else f"{m['avg']:>+6.1f}" for m in s["months"]))
    print("Up %  " + " ".join("     –" if m["up_pct"] is None else f"{m['up_pct']:>6.0f}" for m in s["months"]))
    print(s["note"])


def cmd_compare_stocks(st: Settings, args) -> None:
    from .explore.compare import CompareError, compare
    try:
        c = compare(st, args.symbols, args.period)
    except CompareError as e:
        sys.exit(str(e))
    print(f"{', '.join(c['symbols'])} from {c['start']} to {c['end']}\n")
    print(f"{'Stock':<12} {'Return':>8} {'Vol':>6} {'Max DD':>8} {'Now DD':>8} {'Deliv':>6} {'Score':>6} Verdict")
    for r in c["rows"]:
        deliv = "–" if r["avg_delivery_20d"] is None else f"{r['avg_delivery_20d']:.0f}%"
        score = "–" if r.get("score") is None else f"{r['score']:.0f}"
        print(f"{r['symbol']:<12} {_pct(r['total_return_pct']):>8} {(r['volatility_pct'] or 0):>5.0f}% "
              f"{r['max_drawdown_pct']:>7.1f}% {r['current_drawdown_pct']:>7.1f}% {deliv:>6} {score:>6} {r.get('verdict') or ''}")


# ---- replay, Monte Carlo, saved screens ------------------------------------------------------

def cmd_replay_score(st: Settings, args) -> None:
    from .practice.replay import scorecard
    s = scorecard(st)
    if not s["hands"]:
        print("No practice hands yet. Open the Practice tab in the dashboard (tradeos serve).")
        return
    print(f"{s['hands']} hands: {s['buys']} buys (won {s['buy_win_pct'] or 0:.0f}%), {s['avoids']} avoids "
          f"(right {s['avoid_correct_pct'] or 0:.0f}%)")
    print(f"Your average buy {_pct(s['your_avg_buy_pct'])} vs buying every hand {_pct(s['baseline_avg_pct'])}: "
          f"skill {_pct(s['skill_pct'])}. {s['note']}")


def cmd_montecarlo(st: Settings, args) -> None:
    from . import runs
    from .backtest.montecarlo import monte_carlo
    try:
        d = runs.report_dir(st, args.report)
    except Exception:  # noqa: BLE001
        sys.exit(f"No report {args.report!r} (tradeos variants or the Results tab list them)")
    mc = monte_carlo(runs.read_csv(d / "trades.csv"), int(st.section("portfolio").get("max_positions", 5)))
    if mc["trades"] < 5:
        sys.exit(mc["note"])
    a, br, rd = mc["actual"], mc["bootstrap_return"], mc["reshuffle_drawdown"]
    print(f"{mc['trades']} trades, {mc['runs']} runs (seed {mc['seed']})")
    print(f"Backtest: return {_pct(a['return_pct'])}, max drawdown {a['max_drawdown_pct']:.1f}%")
    print(f"Bootstrap return: 5% {_pct(br['p5'])}, median {_pct(br['p50'])}, 95% {_pct(br['p95'])}; "
          f"chance of a loss {mc['loss_chance_pct']:.0f}%")
    print(f"Reshuffled drawdown: median {rd['p50']:.1f}%, worst 5% {rd['p5']:.1f}%")
    for n in mc["notes"]:
        print(f"note: {n}")


def cmd_screen_save(st: Settings, args) -> None:
    from .screener.custom import ScreenError, save
    raw = sys.stdin.read() if args.file == "-" else open(args.file, encoding="utf-8").read()
    try:
        p = save(st, json.loads(raw))
    except (ScreenError, json.JSONDecodeError) as e:
        sys.exit(f"Not saved: {e}")
    print(f"Saved screen {p.id} ({p.label}). Run: tradeos screen --preset {p.id}")


def cmd_screen_drop(st: Settings, args) -> None:
    from .screener.custom import drop
    print("removed" if drop(st, args.id) else f"no saved screen {args.id}")


# ---- Upstox fundamentals ---------------------------------------------------------------------

def _fmt(v) -> str:
    return "–" if v is None or v != v else f"{v:,.2f}"


def print_fund(st: Settings, symbol: str, history: int = 6) -> None:
    from .rules.upstox_fundamentals import UPSTOX_FIELDS, describe
    d = describe(st, symbol)
    if not d["coverage"]:
        print(f"{d['symbol']}: nothing stored from Upstox yet (tradeos upstox-fund {d['symbol']})")
        return
    print(f"{d['symbol']}: what Upstox has given so far")
    for c in d["coverage"]:
        print(f"  {c['endpoint']:<18} {c['periods']:>3} periods  {c['first']} .. {c['last']}  ({len(c['items'])} items)")
    rows = d["rows"].tail(history)
    if rows.empty:
        return
    print(f"\nRule fields by the day they became public (last {len(rows)}):")
    print(f"  {'field':<22}" + "".join(f"{r.fund_as_of:%Y-%m-%d}".rjust(12) for r in rows.itertuples()))
    for k in UPSTOX_FIELDS:
        vals = rows[k].tolist()
        if all(v != v for v in vals):
            continue
        print(f"  {k:<22}" + "".join(_fmt(v).rjust(12) for v in vals))


def cmd_upstox_fund(st: Settings, args) -> None:
    from .data import upstox
    from .rules import upstox_fundamentals as uf
    if args.rebuild:
        rows = uf.update_facts(st)
        print(f"rebuilt from saved files: {rows['symbol'].nunique() if not rows.empty else 0} stocks, {len(rows)} dated rows")
        return
    if not upstox.token():
        sys.exit(f"Set {upstox.TOKEN_ENV} in .env first (Upstox > Developer Apps > Analytics token).")
    symbols = args.symbols or (["RELIANCE"] if args.check else None)
    try:
        r = uf.sync(st, symbols=symbols, limit=args.limit, max_age_days=args.max_age)
    except upstox.UpstoxAuthError as e:
        sys.exit(str(e))
    print(f"upstox: fetched {len(r['fetched'])} stock(s)")
    if r["no_isin"]:
        print(f"no ISIN for {', '.join(r['no_isin'][:20])} (run tradeos nse-masters)")
    for sym, err in list(r["errors"].items())[:20]:
        print(f"  {sym}: {err}")
    if args.check or (symbols and len(symbols) <= 3):
        for s in r["fetched"]:
            print()
            print_fund(st, s)


def cmd_fund(st: Settings, args) -> None:
    print_fund(st, args.symbol, history=args.history)


def upstox_daily(st: Settings) -> None:
    """Part of tradeos daily: refresh the stalest stocks when a token is set."""
    from .data import upstox
    from .rules import upstox_fundamentals as uf
    cfg = {"daily": True, "daily_limit": 80, **st.section("upstox")}
    if not cfg["daily"]:
        return
    if not upstox.token():
        print("upstox fundamentals: skipped (no UPSTOX_ACCESS_TOKEN in .env)")
        return
    try:
        r = uf.sync(st, limit=int(cfg["daily_limit"]), progress=None)
    except upstox.UpstoxError as e:
        print(f"upstox fundamentals: stopped ({e})")
        return
    print(f"upstox fundamentals: refreshed {len(r['fetched'])} stock(s)"
          + (f", {len(r['errors'])} with errors (tradeos upstox-fund SYMBOL to see)" if r["errors"] else ""))


# ---- deep research -----------------------------------------------------------------------------

def cmd_deep(st: Settings, args) -> None:
    from .deep import analyze, pdftext, store
    if not args.symbol:
        rows = store.researched(st)
        if not rows:
            print("no deep research yet: tradeos deep-add SYMBOL file.pdf, then tradeos deep-run SYMBOL")
        for r in rows:
            print(f"{r['symbol']:<14} {r['docs']:>2} docs  {(r['verdict'] or '-').upper():<6} {(r['created'] or '')[:10]}  {r['one_line']}")
        return
    try:
        sym = store.check_symbol(args.symbol)
    except store.DeepError as e:
        sys.exit(str(e))
    items = store.docs(st, sym)
    print(f"{sym}: {len(items)} document(s)")
    for d in items:
        secs = ", ".join(f"{s['label']} p.{s['pages'][0]}-{s['pages'][-1]}" for s in d.get("sections", []))
        print(f"  {d['id']}  {pdftext.KINDS[d['kind']]:<26} {d.get('period') or '?':<9} {len(d['kept_pages']):>3}/{d['pages']} pages kept"
              f"{'  SCANNED' if d.get('scanned') else ''}  {d['name']}")
        if secs:
            print(f"      {secs}")
        if d.get("pick_note"):
            print(f"      note: {d['pick_note']}")
    r = store.latest(st, sym)
    if not r:
        print("no report yet: tradeos deep-run " + sym)
        return
    ps = r.get("promise_score") or {}
    print(f"\nLatest report {r['created'][:16]} ({r['model']}): {r['verdict'].upper()} ({r['confidence']} confidence)")
    print(f"  {r['one_line']}")
    if ps.get("judged"):
        print(f"  promises kept: {ps['kept_pct']}% of {ps['judged']} judged ({ps['kept']} kept, {ps['partly']} partly, {ps['missed']} missed)")
    for f in r.get("red_flags", []):
        print(f"  flag [{f['severity']}] {f['area']}: {f['detail']}  ({f['cite']})")
    if args.full:
        import json
        print(json.dumps(r, indent=1, ensure_ascii=False))


def cmd_deep_add(st: Settings, args) -> None:
    from pathlib import Path
    from .deep import pdftext, store
    for f in args.files:
        p = Path(f)
        try:
            d = store.add(st, args.symbol, p.read_bytes(), p.name, args.kind, args.period)
        except (OSError, store.DeepError, pdftext.PdfError) as e:
            print(f"{p.name}: {e}")
            continue
        print(f"{p.name}: {pdftext.KINDS[d['kind']]} {d.get('period') or '(period unknown: set with --period)'}, "
              f"{len(d['kept_pages'])} of {d['pages']} pages kept{', SCANNED (sent whole if small)' if d['scanned'] else ''}  id {d['id']}")


def cmd_deep_drop(st: Settings, args) -> None:
    from .deep import store
    try:
        ok = store.remove(st, args.symbol, args.doc)
    except store.DeepError as e:
        sys.exit(str(e))
    print("removed" if ok else "no such document")


def cmd_deep_run(st: Settings, args) -> None:
    from .deep import analyze, store
    try:
        pl = analyze.plan(st, store.check_symbol(args.symbol))
        print(f"reading {len(pl['docs'])} document(s) section by section (several Gemini calls, a few minutes)")
        r = analyze.run(st, args.symbol, progress=lambda i, n, t: print(f"  [{i}/{n}] {t}", flush=True))
    except store.DeepError as e:
        sys.exit(str(e))
    for n in r.get("model_notes", []):
        print(f"  note: {n}")
    q = r["quotes_checked"]
    print(f"{r['symbol']}: {r['verdict'].upper()} ({r['confidence']} confidence)  {r['one_line']}")
    print(f"  models: {', '.join(r['models_used'])}; {r['calls']} calls; quotes found in the PDFs: {q['verified']} of {q['total']}")
    if r["unchecked_cites"]:
        print(f"  {r['unchecked_cites']} citation(s) point at pages Gemini was not given: check those by hand")
    print(f"  saved as report {r['id']}; read it on the Deep research page, or tradeos deep {r['symbol']} --full")


def cmd_deep_pack(st: Settings, args) -> None:
    from pathlib import Path
    from .deep import pack, store
    try:
        name, text = pack.build(st, args.symbol)
    except store.DeepError as e:
        sys.exit(str(e))
    out = Path(args.out or name)
    write_text(out, text, encoding="utf-8")
    print(f"wrote {out} ({len(text):,} characters, about {len(text) // 4000}k tokens): attach it in Claude and send its request")


def cmd_backup(st: Settings, args) -> None:
    from . import backup
    if not backup.current_files(st):
        sys.exit(f"There is no data to back up in {st.data_dir}. Run this from your Trade OS folder.")
    try:
        path = backup.backup(st, args.to)
    except (backup.BackupError, OSError) as e:
        sys.exit(f"No backup was made: {e}")
    print(f"Backup written and checked: {path} ({len(backup.verify(path))} files)")
    print("It holds your holdings and trades. Keep it on your own drives, ideally a second one.")


def cmd_restore(st: Settings, args) -> None:
    from . import backup
    try:
        if args.into:
            n = backup.restore_into(args.archive, args.into, st)
            print(f"Restored {n} files into {args.into}. Every file matched its recorded hash.")
        elif args.replace:
            n, safety = backup.restore_replace(st, args.archive)
            print(f"Restored {n} files. Your previous data is in {safety}")
        else:
            sys.exit("Say where to restore: --into <empty folder> to check a backup, or --replace to overwrite "
                     "your current data (it is backed up first).")
    except (backup.BackupError, OSError) as e:
        sys.exit(str(e))


def register(sub) -> dict:
    s = sub.add_parser("backup", help="save your data, settings and reports to a checked zip file")
    s.add_argument("--to", help="folder for the backup (default: backups/)")
    s = sub.add_parser("restore", help="restore a backup")
    s.add_argument("archive")
    g = s.add_mutually_exclusive_group()
    g.add_argument("--into", help="unpack into this empty folder; your data is not touched")
    g.add_argument("--replace", action="store_true", help="overwrite current data, after backing it up")
    s = sub.add_parser("paper", help="the paper trading desk: positions, waiting orders, results (simulation only)")
    s = sub.add_parser("paper-buy", help="queue a paper buy for the next open, gated by the risk rules")
    s.add_argument("symbol"); s.add_argument("--source", default="manual"); s.add_argument("--note", default="")
    s.add_argument("--ignore-stale", action="store_true", help="buy even if a held stock is waiting for a price or on hold")
    r = sub.add_parser("paper-resolve", help="say why a held stock's price changed: a split or bonus, a price correction, or a real move")
    r.add_argument("position"); r.add_argument("action", choices=["split", "correction", "real"])
    r.add_argument("--new-per-old", type=float, help="shares you now have for each old share (2 for a 1:1 bonus)")
    r.add_argument("--ex-date")
    r = sub.add_parser("reconcile", help="compare the old sums with the event list; ends with an error if they differ")
    r.add_argument("--all", action="store_true", help="also show every line that agrees")
    r = sub.add_parser("paper-dividend", help="list the dividends due on paper holdings, or mark one as paid")
    r.add_argument("event", nargs="?"); r.add_argument("--amount", type=float, help="rupees received, after tax"); r.add_argument("--date")
    r = sub.add_parser("actions", help="splits, bonuses and dividends: what is listed, what is unclear, what you entered")
    r.add_argument("symbol", nargs="?"); r.add_argument("--all", action="store_true")
    r = sub.add_parser("action-add", help="enter a rights issue, merger or demerger, or correct a split or dividend")
    r.add_argument("symbol"); r.add_argument("kind", choices=["rights", "merger", "demerger", "shares", "dividend", "real"])
    r.add_argument("--ex-date", required=True); r.add_argument("--source", required=True, help="where you know it from")
    r.add_argument("--ratio", type=float, help="new shares for each share held (shares: shares after for each before)")
    r.add_argument("--amount", type=float, help="rights: price of a new share; dividend or merger: rupees a share")
    r.add_argument("--cost-pct", type=float, help="demerger: percent of your cost that goes to the new share")
    r.add_argument("--new-symbol"); r.add_argument("--books", nargs="+", choices=["paper", "portfolio"])
    r = sub.add_parser("action-drop", help="take back an entry that was not used yet")
    r.add_argument("id")
    r = sub.add_parser("paper-settle", help="close a stock that stopped trading with what was paid for it (0 writes it off)")
    r.add_argument("position"); r.add_argument("price", type=float)
    r.add_argument("--date", required=True); r.add_argument("--why", required=True, help="where you know it from")
    r = sub.add_parser("paper-no-trade", help="confirm a held stock did not trade on the days with no price")
    r.add_argument("position")
    s.add_argument("--preview", action="store_true", help="show the size and every gate without placing it")
    s = sub.add_parser("paper-sell", help="queue a paper sell of an open position (symbol or position id)")
    s.add_argument("position"); s.add_argument("--note", default="")
    s = sub.add_parser("paper-cancel", help="cancel a waiting paper order by id")
    s.add_argument("order")
    s = sub.add_parser("paper-reset", help="start a fresh paper desk (the old ledger is kept)")
    s.add_argument("--yes", action="store_true")
    sub.add_parser("alerts", help="list your alerts and which automatic alerts are on")
    s = sub.add_parser("alert-add", help="add an alert: price_above, price_below, move, volume, screen_enter, screen_exit")
    s.add_argument("kind"); s.add_argument("symbol", nargs="?", default="")
    s.add_argument("--level", type=float); s.add_argument("--pct", type=float); s.add_argument("--ratio", type=float)
    s.add_argument("--screen"); s.add_argument("--note", default="")
    s = sub.add_parser("alert-drop", help="remove an alert by id")
    s.add_argument("id")
    s = sub.add_parser("inbox", help="unread alerts (from tradeos daily); --check to evaluate now, --read to mark read")
    s.add_argument("--all", action="store_true"); s.add_argument("--read", action="store_true")
    s.add_argument("--check", action="store_true"); s.add_argument("--top", type=int, default=50)
    sub.add_parser("breadth", help="market breadth: advancers, share above 50/200-day, new highs and lows, movers")
    s = sub.add_parser("next", help="what happened next after days matching conditions, e.g. ret_3d<=-10 deliv_pct>=60")
    s.add_argument("cond", nargs="*"); s.add_argument("--fields", action="store_true")
    s.add_argument("--symbols"); s.add_argument("--sector"); s.add_argument("--from", dest="start"); s.add_argument("--to")
    s.add_argument("--holdout", action="store_true", help="include the held-back research period (logged)")
    s.add_argument("--cooldown", type=int, default=10)
    s = sub.add_parser("regime", help="market mood today (Nifty trend + breadth); --test backtests the buy gate off/weak/caution")
    s.add_argument("--test", action="store_true"); s.add_argument("--demo", action="store_true")
    s.add_argument("--from", dest="start", default="2017-01-01")
    s = sub.add_parser("levels", help="support and resistance levels for a stock, from swing highs and lows")
    s.add_argument("symbol")
    s = sub.add_parser("time-machine", help="replay one trade 10,000 times with the stock's own daily moves: target vs stop odds")
    s.add_argument("symbol"); s.add_argument("--entry", type=float, help="default: last close")
    s.add_argument("--stop", type=float, help="stop, %% below entry (default [exits] stop_pct)")
    s.add_argument("--target", type=float, help="target, %% above entry (default [exits] target_pct)")
    s.add_argument("--days", type=int, help="time exit in sessions (default [exits] time_exit_trading_days)")
    s.add_argument("--as-of", dest="as_of", help="replay as if standing on this date (YYYY-MM-DD)")
    s.add_argument("--lookback", type=int, default=750, help="sessions in the replay pool (default 750)")
    s = sub.add_parser("seasonality", help="month-by-month returns for a stock, a sector (--sector) or the Nifty 50")
    s.add_argument("symbol", nargs="?"); s.add_argument("--sector")
    s = sub.add_parser("compare-stocks", help="up to 5 stocks side by side: return, risk, delivery, score")
    s.add_argument("symbols", nargs="+"); s.add_argument("--period", default="1y", choices=["3m", "6m", "1y", "3y", "5y", "max"])
    sub.add_parser("replay-score", help="your bar replay practice scorecard (play in the Practice tab)")
    s = sub.add_parser("montecarlo", help="Monte Carlo on a backtest report's trades (reshuffle and bootstrap)")
    s.add_argument("report")
    s = sub.add_parser("screen-save", help="save your own screen from a JSON file (or - for stdin); used by /screen")
    s.add_argument("file")
    s = sub.add_parser("screen-drop", help="remove one of your saved screens")
    s.add_argument("id")
    s = sub.add_parser("upstox-fund", help="fetch company fundamentals from Upstox (watchlist, portfolio, Nifty 500; stalest first)")
    s.add_argument("symbols", nargs="*", help="only these stocks (fetched even if recent)")
    s.add_argument("--limit", type=int, help="at most this many stocks this run")
    s.add_argument("--max-age", type=int, help="skip stocks fetched within this many days (default [upstox] max_age_days)")
    s.add_argument("--check", action="store_true", help="fetch one stock (default RELIANCE) and show what was read")
    s.add_argument("--rebuild", action="store_true", help="re-read every saved Upstox file (no network)")
    s = sub.add_parser("fund", help="a stock's Upstox fundamentals: periods stored and rule fields by public date")
    s.add_argument("symbol"); s.add_argument("--history", type=int, default=6)
    s = sub.add_parser("deep", help="deep research: documents added and the latest Gemini verdict (all stocks without a symbol)")
    s.add_argument("symbol", nargs="?"); s.add_argument("--full", action="store_true", help="print the whole report as JSON")
    s = sub.add_parser("deep-add", help="add company PDFs you downloaded (annual report, transcript, presentation, rating)")
    s.add_argument("symbol"); s.add_argument("files", nargs="+")
    s.add_argument("--kind", choices=["annual_report", "transcript", "presentation", "rating", "other"], help="default: guessed")
    s.add_argument("--period", help="e.g. FY26 or Q2 FY27 (default: guessed from the file)")
    s = sub.add_parser("deep-drop", help="remove a deep research document by id")
    s.add_argument("symbol"); s.add_argument("doc")
    s = sub.add_parser("deep-run", help="Gemini writes an analyst report section by section from the kept pages and Trade OS's numbers")
    s.add_argument("symbol")
    s = sub.add_parser("deep-pack", help="one Markdown file (brief, tables, pages) to attach in Claude for the deepest write-up")
    s.add_argument("symbol"); s.add_argument("--out", help="file name (default SYMBOL-research-pack-DATE.md)")
    s = sub.add_parser("track", help="daily close tracking of portfolio stocks: list, or SYMBOL to start (--off to stop)")
    s.add_argument("symbol", nargs="?"); s.add_argument("--off", action="store_true")
    s = sub.add_parser("track-run", help="record today's Upstox close for tracked stocks (after 15:35 IST; --force to run now)")
    s.add_argument("--force", action="store_true")
    s = sub.add_parser("health", help="is everything working: prices, nightly run, second source, backup, keys")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("calendar", help="NSE trading days, and which stored days are missing")
    s.add_argument("--year", type=int)
    s.add_argument("--add", nargs="+", metavar="DATE closed|open NAME", help="record a change NSE announced, e.g. --add 2027-02-18 closed State election")
    s = sub.add_parser("daily-schedule", help="show (or --install) the Windows task that runs tradeos daily every evening")
    s.add_argument("--install", action="store_true"); s.add_argument("--at", help="HH:MM, default [nightly] run_at (19:30)")
    s = sub.add_parser("track-schedule", help="show (or --install) the Windows Task Scheduler task for track-run on weekdays")
    s.add_argument("--install", action="store_true")
    return {
        "backup": cmd_backup, "restore": cmd_restore,
        "paper-resolve": cmd_paper_resolve, "paper-no-trade": cmd_paper_no_trade, "paper-settle": cmd_paper_settle,
        "reconcile": cmd_reconcile, "paper-dividend": cmd_paper_dividend, "actions": cmd_actions, "action-add": cmd_action_add, "action-drop": cmd_action_drop,
        "track": cmd_track, "track-run": cmd_track_run, "track-schedule": cmd_track_schedule,
        "health": cmd_health, "calendar": cmd_calendar, "daily-schedule": cmd_daily_schedule,
        "deep": cmd_deep, "deep-add": cmd_deep_add, "deep-drop": cmd_deep_drop, "deep-run": cmd_deep_run, "deep-pack": cmd_deep_pack,
        "upstox-fund": cmd_upstox_fund, "fund": cmd_fund,
        "paper": cmd_paper, "paper-buy": cmd_paper_buy, "paper-sell": cmd_paper_sell, "paper-cancel": cmd_paper_cancel,
        "paper-reset": cmd_paper_reset, "alerts": cmd_alerts, "alert-add": cmd_alert_add, "alert-drop": cmd_alert_drop,
        "inbox": cmd_inbox, "breadth": cmd_breadth, "next": cmd_next, "time-machine": cmd_time_machine, "regime": cmd_regime, "levels": cmd_levels, "seasonality": cmd_seasonality,
        "compare-stocks": cmd_compare_stocks, "replay-score": cmd_replay_score, "montecarlo": cmd_montecarlo,
        "screen-save": cmd_screen_save, "screen-drop": cmd_screen_drop,
    }


# ---- portfolio daily tracking -------------------------------------------------------------------

def cmd_track(st: Settings, args) -> None:
    from .portfolio import tracking
    if args.symbol:
        try:
            tracking.set_tracking(st, args.symbol, on=not args.off)
        except ValueError as e:
            sys.exit(str(e))
        print(f"{args.symbol.upper()}: tracking {'off' if args.off else 'on'}")
    s = tracking.summary(st)
    if not s["stocks"]:
        print("no stocks tracked: tradeos track SYMBOL, or the Track daily button on the Portfolio page")
        return
    for r in s["stocks"]:
        lt = r["latest"] or {}
        print(f"{r['symbol']:<14} since {r['since']}  {r['days']:>3} days  "
              + (f"close {lt['close']:.2f} on {lt['date']}  day {_pct(lt.get('day_pct'))}  since tracking {_pct(lt.get('since_tracking_pct'))}"
                 if lt else "no close recorded yet")
              + (f"  [{lt['notes']}]" if lt.get("notes") else ""))
    lr = s["last_run"]
    print(f"next: {s['state']} (runs weekdays after {s['run_after']} IST)"
          + (f"; last run {lr.get('ran_at', '')[:16]}: {lr.get('message', '')}" if lr else ""))


def cmd_track_run(st: Settings, args) -> None:
    from .portfolio import tracking
    r = tracking.run(st, force=args.force)
    if r["status"] in ("skipped", "idle"):
        print(f"tracking: not run ({r['message']}); use --force to run now")


def cmd_track_schedule(st: Settings, args) -> None:
    import subprocess
    from .portfolio import tracking
    cmd = tracking.schedule_command(st)
    shown = " ".join(c if " " not in c or c.startswith('"') else f'"{c}"' for c in cmd)
    print("Windows Task Scheduler task (uses this PC's clock, so it should be set to India time):")
    print("  " + shown)
    if not args.install:
        print("Run with --install to add it, or paste the line above into PowerShell.")
        return
    if sys.platform != "win32":
        sys.exit("--install only works on Windows")
    r = subprocess.run(cmd, capture_output=True, text=True)
    print((r.stdout or r.stderr).strip())


def tracking_daily(st: Settings) -> None:
    from .portfolio import tracking
    if tracking.due(st)[0]:
        tracking.run(st)


def desk_daily(st: Settings) -> None:
    from .paper import desk
    if desk._path(st).exists():
        r = desk.update(st)
        for e in r["events"]:
            print(f"paper: {e['text']}")
        if not r["events"]:
            print(f"paper desk: {r['processed']} new session(s), no fills or exits")


def inbox_daily(st: Settings) -> None:
    from .alerts import inbox
    r = inbox.run(st)
    print(f"inbox: {len(r['new'])} new alert(s), {r['unread']} unread" + (f", {r['telegram_sent']} sent to Telegram" if r["telegram_sent"] else ""))
    for i in r["new"][:15]:
        print(f"  {i['title']}")


BACKUP_EVERY_DAYS, BACKUPS_KEPT = 7, 4


def backup_weekly(st: Settings) -> None:
    """A backup when the newest is a week old. Only its own older "weekly" archives are removed."""
    import time
    from .backup import backup
    folder = st.root / "backups"
    newest = max((p.stat().st_mtime for p in folder.glob("tradeos-*.zip")), default=0) if folder.exists() else 0
    if time.time() - newest < BACKUP_EVERY_DAYS * 86400:
        return
    print(f"backup: {backup(st, tag='weekly')}")
    for old in sorted(folder.glob("tradeos-*-weekly*.zip"))[:-BACKUPS_KEPT]:
        old.unlink()


# ---- health, calendar and the nightly schedule --------------------------------------------------

def cmd_health(st: Settings, args) -> None:
    from .health import check
    h = check(st)
    if args.json:
        print(json.dumps(h, indent=1))
    else:
        mark = {"ok": "ok  ", "warn": "WARN", "bad": "BAD ", "unknown": " ?  "}
        for c in h["checks"]:
            print(f"[{mark[c['state']]}] {c['label']}: {c['detail']}" + (f"\n        fix: {c['fix']}" if c["fix"] else ""))
    if h["state"] == "bad":
        sys.exit(1)


def cmd_calendar(st: Settings, args) -> None:
    from .data import sessions
    if args.add:
        day, kind, *name = args.add
        try:
            sessions.add(st, day, kind, " ".join(name))
        except ValueError as e:
            sys.exit(str(e))
        print(f"{day} is now {kind}")
    cal = sessions.load(st)
    now = sessions.now_ist()
    year = args.year or now.year
    print(f"Next session: {cal.next_open(now):%a %d %b %Y}. Last closed session: {cal.last_closed(now):%a %d %b %Y}.")
    if year not in cal.years:
        print(f"{year}: no NSE holiday list, so every weekday counts as open.")
    for d, (kind, name) in sorted(cal.days.items()):
        if d.year == year:
            print(f"  {d:%a %d %b}  {kind:<6}  {name}")
    c = sessions.check(st)
    if c["first"]:
        print(f"Stored prices {c['first']} to {c['last']}: {c['sessions']} sessions, {len(c['missing'])} missing, "
              f"{len(c['partial'])} partial, {len(c['conflicts'])} that disagree with the list.")
        for d in c["missing"][-10:]:
            print(f"  missing {d}")
        for x in c["partial"][-10:]:
            print(f"  partial {x['date']}: {x['stocks']} of about {x['expected']} stocks")
        for x in c["conflicts"][-10:]:
            print(f"  check   {x['date']}: {x['why']}")


def cmd_daily_schedule(st: Settings, args) -> None:
    import subprocess
    from . import jobs
    try:
        script = jobs.schedule_script(st, at=args.at)
    except ValueError as e:
        sys.exit(str(e))
    print("Nightly `tradeos daily` task (this PC's clock, so set it to India time; a run missed while the PC was off starts when it is next on):")
    print("  " + script)
    if not args.install:
        print("Run with --install to add it, or paste the line above into PowerShell.")
        return
    if sys.platform != "win32":
        sys.exit("--install only works on Windows")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True)
    print((r.stdout or r.stderr).strip())
    if r.returncode:
        sys.exit(1)
