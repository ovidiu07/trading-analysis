# DT UT Analyzer · Phase 3

[Phase 4 Feature Ledger](FEATURE_LEDGER.md) extends this app with a separate UT4 import and versioned decision snapshots. The Phase 3 CSV and review workflows below remain available.

The analyzer is a local Python 3.10+ and SQLite app. It has no package installation step. Run this from the trading-analysis root on the Mac.

```sh
python3 -B research/ut-crossing/analyzer.py serve
```

Open [the loopback app](http://127.0.0.1:8765/). Keep the process running while using the browser. Stop a Terminal launch with **Control-C**. For a background launch, find the listening process with `lsof -nP -iTCP:8765 -sTCP:LISTEN` and send `kill -INT PID` only after confirming the listener is the analyzer. Relaunch the same command to reopen your history and reviews. The database is at `~/Library/Application Support/DT UT Analyzer/analysis.sqlite3`. Use the global `--db /absolute/path.sqlite3` argument before the subcommand for a separate database. Use `serve --port 8766` for a second instance.

The app binds to 127.0.0.1 and validates the exact Host, same-origin POSTs and a per-process form token. It serves only local styles and scripts. It assumes the Mac and browser profile are trusted. Keep the loopback binding and use a local, private SQLite file. Opening a second instance on a different port does not isolate its data unless it also uses a different database path.

## Baseline and new evidence

A basic installation needs no market data. The optional Phase 1 import requires the original export and unchanged local manifest. Start with both paths set and open **Import → Preview matched Phase 1 CSV → Apply import**.

```sh
python3 -B research/ut-crossing/analyzer.py serve \
  --phase1-export "$PHASE1_EXPORT" --phase1-manifest "$PHASE1_MANIFEST"
```

The app verifies the original manifest checksum, the export checksum, and the frozen preset. Its legacy lane is for descriptive reporting and discretionary review. It contains no decision-time context and contributes no observations to the cohort estimator. Existing imported databases can be read with the ordinary launch command. The source distribution leaves the export, manifest, and generated reports local.

For an eligible new dataset, register the dataset under **Datasets**, selecting the preset and the historical, Replay or live evidence environment. Record a stable source/run reference, evidence provenance and usage rights. Provide a matched run for each RR. The app supplies separate 1.5R and 2R identities, and can register an additional RR using the same baseline configuration. Registering a preset creates no observations. Returning to an existing dataset opens its previous history and reviews.

Use **Import → Download CSV header** for the selected dataset. Choose a file or paste the CSV. Attest to the records, then preview and apply. The app checks consistency against scope and existing records. It cannot verify a broker's claim or an agreement independently. Use reliable records and permission for the chosen use. Required evidence and fields are described below.

| Fields | Meaning |
| --- | --- |
| `dataset_id`, `preset_id`, `environment`, `symbol`, `interval_minutes` | Exact dataset and execution lineage. Match every row to the selected scope and configuration. |
| `trade_id`, `setup_at`, `side`, `precision` | Stable source trade identifier, verified decision timestamp, long/short, and bar/second timing precision. |
| `fill_at`, `fill_price`, `quantity`, `fill_evidence` | Verifiable actual entry fill details and a local source reference. |
| `close_at`, `available_at`, `outcome`, `net_usd`, `exit_price`, `outcome_evidence` | Verified closure, when the evidence was available, TP/SL/OTHER/UNKNOWN reason, after-cost USD, optional exit price and evidence. Leave these six fields blank for open trades. A closed record can leave net USD unknown. |
| `setup_id` | Optional explicit numeric ID for a manual setup in the same dataset. Side, setup time, precision and supplied known fields must match. |
| `planned_entry`, `stop`, `target` | Optional prices known at the setup. Fill and exit prices are distinct. Store the source values. |
| `session`, `atr_pct`, `flip_delay`, `context_at`, `context_source` | Optional decision-time context, provenance and its time. See the cohort rules below. |

CSV timestamps require explicit offsets or UTC `Z`. The app stores UTC and displays Europe/Bucharest with the actual offset. For manual times, an offset is required to resolve the ambiguous autumn hour. Bare nonexistent spring times are rejected. Bar-precision event times have to be on the preset grid. Submit open and later closed rows in source order. The close reuses the same source ID and exact fill details. Repeated evidence is idempotent. Scope mismatches, conflicting outcome revisions, same-time alternative IDs and overlapping positions are audited. Applying a batch checks it again and writes only valid rows. The audit JSON contains the complete results of each row. Pending preview data remain local in SQLite until application.

## Review and statistics

**Trades** filters by side, objective result, review status, Bucharest entry/decision date or ID. On a detail page, use **Good** or **Not good**, optional reason tags and notes, or **Clear review**. Each edit appends a revision. The objective result and the frozen activation record stay immutable. **Statistics → Discretionary reviews** cross-tabulates the current judgments and objective results, including unfilled setups. A review is an after-the-fact judgment and is never part of a cohort calculation.

In a Replay or live dataset, use **Register setup** before you know the result. Enter the Replay/decision time, side, and known fields. The new record is unfilled. Attach verified fills with the explicit `setup_id` from its detail page. The importer validates that link and preserves the original review and decision record. The app never tries to match by the nearest time.

The two measures have different denominators.

- **Target before stop** uses reported TP and SL among verified closed outcomes. Other, Unknown, open and unfilled are excluded. The outcome reason comes from source evidence, independently of P&L sign.
- **Net profitable after costs** uses strictly positive net USD among verified closes with valid after-cost results, including Other and Unknown exits when net is known. Break-even closes are in the denominator. The after-cost result depends on the evidenced costs of that dataset.
- **Negative-net streak** follows verified closes by exit time. Break-even or positive net resets it. Missing net breaks the known sequence and makes displayed streaks lower bounds. The largest count of negative-net fills on a Bucharest entry date is shown separately.
- **Uncertainty** is shown as a 95% Wilson interval for the sample proportion. It assumes independent observations. Trading fills can be dependent, so neither the interval nor the share establishes a prospective edge.

Each eligible activation is scored once. Both close time and evidence availability must strictly precede the activation. If either side has bar precision, closes or availability in the activation bar are excluded. A live estimate also requires local receipt before the activation. A retrospectively imported live fill without an existing activation gets no retroactive stamp. Reconstructed Replay datasets use attested event-time evidence. A batch can include earlier and later trades. The timestamp rules are applied per activation. A later batch can update the current statistics and cannot rewrite older snapshots.

Decision context must be known by the setup and before any fill. Session is the observed preset window ID W1–W4 or `outside`. ATR is the reported ATR(14) in price units divided by the recorded decision reference price, multiplied by 100. Fixed bins are below 0.10%, 0.10% to below 0.25%, and at least 0.25%. Flip delay is bars from price cross to confirmed UT flip. Fixed bins are 0, 1–2 and 3–5 bars for the baseline. The three fields and same side form a context cohort. Each measure independently uses that cohort if it meets the adjustable minimum, then side, then pooled within the one dataset. The default minimum is 30. The page shows the chosen denominator, fallback counts, and insufficient status. A current conditions view takes optional manual context in **Statistics**. It does not get market data from Pine. Register a setup to preserve the conditions and freeze its estimate.

## Synthetic walkthrough

Run the demo in a separate disposable directory. This fixture has two RR datasets with generated outcomes.

```sh
demo_path="$(mktemp -d)/demo.sqlite3"
python3 -B research/ut-crossing/analyzer.py --db "$demo_path" demo
python3 -B research/ut-crossing/analyzer.py --db "$demo_path" serve --port 8766
```

Open [the disposable app](http://127.0.0.1:8766/) while it is running. In **Synthetic Replay · 1.5R**, register a long setup at `2025-08-01 04:05+03:00` with session W1, ATR percent 0.18, flip delay 1, context time `2025-08-01 04:04+03:00` and a synthetic source note. The frozen context cohort shows 18/45 TP and 13/45 net profitable. In Statistics with blank context, the short cohorts fall back to the pooled sample because there are only nine prior shorts. Try tagging Good on a loss and Not good on a win. The dataset switch shows an independent 2R queue.

## Backup and restore

The dataset's **Audit JSON** exports its provenance, ledger, snapshots, revisions and import audit for local inspection. For a restorable copy, use the SQLite backup command. It takes a consistent SQLite snapshot even with the analyzer open. Both backup and restore refuse to overwrite a file.

```sh
python3 -B research/ut-crossing/analyzer.py backup \
  "$BACKUP_FILE"

python3 -B research/ut-crossing/analyzer.py \
  --db "$RESTORED_DB" restore \
  "$BACKUP_FILE"
```

Launch with `--db` pointing to the restored file and check the dataset and revision counts before switching to it. Keep raw CSV, SQLite files, backups and audit JSON local and outside Git. There is no chart-to-local sync, broker connection, background import, alert or order control.

Run the analyzer, reporting, Replay and Feature Ledger tests.

```sh
python3 -B -m unittest discover -s research/ut-crossing -v
```
