# DT UT Analyzer

A local Python 3.10+ and SQLite analyzer for the DT UT Crossing Baseline research strategy. It runs on loopback with the Python standard library. The repository includes strategy source, a frozen preset, and synthetic test data generators.

```sh
python3 -B research/ut-crossing/analyzer.py serve
```

Open [the analyzer](http://127.0.0.1:8765/). A fresh database opens the Datasets page. To try the feature history without market data, use a separate database.

```sh
demo_dir="$(mktemp -d)"
python3 -B research/ut-crossing/feature_lab.py --db "$demo_dir/demo.sqlite3" demo
python3 -B research/ut-crossing/analyzer.py --db "$demo_dir/demo.sqlite3" serve --port 8766
```

Open [the synthetic Feature Ledger](http://127.0.0.1:8766/features?dataset=demo-feature-v1), select a setup, and inspect its decision context, execution, and cohort estimate. Stop the server with Control-C.

- [Analyzer guide](ANALYZER.md) covers local storage, evidence lanes, review, and backup.
- [Feature Ledger guide](FEATURE_LEDGER.md) covers Pine capture, feature definitions, causal estimation, and native reconciliation.
- [Replay guide](REPLAY.md) covers the chart-local analytics and fill parity.
- [Frozen preset](preset-v1.json) records the source revision, execution properties, and strategy inputs.

## Local reporting and tests

The optional historical report reads a matched CSV and the original local manifest. It writes Markdown and JSON to an output directory of your choice. Keep the input and results outside source control. The default app and synthetic workflow require neither file.

```sh
python3 -B research/ut-crossing/report.py \
  --preset research/ut-crossing/preset-v1.json \
  --sample "$PHASE1_MANIFEST" --export "$PHASE1_EXPORT" --out-dir "$REPORT_DIR"

python3 -B -m unittest discover -s research/ut-crossing -v
```

TradingView data stay in descriptive lanes. Evaluation and context estimation require a compatible independent dataset with documented usage rights, or a synthetic test dataset.
