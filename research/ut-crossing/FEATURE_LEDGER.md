# DT UT Crossing Baseline v7 · Feature Ledger v1

The [Feature Ledger variant](DT-UT-Crossing-Baseline-v7-Feature-Ledger-v1.pine) adds read-only observation and display around v7 Replay Analytics. Create a private research strategy and a separate chart to use it. It keeps the original risk and execution logic, the activation labels, and the chart-loaded descriptive dashboard.

The local app keeps TradingView simulator imports in separate descriptive datasets. A market-context estimate requires eligible independent history. A fresh installation includes a synthetic fixture for functional verification.

## Look up a setup during Replay or a chart session

1. Add the variant to a separate research chart on **OANDA:XAUUSD, 5 minutes, standard candles**. Check **Inputs → Feature Ledger v1**. Enable capture and set a window covering the Replay date or session. The inputs display in the chart timezone. On the Bucharest chart, 02:00 local is midnight UTC in winter and 03:00 local is midnight UTC in summer. Use the actual offset for the date.
2. On a confirmed cross-and-flip decision, look for the setup diamond and lower-left ledger panel. It displays the latest setup ID, whether a new order was submitted or the setup was blocked, decision stop and target, and a chart-loaded descriptive prior TP share. The upper-right Replay Analytics panel and trade label reflect strategy fills. The baseline uses closed-bar decisions and fill callbacks, so the chart updates as TradingView executes the script.
3. In **Pine Logs**, locate the `UT4|` setup message with that ID. Copy its whole message, or download the logs CSV. In the analyzer, register a fresh dataset when the source run, preset, or historical/Replay/live environment differs. Choose **Descriptive only** for any TradingView telemetry. Open **Import → Versioned feature events**, paste or choose the local file, preview and apply. Paste follow-up fill and close messages in event order, or import the entire run again.
4. Open **Feature ledger** for that dataset and paste the ID into **Exact setup ID**. An open trade shows the fill and pending outcome. A closed detail separates the crossing, confirmation, fill and close. A skipped or blocked setup can be reviewed and remains unfilled. Good, Not good and Clear review append a revision under the existing Phase 3 controls. Reviews never feed the objective cohort engine.

For an eligible independent source, submit its own decision-time UT4 record under its authorized dataset and use the exact setup ID from that source. This can produce a frozen probability at registration if enough earlier compatible outcomes exist. TradingView records cannot populate those cohorts. Pine has no interface for reading SQLite or displaying a local score. The manual procedure requires no webhook, external service, or alert.

### Reproduce a historical capture

- Select the exact research preset and loaded history. The Pine capture guard checks the strategy inputs and data feed it can inspect. Match the platform Properties manually using the [preset](preset-v1.json) and [Replay guide](REPLAY.md), including one-tick delay, High bar detalization, fees, account currency, magnifier and fill model. The guard cannot attest to every saved chart Property. The 1.5R preset ID ends in `659b01f62105`. The 2R variant ends in `b2ca2cb16bc9`. A 2R dataset requires its own rerun. A different feed, timeframe, stop, risk or schedule requires a new compatible version and run.
- Choose a short half-open interval **[start, end)** with a confirmed loaded bar on or after the end. Include warm-up before the interval. From **Pine Editor → Pine Logs**, clear the search and download via **Settings → Download logs**. Export **Strategy Tester → List of trades** from that same run. For feature parity, export again after toggling capture off and restoring the same history and preset.
- The capture seals the requested bounds, chart-left timestamp and event count. The importer refuses a present seal with missing rows or a window outside loaded history. Pine shows a bounded number of historical log messages. If the seal or earliest rows are absent, split the capture into shorter adjacent windows with the same warm-up and settings. A single pasted setup or an unsealed Replay/live capture remains a partial record. The seal checks completeness of emitted events. It cannot certify full historical market coverage or every emulator callback. [Pine Logs documentation](https://www.tradingview.com/pine-script-docs/writing/debugging/).
- Bring forward the earlier capture when an exit arrives without its original setup and fill. The preview audits that unmatched exit and allows a retry after the preceding window is imported. A rerun with changed warm-up, data or bracket context that conflicts on an existing ID is audited. Preserve the existing dataset, and register a distinct, documented run if appropriate.

```sh
python3 -B research/ut-crossing/feature_lab.py reconcile \
  "$PINE_LOG_CSV" "$CAPTURE_ON_TRADE_CSV" "$CAPTURE_OFF_TRADE_CSV" \
  --reference "$FROZEN_V7_TRADE_CSV"
```

The optional reference checks every matching entry and every closure present in the reference. It reports trades still open at the reference cutoff separately. The reconcile command checks trade indexes, side, local CSV minute converted to UTC, prices, quantities, TP/SL comments and rounded net and fees. Its sealed window check compares emitted legs to all native legs timestamped inside the window.

## Feature event contract

Each record has `v=1`, `profile=dt-ut-v7-features-v1`, `source` (`tradingview`, `authorized`, or `synthetic`), `preset`, `symbol`, `seconds`, `kind`, `id`, `side` (1 or −1), and `at` (whole-second UTC epoch in milliseconds). SQLite separately retains receipt time, dataset provenance, preset configuration and the original event. Use JSON Lines, individual `UT4|` messages, or Pine Logs CSV. Unknown numeric fields are JSON `null`. The field names and vector order are defined in [features.py](local_analyzer/features.py) and [ingest.py](local_analyzer/ingest.py). [feature_lab.py](feature_lab.py) generates executable examples.

| Event | Identity and payload |
| --- | --- |
| `cross` | `u4:<symbol>:<seconds>:<side>:<cross-close-ms>:0`; `cross_ms` and the actual completed `bar` vector |
| `drop` | Crossing ID with `reason=expired` or `invalid_flip`; preserves the candidate without creating a trade |
| `setup` | `u4:<symbol>:<seconds>:<side>:<cross-close-ms>:<decision-close-ms>`; status, delay, volume type, original `cross`, closed confirmation `decision`, confirmed `ema`, `levels`, `ut`, `plan`, projected next-open time if known |
| `fill` | Same setup ID, explicit native/source trade index, UTC fill, actual price, quantity, initial stop, fill-based target and initial cash risk when evidenced |
| `close` | Same setup ID and index, exit timestamp, price, quantity, reason, costs and result. Authorized data must supply `available` and explicit `outcome`. Optional ordered excursion evidence can supply `hit_05r`, `hit_1r`, `both_touched` and `order_verified`. |
| `orphan` | Native closure where Pine could not link the fill. Stored as evidence without a trade outcome. |
| `coverage` | Export seal. `start`, `end`, `chart_left`, `sealed_at` and emitted `count`. Saved in the import audit when present. |

The primary scope is dataset × preset. Within it, the event type and setup ID are immutable. There is at most one submitted strategy observation of a side on one confirmation bar under this implementation, so the key has no sequence suffix. Identical reimports are deduplicated. Conflicts preserve the original event and appear in the preview and applied audit. A batched fill and its later close use the validated holding interval, including when a previously missing historical trade is imported out of order. An ambiguous same-time alternative fill or a position overlap is rejected. Manual reviews and manual setups remain independent of UT4 fills. A dataset with Phase 3 CSV fills uses its existing path. A UT4 dataset accepts execution updates only through UT4.

### Decision-time fields

| Group | Definition, units and availability |
| --- | --- |
| UT | Crossing time is the close of the candle that armed the existing strategy. Original crossing OHLC comes from that execution. Confirmed price and UT values come from the confirmation at its close. UT old level is the prior stop, crossing level is UT at arming, flipped level is UT at confirmation. Prior direction and run length use bars before arming. Delay is the observed count of loaded M5 bars, 0–5 inclusive. Flip counts cover trailing 12/24/48 closed bars including confirmation. Distance vectors show signed USD price differences, percent of reference, ATR, and where meaningful planned R. Aligned values multiply the signed change by trade side. |
| Candle | Standard OHLC in USD price units, typed volume, internal HA OHLC and the actual UT source are recorded separately. Body and wick percentages divide by the standard high–low range. Close location is 0 at the low and 1 at the high, inverted for short alignment. A flat range has null percentages and location. Preceding same-direction candle runs exclude the candle being described and dojis break the run. Returns are signed percent change against completed closes 3/6/12 bars earlier. Warm-up gaps are null. |
| Volatility | Standard ATR14 in USD price units, ATR/close × 100, current ATR divided by the simple mean of the last 50 ATR values, ATR change from 3 bars earlier, and 12/24-bar high–low range normalized to current ATR. Volume is compared with the mean of the 20 preceding bars. Type comes from the source. OANDA’s native capture identifies tick volume. |
| M30 EMA | Confirmed standard-feed M30 open, close, close time and EMA50 of close. Slope is the EMA difference over 3 completed M30 steps. Normalized distance and alignment use the confirmation close. The offset request uses completed HTF bars only. At an exact M30 boundary, the M5 bar that just ended may still carry the previous completed M30 value. EMA values depend on feed and available warm-up. [TradingView higher-timeframe request guidance](https://www.tradingview.com/pine-script-docs/concepts/other-timeframes-and-data/). |
| Timing and levels | UTC canonical timestamps, Bucharest local time, weekday, date, and projected-open W1–W4 membership/minutes from window start from the preset. The strategy alone applies its projected-open day filter. Market-session memberships use Tokyo 09:00–15:00, London 08:00–17:00, New York 08:00–17:00, each in its local IANA zone with an exclusive end. Overlap means membership in two or more. Prior-day high/low use the previous completed feed daily candle. Preset-window high/low use bars completed in the current window through decision, where the projected next open remains in that window. UTC VWAP uses available standard HLC3 and typed volume accumulated within the UTC day. Each price level has distance from the planned entry. |
| Risk geometry | Rounded decision close as entry reference, flipped UT plus the preset buffer as initial stop, projected target, size, point value, tick size, currency, planned cash stop/target, starting capital and cash budget. Commission and configured slippage are separate. A later fill can differ from the planned entry and change the cash risk. USD distance is a price difference. Cash risk multiplies by quantity and point value. |

The exact **DT Overlay Candles + CISD** M30 source revision could not be verified. Its pending and confirmed levels, MSL state, timestamps, level ages, reclaim/intact state and opposing-level distances stay missing. To add them, verify the chart-linked source and export its timestamped M30 events under the exact MSL profile, including the completed H1 EMA50 filter. The repository’s related CISD and IFVG scripts do not establish parity with the active overlays. Exact IFVG, synchronized DXY and XAGUSD, point-in-time USD news, quotes/spread and technical opposing-level R also remain missing. Those require matched sources and point-in-time evidence. No proxy fields are backfilled.

### Execution and evidence

The fill snapshot comes from the actual source fill callback and bracket. A recorded net USD change and commission reconcile with the fill and exit prices where available. Verified TP/SL uses the exit reason, independently of P&L sign. Same-bar stop/target order without a verified path is Unknown in authorized imports. TradingView exits follow the emulator’s native comments and fill model. Native max runup and drawdown are USD excursion magnitudes from the emulator. They cannot establish intrabar order in the real market. Ordered time-to-0.5R and time-to-1R stay blank unless the source supplies defensible evidence strictly before exit. Net R divides net USD by actual initial fill-stop cash risk, excluding fees from the denominator. Drawdown uses the closed equity peak minus equity at close. Audit records store the path through the exit using evidence present at receipt. Loss streaks count consecutive negative net closes in exit order. Largest losses on a Bucharest entry date is a separate count.

## Eligible cohorts and evaluation

For an independently authorized dataset, record a stable run, feed, coverage, contract specifications, costs and explicit rights for forecasting and evaluation. Supply verified closed-bar decision observations and verified execution or causal reconstruction from the frozen rules, with evidence availability timestamps. Native TradingView exports and all features derived from them remain descriptive. The app validates UT4 evidence consistency but cannot authenticate a license or independently establish how a producer derived its data. A broker-side v7 fill-emulator reconstruction was not verified. Minute OHLC alone cannot resolve an ambiguous bracket path.

The frozen estimate considers only earlier verified closes and earlier evidence availability. With bar precision it also excludes the entire M5 decision candle. Live lanes require SQLite receipt before the decision. Reconstructed historical Replay uses attested event-time evidence. Reimport or late evidence can change a future estimate and the updated cohort panel, while the earlier frozen value remains intact. A late capture is a historical record of an estimate calculated at import, with its receipt time visible.

- Rates use same side, preset decision window, fixed ATR% bin (`<0.10`, `0.10–<0.25`, `≥0.25`) and fixed flip delay bin (0, 1–2, 3–5). Each metric independently falls back to same side, then pooled from the same dataset. The minimum defaults to 30, adjustable in Statistics.
- TP share uses only classified TP/SL. Net-profit share includes any verified close with valid cost-adjusted USD and counts net zero in its denominator. Net R uses only closes with an evidenced cash-risk denominator. The app displays counts, exclusions, Wilson 95% sample intervals for proportions, and insufficient status. Wilson intervals summarize the observed sample and do not account for correlation between trades.
- Fixed exploratory comparisons add one category at a time: side-aligned close-location thirds, stop/ATR below 1 or 1–<2 or at least 2, and side-aligned EMA distance below zero or 0–<1 ATR or at least 1 ATR. Missing fields fall back. The default does not combine these refinements, optimize bins, or gate a strategy order.
- Evaluation uses an initial UTC seed from 2016–2022, expanding validation in 2023–2024 and a frozen prior at 2025-01-01 for the 2025–2026 test. It reports score coverage, Brier, AUC, reliability bins and the whole cohort’s after-cost net, mean, PF and closed drawdown. It reports all fixed comparisons and does not choose a better-looking arm from the test. There is no eligible market result in this delivery.

```sh
feature_demo_dir="$(mktemp -d)"
python3 -B research/ut-crossing/feature_lab.py --db "$feature_demo_dir/demo.sqlite3" demo
python3 -B research/ut-crossing/feature_lab.py --db "$feature_demo_dir/demo.sqlite3" evaluate demo-feature-v1
python3 -B research/ut-crossing/analyzer.py --db "$feature_demo_dir/demo.sqlite3" serve --port 8766
```

Open [the synthetic ledger](http://127.0.0.1:8766/features?dataset=demo-feature-v1). It generates 81 closes and an additional unresolved setup. The most recent context contains 23/63 TP and 23/63 net-profitable observations in this fixture. The pooled denominators differ because the defined outcomes include some positive Other exits. One of the test cases starts with insufficient data and then adds prior, same-bar and late outcomes, verifying that new evidence never revises an earlier frozen score.

## Verification and limits

The research variant was compiled privately. A short chart-loaded run had identical reported fills with capture enabled and disabled. A sealed native capture was reconciled to its corresponding Strategy Tester trades. A close from before the start of the capture remained unmatched during import. The existing TradingView baseline look-ahead warning continues to apply. Full-history feature capture, a native 2R feature rerun, live tick delivery and bar-by-bar setup/fill parity in Replay remain unverified.

The included tests exercise delay 0–5, zero range, insufficient warm-up, confirmed HTF bounds, DST and window edges, duplicate/retry, mismatched RR, overlap, ambiguous exits, source eligibility, strict bar and live receipt cutoffs, immutable estimates and review retention across backup and migration.

```sh
python3 -B -m unittest discover -s research/ut-crossing -v
```

## Restart and backup

From the repository root, run `python3 -B research/ut-crossing/analyzer.py serve` and open [the loopback app](http://127.0.0.1:8765/). Stop the Terminal process with Control-C. Follow the [backup and restore commands](ANALYZER.md#backup-and-restore). Keep raw exports, backups and audit JSON local and outside Git.
