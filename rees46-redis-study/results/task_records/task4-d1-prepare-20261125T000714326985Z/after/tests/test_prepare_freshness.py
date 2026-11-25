import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))
import aggregate
import prepare
import queries

try:
    import prepare_freshness
except ModuleNotFoundError as exc:
    if exc.name != "prepare_freshness":
        raise
    prepare_freshness = None

CONFIG = prepare.load_config(PROJECT / "configs/experiment.yaml")


def _event(row, brand="alpha", product=1, cents=100, day="2019-12-01", event_type="purchase"):
    return ("fixture.csv", row, day + " 00:00:00", day, event_type, product,
            None, None, brand, cents, None, None)


def _database(path, rows, aggregated=True):
    with closing(sqlite3.connect(path)) as conn:
        prepare.configure_database(conn, CONFIG)
        prepare.create_schema(conn)
        conn.executemany(prepare.INSERT_SQL, rows)
        conn.executemany("INSERT INTO build_metadata VALUES (?,?)", [
            ("complete", "true"), ("scale", "M"), ("seed", "46046"), ("selected_rows", str(len(rows)))])
        conn.commit()
    if aggregated:
        aggregate.build_aggregates(path, CONFIG["sqlite"])


def _selection_fixture(root):
    t0 = root / "t0.db"
    t1 = root / "t1.db"
    heldout = root / "heldout.db"
    initial = [_event(i, "stable-top20", i, 10000) for i in range(1, 21)]
    initial += [_event(21, "changed-top20", 1, 100), _event(22, "unaffected", 1, 100)]
    extra = [_event(1001, "stable-top20", 21, 1), _event(1002, "changed-top20", 1, 25)]
    _database(t0, initial)
    _database(t1, initial + extra)
    _database(heldout, extra, aggregated=False)
    return t0, t1, heldout


class PrepareFreshnessTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(prepare_freshness, "D1 prepare_freshness module is not implemented")

    def test_heldout_identity_matches_fixed_freshness_hash_domain(self):
        """Catches changed separators/domain/seed, process hash, or float-threshold drift."""
        selected = [i for i in range(1, 51) if prepare_freshness.is_heldout_purchase("fixture.csv", i)]
        self.assertEqual(selected, [6, 9, 10, 11, 38, 44, 45])
        self.assertEqual(selected, [i for i in range(1, 51) if prepare_freshness.is_heldout_purchase("fixture.csv", i)])
        self.assertEqual([i for i in range(1, 21) if prepare_freshness.is_heldout_purchase("fixture.csv", i, seed=46047)], [17, 19, 20])
        for fraction in (0, 1, -0.1, float("nan")):
            with self.subTest(fraction=fraction), self.assertRaises(ValueError):
                prepare_freshness.is_heldout_purchase("fixture.csv", 1, fraction=fraction)

    def test_snapshot_is_repeatable_disjoint_conservative_and_source_unchanged(self):
        """Catches missing/duplicated events, discarded non-purchases, bad schemas or M writes."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.db"
            events = [_event(i, product=i % 25, cents=-50 if i == 10 else 100) for i in range(1, 201)]
            events += [_event(201, event_type="view"), _event(202, event_type="cart")]
            _database(source, events)
            before = hashlib.sha256(source.read_bytes()).hexdigest()
            partitions = []
            for label in ("first", "repeat"):
                t0, heldout = root / f"{label}_t0.db", root / f"{label}_heldout.db"
                summary = prepare_freshness.create_freshness_snapshot(source, t0, heldout, CONFIG)
                with closing(sqlite3.connect(t0)) as c0, closing(sqlite3.connect(heldout)) as ch, closing(sqlite3.connect(source)) as cs:
                    initial = set(c0.execute("SELECT source_file,source_row_number FROM events_raw"))
                    excluded = set(ch.execute("SELECT source_file,source_row_number FROM events_raw"))
                    self.assertFalse(initial & excluded)
                    self.assertEqual(initial | excluded, {("fixture.csv", i) for i in range(1, 203)})
                    self.assertEqual(c0.execute("SELECT COUNT(*) FROM events_raw WHERE event_type<>'purchase'").fetchone()[0], 2)
                    self.assertEqual(ch.execute("SELECT COUNT(*) FROM events_raw WHERE event_type<>'purchase'").fetchone()[0], 0)
                    self.assertEqual(c0.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                    self.assertEqual(ch.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                    self.assertEqual(ch.execute("PRAGMA table_info(events_raw)").fetchall(), cs.execute("PRAGMA table_info(events_raw)").fetchall())
                    self.assertEqual(ch.execute("SELECT price_cents FROM events_raw WHERE source_row_number=10").fetchone()[0], -50)
                    self.assertEqual(dict(c0.execute("SELECT key,value FROM build_metadata"))["freshness_state"], "T0")
                    self.assertEqual(dict(c0.execute("SELECT key,value FROM build_metadata"))["complete"], "true")
                    for table in ("daily_brand_metrics", "daily_brand_product_metrics"):
                        raw_totals = c0.execute("SELECT COUNT(*),SUM(price_cents) FROM events_raw WHERE event_type='purchase'").fetchone()
                        agg_totals = c0.execute(f"SELECT SUM(purchase_event_count),SUM(purchase_value_cents) FROM {table}").fetchone()
                        self.assertEqual(raw_totals, agg_totals)
                    partitions.append((initial, excluded))
                self.assertEqual(summary["t0_purchase_count"] + summary["heldout_purchase_count"], 200)
                self.assertEqual(summary["t1_purchase_count"], 200)
                self.assertEqual(summary["source_identity_intersection"], 0)
                self.assertEqual(summary["heldout_missing_from_source"], 0)
            self.assertEqual(partitions[0], partitions[1])
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), before)

    def test_snapshot_refuses_existing_database_or_orphan_sidecar_before_copying(self):
        """Catches replacing old outputs or using a sidecar with unknown provenance."""
        for suffix in ("", "-wal", "-shm"):
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                t0, heldout = root / "t0.db", root / "heldout.db"
                conflict = Path(str(heldout) + suffix)
                conflict.write_bytes(b"retained evidence")
                with self.assertRaises(FileExistsError):
                    prepare_freshness.create_freshness_snapshot(root / "missing.db", t0, heldout, CONFIG)
                self.assertFalse(t0.exists())
                self.assertEqual(conflict.read_bytes(), b"retained evidence")

    def test_selects_changed_q1_and_actual_changed_q2_and_maps_sources(self):
        """Catches choosing unchanged Top20 simply because a heldout purchase exists."""
        with tempfile.TemporaryDirectory() as temp:
            t0, t1, heldout = _selection_fixture(Path(temp))
            keys = prepare_freshness.select_affected_keys(t0, t1, heldout, q1_count=1, q2_count=1)
            self.assertEqual([key["query_type"] for key in keys], ["q1", "q2"])
            self.assertEqual(len({key["key_id"] for key in keys}), 2)
            for key in keys:
                self.assertLessEqual(key["end_date_exclusive"], "2020-03-01")
                self.assertNotEqual(key["t0_response_sha256"], key["t1_response_sha256"])
                self.assertEqual(hashlib.sha256(key["t0_response_json"].encode()).hexdigest(), key["t0_response_sha256"])
                self.assertEqual(key["affected_heldout_event_count"], len(key["heldout_events"]))
                for row in key["heldout_events"]:
                    self.assertEqual(row["brand"], key["brand"])
                    self.assertGreaterEqual(row["event_date"], key["start_date"])
                    self.assertLess(row["event_date"], key["end_date_exclusive"])
            q2 = keys[1]
            self.assertEqual(q2["brand"], "changed-top20")
            self.assertEqual(json.loads(q2["t0_response_json"]), [{"product_id": 1, "purchase_event_count": 1, "purchase_value_cents": 100}])
            self.assertEqual(json.loads(q2["t1_response_json"]), [{"product_id": 1, "purchase_event_count": 2, "purchase_value_cents": 125}])
            self.assertEqual(q2["heldout_events"][0]["source_row_number"], 1002)
            again = prepare_freshness.select_affected_keys(t0, t1, heldout, q1_count=1, q2_count=1)
            self.assertEqual(keys, again)

    def test_insufficient_changed_q2_stops_instead_of_weakening_top20_rule(self):
        """Catches accepting a backend-only change to meet the requested Q2 quota."""
        with tempfile.TemporaryDirectory() as temp:
            t0, t1, heldout = _selection_fixture(Path(temp))
            with self.assertRaisesRegex(ValueError, "q2.*1.*2"):
                prepare_freshness.select_affected_keys(t0, t1, heldout, q1_count=1, q2_count=2)

    def test_selection_rejects_window_past_full_coverage(self):
        """Catches allowing freshness truth windows beyond the dataset end."""
        with tempfile.TemporaryDirectory() as temp:
            t0, t1, heldout = _selection_fixture(Path(temp))
            with self.assertRaises(ValueError):
                prepare_freshness.select_affected_keys(t0, t1, heldout, q1_count=1, q2_count=1,
                                                      max_end_date_exclusive="2020-03-02")

    def test_cli_refuses_existing_result_before_creating_any_database(self):
        """Catches D1 starting a split when one of its four result files already exists."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            retained = root / "summary.json"
            retained.write_text("retained summary", encoding="utf-8")
            args = ["prepare_freshness.py", "--source-database", str(root / "missing.db"),
                    "--t0-database", str(root / "t0.db"), "--heldout-database", str(root / "heldout.db"),
                    "--summary-output", str(retained), "--selection-output", str(root / "selection.json"),
                    "--heldout-id-output", str(root / "ids.csv"), "--mapping-output", str(root / "mapping.csv")]
            with patch.object(sys, "argv", args), self.assertRaises(FileExistsError):
                prepare_freshness.main()
            self.assertEqual(retained.read_text(encoding="utf-8"), "retained summary")
            self.assertFalse((root / "t0.db").exists())
            self.assertFalse((root / "heldout.db").exists())
