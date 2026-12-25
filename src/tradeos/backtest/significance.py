"""How sure a track record is, counted without flattering it.

Stocks move together, so forty stocks that show a pattern on the same day are close to one piece of
evidence, not forty; and results that overlap in time repeat each other. So each calendar month gives
one number: how the matches did, minus how all stocks did that month. The t-stat is taken across months
and shrunk when one result spans several of them.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

SESSIONS_PER_MONTH = 21


def by_month(dates, values) -> pd.Series:
    """The average value in each calendar month."""
    v = pd.Series(np.asarray(values, float), index=pd.DatetimeIndex(dates).to_period("M")).dropna()
    return v.groupby(level=0).mean()


def month_t(matched: pd.Series, others: pd.Series, sessions: int, min_months: int = 3) -> float | None:
    """t-stat of matched minus others; both come from by_month, and each result spans `sessions`."""
    d = (matched - others.reindex(matched.index)).dropna()
    if len(d) < min_months or not d.std(ddof=1) > 0:
        return None
    t = d.mean() / (d.std(ddof=1) / np.sqrt(len(d)))
    return float(t / np.sqrt(max(1.0, sessions / SESSIONS_PER_MONTH)))
