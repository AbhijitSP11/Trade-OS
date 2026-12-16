---
description: Write a stock screen from plain English, run it, and save it next to the presets
argument-hint: "describe the screen, e.g. 'liquid stocks near their 52-week high with RSI under 70'"
---
The user wants a stock screen described in plain words. Turn it into a Trade OS screen, run it, and
save it. $ARGUMENTS

1. Run `tradeos screen --fields` for the fields a screen can use and `tradeos screen --list` for the
   built-in presets and the user's saved screens. If a preset already does what they asked, say so and
   run it instead of saving a copy.
2. Map each part of the request to a field. Numbers are compared with `>=` or `<=`; yes/no fields use
   `==` with true or false. Number fields also take `>` and `<`, a field name as the value to compare two
   fields (`{"field": "close", "op": ">", "value": "ema50"}`), and `crosses_above` / `crosses_below`
   (today vs yesterday) for price, averages, Supertrend, Bollinger bands, Stochastic, DI, RSI and MACD.
   Always add `traded_value_cr >= 10` (Rs 10 crore a day) unless the user asks
   for illiquid stocks, and `in_nifty500 == true` unless they ask for all stocks.
   Weekly fields start with `w_` (weekly RSI, 10/30-week averages, `w_above_sma30` stage 2), today's
   candle patterns are `cdl_<pattern>` yes/no fields, delivery is `deliv_pct` / `deliv_ratio`, and company
   numbers (roe, pe, pb, debt_equity, growth, holdings) come from Upstox or the fundamentals CSV; stocks
   without them never pass, so say how many have data. If the request needs data Trade OS does not have
   (market cap, earnings dates, news), say which part was left out; never invent a field.
3. Write the JSON and save it:
   `tradeos screen-save - <<'EOF'` with
   {"id": "short_snake_case", "label": "Short name", "description": "one plain sentence",
    "conditions": [{"field": "...", "op": ">=", "value": 0}], "sort": "field", "descending": true}
   then `tradeos screen --preset <id> --top 20`.
4. If it returns nothing, loosen the least important condition once and say what changed. If it
   returns hundreds, tighten once. Keep only the final version saved.
5. Report: the screen in words, the conditions as a short table, how many stocks match today, the top
   ten, and that it now appears in the Screener tab and can drive alerts
   (`tradeos alert-add screen_enter <id>`).

A screen is a starting point for research, not a buy signal. Nothing is bought: paper only.
