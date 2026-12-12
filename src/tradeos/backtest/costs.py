"""Indian equity delivery transaction costs (Dhan, NSE). Rates live in settings [costs]."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CostModel:
    brokerage_per_order: float = 0.0
    stt_rate: float = 0.001
    exchange_txn_rate: float = 0.000030699
    sebi_rate: float = 0.000001
    ipft_rate: float = 0.000000001
    stamp_duty_buy_rate: float = 0.00015
    gst_rate: float = 0.18
    dp_charge_per_sell: float = 12.50

    @classmethod
    def from_settings(cls, costs: dict) -> "CostModel":
        return cls(**{k: float(v) for k, v in costs.items() if k in cls.__dataclass_fields__})

    def _common(self, turnover: float) -> tuple[float, float]:
        exch = turnover * self.exchange_txn_rate
        sebi = turnover * self.sebi_rate
        ipft = turnover * self.ipft_rate
        gst = (self.brokerage_per_order + exch + sebi + ipft) * self.gst_rate
        return self.brokerage_per_order + exch + sebi + ipft + gst, turnover * self.stt_rate

    def buy(self, turnover: float) -> float:
        base, stt = self._common(turnover)
        return base + stt + turnover * self.stamp_duty_buy_rate

    def sell(self, turnover: float) -> float:
        base, stt = self._common(turnover)
        dp = self.dp_charge_per_sell * (1 + self.gst_rate)
        return base + stt + dp

    def approx_buy_rate(self) -> float:
        return self.buy(1_000_000) / 1_000_000
