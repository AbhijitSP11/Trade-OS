"""Build the providers from settings (BRD config keys)."""
from __future__ import annotations

from ...config import Settings
from ..sessions import load as load_sessions
from .base import MarketDataProvider
from .dhan_live import DhanLiveProvider
from .moneycontrol import MoneycontrolProvider
from .nse_bhavcopy import DEFAULT_URL, NSEBhavcopyProvider
from .yahoo import YahooFinanceProvider


def build_providers(st: Settings) -> dict[str, MarketDataProvider]:
    if st.data("PRIMARY_EOD_PROVIDER").upper() not in ("UPSTOX", "NSE"):
        raise ValueError("PRIMARY_EOD_PROVIDER must be UPSTOX (needs UPSTOX_ACCESS_TOKEN) or NSE (bhavcopy).")
    if st.data("DATA_MODE").upper() != "EOD":
        raise ValueError("DATA_MODE must be EOD. Live/intraday needs ENABLE_DHAN and the (unbuilt) live feed.")
    if st.data("REALTIME_DATA_ENABLED") and not st.data("ENABLE_DHAN"):
        raise ValueError("REALTIME_DATA_ENABLED needs ENABLE_DHAN=true (no free live source exists).")
    nse_cfg = st.section("nse")
    raw = st.data_dir / "raw"
    y = st.yahoo()
    dhan_ids = None
    store_ids = st.data_dir / "store" / "dhan_security_ids.parquet"
    if st.data("ENABLE_DHAN") and store_ids.exists():
        import pandas as pd
        t = pd.read_parquet(store_ids)
        dhan_ids = dict(zip(t["symbol"], t["security_id"]))
    from .upstox_candles import UpstoxCandlesProvider
    return {
        "UPSTOX": UpstoxCandlesProvider(st.data("PRIMARY_EOD_PROVIDER").upper() == "UPSTOX"),
        "NSE": NSEBhavcopyProvider(raw, nse_cfg.get("delivery_url_template", DEFAULT_URL),
                                   nse_cfg.get("min_seconds_between_requests", 1.5), calendar=load_sessions(st)),
        "YAHOO": YahooFinanceProvider(raw, enabled=st.data("SECONDARY_EOD_PROVIDER").upper() == "YAHOO",
                                      batch_size=y["batch_size"], seconds_between_batches=y["seconds_between_batches"],
                                      symbol_suffix=y["symbol_suffix"]),
        "DHAN": DhanLiveProvider(st.data("ENABLE_DHAN"), st.dhan_client_id, st.dhan_access_token,
                                 st.section("dhan"), st.data_dir / "cache", dhan_ids),
        "MONEYCONTROL": MoneycontrolProvider(st.data("ENABLE_MONEYCONTROL")),
    }


def provider_status(st: Settings) -> list[dict]:
    from dataclasses import asdict
    return [asdict(p.info()) for p in build_providers(st).values()]
