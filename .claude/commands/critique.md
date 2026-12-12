---
description: Critique a Trade OS backtest or strategy comparison for overfitting and bias
argument-hint: "[report folder name, or blank for the latest]"
---
Review a saved Trade OS report as a sceptical quant reviewer. Report: $ARGUMENTS (blank means the newest
folder in `reports/`).

Read the report folder: summary.json, meta.json, checklist.json, trades.csv (or, for a `-compare` folder,
summary.json and the oos-*.csv files), plus `reports/variants.csv` for how many variants were tried.
Check the engine code only to confirm a point (src/tradeos/backtest/, src/tradeos/research.py).

Work through, and say pass / concern / fail for each, with the number behind it:
- Look-ahead: every trade's entry_date is after its signal_date, fills at the next open.
- Costs: costs on every trade, slippage above zero; how much of the gross return costs took.
- Survivorship: universe "pit" (point-in-time Nifty 500), and how many past members lack data.
- Sample: number of trades; t-stat of daily returns (below 2 is weak); a few trades driving the result.
- Data snooping: variants tried for this strategy; whether the reported setting is the best of many.
- Out of sample: walk-forward Sharpe vs in-sample, the "kept" ratio; held-back period opened or not.
- Risk: worst fall and how long it lasted; Kelly fraction vs the configured position size.
- Benchmark: CAGR vs Nifty 50 TRI over the same dates; exposure (time invested).
- Regime: whether returns cluster in one period (look at the walk-forward windows or the equity curve).

End with the three biggest reasons the live result could be worse than this report, and the one next
test that would best settle it. Do not run the held-back test or change any code or setting; suggest it.
Paper trading only; this is research, not advice.
