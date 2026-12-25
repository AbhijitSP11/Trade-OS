"""The rulebook must see the company numbers when the screen already carries them."""
import shutil
from pathlib import Path

from test_borrowed import st  # noqa: F401

from tradeos.data.store import Store
from tradeos.rules.rulebook import load_rulebook
from tradeos.rules.scoring import score_all, scoring_frame
from tradeos.screener.engine import cached_screen


def test_the_rulebook_sees_the_company_numbers(st):  # noqa: F811
    (st.root / "config").mkdir()
    shutil.copy(Path(__file__).parents[1] / "config/rules.example.toml", st.root / "config")
    csv = Store(st.data_dir).manual / "fundamentals.csv"
    csv.write_text("symbol,as_of,roe,debt_equity\nBANKA,,18.5,0.4\n")
    screen = cached_screen(st)
    f = scoring_frame(st, screen).set_index("symbol")
    assert f.loc["BANKA", "roe"] == 18.5 and f.loc["BANKA", "debt_equity"] == 0.4 and not [c for c in f if c.endswith(("_x", "_y"))]
    b = score_all(st, load_rulebook(st), screen).set_index("symbol")
    assert '"value": 18.5' in b.loc["BANKA", "breakdown"]
    csv.write_text("symbol,as_of,roe,debt_equity\nBANKA,,9.5,0.4\n")        # typed after the evening's screen was stored
    assert scoring_frame(st, cached_screen(st)).set_index("symbol").loc["BANKA", "roe"] == 9.5
    assert cached_screen(st).set_index("symbol").loc["BANKA", "roe"] == 9.5
