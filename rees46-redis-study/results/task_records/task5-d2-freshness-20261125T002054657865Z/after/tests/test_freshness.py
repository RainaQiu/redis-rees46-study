import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
import uuid
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))
import cache_service
import prepare_freshness
from tests.test_prepare_freshness import _selection_fixture

try:
    import freshness
except ModuleNotFoundError as exc:
    if exc.name != "freshness":
        raise
    freshness = None


def _fixture(root):
    t0, truth, heldout = _selection_fixture(root)
    with closing(sqlite3.connect(t0)) as conn:
        conn.executemany("INSERT INTO build_metadata VALUES (?,?)", [("freshness_state", "T0"), ("immutable_snapshot", "true")])
        conn.commit()
    selection = {"keys": prepare_freshness.select_affected_keys(t0, truth, heldout, q1_count=1, q2_count=1),
                 "truth_source": str(truth)}
    return t0, truth, heldout, selection


def _state(path):
    with closing(sqlite3.connect(path)) as conn:
        return {"raw": conn.execute("SELECT * FROM events_raw ORDER BY source_file,source_row_number").fetchall(),
                "brand": conn.execute("SELECT * FROM daily_brand_metrics ORDER BY event_date,brand").fetchall(),
                "product": conn.execute("SELECT * FROM daily_brand_product_metrics ORDER BY event_date,brand,product_id").fetchall(),
                "metadata": dict(conn.execute("SELECT key,value FROM build_metadata"))}


class FreshnessTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(freshness, "D2 freshness module is not implemented")

    def test_copy_refuses_existing_working_database_and_orphan_sidecar(self):
        """Catches replacing an earlier working copy or an unknown WAL/SHM state."""
        for suffix in ("", "-wal", "-shm"):
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                conflict = Path(str(root / "working.db") + suffix)
                conflict.write_bytes(b"preserve")
                with self.assertRaises(FileExistsError):
                    freshness.copy_t0_to_working(root / "missing.db", root / "working.db")
                self.assertEqual(conflict.read_bytes(), b"preserve")

    def test_refresh_single_transaction_merges_raw_and_both_aggregate_grains(self):
        """Catches dropping events, missing new aggregate groups, or committing piecemeal."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            t0, truth, heldout, _ = _fixture(root)
            before = hashlib.sha256(t0.read_bytes()).hexdigest()
            working = root / "working.db"
            freshness.copy_t0_to_working(t0, working)
            statements = []
            real_connect = sqlite3.connect
            def observed_connect(*args, **kwargs):
                connection = real_connect(*args, **kwargs)
                connection.set_trace_callback(statements.append)
                return connection
            with patch.object(freshness.sqlite3, "connect", side_effect=observed_connect):
                summary = freshness.apply_heldout_transaction(working, heldout)
            current, expected = _state(working), _state(truth)
            for table in ("raw", "brand", "product"):
                self.assertEqual(current[table], expected[table])
            self.assertEqual(current["metadata"]["freshness_state"], "T1")
            self.assertTrue(summary["committed"])
            self.assertEqual(summary["inserted_events"], 2)
            self.assertEqual(sum(sql.strip().upper() == "BEGIN IMMEDIATE" for sql in statements), 1)
            self.assertEqual(sum(sql.strip().upper() == "COMMIT" for sql in statements), 1)
            self.assertEqual(hashlib.sha256(t0.read_bytes()).hexdigest(), before)
            with self.assertRaises(ValueError):
                freshness.apply_heldout_transaction(working, heldout)

    def test_refresh_failure_rolls_back_raw_brand_aggregate_and_state(self):
        """Catches a partial refresh when the product aggregation update fails."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            t0, _, heldout, _ = _fixture(root)
            working = root / "working.db"
            freshness.copy_t0_to_working(t0, working)
            with closing(sqlite3.connect(working)) as conn:
                conn.execute("CREATE TRIGGER fail_product BEFORE INSERT ON daily_brand_product_metrics BEGIN SELECT RAISE(ABORT,'injected product failure'); END")
                conn.commit()
            before = _state(working)
            with self.assertRaisesRegex(sqlite3.DatabaseError, "injected product failure"):
                freshness.apply_heldout_transaction(working, heldout)
            self.assertEqual(_state(working), before)

    def test_protocol_records_miss_hit_stale_valid_ttl_exact_del_and_fresh_repopulation(self):
        """Catches TTL-only returning fresh data or wrong DEL/backend/refill behavior."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            t0, truth, heldout, selection = _fixture(root)
            working = root / "working.db"
            freshness.copy_t0_to_working(t0, working)
            namespace = f"test-d2-{uuid.uuid4().hex}"
            sentinel = f"rees46:outside-{uuid.uuid4().hex}"
            with cache_service.create_redis_client() as client:
                client.setex(sentinel, 120, b"keep")
                try:
                    rows, summary = freshness.execute_freshness_protocol(working, selection, client, namespace,
                        ttl_seconds=120, heldout_database=heldout, sentinel_key=sentinel, sentinel_value=b"keep")
                    self.assertTrue(summary["passed"])
                    self.assertEqual(summary["affected_key_count"], 2)
                    self.assertEqual(summary["stale_before"], 2)
                    self.assertEqual(summary["stale_after"], 0)
                    self.assertEqual(summary["deleted_keys_total"], 2)
                    self.assertEqual(summary["repopulation_miss_count_total"], 2)
                    for row in rows:
                        self.assertFalse(row["t0_first_hit"])
                        self.assertTrue(row["t0_second_hit"])
                        self.assertTrue(row["t2_hit"] and row["t2_equals_t0"])
                        self.assertFalse(row["t2_equals_t1"])
                        self.assertGreater(row["t2_ttl"], 0)
                        self.assertGreater(row["t3_ttl_before_del"], 0)
                        self.assertEqual(row["t2_backend_queries"], 0)
                        self.assertEqual(row["deleted"], 1)
                        self.assertFalse(row["t4_first_hit"])
                        self.assertEqual(row["t4_first_backend_queries"], 1)
                        self.assertTrue(row["t4_first_equals_truth"])
                        self.assertTrue(row["t4_second_hit"] and row["t4_second_equals_truth"])
                        self.assertEqual(row["t4_second_backend_queries"], 0)
                    self.assertEqual(client.get(sentinel), b"keep")
                    self.assertEqual(list(client.scan_iter(match=f"rees46:{namespace}:*")), [])
                    self.assertTrue(summary["sentinel_preserved_after_cleanup"])
                    self.assertEqual(summary["namespace_leftovers"], 0)
                finally:
                    client.delete(sentinel)
            self.assertEqual(_state(working)["raw"], _state(truth)["raw"])

    def test_expired_ttl_stops_before_invalidation_and_preserves_invalid_evidence(self):
        """Catches treating an expiry/repopulation as successful precise invalidation."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            t0, _, heldout, selection = _fixture(root)
            working = root / "working.db"
            freshness.copy_t0_to_working(t0, working)
            namespace = f"test-d2-expiry-{uuid.uuid4().hex}"
            sentinel = f"rees46:outside-{uuid.uuid4().hex}"
            with cache_service.create_redis_client() as client:
                client.setex(sentinel, 120, b"keep")
                actual_refresh = freshness.apply_heldout_transaction
                def refresh_then_expire(*args, **kwargs):
                    result = actual_refresh(*args, **kwargs)
                    key = selection["keys"][0]
                    request = cache_service.normalize_request(key["query_type"], key["brand"], key["start_date"], key["end_date_exclusive"], key["k"])
                    client.expire(cache_service.build_cache_key(namespace, "M", "v1", request), 0)
                    return result
                try:
                    with patch.object(freshness, "apply_heldout_transaction", side_effect=refresh_then_expire):
                        rows, summary = freshness.execute_freshness_protocol(working, selection, client, namespace,
                            ttl_seconds=120, heldout_database=heldout, sentinel_key=sentinel, sentinel_value=b"keep")
                    self.assertFalse(summary["passed"])
                    self.assertEqual(summary["status"], "invalid_ttl_expired")
                    self.assertEqual(summary["deleted_keys_total"], 0)
                    self.assertTrue(any(row["t2_ttl"] <= 0 for row in rows))
                    self.assertEqual(client.get(sentinel), b"keep")
                    self.assertEqual(list(client.scan_iter(match=f"rees46:{namespace}:*")), [])
                finally:
                    client.delete(sentinel)

    def test_occupied_namespace_is_not_deleted_or_refreshed(self):
        """Catches clearing keys from an occupied namespace without proven ownership."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            t0, _, heldout, selection = _fixture(root)
            working = root / "working.db"
            freshness.copy_t0_to_working(t0, working)
            namespace = f"test-d2-occupied-{uuid.uuid4().hex}"
            alien = f"rees46:{namespace}:not-owned"
            before = _state(working)
            with cache_service.create_redis_client() as client:
                client.setex(alien, 120, b"preserve")
                try:
                    with self.assertRaises(ValueError):
                        freshness.execute_freshness_protocol(working, selection, client, namespace,
                                                              heldout_database=heldout)
                    self.assertEqual(client.get(alien), b"preserve")
                finally:
                    client.delete(alien)
            self.assertEqual(_state(working), before)

    def test_cli_refuses_existing_result_before_copying_working_database(self):
        """Catches starting a run when its CSV or summary would overwrite evidence."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            retained = root / "summary.json"
            retained.write_text("retained", encoding="utf-8")
            args = ["freshness.py", "--t0-database", str(root / "missing.db"), "--working-database", str(root / "working.db"),
                    "--output", str(root / "results.csv"), "--summary-output", str(retained)]
            with patch.object(sys, "argv", args), self.assertRaises(FileExistsError):
                freshness.main()
            self.assertFalse((root / "working.db").exists())
            self.assertEqual(retained.read_text(encoding="utf-8"), "retained")
