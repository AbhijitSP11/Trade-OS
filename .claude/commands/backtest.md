---
description: Run a Trade OS backtest on stored data and read its checklist
argument-hint: "[strategy] [start] [end]  e.g. breakout 2018-01-01 2025-06-30"
---
Run one backtest with this repo's own engine and report on it. Arguments: $ARGUMENTS
(strategy is one of breakout, ts_momentum, xs_momentum, low_vol; defaults: breakout, 2018-01-01, today).

1. Run `tradeos backtest --strategy <strategy> --start <start> --to <end>` (add `--universe pit`, the default).
   If there is no real price data yet, say so and offer `tradeos demo --strategy <strategy>` instead, clearly
   labelled as synthetic.
2. Never add `--holdout` unless the user asked for the held-back period in this conversation. Runs stop
   the day before `research.holdout_start` on purpose.
3. Read the printed summary and the "Backtest checklist" lines, then the report folder it names
   (summary.json, checklist.json, trades.csv).
4. Reply with: CAGR vs the Nifty 50 TRI, worst fall and its length, Sharpe and t-stat, trades and win rate,
   net vs before-costs return, and every checklist item that is not "ok", in plain words.
5. Say how many variants of this strategy are now logged (`tradeos variants --strategy <strategy>`).

Rules: paper trading only, no orders anywhere. Do not change settings, strategy code or the risk rules
to improve a result; report what the run shows. A backtest is research, not a signal to buy.
