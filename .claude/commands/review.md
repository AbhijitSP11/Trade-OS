---
description: Post-mortem on graded signals - what Claude and the rules got right and wrong
argument-hint: "[SYMBOL]  (blank = every hit or miss not yet reviewed)"
---
Review the signals journal. Arguments: $ARGUMENTS

1. Run `tradeos journal` for every signal with its grades and the scorecard per source.
2. Run `tradeos review` for each hit or miss (target reached, stop reached, or a result outside its
   forecast range) with the numbers that changed most between the signal and the event.
3. For each event, write a short note: what the forecast said, what happened, which reasons held,
   which numbers moved before the move (from the changes list), and which rule in the rulebook pointed
   the wrong way, if any. Use `tradeos news <SYMBOL> --days 120` to check whether news explained it.
4. Then a summary: hit rate and calibration (Brier; 0.25 is a coin toss) per source and horizon, and
   whether high rule scores did better than low ones in this sample. Say plainly when the sample is too
   small to conclude anything (under about 30 graded signals per group).

Rules: report what the data shows. Do not edit journal entries, the rulebook or settings here; changes to
the rules go through /patterns as a proposal the user approves, backtested first.
