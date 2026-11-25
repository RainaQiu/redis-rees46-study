import json
import sqlite3
import sys
import tempfile
import unittest
import uuid
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch


PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))

import cache_service  # noqa: E402
import validate  # noqa: E402


def _create_validation_database(path: Path) -> None:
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
    rows = []
    for brand_index, brand in enumerate(("alpha", "beta", "gamma", "delta"), start=1):
        for day_offset in (0, 7, 14, 21):
            event_date = (start + timedelta(days=day_offset)).isoformat()
            product_id = brand_index * 100 + day_offset
            price_cents = brand_index * 1000 + day_offset
            rows.append(("purchase", brand, event_date, product_id, price_cents))
    conn.executemany("INSERT INTO events_raw VALUES (?, ?, ?, ?, ?)", rows)
    conn.execute(
        """
        INSERT INTO daily_brand_metrics
        SELECT event_date, brand, COUNT(*), SUM(price_cents)
        FROM events_raw WHERE event_type = 'purchase'
        GROUP BY event_date, brand
        """
    )
    conn.execute(
        """
        INSERT INTO daily_brand_product_metrics
        SELECT event_date, brand, product_id, COUNT(*), SUM(price_cents)
        FROM events_raw WHERE event_type = 'purchase'
        GROUP BY event_date, brand, product_id
        """
    )
    conn.commit()
    conn.close()


class ValidationTests(unittest.TestCase):
    def test_validation_cli_refuses_existing_selection_before_database_access(self):
        """Catches overwriting a saved selection while its companion CSV is absent."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            selection, output = root / "selection.json", root / "validation.csv"
            selection.write_text("retained selection", encoding="utf-8")
            arguments = ["validate.py", "--database", str(root / "missing.db"),
                         "--selection-output", str(selection), "--output", str(output)]
            with patch.object(sys, "argv", arguments), self.assertRaises(FileExistsError):
                validate.main()
            self.assertEqual(selection.read_text(encoding="utf-8"), "retained selection")
            self.assertFalse(output.exists())
            self.assertFalse((root / "missing.db").exists())

    def test_selection_respects_max_end_date_exclusive(self):
        """Catches filtering after selection or rejecting the inclusive upper bound."""
        with tempfile.TemporaryDirectory() as temp:
            database = Path(temp) / "validation.db"
            _create_validation_database(database)
            with closing(sqlite3.connect(database)) as conn:
                selected = validate.select_validation_keys(
                    conn, 46046, 8, max_end_date_exclusive="2020-02-07"
                )
                repeated = validate.select_validation_keys(
                    conn, 46046, 8, max_end_date_exclusive="2020-02-07"
                )
            self.assertEqual(selected, repeated)
            self.assertEqual(len(selected), 8)
            self.assertEqual(max(key.end_date for key in selected), "2020-02-07")
            self.assertTrue(all(key.end_date <= "2020-02-07" for key in selected))
            self.assertTrue(all(
                date.fromisoformat(key.end_date) - date.fromisoformat(key.start_date)
                == timedelta(days=30) for key in selected
            ))

    def test_selection_fails_when_full_coverage_keys_are_insufficient(self):
        """Catches falling back to keys past the data coverage boundary."""
        with tempfile.TemporaryDirectory() as temp:
            database = Path(temp) / "validation.db"
            _create_validation_database(database)
            with closing(sqlite3.connect(database)) as conn:
                with self.assertRaisesRegex(ValueError, "only 8.*requested 9"):
                    validate.select_validation_keys(
                        conn, 46046, 9, max_end_date_exclusive="2020-02-07"
                    )

    def test_preferred_selection_filters_boundary_before_supplementing(self):
        """Catches reusing out-of-bound preferred keys or overcounting candidates."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            database = root / "validation.db"
            preferred = root / "preferred.json"
            _create_validation_database(database)
            preferred.write_text(json.dumps({"keys": [
                {"brand": "gamma", "start_date": "2020-01-15", "end_date": "2020-02-14"},
                {"brand": "alpha", "start_date": "2020-01-01", "end_date": "2020-01-31"},
            ]}), encoding="utf-8")
            with closing(sqlite3.connect(database)) as conn:
                selected, reused = validate.select_validation_keys_with_preferred(
                    conn, 46046, 8, 30, preferred,
                    max_end_date_exclusive="2020-02-07",
                )
            self.assertEqual(reused, 1)
            self.assertEqual(selected[0].brand, "alpha")
            self.assertEqual(len(set(selected)), 8)
            self.assertTrue(all(key.end_date <= "2020-02-07" for key in selected))

    def test_selection_rejects_invalid_max_end_date(self):
        """Catches accepting malformed or nonexistent coverage dates."""
        with closing(sqlite3.connect(":memory:")) as conn:
            for invalid in ("2020-02-30", "20200301", "2020-3-1"):
                with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "YYYY-MM-DD"):
                    validate.select_validation_keys(conn, 46046, 1, max_end_date_exclusive=invalid)

    def test_preferred_selection_reuses_valid_s_keys_before_m_only_keys(self):
        """Catches ignoring the requested S/M common-key preference during M validation."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            database = root / "validation.db"
            preferred = root / "s_selection.json"
            _create_validation_database(database)
            preferred.write_text(
                json.dumps(
                    {
                        "keys": [
                            {"brand": "gamma", "start_date": "2020-01-01", "end_date": "2020-01-31"},
                            {"brand": "alpha", "start_date": "2020-01-08", "end_date": "2020-02-07"},
                            {"brand": "missing", "start_date": "2020-01-01", "end_date": "2020-01-31"},
                        ]
                    }
                ),
                encoding="utf-8",
            )

            with closing(sqlite3.connect(database)) as conn:
                selected, preferred_count = validate.select_validation_keys_with_preferred(
                    conn,
                    seed=46046,
                    count=3,
                    window_days=30,
                    preferred_selection_path=preferred,
                )

            self.assertEqual(preferred_count, 2)
            self.assertEqual([item.brand for item in selected[:2]], ["gamma", "alpha"])
            self.assertEqual(len(selected), 3)
            self.assertEqual(len(set(selected)), 3)

    def test_select_validation_keys_is_seeded_distinct_and_diverse(self):
        """Catches nondeterministic, duplicate, or single-dimension key selection."""
        with tempfile.TemporaryDirectory() as temp:
            database = Path(temp) / "validation.db"
            _create_validation_database(database)

            with closing(sqlite3.connect(database)) as conn:
                first = validate.select_validation_keys(conn, seed=46046, count=8, window_days=30)
                second = validate.select_validation_keys(conn, seed=46046, count=8, window_days=30)

        self.assertEqual(first, second)
        self.assertEqual(len(first), 8)
        self.assertEqual(len({(item.brand, item.start_date, item.end_date) for item in first}), 8)
        self.assertGreaterEqual(len({item.brand for item in first}), 3)
        self.assertGreaterEqual(len({item.start_date for item in first}), 3)
        self.assertTrue(all(
            date.fromisoformat(item.end_date) - date.fromisoformat(item.start_date)
            == timedelta(days=30)
            for item in first
        ))

    def test_validate_keys_compares_raw_preagg_and_cache_hit(self):
        """Catches value/order drift or a cache path that still calls SQLite on Hit."""
        with tempfile.TemporaryDirectory() as temp:
            database = Path(temp) / "validation.db"
            output = Path(temp) / "validation_results.csv"
            _create_validation_database(database)
            redis_client = cache_service.create_redis_client()
            redis_client.ping()
            namespace = f"test-b5-{uuid.uuid4().hex}"
            keys = []
            try:
                with closing(sqlite3.connect(database)) as conn:
                    selected = validate.select_validation_keys(
                        conn, seed=46046, count=2, window_days=30
                    )
                rows, redis_keys = validate.validate_keys(
                    database_path=database,
                    redis_client=redis_client,
                    scale="S",
                    namespace=namespace,
                    ttl_seconds=60,
                    keys=selected,
                    output_path=output,
                    k=20,
                )
                keys.extend(redis_keys)

                self.assertEqual(len(rows), 4)
                self.assertTrue(output.exists())
                self.assertTrue(all(row["passed"] is True for row in rows))
                self.assertTrue(all(row["raw_preagg_equal"] is True for row in rows))
                self.assertTrue(all(row["preagg_cache_equal"] is True for row in rows))
                self.assertTrue(all(row["cache_first_miss"] is True for row in rows))
                self.assertTrue(all(row["cache_second_hit"] is True for row in rows))
                self.assertTrue(all(row["cache_hit_backend_queries"] == 0 for row in rows))
                self.assertTrue(all(
                    json.loads(row["raw_response_json"])
                    == json.loads(row["cache_response_json"])
                    for row in rows
                ))
                q1 = [row for row in rows if row["query_type"] == "q1"]
                q2 = [row for row in rows if row["query_type"] == "q2"]
                self.assertTrue(all(
                    row["count_equal"] is True and row["value_cents_equal"] is True
                    for row in q1
                ))
                self.assertTrue(all(
                    row["top20_content_and_order_equal"] is True for row in q2
                ))
            finally:
                if keys:
                    redis_client.delete(*keys)
                redis_client.close()
