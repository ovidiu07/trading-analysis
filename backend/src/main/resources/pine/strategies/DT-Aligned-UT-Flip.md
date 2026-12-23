# DT Aligned UT Flip — DTAUF v1.0 acceptance and research protocol

**Frozen hypothesis, 2026-12-24. Not a validated edge.** December 2026 was observed manually before implementation (five hypothesized +1.5R trades); it is in-sample, not a basis for optimization. No parameters were tuned. The code is one Pine v6 strategy, not an indicator.

- Source: DT-Aligned-UT-Flip.pine
- Independent verifier: research/aligned-ut-flip/verify.py
- Actual first three candidate records and their joined outcome records: research/aligned-ut-flip/sample-logs.jsonl (six complete JSON lines, not fabricated examples).
- TradingView private script: **DT Aligned UT Flip**, tested in a separate **DT Aligned UT Flip QA** layout on OANDA:XAUUSD 5m. Original replay/layout unchanged.

## 1. Frozen specification

| Setting | v1.0 |
|---|---|
| Execution | Standard 5-minute candles only; nonstandard/wrong TF blocked |
| Session | Mon–Fri 10:00–19:30 Europe/Bucharest, daylight saving handled by IANA timezone; optional narrow 10:00–13:00 and 16:30–19:30 |
| Daily cap | One taken ledger position per Bucharest calendar day; no re-entry after exit |
| Bias | Signal close vs confirmed 30m EMA50 |
| Structure | **Proxy** by default (not identical to DT Overlay/CISD). Both EMA alignment AND either swing-break or HH/HL sequence; mirror for shorts. 2-left/2-right pivots, known only on confirmation. The explicitly frozen Proxy/Off arm is retained. |
| Premium | Rolling highest/lowest of 20 confirmed 15m candles, unclamped price percentile; long >85% / short <15% rejected |
| UT | Key 3, ATR 14 Wilder regular OHLC, HA close ON; flip only on side change and cross |
| Stop | Frozen flipped UT line +/- 1 minimum tick |
| Gates | Directed stop on valid side; $4–$25 inclusive and ≤3× signal ATR14 at signal close AND actual next open |
| Entry / reward | Next bar open only; reject at or past planned SL/TP or missing expected open; TP recomputed from actual open at 1.5R |
| Time exit | Close of 19:25 M5 bar at 19:30; if cutoff bar absent, first observed opening price after cutoff |
| A/B | Structure on, premium on, continuous, HA on, range filter 0/off, NY blackout off, outside-session logs off |
| Risk | $100 per ledger position, exact research quantity = $100 / actual stop distance; no partials, trailing or BE |
| Costs | $0.18 and $0.48 per price unit round trip outside broker simulation; cost_R = cost / actual stop distance |

Structure uses the most recent previously confirmed pivot high/low for a close break, or ascending/descending last two confirmed highs AND lows. No future-confirmed pivot is retroactively applied. The user's requested frozen proxy is used instead of copying a different Overlay/CISD state machine. On an absent HTF boundary, the previous known snapshot is retained until another complete boundary. Start-of-history warm-up can affect the first few indicator readings. Return features are decimal close-to-close ratios over 1/3/12 M5 bars, not percentages; close position within the candle is 0–1. Session membership is by signal bar **open**, so the 09:55 bar's 10:00 close cannot carry a flip into the session. A 19:25 signal is logged but rejected because its next open is 19:30. Narrow-window trades already entered continue to the 19:30 cutoff.

### Exact research ledger versus native TradingView orders

The research ledger and its boxes/logs/dashboard are the acceptance authority. Pine market orders submitted at signal close fill at the next available tick. The opening price is unknowable at submission; an invalid native market fill cannot be undone. Likewise the native OHLC broker emulator chooses a price path rather than allowing deterministic SL-first for all dual hits. The script therefore mirrors eligible orders into Strategy Tester by default, with explicit limitations:

- Native quantity uses signal-close distance, while the ledger uses actual-open distance. The native fill callback knows only the actual fill and frozen geometry; it immediately flattens any invalid native fill (an order still appears in Tester). Native qty and tick rounding can differ from exact research results. Native margin checks are disabled (0% margin) for research sizing, not a real-world leverage assumption.
- Ledger only: no invalid fills counted, recheck both $/ATR gates at actual open, TP computed from actual open, gap exits at first observable open, SL before TP when both intrabar levels are reached. At a proven opening gap the known open takes precedence over later intrabar touches. No native intrabar high/low feature reads are used for entry decisions.
- Historical calc_on_order_fills=true lets the native bracket be placed using its actual fill price. calc_on_every_tick=false and process_orders_on_close=false; a fill-pass guard prevents those executions from deciding signals or modifying research state. The scheduled native 19:30 exit uses immediate close, not immediate entries. TradingView displays a generic lookahead caution for the Tester; it is not evidence that the research signals use future bars. The replay/independent audits below are the relevant checks.
- Use the **ledger** gross_R, net_R_018, net_R_048, not native Tester P/L for ML, filtering, or kill criteria. Disable the native mirror if researching only the ledger; it will produce no native Tester trades. Do not equate the two equity series.
- For intrabar bracket exits, exact timestamps are unknown from M5 OHLC, so ledger exit timestamp is the close of the detection bar; native Tester shows its bar-open timestamp. Gap exits use open time and time exits use cutoff close. Excursions on the exit bar are conservative known bounds: use the open and hit level only, not a potentially post-exit extreme; MAE is positive adverse magnitude, MFE positive favorable magnitude. The ledger target is mathematically exact RR (native may round to tick).

Official platform references: TradingView [Strategies](https://www.tradingview.com/pine-script-docs/concepts/strategies/), [Other data and timeframes](https://www.tradingview.com/pine-script-docs/faq/other-data-and-timeframes/), and [Pine Logs](https://www.tradingview.com/pine-script-docs/writing/debugging/).

## 2. TradingView acceptance results

Actual normal chart run, OANDA:XAUUSD M5, signal history **2026-09-14 through 2026-12-23**, downloaded on 2026-12-24. Partial history, not a full multi-year backtest. December is seen; September–November is a smoke-test sample, not asserted to be previously untouched.

| Acceptance check | Result and evidence |
|---|---|
| 1. Pine v6 compiler | **PASS.** Final private revision saved and executed in chart/replay. No errors. One explained compiler warning at final line 463: barstate.islast may not update before live bar close when calc_on_every_tick=false. Deliberate close-only dashboard. No runtime error observed. |
| 2. HA/HTF lookahead and replay | **PASS with warm-up qualification.** HA close is local OHLC4; no external HA request. 15m and 30m calls both explicitly use lookahead=barmerge.lookahead_off; latch only at matching confirmed close. Normal chart vs replay ending Dec 18 00:00: 182 overlapping candidate IDs, all 182 decisions and outcomes equal within 1e-5; first-history EMA/ATR/UT/RSI/MACD numerical warm-up differences on 2 candidates from differing loaded prefixes, no changed signals/reasons/fills. Final normal re-export exactly identical to pre-ID-fix normal records. Stable canonical symbol in replay verified. Independent recursive UT replay prefix is invariant when later OHLC appended. |
| 3. Signal/entry timing | **PASS for all six eligible submissions**, including two actual-open rejects; only four taken trades exist, so cannot report five taken examples. See table below. Independently checked expected timestamp and actual next open against regular chart OHLC; native report lists all six matching entry times. |
| 4. Sessions/DST/daily cap/time exit | **PASS ledger.** All four taken entries within Bucharest session, unique calendar dates. 06 Oct time exit at 19:30; winter and summer fixture offsets +02:00/+03:00. No native after-hours in observed run. Gap fallback specified above. |
| 5. Candidate completeness | **PASS.** November 48 in-session UT flips recomputed independently from OHLC, exactly 48 candidate IDs, UT line values equal within 1e-6; all 48 executable outcomes independently matched. Full observed window: 191 distinct candidates, 191 distinct outcomes, zero orphans, duplicates or missing. See reject breakdown. |
| 6. Hypothetical controls | **PASS.** 187 rejected, 186 valid hypothetical outcomes; one late-session flip had no executable next open, null hypothetical R and invalid outcome. Rejected/control simulation does not submit native orders or enter cumulative ledger R. Two native invalid-open fills are expressly excluded from the ledger. All 48 November executable outcomes (including controls) matched the independent OHLC simulator. |
| 7. Geometry | **PASS ledger:** all four taken positions pass actual-open $4–$25 and ≤3× frozen signal ATR; two additional close-eligible signals are rejected by actual-open ATR cap. Synthetic tests include min/max/ATR boundaries and invalid gaps. No dual-hit bar in observed sample; synthetic mirrored SL-first collision tests pass. |
| 8. December sanity | **No ledger trades**. 47 flips, reasons 41 bias conflict, 4 ATR cap, 2 discount extreme. Manual dates checked individually below; no tuning. |
| 9. Tester settings report | **PASS** OANDA:XAUUSD, standard 5m, $10k initial USD, pyramiding 0, cash/contract 0 commission, 0 slippage, no margin checks, order-on-close false, tick recalc false, fill recalc true for native mirror only. UI observed native six closures, P/L −$47.58, zero fees; not ledger evidence. |
| 10. JSON validation | **PASS.** All 382 lines parse as JSON; first 3 candidate/outcome pairs included in sample JSONL. Distinct event keys; no labels in candidate feature rows. |

### All six eligible signal-close submissions (Bucharest local time)

Signal candle time is its **opening timestamp**. Signal is known at its close, equal to expected next bar opening timestamp. All prices below match regular M5 OHLC. The row at 06 Oct is a time exit; the two invalid opens are hypothetical controls only.

| Signal bar open | Signal close / entry | Signal close price | Actual open | Ledger status / result |
|---|---|---:|---:|---|
| Sep 15 15:20 | 15:25 | 4273.515 | 4273.400 | Rejected: actual stop >3 ATR |
| Oct 06 18:05 | 18:10 | 4160.720 | 4160.730 | Taken: time, +0.00966851R |
| Oct 21 13:15 | 13:20 | 4115.090 | 4115.190 | Taken: SL, −1R |
| Nov 05 15:55 | 16:00 | 4125.945 | 4125.935 | Taken: SL, −1R |
| Nov 25 13:30 | 13:35 | 3518.430 | 3518.420 | Taken: TP, +1.5R |
| Dec 17 14:30 | 14:35 | 3684.570 | 3684.670 | Rejected: actual stop >3 ATR |

### Candidate totals and result

| Period | Candidates | Taken | Rejected |
|---|---:|---:|---:|
| Sep 14–30 | 34 | 0 | 34 |
| October | 62 | 2 | 60 |
| November | 48 | 2 | 46 |
| Dec 1–23 (seen) | 47 | 0 | 47 |
| **Total** | **191** | **4** | **187** |

Final rejection reasons: bias_conflict 154, discount_extreme 10, already_traded_today 10, stop_atr_cap 9, premium_extreme 3, outside_session 1. Total 187. 4 final taken (none).

| Ledger performance | Value |
|---|---:|
| Completed taken n | 4 |
| Gross R | −0.49033149 |
| Net R ($0.18) | −0.55223367 |
| Net R ($0.48) | −0.65540396 |

These are extremely sparse exploratory observations. No performance claim, win probability, or filter selection is justified.

### Expected manual December days vs frozen script

| Date | Detected flips | Why no qualifying trade |
|---|---:|---|
| Dec 2 | 2 | 10:05 long: structure neutral; 16:15 short: bullish structure and price above EMA50. |
| Dec 3 | 2 | 11:40 long aligned but stop/ATR 3.288 > 3; 16:15 short bias conflict. |
| Dec 9 | 3 | 14:20 short above EMA and neutral structure; 15:40 long neutral structure; 17:50 short bullish structure/above EMA. |
| Dec 18 | 3 | 14:20 and 18:30 longs below EMA with bearish structure; 15:35 short below EMA but neutral structure. |
| Dec 23 | 2 | 14:35 short neutral structure; 19:05 long below EMA and neutral structure. |

The manual hypothesis used visual Overlay/CISD interpretation rather than the frozen proxy and actual geometry. These recorded differences are not evidence of a script defect or grounds to tune the proxy to December.

## 3. Export & ML ingestion

1. Open a personal/private script on a standard OANDA:XAUUSD M5 chart. Set frozen defaults above; check the dashboard (Proxy, HA, Premium, Continuous, other toggles).
2. Open **Pine Editor → More → Developer tools → Pine Logs** (or chart script's More menu). In Pine Logs, open Settings → **Download logs**. TradingView exports CSV with Date,Message; parse Message as JSON. Personal scripts only. The platform retains a limited historical log buffer (most recent 10,000 rows); for long history export chronological date chunks with the **Log signal from/until** inputs. These filter emitted records only, not decisions, warm-up, daily limits or outcomes. Load enough warm-up before the first scored date, leave data through each chunk's final cutoff, and verify counts; don't export last-bar incomplete outcomes as if they were rejects.
3. One candidate line per in-session UT flip (outside optional). ID = standard ticker + decision close epoch-ms + direction. Canonical ticker removes replay feed aliases; keep run configuration/feed as a separate partition, since different A/B runs can share IDs. Signal-time fields contain only information known at close; taken=null marks a close-eligible candidate awaiting its unknown opening price (rejected-at-close false). This is intentional instead of fabricating the final bool at signal time.
4. Join immutable candidate and outcome rows on candidate_id **within each run**. Use outcome taken and final reject_reason as decisions, not ML features. Labels for rejected controls appear in hypo_*; impossible opens/outside sessions have null hypothetical R. An unresolved ID near the right edge is censored until its outcome exists; never default it to a loss. The final gate at open can differ from candidate reason. Rejected size-gate hypotheses intentionally bypass the gate being studied but respect executable session/open validity, frozen SL, recomputed TP, and cutoff. Cost labels use actual stop distance; no spread inference.
5. The ML targets are **net_R_018 and net_R_048**, not win probability alone. Chronological training/validation/test splits only; no shuffle or mixing run arms. Freeze data, features and hypothesis before evaluating truly unused months. Exclude December 2026 from blind test. Do not use any outcome field as a feature.

Acceptance reproduction (use the actual TradingView exports in your Downloads folder, not committed full market data):

    python3 -B research/aligned-ut-flip/verify.py --logs "$HOME/Downloads/pine-logs-DT Aligned UT Flip_41b03.csv" --ohlc "$HOME/Downloads/OANDA_XAUUSD, 5 (1).csv" --month 2026-11 --replay "$HOME/Downloads/pine-logs-DT Aligned UT Flip_dff3f.csv"
    python3 -B research/aligned-ut-flip/verify.py --logs research/aligned-ut-flip/sample-logs.jsonl

The independent verifier checks actual exported JSON IDs and records, Wilder ATR/HA/UT, session/DST geometry, OHLC next open and SL-first outcome logic; it is not a second executable trading strategy. It validates the frozen continuous/default arm; use per-arm parameters if extending it.

## 4. Pre-registered A/B matrix (instructions only; not optimized or executed)

Run baseline vs one-factor toggles on identical chronological data splits, warm-up, feed, risk and cutoff. Report n, gross and both net Rs, losing streak, drawdown, daily distribution and confidence intervals. Compare both cost scenarios for every arm without selecting the lucky best in the same period.

| Factor | Baseline A | B / sensitivity |
|---|---|---|
| Session | Continuous 10:00–19:30 | Narrow 10:00–13:00 + 16:30–19:30 |
| Structure | Proxy ON | Off |
| Premium | On | Off |
| Source | HA close | Regular close |
| Range gate | Off (0) | 2.5 × regular ATR |
| NY blackout | Off | Block entry 16:30–16:35 Bucharest |
| External costs (paired) | $0.18/unit RT | $0.48/unit RT |
| RR (sensitivity only) | 1.5 | 1.2, 2.0 |
| UT Key (sensitivity only) | 3 | 2.5, 3.5 |

Predeclared kill criteria: reject the hypothesis for live use/ML filtering if truly unused-period net_R_018 ≤ 0, gross return is less than 2× median cost/R under the specified criterion (report both total gross R and gross R/trade to disambiguate), random-day control does not beat the 95th percentile of the matched control distribution, **or** net profit is negative after removing the top 10 trades. With n ≤ 10 the last criterion cannot support a conclusion. No evidence that this hypothesis has cleared these criteria yet. The initial negative sample and lack of December confirmation must remain visible.
