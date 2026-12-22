"""Offline regression and evidence-boundary tests for the feature ledger."""
import json
import re
import sqlite3
import tempfile
import unittest
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from analyzer import backup
from feature_lab import bar, evaluate, execution, ms, seed, setup_record
from local_analyzer import features as ft, ingest, store as st
from report import digest

UTC = timezone.utc
ROOT = Path(__file__).parent
VERSION = ROOT / "DT-UT-Crossing-Baseline-v7-Feature-Ledger-v1.pine"
REPLAY = ROOT / "DT-UT-Crossing-Baseline-v7-Replay-Analytics.pine"


class FeaturesTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "feature.sqlite3"
        st.initialize(self.path)
        connections = ExitStack()
        self.addCleanup(connections.close)
        self.conn = connections.enter_context(st.connect(self.path))
        self.at = datetime(2025, 6, 9, 2, 15, tzinfo=UTC)
        self.scope = self.lane("test")

    def lane(self, name, preset=st.FROZEN, mode="reconstructed", kind="synthetic", env="replay"):
        with st.write(self.conn):
            return st.register_dataset(self.conn, name, preset, name, kind, env, name, "Fixture evidence",
                                       "Fixture rights", mode)

    def apply(self, events, scope=None):
        with st.write(self.conn):
            batch = ingest.preview_features(self.conn, scope or self.scope,
                                            "\n".join(st.canonical(row) for row in events), True)
            ingest.apply_import(self.conn, batch)
        return list(self.conn.execute(
            "SELECT status,detail FROM import_rows WHERE import_id=? AND stage='apply' ORDER BY row_number", (batch,)))

    def prediction(self, event):
        row = self.conn.execute("""
            SELECT p.payload,p.setup_id FROM feature_predictions p JOIN feature_setups f USING(setup_id)
            WHERE f.setup_key=? AND f.dataset_id=?
        """, (event["id"], self.scope["id"])).fetchone()
        return json.loads(row["payload"]), row["setup_id"]

    def test_pine_capture_is_read_only_relative_to_tested_replay(self):
        frozen = ROOT / "DT-UT-Crossing-Baseline-v7.pine"
        self.assertEqual(digest(frozen.read_bytes()), "b61f511fb9aac6d4e6fa36f06191f4dd5ce280f84f58f07ec388f22829c78c74")
        self.assertEqual(digest(REPLAY.read_bytes()), "b719a762aeb16e507b4c4d50a1e92e13d85cbd975b2f4356ccad54f639f2ed9c")
        core = re.sub(r"(?ms)^ *// BEGIN UT4[^\n]*\n.*?^ *// END UT4\n", "", VERSION.read_text())
        core = core.replace("v7 · Feature Ledger v1", "v7 · Replay Analytics", 1)
        self.assertEqual(core.strip(), REPLAY.read_text().strip())

    def test_closed_cross_delay_zero_through_five_and_zero_range(self):
        for delay in range(6):
            with self.subTest(delay=delay):
                setup = setup_record(self.scope, self.at, side=1 if delay % 2 else -1, delay=delay)
                data = ft.snapshot(setup, self.scope, setup["at"]//1000, 300)
                self.assertEqual(data["delay"], delay)
                self.assertEqual(data["ut"]["signed_cross_move"]["aligned_usd"], delay)
        setup["decision"] = bar(ms(self.at), zero_range=True)
        setup["decision"][12] = None
        setup["ema"] = None
        setup["volume_type"] = "n/a"
        data = ft.snapshot(setup, self.scope, setup["at"]//1000, 300)
        self.assertIsNone(data["decision"]["body_pct"])
        self.assertIsNone(data["decision"]["aligned_close_location"])
        self.assertIsNone(data["decision"]["relative_volume"])
        self.assertIsNone(ft.bins(data)["base"])
        self.assertIn("confirmed_cisd", data["missing"])
        self.assertIn("pending_cisd", data["missing"])
        setup["delay"] = 6
        with self.assertRaisesRegex(st.Invalid, "flip delay"):
            ft.snapshot(setup, self.scope, setup["at"]//1000, 300)

    def test_htf_and_dst_windows(self):
        setup = setup_record(self.scope, self.at)
        setup["ema"][0] += 3_600_000
        with self.assertRaisesRegex(st.Invalid, "unfinished M30"):
            ft.snapshot(setup, self.scope, setup["at"]//1000, 300)
        schedule = self.scope["config"]["inputs"]["schedule"]
        for when, windows, hour in (("2025-03-28T02:00:00", {"W1": 0}, 4),
                                    ("2025-03-31T01:00:00", {"W1": 0}, 4),
                                    ("2025-03-31T04:14:00", {"W1": 194}, 7),
                                    ("2025-03-31T04:15:00", {}, 7)):
            instant = int(datetime.fromisoformat(when).replace(tzinfo=UTC).timestamp())
            timing = ft.timing(instant, instant, schedule)
            self.assertEqual((timing["windows"], timing["hour"]), (windows, hour))

    def test_immutable_prior_outcome_availability_same_bar_and_retry(self):
        at = ms(self.at)
        older = setup_record(self.scope, at - 900_000)
        current = setup_record(self.scope, at)
        later = setup_record(self.scope, at + 1_200_000)
        fill, close = execution(older, older["at"], at - 300_000, available=at - 120_000)
        records = [older, fill, close, current, later]
        self.assertEqual([r[0] for r in self.apply(records)], ["imported", "linked", "closed", "imported", "imported"])
        self.assertEqual(self.prediction(current)[0]["metrics"]["target"]["n"], 0)
        self.assertEqual(self.prediction(later)[0]["metrics"]["target"]["n"], 1)
        self.assertEqual([r[0] for r in self.apply(records)], ["duplicate"] * len(records))
        late = setup_record(self.scope, at - 2_100_000, -1)
        accepted = self.apply([late, *execution(late, late["at"], late["at"] + 600_000, "SL", 1)])
        self.assertEqual([r[0] for r in accepted], ["imported", "linked", "closed"], [tuple(r) for r in accepted])
        old, item = self.prediction(current)
        self.assertEqual(old["metrics"]["target"]["n"], 0)
        with st.write(self.conn):
            st.review(self.conn, item, "good", [], "Independent judgment", 0)
        self.assertEqual(self.prediction(current)[0], old)
        after = setup_record(self.scope, at + 2_100_000)
        self.apply([after])
        self.assertEqual(self.prediction(after)[0]["metrics"]["target"]["n"], 2)
        changed = dict(current, status="busy")
        self.assertEqual(self.apply([changed])[0][0], "conflict")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
            self.conn.execute("UPDATE feature_predictions SET threshold=1")

    def test_cross_link_overlap_blocked_and_ambiguous_exit(self):
        setup = setup_record(self.scope, self.at)
        at = setup["at"]
        cross = {k: setup[k] for k in ("v", "profile", "source", "preset", "symbol", "seconds", "side")}
        cross.update(kind="cross", at=at-300_000, cross_ms=at-300_000, bar=list(setup["cross"]),
                     id=ft.setup_key(setup["symbol"], 300, 1, at-300_000, 0))
        changed = list(setup["cross"])
        changed[6] += 1
        self.assertEqual([r[0] for r in self.apply([cross, dict(setup, cross=changed)])], ["imported", "conflict"])
        fill, close = execution(setup, at, at+900_000, both_touched=True, order_verified=False)
        self.assertEqual([r[0] for r in self.apply([setup, fill])], ["imported", "linked"])
        overlap = setup_record(self.scope, at+300_000)
        blocked = setup_record(self.scope, at+600_000, status="busy")
        other_fill, _ = execution(overlap, overlap["at"], at+1_500_000, index=1)
        blocked_fill, _ = execution(blocked, blocked["at"], at+1_800_000, index=2)
        self.assertEqual([r[0] for r in self.apply([overlap, other_fill, blocked, blocked_fill, close])],
                         ["imported", "conflict", "imported", "conflict", "closed"])
        self.assertEqual(self.conn.execute("SELECT reason FROM outcomes").fetchone()[0], "UNKNOWN")
        self.assertEqual(self.conn.execute("SELECT count(*) FROM fills").fetchone()[0], 1)
        after = setup_record(self.scope, at+2_100_000)
        self.apply([after])
        scores, _ = self.prediction(after)
        self.assertEqual(scores["metrics"]["target"]["n"], 0)
        self.assertEqual(scores["metrics"]["net"]["n"], 1)

    def test_distinct_rr_and_tradingview_rights(self):
        with st.write(self.conn):
            rr2 = st.register_preset(self.conn, st.with_rr(self.scope["config"], "2"))
        other = self.lane("two", rr2)
        wrong = setup_record(self.scope, self.at)
        self.assertEqual(self.apply([wrong], other)[0][0], "conflict")
        self.assertEqual(self.apply([setup_record(other, self.at)], other)[0][0], "imported")
        wrong["source"] = "tradingview"
        self.assertEqual(self.apply([wrong])[0][0], "conflict")
        tv = self.lane("tv-evidence", mode="descriptive", kind="attested", env="historical")
        self.assertEqual(self.apply([wrong], tv)[0][0], "imported")
        with self.assertRaisesRegex(st.Invalid, "TradingView"):
            evaluate(self.conn, tv)

    def test_live_requires_prior_local_receipt(self):
        live = self.lane("live", mode="live", kind="attested", env="live")
        at = ms(self.at)
        first = setup_record(live, at, source="authorized")
        with patch.object(st, "now", return_value=(at+1_800_000)//1000):
            self.apply([first, *execution(first, at, at+600_000)], live)
        before_receipt = ft.facts_before(self.conn, live, (at+1_200_000)//1000, "bar", st.now())
        after_receipt = ft.facts_before(self.conn, live, (at+3_600_000)//1000, "bar", st.now())
        self.assertEqual((len(before_receipt), len(after_receipt)), (0, 1))

    def test_seal_scope_count_truncation_and_synthetic_evaluation(self):
        event = setup_record(self.scope, self.at)
        at = event["at"]
        seal = {"kind": "coverage", "count": 1, "start": at, "end": at+300_000,
                "chart_left": at-600_000, "sealed_at": at+600_000}
        payload = "\n".join(st.canonical(row) for row in (event, seal))
        self.assertEqual(ft.log_capture(payload), ([event], seal))
        with self.assertRaisesRegex(st.Invalid, "Coverage count differs"):
            ft.log_capture(st.canonical(seal))
        with st.write(self.conn):
            seed(self.conn)
        demo = st.dataset(self.conn, "demo-feature-v1")
        result = evaluate(self.conn, demo)
        self.assertEqual(result["split_results"]["test_frozen_2025"]["eligible_verified_closes"], 18)
        at = int(datetime(2026, 9, 1, tzinfo=UTC).timestamp())
        facts = ft.facts_before(self.conn, demo, at, "bar", st.now())
        event = setup_record(demo, self.at)
        context = ft.bins(ft.snapshot(event, demo, event["at"]//1000, 300))
        self.assertEqual(ft.compare_cohorts(facts, "long", context, 30)["metrics"]["target"]["scope"], "context")
        context["base"] = "absent"
        self.assertEqual(ft.compare_cohorts(facts, "long", context, 30)["metrics"]["target"]["scope"], "long")
        self.assertEqual(ft.compare_cohorts(facts, "short", context, 30)["metrics"]["target"]["scope"], "pooled")

    def test_v2_upgrade_preserves_reviews_and_backup(self):
        event = setup_record(self.scope, self.at)
        self.apply([event])
        _, item = self.prediction(event)
        with st.write(self.conn):
            st.review(self.conn, item, "good", [], "Retained on migration", 0)
            for table in ("feature_predictions", "feature_results", "feature_setups", "feature_events", "feature_lanes"):
                self.conn.execute(f"DROP TABLE {table}")
            self.conn.execute("PRAGMA user_version=2")
        saved = self.path.with_name("before.sqlite3")
        backup(self.path, saved)
        st.initialize(self.path)
        self.assertEqual(self.conn.execute("PRAGMA user_version").fetchone()[0], 3)
        self.assertEqual(self.conn.execute("SELECT notes FROM reviews").fetchone()[0], "Retained on migration")
        with sqlite3.connect(saved) as copied:
            self.assertEqual(copied.execute("PRAGMA user_version").fetchone()[0], 2)


if __name__ == "__main__":
    unittest.main()
