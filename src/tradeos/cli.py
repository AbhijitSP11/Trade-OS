"""Command line entry point: `tradeos <command>`. Run `tradeos -h` for the list."""
from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from . import runs
from .config import Settings, load_settings
from .data.ratelimit import RateLimiter
from .data.store import Store
from .files import LockTimeout, write_text

log = logging.getLogger("tradeos")

CHANGES_FILE = runs.CHANGES_FILE
CONSTITUENTS_FILE = runs.CONSTITUENTS_FILE


def _d(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


def _store(st: Settings) -> Store:
    return Store(st.data_dir)


def load_universe(store: Store, mode: str = "pit"):
    try:
        return runs.load_universe(store, mode)
    except runs.SetupError as e:
        sys.exit(str(e))


# ---- commands --------------------------------------------------------------------

def cmd_init(st: Settings, args) -> None:
    store = _store(st)
    user_cfg = st.root / "config" / "settings.toml"
    if not user_cfg.exists():
        shutil.copy(st.root / "config" / "settings.example.toml", user_cfg)
        print(f"created {user_cfg}")
    env = st.root / ".env"
    if not env.exists():
        shutil.copy(st.root / ".env.example", env)
        print(f"created {env}: add your Dhan client id and access token")
    rules = st.root / "config" / "rules.toml"
    if not rules.exists():
        shutil.copy(st.root / "config" / "rules.example.toml", rules)
        print(f"created {rules}: your rulebook (default rules until you change them)")
    tmpl = st.root / "config" / "nifty500_changes.template.csv"
    dest = store.manual / CHANGES_FILE
    if not dest.exists():
        shutil.copy(tmpl, dest)
        print(f"created {dest}: fill in index changes from NSE Indices press releases")
    print(f"data folder: {store.data_dir}")


def cmd_import_constituents(st: Settings, args) -> None:
    _take(st, [args.file])


def _take(st: Settings, paths: list[str]) -> None:
    """Check and store downloaded files; exit code 1 when one was refused."""
    from .data import setup
    try:
        files = [(p.name, p.read_bytes()) for p in setup.csv_files(paths)]
    except (setup.SetupFileError, OSError) as e:
        sys.exit(str(e))
    if not files:
        sys.exit("There is no CSV file there")
    done = setup.take_all(st, files)
    for r in done:
        print(f"[{'ok  ' if r['ok'] else 'NOT '}] {r['file']}: {r['label']}. {r['text']}.")
    if not all(r["ok"] for r in done):
        sys.exit(1)


def cmd_data_setup(st: Settings, args) -> None:
    """Import downloaded files, fetch what can be fetched, then list what is here and what is missing."""
    from . import cli_extra, jobs
    from .data import instruments, setup
    failed = 0
    if args.files:
        try:
            _take(st, args.files)
        except SystemExit as e:
            print(e.code if isinstance(e.code, str) else "The files marked NOT were left out; nothing was stored from them.")
            failed = 1
    if args.fetch:
        from .data.pipeline import run_eod
        parts = [("list of shares", lambda: print(f"Upstox list of shares: {instruments.refresh(st)}")),
                 ("prices", lambda: run_eod(st)), ("fundamentals", lambda: cli_extra.upstox_daily(st))]
        for name, fn in parts:
            if err := jobs.run_part(st, name, fn):
                print(f"{name} failed: {err}")
                failed = 1
    word = {"have": "ok     ", "partial": "PARTLY ", "missing": "MISSING"}
    print()
    for i in setup.status(st):
        print(f"[{word[i['state']]}] {i['label']}: {i['detail']}" + (f"\n          Without it: {i['without']}\n          Get it: {i['how']}" if i["how"] else ""))
    if failed:
        sys.exit(1)


def cmd_data_report(st: Settings, args) -> None:
    from .data import report
    r = report.build(st)
    print(json.dumps(r, indent=1) if args.json else "\n".join(report.lines(r)))


def cmd_universe(st: Settings, args) -> None:
    uni = load_universe(_store(st), args.universe)
    m = sorted(uni.members(args.date))
    print(f"{len(m)} members on {args.date}")
    if args.list:
        print("\n".join(m))


def _require_dhan(st: Settings) -> None:
    if not st.data("ENABLE_DHAN"):
        sys.exit("Dhan is off (ENABLE_DHAN=false). It is a paid plan; the free path is `tradeos eod`. "
                 "To use Dhan, set ENABLE_DHAN=true in .env or config/settings.toml.")


def cmd_providers(st: Settings, args) -> None:
    from .data.providers import provider_status
    print("Data settings: " + ", ".join(f"{k}={v}" for k, v in st.data_config().items()))
    print()
    for p in provider_status(st):
        state = "on " if p["enabled"] else "off"
        official = "official" if p["official"] else "unofficial"
        print(f"[{state}] {p['label']:<26} {p['role']:<9} {official:<10} {p['cost']:<20} {p['note']}")


def cmd_eod(st: Settings, args) -> None:
    from .data.pipeline import run_eod
    if args.backfill and args.start:
        sys.exit("Use either --backfill (HISTORICAL_DATA_RANGE) or --start, not both.")
    try:
        run_eod(st, start=_d(args.start) if args.start else None, end=_d(args.to) if args.to else None,
                backfill=args.backfill, symbols=args.symbols, use_yahoo=not args.no_yahoo)
    except ValueError as e:
        sys.exit(str(e))


def cmd_validate(st: Settings, args) -> None:
    from .data.pipeline import run_validate
    run_validate(st, symbols=args.symbols)


def cmd_nse_masters(st: Settings, args) -> None:
    from .data.nse import NseSession
    from .data.nse_masters import (EQUITY_LIST_URL, ETF_LIST_URL, SYMBOL_CHANGE_URL, parse_equity_list,
                                   parse_etf_list, parse_symbol_changes)
    store = _store(st)
    raw = store.raw / "nse" / "masters"
    raw.mkdir(parents=True, exist_ok=True)
    jobs = [("equity_list", EQUITY_LIST_URL, parse_equity_list, args.equity_file),
            ("etf_list", ETF_LIST_URL, parse_etf_list, args.etf_file),
            ("symbol_changes", SYMBOL_CHANGE_URL, parse_symbol_changes, args.changes_file)]
    nse = None
    for name, url, parse, path in jobs:
        if path:
            text = Path(path).read_text(encoding="utf-8", errors="replace")
        else:
            nse = nse or NseSession(st.section("nse").get("min_seconds_between_requests", 1.5))
            try:
                resp = nse.get(url)
                resp.raise_for_status()
                text = resp.text
            except Exception as e:  # noqa: BLE001
                print(f"{name}: download failed ({e}). Save {url} in a browser and pass it with --file.")
                continue
        write_text((raw / f"{name}-{date.today():%Y%m%d}.csv"), text)
        try:
            df = parse(text)
        except Exception as e:  # noqa: BLE001
            print(f"{name}: could not read the file ({e}); kept the raw copy in {raw}")
            continue
        store.write_table(name, df)
        print(f"{name}: {len(df)} rows")


def cmd_portfolio_import(st: Settings, args) -> None:
    from .portfolio.research import save_statement
    from .portfolio.statement import StatementError, parse_statement
    path = Path(args.file)
    data = path.read_bytes()
    try:
        stmt = parse_statement(data, path.name)
    except StatementError as e:
        sys.exit(str(e))
    out = save_statement(st, stmt, data, path.name)
    print(f"{'replaced' if out['replaced'] else 'saved'} statement as on {out['as_of']}: {out['holdings']} holdings")
    for w in out["warnings"]:
        print(f"  note: {w}")
    if out["unmatched"]:
        print(f"  not matched to an NSE symbol: {', '.join(out['unmatched'])}")
        print("  (run tradeos nse-masters, or add isin,symbol rows to data/manual/portfolio_symbols.csv)")


def _print_portfolio(st: Settings, as_of: str | None = None) -> None:
    from .portfolio.research import portfolio_report, write_daily_report
    rep = portfolio_report(st, as_of)
    if rep is None:
        sys.exit("No holdings statement yet. Run: tradeos portfolio-import FILE.xlsx")
    path = write_daily_report(st, rep)
    print(path.read_text())
    print(f"saved: {path} (and .csv)")


def cmd_portfolio(st: Settings, args) -> None:
    _print_portfolio(st, args.as_of)


def cmd_daily(st: Settings, args) -> None:
    """The nightly run: fetch and check prices, then everything that reads them. One failing part does
    not stop the others; what failed is recorded, shown by `tradeos health`, and makes the exit code 1."""
    from . import cli_extra, jobs
    from .data.pipeline import run_eod

    def screener() -> None:
        from .screener.engine import cached_screen
        print(f"screener refreshed: {len(cached_screen(st))} stocks with indicators")

    def radar() -> None:
        from .screener.radar import run_radar, write_report
        res = run_radar(st)
        if res["date"]:
            print(f"setup radar: {len(res['setups'])} setups forming, saved {write_report(st, res)}")

    def portfolio() -> None:
        from .data.store import Store
        from .portfolio.research import snapshots
        if snapshots(Store(st.data_dir)):
            print()
            _print_portfolio(st)
        else:
            print("No holdings statement yet; skipped portfolio research (tradeos portfolio-import FILE).")

    failed = jobs.run_parts(st, [
        ("prices", lambda: run_eod(st, use_yahoo=not args.no_yahoo)),
        ("screener", screener), ("radar", radar),
        ("fundamentals", lambda: cli_extra.upstox_daily(st)),
        ("watchlist", lambda: _update_watchlist(st)),
        ("patterns", lambda: _patterns_daily(st)),
        ("youtube", lambda: _youtube_daily(st)),
        ("journal", lambda: _journal_daily(st)),
        *([] if args.no_news else [("news", lambda: _news_daily(st))]),
        ("tracking", lambda: cli_extra.tracking_daily(st)),
        ("paper desk", lambda: cli_extra.desk_daily(st)),
        ("portfolio", portfolio),
        ("backup", lambda: cli_extra.backup_weekly(st)),
        ("inbox", lambda: cli_extra.inbox_daily(st)),
    ])
    if failed:
        sys.exit(1)


def _patterns_daily(st: Settings) -> None:
    """Refresh pattern track records and sector links; print today's ripple alerts."""
    from .patterns.service import links_overview, patterns_overview
    try:
        o = patterns_overview(st)
        print(f"patterns: {len(o['hits'])} in the last 3 sessions "
              f"({sum(1 for h in o['hits'] if h['holds_up'])} with a track record that holds up)")
        lk = links_overview(st)
    except runs.SetupError as e:
        print(f"patterns and links skipped: {e}")
        return
    today = lk.get("today") or {}
    print(f"sector links: {lk.get('active', 0)} ripple pattern(s) passed the backtest and may alert")
    if today.get("alerts"):
        for a in today["alerts"]:
            stocks = ", ".join(x["symbol"] for x in a["stocks"][:4])
            print(f"ripple: {a['leader']} {a['direction']} {a['excess_pct']:+.2f}% vs market -> {a['follower']} "
                  f"{a['expect']} {a['expected_pct']:+.2f}% over 5 days ({a['hit_pct']:.0f}% of {a['events']} past times)"
                  + (f"; {stocks}" if stocks else ""))
    elif today.get("movers"):
        print(f"ripple alerts: {len(today['movers'])} unusual sector move(s), none with a backtested pattern")
    else:
        print("ripple alerts: no unusual sector move today")


def _youtube_daily(st: Settings) -> None:
    from .youtube import store as yt
    if not yt.settings(st).get("enable", True):
        return
    yk, gk = yt.keys()
    if not (yk or gk):
        print("youtube: skipped (no YOUTUBE_API_KEY / GEMINI_API_KEY in .env)")
        return
    d = yt.discover(st)
    r = yt.process(st)
    print(f"youtube: {d['new']} new videos, {r['processed']} read, {r['logged']} calls logged"
          + (f" ({'; '.join(d['errors'] + r['errors'])})" if d["errors"] or r["errors"] else ""))


def _rulebook(st: Settings):
    from .rules.rulebook import RulebookError, load_rulebook
    try:
        return load_rulebook(st)
    except RulebookError as e:
        sys.exit(f"Rulebook problem: {e}")


def _update_watchlist(st: Settings) -> None:
    from .rules.watchlist import update_watchlist
    rb = _rulebook(st)
    r = update_watchlist(st, rb)
    if r["date"]:
        print(f"watchlist ({rb.label}): {r['active']} active, added {', '.join(r['added']) or 'none'}, "
              f"archived {', '.join(r['archived']) or 'none'}")


def cmd_rules(st: Settings, args) -> None:
    from .rules.fundamentals import DERIVED, FIELDS
    from .rules.rulebook import versions
    rb = _rulebook(st)
    if args.fields:
        from .screener.engine import cached_screen
        scr = cached_screen(st)
        print("Screener fields:", ", ".join(sorted(c for c in scr.columns if c not in ("symbol", "date", "company"))) or "(run tradeos eod first)")
        print("Fundamentals (Upstox via tradeos upstox-fund, and data/manual/fundamentals.csv):")
        for k, v in {**FIELDS, **DERIVED}.items():
            print(f"  {k:<22} {v}")
        return
    v = rb.verdict
    print(f"Rulebook {rb.label} from {rb.source}: {rb.meta.get('name', '')}")
    print(f"Buy candidate at {v['buy_min']}+, Watch at {v['watch_min']}+, missing data: {v['missing_data']}, "
          f"archive after {v['archive_after_failing_days']} failing sessions, at most {v['max_active']} active\n")
    for title, rs in (("Filters", rb.filters), ("Score", rb.scores), ("Disqualifiers", rb.disqualifiers)):
        print(title)
        for r in rs:
            pts = f"{r.points:>4g} pts  " if r.kind == "score" else ""
            print(f"  {pts}{r.label}  [{r.describe()}]")
        print()
    for w in rb.warnings:
        print("warning:", w)
    print("versions:", ", ".join(f"v{x['version']} ({x['created'][:10]})" for x in versions(st)))


def cmd_score(st: Settings, args) -> None:
    from .rules.watchlist import stock_detail
    try:
        d = stock_detail(st, args.symbol)
    except KeyError:
        sys.exit(f"{args.symbol.upper()}: no recent NSE data stored for this symbol")
    print(f"{d['symbol']} {d['company']}  close {d['close']} on {d['date']}  rulebook {d['rulebook']}")
    print(f"Score {d['score']:g} / 100 (if missing data passed: {d['score_if_complete']:g})  ->  {d['verdict']}: {d['reason']}\n")
    b = d["breakdown"]
    mark = {"pass": "ok  ", "fail": "FAIL", "missing": "  ? ", "hit": "HIT ", "clear": "ok  "}
    for title, key in (("Filters", "filters"), ("Score", "scores"), ("Disqualifiers", "disqualifiers")):
        print(title)
        for x in b[key]:
            pts = f"{x['earned']:>4g}/{x['points']:<3g} " if key == "scores" else ""
            print(f"  {mark[x['status']]} {pts}{x['label']}  (value: {x['value']})")
        print()


def cmd_watchlist(st: Settings, args) -> None:
    from .rules.watchlist import watchlist_view
    if args.update:
        _update_watchlist(st)
    v = watchlist_view(st)
    rows = v["archived"] if args.archived else v["active"]
    if not rows:
        sys.exit("Watchlist is empty. Run: tradeos watchlist --update (after tradeos eod)")
    print(f"{'Archived' if args.archived else 'Active'} watchlist, rulebook {v['rulebook']['label']}, close of {v['date']}. "
          f"Change since added is compared with {v['benchmark']}.")
    f = lambda x, s="+.1f": "–" if x is None else format(x, s)
    print(f"{'Stock':<12} {'Verdict':<14} {'Score':>5} {'5d':>6} {'Added':<10} {'Since':>7} {'vs idx':>7}  Reason")
    for r in rows:
        print(f"{r['symbol']:<12} {r['verdict'] or '–':<14} {f(r['score'], '.0f'):>5} {f(r['score_change_5d'], '+.0f'):>6} "
              f"{r['added_date']:<10} {f(r['since_added_pct']):>7} {f(r['vs_bench_pct']):>7}  {r['reason'] or ''}")


def _journal_daily(st: Settings) -> None:
    from .journal.changes import match_patterns
    from .journal.grading import grade_all
    g = grade_all(st)
    if not g.empty:
        due = g[(g["status"] == "graded")]
        print(f"journal: {g['signal_id'].nunique()} signals, {len(due)} horizon grades done")
    m = match_patterns(st)
    for x in m:
        print(f"pattern match: {x['symbol']} shows '{x['name']}' (since {x['since']}){'' if x['proven'] else ', not yet proven'}")


def _news_daily(st: Settings) -> None:
    from .news.store import fetch_news as _fetch
    r = _fetch(st)
    print(f"news: {r['new']} new headlines ({r['fetched']} read, {r['symbols']} tracked stocks)" + (f" ({'; '.join(r['errors'])})" if r["errors"] else ""))


def _read_json_arg(path: str) -> dict:
    import json
    text = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        sys.exit(f"not valid JSON: {e}")


def cmd_signal(st: Settings, args) -> None:
    from .journal.store import SignalError, log_signal
    try:
        e = log_signal(st, _read_json_arg(args.file))
    except SignalError as err:
        sys.exit(f"signal not logged: {err}")
    print(f"logged and locked {e['signal_id']}: {e['call']} {e['symbol']} at {e['price']:.2f} "
          f"(rules said {e['rule_verdict']}, score {e['rule_score']:g}, {e['rulebook']})")


def cmd_journal(st: Settings, args) -> None:
    from .journal.grading import grade_all, scorecard
    from .journal.store import verify
    if args.verify:
        bad = verify(st)
        print("all journal entries intact" if not bad else f"CHANGED since logged: {', '.join(bad)}")
        return
    g = grade_all(st)
    if g.empty:
        sys.exit("The journal is empty. Log a signal with /predict in Claude Code or tradeos signal FILE.json")
    if args.source:
        g = g[g["source"] == args.source]
    f = lambda x, s="+.1f": "–" if x is None or x != x else format(x, s)
    print(f"{'Signal':<36} {'Call':<6} {'Hz':<3} {'Status':<7} {'Return':>7} {'vs idx':>7} {'Range':<6} {'First hit':<9}")
    for r in g.sort_values(["date", "signal_id"]).to_dict(orient="records"):
        rng = "–" if r.get("in_range") is None or r.get("in_range") != r.get("in_range") else ("in" if r["in_range"] else "out")
        print(f"{r['signal_id']:<36} {r['call']:<6} {r['horizon']:<3} {r['status']:<7} {f(r.get('return_pct')):>7} "
              f"{f(r.get('excess_pct')):>7} {rng:<6} {r.get('first_hit') or '–':<9}")
    print()
    for c in scorecard(g, "source"):
        print(f"{c['source']} {c['horizon']}: {c['graded']} graded, calls right {f(c['call_correct_pct'], '.0f')}%, "
              f"inside range {f(c['in_range_pct'], '.0f')}%, avg vs index {f(c['avg_excess_pct'])}%, Brier {f(c['brier'], '.3f')}")


def cmd_review(st: Settings, args) -> None:
    import json
    from .journal.changes import review_events, what_changed
    from .journal.grading import grade_all
    if args.symbol:
        print(json.dumps(what_changed(st, args.symbol.upper(), args.start, args.end), indent=1, default=str))
        return
    grade_all(st)
    ev = review_events(st)
    if not ev:
        print("No hits or misses to review yet (a target or stop reached, or a result outside its range).")
        return
    print(json.dumps(ev, indent=1, default=str))


def cmd_pattern(st: Settings, args) -> None:
    import json
    from .journal.changes import PatternError, add_card, cards, match_patterns
    if args.file:
        try:
            c = add_card(st, _read_json_arg(args.file))
        except PatternError as e:
            sys.exit(f"pattern not saved: {e}")
        print(f"saved pattern card {c['id']}: {c['name']}")
        return
    print(json.dumps({"cards": cards(st), "matches_today": match_patterns(st)}, indent=1))


def cmd_patterns(st: Settings, args) -> None:
    """The quarterly review: scorecards, Claude's calibration, live score bands, Claude vs rules,
    hits and misses, and pattern cards with their proof. --prove ID tests one card on history."""
    import json
    if args.prove:
        from .journal.changes import PatternError
        from .journal.prove import prove
        try:
            r = prove(st, args.prove, start=args.start, end=args.to, demo=args.demo, use_holdout=_confirm_holdout(st, args),
                      step=args.step, progress=lambda m: print(f"  {m}", flush=True))
        except (PatternError, runs.SetupError) as e:
            sys.exit(str(e))
        _print_proof(r)
        return
    from .journal.insights import quarterly_review
    q = quarterly_review(st)
    if args.json:
        print(json.dumps(q, indent=1, default=str))
        return
    f = lambda v, d=1, s=True: "-" if v is None else (f"{v:+.{d}f}" if s else f"{v:.{d}f}")
    print(f"Journal: {q['signals']} signals, {q['graded']} horizon grades done.")
    for c in q["scorecard"]:
        print(f"  {c['source']} {c['horizon']}: {c['graded']} graded, calls right {f(c['call_correct_pct'], 0, False)}%, "
              f"avg vs index {f(c['avg_excess_pct'])}%, Brier {f(c['brier'], 3, False)}")
    cal = q["calibration"]
    print(f"\nIs Claude calibrated? {cal['verdict']}")
    for b in cal["buckets"]:
        print(f"  says {b['bucket']:<8} {b['graded']:>3} graded, right {b['actual_pct']:.0f}%" + ("  (too few)" if b["too_few"] else ""))
    print("\nDid higher rule scores do better? (live journal; run tradeos rulebook-test for years of history)")
    for b in q["score_bands"]["bands"]:
        print(f"  {b['horizon']} score {b['band']:<7} {b['graded']:>3} graded, avg vs index {f(b['avg_excess_pct'])}%, "
              f"beat {f(b['beat_pct'], 0, False)}%" + ("  (too few)" if b["too_few"] else ""))
    print("\nClaude vs your rules")
    for g in q["agreement"]["groups"]:
        print(f"  {g['horizon']} Claude {g['claude']:<5} / rules {g['rules']:<13} {g['graded']:>3} graded, "
              f"avg vs index {f(g['avg_excess_pct'])}%")
    for d in q["agreement"]["disagreements"]:
        print(f"  {d['horizon']} when they disagreed ({d['graded']}): Claude right {f(d['claude_right_pct'], 0, False)}%, "
              f"rules right {f(d['rules_right_pct'], 0, False)}%")
    print(f"\nHits and misses to review: {len(q['events'])} (details: tradeos review)")
    print(f"Pattern cards: {len(q['cards'])}")
    for c in q["cards"]:
        p = c.get("proof") or {}
        print(f"  {c['id']}: {c['name']} - {p.get('verdict', 'not tested')}" + (f" ({p.get('reason')})" if p.get("reason") else ""))
    for m in q["matches_today"]:
        print(f"  match today: {m['symbol']} shows '{m['name']}'{'' if m['proven'] else ' (not proven)'}")
    print(f"\n{q['note']}")


def _print_proof(r: dict) -> None:
    print(f"\nPattern card {r['card']}: {r['verdict'].upper()}")
    print(f"  {r.get('reason', '')}")
    if r.get("matches"):
        print(f"  {r['matches']} matches in {r.get('stocks_matched')} stocks, {r.get('start')} to {r.get('end')}"
              + (f", {r['left_out']} left out (the card came from it)" if r.get("left_out") else ""))
    for h, x in (r.get("horizons") or {}).items():
        fmt = lambda v: "-" if v is None else f"{v:+.1f}"
        print(f"  after {h}: matches {fmt(x['avg_excess'])}% vs index (beat {x['beat_pct'] or 0:.0f}%), "
              f"an average day {fmt(x['base_avg_excess'])}%, t {fmt(x['t_stat'])}")
    for n in r.get("notes", []):
        print(f"  note: {n}")


def cmd_news(st: Settings, args) -> None:
    from .news.store import fetch_news, news_view
    if args.fetch or args.quick:
        r = fetch_news(st, [args.symbol.upper()] if args.symbol else None, mode="quick" if args.quick else "full")
        print(f"read {r['fetched']} headlines, {r['new']} new (matched against {r.get('universe', 0)} stocks)")
        for e in r["errors"]:
            print("  problem:", e)
    v = news_view(st, args.symbol, days=args.days, scope="all" if args.all or args.symbol else "tracked",
                  sector=args.sector, sentiment=args.sentiment)
    if not v["items"]:
        hint = "" if args.all or args.symbol else " for your watchlist and portfolio (try --all)"
        print(f"No stored headlines in this period{hint}.")
        return
    for it in v["items"][: args.top]:
        mark = {"positive": "+", "negative": "-", "neutral": " "}[it["sentiment_label"]]
        thread = f" [{it['thread_size']} in story]" if it["thread_size"] > 1 else ""
        print(f"{mark} {_ist(it['published'])} {it['symbol']:<11} {it['title']}{thread}\n    {it['source']} · {it['url']}")
    if v["total"] > args.top:
        print(f"... {v['total'] - args.top} more (--top N)")
    if v.get("related"):
        print(f"\nSame sector ({v['sector']}):", ", ".join(f"{r['symbol']} ({r['headlines']})" for r in v["related"]))


def _ist(iso: str) -> str:
    try:
        from zoneinfo import ZoneInfo
        return pd.Timestamp(iso).tz_convert(ZoneInfo("Asia/Kolkata")).strftime("%d %b %H:%M")
    except Exception:  # noqa: BLE001
        return iso[:16]


def cmd_news_watch(st: Settings, args) -> None:
    from .news import poll
    if args.once:
        r = poll.poll_once(st, force=True)
        print(f"{r['fetched']} headlines read, {r['new']} new, {r['alerts']} alerts" + (f" (problems: {'; '.join(r['errors'])})" if r["errors"] else ""))
        return
    s = poll.status(st)
    print(f"news-watch: every {s['every_minutes']} min, {s['hours']} on weekdays (Ctrl+C to stop)")
    n = poll.watch(st)
    print(f"news-watch: {n} polls")


def cmd_news_alias(st: Settings, args) -> None:
    from .news.store import add_alias, aliases
    if args.alias and args.symbol:
        add_alias(st, args.alias, args.symbol)
        print(f"headlines saying '{args.alias}' now match {args.symbol.upper()}")
    for k, v in sorted(aliases(st).items()):
        print(f"{k:<30} {v}")


def cmd_predict_context(st: Settings, args) -> None:
    """Everything Claude reads before writing a forecast, as JSON."""
    import json
    from .journal.store import signals
    from .news.store import news_view
    from .rules.watchlist import stock_detail
    sym = args.symbol.upper()
    try:
        d = stock_detail(st, sym)
    except KeyError:
        sys.exit(f"{sym}: no recent NSE data stored for this symbol")
    from .screener.engine import cached_screen
    scr = cached_screen(st)
    tech = scr[scr["symbol"] == sym].iloc[0].to_dict()
    past = [s for s in signals(st) if s["symbol"] == sym]
    print(json.dumps({"symbol": sym, "date": d["date"], "close": d["close"], "company": d["company"], "sector": d["sector"],
                      "rule_score": d["score"], "rule_verdict": d["verdict"], "rule_reason": d["reason"], "rulebook": d["rulebook"],
                      "breakdown": d["breakdown"], "indicators": tech, "news": news_view(st, sym, days=30),
                      "past_signals": past, "deep_research": _deep_brief(st, sym)}, indent=1, default=str))


def _deep_brief(st: Settings, sym: str):
    try:
        from .deep.analyze import brief
        return brief(st, sym)
    except Exception:  # noqa: BLE001 - deep research is optional context
        return None


def cmd_watch_add(st: Settings, args) -> None:
    from .rules.watchlist import add_manual
    try:
        e = add_manual(st, args.symbol, args.note or "")
    except ValueError as err:
        sys.exit(str(err))
    print(f"added {e['symbol']} at {e['added_price']} on {e['added_date']} (manual; never auto-archived)")


def cmd_watch_drop(st: Settings, args) -> None:
    from .rules.watchlist import drop
    print("archived" if drop(st, args.symbol) else f"{args.symbol.upper()} is not on the active watchlist")


def cmd_screen(st: Settings, args) -> None:
    from .screener.custom import FIELDS, all_screens, find
    from .screener.engine import PRESET_BY_ID, apply, cached_screen
    if args.fields:
        for k, (kind, desc) in FIELDS.items():
            print(f"{k:<20} {'yes/no' if kind == 'bool' else 'number':<7} {desc}")
        return
    if args.list:
        for p in all_screens(st):
            print(f"{p.id:<14} {p.label}{'' if p.id in PRESET_BY_ID else ' (yours)'}: {p.description}")
        return
    df = cached_screen(st, force=args.refresh)
    if df.empty:
        sys.exit("No NSE data stored yet. Run: tradeos eod")
    p = find(st, args.preset)
    if p is None:
        sys.exit(f"Unknown preset {args.preset!r}. See: tradeos screen --list")
    if args.universe == "nifty500":
        df = df[df["in_nifty500"]]
    elif args.universe == "portfolio":
        df = df[df["in_portfolio"]]
    hits = apply(df, p.conditions).sort_values(p.sort, ascending=not p.descending, na_position="last")
    print(f"{p.label} on {df['date'].iloc[0]} ({args.universe}): {len(hits)} of {len(df)} stocks. {p.description}")
    print("Screens are a starting point for research, not buy or sell signals.\n")
    cols = ["symbol", "close", "day_pct", "ret_1m", "rsi14", "volume_ratio", "from_52w_high_pct", "trend"]
    print(hits[cols].head(args.top).round(2).to_string(index=False) if len(hits) else "no matches")


def cmd_sectors(st: Settings, args) -> None:
    from .screener.sectors import PERIODS, sector_map
    m = sector_map(st)
    if not m["date"]:
        sys.exit("No NSE data stored yet. Run: tradeos eod")
    if not m["sectors"]:
        sys.exit("No sector labels yet: the sector map needs the Nifty 500 constituents file (see README, Setup).")
    pid = args.period
    b = m["benchmark"]
    print(f"Sectors vs {b['name']} on {m['date']}, ranked by {PERIODS[pid][0]}. {b['source']}.")
    rb = b["returns"].get(pid)
    print(f"Benchmark {PERIODS[pid][0]}: {'n/a' if rb is None else f'{rb:+.2f}%'}\n")
    rows = sorted(m["sectors"], key=lambda r: -(r[f"rel_{pid}"] if r[f"rel_{pid}"] is not None else (r[f"ret_{pid}"] or -1e9)))
    print(f"{'Sector':<40} {'Stocks':>6} {'Median':>8} {'vs Nifty':>9} {'Up %':>6} {'>50d %':>7}")
    for r in rows:
        f = lambda v, s="+.2f": "–" if v is None else format(v, s)
        print(f"{r['sector'][:40]:<40} {r['stocks']:>6} {f(r[f'ret_{pid}']):>8} {f(r[f'rel_{pid}']):>9} "
              f"{f(r[f'up_{pid}'], '.0f'):>6} {f(r['above_sma50_pct'], '.0f'):>7}")


def cmd_radar(st: Settings, args) -> None:
    from .screener.radar import run_radar, summarize_history, write_report
    res = run_radar(st)
    if not res["date"]:
        sys.exit("No NSE data stored yet. Run: tradeos eod")
    print(open(write_report(st, res)).read())
    for s in summarize_history(res["history"]):
        avg = "–" if s["avg_closed_pct"] is None else f"{s['avg_closed_pct']:+.1f}%"
        print(f"earlier {s['label']}: {s['total']} setups, {s['triggered']} triggered, {s['target_hit']} hit target, "
              f"{s['stopped']} stopped, {s['expired']} expired, average closed result {avg}")


def cmd_dhan_master(st: Settings, args) -> None:
    _require_dhan(st)
    from .data.dhan import download_scrip_master, nse_equity_ids
    store = _store(st)
    master = download_scrip_master(st.section("dhan")["scrip_master_url"])
    ids = nse_equity_ids(master)
    store.write_table("dhan_security_ids", ids)
    print(f"saved {len(ids)} NSE equity security ids")


def cmd_dhan_fetch(st: Settings, args) -> None:
    _require_dhan(st)
    from .data.dhan import DhanClient
    store = _store(st)
    ids = store.read_table("dhan_security_ids")
    if ids is None:
        sys.exit("Run `tradeos dhan-master` first.")
    idmap = dict(zip(ids["symbol"], ids["security_id"]))
    if args.symbols:
        symbols = [s.upper() for s in args.symbols]
    else:
        symbols = load_universe(store, "pit").all_symbols_ever()
    cfg = st.section("dhan")
    limiter = RateLimiter(cfg["max_requests_per_second"], cfg["max_requests_per_day"],
                          state_file=store.data_dir / "cache" / "dhan_ratelimit.json")
    client = DhanClient(st.dhan_client_id or "", st.dhan_access_token or "", limiter, cfg["base_url"])
    end = _d(args.to) if args.to else date.today()
    missing = []
    try:
        for i, sym in enumerate(symbols, 1):
            sid = idmap.get(sym)
            if sid is None:
                missing.append(sym)
                continue
            last = store.last_date(sym)
            start = (last.date() + timedelta(days=1)) if (last is not None and not args.full) else _d(args.start)
            if start > end:
                continue
            df = client.daily_candles(sid, start, end)
            if not df.empty:
                store.write_ohlcv(sym, df)
            print(f"[{i}/{len(symbols)}] {sym}: +{len(df)} bars (requests today: {limiter.used_today})")
    finally:
        limiter.flush()
    if missing:
        print(f"\n{len(missing)} symbols have no Dhan security id (likely delisted or renamed). "
              f"They cannot be backtested from Dhan data and are a remaining survivorship gap:")
        print(", ".join(missing))
        store.write_table("missing_dhan_ids", pd.DataFrame({"symbol": missing}))


def cmd_nse_delivery(st: Settings, args) -> None:
    from .data.nse import NseSession, fetch_delivery_range
    store = _store(st)
    cfg = st.section("nse")
    nse = NseSession(cfg["min_seconds_between_requests"])
    df = fetch_delivery_range(nse, _d(args.start), _d(args.to), cfg["delivery_url_template"])
    if df.empty:
        print("no delivery files fetched (holidays, or NSE blocked the request)")
        return
    all_ = store.append_table("delivery", df, ["date", "symbol", "series"])
    print(f"fetched {len(df)} rows; delivery table now {len(all_)} rows")


def cmd_import_corp_actions(st: Settings, args) -> None:
    _take(st, args.files)


def cmd_import_tri(st: Settings, args) -> None:
    _take(st, args.files)


def cmd_check_data(st: Settings, args) -> None:
    from .data.nse import find_unadjusted_splits
    store = _store(st)
    ca = store.read_table("corporate_actions")
    syms = store.ohlcv_symbols()
    print(f"{len(syms)} symbols with prices")
    issues = 0
    for sym in syms:
        df = store.read_ohlcv(sym)
        bad = df[(df["high"] < df["low"]) | (df["close"] <= 0)]
        if len(bad):
            print(f"{sym}: {len(bad)} malformed bars"); issues += 1
        if ca is not None:
            flagged = find_unadjusted_splits(df, ca, sym)
            if flagged:
                print(f"{sym}: price looks NOT split/bonus adjusted on {[str(d.date()) for d in flagged]}"); issues += 1
    print("no issues found" if not issues else f"{issues} issues")


def _print_report(out: Path) -> None:
    print((out / "summary.md").read_text())
    print(f"report: {out}")


def _print_checklist(out: Path) -> None:
    import json
    path = out / "checklist.json"
    if not path.exists():
        return
    marks = {"pass": "ok  ", "warn": "WARN", "fail": "FAIL", "info": "info"}
    print("Backtest checklist:")
    for i in json.loads(path.read_text()):
        print(f"  [{marks.get(i['status'], i['status'])}] {i['label']}: {i['detail']}")


def _confirm_holdout(st: Settings, args) -> bool:
    if not getattr(args, "holdout", False):
        return False
    from .research import holdout_start
    print(f"Opening the held-back period ({holdout_start(st).date()} onward). Each look is logged and makes it "
          "less trustworthy as a final test.")
    return True


def cmd_backtest(st: Settings, args) -> None:
    try:
        out = runs.run_backtest(st, args.start, args.to, args.universe, args.strategy, use_holdout=_confirm_holdout(st, args))
    except (runs.SetupError, ValueError) as e:
        sys.exit(str(e))
    _print_report(out)
    _print_checklist(out)


def cmd_demo(st: Settings, args) -> None:
    try:
        out = runs.run_demo(st, args.start, args.to, args.seed, args.strategy, use_holdout=_confirm_holdout(st, args))
    except (runs.SetupError, ValueError) as e:
        sys.exit(str(e))
    _print_report(out)
    _print_checklist(out)


def cmd_compare(st: Settings, args) -> None:
    """All strategies, every variant, walk-forward; optionally one final held-back test."""
    try:
        out = runs.compare(st, args.start, args.to, args.universe, demo=args.demo, use_holdout=_confirm_holdout(st, args),
                           strategies=args.strategies or None, progress=lambda m: print(f"  running {m}", flush=True))
    except runs.SetupError as e:
        sys.exit(str(e))
    print()
    _print_report(out)


def cmd_rulebook_test(st: Settings, args) -> None:
    """Replay the rulebook at past month-ends: did higher scores do better afterwards?"""
    rules_text = Path(args.rules).read_text() if args.rules else None
    compare_text = Path(args.compare).read_text() if args.compare else None
    try:
        out = runs.rulebook_test(st, args.start, args.to, args.universe, demo=args.demo,
                                 use_holdout=_confirm_holdout(st, args), top_n=args.top,
                                 rules_text=rules_text, compare_text=compare_text,
                                 progress=lambda m: print(f"  {m}", flush=True))
    except runs.SetupError as e:
        sys.exit(str(e))
    _print_rulebook_test(json.loads((out / "summary.json").read_text()))
    print(f"\nSaved to {out}")


def _print_rulebook_test(s: dict) -> None:
    def f(v, d=1):
        return "-" if v is None else f"{v:+.{d}f}"
    print(f"\nRulebook {s.get('rulebook')} replayed at {s.get('month_ends')} month-ends, "
          f"{s.get('start')} to {s.get('end')}, {s.get('stocks')} stocks")
    print("\nScore band   obs    3m excess  6m excess  1y excess  beat Nifty 1y")
    for b in s.get("bands", []):
        print(f"  {b['band']:<9} {b['observations']:>5}  {f(b.get('avg_excess_3m')):>9}  {f(b.get('avg_excess_6m')):>9}  "
              f"{f(b.get('avg_excess_1y')):>9}  {(b.get('beat_pct_1y') or 0):>6.0f}%")
    print("\nVerdict           obs    3m excess  1y excess")
    for b in s.get("verdicts", []):
        print(f"  {b['verdict']:<14} {b['observations']:>5}  {f(b.get('avg_excess_3m')):>9}  {f(b.get('avg_excess_1y')):>9}")
    ic = s.get("ic", {})
    print("\nScore vs later return (rank correlation, mean over month-ends): " +
          ", ".join(f"{h} {f(v.get('mean'), 2)}" for h, v in ic.items() if v))
    p = s.get("portfolio", {})
    if p.get("months"):
        print(f"Top {p['top_n']} each month: CAGR {f(p.get('cagr_pct'))}% vs benchmark {f(p.get('benchmark_cagr_pct'))}%, "
              f"max drawdown {f(p.get('max_drawdown_pct'))}%")
    c = s.get("compare")
    if c:
        cp = c.get("portfolio") or {}
        print(f"Proposed rulebook: top {cp.get('top_n')} CAGR {f(cp.get('cagr_pct'))}%, "
              f"3m rank correlation {f((c.get('ic') or {}).get('3m', {}).get('mean'), 2)}")
    print("\nRules (3-month excess return when the rule passed vs failed):")
    for r in s.get("rules", []):
        print(f"  {r['label'][:52]:<52} {f(r.get('difference')):>7}  t={f(r.get('t_stat'), 1):>5}  "
              f"no data {r.get('missing_pct', 0):.0f}%")
    for n in s.get("notes", []):
        print(f"Note: {n}")


def cmd_candles(st: Settings, args) -> None:
    """Candle and chart patterns on the latest bars, with each pattern's past track record."""
    from .patterns.service import patterns_overview
    try:
        o = patterns_overview(st, demo=args.demo)
    except runs.SetupError as e:
        sys.exit(str(e))
    f = lambda v, d=2: "-" if v is None else f"{v:+.{d}f}"  # noqa: E731
    if args.stats or not o["hits"]:
        print(f"Pattern track records, {o['horizon']} sessions later, {o['stats'][0]['period']['from'] if o['stats'] else ''} "
              f"to {o['cutoff']} ({o['stocks']} stocks)")
        print(f"{'Pattern':<28}{'Dir':<9}{'Events':>8}{'Edge':>8}{'Up %':>7}{'Base up':>8}{'t find':>8}{'Verify':>8}  Holds up")
        for r in o["stats"]:
            print(f"{r['label']:<28}{r['direction']:<9}{r['all_n']:>8}{f(r['all_edge']):>8}{(r['all_up_pct'] or 0):>7.0f}"
                  f"{(r['all_base_up_pct'] or 0):>8.0f}{f(r['find_t'], 1):>8}{f(r['verify_edge']):>8}  "
                  f"{'-' if r['holds_up'] is None else ('yes' if r['holds_up'] else 'no')}")
        print()
    hits = [h for h in o["hits"] if not args.symbol or h["symbol"] == args.symbol.upper()]
    print(f"Patterns in the last 3 sessions up to {o['date']}: {len(hits)}")
    for h in hits[: args.top]:
        print(f"  {h['date']}  {h['symbol']:<12} {h['label']:<28} {h['direction']:<8} past edge {f(h['edge_10'])}%  "
              f"{'holds up' if h['holds_up'] else 'not proven'}")
    for n in o["notes"]:
        print(f"Note: {n}")


def cmd_lookalike(st: Settings, args) -> None:
    """Past charts with the same shape as this one, and what followed them."""
    from .patterns.service import lookalike_candles, lookalike_stock
    try:
        if args.csv:
            r = lookalike_candles(st, Path(args.csv).read_text(), args.bars, demo=args.demo, k=args.top)
        elif args.symbol:
            r = lookalike_stock(st, args.symbol, args.date, args.bars, demo=args.demo, k=args.top)
        else:
            sys.exit("Give a SYMBOL or --csv FILE.")
    except (KeyError, ValueError, runs.SetupError) as e:
        sys.exit(f"Could not search: {e}")
    q = r["query"]
    print(f"Charts that looked like {q['symbol']}'s last {r['bars']} closes"
          f"{' to ' + q['end_date'] if q.get('end_date') else ''} ({r['windows_searched']:,} past windows before {r['cutoff']})")
    print(f"\n{'After':<8}{'Avg':>8}{'Median':>8}{'Up %':>7}{'Any day':>9}{'Any up %':>9}{'Worst 10%':>10}{'Best 10%':>9}")
    for n, s in r["summary"].items():
        f = lambda v: "-" if v is None else f"{v:+.1f}"  # noqa: E731
        print(f"{n + ' days':<8}{f(s['avg']):>8}{f(s['median']):>8}{(s['up_pct'] or 0):>7.0f}{f(s['base_avg']):>9}"
              f"{(s['base_up_pct'] or 0):>9.0f}{f(s['p10']):>10}{f(s['p90']):>9}")
    print("\nClosest matches:")
    for m in r["matches"][:10]:
        print(f"  {m['symbol']:<12} to {m['end_date']}  distance {m['distance']:.2f}  then {m['ret_5']:+.1f}% / "
              f"{m['ret_10']:+.1f}% / {m['ret_20']:+.1f}% (5/10/20 days)")
    for n in r.get("notes", []):
        print(f"Note: {n}")


def cmd_setup(st: Settings, args) -> None:
    """Stocks showing the same changes as a past move (or a saved pattern card), and that setup's track record."""
    from .patterns.setups import SetupError, from_event, scan_card
    try:
        if args.card:
            r = scan_card(st, args.card, demo=args.demo)
        elif args.symbol and args.start and args.end:
            r = from_event(st, args.symbol, args.start, args.end, demo=args.demo)
        else:
            sys.exit("Give SYMBOL START END (the signal day and the day of the move), or --card ID.")
    except KeyError as e:
        sys.exit(f"Nothing found for {e.args[0]}")
    except (SetupError, ValueError, runs.SetupError) as e:
        sys.exit(f"Could not scan: {e}")
    if args.json:
        print(json.dumps(r, indent=1, default=str))
        return
    if r.get("source"):
        src = r["source"]
        print(f"What changed in {src['symbol']}, {src['start']} to {src['end']} ({src['window']} sessions):")
        for c in src["changes"][:8]:
            pc = f" ({c['change_pct']:+.0f}%)" if c.get("change_pct") is not None else ""
            print(f"  {c['field']}: {c['before']} -> {c['after']}{pc}")
    s = r["setup"]
    print(f"\nSetup, within {s['window_sessions']} sessions:")
    for c in s["conditions"]:
        print(f"  {c['field']} {c['change'].replace('_', ' ')}{'' if c['value'] is None else ' ' + str(c['value'])}")
    h = r["history"]
    if h.get("n"):
        f = lambda v: "-" if v is None else f"{v:+.2f}%"  # noqa: E731
        print(f"\nTrack record ({h['from']} to {h['cutoff']}): seen {h['n_10']:,} times; edge {f(h['edge_10'])} over 10 sessions, "
              f"{f(h['edge_20'])} over 20; up {h['up_pct_10']:.0f}% vs {h['base_up_pct_10']:.0f}% any day; "
              f"{'HOLDS UP' if h['holds_up'] else 'not proven'} (checked after {h['split']}: {f(h['verify_edge_10'])})")
    else:
        print("\nNo track record: the setup never showed up before the held-back date.")
    print(f"\nEvery condition holds today ({r['date']}, {r['stocks']} stocks): "
          + (", ".join(m["symbol"] for m in r["matches"]) or "none"))
    if r["closest"]:
        print("Closest to the original move: " + ", ".join(f"{c['symbol']} ({c['distance']:.2f})" for c in r["closest"][:10]))
    for n in r.get("notes", []):
        print(f"Note: {n}")


def cmd_links(st: Settings, args) -> None:
    """Sector lead-lag links (tested on past data), today's ripple alerts, or a stock's closest peers."""
    from .patterns.service import links_overview, peers
    try:
        if args.peers:
            p = peers(st, args.peers, demo=args.demo)
            print(f"Stocks that moved most like {p['symbol']} ({p.get('sector') or 'no sector'}), net of the market, "
                  f"last {p.get('sessions', 0)} sessions:")
            for x in p["peers"]:
                print(f"  {x['symbol']:<12} {x['sector'][:30]:<30} correlation {x['correlation']:.2f}"
                      f"{'  same sector' if x['same_sector'] else ''}")
            return
        o = links_overview(st, demo=args.demo)
    except (KeyError, runs.SetupError) as e:
        sys.exit(f"Could not run: {e}")
    if not o.get("date"):
        sys.exit("; ".join(o.get("notes", [])))
    td = o["today"]
    print(f"Ripple alerts for {td['date']}: {len(td['movers']) or 'no'} sector(s) made an unusual move")
    for m in td["movers"]:
        print(f"  {m['sector']} {m['direction']} {m['excess_pct']:+.2f}% vs market (z {m['z']:+.1f})")
        for a in [x for x in td["alerts"] if x["leader"] == m["sector"]]:
            stocks = ", ".join(f"{x['symbol']} ({x['hit_pct']:.0f}%)" for x in a["stocks"])
            print(f"     ALERT -> {a['follower']}: expect {a['expect']} {a['expected_pct']:+.2f}% vs market over 5 days, "
                  f"played out {a['hit_pct']:.0f}% of {a['events']} past times" + (f"; stocks: {stocks}" if stocks else ""))
        for x in m["not_active"]:
            print(f"     not alerting -> {x['follower']}: {x['why']}")
    pats = o.get("patterns", [])
    print(f"\nRipple patterns backtested: {len(pats)}, active {o.get('active', 0)} "
          f"({o['proven']} of {o['pairs_tested']} sector pairs proven before the backtest rules)")
    for p in pats[:args.limit]:
        live = p.get("live") or {}
        lv = f", live {live['hits']}/{live['graded']}" if live.get("graded") else ""
        print(f"  [{p['status']:<10}] {p['leader']} -> {p['follower']} ({p['kind']}): {p['hit_pct'] or 0:.0f}% of "
              f"{p['events']} events, avg {p['avg_pct'] or 0:+.2f}%{lv}"
              + (f"  -- {p['reasons'][0]}" if p["reasons"] else ""))
    if args.sector:
        from .patterns.service import sector_links
        d = sector_links(st, args.sector, demo=args.demo)
        print(f"\nInside {args.sector} ({len(d['matrix']['stocks'])} most traded stocks), average correlation "
              f"{(d['matrix']['avg_corr'] or 0):.2f} over {d['matrix']['sessions']} sessions:")
        for r in d["first_movers"]:
            if r["role"] != "no clear order":
                print(f"  {r['symbol']:<12} {r['role']} (lead-lag gap {r['find_gap']:+.2f} then {r['verify_gap']:+.2f})")
    for n in o["notes"]:
        print(f"Note: {n}")


def cmd_yt_channel(st: Settings, args) -> None:
    from .youtube import store as yt
    from .youtube.sources import SourceError
    a = args.action
    if a in ("add", "pause", "drop", "resume", "remove") and not args.handle:
        sys.exit(f"give the channel: tradeos yt-channel {a} @handle")
    if a == "add":
        try:
            c = yt.add_channel(st, args.handle)
        except SourceError as e:
            sys.exit(str(e))
        print(f"following {c['title']}" + (" (details are filled in on the first run with YOUTUBE_API_KEY set)"
                                           if c["pending"] else f" ({c['handle']})")
              + ". New uploads are read by tradeos daily or tradeos yt-run.")
    elif a in ("pause", "drop", "resume"):
        ok = yt.set_channel_active(st, args.handle, a == "resume")
        print(("resumed" if a == "resume" else "paused") if ok else f"not following {args.handle}")
    elif a == "remove":
        print("removed (calls already logged stay in the journal)" if yt.remove_channel(st, args.handle)
              else f"not following {args.handle}")
    else:
        o = yt.overview(st)
        if not o["channels"]:
            print("Not following any channel yet: tradeos yt-channel add @handle")
        for c in o["channels"]:
            state = "waiting for key" if c["pending"] else ("active" if c["active"] else "paused")
            print(f"{c['title'][:30]:<30} {str(c['handle'])[:24]:<24} {state:<15} videos {c['videos']:>3}  read {c['read']:>3}  "
                  f"calls {c['calls']:>3}  logged {c['logged']:>3}  unmatched {c['unmatched']:>2}")
        for k, ok in o["keys"].items():
            if not ok:
                print(f"Note: {k.upper()}_API_KEY is not set in .env")


def cmd_yt_add(st: Settings, args) -> None:
    from .youtube import store as yt
    text = " ".join(args.urls)
    if args.file:
        text += " " + Path(args.file).read_text(encoding="utf-8")
    r = yt.add_videos(st, text, args.channel)
    print(f"queued {len(r['added'])} video(s)" + (f", {len(r['already'])} already known" if r["already"] else ""))
    for e in r["errors"]:
        print(f"  {e}")
    if r["added"]:
        print("They are read by tradeos yt-run (or tradeos daily).")


def cmd_yt_video(st: Settings, args) -> None:
    from .youtube import store as yt
    from .youtube.sources import SourceError
    try:
        if args.action == "retry" and args.video == "failed":
            print(f"{yt.retry_failed(st)} failed video(s) back in the queue; run tradeos yt-run")
            return
        ok = yt.remove_video(st, args.video) if args.action == "remove" else yt.retry_video(st, args.video)
    except SourceError as e:
        sys.exit(str(e))
    if args.action == "remove":
        print("removed from the queue" if ok else "not in the queue (a video already read stays: its calls are locked)")
    else:
        print("back in the queue" if ok else "only failed or skipped videos can be retried")


def cmd_yt_run(st: Settings, args) -> None:
    from .youtube import store as yt
    d = yt.discover(st)
    print(f"new videos queued: {d['new']}")
    for e in d["errors"]:
        print(f"  {e}")
    if args.discover_only:
        return
    label = {"waiting": "waiting", "watching": "Gemini watching", "reading": "reading answer", "logging": "logging calls",
             "done": "done", "failed": "FAILED", "skipped": "skipped", "stopped": "stopped",
             "removed": "removed", "requeued": "kept for next run"}
    titles = dict(zip(yt.videos(st)["video_id"], yt.videos(st)["title"].fillna("")))

    shown: set[str] = set()

    def show(vid: str, stage: str, detail: str) -> None:
        if stage == "failed":
            shown.add(titles.get(vid) or vid)
        if stage in ("reading", "logging"):
            return
        print(f"  [{label[stage]:<15}] {(titles.get(vid) or vid)[:60]}{'  ' + detail if detail else ''}", flush=True)

    r = yt.process(st, limit=args.limit, progress=show)
    print(f"videos read: {r['processed']}, calls logged to the journal: {r['logged']}, "
          f"names not matched to a symbol: {r.get('unmatched', 0)}")
    for e in r["errors"]:
        if not any(e.startswith(f"{t}: ") for t in shown):
            print(f"  {e}")
    if r.get("stopped"):
        print(f"  stopped: {r['stopped']}")
    left = int((yt.videos(st)["status"] == "new").sum())
    if left:
        print(f"  {left} video(s) still waiting for the next run")


def cmd_yt_calls(st: Settings, args) -> None:
    from .youtube import store as yt
    c = yt.calls(st)
    if args.channel:
        c = c[c["channel_title"].str.contains(args.channel, case=False, na=False)]
    if c.empty:
        sys.exit("No calls extracted yet: tradeos yt-run")
    for r in c.sort_values("published").tail(args.top).to_dict(orient="records"):
        lv = lambda k: "-" if r.get(k) is None or r.get(k) != r.get(k) else f"{r[k]:g}"  # noqa: E731
        print(f"{str(r['published'])[:10]}  {r['channel_title'][:22]:<22} {r['action']:<6} {(r['symbol'] or r['company'])[:18]:<18} "
              f"entry {lv('entry')} target {lv('target')} stop {lv('stop')}  {r['timeline'][:20]:<20} {r['status']}"
              f"{(' ' + r['signal_id']) if r.get('signal_id') else ''}{(' (' + r['message'] + ')') if r.get('message') else ''}")


def cmd_yt_alias(st: Settings, args) -> None:
    from .youtube import store as yt
    yt.set_alias(st, args.name, args.symbol)
    print(f"'{args.name}' now means {args.symbol.upper()} for future videos.")


def cmd_yt_strategy(st: Settings, args) -> None:
    """List, draft (Gemini), set (from a JSON file) or test the strategies heard in videos."""
    from .youtube import lab
    try:
        if args.action == "list":
            items = lab.overview(st)["items"]
            if not items:
                print("No strategies heard yet: read some videos first (tradeos yt-run).")
            for it in items:
                r, t = it["rules"], it["result"]
                state = "no rules yet" if not r else ("rules checked" if r.get("checked") else "rules NOT checked")
                res = "" if not t else f" | {t['verdict']}{' (old rules)' if it['stale'] else ''}{' SYNTHETIC' if t['synthetic'] else ''}"
                print(f"{it['id']}  {it['name']} ({it['channel_title']})  [{state}{res}]")
            return
        if not args.id:
            sys.exit("give the strategy id (see tradeos yt-strategy list)")
        if args.action == "draft":
            r = lab.draft_rules(st, args.id)
        elif args.action == "set":
            r = lab.save_rules(st, args.id, json.loads(Path(args.file).read_text(encoding="utf-8")))
        else:
            t = lab.run_test(st, args.id, start=args.start, demo=args.demo)
            print(f"{lab.VERDICT_TEXT[t['verdict']]}")
            for w in t["why"]:
                print(f"  {w}")
            print(f"  report: {t['report']}")
            if t["today"]["symbols"]:
                print(f"  picks on {t['today']['date']}: {', '.join(t['today']['symbols'])}")
            return
        print(f"rules for {r['name']} ({'checked' if r.get('checked') else 'not checked yet'}):")
        for line in lab.describe(r):
            print(f"  - {line}")
        print(f"  ranked by {r['sort']} ({'high first' if r['descending'] else 'low first'}); exits: {r['exits'] or 'your standard ones'}")
        for a in r.get("assumptions", []):
            print(f"  assumed: {a}")
        if r.get("cannot_test"):
            print(f"  not testable here: {r['cannot_test']}")
    except lab.LabError as e:
        sys.exit(str(e))


def cmd_chart_pattern(st: Settings, args) -> None:
    """Save, list, delete or search a chart pattern written as numbers (see /chart in Claude Code)."""
    from .patterns import library
    from .patterns.spec import SpecError
    a = args.action
    try:
        if a == "add":
            text = sys.stdin.read() if args.target in ("-", "") else Path(args.target).read_text(encoding="utf-8")
            s = library.save(st, text)
            print(f"saved '{s['name']}' as {s['slug']} ({len(s['candles'])} candles). Search it: tradeos chart-pattern match {s['slug']}")
        elif a == "list":
            specs = library.all_specs(st)
            if not specs:
                print("No saved patterns. In Claude Code, attach a chart screenshot and run /chart.")
            for s in specs:
                print(f"{s['slug']:<36} {s.get('direction', ''):<8} {len(s.get('candles', [])):>2} candles  {s.get('error') or s.get('description', '')[:60]}")
        elif a == "drop":
            print("deleted" if library.delete(st, args.target) else f"no pattern {args.target}")
        else:
            spec = library.load(st, args.target)
            r = library.match(st, spec, demo=args.demo)
            _print_chart_match(r)
    except (SpecError, runs.SetupError) as e:
        sys.exit(str(e))


def _print_chart_match(r: dict) -> None:
    p, s = r["pattern"], r["stats"]
    f = lambda v, d=1: "-" if v is None else f"{v:+.{d}f}"  # noqa: E731
    print(f"'{p['name']}' ({p['direction']}): {r['matches_total']} times in {r['stocks_with_matches']} of "
          f"{r['stocks_searched']} stocks, outcomes before {r['cutoff']}")
    if s:
        print(f"\n{'After':<8}{'Times':>7}{'Avg':>8}{'Edge':>8}{'Up %':>7}{'Any day up %':>14}{'Range 10-90%':>16}")
        for hz in ("5", "10", "20"):
            x = s[hz]
            print(f"{hz + ' days':<8}{x['n']:>7}{f(x['avg']):>8}{f(x['edge']):>8}{(x['up_pct'] or 0):>7.0f}"
                  f"{(x['base_up_pct'] or 0):>14.0f}{f(x['p10']):>8} to {f(x['p90'])}")
        hv = s.get("halves", {})
        if hv.get("find"):
            print(f"\nFound before {hv['split']}: edge {f(hv['find']['edge'], 2)}% (t {f(hv['find']['t'])}, {hv['find']['n']} times); "
                  f"after: edge {f(hv['verify']['edge'], 2)}% ({hv['verify']['n']} times). "
                  f"Track record: {'-' if s.get('holds_up') is None else ('holds up' if s['holds_up'] else 'not proven')}")
    print(f"\nShowing it in the last 5 sessions to {r['latest']}: {len(r['recent'])}")
    for m in r["recent"][:30]:
        print(f"  {m['date']}  {m['symbol']:<14} {m['sector'][:30]}")
    for n in r.get("notes", []):
        print(f"Note: {n}")


def cmd_variants(st: Settings, args) -> None:
    from .research import read_variants
    v = read_variants(st)
    if v.empty:
        print("No backtests logged yet.")
        return
    if args.strategy:
        v = v[v["strategy"] == args.strategy]
    cols = ["created", "kind", "strategy", "params", "start", "end", "synthetic", "cagr_pct", "sharpe", "trades"]
    print(v[cols].tail(args.top).to_string(index=False))
    print(f"\n{len(v)} runs logged in {st.reports_dir / 'variants.csv'}")


def _uvicorn():
    try:
        import uvicorn
    except ImportError:
        sys.exit('The UI needs extra packages: pip install -e ".[ui]"')
    return uvicorn


def _run_api_with_reload(args, log_level: str = "info") -> None:
    """Restart the API whenever Python code or the settings file changes."""
    import os
    uvicorn = _uvicorn()
    if args.config:
        os.environ["TRADEOS_CONFIG"] = str(Path(args.config).resolve())
    from .config import ROOT
    uvicorn.run(
        "tradeos.api:app_factory", factory=True, host=args.host, port=args.port,
        reload=True,
        reload_dirs=[str(ROOT / "src" / "tradeos"), str(ROOT / "config")],
        reload_includes=["*.py", "*.toml"],
        log_level=log_level,
    )


def cmd_serve(st: Settings, args) -> None:
    import os
    os.environ["TRADEOS_HOST"] = args.host   # the API refuses other Host names (see local_only)
    if args.reload:
        print(f"Trade OS dashboard: http://{args.host}:{args.port} (API restarts on code or settings changes)")
        _run_api_with_reload(args, "warning")
        return
    uvicorn = _uvicorn()
    from .api import create_app
    print(f"Trade OS dashboard: http://{args.host}:{args.port}")
    uvicorn.run(create_app(st), host=args.host, port=args.port, log_level="warning")


def ui_install_reason(ui: Path) -> str | None:
    """Why the UI's Node packages need (re)installing, or None if they look complete.

    Checks for Vite itself, not just the node_modules folder: a half-finished or old install
    leaves the folder behind without the `vite` command ("'vite' is not recognized").
    """
    nm = ui / "node_modules"
    if not nm.exists():
        return "first run"
    if not (nm / "vite" / "package.json").exists():
        return "Vite is missing"
    lock, installed = ui / "package-lock.json", nm / ".package-lock.json"
    if lock.exists() and (not installed.exists() or lock.stat().st_mtime > installed.stat().st_mtime):
        return "package list changed"
    return None


def cmd_dev(st: Settings, args) -> None:
    """Development mode: Vite with hot reload for the UI, and an API that restarts on changes."""
    import os
    import subprocess
    from .config import ROOT
    ui = ROOT / "ui"
    npm = shutil.which("npm")
    if npm is None:
        sys.exit("Node.js is needed for UI hot reload (https://nodejs.org, version 20.19 or newer). "
                 "Without it, use: tradeos serve --reload")
    reason = ui_install_reason(ui)
    if reason:
        print(f"Installing UI packages ({reason})...")
        try:
            subprocess.run([npm, "install"], cwd=ui, check=True)
        except subprocess.CalledProcessError:
            sys.exit("npm install failed in the ui folder. Run `cd ui; npm install` to see the error, "
                     "or use `tradeos serve --reload` (no hot reload, needs no Node packages).")
    os.environ["TRADEOS_HOST"] = args.host
    env = {**os.environ, "TRADEOS_API_PORT": str(args.port)}
    vite = subprocess.Popen([npm, "run", "dev", "--", "--port", str(args.ui_port), "--strictPort"], cwd=ui, env=env)
    print(f"\nOpen http://localhost:{args.ui_port}  (UI hot-reloads; API on port {args.port} restarts on changes)")
    print("Press Ctrl+C to stop both.\n")
    try:
        _run_api_with_reload(args)
    finally:
        vite.terminate()
        try:
            vite.wait(timeout=5)
        except subprocess.TimeoutExpired:
            vite.kill()


STRATEGY_IDS = ["breakout", "ts_momentum", "xs_momentum", "low_vol"]


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="tradeos", description="Trade OS Phase 1: data, backtests (paper only).")
    p.add_argument("--config", help="settings TOML (default config/settings.toml or the example)")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="create settings.toml, .env and the index-changes file")
    s = sub.add_parser("data-setup", help="one step: import downloaded CSVs (files or a folder), fetch the rest, list what is missing")
    s.add_argument("files", nargs="*", help="CSV files from niftyindices.com and nseindia.com, or a folder with them")
    s.add_argument("--fetch", action="store_true", help="also fetch the list of shares, prices and company results")
    s = sub.add_parser("data-report", help="how deep, complete and confirmed the stored prices are (counts only, no holdings)")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("import-constituents", help="import the current Nifty 500 CSV from niftyindices.com")
    s.add_argument("file")
    s = sub.add_parser("universe", help="show point-in-time index members on a date")
    s.add_argument("date"); s.add_argument("--list", action="store_true")
    s.add_argument("--universe", choices=["pit", "current"], default="pit")
    sub.add_parser("providers", help="show data providers and the BRD data settings")
    s = sub.add_parser("eod", help="free EOD pipeline: NSE bhavcopy, Yahoo cross-check, validate, store")
    s.add_argument("--start", help="first day (default: day after the last stored day)")
    s.add_argument("--to", help="last day (default: today in IST)")
    s.add_argument("--backfill", action="store_true", help="fetch HISTORICAL_DATA_RANGE back from --to (default 5y)")
    s.add_argument("--symbols", nargs="*", help="limit the Yahoo check and validation to these symbols")
    s.add_argument("--no-yahoo", action="store_true", help="skip the Yahoo download (rows stay UNVERIFIED)")
    s = sub.add_parser("validate", help="re-run validation on stored EOD rows (after importing corporate actions)")
    s.add_argument("--symbols", nargs="*")
    s = sub.add_parser("nse-masters", help="download NSE company names and symbol changes (for stock search)")
    s.add_argument("--equity-file", help="use a saved EQUITY_L.csv instead of downloading")
    s.add_argument("--changes-file", help="use a saved symbolchange.csv instead of downloading")
    s.add_argument("--etf-file", help="use a saved eq_etfseclist.csv instead of downloading")
    s = sub.add_parser("portfolio-import", help="import a holdings statement (.xlsx or .csv, Groww format)")
    s.add_argument("file")
    s = sub.add_parser("portfolio", help="research the latest holdings and save a report")
    s.add_argument("--as-of", help="statement date YYYY-MM-DD (default: latest)")
    s = sub.add_parser("daily", help="daily update: eod, screener, radar, watchlist, journal grades, patterns, news, portfolio")
    s.add_argument("--no-yahoo", action="store_true")
    s.add_argument("--no-news", action="store_true", help="skip the news pull")
    s = sub.add_parser("screen", help="run a stock screen on stored NSE data (tradeos screen --list for presets)")
    s.add_argument("--preset", default="breakout")
    s.add_argument("--universe", choices=["all", "nifty500", "portfolio"], default="all")
    s.add_argument("--top", type=int, default=30)
    s.add_argument("--list", action="store_true", help="list the presets and your saved screens")
    s.add_argument("--fields", action="store_true", help="list the fields a screen can use (for /screen)")
    s.add_argument("--refresh", action="store_true", help="recompute even if the data has not changed")
    s = sub.add_parser("sectors", help="rank Nifty 500 sectors against the Nifty 50 (1 day to 3 months)")
    s.add_argument("--period", choices=["1d", "1w", "1m", "3m"], default="1m")
    sub.add_parser("radar", help="evening setup radar: setups forming, with trigger, stop and target")
    s = sub.add_parser("rules", help="show your rulebook (config/rules.toml), its version and any warnings")
    s.add_argument("--fields", action="store_true", help="list the fields a rule can use")
    s = sub.add_parser("score", help="score one stock against your rulebook, with every point shown")
    s.add_argument("symbol")
    s = sub.add_parser("watchlist", help="show the watchlist: score, verdict, change since added")
    s.add_argument("--update", action="store_true", help="score today and add/archive first (tradeos daily does this)")
    s.add_argument("--archived", action="store_true", help="show archived entries instead")
    s = sub.add_parser("watch-add", help="put a stock on the watchlist by hand")
    s.add_argument("symbol"); s.add_argument("--note")
    s = sub.add_parser("watch-drop", help="take a stock off the active watchlist (kept as archived)")
    s.add_argument("symbol")
    s = sub.add_parser("signal", help="log and lock a signal (JSON file, or - for stdin); used by /predict")
    s.add_argument("file")
    s = sub.add_parser("journal", help="every signal with its grades so far, and the scorecard per source")
    s.add_argument("--source", choices=["claude", "youtube", "pattern", "manual"])
    s.add_argument("--verify", action="store_true", help="check that no entry was changed after it was logged")
    s = sub.add_parser("review", help="hits and misses with what changed before them (or one stock between two dates)")
    s.add_argument("symbol", nargs="?"); s.add_argument("start", nargs="?"); s.add_argument("end", nargs="?")
    s = sub.add_parser("pattern", help="list pattern cards and today's matches, or save a card (--file)")
    s.add_argument("--file")
    s = sub.add_parser("patterns", help="quarterly review: calibration, score bands, Claude vs rules, pattern cards; --prove ID tests a card")
    s.add_argument("--prove", metavar="CARD_ID", help="test one pattern card on past prices and save the result on it")
    s.add_argument("--start", default="2016-01-01"); s.add_argument("--to", default=None)
    s.add_argument("--step", type=int, default=5, help="sessions between sampled days (default 5)")
    s.add_argument("--demo", action="store_true", help="test on synthetic data (not saved)")
    s.add_argument("--holdout", action="store_true", help="include the held-back period (logged)")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("news", help="recent headlines for your watchlist and portfolio (or one stock), with sentiment")
    s.add_argument("symbol", nargs="?")
    s.add_argument("--fetch", action="store_true", help="fetch every source first (RSS, Upstox, GDELT)")
    s.add_argument("--quick", action="store_true", help="fetch only the RSS feeds first (Zerodha Pulse, NSE, Business Standard)")
    s.add_argument("--all", action="store_true", help="every matched stock, not only watchlist and portfolio")
    s.add_argument("--sector"); s.add_argument("--sentiment", choices=["positive", "negative", "neutral"])
    s.add_argument("--days", type=int, default=7); s.add_argument("--top", type=int, default=40)
    s = sub.add_parser("news-watch", help="poll the RSS news feeds every 15 minutes during market hours (09:15-15:30 IST)")
    s.add_argument("--once", action="store_true", help="one poll now, whatever the time")
    s = sub.add_parser("news-alias", help="list your stock name aliases for news matching, or add one: news-alias 'Jio Financial' JIOFIN")
    s.add_argument("alias", nargs="?"); s.add_argument("symbol", nargs="?")
    s = sub.add_parser("predict-context", help="(for /predict) everything known about a stock today, as JSON")
    s.add_argument("symbol")
    sub.add_parser("dhan-master", help="(paid, needs ENABLE_DHAN) download Dhan scrip master and map NSE symbols to security ids")
    s = sub.add_parser("dhan-fetch", help="(paid, needs ENABLE_DHAN) daily OHLCV from Dhan (incremental)")
    s.add_argument("--symbols", nargs="*"); s.add_argument("--start", default="2015-01-01")
    s.add_argument("--to"); s.add_argument("--full", action="store_true", help="refetch from --start")
    s = sub.add_parser("nse-delivery", help="download NSE sec_bhavdata_full delivery files")
    s.add_argument("--start", required=True); s.add_argument("--to", required=True)
    s = sub.add_parser("import-corp-actions", help="import NSE corporate actions CSV(s)")
    s.add_argument("files", nargs="+")
    s = sub.add_parser("import-tri", help="import Nifty 50 TRI CSV(s) from niftyindices.com")
    s.add_argument("files", nargs="+")
    sub.add_parser("check-data", help="sanity-check stored prices (malformed bars, unadjusted splits)")
    s = sub.add_parser("backtest", help="run the swing backtest on stored data")
    s.add_argument("--start", default="2016-01-01"); s.add_argument("--to", default=str(date.today()))
    s.add_argument("--universe", choices=["pit", "current"], default="pit")
    s.add_argument("--strategy", choices=STRATEGY_IDS, default="breakout")
    s.add_argument("--holdout", action="store_true", help="include the held-back period (logged; use sparingly)")
    s = sub.add_parser("demo", help="run the backtest on SYNTHETIC data (no API key needed)")
    s.add_argument("--start", default="2017-01-01"); s.add_argument("--to", default="2026-11-30")
    s.add_argument("--seed", type=int, default=7)
    s.add_argument("--strategy", choices=STRATEGY_IDS, default="breakout")
    s.add_argument("--holdout", action="store_true", help="include the held-back period (logged; use sparingly)")
    s = sub.add_parser("compare", help="compare all strategies: every variant, walk-forward, optional held-back test")
    s.add_argument("--start", default="2016-01-01"); s.add_argument("--to", default=str(date.today()))
    s.add_argument("--universe", choices=["pit", "current"], default="pit")
    s.add_argument("--strategies", nargs="*", choices=STRATEGY_IDS)
    s.add_argument("--demo", action="store_true", help="use SYNTHETIC data")
    s.add_argument("--holdout", action="store_true", help="also run the final test on the held-back period (logged)")
    s = sub.add_parser("rulebook-test", help="replay your rulebook in the past: did higher scores do better?")
    s.add_argument("--start", default="2016-01-01"); s.add_argument("--to", default=str(date.today()))
    s.add_argument("--universe", choices=["pit", "current"], default="pit")
    s.add_argument("--top", type=int, default=5, help="stocks held in the monthly top-scores portfolio")
    s.add_argument("--rules", help="test this rulebook TOML file instead of config/rules.toml")
    s.add_argument("--compare", help="also test this rulebook TOML file side by side (a proposed change)")
    s.add_argument("--demo", action="store_true", help="use SYNTHETIC data")
    s.add_argument("--holdout", action="store_true", help="include the held-back period (logged; use sparingly)")
    s = sub.add_parser("candles", help="candle and chart patterns on the latest bars, with past track records")
    s.add_argument("--symbol"); s.add_argument("--stats", action="store_true", help="show every pattern's track record")
    s.add_argument("--top", type=int, default=40); s.add_argument("--demo", action="store_true", help="use SYNTHETIC data")
    s = sub.add_parser("lookalike", help="past charts shaped like this one, and what followed")
    s.add_argument("symbol", nargs="?"); s.add_argument("--date", help="end the chart on this day (default: latest)")
    s.add_argument("--csv", help="your own chart's candles: CSV with date, open, high, low, close")
    s.add_argument("--bars", type=int, default=20); s.add_argument("--top", type=int, default=30)
    s.add_argument("--demo", action="store_true", help="use SYNTHETIC data")
    s = sub.add_parser("setup", help="stocks showing the same changes as a past move (SYMBOL START END) or a --card, with its track record")
    s.add_argument("symbol", nargs="?"); s.add_argument("start", nargs="?"); s.add_argument("end", nargs="?")
    s.add_argument("--card", help="a saved pattern card id instead"); s.add_argument("--json", action="store_true")
    s.add_argument("--demo", action="store_true", help="use SYNTHETIC data")
    s = sub.add_parser("links", help="sector correlation, lead-lag, backtested ripple alerts, or --peers SYMBOL")
    s.add_argument("--peers", metavar="SYMBOL"); s.add_argument("--demo", action="store_true", help="use SYNTHETIC data")
    s.add_argument("--sector", help="also show stock links inside this sector (who moves first)")
    s.add_argument("--limit", type=int, default=15, help="ripple patterns to list")
    s = sub.add_parser("yt-channel", help="follow YouTube channels whose stock calls are read and graded")
    s.add_argument("action", choices=["add", "pause", "resume", "remove", "list", "drop"])
    s.add_argument("handle", nargs="?", default="")
    s = sub.add_parser("yt-add", help="queue YouTube videos by link (any number, or --file with one per line)")
    s.add_argument("urls", nargs="*"); s.add_argument("--file", help="text file of links")
    s.add_argument("--channel", help="who made the calls, for the channel scorecard")
    s = sub.add_parser("yt-video", help="remove a queued video, or retry a failed or skipped one")
    s.add_argument("action", choices=["remove", "retry"]); s.add_argument("video", help="link or video id, or 'failed' for every failed one")
    s = sub.add_parser("yt-run", help="find new videos and have Gemini read them; calls go to the journal")
    s.add_argument("--limit", type=int); s.add_argument("--discover-only", action="store_true")
    s = sub.add_parser("yt-calls", help="calls extracted from videos and what happened to each")
    s.add_argument("--channel"); s.add_argument("--top", type=int, default=60)
    s = sub.add_parser("yt-alias", help="tell Trade OS which NSE symbol a spoken company name means")
    s.add_argument("name"); s.add_argument("symbol")
    s = sub.add_parser("yt-strategy", help="test strategies heard in videos: list, draft ID, set ID --file F, test ID")
    s.add_argument("action", choices=["list", "draft", "set", "test"]); s.add_argument("id", nargs="?", default="")
    s.add_argument("--file", help="rules JSON for set"); s.add_argument("--demo", action="store_true", help="test on SYNTHETIC data")
    s.add_argument("--start", default="2017-01-01")
    s = sub.add_parser("chart-pattern", help="chart patterns written as numbers: add FILE|-, list, match NAME|FILE, drop NAME")
    s.add_argument("action", choices=["add", "list", "match", "drop"]); s.add_argument("target", nargs="?", default="")
    s.add_argument("--demo", action="store_true", help="search SYNTHETIC data")
    s = sub.add_parser("variants", help="list every backtest variant tried (reports/variants.csv)")
    s.add_argument("--strategy", choices=STRATEGY_IDS); s.add_argument("--top", type=int, default=50)
    s = sub.add_parser("serve", help="start the local dashboard (http://127.0.0.1:8000)")
    s.add_argument("--host", default="127.0.0.1"); s.add_argument("--port", type=int, default=8000)
    s.add_argument("--reload", action="store_true", help="restart the API when code or settings change")
    s = sub.add_parser("dev", help="development mode: UI hot reload (Vite) plus auto-restarting API")
    s.add_argument("--host", default="127.0.0.1"); s.add_argument("--port", type=int, default=8000)
    s.add_argument("--ui-port", type=int, default=5173)

    from .cli_extra import register
    extra = register(sub)

    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(levelname)s %(message)s")
    st = load_settings(args.config)
    run = {
        "init": cmd_init, "import-constituents": cmd_import_constituents, "universe": cmd_universe,
        "providers": cmd_providers, "portfolio-import": cmd_portfolio_import, "portfolio": cmd_portfolio,
        "daily": cmd_daily, "screen": cmd_screen, "sectors": cmd_sectors, "radar": cmd_radar, "rules": cmd_rules, "score": cmd_score, "watchlist": cmd_watchlist,
        "watch-add": cmd_watch_add, "watch-drop": cmd_watch_drop, "signal": cmd_signal, "journal": cmd_journal,
        "review": cmd_review, "pattern": cmd_pattern, "patterns": cmd_patterns, "news": cmd_news, "news-watch": cmd_news_watch, "news-alias": cmd_news_alias, "predict-context": cmd_predict_context, "nse-masters": cmd_nse_masters, "eod": cmd_eod, "validate": cmd_validate,
        "dhan-master": cmd_dhan_master, "dhan-fetch": cmd_dhan_fetch, "nse-delivery": cmd_nse_delivery,
        "import-corp-actions": cmd_import_corp_actions, "import-tri": cmd_import_tri, "data-setup": cmd_data_setup, "data-report": cmd_data_report,
        "check-data": cmd_check_data, "backtest": cmd_backtest, "demo": cmd_demo, "compare": cmd_compare, "rulebook-test": cmd_rulebook_test, "candles": cmd_candles,
        "lookalike": cmd_lookalike, "setup": cmd_setup, "links": cmd_links,
        "yt-channel": cmd_yt_channel, "yt-add": cmd_yt_add, "yt-video": cmd_yt_video, "chart-pattern": cmd_chart_pattern, "yt-run": cmd_yt_run, "yt-calls": cmd_yt_calls,
        "yt-alias": cmd_yt_alias, "yt-strategy": cmd_yt_strategy, "variants": cmd_variants, "serve": cmd_serve, "dev": cmd_dev, **extra,
    }[args.cmd]
    try:
        run(st, args)
    except LockTimeout as e:  # another run is writing, or a restore was cut off
        sys.exit(str(e))


if __name__ == "__main__":
    main()
