# DevTrader · Impulse Recovery Strategy V1.0

The Pine v6 strategy tests whether a directional move resumes after a measured pullback. It uses standard OHLC data and implements three entry models so you can compare the contribution of the pullback and the recovery candle under the same execution and risk settings.

- **Model A** enters on the impulse signal.
- **Model B** waits for a retracement and a later recovery candle. This is the default.
- **Model C** enters on the candle that completes the retracement requirement.

An entry-stage filter runs against the signal candle for all three models. Models A and C make one decision on their signal candle. Model B may evaluate a later recovery candle within the setup deadline if an optional filter fails.

## Setup sequence

| Stage | LONG | SHORT |
|---|---|---|
| Impulse | The close is higher than the close three bars ago by at least 1.5× the ATR from that earlier bar. | The close is lower than the close three bars ago by at least 1.5× that ATR. |
| Efficiency | The absolute net move is at least 70% of the sum of absolute close-to-close changes. | Same calculation. An independent lookback must also have a negative net move for SHORT. An independent LONG lookback must have a positive net move. |
| Freeze | Store the impulse starting close, ending close, size, reference ATR, efficiency, bar and timestamps. | Same fields. Only one setup can own the strategy at a time. |
| Retracement | Starting on the following bar, a close 20–60% down from the impulse endpoint qualifies by default. Wick mode reads the low. | A close 20–60% up from the endpoint qualifies by default. Wick mode reads the high. |
| Recovery | Beginning on the bar after the retracement requirement completes, require a bullish candle whose close exceeds the prior high. | Require a bearish candle whose close is below the prior low. |
| Entry | Submit a market buy for the next available tick if sizing and the schedule permit it. The optional buy limit uses the signal high minus the selected fraction of its range. | Submit a market sell or a sell limit at the signal low plus the selected fraction of its range. |
| Default bracket | Stop 1.0 frozen ATR below the actual fill. Target 1.5× initial risk above the fill. | Stop 1.0 frozen ATR above the fill. Target 1.5× initial risk below the fill. |

With the five-bar setup duration, the impulse completes at bar 0, retracement can qualify on bars 1–5, and a distinct recovery can qualify on bars 2–5. A bar-5 signal can submit an order for bar 6. The retracement stage is latched once the required consecutive count is met. After that, a recovery candle can close outside the zone. Excessive depth, origin violation and the other enabled invalidations take priority over recovery.

## State machine

| State | Entry and next transitions |
|---|---|
| `IDLE` | Scan for an impulse when the strategy is flat and the schedule, direction and daily checks permit it. A qualifying impulse creates a new, immutable impulse record. |
| `IMPULSE_DETECTED` | Freeze the impulse on its confirmed candle. Model A can submit on that candle. Models B and C begin retracement evaluation on the following candle. |
| `WAITING_FOR_RETRACEMENT` | Count consecutive qualifying candles. A failed candle clears the streak before the stage completes. Model C may submit when the streak completes. Model B advances to recovery. |
| `WAITING_FOR_RECOVERY` | Evaluate the enabled invalidations before checking recovery. A qualifying, later recovery can submit an entry. |
| `ORDER_PENDING` | Hold the submitted market order or frozen limit, estimated risk and planned bracket. A fill moves the model to `IN_TRADE`. A timeout or cancellation removes the entry and its staged bracket. |
| `IN_TRADE` | Use emulator fill price and quantity for the actual bracket and entry clock. SL, TP, time exit, or a separately enabled session exit can close the trade. A full exit returns the strategy to `IDLE`, with scanning resuming on the following candle. |
| `CANCELLED` / `EXPIRED` | Record the reason and send an optional setup alert. Resume scanning on the following candle. |

## Inputs and defaults

### General and Strategy Properties

| Setting | Default | Effect |
|---|---|---|
| Enable Strategy | On | Controls setup evaluation and submission. A live simulated position retains exit management. |
| Trade Direction | Both | Both, LONG only, or SHORT only. |
| Entry Model | B | Selects the impulse, retracement and recovery stages described above. |
| Initial Capital and Base Currency | $10,000 USD | Configurable in Strategy Properties. The reference balance for sizing has its own input. |
| Default Order Size | 100 units | This is the Properties fallback. Strategy entries supply their calculated quantity. |
| Pyramiding | 0 | The script additionally permits one active setup, one order, and one position. |
| Bar Magnifier | On | Lets the broker emulator use available lower-timeframe data for historical order fills. |
| Recalculate After Order Fill | On | Processes actual fills for brackets, alerts and accounting. |
| Recalculate On Every Tick and Fill On Bar Close | Off | Confirmed-candle decisions and next-tick entry semantics. Session exits request a same-tick close separately. |
| Margin | 10% LONG and SHORT | Adjustable in Properties. It governs whether an order can fill with simulated capital and can trigger margin liquidation. Set it to the margin assumption for the test. |
| Commission and Slippage | Zero | Set instrument-specific modeled costs in Properties. The sizing cost input only changes the quantity estimate. |
| Verify Price for Limit Orders | Zero ticks | Change in Properties to model a more demanding limit fill. Strategy orders set their own quantities. |

### Trading Sessions & Windows

| Setting | Default | Effect |
|---|---|---|
| Enable Trading Windows | On | Uses the union of enabled windows. Turning it off leaves day restrictions and the independent mandatory close active. |
| Window Timezone | Europe/Bucharest | Accepts IANA zones including America/New_York, Europe/London, America/Chicago and UTC. |
| Windows 1–6 | 1 on, 2–6 off | Each has its own switch and interval. The defaults are 09:45–15:30, 03:00–05:00, 07:00–09:00, 10:00–12:00, 13:00–14:00 and 14:00–15:30. Start is inclusive and end is exclusive. Overnight windows belong to the weekday on which they start. Equal start and end represent a full day. |
| Weekdays | Monday–Friday on, Saturday and Sunday off | Each day has its own toggle. For an overnight window, the opening weekday governs the entire window. |
| Detect Impulses Outside Trading Windows | Off | Permits an impulse on an enabled day outside the window when switched on. Entry restrictions are evaluated separately. |
| Cancel Active Setup When Window Ends | On | Applies to setups waiting for retracement or recovery. A transition directly into another enabled window keeps the union open. |
| Require Entry Inside Trading Window | On | Requires both the signal bar opening time and the expected next execution time inside the active window. Pending orders are cancelled once confirmed timing rules disallow the next execution. |
| Close Position at Window End | Off | Requests a session exit when a confirmed candle reaches or detects the end of continuous window coverage. SL and TP remain active across the boundary until the position exits. |
| Enable Mandatory Daily Close | Off | Closes open positions at the first confirmed opportunity at or after the cutoff, and blocks further entries for that date in the cutoff timezone. |
| Mandatory Close Hour, Minute and Timezone | 15, 55, America/New_York | Configures the independent daily cutoff. |

### Volatility, Impulse and Efficiency

| Setting | Default | Effect |
|---|---|---|
| ATR Length, Smoothing and Timeframe | 14, RMA, chart | Uses true range from standard OHLC. Choose RMA, SMA, EMA or WMA. Higher timeframes use completed observations. Lower timeframes produce an explicit configuration error. |
| Impulse Lookback | 3 candles | Measures from the close at the start of the lookback through the current confirmed close. The ATR reference is sampled at the starting close. |
| Minimum Impulse / ATR | 1.5 | Requires the absolute impulse to reach this multiple. |
| Enable Maximum Impulse Size and Maximum Impulse / ATR | Off, 4.0 | Rejects impulses larger than this multiple when enabled. |
| Require Directional Candles and Minimum Directional Candles | Off, 2 | Counts bullish candles for LONG or bearish candles for SHORT among the `N` contributing bars. |
| Enable Efficiency Filter and Minimum Efficiency | On, 0.70 | Uses absolute net move divided by the sum of absolute close changes. Zero total movement yields zero efficiency. |
| Use Impulse Lookback and Independent Efficiency Lookback | On, 3 | The independent length applies only when the shared length is turned off. Its direction must agree with the impulse. |

### Retracement, Invalidation and Recovery

| Setting | Default | Effect |
|---|---|---|
| Minimum and Maximum Retracement | 20%, 60% | Inclusive percentage bounds, measured back from the frozen endpoint over the absolute impulse size. |
| Retracement Measurement | Close | Wick uses the LONG low or SHORT high for both qualification and excessive-depth invalidation. |
| Minimum Consecutive Retracement Candles | 1 | Counts consecutive in-zone candles beginning one bar after the impulse. |
| Maximum Setup Duration and Expiration | 5 candles, on | Last eligible recovery bar is bar 5. Turn off expiration to allow the setup to wait indefinitely subject to other invalidations. |
| Cancel if Maximum Retracement Exceeded | On | Cancels when measured depth exceeds the maximum before entry submission. |
| Cancel if Endpoint Exceeded Before Retracement | On | Cancels when a close extends beyond the endpoint before the required retracement count is satisfied. |
| Cancel if Close Crosses Impulse Starting Price | On | Cancels a LONG close below the origin or SHORT close above it. |
| Cancel on Opposite Qualifying Impulse | On | Rejects the active setup when an opposite impulse passes the enabled impulse-stage rules. |
| Recovery Mode and Breakout Lookback | Directional Candle Only, 1 | The default requires a candle in the impulse direction. Previous Candle Breakout compares the close with prior highs or lows. The other modes require a close through the shallow zone edge or frozen endpoint. |
| Require Directional Recovery Candle | On | Requires a bullish LONG candle or bearish SHORT candle. Directional Candle Only always requires this by definition. |
| Require Minimum Body / Range and Threshold | Off, 60% | Uses absolute body divided by total range. A zero-range candle has zero body ratio. |
| Require Minimum Recovery Range / ATR and Multiple | Off, 0.80 | Compares the recovery range with the prior chart observation of the configured ATR. |
| Require Strong Closing Location and Threshold | Off, 75% | Requires the close to exceed the selected fraction of the candle from the low for LONG or from the high for SHORT. A zero-range candle has zero closing location. |

### Orders, stops, targets and sizing

| Setting | Default | Effect |
|---|---|---|
| Entry Execution | Market · Next Candle Open | Optional limit uses the signal candle range and becomes eligible after submission. |
| Limit Retracement and Expiration | 25%, 3 candles | The price is frozen and rounded down for buys or up for sells. An unfilled limit is cancelled at the close of its third eligible candle, unless an earlier cancellation applies. |
| Cancel Limit on Setup Invalidation | On | Continues monitoring the enabled setup price, opposite-impulse and age rules while the order is pending. |
| Cancel Limit at Window End | On | Cancels a pending limit at the end of continuous window coverage. It can apply even when the entry-window requirement is off. |
| Stop Mode | Fixed Points | Alternatives are ATR, fixed ticks and a frozen impulse retracement level. |
| ATR Stop Multiplier and Reference | 1.0, Frozen Impulse ATR | Entry Signal ATR uses the latest confirmed ATR available to the signal candle. |
| Fixed Stop Points and Ticks | 25.50 points, 102 ticks | Set the baseline stop distance for the respective modes. |
| Stop Retracement and Additional Stop Buffer | 70%, 0 ticks | Sets the frozen impulse stop level. The buffer adds distance to all stop modes. |
| Enable Minimum / Maximum Stop Distance and Values | Both off, 20 / 200 ticks | Rejects a quantity or order with a bracket outside the permitted range. |
| Take-Profit Mode and Reward per 1R | Risk-to-Reward, 1.6 | The target uses the actual initial stop distance. Alternatives are fixed points, fixed ticks and ATR. |
| Fixed Target Points, Ticks and ATR Multiple | 38.25 points, 153 ticks, 1.5 | Applies to the selected target mode. An ATR target uses frozen impulse ATR. |
| Sizing Mode | Fixed Monetary Risk | Alternatives are Fixed Contracts, % of Reference Balance and % of Strategy Equity at the signal. |
| Fixed Contracts, Monetary Risk, Reference Balance and Risk Percentage | 1, $100, $10,000, 1% | The active method sizes the order. The 1% applies to either balance or equity, according to the selected method. |
| Minimum and Maximum Contracts | 1, 10 | Caps the computed whole-unit quantity. Orders smaller than the minimum are skipped to respect the risk budget. |
| Include Estimated Costs and Round-Trip Cost | Off, $2 per contract | Increases per-contract risk for budget-based sizing. Modeled commission and slippage are set separately in Properties. |

The initial risk estimate uses the rounded signal close for market orders or the frozen order price for limits. Risk per contract is stop distance × instrument point value, converted to strategy account currency when necessary. The dashboard tracks estimated and actual initial price risk before trading costs. Position sizing can include the separate cost allowance. Relative stop distances round outward and targets round to the nearest tick with a one-tick minimum. The reported initial reward-to-risk uses the rounded bracket.

### Time exits, management and daily limits

| Setting | Default | Effect |
|---|---|---|
| Enable Time-Based Exit, Measurement and Maximums | On, Minutes, 60 minutes or 12 completed candles | Starts at the actual entry. Submits a market exit at the first confirmed calculation that reaches the threshold. In candle mode, a market entry's fill candle counts at its close. A limit fill's candle is skipped because it can fill partway through that candle. |
| Enable Break-Even, Activation and Offset | On, 1.2R, 0 ticks | Uses confirmed favorable excursion. Moves the stop to entry plus the offset for LONG or minus it for SHORT when the proposed stop remains valid. |
| Enable Trailing Stop, Activation and Distance | Off, 1.0R, 1.0 ATR | Trails the most favorable observed price after entry, using the confirmed configured ATR. Uses the tighter valid stop when break-even also proposes an update. A limit fill candle is excluded from excursion tracking. |
| Trading-Day Timezone | Europe/Bucharest | Daily statistics use local calendar midnight. Trade counts belong to the entry date. Realized P&L belongs to the exit date. |
| Maximum Total / LONG / SHORT Trades | On / off / off, 2 / 2 / 2 | Counts actual fills. Directional limits apply to the configured side. |
| Stop After Winning / Losing Trades and Consecutive Losses | On / off / off, 2 / 1 / 2 | Uses net results after modeled costs. A flat trade leaves the streak unchanged. The streak resets at local midnight. |
| Maximum Realized Loss / Profit | On / off, $100 / $300 | Uses realized price P&L, including slippage embedded in fills, less modeled commission. |
| Cooldown After Exit | Off, 3 candles | Suppresses new entries through the configured number of candles after a completed trade, even across a daily reset. |

Reaching a daily restriction blocks new orders and cancels pending entries and active setups. It leaves the bracket and independently configured exit rules in effect.

### Optional entry filters

| Setting | Default | Effect |
|---|---|---|
| Enable EMA Filter, Length, Timeframe and Source | Off, 5, 1 hour, Close | LONG price must be above the confirmed EMA and SHORT price below it. Use chart timeframe or higher, and select Open, High, Low, Close, HL2, HLC3, OHLC4 or HLCC4. |
| Require EMA Slope Alignment and Lookback | Off, 1 EMA observation | Requires the EMA to rise for LONG or fall for SHORT versus the earlier value in the selected timeframe. |
| EMA Evaluation Stage and Show EMA | Entry Signal, off | Applies at impulse, entry signal or both. The plot is independent of the direction filter. |
| Enable Directional Bands, Mode and Show Bands | Off, Percentage, off | LONG entry signals must close above the upper band and SHORT below the lower band. Uses the shared EMA independently of the simple EMA direction rule. |
| Band Percentage, ATR Multiple and Points | 0.05%, 0.5, 15 points | Distance from the EMA on each side. Percentage uses the absolute EMA value. ATR uses the same configured ATR as the strategy. This matches the standalone DevTrader EMA Directional Bands formulas. |
| Enable Relative Volume, Baseline, Threshold and Stage | Off, 20 candles, 1.5×, Impulse | Impulse RVOL divides the average volume of the contributing candles by the average of the preceding baseline, excluding the impulse. Signal RVOL divides current volume by the baseline excluding the signal candle. Select Impulse, Entry Signal or Both Stages. Missing volume or a zero baseline blocks an enabled stage and records why. |
| Enable VWAP, Source, Anchor and Show VWAP | Off, HLC3, Daily, off | LONG must close above VWAP and SHORT below it. Daily anchors to the instrument trading session. New York Regular Session anchors at 09:30 New York time and uses bars contained within 09:30–16:00. An unavailable VWAP blocks an enabled filter. |

### Visuals and diagnostics

| Setting | Default | Effect |
|---|---|---|
| Impulse Start / End, Direction Marker, Connecting Line | All on | Identifies the frozen prices and the impulse confirmation candle. The line and start marker are drawn only when the impulse is confirmed. |
| Retracement Zone and Percentage Levels | On, off | Shades the frozen zone and optionally annotates the bounds. Freezes the drawing at order submission or setup termination. |
| Recovery Marker and Simulated Fill Marker | Both on | `R` marks a confirmed Model B recovery. `F` marks an actual emulator entry. |
| Entry, SL and TP Lines and Risk / Reward Boxes | All on | Shows the entry, stop loss and take profit over blue reward and gray risk zones. Pending levels are dotted and filled levels are solid. A separate managed-stop plot shows confirmed tightened stops. |
| Show Planned Position Before Fill and Position Projection | On, 8 candles | Shows the starting prices and R multiple near the latest candle and extends the position drawing ahead. Model B also previews estimated levels while waiting for recovery. |
| Keep Cancelled Setups / Expired Setups, Show Historical Setups and Maximum | Off / off, on, 30 | Controls historical retention. The strategy caps the selected history count at 60 and deletes the oldest retained drawings. |
| Trading Window Backgrounds and Debug Labels | Both off | Shades enabled windows or annotates setup termination reasons. |
| Colors | Muted green and red for direction, blue for entry, red for SL, green for TP, blue for the reward zone, gray for the risk zone | Position zones, order levels and indicator colors have separate controls. |
| Line Widths and Styles | Impulse 2 solid, levels 1, retracement zone dashed | Edits impulse and level widths and impulse/retracement styles. The EMA, band and VWAP plots use the level width and offer a stepline display. |
| Transparency and Marker Size | Lines 15, zone 91, risk/reward 72, window 95, markers 15, Tiny | Changes chart emphasis and marker size. |
| Dashboard and Condition Checklist | Off, on | Displays active stage, session, estimated and actual initial risk, current daily restrictions, most recent rejection and individual PASS, FAIL, WAIT or OFF statuses. |
| Detailed Dashboard | Off | Adds the last exit and LONG/SHORT counters for impulses, efficiency rejects, completed retracements, depth invalidations, recoveries, expirations, submissions, fills, cancellations, sizing rejects and daily blocks. |
| Dashboard Position, Text Size, Background and Text Colors | Top Right, Small, dark background at 12 transparency, green/red/neutral text | Edits layout and status colors. |

During Model B's wait for recovery, the dotted estimate uses the latest confirmed candle, so its prices can change before the signal. Once the order is submitted, Limit mode displays the frozen buy or sell limit and Market mode displays the estimated entry from the signal close. The stop label is the protective SL. The drawing switches to the actual simulated fill and initial bracket as soon as the emulator fills the order. The pending drawing disappears when an unfilled order is cancelled or expires.

## Alerts and simulated fills

| Input | Default | Behavior |
|---|---|---|
| Enable Setup Event Alerts | On | Sends one JSON `alert()` event per qualifying impulse, completed retracement, confirmed recovery, cancellation or expiration. |
| Enable Strategy Order-Fill Messages | On | Emits native TradingView order-fill messages for entries and exits. Choose an order-fill alert to receive them. |
| Enable Bracket Details on Simulated Entry Fill | Off | Sends the entry event from the fill recalculation with actual entry, stop, target, quantity and rounded initial R multiple. It suppresses the native entry event to prevent duplicate entry alerts. Choose an alert that includes `alert()` calls when using this switch. Native exit events remain available. |

Setup events are `LONG_IMPULSE_DETECTED`, `SHORT_IMPULSE_DETECTED`, `LONG_RETRACEMENT_CONFIRMED`, `SHORT_RETRACEMENT_CONFIRMED`, `LONG_RECOVERY_CONFIRMED`, `SHORT_RECOVERY_CONFIRMED`, `SETUP_CANCELLED` and `SETUP_EXPIRED`. Fill events are `LONG_ENTRY_FILLED`, `SHORT_ENTRY_FILLED`, `STOP_LOSS_FILLED`, `TAKE_PROFIT_FILLED`, `TIME_EXIT` and `SESSION_EXIT`. A fill whose actual entry makes the bracket invalid has a dedicated `INVALID_FILL_RISK` exit. Alerts share a consistent setup ID derived from symbol, chart timeframe, impulse timestamp and side.

For native order fills, put this JSON template in the TradingView alert's message box. The order metadata includes the strategy event and setup ID, and the placeholder fields provide the emulator's transaction data. In the native entry message the inner timestamp is the signal timestamp and the inner entry, stop and target fields are `null`. Use the detailed entry alert for confirmed bracket fields and TradingView's recorded entry timestamp.

```json
{
  "fillPrice": {{strategy.order.price}},
  "fillContracts": {{strategy.order.contracts}},
  "fillAction": "{{strategy.order.action}}",
  "alertTimestamp": "{{timenow}}",
  "order": {{strategy.order.alert_message}}
}
```

All fills reported by this strategy come from the TradingView broker emulator. A live broker supplies its own confirmations, quantity, execution price and protective orders.

## Execution and limitations

- Entry decisions run once per confirmed standard chart candle. Fill callbacks use broker-emulator metadata and previously frozen values. The ATR and EMA higher-timeframe requests use offset, completed observations known by the chart candle open. Non-aligned higher timeframes can therefore update one chart candle later than their native close. A lower ATR timeframe or enabled lower EMA timeframe produces an explicit error. [TradingView higher-timeframe requests](https://www.tradingview.com/pine-script-docs/concepts/other-timeframes-and-data/)
- The normal execution estimate uses the signal candle's closing timestamp as the next opening time. Unexpected gaps or missing candles can move a fill later. A fill outside the allowed schedule is explicitly flattened at the first available simulated opportunity. A pending order can fill before a candle confirms a new invalidation. Coarse or unaligned charts can delay detection of a session boundary. Use an aligned intraday chart for window and cutoff comparisons. [TradingView strategy execution](https://www.tradingview.com/pine-script-docs/concepts/strategies/)
- Relative SL/TP distances are staged with the entry. A frozen absolute stop is staged at its price, and an R-based target that depends on the fill is installed by the fill callback. When a gap produces an invalid bracket, the strategy requests an immediate market exit. Valid gap fills can still change absolute-stop risk versus the budget estimate. The strategy sizes the order before the fill.
- A bar can touch stop and target or meet a limit price along an ambiguous path. The broker emulator determines fill order from available intrabar data and its historical price-path rules. Confirmed wick invalidations take precedence when both setup events are visible at decision time. Break-even and trailing modifications take effect on subsequent eligible execution ticks after the confirming close. [TradingView broker emulator and Bar Magnifier](https://www.tradingview.com/pine-script-docs/concepts/strategies/#bar-magnifier)
- Mandatory time and window force-closes use TradingView's same-tick close on the confirming candle, while time-duration exits use next-available market execution. A venue may already be closed when an external alert arrives. The regular-session VWAP uses complete chart candles inside 09:30–16:00 New York time. A partial initial session in the loaded history can be unavailable until the next anchor. A higher chart timeframe that cannot fit a candle inside RTH can leave that VWAP unavailable.
- The script requires a standard time-based OHLC chart. Sample depth, feed availability, session selection and history limits can affect the baselines and number of setups. Live quantity, order acceptance, slippage and costs can differ from the tester.

## Acceptance checks

Run the repository's local checks with Python 3.9 or later.

```sh
python3 backend/src/main/resources/pine/strategies/qa-impulse-recovery-strategy.py
```

**28 local checks passed.** The harness runs extracted Pine scalar functions on deterministic inputs and checks how the corresponding decisions are wired in the source.

| Prompt tests | Local result |
|---|---|
| 1–2. LONG and SHORT baseline | LONG fill 30,053, SL 30,023, TP 30,098. SHORT fill 30,007, SL 30,037, TP 29,962. Both calculate 1 MNQ and 1.5R. |
| 3–8. Impulse thresholds, retracement and setup timing | Passed checks for low ATR-relative size, low efficiency, excessive or insufficient depth, inclusive expiry and separate retracement/recovery candles. |
| 9–12. Direction and trading windows | Passed LONG-only, SHORT-only, out-of-window and two-window fixtures. |
| 13–17. Sizing, time exit, frozen setup and optional filters | Passed checks for insufficient contract budget, fill-based time thresholds, frozen impulse wiring, disabled filters and configurable R multiple. |
| 18–19. Boundary and invalidation priority | Passed the exclusive window-end tests around the North American DST change and the source check that invalidation precedes recovery. |
| 20. Historical vs Bar Replay comparison | The confirmed-bar, fill-gate, prior-bar breakout and HTF offset checks passed locally. TradingView replay was unverified. |
| Additional coverage | Overnight weekday ownership, adjacent windows, tick rounding, invalid gap brackets, confirmation modes, EMA band modes, pending order routes and input references. |

The position drawing compiled in TradingView. A five-minute `FX:GER30` Bar Replay run showed the dotted long setup preview, its price tags, and the solid position after the simulated fill.

## Baseline backtesting configuration

For the MNQ comparison baseline, use `CME_MINI:MNQ1!` on standard five-minute candles. Use the same feed, session coverage, dates, commission, slippage, margin and magnifier settings for all three models. Start with Model B, both directions, Previous Candle Breakout recovery, opposite-impulse cancellation off, a 09:45–15:30 New York window and an enabled 15:55 New York cutoff. Set $100 fixed monetary risk, a 1.0× frozen-ATR stop, a 1.5R target, and the 60-minute time exit. Turn off break-even, optional entry filters and daily restrictions for this comparison. At $100 budget, a 30-point stop sizes to one MNQ before estimated costs and excludes NQ at the same stop distance.

Compare A, B and C under the same test period and execution assumptions. Verify a sample of actual entry dates and bracket distances in Strategy Tester, then compare the same timestamps in Bar Replay. Repeat LONG-only and SHORT-only when measuring directional dependence. Keep a separate period for validation before evaluating any parameter changes.
