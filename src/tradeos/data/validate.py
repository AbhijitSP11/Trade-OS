"""Validate NSE end-of-day rows and give each one a quality status.

    VERIFIED    passes the sanity checks AND the secondary source (Yahoo) agrees on the close
    UNVERIFIED  looks sane, but nothing independent confirms it (or something needs a look)
    INVALID     broken: missing or non-positive prices, high below low, open/close outside the range

Rules are deterministic and every non-VERIFIED row carries the reasons. Nothing is fixed
or filled in silently: INVALID rows stay in the store, marked, and are never used.

Prices compared are ACTUAL closes for NSE bhavcopy rows. Upstox rows (source UPSTOX) are already
split/bonus adjusted as of their fetch, so they get no split factor and are compared with Yahoo's
close as served (also split-adjusted as of its fetch). The open, high and low are compared too: a
difference there does not undo VERIFIED (that is about the close), but it is written in the reasons and
in range_ok, because stops and targets are checked against the high and low. Yahoo's Close is already adjusted for splits that
happened before Yahoo served the row, so we undo exactly those splits (ex-date after the
row's date and on or before the day we fetched it).

Adjusted prices are derived here too, from NSE corporate actions (imported CSV) or, when a
split or bonus is missing from that table, from NSE's own adjusted previous close:
    split_factor  divide actual prices by this to get split/bonus-adjusted prices
    adj_close     split and dividend adjusted close (total-return style), for analysis only
The backtester uses split-adjusted prices and credits dividends as cash, so it must not use
adj_close (that would count dividends twice).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

VERIFIED, UNVERIFIED, INVALID = "VERIFIED", "UNVERIFIED", "INVALID"
STATUSES = [VERIFIED, UNVERIFIED, INVALID]

# A previous-close jump this large is a split or bonus, not a dividend.
SPLIT_LIKE_RATIO = 1.25

VALIDATED_COLUMNS = ["date", "symbol", "series", "prev_close", "open", "high", "low", "close", "volume",
                     "deliv_pct", "yahoo_close", "diff_pct", "range_ok", "split_factor", "adj_close", "status", "reasons"]


@dataclass(frozen=True)
class ValidationConfig:
    close_tolerance_pct: float = 0.5
    max_unexplained_move_pct: float = 20.0
    secondary_enabled: bool = True
    range_tolerance_pct: float = 0.5       # high and low
    open_tolerance_pct: float = 1.0

    @classmethod
    def from_settings(cls, cfg: dict, secondary_enabled: bool) -> "ValidationConfig":
        return cls(float(cfg.get("close_tolerance_pct", 0.5)), float(cfg.get("max_unexplained_move_pct", 20.0)),
                   secondary_enabled, float(cfg.get("range_tolerance_pct", 0.5)), float(cfg.get("open_tolerance_pct", 1.0)))


YAHOO_COMPARED = ["date", "symbol", "yahoo_close", "yahoo_close_adj", "yahoo_open_adj", "yahoo_high_adj", "yahoo_low_adj"]


def yahoo_unadjusted_close(yahoo: pd.DataFrame) -> pd.DataFrame:
    """Undo Yahoo's split adjustment. Needs columns date, symbol, close, split, fetched_at."""
    if yahoo is None or yahoo.empty:
        return pd.DataFrame(columns=YAHOO_COMPARED)
    y = yahoo.copy()
    y["date"] = pd.to_datetime(y["date"]).dt.normalize()
    if "fetched_at" not in y:
        y["fetched_at"] = pd.Timestamp("2262-01-01")  # unknown: assume fetched after every split
    y["fetched_at"] = pd.to_datetime(y["fetched_at"]).dt.normalize()
    y = y.sort_values(["symbol", "date", "fetched_at"]).drop_duplicates(["symbol", "date"], keep="last")
    y["yahoo_close"] = y["close"].astype(float)
    y["yahoo_close_adj"] = y["yahoo_close"]   # as Yahoo served it: split-adjusted up to the fetch day
    events = y.loc[y["split"].fillna(0) > 0, ["symbol", "date", "split"]].drop_duplicates(["symbol", "date"])
    for _, e in events.iterrows():
        hit = (y["symbol"] == e["symbol"]) & (y["date"] < e["date"]) & (y["fetched_at"] >= e["date"])
        y.loc[hit, "yahoo_close"] *= float(e["split"])
    for k in ("open", "high", "low"):
        y[f"yahoo_{k}_adj"] = y[k].astype(float) if k in y else np.nan
    return y[YAHOO_COMPARED]


def _split_events(actions: pd.DataFrame | None) -> pd.DataFrame:
    if actions is None or actions.empty:
        return pd.DataFrame(columns=["symbol", "date", "ratio"])
    a = actions[actions["kind"].isin(["split", "bonus"])].copy()
    a["date"] = pd.to_datetime(a["ex_date"]).dt.normalize()
    return a.groupby(["symbol", "date"], as_index=False)["value"].prod().rename(columns={"value": "ratio"})


def _dividends(actions: pd.DataFrame | None) -> pd.DataFrame:
    if actions is None or actions.empty:
        return pd.DataFrame(columns=["symbol", "date", "dividend"])
    a = actions[actions["kind"] == "dividend"].copy()
    a["date"] = pd.to_datetime(a["ex_date"]).dt.normalize()
    return a.groupby(["symbol", "date"], as_index=False)["value"].sum().rename(columns={"value": "dividend"})


def validate(nse: pd.DataFrame, yahoo: pd.DataFrame | None, actions: pd.DataFrame | None,
             cfg: ValidationConfig) -> pd.DataFrame:
    if nse is None or nse.empty:
        return pd.DataFrame(columns=VALIDATED_COLUMNS)
    df = nse.copy()
    df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    df = df.sort_values(["symbol", "date"]).drop_duplicates(["symbol", "date"], keep="last").reset_index(drop=True)
    reasons: list[list[str]] = [[] for _ in range(len(df))]
    invalid = np.zeros(len(df), dtype=bool)
    doubt = np.zeros(len(df), dtype=bool)  # a reason that keeps a row from VERIFIED

    def flag(mask, text, bad=False, blocks=True):
        idx = np.flatnonzero(np.asarray(mask, dtype=bool))
        for i in idx:
            reasons[i].append(text if isinstance(text, str) else text(i))
        if bad:
            invalid[idx] = True
        elif blocks:
            doubt[idx] = True

    o, h, l, c, v = (df[k].astype(float) for k in ("open", "high", "low", "close", "volume"))
    # ---- 1. sanity: INVALID ------------------------------------------------------
    flag(o.isna() | h.isna() | l.isna() | c.isna(), "missing price", bad=True)
    flag((o <= 0) | (h <= 0) | (l <= 0) | (c <= 0), "zero or negative price", bad=True)
    flag(h < l, "high below low", bad=True)
    eps = 1e-6
    flag((o > h * (1 + eps)) | (o < l * (1 - eps)) | (c > h * (1 + eps)) | (c < l * (1 - eps)),
         "open or close outside the day's range", bad=True)
    flag(v.isna() | (v < 0), "missing or negative volume", bad=True)

    # ---- 2. corporate actions: NSE's previous close vs our last stored close --------
    same = df["symbol"].eq(df["symbol"].shift())
    last_close = c.shift().where(same)
    gap_days = (df["date"] - df["date"].shift()).dt.days.where(same)
    nse_prev = df["prev_close"].astype(float) if "prev_close" in df else pd.Series(np.nan, index=df.index)
    implied = (last_close / nse_prev).where(gap_days <= 10)
    splits = _split_events(actions)
    df = df.merge(splits, on=["symbol", "date"], how="left")
    # Upstox rows are already split/bonus adjusted (as of the fetch): no further split factor.
    pre_adjusted = df["source"].eq("UPSTOX") if "source" in df else pd.Series(False, index=df.index)
    df.loc[pre_adjusted, "ratio"] = np.nan
    known = df["ratio"].notna()
    split_like = (implied >= SPLIT_LIKE_RATIO) | (implied <= 1 / SPLIT_LIKE_RATIO)
    inferred = split_like & ~known
    flag(inferred, lambda i: f"NSE adjusted its previous close by {implied.iloc[i]:.2f}x; split or bonus "
                             f"not in the corporate actions table (ratio inferred)")
    df["ratio"] = df["ratio"].where(known, implied.where(inferred))

    # ---- 3. day move without an explanation -----------------------------------------
    base = nse_prev.where(nse_prev > 0, last_close)
    move_pct = (c / base - 1) * 100
    big = (move_pct.abs() > cfg.max_unexplained_move_pct) & ~known & ~inferred
    # Blocks VERIFIED only when Yahoo does not confirm it (decided below).

    # ---- 4. cross-check against Yahoo -------------------------------------------------
    if cfg.secondary_enabled and yahoo is not None and not yahoo.empty:
        df = df.merge(yahoo_unadjusted_close(yahoo), on=["symbol", "date"], how="left")
        # Adjusted rows (Upstox) are compared with Yahoo's adjusted close, actual rows with its actual close.
        undo = (df["yahoo_close"] / df["yahoo_close_adj"]).where(~pre_adjusted, 1.0)
        df["yahoo_close"] = df["yahoo_close_adj"].where(pre_adjusted, df["yahoo_close"])
        for k in ("open", "high", "low"):
            df[f"_{k}_off"] = (df[f"yahoo_{k}_adj"] * undo / df[k].astype(float) - 1) * 100
    else:
        df["yahoo_close"] = np.nan
    df["diff_pct"] = ((df["close"] - df["yahoo_close"]).abs() / df["close"] * 100).round(3)
    has_y = df["yahoo_close"].notna()
    agrees = has_y & (df["diff_pct"] <= cfg.close_tolerance_pct)
    if not cfg.secondary_enabled:
        flag(np.ones(len(df), bool), "secondary source switched off")
    else:
        flag(~has_y, "no Yahoo row for this day")
        flag(has_y & ~agrees, lambda i: f"Yahoo close differs by {df['diff_pct'].iloc[i]:.2f}%")
    flag(big & ~agrees, lambda i: f"moved {move_pct.iloc[i]:+.1f}% with no corporate action")
    flag(big & agrees, lambda i: f"moved {move_pct.iloc[i]:+.1f}%, confirmed by Yahoo", blocks=False)

    df["range_ok"] = np.nan
    if "_low_off" in df:
        limits = {"open": cfg.open_tolerance_pct, "high": cfg.range_tolerance_pct, "low": cfg.range_tolerance_pct}
        compared = df["_low_off"].notna() & df["_high_off"].notna()
        wrong = {k: agrees & (df[f"_{k}_off"].abs() > lim) for k, lim in limits.items()}
        for k, mask in wrong.items():
            flag(mask, lambda i, k=k: f"Yahoo {k} differs by {df[f'_{k}_off'].iloc[i]:+.2f}%", blocks=False)
        df["range_ok"] = (~(wrong["high"] | wrong["low"])).astype(float).where(compared)

    df["status"] = np.where(invalid, INVALID, np.where(doubt, UNVERIFIED, VERIFIED))
    df["reasons"] = ["; ".join(r) for r in reasons]

    # ---- 5. adjusted prices ------------------------------------------------------------
    df["split_factor"] = 1.0
    df["adj_close"] = df["close"].astype(float)
    divs = _dividends(actions)
    for sym, idx in df.groupby("symbol").groups.items():
        part = df.loc[idx]
        r = part["ratio"].fillna(1.0).to_numpy(float)
        # factor for a row = product of ratios on LATER rows
        later = np.concatenate([np.cumprod(r[::-1])[::-1][1:], [1.0]])
        split_factor = later
        div_factor = np.ones(len(part))
        dsym = divs[divs["symbol"] == sym]
        if not dsym.empty:
            dates = part["date"].to_numpy()
            closes = part["close"].to_numpy(float)
            for _, d in dsym.iterrows():
                pos = np.searchsorted(dates, np.datetime64(d["date"]))
                if 0 < pos <= len(part) and closes[pos - 1] > 0:
                    f = 1 - d["dividend"] / closes[pos - 1]
                    if 0 < f < 1:
                        div_factor[:pos] *= f
        df.loc[idx, "split_factor"] = split_factor
        df.loc[idx, "adj_close"] = part["close"].to_numpy(float) / split_factor * div_factor
    for col in VALIDATED_COLUMNS:
        if col not in df:
            df[col] = np.nan
    return df[VALIDATED_COLUMNS]


def usable_ohlcv(validated: pd.DataFrame, statuses: list[str]) -> dict[str, pd.DataFrame]:
    """Split-adjusted OHLCV per symbol for the backtester, from rows with an allowed status only."""
    ok = validated[validated["status"].isin(statuses)].copy()
    out = {}
    for sym, g in ok.groupby("symbol"):
        f = g["split_factor"].astype(float)
        out[sym] = pd.DataFrame({
            "date": g["date"], "open": g["open"] / f, "high": g["high"] / f, "low": g["low"] / f,
            "close": g["close"] / f, "volume": (g["volume"] * f).round().astype("int64"),
        }).reset_index(drop=True)
    return out


def summarize_quality(validated: pd.DataFrame, recent_days: int = 30) -> dict:
    if validated is None or validated.empty:
        return {"rows": 0, "symbols": 0, "counts": {s: 0 for s in STATUSES}, "by_date": [], "top_reasons": [],
                "first_date": None, "last_date": None}
    v = validated
    counts = v["status"].value_counts().reindex(STATUSES, fill_value=0).astype(int).to_dict()
    dates = sorted(v["date"].unique())[-recent_days:]
    recent = v[v["date"].isin(dates)]
    by_date = (recent.pivot_table(index="date", columns="status", values="symbol", aggfunc="count", fill_value=0)
               .reindex(columns=STATUSES, fill_value=0).reset_index())
    by_date["date"] = pd.to_datetime(by_date["date"]).dt.strftime("%Y-%m-%d")
    reasons = (v.loc[v["status"] != VERIFIED, "reasons"].str.split("; ").explode()
               .str.replace(r"[-+]?\d+(\.\d+)?", "N", regex=True).value_counts().head(8))
    return {
        "rows": int(len(v)), "symbols": int(v["symbol"].nunique()), "counts": counts,
        "first_date": str(pd.Timestamp(v["date"].min()).date()), "last_date": str(pd.Timestamp(v["date"].max()).date()),
        "range_disputed": int((v["range_ok"] == 0).sum()) if "range_ok" in v else 0,
        "by_date": by_date.astype({s: int for s in STATUSES}).to_dict(orient="records"),
        "top_reasons": [{"reason": k, "rows": int(n)} for k, n in reasons.items()],
    }
