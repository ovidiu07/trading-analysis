import hashlib
import json
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from report import preset_id
from verify_replay import compare, describe, pair_rows, prior_share

HERE = Path(__file__).parent
ZONE = ZoneInfo("Europe/Bucharest")


def leg(n, kind, stamp, tag, price="12.000", quantity="2.00", net="0.00"):
    return {
        "Trade number": str(n), "Type": kind, "Date and time": stamp, "Signal": tag,
        "Price USD": price, "Size (qty)": quantity, "Net PnL USD": net,
        "Commission USD": "0.06", "Cumulative PnL USD": net,
    }


def observed_exit(n, stamp, side, reason, net):
    fill = (f"Exit {side}", stamp, reason, "12", "2", net, "0.06", net)
    return n, datetime.fromisoformat(stamp), fill


class ReplayTests(unittest.TestCase):
    def test_exact_frozen_core_with_preset_defaults(self):
        pine = HERE / "DT-UT-Crossing-Baseline-v7.pine"
        self.assertEqual(hashlib.sha256(pine.read_bytes()).hexdigest(),
                         "b61f511fb9aac6d4e6fa36f06191f4dd5ce280f84f58f07ec388f22829c78c74")
        preset = HERE / "preset-v1.json"
        self.assertEqual(preset_id(json.loads(preset.read_text())),
                         "dt-ut-crossing:2054e7fd35df70287086e49181fa1fedd43909568ea8736ee943659b01f62105")
        variant = (HERE / "DT-UT-Crossing-Baseline-v7-Replay-Analytics.pine").read_text()
        core, analytics = variant.split("\n// Read-only analytics.", 1)
        expected = pine.read_text()
        for original, new in (
            ('strategy("DT UT Crossing Baseline",', 'strategy("DT UT Crossing Baseline v7 · Replay Analytics",'),
            ('max_lines_count=100,', 'max_lines_count=100, max_labels_count=200,'),
            ('margin_long=2, margin_short=2,', 'margin_long=1, margin_short=1, default_qty_type=strategy.percent_of_equity, default_qty_value=100, use_bar_magnifier=true, backtest_fill_limits_assumption=0,'),
            ('input.string("UTC+2","Schedule time zone"', 'input.string("Europe/Bucharest","Schedule time zone"'),
            ('input.session("0000-1400"', 'input.session("0400-0715"'),
            ('input.session("1700-0000"', 'input.session("1630-2300"'),
            ('input.bool(false,"Window 3"', 'input.bool(true,"Window 3"'),
            ('input.session("0900-1200"', 'input.session("1100-1315"'),
            ('input.bool(true,"Tue"', 'input.bool(false,"Tue"'),
            ('input.bool(true,"Fri"', 'input.bool(false,"Fri"'),
        ):
            self.assertEqual(expected.count(original), 1)
            expected = expected.replace(original, new)
        self.assertEqual(core, expected)
        for command in ("strategy.entry(", "strategy.exit(", "strategy.close(", "strategy.order(", "strategy.cancel(", "alert("):
            self.assertNotIn(command, analytics)

    def test_first_activation_fallback_and_strict_prior_bars(self):
        stamp = datetime.fromisoformat("2026-12-21T22:10+02:00")
        self.assertEqual(prior_share([], stamp, "short", 2), ("not enough data", 0, 0))
        prior = [
            observed_exit(0, "2026-12-21T21:40+02:00", "long", "Long TP", "-1"),
            observed_exit(1, "2026-12-21T22:00+02:00", "short", "Short SL", "1"),
            observed_exit(2, "2026-12-21T22:05+02:00", "long", "Long TP", "2"),
            observed_exit(3, "2026-12-21T22:05+02:00", "short", "Long TP", "3"),
        ]
        late_and_same_bar = [
            observed_exit(4, "2026-12-21T22:10+02:00", "short", "Short TP", "4"),
            observed_exit(5, "2026-12-21T22:14+02:00", "short", "Short TP", "5"),
            observed_exit(6, "2026-12-21T22:15+02:00", "short", "Short SL", "-2"),
        ]
        for tape in (prior, prior + late_and_same_bar):
            self.assertEqual(prior_share(tape, stamp, "long", 2), ("long", 2, 2))
            self.assertEqual(prior_share(tape, stamp, "short", 2), ("pooled", 2, 3))
            self.assertEqual(prior_share(tape, stamp, "short", 4), ("not enough data", 2, 3))
        self.assertEqual(prior_share(prior + late_and_same_bar,
                                     datetime.fromisoformat("2026-12-21T22:15+02:00"),
                                     "short", 2), ("short", 2, 3))

    def test_parity_excludes_open_marks_but_includes_actual_open_fill(self):
        entry = leg(1, "Entry short", "2026-12-21 22:10", "UT Short")
        placeholder = leg(1, "Exit short", "Open", "Open", price="—")
        frozen = pair_rows([entry, placeholder])
        compare(frozen, pair_rows([{**entry, "Net PnL USD": "-9.23"}, placeholder]))
        for field in ("Date and time", "Price USD", "Size (qty)", "Signal"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "differs at trade 1"):
                compare(frozen, pair_rows([{**entry, field: "22.00"}]))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            pair_rows([entry, entry, placeholder])

    def test_net_streak_and_exit_reason_are_independent(self):
        rows = []
        for n, net, tag in [(1, "-0.03", "Long TP"), (2, "-9.00", "Long SL"),
                            (3, "0", "Other"), (4, "-0.50", "Other")]:
            rows.extend([
                leg(n, "Entry long", f"2026-12-21 16:{30 + n * 5}", "UT Long", net=net),
                leg(n, "Exit long", f"2026-12-21 16:{30 + n * 5}", tag, net=net),
            ])
        paired = pair_rows(rows)
        report = describe(paired, ZONE, 2)
        self.assertEqual((report["tp"], report["sl"], report["other"]), (1, 1, 2))
        self.assertEqual((report["consecutive_negative_net_current"],
                          report["consecutive_negative_net_max"]), (1, 2))
        self.assertEqual(report["same_bar_round_trips"], 4)
        self.assertEqual(report["entry_during_previous_trade"], 0)
        changed = [{**row, "Net PnL USD": "-0.04"} if row["Trade number"] == "1" else row for row in rows]
        with self.assertRaisesRegex(ValueError, "differs at trade 1"):
            compare(paired, pair_rows(changed))


if __name__ == "__main__":
    unittest.main()
