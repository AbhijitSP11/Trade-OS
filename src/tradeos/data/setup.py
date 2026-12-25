"""One step to bring in the data Trade OS needs, and a plain list of what is missing.

`take` works out what a downloaded CSV is from its column names, checks it, and stores it. A file that
does not look right changes nothing. `status` says for each kind of data what is here, what does not
work without it, and where to get it. Nothing is guessed: what cannot be known is said to be unknown.
"""
from __future__ import annotations

import io
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from ..config import Settings
from ..files import guarded, write_text
from . import sessions, upstox
from .benchmark import parse_tri
from .nse import parse_corporate_actions
from .nse_masters import parse_equity_list, parse_etf_list, parse_symbol_changes
from .store import Store
from .universe import CHANGE_COLS, PointInTimeUniverse, parse_changes, parse_constituents

HAVE, PARTIAL, MISSING = "have", "partial", "missing"
INDEX_SIZE = (490, 510)         # the Nifty 500 has 500 companies, a few more when one has two kinds of share
MAX_DAY_MOVE = 0.20             # the Nifty 50 never moved this much in a day: two files that do not belong together
LISTS = "nifty500_lists"        # every list you ever import is kept here under its date


class SetupFileError(ValueError):
    """The file is not what is needed; the message says why. Nothing was stored."""


def _text(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def recognise(text: str) -> str | None:
    """What kind of file this is, from its column names. None when it is none of ours."""
    lines = [x for x in text.splitlines() if x.strip() and not x.lstrip().startswith("#")]
    cols = {"".join(ch for ch in c.lower() if ch.isalnum()) for c in lines[0].split(",")} if lines else set()
    if {"effectivedate", "action", "symbol"} <= cols:
        return "changes"
    if {"industry", "symbol", "isincode"} <= cols:
        return "nifty500"
    if {"symbol", "purpose", "exdate"} <= cols:
        return "actions"
    if {"symbol", "isinnumber"} <= cols:
        return "etfs" if "underlying" in cols else "shares"
    if "date" in cols and any("total" in c or c in ("tri", "close", "open") for c in cols):
        return "benchmark"
    if any(c.startswith("smkeysymbol") or c.startswith("smnewsymbol") for c in cols):
        return "renames"
    return None


def _nifty500(st: Settings, text: str) -> str:
    new = parse_constituents(text)
    if not INDEX_SIZE[0] <= len(new) <= INDEX_SIZE[1]:
        raise SetupFileError(f"This list has {len(new)} stocks, so it is not the Nifty 500. The file is called ind_nifty500list.csv")
    if (~new["isin"].str.match(r"^IN[A-Z0-9]{10}$")).any():
        raise SetupFileError("Some rows have no valid ISIN. Download the file again")
    manual = Store(st.data_dir).manual
    path, said = manual / "ind_nifty500list.csv", ""
    if path.exists():
        old = parse_constituents(path.read_text(encoding="utf-8"))
        joined, left = sorted(set(new["symbol"]) - set(old["symbol"])), sorted(set(old["symbol"]) - set(new["symbol"]))
        noted = set()
        if (manual / "nifty500_changes.csv").exists():
            ch = parse_changes((manual / "nifty500_changes.csv").read_text(encoding="utf-8"))
            noted = set(ch["symbol"]) | set(ch["old_symbol"])
        unexplained = [s for s in joined + left if s not in noted]
        if joined or left:
            said = f". Since your last list {len(joined)} joined and {len(left)} left"
        if unexplained:
            said += (f". Not in your index changes yet: {', '.join(unexplained[:10])}{' and more' if len(unexplained) > 10 else ''}. "
                     "Until they are, tests on earlier dates use the wrong members")
    (manual / LISTS).mkdir(parents=True, exist_ok=True)
    write_text(manual / LISTS / f"{sessions.today_ist()}.csv", text, encoding="utf-8")
    write_text(path, text, encoding="utf-8")
    return f"{len(new)} stocks in {new['industry'].nunique()} industries{said}"


def _changes(st: Settings, text: str) -> str:
    new = parse_changes(text)
    if new.empty:
        raise SetupFileError("The file has no rows below its header")
    if new["effective_date"].isna().any() or (new["symbol"] == "").any():
        raise SetupFileError("Every row needs a date and a symbol")
    path = Store(st.data_dir).manual / "nifty500_changes.csv"
    old = parse_changes(path.read_text(encoding="utf-8")) if path.exists() else new.iloc[0:0]
    both = pd.concat([old, new], ignore_index=True).drop_duplicates(["effective_date", "action", "symbol", "old_symbol"], keep="last")
    both = both.sort_values(["effective_date", "action", "symbol"])
    out = both[CHANGE_COLS].assign(effective_date=both["effective_date"].dt.strftime("%Y-%m-%d"))
    write_text(path, out.to_csv(index=False, lineterminator="\n"), encoding="utf-8")
    return f"{len(both) - len(old)} new changes, {len(both)} in all, back to {both['effective_date'].min().date()}"


def _actions(st: Settings, text: str) -> str:
    df = parse_corporate_actions(text)
    if df.empty:
        raise SetupFileError("No dividend, split, bonus or other event could be read from this file")
    all_ = Store(st.data_dir).append_table("corporate_actions", df, ["symbol", "ex_date", "kind", "value"])
    return f"{len(df)} events from {df['ex_date'].min().date()} to {df['ex_date'].max().date()}; {len(all_)} stored in all"


def _benchmark(st: Settings, text: str) -> str:
    raw = pd.read_csv(io.StringIO(text), nrows=5)
    cols = {str(c).strip().lower(): c for c in raw.columns}
    if not any("total" in c or c == "tri" for c in cols):
        raise SetupFileError("This is the price index, which leaves dividends out. Choose Total Returns Index on the same page")
    name = next((c for k, c in cols.items() if "index" in k and "name" in k), None)
    if name is not None and len(raw) and "".join(str(raw[name].iloc[0]).split()).upper() != "NIFTY50":
        raise SetupFileError(f"This is {raw[name].iloc[0]}, not the Nifty 50")
    df = parse_tri(text)
    if df.empty:
        raise SetupFileError("No dates with values could be read")
    store = Store(st.data_dir)
    old = store.read_table("benchmark_tri")
    both = (df if old is None else pd.concat([old, df])).drop_duplicates("date", keep="last").sort_values("date").reset_index(drop=True)
    gap = both["date"].diff().dt.days
    jump = both["tri"].pct_change().abs()[gap <= 7]
    if (jump > MAX_DAY_MOVE).any():
        raise SetupFileError(f"The index would move {jump.max() * 100:.0f}% in a day around {both.loc[jump.idxmax(), 'date'].date()}. Is it another index?")
    store.write_table("benchmark_tri", both)
    return f"{len(df)} days from {df['date'].min().date()} to {df['date'].max().date()}; {len(both)} stored in all"


def _master(table: str, parse, least: int):
    def store_it(st: Settings, text: str) -> str:
        df = parse(text)
        if len(df) < least:
            raise SetupFileError(f"Only {len(df)} rows: the file looks incomplete")
        Store(st.data_dir).write_table(table, df)
        return f"{len(df)} rows"
    return store_it


KINDS = {
    "nifty500": ("Nifty 500 list", _nifty500), "changes": ("Nifty 500 changes", _changes),
    "actions": ("Splits, bonuses and dividends (NSE)", _actions), "benchmark": ("Nifty 50 with dividends", _benchmark),
    "shares": ("NSE list of shares", _master("equity_list", parse_equity_list, 1000)),
    "etfs": ("NSE list of ETFs", _master("etf_list", parse_etf_list, 20)),
    "renames": ("NSE symbol changes", _master("symbol_changes", parse_symbol_changes, 1)),
}


@guarded("market")
def take(st: Settings, name: str, data: bytes) -> dict:
    """Store one downloaded file. Returns what it was and what happened; a refused file changes nothing."""
    text = _text(data)
    kind = recognise(text)
    if kind is None:
        return {"file": name, "kind": None, "label": "Not recognised", "ok": False,
                "text": "None of the files on the list has these columns. A holdings statement goes on the Portfolio page"}
    label, fn = KINDS[kind]
    try:
        return {"file": name, "kind": kind, "label": label, "ok": True, "text": fn(st, text)}
    except (ValueError, KeyError, StopIteration) as e:
        why = str(e) if isinstance(e, SetupFileError) else f"The file could not be read ({type(e).__name__}: {e})"
        return {"file": name, "kind": kind, "label": label, "ok": False, "text": why}


ORDER = ("changes", "nifty500")     # changes first, so that a new list can be checked against them


def take_all(st: Settings, files: list[tuple[str, bytes]]) -> list[dict]:
    rank = {k: i for i, k in enumerate(ORDER)}
    return [take(st, n, d) for n, d in sorted(files, key=lambda f: rank.get(recognise(_text(f[1])) or "", len(ORDER)))]


def csv_files(paths: list[str]) -> list[Path]:
    """The files named, and the CSVs directly inside the folders named."""
    out = []
    for p in map(Path, paths):
        if not p.exists():
            raise SetupFileError(f"{p} does not exist")
        out += sorted(x for x in p.iterdir() if x.suffix.lower() == ".csv") if p.is_dir() else [p]
    return out


# ---- what is here ---------------------------------------------------------------------------------

def members_by_date(st: Settings) -> list[tuple[date, int]]:
    """How many stocks the index had after each recorded change. Far from 500 means changes are missing."""
    manual = Store(st.data_dir).manual
    uni = PointInTimeUniverse(parse_constituents((manual / "ind_nifty500list.csv").read_text(encoding="utf-8")),
                              parse_changes((manual / "nifty500_changes.csv").read_text(encoding="utf-8")))
    return [(d.date(), len(uni.members(d - pd.Timedelta(days=1)))) for d in uni.change_dates()]


def status(st: Settings) -> list[dict]:
    """Everything Trade OS can use, in the order it is worth getting."""
    store, out = Store(st.data_dir), []
    today = pd.Timestamp(sessions.today_ist())

    def item(key: str, label: str, state: str, detail: str, without: str, how: str) -> None:
        out.append({"key": key, "label": label, "state": state, "detail": detail,
                    "without": "" if state == HAVE else without, "how": "" if state == HAVE else how})

    from .pipeline import parse_range
    want = pd.Timestamp(parse_range(st.data("HISTORICAL_DATA_RANGE"), today.date()))
    eod = store.read_partitioned("eod", columns=["date", "symbol", "source"])
    on, tok = st.data("PRIMARY_EOD_PROVIDER").upper() == "UPSTOX", bool(upstox.token())
    item("upstox", "Upstox as the price source", HAVE if on and tok else MISSING,
         "Switched on, with a key." if on and tok else "The key is not set." if on else "Prices come from NSE files.",
         "The paper desk does not trade: NSE does not allow its prices for simulated trading.",
         "Create an Analytics token at account.upstox.com/developer/apps, then put UPSTOX_ACCESS_TOKEN and PRIMARY_EOD_PROVIDER=UPSTOX in .env")
    if eod.empty:
        item("prices", "Daily prices", MISSING, "None stored.", "Nothing works without them.", "tradeos eod --backfill")
    else:
        lo, hi, n = eod["date"].min(), eod["date"].max(), eod["symbol"].nunique()
        share = float((eod["source"] == "UPSTOX").mean())
        enough = lo <= want + timedelta(days=10)
        item("prices", "Daily prices", HAVE if enough and (share == 1 or not on) else PARTIAL,
             f"{n:,} stocks from {lo:%d %b %Y} to {hi:%d %b %Y}, {share * 100:.0f}% from Upstox.",
             f"The settings ask for prices since {want:%b %Y}." if not enough else "Stocks still on NSE prices are not used by the paper desk.",
             "tradeos eod --backfill" if not enough else "tradeos eod (each stock moves over the first time it is fetched)")

    lpath, cpath = store.manual / "ind_nifty500list.csv", store.manual / "nifty500_changes.csv"
    site = "niftyindices.com"
    if lpath.exists():
        k = parse_constituents(lpath.read_text(encoding="utf-8"))
        item("nifty500", "Nifty 500 list", HAVE, f"{len(k)} stocks, {k['industry'].nunique()} industries.", "", "")
    else:
        item("nifty500", "Nifty 500 list", MISSING, "Not here.",
             "Sectors, the sector limit, the cross-check, the watchlist rules and every backtest need it.",
             f"{site} > Indices > Broad Based > Nifty 500 > Index constituents: ind_nifty500list.csv")
    how = f"{site} > press releases of the half-yearly index changes, one row per stock in nifty500_changes.csv"
    ch = parse_changes(cpath.read_text(encoding="utf-8")) if cpath.exists() else None
    if ch is None or ch.empty:
        item("changes", "Nifty 500 changes", MISSING, "None recorded.",
             "Backtests know only today's members, which makes results look better than they were.", how)
    elif not lpath.exists():
        item("changes", "Nifty 500 changes", PARTIAL, f"{len(ch)} changes since {ch['effective_date'].min():%b %Y}.",
             "They cannot be used without the list itself.", how)
    else:
        odd = [(d, n) for d, n in members_by_date(st) if not INDEX_SIZE[0] <= n <= INDEX_SIZE[1]]
        first = ch["effective_date"].min()
        late = not eod.empty and first > eod["date"].min() + timedelta(days=200)   # the index is reviewed every six months
        item("changes", "Nifty 500 changes", PARTIAL if odd or late else HAVE,
             f"{len(ch)} changes since {first:%b %Y}" + (f"; before {odd[-1][0]:%d %b %Y} they add up to {odd[-1][1]} stocks, not 500" if odd else "") + ".",
             "Some past dates use the wrong members.", how)

    b = store.read_table("benchmark_tri")
    if b is None or b.empty:
        item("benchmark", "Nifty 50 with dividends", MISSING, "Not here; the ETF NIFTYBEES stands in where it can.",
             "Results are compared with an ETF, or with nothing.",
             f"{site} > Reports > Historical Data > Total Returns Index > NIFTY 50, one CSV per year")
    else:
        old = (today - b["date"].max()).days
        item("benchmark", "Nifty 50 with dividends", HAVE if old <= 35 else PARTIAL, f"{len(b):,} days from {b['date'].min():%b %Y} to {b['date'].max():%d %b %Y}.",
             "The newest days are compared with an ETF.", f"{site} > Reports > Historical Data > Total Returns Index, from {b['date'].max():%d %b %Y}")

    a, u = store.read_table("corporate_actions"), store.read_table("upstox_corp_actions")
    na, nu = (0 if a is None else len(a)), (0 if u is None else len(u))
    item("actions", "Splits, bonuses and dividends", HAVE if na and nu else PARTIAL if na or nu else MISSING,
         f"{na:,} from NSE, {nu:,} from Upstox.", "Dividends are left out, and a split has to be confirmed by hand." if not (na or nu) else "Only one list, so there is nothing to compare it with.",
         "; ".join(([] if na else ["nseindia.com > Corporate Filings > Corporate Actions, download as CSV"]) + ([] if nu else ["tradeos upstox-fund"])))

    v = store.read_partitioned("eod_validated", columns=["status"])
    ok = float((v["status"] == "VERIFIED").mean()) if len(v) else 0.0
    second = st.data("SECONDARY_EOD_PROVIDER").upper()
    item("second", "A second source for prices", HAVE if ok >= 0.9 else PARTIAL if ok > 0 else MISSING, f"{ok * 100:.0f}% of {len(v):,} prices are confirmed.",
         "Backtests leave out every price that is not confirmed.",
         "Switched off: SECONDARY_EOD_PROVIDER in config/settings.toml" if second != "YAHOO" else "Import the Nifty 500 list first, then tradeos eod" if not lpath.exists() else "tradeos eod")

    f = store.read_table("instruments")
    item("shares", "List of shares and their ISINs", HAVE if f is not None and len(f) or store.read_table("equity_list") is not None else MISSING,
         "None." if f is None and store.read_table("equity_list") is None else "NSE's list of shares." if f is None else f"{f['isin'].nunique():,} shares, seen until {f['last_seen'].max():%d %b %Y}.", "Stocks cannot be matched to Upstox.", "tradeos data-setup --fetch")
    from ..rules.upstox_fundamentals import LOG
    g = store.read_table(LOG)
    item("fundamentals", "Company results", HAVE if g is not None and len(g) else MISSING, "None." if g is None or g.empty else f"{g['symbol'].nunique()} stocks.",
         "The rulebook cannot give full marks to any stock.", "tradeos upstox-fund, or data/manual/fundamentals.csv")
    return out
