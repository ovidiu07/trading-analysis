# DT Regime Reversal v1.0

Two standalone Pine v6 presets implement the same strategy. Use one at a time.

| Preset | Mode | Initial capital | Pyramiding |
| --- | --- | ---: | ---: |
| [Trade](../../backend/src/main/resources/pine/strategies/DT-Regime-Reversal.pine) | Trade | $10,000 | 1 |
| [ML Export](../../backend/src/main/resources/pine/strategies/DT-Regime-Reversal-ML.pine) | ML Export | $10,000,000 | 1,000 |

Only the title, mode default and declaration properties differ. Switching Mode inside one script requires adjusting Properties to match. Margin is 1% in both directions. Use **zero tester commission and slippage**. Research costs already deduct $0.43 spread, $0.03 commission and $0.02 slippage once per unit. The sizing assumption is one dollar per dollar of price movement per unit. Sizing limits planned stop risk. Costs and gaps can exceed it.

## Export and display

1. Use standard candles on **OANDA:XAUUSD, 5 minutes**. Add the ML preset with default inputs. In Style turn off TradingView's Trades on chart, Signal labels and Quantity to keep the encoded payload off the candles. Pine boxes, price captions, triangles and the table remain visible.
2. Run Deep Backtesting if available. Use a continuous run with lead-in and follow-through, or choose each split under Export decisions with a padded chart range. Include enough data before the start to initialize rolling windows and CUSUM. Continue beyond the last decision until 60 bars, both races and the time cutoff are resolved. A fresh start can change CUSUM state and sequence numbering. Split dates use decision closes in Europe/Bucharest with exclusive ends.
3. Download **List of Trades CSV**. Count entry/exit pairs. Each candidate has one entry and one matching exit once mature. Chart table counters apply to loaded chart bars. Deep Backtesting can run a different interval. Reconcile only like ranges. Missing includes trimmed orders. Open or queued rows still need future bars. Check ID errors and the pending count. Pine cannot read a downloaded file.
4. Use Python 3.9+ with IANA timezone data. The auditor expects the English USD trade list and v1.0 defaults. It validates one run, joins by version and sequence, checks trade numbers, sorts by decision sequence, drops out-of-split warmup from split files and writes train.csv, val.csv, test.csv, monthly.csv and sample.csv. Unmatched records fail loudly. Use a fresh output directory for each run.

```sh
python3 research/dtrr/export.py full.csv output/full
python3 research/dtrr/export.py ml90.csv output/90 --compare reload90.csv
python3 research/dtrr/check_trade.py ml90.csv trade90.csv
```

Use `--expected N` to check the candidate count for the same date range. The optional `--compare` check requires exact agreement across all exported fields. Avoid mixing versions and avoid joining unrelated runs by sequence. Preserve the raw files. The [TradingView strategy documentation](https://www.tradingview.com/pine-script-docs/concepts/strategies/) explains netting, relative exits, broker fill assumptions and pyramiding. [Order limits](https://www.tradingview.com/pine-script-docs/writing/limitations/) can trim ordinary chart history.

## Decision contract

- Only confirmed closes advance state. The first possible default decision is at zero-based index 113 after the 10-bar ROC, its 100 observations and five smoothing observations, with valid ATR, rank and CUSUM statistics. Zero dispersion gives neutral normalized values. A zero-range candle has close location 0.5. VWAP uses HLC3 and volume from 00:00 UTC by bar open. Volume type is unknown. Optional hourly bias compares a completed hour's close with EMA50. Its slope uses the normalized EMA50 change over SlopeBars on hourly data. Neither VWAP nor HTF data gates decisions.
- The CUSUM regime changes on a transition, including from neutral. Only a change resets both sums. Equal pressure magnitudes yield zero. Decay requires consecutive changes or a centered RSI zero crossing. Exhaustion requires three beyond-threshold observations then three successive retreats. Ages count from the most recent onset. TREND is the resting state. WATCH alone never creates candidates. CONFIRM and LOCKED take priority over WATCH.
- A flip starts bar 0 and always supplies a candidate. An in-session trigger on bar 0 consumes the window. Otherwise the first in-session trigger through bar 12 consumes it, even on a failed score. A new flip supersedes the old window. An unused window yields kind=no_trigger on bar 12 with fail=8. Trigger records candle geometry separately, including outside session. Expiry still gets a hypothetical race. Windows use local close times, start inclusive and end exclusive. Trade decisions must precede the daily exit.
- Fail codes in priority order are expiry 8, score 1, opposing regime 2, missing trigger 3, session 4, daily cap 5, locked/open/cooling 6, excessive stop 7, insufficient quantity 9, otherwise pass 0. Code 9 extends the specified list to cover the required quantity guard. The daily count reserves accepted entries on the decision close. Cooldown counts from the next fill bar. ML mirrors the passing book, never counting rejected research orders toward the cap. A flip clears the lock, while an existing position or cooldown can still block entry.
- Candidates use the latest flip direction by construction. RequireCusum cannot produce a meaningful no-CUSUM comparison on this universe alone. Such a comparison would need additional independent candidate times outside the specified rule. No extra signals were added.
- Trade submits a directional market entry with a relative tick bracket. The next open anchors stop and target. The optional ATR trail is visual only. The optional invalidation exits through the original flip close. The first available close at or after 18:30 flattens remaining trades. After-cutoff ML decisions use the next local cutoff. Native fills follow the emulator, including its intrabar assumptions. ML uses raw distances before tick rounding and a conservative stop-first rule.
- The dashboard's uncalibrated percentage is the score. It and its EV are illustrative. Empirical mode needs five increasing scores and five measured rates, interpolated and clamped. ML coefficients are disabled. Strategies can use order-fill alerts and optional live alert() calls. TradingView ignores alertcondition() declarations inside strategies. No alerts were created.

## Reading the exported records

ML uses one long unit per candidate as a record. The label engine tracks each actual direction independently. Native opposing positions would reverse one another. Each record closes only when the future labels are available. **Ignore the tester's ML direction, exit time, profit and drawdown.** Use dir and the exit payload. The Trade preset uses native brackets. A separate native bracket cannot retrospectively receive a later 60-bar label.

Entry ID and comment receive the same frozen string. TradingView exports a single Signal. The generated `sample.csv` shows that Signal in both assignment columns and the corresponding real exit Signal. The script compares both native fields against the frozen key at fill. Keys are semicolon-separated, timestamps are Unix milliseconds, dow uses Sunday=1, score/rs/ms/ds are total/regime/momentum/displacement. Values before and including limit_price_b are decision fields in the flattened output. All later columns are labels. Do not feed any of those labels to a decision model.

Arm A starts at next open. B fills at the limit or a better open during the next six bars, ending earlier at flat. For an intrabar touch, B credits favorable movement only up to the close and accounts for adverse extremes. Gap fills can exceed a nominal threshold. The exit timestamp is the resolving candle close. Bars held include the fill bar. Races 05, 10, 15, 20, 25 and 30 represent 0.5 through 3.0R. Each keeps running until its own target, stop or flat. B uses the _b suffix. Excursions are positive magnitudes over whole bars through the resolving candle, and separately over the first 60 bars. Catchup checks the 24 closes after the decision. Missing data is NA.
