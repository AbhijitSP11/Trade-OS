import pytest

from tradeos.data.ratelimit import DailyLimitReached, RateLimiter


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def test_never_more_than_n_per_second():
    clk = FakeClock()
    rl = RateLimiter(4, None, clock=clk, sleep=clk.sleep)
    stamps = []
    for _ in range(20):
        rl.acquire()
        stamps.append(clk.t)
    for i in range(len(stamps) - 4):
        assert stamps[i + 4] - stamps[i] >= 1.0


def test_daily_budget(tmp_path):
    clk = FakeClock()
    rl = RateLimiter(100, 3, state_file=tmp_path / "s.json", clock=clk, sleep=clk.sleep)
    for _ in range(3):
        rl.acquire()
    with pytest.raises(DailyLimitReached):
        rl.acquire()
