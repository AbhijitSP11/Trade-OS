"""Technical indicators, computed per symbol from daily bars. Pure functions, no look-ahead:
every value on day T uses data up to T's close only."""
from __future__ import annotations

import numpy as np
import pandas as pd


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    """Wilder's RSI."""
    d = close.diff()
    both = pd.DataFrame({"gain": np.maximum(d, 0.0), "loss": -np.minimum(d, 0.0)}).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    gain, loss = both["gain"].to_numpy(), both["loss"].to_numpy()
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.where(loss != 0, 100 - 100 / (1 + gain / loss), 100.0)
    return pd.Series(np.where(np.isnan(gain), np.nan, out), index=close.index)


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[pd.Series, pd.Series, pd.Series]:
    line = ema(close, fast) - ema(close, slow)
    sig = line.ewm(span=signal, adjust=False, min_periods=signal).mean()
    return line, sig, line - sig


def crossed_above(a: pd.Series, b: pd.Series) -> pd.Series:
    x, y = a.to_numpy(float), b.to_numpy(float)
    out = np.zeros(len(x), dtype=bool)
    out[1:] = (x[1:] > y[1:]) & (x[:-1] <= y[:-1])
    return pd.Series(out, index=a.index)


def days_since(flag: pd.Series) -> float | None:
    """Trading days since the flag was last true (0 = today), or None."""
    idx = np.flatnonzero(flag.fillna(False).to_numpy())
    return None if len(idx) == 0 else float(len(flag) - 1 - idx[-1])
