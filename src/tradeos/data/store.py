"""Local Parquet store for prices, delivery, corporate actions, universe and benchmark."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

OHLCV_COLS = ["date", "open", "high", "low", "close", "volume"]


class Store:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.store = self.data_dir / "store"
        self.raw = self.data_dir / "raw"
        self.manual = self.data_dir / "manual"
        for p in (self.store / "ohlcv", self.raw, self.manual):
            p.mkdir(parents=True, exist_ok=True)

    # ---- OHLCV ---------------------------------------------------------
    def ohlcv_path(self, symbol: str) -> Path:
        safe = symbol.replace("/", "_").replace("&", "AND")
        return self.store / "ohlcv" / f"{safe}.parquet"

    def write_ohlcv(self, symbol: str, df: pd.DataFrame, merge: bool = True) -> pd.DataFrame:
        df = normalise_ohlcv(df)
        path = self.ohlcv_path(symbol)
        if merge and path.exists():
            old = pd.read_parquet(path)
            df = pd.concat([old, df]).drop_duplicates("date", keep="last")
        df = df.sort_values("date").reset_index(drop=True)
        df.to_parquet(path, index=False)
        return df

    def read_ohlcv(self, symbol: str) -> pd.DataFrame | None:
        path = self.ohlcv_path(symbol)
        if not path.exists():
            return None
        df = pd.read_parquet(path)
        df["date"] = pd.to_datetime(df["date"])
        return df

    def ohlcv_symbols(self) -> list[str]:
        return sorted(p.stem for p in (self.store / "ohlcv").glob("*.parquet"))

    def last_date(self, symbol: str) -> pd.Timestamp | None:
        df = self.read_ohlcv(symbol)
        return None if df is None or df.empty else df["date"].max()

    # ---- generic tables ---------------------------------------------------
    def write_table(self, name: str, df: pd.DataFrame) -> Path:
        path = self.store / f"{name}.parquet"
        df.to_parquet(path, index=False)
        return path

    def read_table(self, name: str) -> pd.DataFrame | None:
        path = self.store / f"{name}.parquet"
        return pd.read_parquet(path) if path.exists() else None

    def append_table(self, name: str, df: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
        old = self.read_table(name)
        if old is not None:
            df = pd.concat([old, df]).drop_duplicates(keys, keep="last")
        df = df.reset_index(drop=True)
        self.write_table(name, df)
        return df


def normalise_ohlcv(df: pd.DataFrame) -> pd.DataFrame:
    missing = [c for c in OHLCV_COLS if c not in df.columns]
    if missing:
        raise ValueError(f"OHLCV frame missing columns: {missing}")
    out = df[OHLCV_COLS].copy()
    out["date"] = pd.to_datetime(out["date"]).dt.normalize()
    for c in ("open", "high", "low", "close"):
        out[c] = out[c].astype(float)
    out["volume"] = out["volume"].astype("int64")
    return out
