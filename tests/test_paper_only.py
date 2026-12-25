"""Trade OS is paper only. This fails if code that could place a real broker order appears."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORDER_CODE = re.compile(r"place_?order|modify_?order|cancel_?real_?order|order/place|/v\d/orders?\b|/super/orders|"
                        r"/forever/orders|/gtt\b|kiteconnect|smartapi|upstox_client", re.IGNORECASE)


def test_no_code_can_place_a_broker_order():
    found = []
    files = [*ROOT.joinpath("src").rglob("*.py"), *ROOT.joinpath("ui", "src").rglob("*.ts*"), ROOT / "pyproject.toml"]
    for path in files:
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if ORDER_CODE.search(line):
                found.append(f"{path.relative_to(ROOT)}:{n}: {line.strip()}")
    assert not found, "order-placing code found:\n" + "\n".join(found)


def test_the_check_would_notice_an_order_call():
    for line in ("kite.place_order(...)", 'post("https://api.dhan.co/v2/orders", ...)', '"/v2/order/place"'):
        assert ORDER_CODE.search(line), line
