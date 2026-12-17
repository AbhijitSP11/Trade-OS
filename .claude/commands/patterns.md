---
description: Find patterns behind hits and misses, save pattern cards, and propose rulebook changes
argument-hint: ""
---
Look across all reviewed hits and misses for repeated patterns, and turn them into testable cards.

0. Run `tradeos patterns` first. It shows the scorecards, whether Claude is calibrated (says 80%,
   right how often?), whether higher rule scores really did better in the live journal, and who was
   right when Claude and the rules disagreed. Report those three findings plainly, with the sample
   sizes; under 10 graded forecasts in a group is too few to trust.
1. Run `tradeos review` and `tradeos journal`. Group the events by outcome (target/above range vs
   stop/below range) and look for numbers that changed the same way before several of them
   (for example volume ratio up 50%+, a flip above the 200-day average, RSI moving from under 50 to over 60).
2. For each candidate pattern seen in at least 3 events, show the user the evidence and, if they agree,
   save it as a card: write the JSON below to a file and run `tradeos pattern --file <file>`.
   Allowed changes: rise_pct, fall_pct, rise_by, fall_by, flip_true, flip_false, above, below.
3. Test each new card on past prices: `tradeos patterns --prove <id>`. It replays the card over the
   stored history (leaving out the stock it came from, stopping before the held-back period) and
   compares what followed a match with an average day. Only "proven" cards count; "weak", "unstable",
   "no edge", "too few" and "untestable" (fields with no past values, such as pledge) stay leads.
   Then run `tradeos pattern` to see which watchlist stocks show a card's changes today.
4. If the evidence suggests a rulebook change (a threshold, a weight, a new scoring rule), write it as
   a before/after list of rules for the user. Do not edit config/rules.toml yourself; the user saves it
   (Watchlist tab > Edit rules), which creates a new rulebook version.

```json
{"id": "short-id", "name": "Plain name", "description": "What it looks like and where it came from",
 "window_sessions": 20, "from_signal": "signal id it came from", "from_event": "target_hit",
 "conditions": [{"field": "volume_ratio", "change": "rise_pct", "value": 50},
                {"field": "above_sma200", "change": "flip_true"}]}
```

Rules: patterns found in one or two stocks are anecdotes; say so. Never change the journal or the held-back period.
