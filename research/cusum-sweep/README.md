# DT CUSUM + Displacement Sweep Reversal

Indicator source in [DT-CUSUM-Sweep-Reversal.pine](../../backend/src/main/resources/pine/prod/DT-CUSUM-Sweep-Reversal.pine).

## Default frequency on OANDA:XAUUSD 5m

These counts come from TradingView Desktop Pine Logs on standard five-minute candles. Each run changed only the CUSUM mode. Counts use the Europe/Bucharest date of each event's close. The first logged event was September 7 and the last was December 18, 2026. September and December are partial observations.

| Month | Sweeps in each mode | Technical confirmations in each mode | PriorFlipRequired passes | VetoOnly passes | Off passes |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2026-09 (partial) | 115 | 2 | 0 | 0 | 0 |
| 2026-10 | 121 | 7 | 0 | 0 | 0 |
| 2026-11 | 135 | 5 | 0 | 0 | 0 |
| 2026-12 (partial) | 83 | 3 | 0 | 0 | 0 |
| **Total** | **454** | **17** | **0** | **0** | **0** |

| First confirmation rejection | PriorFlipRequired | VetoOnly | Off |
| --- | ---: | ---: | ---: |
| `cusum_opposing` | 8 | 8 | 0 |
| `cusum_stale` | 2 | 0 | 0 |
| `outside_session` | 6 | 7 | 11 |
| `stop_too_wide` | 1 | 2 | 6 |
| **Total** | **17** | **17** | **17** |

Each mode logged 454 distinct level IDs, 391 expiries before confirmation, 46 supersessions marked `invalidated`, and 17 technical confirmation rejections. There were zero unresolved candidates at the end. The rejection reason is the first gate that fails. The Off arm shows that sessions and the stop cap alone rejected all 17 default confirmations during this observation.

Native journal exports in Downloads use the prefix `pine-logs-DT CUSUM Sweep_`, with suffixes `31dbc.csv` (PriorFlipRequired), `3d92b.csv` (VetoOnly), and `d5c8a.csv` (Off). The PriorFlipRequired repeat `dd993.csv` is byte-identical to `31dbc.csv`.

The independent [OHLC replay](replay.py) covers October 27 at 12:55 through December 16 at 22:05 in the available 9,978-bar export. It matched 226 of the 227 native sweeps in that overlap and all eight technical confirmations. The one sweep outside the replay occurred near the left edge, where TradingView had earlier pivot history. To reproduce the independent report with the same export:

```sh
python3 research/cusum-sweep/replay.py "$HOME/Downloads/OANDA_XAUUSD, 5_702fd.csv"
```

## Timing and defaults

- CUSUM uses the previous bar's completed 50-return reference by default. Threshold 4.0, slack 0.5 and resets on same-direction threshold crossings follow the source. Those crossings refresh flip age. Frozen reference and flip cooldown are optional.
- The default technical confirmation requires displacement, FVG and structure crossing on one bar after the sweep. The supplied sweep source allowed an earlier FVG. **Legacy FVG carry in same-bar mode** restores that timing. **Order-tolerant confirmation** records the first occurrence of each step in the reversal window and freezes that first FVG at confirmation. The indicator keeps one pending candidate, so a newer sweep supersedes it and writes a terminal journal row.
- The specified 150-bar level age and per-pivot deduplication are enabled by default. Use age 0 and disable deduplication for the original level reuse. The pivot's timestamp and sweep direction identify the level. Pending close invalidation is optional. Confirmed CE windows invalidate on a close through the sweep candle's fixed extreme.
- **PriorFlipRequired** uses a matching flip already known by confirmation close, with age 0–12 inclusive. **VetoOnly** rejects an opposing regime and accepts a neutral regime. **Off** skips the CUSUM gate. Sessions use the confirmation close with inclusive starts and exclusive ends. The first pass per Bucharest day consumes the slot. Signal cooldown defaults to zero.
- At confirmation, the structural stop uses the sweep candle's extreme plus 0.10× confirmation ATR. The confirmation close provides the provisional stop-distance screen and target estimate. The next bar's actual open supplies the entry and final 1.5R target. The fixed stop is checked again against that open. An out-of-range open is logged as an execution skip and the signal remains in the confirmation count. Stops below $4.80 per unit get a flag and distances above $12 are rejected.
- The primary arm resolves using closed-bar OHLC. If a bar ranges through both stop and target, the stop takes precedence after checking for gaps at the open. Adverse stop gaps resolve at the open and favorable target gaps at the target. The time exit defaults to the close of the twentieth entry bar. Modeled round-trip cost per price unit is $0.43 full spread + $0.03 commission + $0.02 slippage, divided by the stop distance. These are editable assumptions.
- CE geometry and range touches are logged as hypothetical. A close through the sweep extreme takes precedence over that bar's CE touch. The FVG top, bottom and CE remain fixed. The FVG draws from confirmation, and the primary trade boxes draw from the next-open bar once that bar closes.

## Journal, alerts and validation

The sweep row opens a candidate. Its terminal row records the confirmation pass, confirmation rejection, expiry, or invalidation. Later fill, skip, CE, invalidation, and exit rows do not change those candidate counters. Reconcile with `sweeps = passes + rejects + pending`. Conversion is confirmation passes divided by sweeps. Pine Logs history is subject to TradingView's retained log window. The indicator edition requires a separate strategy edition for an ML dataset CSV.

Select **Any alert() function call** for JSON payloads. Fields unavailable for an event use JSON `null`. Confirmation alerts label the provisional target basis. The dashboard displays **uncalibrated** until a calibrated outcome model is available. [TradingView alert documentation](https://www.tradingview.com/pine-script-docs/concepts/alerts/)

The final source compiled and ran on the QA chart without a runtime error. A separate stress run used Off, order-tolerant confirmation, 20 reversal bars, 0.30× ATR body, 0.05× ATR minimum FVG and a $100 stop cap. It recorded 795 sweeps, 178 confirmations, 36 next-open fills, 5 daily-cap rejections, 18 CE touches, 8 zone invalidations, and 16 zone expiries. The primary arm recorded 3 targets, 12 stops, and 21 time exits. All 36 passes used distinct local dates, fell within the session windows, and retained their confirmation FVG bounds, CE and stop in later records. The stress run ended with one unresolved candidate. Its settings were reset afterward.

The independent timing check accepted a matching flip at the confirmation close and rejected that same candidate when the qualifying flip arrived one bar later. The identical native baseline exports verify recalculation on the loaded closed history. Live tick behavior and alert delivery were outside the validation window.
