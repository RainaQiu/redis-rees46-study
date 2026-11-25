import csv
import io
import json
import sqlite3
import sys
import tempfile
import unittest
import uuid
from contextlib import closing, redirect_stdout
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch



PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))

import benchmark  # noqa: E402
import cache_service  # noqa: E402


def _write_selection(path: Path, count: int = 10) -> None:
    start = date(2020, 1, 1)
    keys = []
    for index in range(count):
        key_start = start + timedelta(days=index)
        keys.append(
            {
                "brand": f"brand-{index + 1}",
                "start_date": key_start.isoformat(),
                "end_date": (key_start + timedelta(days=30)).isoformat(),
            }
        )
    path.write_text(json.dumps({"keys": keys}), encoding="utf-8")


def _create_database(path: Path, count: int = 10) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE events_raw (
            event_type TEXT NOT NULL,
            brand TEXT NOT NULL,
            event_date TEXT NOT NULL,
            product_id INTEGER NOT NULL,
            price_cents INTEGER NOT NULL
        );
        CREATE TABLE daily_brand_metrics (
            event_date TEXT NOT NULL,
            brand TEXT NOT NULL,
            purchase_event_count INTEGER NOT NULL,
            purchase_value_cents INTEGER NOT NULL,
            PRIMARY KEY (event_date, brand)
        );
        CREATE TABLE daily_brand_product_metrics (
            event_date TEXT NOT NULL,
            brand TEXT NOT NULL,
            product_id INTEGER NOT NULL,
            purchase_event_count INTEGER NOT NULL,
            purchase_value_cents INTEGER NOT NULL,
            PRIMARY KEY (event_date, brand, product_id)
        );
        """
    )
    start = date(2020, 1, 1)
    rows = [
        (
            "purchase",
            f"brand-{index + 1}",
            (start + timedelta(days=index)).isoformat(),
            1000 + index,
            10000 + index,
        )
        for index in range(count)
    ]
    conn.executemany("INSERT INTO events_raw VALUES (?, ?, ?, ?, ?)", rows)
    conn.execute(
        """
        INSERT INTO daily_brand_metrics
        SELECT event_date, brand, COUNT(*), SUM(price_cents)
        FROM events_raw GROUP BY event_date, brand
        """
    )
    conn.execute(
        """
        INSERT INTO daily_brand_product_metrics
        SELECT event_date, brand, product_id, COUNT(*), SUM(price_cents)
        FROM events_raw GROUP BY event_date, brand, product_id
        """
    )
    conn.commit()
    conn.close()


class BenchmarkTests(unittest.TestCase):
    def test_workload_refuses_existing_output(self):
        """Catches replacing immutable workload evidence on a repeated command."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            selection, workload = root / "selection.json", root / "workload.csv"
            _write_selection(selection)
            workload.write_text("retained workload", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                benchmark.generate_workload(selection, workload, total_requests=100)
            self.assertEqual(workload.read_text(encoding="utf-8"), "retained workload")

    def test_formal_rejects_workload_beyond_max_end_date(self):
        """Catches checking only the timed prefix or reaching output before rejecting dates."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            selection = root / "selection.json"
            workload = root / "workload.csv"
            _write_selection(selection)
            benchmark.generate_workload(selection, workload, total_requests=100)
            rows = list(csv.DictReader(io.StringIO(workload.read_text(encoding="utf-8"))))
            rows[-1].update(start_date="2020-02-01", end_date_exclusive="2020-03-02")
            with workload.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=benchmark.WORKLOAD_FIELDS)
                writer.writeheader()
                writer.writerows(rows)
            with self.assertRaisesRegex(ValueError, "max_end_date_exclusive"):
                benchmark.run_formal_benchmark(
                    {}, workload, None, {}, "bounded", 1, 1, 3,
                    root / "raw.csv", root / "summary.csv",
                    max_end_date_exclusive="2020-03-01",
                )
            self.assertFalse((root / "raw.csv").exists())
            self.assertFalse((root / "summary.csv").exists())

    def test_formal_uses_explicit_run_id(self):
        """Catches the formal CLI ignoring --run-id in output and Redis namespaces."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "data").mkdir()
            (root / "configs").mkdir()
            (root / "configs/experiment.yaml").write_bytes((PROJECT / "configs/experiment.yaml").read_bytes())
            for scale in ("S", "M", "L"):
                database = root / "data" / f"rees46_{scale}.db"
                _create_database(database)
                with closing(sqlite3.connect(database)) as conn:
                    conn.execute("PRAGMA journal_mode=WAL")
                    conn.execute("CREATE TABLE build_metadata (key TEXT PRIMARY KEY, value TEXT)")
                    conn.executemany("INSERT INTO build_metadata VALUES (?, ?)", [("scale", scale), ("complete", "true")])
                    conn.commit()
            selection = root / "selection.json"
            workload = root / "workload.csv"
            _write_selection(selection)
            benchmark.generate_workload(selection, workload, total_requests=100)
            run_id = f"test-c3b-{uuid.uuid4().hex}"
            arguments = ["benchmark.py", "--formal", "--workload", str(workload),
                         "--request-count", "2", "--warmup-count", "1", "--repeats", "3",
                         "--run-id", run_id, "--output-dir", str(root / "output")]
            with patch.object(benchmark, "__file__", str(root / "src/benchmark.py")), \
                    patch.object(sys, "argv", arguments), redirect_stdout(io.StringIO()):
                self.assertEqual(benchmark.main(), 0)
            with (root / "output/benchmark_summary.csv").open(encoding="utf-8", newline="") as stream:
                summaries = list(csv.DictReader(stream))
            self.assertEqual(len(summaries), 54)
            self.assertEqual({row["run_id"] for row in summaries}, {run_id})
            self.assertTrue(all(row["namespace"].startswith(run_id + "-") for row in summaries))
            with (root / "output/benchmark_raw.csv").open(encoding="utf-8", newline="") as stream:
                self.assertEqual({row["run_id"] for row in csv.DictReader(stream)}, {run_id})

    def test_smoke_refuses_existing_output_before_execution(self):
        """Catches overwriting a smoke evidence file or partially creating its companion."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            raw, summary = root / "raw.csv", root / "summary.csv"
            summary.write_text("retained evidence", encoding="utf-8")
            selection, workload, database = root / "selection.json", root / "workload.csv", root / "fixture.db"
            _write_selection(selection)
            _create_database(database)
            benchmark.generate_workload(selection, workload, total_requests=100)
            with cache_service.create_redis_client() as client:
                with self.assertRaises(FileExistsError):
                    benchmark.run_smoke_benchmark(database, workload, client, "S", "test-no-overwrite", 60,
                                                  2, 1, raw, summary)
            self.assertFalse(raw.exists())
            self.assertEqual(summary.read_text(encoding="utf-8"), "retained evidence")

    def test_workload_is_repeatable_and_exactly_seventy_percent_hot(self):
        """Catches nondeterminism or a hot-key mix that drifts from the declared design."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            selection = root / "selection.json"
            output = root / "query_workload.csv"
            _write_selection(selection)

            first = benchmark.generate_workload(
                selection, output, seed=46046, total_requests=100, block_size=100
            )
            first_bytes = output.read_bytes()
            second_output = root / "repeat_workload.csv"
            second = benchmark.generate_workload(
                selection, second_output, seed=46046, total_requests=100, block_size=100
            )

            self.assertEqual(first, second)
            self.assertEqual(first_bytes, second_output.read_bytes())
            self.assertEqual(len(first), 100)
            self.assertEqual(sum(row["traffic_class"] == "hot" for row in first), 70)
            self.assertEqual(sum(row["traffic_class"] == "tail" for row in first), 30)
            self.assertEqual({row["query_key_id"] for row in first if row["traffic_class"] == "hot"}, {1, 2})
            self.assertEqual({row["query_key_id"] for row in first}, set(range(1, 11)))
            self.assertEqual([row["request_id"] for row in first], list(range(1, 101)))

    def test_smoke_runs_six_fair_groups_and_records_correct_responses(self):
        """Catches unequal sequences, missing groups, response drift, or unlogged errors."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            selection = root / "selection.json"
            workload = root / "query_workload.csv"
            database = root / "fixture.db"
            raw_output = root / "smoke_raw.csv"
            summary_output = root / "smoke_summary.csv"
            _write_selection(selection)
            _create_database(database)
            benchmark.generate_workload(
                selection, workload, seed=46046, total_requests=100, block_size=100
            )
            redis_client = cache_service.create_redis_client()
            redis_client.ping()
            run_id = f"test-b6-{uuid.uuid4().hex}"
            try:
                raw_rows, summaries = benchmark.run_smoke_benchmark(
                    database_path=database,
                    workload_path=workload,
                    redis_client=redis_client,
                    scale="S",
                    run_id=run_id,
                    ttl_seconds=60,
                    request_count=4,
                    warmup_count=2,
                    raw_output_path=raw_output,
                    summary_output_path=summary_output,
                )

                self.assertEqual(len(summaries), 6)
                self.assertEqual(len(raw_rows), 36)
                self.assertTrue(raw_output.exists())
                self.assertTrue(summary_output.exists())
                self.assertEqual([row["execution_order"] for row in summaries], list(range(1, 7)))
                self.assertEqual({row["timed_requests"] for row in summaries}, {4})
                self.assertEqual({row["warmup_requests"] for row in summaries}, {2})
                self.assertEqual({row["errors"] for row in summaries}, {0})
                self.assertEqual({row["response_mismatches"] for row in summaries}, {0})
                self.assertEqual(len({row["workload_sequence_sha256"] for row in summaries}), 1)
                self.assertEqual(len({row["namespace"] for row in summaries}), 6)

                timed_by_group = {}
                for row in raw_rows:
                    if row["phase"] == "timed":
                        timed_by_group.setdefault(row["group_id"], []).append(
                            (
                                row["request_id"],
                                row["brand"],
                                row["start_date"],
                                row["end_date_exclusive"],
                                row["k"],
                            )
                        )
                self.assertEqual(len(timed_by_group), 6)
                self.assertEqual(len({tuple(sequence) for sequence in timed_by_group.values()}), 1)

                digests = {}
                for row in raw_rows:
                    if row["phase"] == "timed":
                        digests.setdefault((row["query_type"], row["request_id"]), set()).add(
                            row["response_sha256"]
                        )
                self.assertTrue(all(len(values) == 1 for values in digests.values()))

                cache_summaries = [row for row in summaries if row["query_path"] == "cache"]
                self.assertTrue(all(
                    row["cache_hits"] + row["cache_misses"] == 4 for row in cache_summaries
                ))
                self.assertEqual(
                    list(redis_client.scan_iter(match=f"rees46:{run_id}:*", count=1000)), []
                )
            finally:
                leftovers = list(redis_client.scan_iter(match=f"rees46:{run_id}:*", count=1000))
                if leftovers:
                    redis_client.delete(*leftovers)
                redis_client.close()


if __name__ == "__main__":
    unittest.main()
