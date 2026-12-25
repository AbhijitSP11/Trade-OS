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


# Every place that sends something out, and what it sends. Reading (GET) is not listed.
SENDS = {"src/tradeos/youtube/sources.py",   # Gemini: a prompt about a video or a company's documents
         "src/tradeos/alerts/inbox.py",      # Telegram: an alert to your own chat, off by default
         "src/tradeos/data/dhan.py"}         # Dhan: asks for past candles, off by default
SEND_CODE = re.compile(r"\b(requests|http|session|client|s)\.(post|put|patch|delete)\(|request\([^)]*[\"'](POST|PUT|PATCH|DELETE)"
                       r"|urlopen|http\.client|httpx|aiohttp|websocket")


def test_only_known_code_sends_anything_out():
    found = {str(p.relative_to(ROOT)).replace("\\", "/") for p in ROOT.joinpath("src").rglob("*.py")
             if SEND_CODE.search(p.read_text(encoding="utf-8"))}
    assert found == SENDS
    dhan = ROOT.joinpath("src", "tradeos", "data", "dhan.py").read_text(encoding="utf-8")
    assert re.findall(r"self\._post\((.+?),", dhan) == ['"/charts/historical"']
