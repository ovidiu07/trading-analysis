# DT UT Crossing Baseline v7 · Replay Analytics

Install the [Replay Analytics variant](DT-UT-Crossing-Baseline-v7-Replay-Analytics.pine) as a private Pine strategy on a separate research chart using OANDA:XAUUSD and standard five-minute candles.

The variant uses the frozen [revision 7 source](DT-UT-Crossing-Baseline-v7.pine) and the [Phase 1 preset](preset-v1.json), ID `dt-ut-crossing:2054e7fd35df70287086e49181fa1fedd43909568ea8736ee943659b01f62105`. The core differs only in the strategy name, label allowance and declarations that set the observed chart defaults. Orders and baseline visuals use the same code. The analytical block only reads orders and draws chart objects.

Verify the strategy Properties show USD 10,000, 100% equity generic order size, pyramiding 0, 100× long and short leverage, commission of $0.015 per contract per side, zero slippage, High (~40 ticks per bar), On bar close and On order fill, requested limit price and one-tick execution delay. High detalization is requested with `use_bar_magnifier`. Verify the one-tick delay in the TradingView UI and keep the chart on standard candles. Actual order quantity comes from the baseline sizing code. [TradingView bar detalization](https://www.tradingview.com/support/solutions/43000786180-detalization-and-execution/), [Pine strategy properties](https://www.tradingview.com/pine-script-docs/concepts/strategies/).

## Reading the chart

- **Active** or **Latest** shows the side and RR of the last observed actual strategy activation. Planned entry is the signal-close price used to size the order. The fill entry comes from the emulator. The target uses the baseline's fill-price bracket and tick rounding when its creation can be observed. A round trip first visible as closed can have an unavailable target.
- **Prior TP at activation** is frozen against the entry bar. It uses `TP / (TP + SL)` among earlier classified same-side exits when their count reaches the threshold, default 30. It falls back to the pooled sample at the same threshold. Below it, the chart shows **Not enough data** and the pooled denominator. All exits on the entry bar and all Other exits are excluded from this rate.
- **Closed TP share** is the current pooled TP share over chart-loaded classified exits. TP and SL use the original side-matched native exit comments. Unrecognized or missing comments count as Other. Unfilled setups and open positions do not enter either closed denominator.
- **Consecutive net losses** uses the emulator's realized net P&L after commission in native closed-trade index order. Zero or positive net resets the run. A single closure uses the change in `strategy.netprofit`. A batch uses individual reported P&L, with fee adjustment only when its sum reconciles to the net change. The streak is marked unavailable if attribution is ambiguous or an unseen index has already been trimmed.
- **Replay analytics** inputs control dashboard visibility and corner, activation labels, retention (25 by default, up to 200) and the minimum classified count. Moving to a different RR or changing other strategy inputs reruns the chart-local history and recomputes labels from that run. Nothing is imported from Phase 1. Rates describe the emulator sample and are neither probabilities from a trained model nor evidence of live forecasting performance.

Only a fill can create an activation. An intrabar-persistent closure cursor and activation index survive repeated executions. The prior snapshot excludes the entire entry bar because fill metadata cannot establish reliable same-bar order for this use. The drawing state follows Pine rollback and reuses the recorded activation when it needs to redraw. The implementation uses one-position trade indexing, matching the frozen pyramiding setting. TradingView's possible look-ahead warning and emulator limitations still apply. The label is attached to the fill bar. In the checked desktop Replay case, the overlay appeared on the following step even though the native fill was visible on the fill bar. No direct chart-to-local synchronization is involved. [Pine execution model](https://www.tradingview.com/pine-script-docs/language/execution-model/).

## Reproduce trade parity

Export matched Strategy Tester reports using the same preset and chart-loaded interval. Use a revision 7 reference with the preset applied and compare it with the variant enabled and disabled. A separate 2R run is optional and receives its own descriptive totals. The verifier checks fill identity and realized results, excluding open marks.

```sh
python3 -B research/ut-crossing/verify_replay.py \
  --reference "$REFERENCE_CSV" --enabled "$ENABLED_CSV" --disabled "$DISABLED_CSV"

python3 -B -m unittest discover -s research/ut-crossing -v
```

The verifier reads those files locally. The source distribution includes synthetic tests and no chart exports.
