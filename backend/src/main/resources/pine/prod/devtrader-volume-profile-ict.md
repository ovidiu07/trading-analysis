# Volume profile: ICT checklist upgrade

This version adds an explainable entry-selection workflow to `devtrader-volume-profile.pine`. It remains an indicator: it places no orders, reports no simulated profit, and assigns no win probability. Its rules are research hypotheses, not demonstrated improvements to the strategy's expectancy.

## Footprint display removed (2026-11-12)

Removed the footprint row numbers, value-mode/format/size/colour/width inputs, automatic number contrast, and their rendering helpers. Histogram bars, profile colour modes, POC/VAH/VAL and auction labels remain. The native footprint request and dependent delta, CVD, divergence and ICT calculations remain enabled; this is a display-only removal. Pressure-zone signed volume retains its full numeric format.

This removes executable formatting and rendering logic as well as inputs, unlike the earlier tooltip-only attempt that still reported 100,604 compiled tokens. All 157 indicator checks and 12 strategy checks pass. TradingView compilation of this revision remains unverified; no new compiled-token count is claimed.

## Configurable directional bias and delta zones (2026-11-12)

Token-limit maintenance: after TradingView reported 100,604 compiled tokens against its 100,256 limit, 19 input tooltips were shortened by 2,072 literal characters. Only tooltip strings changed; executable code, input defaults/options, labels and alerts are identical. All 157 local checks pass. Literal-character savings are not a measured compiled-token count; recompilation in TradingView is still required. See [TradingView CE10117 guidance](https://www.tradingview.com/pine-script-docs/errors/CE10117/).

**0C · Directional bias** exposes Bias timeframe (default 60 minutes), Bias EMA length (default 50), and EMA slope lookback in completed bias candles (default 3). Its optional small table defaults to top left, with nine position choices. LONG requires the last confirmed bias-timeframe close above its EMA and that EMA higher than the selected lookback; SHORT requires both comparisons below. Equality or disagreement gives NEUTRAL. Missing data, nonstandard charts, or a bias timeframe lower than the chart gives UNAVAILABLE. Hover for the close, EMA values, and confirmation timestamp. The heading reflects the selected timeframe and EMA length; numeric timeframe labels are minutes.

**0A · Compact table & readability → Table view** now defaults to **Bias only**: the main top-right table is off, while the optional bias table remains visible. Select Overview or a detail view to restore the main table. Hidden still hides every table; Separate tables uses the individual switches. Existing TradingView instances can retain their saved Table view; choose Bias only there to apply the new default without resetting other preferences.

The request evaluates `close[1]`, `ta.ema(close, biasEmaLengthInput)[1]`, and `ta.ema(close, biasEmaLengthInput)[1 + biasSlopeLookbackInput]` in the selected timeframe with `lookahead_on`. For higher timeframes, all requested values remain offset to exclude the developing candle; the slope lookback counts bias candles, not chart candles. When the bias timeframe equals the standard chart timeframe, the newly closed chart candle replaces the requested values at confirmation (close, EMA, earlier EMA, and close timestamp). While that candle develops, the preceding confirmed values remain in use. This lets the pressure strategy read the bias change on its crossover candle before entering at the next open, while keeping the table and strategy export consistent. The bias display remains independent of delta-zone period and existing signals/alerts. Reference: [TradingView higher-timeframe requests](https://www.tradingview.com/pine-script-docs/concepts/other-timeframes-and-data/).

**Pressure Zones — General → Delta zone period** selects 1, 3, 5, 10, 15 (default), 20, 30, 60, 120, or 240 minutes. The standard chart interval must be at least one minute and divide the chosen period exactly. The setting drives aggregation, completed/live badges, freshness, and the three-zone interpretation. VWAP slope still compares exactly one hour. Missing candles, truncated windows and partial starting history cannot create a complete zone. The VWAP request retains its 5,000-minute budget; older zone VWAP snapshots can remain unavailable.

Completed zone badges show only **Δ and the signed percentage**, without BULLISH/BEARISH DIVERGENCE text. Negative delta with a zone close above its opening price colours the badge green; positive delta with a close below its opening price colours it red. Aligned signs, unchanged price, zero delta and unavailable data use the configured Badge text color. Zone fill still represents delta dominance. Completed badges freeze; LIVE badge colour can change before close. Existing pivot-based CVD swing markers are separate.

Hover text explains the price/delta mismatch. It remains a proxy observation, not proof of passive absorption or a reversal.

Validation: 158 local deterministic/source-contract checks pass, including all selectable periods, missing/truncated windows, strict directional bias comparisons, configurable confirmed-candle offsets, and divergence colours. This adapter is not a Pine compiler; TradingView compilation and visual verification of this revision are pending.

## 15m VWAP Desk — zones and potential trade explanation (2026-11-10)

Pressure Zones now use complete, clock-aligned 15-minute windows instead of an editable chart-candle count. Standard 1m, 3m, 5m and 15m charts are supported. A missing candle or partial initial window is discarded; windows are never stitched across gaps. Native footprint classification remains chart-feed dependent, so identical clock boundaries do not guarantee identical delta estimates on different chart timeframes.

**Visible 15-minute zones** defaults to **5**, editable from 1 to 50, and controls both boxes and badges. Originally each completed badge showed delta percentage and frozen VWAP bias; the newer price–delta divergence badges above supersede that label format. The raw delta and detailed context remain on hover. Badges default to normal-sized bold white text on a solid dark background, alternating above and below the windows. Text colour, background, size, position, tick offset and ATR spacing are editable. Extreme chart zoom can still make adjacent badges overlap. The optional developing zone is explicitly labelled LIVE and never contributes to the explanation.

Session VWAP is independently calculated from 1m HLC3 × volume / volume, reset using the configured Profile session and timezone. The price-only request does not duplicate the native footprint request and works with either profile-engine setting. The last source minute must close exactly at the 15m window boundary. The bias compares that window's closing price with VWAP and VWAP's change over exactly one hour in the same session. Above + rising is bullish; below + falling is bearish; other combinations are mixed. The editable flat tolerance defaults to two minimum ticks. WAIT means unavailable/warming up, not neutral. An unobserved session boundary or missing volume on a reported minute invalidates VWAP until the next complete session; zero volume does not invalidate it. The opening is observed when available candles cross the configured boundary, including markets without a print at the exact opening minute. Absent timestamps may represent no trades/quotes and are not assigned invented volume; the one-hour comparison still requires exact endpoint alignment. Data-provider omissions cannot be distinguished from no-quote intervals. Closed snapshots do not change with subsequent live candles (feed revisions after reload remain possible).

The additional VWAP request is bounded to the latest 5,000 source minutes to avoid rebuilding months of unused VWAP history. This covers current-session analysis and up to 50 recent zones; earlier historical VWAP snapshots can be unavailable when minute coverage is missing; this does not suppress price–delta divergence badges. It does not shorten the existing profile, footprint, ICT or strategy history.

The Overview removes **Zone response**, **Next observation** and **ICT · closed**. It adds a closed VWAP reading and four visible explanation rows: **Potential trade**, **Why · last 45m**, **Confirmation**, and **Invalidation**. These rows wrap without the old 64-character truncation. Flow Context uses the same new explanation alongside zone delta, cumulative CVD and the last confirmed swing. The superseded per-zone RVOL/location/absorption/disagreement heuristics and their settings have been removed to replace the old interpretation and stay within Pine's compiled-size limit. Candle participation, CVD swing detection, ICT logic, its dedicated checklist view, strategy outputs and alerts are unchanged.

The scenario always uses the latest **three consecutive complete 15m zones in the same configured session**, independently of the display limit. A potential long requires bullish VWAP, at least two zones at or above the dominance threshold, positive latest-zone delta, combined volume-weighted delta at or above that threshold, and positive net price progress across the 45 minutes. Shorts are symmetric. A majority of small windows cannot overrule an opposing larger-volume window. Conflicting pressure or flat/misaligned VWAP produces **No clear setup**; missing coverage, stale zones and warm-up produce a waiting explanation. Directional scenarios describe a VWAP pullback/rejection and a subsequent structure break to watch, with cancellation on an opposing 15m close through VWAP. This does not detect that entry confirmation, submit an order, establish an SL/TP or claim predictive performance.

Validation: **148 indicator checks and 12 CVD strategy checks pass** locally. Twelve new checks execute the production window-step, accumulation block, VWAP-accumulation, VWAP-bias and scenario-bias helpers through the existing limited Python adapter, or verify their wiring. They cover clock grouping on four chart timeframes, partial/gapped windows, weighting, zero/missing volume, session resets, direction symmetry, conflicting pressure and required price progress. Twenty-four obsolete tests for the replaced zone interpretation were removed; its two cumulative-CVD tests remain. The 14 alert definitions and 9 strategy bridge plots match the pre-change source exactly.

TradingView compiled and saved this source in the existing private **Devtrader Order Flow & Volume Profile 3** script, and updated the existing GER40FT 1m chart instance. The compiled-size limit is satisfied. Visual verification confirmed five legible alternating delta/VWAP badges, valid session VWAP readings, all four wrapped explanation rows, and replacement of the oldest badge when the next 15m window completed. The editable display limit was verified at 5; the developing-zone display was turned off on this layout. This is live 1m chart verification, not a replay test or an exhaustive visual check on every supported timeframe. The earlier runtime timeout was resolved by bounding the additional VWAP request to 5,000 source minutes.

## Compact Desk 2 — one table and explicit pressure horizons (2026-11-10)

**Settings → Inputs → 0A · Compact table & readability → Table view** now defaults to **Overview**. It combines the last closed candle, live session/day delta, prior-day delta, last completed zone, next observation, auction location, ICT assessment and data quality. Two columns use an explicit chart-width budget (30% by default, adjustable 20–60%); long text is abbreviated with the full reading on hover. Main position supports all nine anchors, with tiny/small/normal text. Candle, zone and ICT observations are closed snapshots; session/day totals and auction location continue to update live. Their timestamps and volume details are in the corresponding tooltips, in the selected session timezone.

Choose **Pressure**, **Flow Context**, **ICT checklist**, or **Profile audit** to replace the overview with a focused detail view at the same position. **Separate tables** restores the independent switches and positions in group 0B; **Hidden** hides every table. These display modes do not disable calculations, zones or alerts. The pressure, context, checklist and audit tables share the bounded two-column renderer, including in Separate tables mode. The old badge and candle legend are only created in Separate tables mode, preventing duplication in the default view.

Session pressure accumulates only within **Profile / pressure session**, and resets at that window's opening. Calendar-day pressure accumulates all available chart bars and resets at local midnight in **Session timezone**. A `0000-0000` session has the same boundaries as the calendar day, so equal totals are expected. The display combines those two rows as **Session = Day** only when their actual anchors match and the session is midnight-to-midnight; coincidentally equal numbers from different windows are not merged. A custom session can still match the day if no extra volume traded outside it. Change the configured window only if that is the auction intended for the profile and existing ICT session logic.

The pressure day's midnight is now an explicit timezone-aware calendar timestamp. This does not change the separate profile reset or the exchange **Trading-day CVD** used by Pressure Zones. Opening-history coverage is tracked and partial periods are labelled; no missing volume is invented. A genuinely empty day clears the prior-day totals, preventing an older day's numbers from being shown under the wrong date.

Validation: 160 local indicator checks and 12 strategy checks pass. Nine new checks execute the production pressure accumulation/reset block or boundary helpers: matching 24-hour horizons, custom sessions, overnight midnight, session-only reset, missing data, empty prior day, partial first history, duplicate-row eligibility, and DST/year boundaries. The 218 existing input IDs retain their order; four display inputs are appended. ICT assessments, all alert definitions and strategy exports are unchanged. Compiled-size refactoring consolidates row rendering, profile drawing, and profile publication call sites. A deterministic comparison against the previous minute-ingestion helper passed 34,599 per-minute checks across session-only/daily/weekly resets, gaps, missing/zero volume and varied prices; every profile state field and volume-map entry matched. The subsequent CE10117 fix centralizes table allocation, informational label construction, prior-value line/label updates, and horizon-stat formatting. Static row names are split from one string, and repeated hover explanations are shorter while numerical fields remain. Calculation blocks, input definitions, ICT assessments, strategy exports and alert definitions are preserved. The two existing checklist-label contract checks now read the new equivalent string-list representation. TradingView compiled and saved Compact Desk 2 successfully as private script **Devtrader Order Flow & Volume Profile 3**, revision **15**, at 17:12 on 2026-11-10 (chart UTC+2). CE10117 is resolved; the pre-existing `second` helper-argument shadowing warning remains. The existing GER40FT 1m instance renders one bounded Overview panel at top right, with Session = Day merged, numerical rows and hover details visible. Settings show Overview and Top right. This verifies the default page and current chart, not every alternate view or anchor. TradingView does not report the exact token count for a successful compilation.

## Table Layout 1 — independent table controls (2026-11-10)

Open **Settings → Inputs → 0B · Table layout**. All six tables have an independent visibility checkbox and the same nine chart positions: top/middle/bottom × left/center/right. Position choices are respected directly; the checklist no longer moves automatically when its position matches the dashboard.

| Table | Default position | Default visibility |
| --- | --- | --- |
| Data quality | Top center | Show |
| ICT checklist | Bottom right | Show, when ICT engine is enabled |
| Pressure legend / last closed candle | Bottom center | Show |
| Pressure dashboard | Top right | Hidden |
| Profile audit | Bottom left | Hidden |
| Flow Context | Middle left | Show, when Pressure Zones is enabled |

Data quality and the pressure legend are separate tables now. They retain the existing shared text-size setting. Hiding a table affects its display only; calculations, zones, strategy outputs and alerts retain their existing controls. **Enable ICT engine** is the previous engine switch; use the checklist visibility checkbox to hide the table without stopping that engine. Flow Context still requires **Enable Pressure Zones**.

Use a different position for each visible table: TradingView supports one table per anchor per script. Hidden tables are not created, so they cannot replace a visible table at the same anchor. These are fixed chart anchors, not free pixel positioning or draggable panels. Existing input declaration order is preserved, with three new inputs appended; check saved layout preferences after upgrading because controls have been regrouped.

Validation: all 151 indicator checks and 12 strategy checks pass. TradingView compiled and saved this source as private script **Devtrader Order Flow & Volume Profile 3**, revision **8**, and updated the existing GER40FT 1m chart instance. The token limit is satisfied; only the pre-existing `second` helper-argument shadowing warning remains. Settings show all six visibility/position pairs and all nine position choices. On-chart verification moved Flow Context to Top right while the dashboard was hidden, then hid the ICT checklist independently. Original display preferences were restored and verified (Flow Context at Middle left, checklist at Bottom right). This is representative UI coverage, not an exhaustive check of every table/position combination.

## Pressure Context 1 — completed zone interpretation (2026-11-10)

Pressure boxes now have a separate price-response interpretation and a compact **FLOW CONTEXT** panel. The fill still represents the sign of native classified delta, using the existing dominance threshold and user colours. It does not encode a trade direction or independently qualified signal. The existing ICT entry logic, confirmed pivot calculations, strategy bridge outputs and alerts are unchanged.

The default label shows **Zone Δ%** and its interpretation on the latest three completed boxes. Raw zone delta and cumulative CVD remain optional. Cumulative readings are explicitly named **Trading-day CVD** or **Session CVD**; zone delta equals the CVD change across the same uninterrupted reset period and is not a separate confirmation. The panel snapshots the last completed group and identifies its closing time. The optional developing box shows `N/X · live` or `N/X · partial`, without a completed-zone interpretation or RVOL comparison.

| Control | Default / behaviour |
| --- | --- |
| Pressure Zones — Labels → Show zone interpretation | On; historical label count defaults to 3 |
| Pressure Zones — Interpretation → Show compact context panel | On, middle left to keep the right-side profile clear; middle right is also available |
| Zone volume comparison | Auto: full matching prior-session windows first, previous completed zones second; chosen source and sample count are shown |
| Recent baseline zones / Minimum recent samples | Last 20 groups, at least 5 valid groups; missing groups occupy a history slot, explicit zero is a valid observation |
| Meaningful zone RVOL | 1.2×, editable |
| Minimum net move / zone range | 0.35, editable |
| Minimum net move / starting ATR | 0.5, with a two-tick floor; uses ATR known before the zone |
| Close near edge fraction | 0.30: upper or lower 30% of the zone |
| Location tolerance / starting ATR | 0.25, with a one-tick floor |
| CVD trend completed zones | 3; independent of how many boxes remain visible |
| Pressure Zones — Divergence → Mark swing confirmation time | On; at most 3 extra labels on actual confirmation bars, also respecting Show CVD divergence |

The possible readings are buy/sell progress, buy/sell pressure with limited or opposing price progress, possible buyer/seller absorption, balanced pressure, low participation, or unavailable data/baseline. Progress requires directional net movement, minimum size, and a close near the appropriate edge. Possible absorption additionally requires meaningful participation and a rejected known value edge, session extreme or registered liquidity sweep. Testing both edges cannot produce a directional absorption label. These configurable thresholds are research defaults, not calibrated win probabilities.

POC, VAH/VAL and observed session extremes are frozen from the preceding bar when a group begins. They are not recalculated after the group to manufacture a rejection. Cross-session groups cannot reuse the old session's profile references. The location description therefore refers to the **starting** profile, which can differ from the live profile drawn at the right edge of the chart. Registered liquidity sweeps reuse the existing enabled liquidity sources; this module cannot read levels drawn by another indicator.

Same-time RVOL reuses the existing native session-volume ring and its prior-session/minimum-sample settings. A sample is accepted only when every candle of the corresponding prior-session window is available; it never stitches partially covered sessions together. The current session is excluded. The current group is added to the recent baseline only after assessment. Time comparisons are unavailable for seconds charts, gaps, session straddles, or insufficient native history; Auto explicitly falls back to recent native groups. Main `LTF Estimate` mode may lack same-time native history, but pressure zones never substitute estimated volume for native data. Initial baseline warm-up is displayed rather than fabricated.

Adjacent-zone price/CVD comparisons now use CVD at the **close of the candle that made the high/low**, not at the group's end. Equal repeated extremes retain the first occurrence. These labels say **zone disagreement**, not confirmed swing divergence; they are not CVD sampled at the exact tick of the price extreme. Both directions can disagree in an outside zone. Reset crossings, gaps between groups, missing CVD, and incomplete coverage disable comparisons. A missing footprint invalidates cumulative CVD until the next observed reset; a later complete group's local delta can still be available independently.

The new swing labels show the actual recognition bar and the tooltip gives the pivot time and delay. They report raw confirmed swing evidence with clean native session data, independently of legacy marker cooldown, so they need not match a suppressed strategy event. Existing backdated pivot circles and strategy exports keep their original behaviour. The panel calls this a **Last swing event**, not an active entry. All new interpretations use closed data; vendor revisions after reload can still alter historical footprint classifications.

Compiled-size refactor: pressure, context and ICT tables now render their existing rows and cells through bounded loops. Chart tooltip explanations are more concise; their numerical fields remain available. All input declarations, 14 alert definitions and 9 strategy bridge plots retain their previous definitions. No signal calculations or thresholds changed in this size reduction. Settings-tooltip shortening did not reduce the compiler count, so the full input help was retained.

Validation: 151 local indicator checks pass, including 26 new checks executing production scalar/array helpers through the existing Python adapter. The separate CVD strategy suite also passes all 12 checks. Coverage includes directional symmetry, participation and location gates, missing versus zero volume, complete matching-window baselines, current-session exclusion, CVD gap propagation, ambiguous disagreements, and bounded history/drawings. Existing saved chart inputs can retain their old switches; enable the new interpretation and panel controls explicitly if needed.

TradingView compiler validation: the final source compiled and saved on 2026-11-10 as private script **Devtrader Order Flow & Volume Profile 3**, revision **6**. The previous 103,508-token error is resolved. Only the pre-existing `second` helper-argument shadowing warning remains; TradingView does not expose the successful build's exact token count. The new revision is saved in Pine Editor and was not added as another chart instance. Native-feed replay, runtime behaviour and visual layout of this revision have not been verified by this compiler check.

## Session Profile 4 — timeframe audit (2026-11-02)

### Root cause and chosen correction

The earlier session profile aggregated **chart-bar** native footprint rows. Auto tuning also changed footprint ticks between 1m and 5m, and Adaptive profile resolution froze **chart ATR** at each reset. Therefore equal session hours did not imply equal histograms or POC/VAH/VAL. Calendar Daily also splits an overnight session at midnight; it is not synonymous with one complete configured session.

**Session profile engine = Fixed 1m estimate** is the new default. It processes closed standard 1-minute OHLCV in timestamp order via `request.security_lower_tf`, using an independent fixed tick grid (default 100 minimum ticks). Chart ATR, automatic candle presets and native chart-footprint row size cannot change that grid. Each minute's volume is allocated uniformly over its high/low range; a flat range is allocated to one row. Close >= open assigns up volume; close < open assigns down volume. These are estimated classifications, not observed bid/ask executions. Native candle pressure, stacks and ICT displacement evidence retain their existing engine.

TradingView permits only one unique native footprint request per script, including requests cloned through `request.security`. Keeping both a native chart footprint and a second native 1m footprint is therefore not supported. The independent estimated session engine is an explicit compromise, not a claim of exchange-level precision. **Legacy chart footprint** remains selectable and is labelled chart-timeframe-dependent.

### What should match

For the same symbol/feed, session, timezone, reset mode, fixed row ticks, VA percentage, available minute history and closed source timestamp, fixed-engine POC/VAH/VAL and totals should match on supported **standard time-based intraday charts >= 1 minute**. Completed prior profiles freeze. Developing profiles update when source minutes close, so compare at the same cutoff; a live current 1m candle is not included. Seconds, daily/weekly and nonstandard charts explicitly expose an unsupported fixed-profile status rather than silently switching calculation resolution. History/feed revisions can still change results after reload.

`Session only` is the new default reset, tied to the configured session opening in the selected timezone. Existing saved chart inputs may retain `Daily`; set `Session only` explicitly for one profile per configured session. Weekly/Monthly remain intentional composite modes. One configured window produces one profile; this does not create three simultaneous Asia/London/NY profiles. The default 0000–0000 UTC means a full UTC-day session. For a cash-opening Initial Balance, change the session to that auction's hours and timezone.

Source-minute boundaries allow e.g. 09:32–16:02 sessions on 5m charts without including the rest of a straddling chart candle. Calendar timestamps handle overnight sessions and DST. The first observed profile is conservative/partial. Missing source arrays on a closed traded chart bar, missing volume, and row-cap failures are surfaced; a partial prior profile cannot pass the prior-value context gate. Zero volume is distinct from missing volume. “Complete” means observed source coverage, not a guarantee against vendor omissions.

A complete fixed 1m estimate may supply prior-value **location context**. It never satisfies the native order-flow evidence requirements by itself. Both prior labels and the data badge identify the estimated profile.

### Exact statistical convention

The retained custom VA method starts at the maximum-total-volume row, choosing the POC nearest the volume-weighted bin mean when tied (lower row on an exact distance tie). It expands toward the larger next occupied row until the target percentage is met or exceeded; equal candidates add upper first and then lower if still needed. VAH/VAL are the outside edges of the included bins, POC is its bin center. The last included row may overshoot 70%. This is **not an exact clone** of TradingView's currently documented stop-before-exceeding VA method. Sparse price gaps, allocation method, grid origin and tie conventions can also cause differences from built-in SVP or another platform. No exact match to those products is claimed.

### Controls and additional references

- Group 2: **Session profile engine**, **Fixed profile row size (ticks)** and **Show profile audit table**. The audit lists current/prior POC/VAH/VAL, minute counts, volume, grid size, last source time and coverage.
- Group 8: independent **Show BUY IMB labels** and **Show SELL IMB labels**. These hide only the source-candle text tags; the price bands, analytical stack registry, repeat suppression and alerts retain their own controls. **Show imbalance zones** still hides the drawings as a group.
- Group 8: optional **session VWAP reference**, calculated from closed 1m HLC3 × volume / volume, reset at the configured session opening. It is distinct from the existing binned profile mean.
- Group 8: optional **configured session open**, distinct from the separately configured calendar daily open.
- Group 8: optional **completed Initial Balance H/L**, first 60 minutes by default, configurable 1–240. The bounds freeze after the window ends and are shown only with observed opening coverage. Lines are current references, not retroactively drawn historical breakout signals.

Additional levels are optional and off by default to avoid adding clutter. They provide auction context; no predictive edge or win-rate improvement has been established.

### Validation

Local suite: **125 checks pass**, including execution of production profile allocation/statistics and fixed-minute state helpers through the explicitly limited Python adapter. Added checks cover independent minute grouping into 1m/5m/15m/1h, conservation and hand-computed POC/VA edges, non-aligned session boundaries, duplicate minute rejection, realtime rollback replay, prior snapshot freezing, missing vs zero volume, VWAP/IB and overnight calendar reset behavior. This adapter is not a Pine compiler or a vendor-feed test.

**TradingView verified:** compiled and saved the main indicator as private script revision 17 on 2026-11-02. Initial compilation exposed the main-body size limit; moving the existing profile histogram/auction-marker rendering and the new reference rendering into functions resolved it. The chart runs without a compiler/runtime error. The remaining compiler warning is the pre-existing helper argument named `second` shadowing the built-in variable.

On VANTAGE:GER40FT, compared 1m and 5m at the same source cutoff **2026-11-02 08:25 UTC** (10:25 Bucharest), full-day UTC session, Session only reset, 1.00-price-unit grid, 70% VA target:

| Metric | 1m chart | 5m chart |
|---|---:|---:|
| Current POC | 25,927.00 | 25,927.00 |
| Current VAH | 25,942.50 | 25,942.50 |
| Current VAL | 25,857.50 | 25,857.50 |
| Prior POC | 25,990.00 | 25,990.00 |
| Prior VAH | 26,092.50 | 26,092.50 |
| Prior VAL | 25,872.50 | 25,872.50 |
| Current / prior minute samples | 431 / 1,185 | 431 / 1,185 |
| Current / prior source volume | 16,269 / 95,874 | 16,269 / 95,874 |

This establishes cross-timeframe equality for that loaded dataset/configuration, not accuracy against exchange tick data or every timeframe/session. Both profiles reported observed source coverage. Developing levels subsequently moved as new source minutes closed, as expected.

Verified both new label switches can be toggled off, with SELL IMB text disappearing while bands remain; turning them back on restores the original label preference. Enabled the optional references and observed session VWAP (25,914.41 at a later minute) and session open (25,928.75). The default midnight first-hour IB had no eligible source minutes on this feed, so no IB levels were fabricated; IB freeze behavior is covered locally. Restored 1m and original display choices: buy/sell labels on, new references and temporary audit table off. The fixed 1m engine and Session only reset remain active.

### Primary references consulted

- TradingView volume-profile concepts, source volume types and VA algorithm: https://www.tradingview.com/support/solutions/43000502040-volume-profile-indicators-basic-concepts/
- TradingView Session Volume Profile calculation timeframes: https://www.tradingview.com/support/solutions/43000703072-session-volume-profile/
- Pine other-timeframe data, intrabar limits and native-footprint request constraint: https://www.tradingview.com/pine-script-docs/concepts/other-timeframes-and-data/
- Session VWAP formula: https://www.tradingview.com/support/solutions/43000502018-volume-weighted-average-price-vwap/
- TPO Initial Balance definition: https://www.tradingview.com/support/solutions/43000713306-time-price-opportunity-tpo-indicator/

## Pressure UI 2 — editable candles and clean imbalance display

Implemented locally on 2026-10-30; TradingView compilation and desktop inspection are still pending because no desktop-control tool is available. The user's latest settings screenshot includes the previous At source candle implementation, but does not establish that UI 2 is installed. The new badge reads **Pressure UI 2**. **114 local tests pass**; the regenerated Pine QA harness has **35 assertions**, pending execution in TradingView.

In **4 · Pressure candles → Candle colouring**, select:

- **Pressure body:** separate editable buy, sell and neutral body colours. Wick/border can match pressure or use its own colour. Strong/directional/weak/neutral transparency defaults are now **0 / 10 / 35 / 55**, replacing the faint 5 / 30 / 80 / 85 values. Zero is opaque. Explicit transparency inputs override body colour-picker alpha. Changing opacity does not change the numerical qualification grade.
- **Original layout:** both replacement candle plots return `na`, and `barcolor()` returns `na`. The script does not reconstruct the layout colours: it leaves the chart's original candles intact. Other indicators may still colour or cover them. The pressure readout remains available.
- **Legacy delta fill:** retains the earlier optional gauge display.

Candle colours are now independent of the profile/zone palette. The legend no longer assumes that the user chose green/red/grey. Open, missing or estimated pressure-body candles use the selected neutral colour. Disabling Show delta candles also preserves original layout candles.

In **8 · Auction references & imbalance zones**, enable **Show imbalance zones** (it is off in the user's latest screenshot), then choose **Imbalance density = Clean** and **Maximum visible imbalance marks = 4**. These display settings apply even in Full diagnostics. Clean additionally requires the candle to meet the existing timeframe RVOL participation threshold. Missing participation baseline does not qualify for display.

Nearby same-side repetitions within ten bars of the representative's last repeat are counted instead of drawn again. Nearby means at least 50% overlap of the smaller band, or a gap no greater than 0.25 ATR. The first mark gains “+N nearby repeats”; its source candle, price band, volume and lifecycle do not change. This is display suppression, not a combined-volume calculation. It does not imply that the first band contains all subsequent prints. Opposite-side stacks are never combined; distant bands remain separate. Invalid/expired marks disappear by default, with a switch to retain them. Extended zones retains lifecycle text and adds repeat counts when zone text is enabled.

**All qualifying stacks** bypasses the additional display-participation and repetition filters, while still respecting the visible limit and inactive-mark switch. It is useful for comparing the cleaned display against raw stack observations. Repeated native imbalance on consecutive candles is not necessarily a detection error; each candle is a new observation. It should not automatically be interpreted as multiple independent liquidity zones or confirmations.

The display registry is separate from the analytical registry. Hidden repeats, low-participation display omissions and display-cap evictions do not remove raw FVG-middle-candle stacks or change their freshness. **Analytical imbalance history (stacks)** replaces the ambiguous old “Maximum retained imbalance zones” label; it controls the existing analytical cap, not visible clutter. Native ratio/row/share thresholds are unchanged.

Local validation covers custom opacity in both directions, Original layout rendering gates, nearby/overlap thresholds, opposite-side and distant stacks, age boundaries, lifecycle transitions and display eviction preserving analytical metadata. No new plot calls or footprint requests were added. Pending live verification: compile main and QA scripts; compare Clean vs All qualifying stacks with the same chart data; inspect 1m/5m, light/dark themes, original-layout preservation, custom colour contrast and other-indicator overlap. Local tests cannot establish native-feed accuracy or screen-level spacing.

## Pressure UI 1 — original implementation notes (superseded defaults above)

At initial implementation, **100 local tests** passed and the generated harness contained **27 assertions**. The original build identifier was **Pressure UI 1**. These notes describe that version; the UI 2 section above defines current settings and validation status. Local checks establish rule behaviour, not feed accuracy, profitability or rendering quality.

### Reading the new defaults

| Display | Meaning |
|---|---|
| Green candle body | Positive whole-candle classified delta. Stronger opacity requires directional delta plus sufficient relative volume. It does not mean the candle closed higher. |
| Red candle body | Negative whole-candle classified delta, using the same thresholds. It does not mean the candle closed lower. |
| Pale green/red | A weak or unqualified directional bias, including insufficient or unavailable RVOL. |
| Grey | Neutral delta, an open candle, estimated/missing/inconsistent flow, or a nonstandard chart. The readout distinguishes these cases. |
| BUY IMB / SELL IMB | A short band at the actual native stacked-imbalance price range on its originating candle. The label gives the actual selected run's row count; hover gives prices, threshold and volume share. |
| Possible accumulation | Compact range with repeated seller-absorption evidence near the lower edge and price recovering into the upper half. |
| Possible distribution | Compact range with repeated buyer-absorption evidence near the upper edge and price recovering into the lower half. |

The old delta segment's vertical height was a normalized gauge of **whole-candle** delta, not the location of executions. **Candle colouring = Pressure body** now fills the actual OHLC body; only the footprint imbalance bands make a price-location claim. **Legacy delta fill** is optional and explicitly identified as a gauge. Its inputs are disabled in Pressure body mode. A doji retains its real geometry; the script does not manufacture a body.

Pressure grades use `100 × (buy − sell) / total`. Before assigning a native pressure hue, the script checks nonnegative buy/sell volume, positive total, `buy + sell ≈ total` and `buy − sell ≈ delta` with a small rounding tolerance. The default neutral band is 5%. Directional colouring requires at least 15% absolute delta and the existing timeframe RVOL threshold; the strongest colour also requires the timeframe's extreme-delta threshold. The hue is never derived from `close > open`. The open candle stays grey until its close; the panel explicitly snapshots the last closed candle. Pale colour is **not** an aggression confirmation.

The readout adds delta, RVOL, price/pressure disagreement, possible absorption and a colour legend. Hover includes classified buy/sell/total volume, feed volume type, imbalance counts and active thresholds. The displayed time is the closed candle's **opening time** in the configured session timezone. This panel shares the data badge's Top center / Bottom center position and text-size controls.

TradingView's native footprint categorizes volume using intrabar price movement. It does **not** provide an exchange aggressor flag or verified passive fills. Therefore neither green/red pressure nor absorption proves which orders crossed the spread, and a broker CFD feed is not the consolidated underlying futures market. Historical classifications can also change after reload as intrabar coverage changes. Official definition: https://www.tradingview.com/pine-script-docs/concepts/other-timeframes-and-data/#requestfootprint

### Imbalance presentation

**Imbalance presentation = At source candle** replaces long projected footprint rectangles with a one-bar price band and explicit BUY/SELL IMB label. Up to four references are retained in Auto outside Full diagnostics. Local labels remain visible in Entry focus because they have their own switch; turn off **Show imbalance zones** to hide them. Duplicate triangle markers are suppressed when these labels are shown. A candle may contain both buy and sell stacks; this is reported without forcing one winner. The displayed run is the existing largest-total-volume qualifying stack, not necessarily the longest run. Stack volume share includes both sides' volume within those rows, not the percentage of aggressive orders.

**Extended zones** restores projection and lifecycle text. Fresh/tested/invalid/expired still update internally for ICT checks in either presentation. Local bands remain historical evidence at their originating prices; an invalid reference does not erase the fact that an imbalance was classified there. ICT FVG boxes and drawings from other indicators are separate. Existing candles drawn by other indicators may obscure this overlay; that must be checked visually in TradingView.

### Phase rules and limits

Default rolling windows: 30 bars on seconds charts, 20 on 1m, 12 above 1m through 5m, and 10 on higher intraday timeframes; Manual allows 6–100. Phase detection requires standard intraday candles, a fully native and aligned window within one configured session, width no greater than 3 ATR, net close-to-close progress divided by travelled close-to-close distance no greater than 0.30, and aggregate volume at least the sum of the prior-bar RVOL baselines.

At least two absorption-like candles must occur within the relevant outer quarter of the range, with **none at the opposite edge**. Absorption uses the existing extreme-delta and participation thresholds plus an opposing candle close near its high/low. Accumulation needs the current close in the upper half; distribution needs the lower half. Two consecutive closed windows must agree. This deliberately conservative definition may produce few labels; it has not been optimized or validated as a Wyckoff model.

The labelled range begins on the **recognition candle**, never at the start of the earlier evidence window. Its price boundaries freeze. A subsequent close outside reports “Range broke up/down” and whether that supports or contradicts the hypothesis. Missing native data terminates it as “Data interrupted”; a session reset or age beyond three window lengths expires it. A full window must elapse after termination before another range can form. Three phase ranges are retained by default (maximum six). These annotations do not add an ICT entry filter or place orders.

### Validation still required on TradingView

Compile the updated main script and run `qa-volume-profile-lifecycle.pine` (expected **27** passed assertions). Then inspect 1m and 5m standard GER40FT candles: compare selected native footprint totals and delta against body hue, check rising negative-delta and falling positive-delta candles, confirm grey realtime/fallback/missing-data cases, and inspect both light/dark themes and normal zoom. Replay a recognized phase through a breakout, data interruption and session reset. Compare the source-candle and extended imbalance settings. Verify the pressure panel and labels do not overlap the other active indicators. No such visual or feed verification is claimed by the local tests.

## Internal and session liquidity expansion — local implementation, chart verification pending

The 2026-10-30 multi-source changes below are implemented locally and pass **80 checks**. They have **not** been compiled or loaded in TradingView: desktop control was unavailable during this extension. The last verified live TradingView version remains revision 6 from the earlier step-by-step UI change. A screenshot of the chart does not establish that this new source is installed.

The new default **Reversal sweep reference = Combined liquidity** monitors the following enabled sources concurrently:

| Source | Default | Availability / interpretation |
|---|---|---|
| Previous configured session H/L | On | Completed, observed and aligned profile-session ranges; old unraided levels retained for three elapsed days. |
| Asia range H/L | On | Completed 00:00–08:00 UTC range. |
| London range H/L | On | Completed 08:00–12:00 Europe/London range. |
| New York range H/L | On | Completed 09:30–16:00 America/New_York range. |
| Confirmed swing H/L | On | Chart-timeframe pivots, usable only after their confirmation bar; cleared at the configured trading-session reset. |
| EQH / EQL | On | Two consecutive confirmed pivots within max(2 ticks, 0.05 × ATR at the second pivot), at least three bars apart, with no intervening excursion beyond the outer edge. Uses the higher high / lower low as the pool edge. |
| Daily open | Context only | Calendar midnight in America/New_York, using the first observed chart-bar open after the boundary. Displays above / below / at, price and actual opening-bar time. Optional Reclaim trigger enables one raid from each side per day. |

Session hours/timezones, source switches, equal-level tolerance/separation, lifetimes and daily-open role/timezone are editable in **7A · Liquidity sources & daily open**. These windows are explicit research definitions, not inferred exchange sessions. Internal/external liquidity depends on the dealing range being analyzed; this indicator names source provenance rather than claiming universal classifications. Daily open is a reference, not proof of resting stops.

Each level must be known before its sweep candle. A low raid requires the prior close at/above the level, penetration below it, and a confirmed close back above; highs are symmetric. Default qualifying penetration is one tick. Any penetration consumes the level, even if too shallow for the configured trigger or without a reclaim. Consumed levels cannot trigger later. A candle raiding both sides does not choose a direction. If several same-side levels qualify, the closest to the previous close is selected; exact-price ties favor EQ, named session, prior configured session, swing, then daily open. The checklist records the selected name/price and count of additional swept levels. This is a deterministic selection policy, not a claim that one source is more profitable.

Completed session levels are published when the range closes and monitored outside the entry session too. An overnight raid therefore consumes the level before the next trading window. Incomplete or boundary-straddling ranges are excluded. Coverage is relative to available chart bars, not a guarantee about vendor completeness. The level registry is capped at 80 references. Internal levels expire after 250 actual chart bars by default (and at a configured-session reset); completed-session levels expire after three elapsed 24-hour days. Daily-open references reset at local midnight and remain unavailable if opening history is missing or a chart candle straddles that boundary.

**Location context** replaces the blanket prior-value gate for local sources. With **By liquidity source** selected, a previous configured-session sweep retains the prior-value reclaim rule. A local-session, swing, EQ or daily-open setup requires the planned FVG entry in discount for longs / premium for shorts of the frozen sweep-extreme-to-opposing-structure range. Its midpoint and the entry are printed in the reason. **Prior value for every sweep** restores the strict prior-value rule across sources. Continuation retains its original prior-value acceptance rule.

**Nearest opposing liquidity** is the new target default: choose the closest enabled, unraided opposing high/low beyond the whole FVG confirmation candle. Daily open is excluded from target selection. The engine does not skip a nearby target to improve R; missing targets remain unavailable. The target name and price freeze at formation. **Previous session extreme** retains the previous target model. Both location and target changes are strategy hypotheses requiring comparison with the old configuration; the added sources do not by themselves prove better entries.

The checklist shows the actual sweep source and price, location rule and boundary, target name/price/R, and a separate daily-open context row. Detailed mode also reports range coverage. Source identity is frozen at the structure break and then copied into the candidate, label tooltip, alert detail and historical result so a later sweep cannot relabel an older setup. No extra liquidity lines are drawn by default.

Existing TradingView instances may preserve **Previous session** from the older input. After updating, explicitly select **Combined liquidity**, **By liquidity source**, and **Nearest opposing liquidity** to use the expanded defaults. These changes do not alter the session definitions in other indicators on the layout.

Pending TradingView verification: compile the main script and regenerated QA indicator (15 deterministic lifecycle/liquidity assertions), inspect the named references on 1m and 5m, verify daily-open Context only versus Reclaim trigger, confirm overnight consumption and incomplete-range exclusions in replay, then restore the chosen chart configuration. The local adapter executes production scalar/collection helpers but cannot substitute for the Pine compiler, footprint feed or rendering checks.

## Automatic timeframe presets and chart density

The defaults are now **Auto by timeframe** and **Entry focus**. Effective thresholds change when the chart timeframe changes. Pine requires constant input defaults, so the numeric input boxes cannot themselves show a different default per timeframe: auto-managed inputs are disabled while Auto is selected. The checklist header tooltip lists the effective settings; choose **Manual** to use the numerical inputs instead.

| Chart timeframe | Minimum RVOL | Extreme delta | Stack rows / ratio | Swing strength | Displacement body / prior ATR | FVG expiry |
|---|---:|---:|---:|---:|---:|---:|
| Seconds | 2.0× | 50% | 5 / 400% | 8 | 1.2 | 60 bars |
| 1 minute | 1.6× | 45% | 4 / 400% | 5 | 1.0 | 15 bars |
| Above 1 through 5 minutes | 1.4× | 40% | 3 / 350% | 4 | 0.9 | 6 bars |
| Above 5 through 15 minutes | 1.3× | 35% | 3 / 300% | 3 | 0.8 | 4 bars |
| Above 15 through 60 minutes | 1.2× | 30% | 3 / 300% | 3 | 0.8 | 3 bars |
| Above 1 hour | 1.2× | 30% | 3 / 300% | 3 | 0.8 | 3 bars |

These are conservative engineering presets, **not empirically optimal trading settings**. Daily and higher charts still cannot qualify ICT entries; the existing intraday data gate remains. Session/timezone, setup type, execution mode, entry depth, stop buffer, risk/reward and filter-enable choices are not changed by a timeframe switch.

Auto also varies stack volume share, divergence pivot strength, break/sweep age and minimum FVG size relative to ATR. Native row size uses the chosen instrument-specific base ticks multiplied by 1/1/2/3/4/6 across the six bands, capped at 100,000 ticks. It stays constant within a chart run, as the footprint API requires. The actual row height and thresholds are visible in the header tooltip. Changing row size changes the underlying footprint aggregation, not merely its appearance.

- **Entry focus:** show only qualified ICT labels, retaining eight by default. Do not draw raw absorption/imbalance/divergence markers or per-candle POCs/value areas. Draw the current eligible FVG and its supporting imbalance; hide failed-candidate boxes. Rejection/invalidation reasons remain in the checklist. An eligible confirmed-retest setup can display its FVG while still waiting for the reaction, without an entry label.
- **Context + entries:** add context markers over the last 150 bars. Use a per-direction cooldown of approximately ten minutes, bounded to 2–100 chart bars. Require a new episode of absorption/stack/extreme delta, and prioritize absorption over stacked imbalance over divergence on the same side. Per-candle auction levels are limited to the recent-POC window. Auto retains at most four imbalance zones.
- **Full diagnostics:** restore raw context episodes, all lifecycle labels (up to 80), the manual zone-history limit and full context history. Automatic thresholds still apply unless Parameter mode is also set to Manual.

The context cooldown never blocks the ICT candidate engine. It does affect the corresponding context event alerts; their timings can differ from the earlier version. ICT dynamic alerts default to **Qualified entries**; **All state changes** is optional. Alerts still require the explicit enable switch and a TradingView alert to be created. Auto always confirms events at candle close.

To adopt these settings in an existing TradingView instance, update its code and select Auto by timeframe / Entry focus. Existing saved input values may be retained. The desktop snapshot showed two Devtrader Order Flow instances (one hidden); check that the updated instance is the one being displayed. Other indicators' markers are outside this script's control.

## Starting configuration

1. Use standard intraday candles with **Native Footprint**. TradingView Premium/Ultimate is still required because this script contains a footprint request, even when LTF Estimate is selected.
2. Set the profile session and timezone to the actual auction being studied. For example, a custom daytime session must begin and end on chart-bar boundaries. Use IANA regional timezones for local market sessions so daylight saving changes are handled locally.
3. For a session-based model, select **Session only** reset. Calendar Daily/Weekly/Monthly profiles remain available and are explicitly different from configured-session extremes and calendar-day pressure.
4. Start with **Reversal** and **Limit at FVG** for pre-entry selection. Choose **Confirmed retest** only if the execution plan really waits for a reaction close.
5. The three proposed filters—source-aware location, displacement participation and fresh imbalance overlap—are independently switchable. A separate target-room filter is enabled by default. Defaults are starting hypotheses, not optimized parameters.
6. The participation default is **Recent bars**, excluding the current bar. **Same session time** is optional and needs the configured minimum number of samples from prior sessions. Minimum samples must not exceed the prior-session lookback. It supports minute-aligned intraday timeframes of one minute or longer; other timeframes show insufficient data when this baseline is required.
7. Enable **ICT state-change alerts**, then create a TradingView alert using **Any alert() function call**, if desired. Alerts are off by default. Recreate TradingView alerts after changing code or inputs because alerts use saved script configurations.

The first loaded profile is conservatively incomplete. Later profiles and session ranges require observed chart history across the configured opening boundary; a candle exactly at the opening timestamp is not required. This accommodates market closures. Completeness is relative to the available chart feed: it cannot prove that a vendor omitted no candles. Misaligned session bars and missing flow on bars with positive or unknown chart volume still block qualification. A zero-volume candle does not contaminate the entire profile. Allow enough history for complete profiles, confirmed swings and volume baselines.

## What a candidate means

The detector uses **chart-timeframe** structure, not an inferred higher-timeframe bias. The default pivot strength is three bars on each side; a pivot is used only after confirmation and never on the bar that first confirms it. Pivot centers from previous sessions are not imported into the current session's structure.

### Reversal

- Raid and reclaim an enabled, previously known liquidity reference as defined in the expansion above.
- A candle sweeping both sides does not arbitrarily select a direction.
- On a later bar, close through the opposing structure level that was known when the sweep occurred. The sweep-to-break age is configurable.
- A subsequent confirmed three-candle FVG must have a directional middle candle. Its body must meet the body/prior-ATR and body/range thresholds. The ATR reference precedes that middle candle.
- The structure break must have occurred no later than the FVG's middle candle, within the configured break-to-FVG age.
- When location filtering is enabled, apply the selected source-aware rule: prior-value reclaim or local range discount/premium. Strict prior value can be selected for every source.

### Continuation

- Require confirmed higher highs and higher lows for longs, or lower highs and lower lows for shorts, within the configured session.
- Close through the latest confirmed swing in that direction.
- Apply the same displacement and FVG timing requirements.
- When the location filter is enabled, require the configured number of consecutive confirmed closes above prior VAH for longs or below prior VAL for shorts. These are fixed completed-profile levels, not moving developing boundaries.

In both modes, native data is required for all three FVG candles. Session data gaps, estimated/mixed session flow, misaligned session boundaries, nonstandard charts and profile overflow block qualification. Absorption, session delta and CVD divergence are supporting information, not additional mandatory entry filters.

## Frozen checklist observations

At FVG confirmation the script records:

- Direction, FVG bounds and confirmation bar.
- Planned limit price at the configured depth into the gap, rounded to the instrument's tick.
- Structural stop: the sweep extreme for reversal, or structural swing for continuation, plus a tick buffer. Broken structure is discarded; the stop is not moved to rescue it.
- The selected nearest opposing unraided level, or the previous configured-session extreme in legacy target mode. Neither model discovers every possible ICT liquidity objective.
- Swept reference name/price, location model, frozen boundary and location result.
- Middle candle RVOL, with its selected baseline excluding the current sample.
- Fresh same-direction native imbalance overlap from the middle candle, when required.
- Available R to the fixed target. Missing, wrong-side or already-reached targets do not qualify when the room filter is enabled. R excludes costs and slippage.

Only the largest qualifying contiguous stack in each direction is retained from each footprint candle. A stack must satisfy the row count and minimum share of the candle's volume. This intentionally bounded selection can omit a smaller stack that would otherwise overlap the FVG.

One candidate is tracked at a time. Only the first qualifying displacement FVG associated with a recorded break is assessed; a failed filter is not repaired retroactively using subsequent price action. New candidates do not replace an active candidate, nor overwrite its terminal transition on the same bar. The terminal result appears in **Last result** on later bars, with its age and reason; the main sequence resumes watching the next opportunity.

## Entry timing and lifecycle

| Status | Meaning |
|---|---|
| WAITING | No complete structural candidate yet, or a prequalified setup is waiting for a retest reaction. |
| CONDITIONS MET | All enabled conditions were met at this confirmed assessment. Limit mode: before a later touch. Retest mode: at the reaction close. |
| FILTERED | A structural candidate failed at least one enabled filter. It will not become qualified after a favorable outcome. |
| INSUFFICIENT DATA | Required native data, completed references, baseline or alignment is unavailable. |
| ENTRY TOUCHED | A later bar traded through a prequalified limit reference. This is not a verified fill or a winning trade. |
| INVALIDATED | The structural stop was breached, the FVG closed through its far edge, or the required supporting imbalance invalidated. |
| EXPIRED | The session ended, the bar-age limit elapsed, a supporting zone expired, or the target was reached before entry assessment. |
| REVIEW | OHLC cannot resolve execution order, such as target and retest in the same bar or a gap past the limit. |

The creation bar cannot retest its own FVG. Invalidation takes priority over a same-bar touch; the reason explicitly flags stop/touch ambiguity. A target and retest in the same bar produce REVIEW, not a favorable assumed execution.

In **Confirmed retest** mode, after price touches the FVG, require a close beyond its near edge in the setup direction, a matching candle body and directional normalized delta. The close becomes the entry reference and R is recalculated. A late reaction can fail the R filter even if the original limit reference qualified. The close is not a guaranteed executable price.

Once a touch or confirmed reaction is recorded, the indicator does not manage a trade or calculate its outcome. Historical footprint data may change on reload. Confirming script state at candle close removes within-candle status flicker; it does not guarantee an immutable historical data feed.

## Readability and layout

The `0A · Readability & layout` group controls presentation independently of signal thresholds:

- **Compact** (default): fourteen rows with three columns—step, status and reason. All eight named checks remain visible: liquidity sweep, structure break, displacement/FVG, prior-value location, volume participation, fresh imbalance, target room and entry assessment. **Detailed** adds profile and named-session coverage rows, for sixteen rows total. Daily-open context is shown in both layouts.
- Step statuses distinguish **Passed**, **Waiting**, **Failed** and **Unavailable**. Disabled filters show **Off**; Continuation explicitly marks the sweep **Not required**. A missing reference is never counted as a failed market condition or a pass.
- The sequence is a confirmed-bar snapshot. Before a candidate, it displays the most recent pending direction while both directions remain monitored. Price-structure progress remains visible when volume data is unavailable. Filter values freeze when the FVG is assessed; active entry/stop/target references remain separate from historical outcomes.
- **ASSESSMENT** shows the current blocking reason or next price condition. **Closed-bar data** reports native-data availability separately. This prevents an old rejected candidate from looking like the current setup.
- Checklist text defaults to **normal**, independently of the optional pressure dashboard. Explanations wrap at word boundaries, with the full reason available on hover. No checklist rows force tiny text.
- The data badge uses two lines and has its own font and top/bottom-center position controls.
- Zone text defaults to **Diagnostics only** and requires at least six bars of width. Zone geometry, fading and state calculations still run with hidden text. Pine cannot guarantee a minimum pixel height for price-anchored boxes at every zoom.
- Qualified entry labels use two lines (`LONG/SHORT` and `LIMIT READY/RETEST MET`) with configurable text size and full assessment details on hover. These labels are conditions, not executed orders.
- Profile numbers stay on one line; side-by-side values have a space at the center divider. The minimum width defaults to six bars and scales up for full numbers or normal-size text. Combined sell/buy summaries need twice the base width. Zoom can still affect fit: increase the minimum width or turn values off if necessary.
- Event marker zeros are excluded from the status line. Individually named settings use separate rows to avoid inline alignment warnings.
- If both of this indicator's panels select the same corner, the checklist moves to the opposite vertical corner. Other indicators' tables cannot be detected; choose positions manually to avoid their panels.

Existing TradingView instances retain saved settings. Select **Auto by timeframe + Entry focus** explicitly if an instance previously used Full diagnostics. Changing input defaults does not reset saved chart configurations.

## Chart changes

- Independent compact checklist, with reasons, filter results, entry/stop/target references and R.
- Previous completed profile VAH/VAL, starting from when those references became available. Previous POC remains an existing optional feature.
- Bounded native imbalance zones, marked fresh, tested, invalidated or expired. A retest fades a zone; a close beyond its far edge invalidates it. Zones expire at the session boundary or their age limit. Candidate validity uses the saved zone geometry even after a drawing is evicted by the history cap.
- Recent native delta versus session delta, with same-session coverage checks. These are live context, not frozen entry gates.
- An independent source/quality badge even when the full pressure dashboard is hidden.
- Potential-absorption wording and tighter candle rejection conditions. These remain candle-level hypotheses, not proof of passive liquidity.

Profile aggregation redistributes native row volume proportionally by price overlap when grids differ. This conserves buy/sell totals within capacity, but assumes uniform volume inside an indivisible native row. Estimated LTF rows still use representative prices and remain explicitly approximate. Display buckets now use equal price intervals, retaining empty buckets instead of grouping arbitrary occupied keys across gaps. Coarse display rows still cannot resolve structure finer than their displayed interval.

The existing custom value-area algorithm remains explicit: start at the highest-volume bin (ties prefer the bin nearest the profile mean), add the larger next occupied neighboring bin until at least the requested percentage is included; equal neighbors favor the upper side first. Its overshoot and tie policy can differ from TradingView's built-in value area. Do not expect exact parity across different algorithms, feeds or resolutions. Profile mean remains labeled mean, not VWAP.

## Validation

Run:

```sh
python3 backend/src/main/resources/pine/prod/qa-volume-profile.py \
  --write-harness backend/src/main/resources/pine/prod/qa-volume-profile-lifecycle.pine
git diff --check
```

The local suite executes the **actual extracted lifecycle and rebinning helpers** through a deliberately limited scalar-expression adapter. It also evaluates the production session-anchor expressions against timezone-aware dates and checks critical source wiring. This is not a Pine compiler and does not exercise footprint feeds, chart rendering, full candidate detection or Pine realtime rollback.

At the earlier UI implementation review, **50 local checks passed**, including exact preset-expression evaluation at timeframe boundaries, Manual override restoration, parameter bounds, display/analysis separation, observed session openings across closures, first-period incompleteness, zero-volume handling and workflow status semantics. The current generated Pine harness contains fifteen deterministic lifecycle/liquidity assertions using the production helpers. It has been generated but **not compiled or executed in TradingView**. The main indicator was compiled and visually exercised in TradingView on 2026-10-29 and 2026-10-30; full lifecycle replay/performance verification is still outstanding.

Desktop UI checks on 2026-10-29 used VANTAGE:GER40FT standard candles with the user's existing multi-indicator layout:

- Blue circles visible when the indicator was selected disappeared after clicking blank chart space: these were TradingView selection handles, not additional entry signals.
- Existing instance: Full diagnostics produced dense zone annotations; Entry focus removed that zone text. Increasing the old dashboard font exposed the hard-coded tiny rows.
- Revised instance: compiled and saved in Pine Editor, with the former inline-input warnings absent. The older active instance was hidden to avoid duplicate visuals.
- Compact and Detailed checklist layouts rendered with a consistent font; 1m, 5m and 15m showed the corresponding automatic preset in the badge/header.
- Profile enabled during testing exposed split numeric suffixes in narrow rows. Final single-line text and six-bar width checks were visually verified. Profile visibility was restored to the user's prior off setting.
- Both panels set to Bottom right: checklist moved to Top right and pressure matrix remained Bottom right. Afterwards pressure matrix was hidden and its position restored to Top right; the checklist returned to Bottom right. Final active settings: 1m, Auto by timeframe, Entry focus, Compact, normal checklist font.
- Previous saved TradingView script revision: 4, `Devtrader Order Flow & Volume Profile Upgrade`. Older chart instances remain hidden for comparison.
- The chart reported PARTIAL PROFILE / INSUFFICIENT DATA. This is a data/reference state, not a qualified entry; no filters were weakened to manufacture a signal. Qualified-entry rendering and all lifecycle states still require targeted replay coverage.

Desktop verification on 2026-10-30 for the step-by-step correction:

- Main script compiled and saved as revision **6** of `Devtrader Order Flow & Volume Profile Upgrade`; no new compiler errors appeared.
- GER40FT 1m displayed every named step, its status and a readable reason. Native closed-bar data showed **Ready**; the previous false partial-profile blocker cleared. The waiting sweep references were 25772.30 / 26243.80 at the time of inspection.
- GER40FT 5m selected **AUTO 2–5m** and a 1.4× participation minimum, versus 1.6× on 1m. Detailed layout showed usable prior coverage and observed current chart coverage.
- The historical rejected setup moved into Last result. On 1m its reason was prior-value location; on 5m it was no fresh displacement imbalance overlapping the FVG. These are historical assessments, not current entry instructions.
- A temporary **LTF Estimate** configuration showed **BLOCKED**, with **Unavailable** beside closed-bar data, prior-value location, volume participation, fresh imbalance and entry assessment. Each row explained the missing native requirement; price-structure rows remained visible. Native Footprint was restored after the test.
- Chart testing caught and corrected a header merge that was being removed by table clearing. Compact and Detailed layouts now use the full header width and narrower step columns.
- Final configuration: **1m / Auto by timeframe / Entry focus / Compact / normal checklist text / Native Footprint**. The profile histogram and pressure matrix remain off; older indicator instances remain hidden.
- This verifies compilation, the displayed waiting/data states, reference availability, layout and timeframe/source switching. It does not establish trading performance or visually exercise every qualifying-entry/lifecycle transition.

Before using signals, verify in TradingView:

1. Compile both files; the current harness should display PASS with fifteen checks.
2. Compare 1m and 5m standard charts, session-restricted history, overnight sessions and a DST transition. Partial session bars must not qualify.
3. Confirm that candidate labels appear on FVG confirmation or retest confirmation, never retrospectively at the sweep. Existing CVD pivot dots still use their documented backward offset; they are not entry marks or checklist gates.
4. Verify missing footprint history and estimated/mixed sources produce no qualifying checklist entry. Test warmup for both RVOL baselines.
5. Check visual layout at typical zoom and maximum profile/zone settings. Drawings are bounded and the upgrade adds no new plot-count-consuming calls.
6. Compare live alert timestamps with saved screenshots and a later reload, keeping footprint-source revisions separate from script logic.

## Strategy evaluation

Freeze the underlying ICT rules and execution mode. Record every eligible structural opportunity, including filtered ones, with the contemporaneous filter values. Compare the baseline with each filter individually and then a predefined combination; do not continually tune parameters around the same trades. Report after-cost expectancy in R, drawdown, retained trade count, losses avoided and winners excluded. Validate unchanged rules on a later untouched period and in forward observation.

No performance improvement has been established by this implementation. Automatic HVN/LVN detection, multi-session untouched-POC history, detailed extreme-row absorption analysis, multiple simultaneous candidates and automated performance attribution are outside this first checklist upgrade.


## Footprint profile UI — 2026-10-31

Historical implementation notes: row numbers and their controls described below were removed on 2026-11-12. The histogram and auction-marker features remain.

The right-side histogram aggregates the configured session's classified buy/sell volume into analytical price buckets. Equal-width display buckets consolidate those rows to the display limit without changing analytical POC/VAH/VAL or the entry filters. It is a session footprint-style profile, not a separate bid/ask footprint for every candle. Native TradingView classifications use intrabar price direction; a GER40FT CFD feed is not consolidated Eurex aggressor data.

The old renderer replaced colour-picker opacity with 60% / 88% transparency and interpolated the buy/sell hues in Delta Dominance. This made custom colours appear faded or as entirely different intermediate shades over other chart drawings.

- **Profile colours & contrast → Profile colour rendering → Exact picker colours** is now the default. Fills preserve the picker's RGBA value. Use 100% picker opacity for an unblended solid colour. Value-area shading and the legacy gradient are explicit alternatives; the existing transparency inputs apply only to these shaded modes.
- Delta Dominance uses the selected buy colour for positive row delta and sell colour for negative delta. The independent **Neutral row delta (%)** defaults to zero, so only equal-volume rows use the neutral swatch. Total Volume uses its own colour. Split mode uses the buy and sell colours on their respective sides.
- Automatic number contrast selects black/white using fill opacity and chart background. Turn it off to use the existing custom value-text colours. Overlapping drawings under transparent fills can still change the perceived contrast.
- Split-side numbers appear independently when each side fits. Combined Sell × Buy text in a single histogram row requires twice the normal width. Text never wraps. Width is measured in chart bars; zoom and row height still determine final legibility.
- Auction labels have a selectable text size and a chart-background plate. A small optional profile key explains the active display/value mode; its tooltip reports analytical/display row resolution, source coverage and consolidation.
- Existing input declaration order is retained, and six new inputs are appended, to preserve TradingView's saved input IDs. TradingView can still reset values when settings are regrouped; check saved preferences after an upgrade. The live chart's Delta value mode and hidden pressure/checklist/data panels were explicitly restored during verification.

Validation: all 114 existing local checks pass. Focused checks verified exact RGBA preservation at multiple alpha values, shaded opacity overrides, buy/sell sign symmetry, neutral boundaries and opt-in gradient output. Source comparison confirms existing input IDs retain their order. These checks do not measure trading performance.

Live validation: revision **15** of `Devtrader Order Flow & Volume Profile Upgrade` compiled, saved and rendered on the existing GER40FT 1m replay chart. No new compiler errors; the pre-existing `second` variable-shadowing warning remains. Visually verified solid buy/sell fills over the existing blue zone, readable signed delta labels and enlarged auction labels. Final display: Delta Dominance / Delta / Exact picker colours, hidden pressure readout/checklist/data badge, profile key enabled. The layout reports All changes saved. Other timeframes, extreme zoom and every optional display combination were not visually tested in this change.
