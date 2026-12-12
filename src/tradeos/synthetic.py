"""SYNTHETIC sample data so the backtester can be tried before any API key exists.

Nothing here is real market data. Prices are random walks with a shared market factor,
trending regimes and volume surges. Some symbols leave the index and some stop trading
(to exercise survivorship handling and the data_end exit).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

SECTORS = ["Financial Services", "Information Technology", "Capital Goods", "Healthcare",
           "Fast Moving Consumer Goods", "Automobile and Auto Components", "Chemicals", "Metals & Mining"]


def make_dataset(n_symbols: int = 80, start: str = "2016-01-01", end: str = "2026-11-30", seed: int = 7):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start, end)
    n = len(dates)
    market = rng.normal(0.0004, 0.010, n)
    tri = 10000 * np.exp(np.cumsum(market + 0.00005))
    prices, rows = {}, []
    for i in range(n_symbols):
        sym = f"SYN{i:03d}"
        sector = SECTORS[i % len(SECTORS)]
        beta = rng.uniform(0.6, 1.4)
        drift = np.zeros(n)
        t = 0
        while t < n:  # trending regimes
            length = int(rng.integers(40, 160))
            drift[t:t + length] = rng.choice([-0.0015, 0.0, 0.0025], p=[0.3, 0.4, 0.3])
            t += length
        idio = rng.normal(0, 0.016, n)
        r = beta * market + drift + idio
        close = rng.uniform(150, 2500) * np.exp(np.cumsum(r))
        gap = rng.normal(0, 0.006, n)
        gap[rng.random(n) < 0.004] = rng.normal(-0.08, 0.03)  # occasional gap-downs
        open_ = np.r_[close[0], close[:-1]] * np.exp(gap)
        hi = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.008, n)))
        lo = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.008, n)))
        base_vol = rng.uniform(2e5, 3e6)
        vol = base_vol * np.exp(rng.normal(0, 0.35, n)) * (1 + 3 * np.clip(r, 0, None) / 0.02)
        df = pd.DataFrame({"date": dates, "open": open_, "high": hi, "low": lo, "close": close,
                           "volume": vol.astype("int64")})
        if i >= n_symbols - 6:  # these stop trading (delisting/merger) partway through
            cut = int(rng.integers(n // 3, n - 50))
            df = df.iloc[:cut]
        prices[sym] = df
        rows.append({"symbol": sym, "industry": sector})
    sectors = pd.DataFrame(rows)
    # Membership: last 6 delisted + 6 others were removed; 6 symbols were added recently.
    removed = [f"SYN{i:03d}" for i in range(n_symbols - 12, n_symbols)]
    added = [f"SYN{i:03d}" for i in range(0, 6)]
    current = sectors[~sectors["symbol"].isin(removed)].reset_index(drop=True)
    changes = []
    for k, sym in enumerate(removed):
        last = prices[sym]["date"].iloc[-1] if sym in prices else dates[-1]
        eff = min(last, dates[n // 2 + 40 * k]) if k >= 6 else last
        changes.append({"effective_date": pd.Timestamp(eff).date(), "action": "remove", "symbol": sym,
                        "industry": sectors.set_index("symbol").loc[sym, "industry"], "old_symbol": "",
                        "source": "SYNTHETIC"})
    for k, sym in enumerate(added):
        changes.append({"effective_date": dates[n // 2 + 60 * k].date(), "action": "add", "symbol": sym,
                        "industry": "", "old_symbol": "", "source": "SYNTHETIC"})
    changes = pd.DataFrame(changes)
    divs = []
    for sym in list(prices)[:20]:
        for yr in range(2017, 2027):
            divs.append({"symbol": sym, "ex_date": pd.Timestamp(f"{yr}-07-15") + pd.offsets.BDay(0),
                         "kind": "dividend", "value": round(float(rng.uniform(2, 15)), 2), "purpose": "SYNTHETIC"})
    benchmark = pd.DataFrame({"date": dates, "tri": tri})
    return prices, current, changes, pd.DataFrame(divs), benchmark
