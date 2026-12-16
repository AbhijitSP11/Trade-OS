---
description: Turn a chart screenshot into a pattern written as numbers, then find it in stored candles
argument-hint: "attach the screenshot; optionally say which candles are the pattern"
---
The user has attached a chart screenshot (candles). Turn the pattern in it into a Trade OS pattern and
search for it. $ARGUMENTS

1. Look at the image. Say what you see in two or three sentences: the stock and timeframe if visible,
   the trend before, and which candles form the pattern (usually the last 1 to 5; ask if unclear).
   Daily candles only: if the chart is intraday, say the search runs on daily candles and ask before going on.
2. Measure each pattern candle in pixels and turn it into proportions, never prices:
   - color: green or red (doji when the body is under about 10% of the range)
   - body_pct, upper_wick_pct, lower_wick_pct: each as % of that candle's high-low range
   - size_vs_avg: its range against the typical candle before it (about 1.0 = normal, 2 = twice as big)
   - change_pct / gap_pct only if the axis lets you estimate them; volume_vs_avg only if volume bars show
   - close_vs_prev_body, engulfs_prev, inside_prev where they define the pattern
   Context only if visible: trend_before (bars and % move before the pattern), close_vs_sma if an average
   is drawn, from_52w_high_pct if the chart shows the high.
3. Use ranges, not single values, wide enough for normal variation (about +/- 30-50% around what you
   measured, and open-ended where only one side matters). Too tight finds nothing; too loose finds noise.
   Only constrain what makes this pattern this pattern.
4. Write the JSON (format in src/tradeos/patterns/spec.py) and run:
   `tradeos chart-pattern add - <<'EOF' ... EOF` then `tradeos chart-pattern match <slug>`.
   If it finds under ~30 past matches, loosen the least important limit and try again (say what you changed).
   If it finds thousands, tighten. At most three tries; keep the user's version saved, not every try.
5. Report: the pattern in words, the JSON, how many times it appeared, what followed after 5/10/20
   sessions compared with any day, whether the track record holds up (found before the split, checked
   after), and the stocks showing it in the last few sessions. A pattern that does not hold up is a
   useful answer, not a failure.

Never read exact price levels off a picture as fact; proportions only. Nothing is bought: paper only.
