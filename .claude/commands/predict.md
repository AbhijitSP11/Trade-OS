---
description: Write and lock Claude's forecast and Buy/Hold/Avoid signal for one stock
argument-hint: "SYMBOL  e.g. TITAN"
---
Write one forecast for $ARGUMENTS and log it in the Trade OS signals journal.

1. Run `tradeos predict-context <SYMBOL>` and read all of it: the rule score and breakdown, the
   indicators, the last 30 days of headlines (with sentiment and same-sector news), and any earlier
   signals on this stock with how they turned out (`tradeos journal` shows grades).
2. If the latest close is not today's or yesterday's trading day, say so and stop: run `tradeos daily` first.
3. Decide, in your own judgement, with the evidence in front of you:
   - call: Buy, Hold or Avoid
   - entry, stop and target prices (for Buy: stop below entry, target above)
   - for 3m, 6m and 1y: the stock's expected return range in % ([low, high]), the Nifty 50's range,
     whether the stock beats the Nifty 50 (true/false) and your confidence in that, 0.5 to 0.9
   - exactly three reasons, and what would prove the forecast wrong
   Be calibrated: a 0.8 confidence should be right about 8 times in 10. Wide ranges are fine when unsure.
4. Write the JSON below to a temporary file and run `tradeos signal <file>`. Show the user the call,
   the levels and the reasons, plus the rule verdict that `tradeos signal` printed, side by side.

```json
{"source": "claude", "author": "claude", "symbol": "SYMBOL", "call": "Buy", "entry": 0, "stop": 0, "target": 0,
 "forecasts": {"3m": {"return_range": [0, 0], "benchmark_range": [0, 0], "beat_benchmark": true, "confidence": 0.6},
               "6m": {"return_range": [0, 0], "benchmark_range": [0, 0], "beat_benchmark": true, "confidence": 0.6},
               "1y": {"return_range": [0, 0], "benchmark_range": [0, 0], "beat_benchmark": true, "confidence": 0.6}},
 "reasons": ["...", "...", "..."], "invalidation": "...", "news": ["headline links you relied on"]}
```

Rules: a logged signal is locked and is never edited or re-logged; one Claude signal per stock per day.
Signals never change the rule score, the rulebook or the risk rules, and nothing is bought: paper only.
