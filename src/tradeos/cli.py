"""Command line entry point: `tradeos <command>`. Run `tradeos -h` for the list."""
from __future__ import annotations

import argparse
import logging
import shutil
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from .backtest.costs import CostModel
from .backtest.engine import Backtester, ExecConfig
from .backtest.metrics import summarize, write_report
from .backtest.strategy import ScreenConfig
from .config import Settings, load_settings
from .data.ratelimit import RateLimiter
from .data.store import Store
from .risk.rules import RiskConfig
from .data.universe import PointInTimeUniverse, StaticUniverse, parse_changes, parse_constituents

log = logging.getLogger("tradeos")

CHANGES_FILE = "nifty500_changes.csv"
CONSTITUENTS_FILE = "ind_nifty500list.csv"


def _d(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


def _store(st: Settings) -> Store:
    return Store(st.data_dir)


# ---- universe ------------------------------------------------------------------

def load_universe(store: Store, mode: str = "pit") -> PointInTimeUniverse:
    cpath = store.manual / CONSTITUENTS_FILE
    if not cpath.exists():
        sys.exit(f"Missing {cpath}. Download the Nifty 500 list from niftyindices.com and run "
                 f"`tradeos import-constituents FILE`.")
    current = parse_constituents(cpath.read_text())
    if mode == "current":
        return StaticUniverse(current)
    chpath = store.manual / CHANGES_FILE
    if not chpath.exists():
        sys.exit(f"Missing {chpath}. Copy config/nifty500_changes.template.csv there and fill it in "
                 f"from NSE Indices press releases, or run with --universe current (biased).")
    return PointInTimeUniverse(current, parse_changes(chpath.read_text()))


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
    tmpl = st.root / "config" / "nifty500_changes.template.csv"
    dest = store.manual / CHANGES_FILE
    if not dest.exists():
        shutil.copy(tmpl, dest)
        print(f"created {dest}: fill in index changes from NSE Indices press releases")
    print(f"data folder: {store.data_dir}")


def cmd_import_constituents(st: Settings, args) -> None:
    store = _store(st)
    text = Path(args.file).read_text()
    df = parse_constituents(text)
    (store.manual / CONSTITUENTS_FILE).write_text(text)
    print(f"imported {len(df)} constituents, {df['industry'].nunique()} industries")


def cmd_universe(st: Settings, args) -> None:
    uni = load_universe(_store(st), args.universe)
    m = sorted(uni.members(args.date))
    print(f"{len(m)} members on {args.date}")
    if args.list:
        print("\n".join(m))


def cmd_dhan_master(st: Settings, args) -> None:
    from .data.dhan import download_scrip_master, nse_equity_ids
    store = _store(st)
    master = download_scrip_master(st.section("dhan")["scrip_master_url"])
    ids = nse_equity_ids(master)
    store.write_table("dhan_security_ids", ids)
    print(f"saved {len(ids)} NSE equity security ids")


def cmd_dhan_fetch(st: Settings, args) -> None:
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
    from .data.nse import parse_corporate_actions
    store = _store(st)
    frames = [parse_corporate_actions(Path(f).read_text()) for f in args.files]
    df = pd.concat(frames, ignore_index=True)
    all_ = store.append_table("corporate_actions", df, ["symbol", "ex_date", "kind", "value"])
    print(f"parsed {len(df)} events ({df['kind'].value_counts().to_dict()}); table now {len(all_)} rows")


def cmd_import_tri(st: Settings, args) -> None:
    from .data.benchmark import parse_tri
    store = _store(st)
    df = pd.concat([parse_tri(Path(f).read_text()) for f in args.files])
    all_ = store.append_table("benchmark_tri", df, ["date"]).sort_values("date")
    store.write_table("benchmark_tri", all_)
    print(f"benchmark has {len(all_)} days, {all_['date'].min().date()} to {all_['date'].max().date()}")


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


def build_backtester(st: Settings, prices, universe, dividends) -> Backtester:
    return Backtester(
        prices=prices,
        universe=universe,
        risk=RiskConfig.from_settings(
            st.section("portfolio"), st.section("exits")),
        screen=ScreenConfig.from_settings(st.section("screen"), st.section("universe")),
        costs=CostModel.from_settings(st.section("costs")),
        execution=ExecConfig.from_settings(st.section("execution")),
        starting_capital=float(st.section("portfolio")["starting_capital"]),
        dividends=dividends,
    )


def _report(st: Settings, result, benchmark, notes, tag: str) -> Path:
    summary = summarize(result.equity, result.trades, benchmark)
    out = st.reports_dir / f"{datetime.now():%Y%m%d-%H%M%S}-{tag}"
    write_report(out, result, summary, notes)
    print((out / "summary.md").read_text())
    print(f"report: {out}")
    return out


def cmd_backtest(st: Settings, args) -> None:
    store = _store(st)
    universe = load_universe(store, args.universe)
    prices = {s: store.read_ohlcv(s) for s in universe.all_symbols_ever()}
    have = {s: p for s, p in prices.items() if p is not None}
    if not have:
        sys.exit("No price data. Run `tradeos dhan-fetch` first, or try `tradeos demo`.")
    notes = [f"Universe mode: {args.universe}"]
    if args.universe == "current":
        notes.append("WARNING: today's index list applied to the past. Results carry survivorship bias.")
    missing = sorted(set(prices) - set(have))
    if missing:
        notes.append(f"{len(missing)} past/present members have no price data; survivorship gap remains for them.")
    bench = store.read_table("benchmark_tri")
    if bench is None:
        notes.append("No Nifty 50 TRI imported; no benchmark comparison.")
    divs = store.read_table("corporate_actions")
    if divs is None:
        notes.append("No corporate actions imported; dividends not credited.")
    bt = build_backtester(st, have, universe, divs)
    result = bt.run(args.start, args.to)
    _report(st, result, bench, notes, args.universe)


def cmd_demo(st: Settings, args) -> None:
    from .synthetic import make_dataset
    prices, current, changes, divs, bench = make_dataset(seed=args.seed)
    ch_text = changes.to_csv(index=False)
    universe = PointInTimeUniverse(current, parse_changes(ch_text))
    bt = build_backtester(st, prices, universe, divs)
    result = bt.run(args.start, args.to)
    notes = ["SYNTHETIC DATA. Random walks, not real stocks. This only shows the engine works."]
    _report(st, result, bench, notes, "demo")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="tradeos", description="Trade OS Phase 1: data, backtests (paper only).")
    p.add_argument("--config", help="settings TOML (default config/settings.toml or the example)")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="create settings.toml, .env and the index-changes file")
    s = sub.add_parser("import-constituents", help="import the current Nifty 500 CSV from niftyindices.com")
    s.add_argument("file")
    s = sub.add_parser("universe", help="show point-in-time index members on a date")
    s.add_argument("date"); s.add_argument("--list", action="store_true")
    s.add_argument("--universe", choices=["pit", "current"], default="pit")
    sub.add_parser("dhan-master", help="download Dhan scrip master and map NSE symbols to security ids")
    s = sub.add_parser("dhan-fetch", help="download/refresh daily OHLCV from Dhan (incremental)")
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
    s = sub.add_parser("demo", help="run the backtest on SYNTHETIC data (no API key needed)")
    s.add_argument("--start", default="2017-01-01"); s.add_argument("--to", default="2026-11-30")
    s.add_argument("--seed", type=int, default=7)

    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(levelname)s %(message)s")
    st = load_settings(args.config)
    {
        "init": cmd_init, "import-constituents": cmd_import_constituents, "universe": cmd_universe,
        "dhan-master": cmd_dhan_master, "dhan-fetch": cmd_dhan_fetch, "nse-delivery": cmd_nse_delivery,
        "import-corp-actions": cmd_import_corp_actions, "import-tri": cmd_import_tri,
        "check-data": cmd_check_data, "backtest": cmd_backtest, "demo": cmd_demo,
    }[args.cmd](st, args)


if __name__ == "__main__":
    main()
