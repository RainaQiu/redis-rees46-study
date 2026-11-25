import csv
import json
import sqlite3
import sys
import tempfile
import unittest
import uuid
from contextlib import closing
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))

import benchmark
import cache_service
import queries
from tests.test_benchmark import _create_database

try:
    import window_benchmark
except ModuleNotFoundError as exc:
    if exc.name != "window_benchmark":
        raise
    window_benchmark = None


def _window_fixture(path, count=30):
    _create_database(path, count)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        for table in ("events_raw", "daily_brand_metrics", "daily_brand_product_metrics"):
            conn.execute(f"DELETE FROM {table}")
        events = []
        for index in range(count):
            brand = f"brand-{index + 1:02d}"
            events += [("purchase", brand, "2019-12-02", 100 + index, 1000 + index),
                       ("purchase", brand, "2020-02-23", 200 + index, 2000 + index),
                       ("purchase", brand, "2020-03-01", 300 + index, 9000 + index)]
        events += [("purchase", "__unknown__", "2020-02-29", 1, 10),
                   ("purchase", "long-only", "2019-12-15", 2, 20),
                   ("purchase", "excluded-end", "2020-03-01", 3, 30)]
        conn.executemany("INSERT INTO events_raw VALUES (?,?,?,?,?)", events)
        conn.execute("INSERT INTO daily_brand_metrics SELECT event_date,brand,COUNT(*),SUM(price_cents) FROM events_raw GROUP BY event_date,brand")
        conn.execute("INSERT INTO daily_brand_product_metrics SELECT event_date,brand,product_id,COUNT(*),SUM(price_cents) FROM events_raw GROUP BY event_date,brand,product_id")
        conn.execute("CREATE TABLE build_metadata (key TEXT PRIMARY KEY,value TEXT)")
        conn.executemany("INSERT INTO build_metadata VALUES (?,?)", [("scale", "L"), ("complete", "true")])
        conn.commit()


def _read_csv(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


class WindowBenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(window_benchmark, "C4 window_benchmark module is not implemented")

    def test_common_brands_are_nonempty_in_both_windows_and_seeded(self):
        """Catches selecting long-only, end-exclusive, unknown or nondeterministic brands."""
        with tempfile.TemporaryDirectory() as temp:
            database = Path(temp) / "fixture.db"
            _window_fixture(database)
            with closing(sqlite3.connect(database)) as conn:
                first = window_benchmark.select_common_brands(conn)
                second = window_benchmark.select_common_brands(conn)
                self.assertEqual(first, second)
                self.assertEqual(set(first), {f"brand-{i:02d}" for i in range(1, 31)})
                for brand in first:
                    self.assertEqual(len(queries.top_products(conn, "raw", brand, "2020-02-23", "2020-03-01")), 1)
                    self.assertEqual(len(queries.top_products(conn, "raw", brand, "2019-12-02", "2020-03-01")), 2)

    def test_insufficient_common_brands_stop_instead_of_supplementing(self):
        """Catches relaxing the requirement that all 30 brands exist in both windows."""
        with tempfile.TemporaryDirectory() as temp:
            database = Path(temp) / "fixture.db"
            _window_fixture(database, 29)
            with closing(sqlite3.connect(database)) as conn:
                with self.assertRaisesRegex(ValueError, "29.*30"):
                    window_benchmark.select_common_brands(conn)

    def test_workloads_have_exact_dates_same_brand_order_and_traffic(self):
        """Catches date offsets and different Hot/Tail assignments across windows."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            brands = [f"brand-{i:02d}" for i in range(1, 31)]
            seven = window_benchmark.build_window_workload(brands, 7, "2020-03-01", root / "seven.csv")
            ninety = window_benchmark.build_window_workload(brands, 90, "2020-03-01", root / "ninety.csv")
            self.assertEqual({row["start_date"] for row in seven}, {"2020-02-23"})
            self.assertEqual({row["start_date"] for row in ninety}, {"2019-12-02"})
            self.assertEqual({row["end_date_exclusive"] for row in seven + ninety}, {"2020-03-01"})
            fields = ("request_id", "query_key_id", "traffic_class", "brand", "k")
            self.assertEqual([tuple(row[name] for name in fields) for row in seven],
                             [tuple(row[name] for name in fields) for row in ninety])
            self.assertEqual([row["request_id"] for row in seven], list(range(1, 1001)))
            self.assertEqual(len({row["query_key_id"] for row in seven}), 30)
            self.assertEqual(len({row["query_key_id"] for row in seven if row["traffic_class"] == "hot"}), 6)
            self.assertTrue(all(row["k"] == 20 for row in seven + ninety))
            for start in range(0, 1000, 100):
                self.assertEqual(sum(row["traffic_class"] == "hot" for row in seven[start:start+100]), 70)
            self.assertEqual({row["query_key_id"]: row["brand"] for row in seven}, dict(enumerate(brands, 1)))

    def test_workload_refuses_overwrite_and_out_of_coverage_dates(self):
        """Catches overwriting evidence or treating missing dates as full coverage."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "retained.csv"
            path.write_text("retained evidence", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                window_benchmark.build_window_workload(["alpha", "beta"], 7, "2020-03-01", path)
            self.assertEqual(path.read_text(encoding="utf-8"), "retained evidence")
            for end, days in [("2020-03-02", 7), ("2019-10-02", 90), ("20200301", 7)]:
                with self.subTest(end=end, days=days), self.assertRaises(ValueError):
                    window_benchmark.build_window_workload(["alpha", "beta"], days, end, root / "invalid.csv")
            self.assertFalse((root / "invalid.csv").exists())

    def test_study_runs_only_q2_nine_summaries_each_and_cleans_redis(self):
        """Catches running Q1, missing repeats, warm-cache timing, or leaking owned keys."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            database = root / "fixture.db"
            _window_fixture(database, 3)
            brands = ["brand-01", "brand-02", "brand-03"]
            workloads = {days: root / f"workload_{days}.csv" for days in (7, 90)}
            for days, path in workloads.items():
                window_benchmark.build_window_workload(brands, days, "2020-03-01", path, total_requests=100)
            output = root / "results"
            run_id = f"test-c4-{uuid.uuid4().hex}"
            with cache_service.create_redis_client() as client:
                sentinel = f"rees46:unrelated-{uuid.uuid4().hex}"
                client.setex(sentinel, 60, b"preserve")
                try:
                    self.assertTrue(window_benchmark.run_window_study(database, workloads, client,
                                    repeats=3, warmup_count=2, output_root=output, run_id=run_id))
                    for days in (7, 90):
                        folder = output / f"window_{days}"
                        summary = _read_csv(folder / "benchmark_summary.csv")
                        raw = _read_csv(folder / "benchmark_raw.csv")
                        correct = _read_csv(folder / "validation_results.csv")
                        self.assertEqual(len(correct), 3)
                        self.assertTrue(all(row["passed"] == "True" for row in correct))
                        self.assertEqual(len(summary), 9)
                        self.assertEqual(len(raw), 918)
                        self.assertEqual({row["query_type"] for row in raw}, {"q2"})
                        self.assertEqual({row["errors"] for row in summary}, {"0"})
                        self.assertEqual({row["response_mismatches"] for row in summary}, {"0"})
                        cache = [row for row in summary if row["query_path"] == "cache"]
                        self.assertEqual(len(cache), 3)
                        self.assertTrue(all(row["cache_hits"] == "97" and row["cold_misses"] == row["backend_queries"] == "3" for row in cache))
                    self.assertEqual(list(client.scan_iter(match=f"rees46:{run_id}-*")), [])
                    self.assertEqual(client.get(sentinel), b"preserve")
                finally:
                    client.delete(sentinel)

    def test_study_refuses_any_existing_output_before_writing_other_window(self):
        """Catches a 90-day conflict after starting or overwriting the 7-day study."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = root / "results"
            (output / "window_90").mkdir(parents=True)
            retained = output / "window_90/benchmark_summary.csv"
            retained.write_text("retained evidence", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                window_benchmark.run_window_study(root / "missing.db",
                    {7: root / "seven.csv", 90: root / "ninety.csv"}, None, output_root=output)
            self.assertEqual(retained.read_text(encoding="utf-8"), "retained evidence")
            self.assertFalse((output / "window_7").exists())

    def test_both_windows_are_validated_before_any_timing(self):
        """Catches timing 7 days before discovering a broken 90-day Preagg result."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            database = root / "fixture.db"
            _window_fixture(database, 3)
            with closing(sqlite3.connect(database)) as conn:
                conn.execute("UPDATE daily_brand_product_metrics SET purchase_value_cents=1 WHERE event_date='2019-12-02'")
                conn.commit()
            workloads = {days: root / f"workload_{days}.csv" for days in (7, 90)}
            for days, path in workloads.items():
                window_benchmark.build_window_workload(["brand-01", "brand-02", "brand-03"], days,
                                                      "2020-03-01", path, total_requests=100)
            run_id = f"test-c4-fail-{uuid.uuid4().hex}"
            with cache_service.create_redis_client() as client:
                self.assertFalse(window_benchmark.run_window_study(database, workloads, client,
                                 repeats=3, warmup_count=2, output_root=root / "results", run_id=run_id))
                self.assertEqual(list(client.scan_iter(match=f"rees46:{run_id}-*")), [])
            for days in (7, 90):
                self.assertFalse((root / f"results/window_{days}/benchmark_raw.csv").exists())
            failed = _read_csv(root / "results/window_90/validation_results.csv")
            self.assertTrue(any(row["passed"] == "False" for row in failed))


class RoundQueryRestrictionTests(unittest.TestCase):
    def test_round_runner_rejects_invalid_query_types_before_opening_database(self):
        """Catches invalid/duplicate/empty restrictions silently entering the timing loop."""
        for query_types in ((), ("q3",), ("q2", "q2")):
            with self.subTest(query_types=query_types), self.assertRaises(ValueError):
                benchmark._run_round(Path("missing.db"), [], None, "L", "invalid", 300, 0,
                                     query_types=query_types)
