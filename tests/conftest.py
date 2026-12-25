"""The paper desk asks what time it is in India. Tests with made-up prices live on the evening of their newest day."""
from datetime import datetime, time

import pandas as pd
import pytest

from tradeos.data import sessions
from tradeos.data.store import Store
from tradeos.paper import desk


def evening_of_newest_day(st):
    d = Store(st.data_dir).read_partitioned("eod", columns=["date"])
    return sessions.now_ist() if d.empty else datetime.combine(d["date"].max().date(), time(20, 0), sessions.IST)


@pytest.fixture(autouse=True)
def desk_clock(monkeypatch):
    monkeypatch.setattr(desk, "_now", evening_of_newest_day, raising=False)

    def at(text: str):
        when = pd.Timestamp(text, tz=sessions.IST).to_pydatetime()
        monkeypatch.setattr(desk, "_now", lambda st: when)
    return at


@pytest.fixture(autouse=True)
def no_instrument_download(monkeypatch):
    """Upstox's daily list of shares is never fetched from the internet in tests."""
    from tradeos.data import instruments

    def offline():
        raise OSError("no network in tests")
    monkeypatch.setattr(instruments, "download", offline)
