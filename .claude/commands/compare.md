---
description: Compare all Trade OS strategies with walk-forward testing
argument-hint: "[start] [end]  e.g. 2018-01-01 2026-11-30"
---
Compare the four entry strategies with this repo's engine. Arguments: $ARGUMENTS

1. Run `tradeos compare --start <start> --to <end>` (defaults 2016-01-01 to today). It runs every setting
   in each strategy's grid on the point-in-time Nifty 500 with the same exits and costs, then walk-forward,
   all before `research.holdout_start`. With no real data, use `--demo` and say the data is synthetic.
2. Do not add `--holdout` unless the user explicitly asked to open the held-back period in this
   conversation; it is meant to be looked at once, at the end.
3. Read the new `reports/*-compare` folder's summary.md and summary.json.
4. Reply with a short table: in-sample CAGR, Sharpe, worst fall, t-stat, trades; walk-forward CAGR,
   Sharpe and the "kept" ratio; held-back result if it was opened. Point out which strategies hold up out
   of sample and which only look good in sample. Then suggest running /critique on the report.

Paper trading only. Do not change strategy code, settings or risk rules to improve a result.
