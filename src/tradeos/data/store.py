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


    # ---- year-partitioned tables (EOD history from the BRD pipeline) -------------
    def _part_dir(self, name: str) -> Path:
        return self.store / name

    def upsert_partitioned(self, name: str, df: pd.DataFrame, keys: list[str], date_col: str = "date") -> int:
        """Insert or replace rows in `store/<name>/<year>.parquet`. Returns rows written."""
        if df is None or df.empty:
            return 0
        df = df.copy()
        df[date_col] = pd.to_datetime(df[date_col]).dt.normalize()
        d = self._part_dir(name)
        d.mkdir(parents=True, exist_ok=True)
        for year, part in df.groupby(df[date_col].dt.year):
            path = d / f"{year}.parquet"
            if path.exists():
                old = pd.read_parquet(path)
                part = pd.concat([old, part], ignore_index=True)
            part = part.drop_duplicates(keys, keep="last").sort_values(keys).reset_index(drop=True)
            part.to_parquet(path, index=False)
        return len(df)

    def write_partitioned(self, name: str, df: pd.DataFrame, date_col: str = "date") -> None:
        """Replace the whole partitioned table with df."""
        d = self._part_dir(name)
        d.mkdir(parents=True, exist_ok=True)
        for old in d.glob("*.parquet"):
            old.unlink()
        if df is None or df.empty:
            return
        for year, part in df.groupby(pd.to_datetime(df[date_col]).dt.year):
            part.reset_index(drop=True).to_parquet(d / f"{year}.parquet", index=False)

    def read_partitioned(self, name: str, symbols: list[str] | None = None,
                         start=None, end=None, columns: list[str] | None = None) -> pd.DataFrame:
        d = self._part_dir(name)
        files = sorted(d.glob("*.parquet")) if d.exists() else []
        if start is not None:
            files = [f for f in files if int(f.stem) >= pd.Timestamp(start).year]
        if end is not None:
            files = [f for f in files if int(f.stem) <= pd.Timestamp(end).year]
        if not files:
            return pd.DataFrame(columns=columns or [])
        filters = [("symbol", "in", list(symbols))] if symbols is not None else None
        df = pd.concat([pd.read_parquet(f, columns=columns, filters=filters) for f in files], ignore_index=True)
        if "date" in df:
            df["date"] = pd.to_datetime(df["date"])
            if start is not None:
                df = df[df["date"] >= pd.Timestamp(start)]
            if end is not None:
                df = df[df["date"] <= pd.Timestamp(end)]
        return df.reset_index(drop=True)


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
