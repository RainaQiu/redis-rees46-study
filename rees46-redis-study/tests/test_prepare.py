import csv
from contextlib import closing
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import prepare


HEADER = [
    "event_time", "event_type", "product_id", "category_id", "category_code",
    "brand", "price", "user_id", "user_session",
]


class PrepareDatabaseTests(unittest.TestCase):
    def test_completed_database_requires_matching_scale_and_target(self):
        """Catches accepting an S database copied or mislabeled as a completed M build."""
        with tempfile.TemporaryDirectory() as temp:
            database = Path(temp) / "rees46_M.db"
            with closing(sqlite3.connect(database)) as conn:
                conn.execute("CREATE TABLE build_metadata(key TEXT PRIMARY KEY, value TEXT)")
                conn.execute("CREATE TABLE events_raw(id INTEGER PRIMARY KEY)")
                conn.execute("INSERT INTO events_raw VALUES (1)")
                conn.executemany(
                    "INSERT INTO build_metadata VALUES (?, ?)",
                    {
                        "complete": "true",
                        "scale": "S",
                        "seed": "46046",
                        "expected_rows": "10",
                        "target_rows": "1",
                        "selected_rows": "1",
                    }.items(),
                )
                conn.commit()

            self.assertTrue(
                prepare.existing_complete_database(database, "S", 46046, 10, 1)
            )
            self.assertFalse(
                prepare.existing_complete_database(database, "M", 46046, 10, 5)
            )

    def test_product_ids_are_stored_as_integers_and_sort_numerically(self):
        """Catches storing numeric product IDs as TEXT, which breaks Q2 tie ordering."""
        filenames = ["2019-Oct.csv", "2019-Nov.csv", "2019-Dec.csv", "2020-Jan.csv", "2020-Feb.csv"]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            data_dir = root / "dataset"
            project_dir = root / "study"
            data_dir.mkdir()
            config = {
                "dataset": {"expected_rows": 10, "source_files": filenames},
                "sampling": {"seed": 46046, "sizes": {"S": {"target_rows": 10}}},
                "sqlite": {
                    "journal_mode": "DELETE", "synchronous": "NORMAL",
                    "cache_size_kib": 1024, "temp_store": "MEMORY", "busy_timeout_ms": 1000,
                },
            }
            config_path = root / "experiment.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
            for file_index, filename in enumerate(filenames):
                with (data_dir / filename).open("w", encoding="utf-8", newline="") as stream:
                    writer = csv.writer(stream)
                    writer.writerow(HEADER)
                    writer.writerow([f"2019-10-0{file_index + 1} 00:00:00 UTC", "purchase", "999", "1", "", "Brand", "1.00", "1", "s1"])
                    writer.writerow([f"2019-10-0{file_index + 1} 00:00:01 UTC", "purchase", "10000", "1", "", "Brand", "1.00", "2", "s2"])

            summary = prepare.build("S", config_path, data_dir, project_dir)

            with closing(sqlite3.connect(project_dir / "data" / "rees46_S.db")) as conn:
                storage_types = conn.execute(
                    "SELECT DISTINCT typeof(product_id) FROM events_raw"
                ).fetchall()
                ordered_ids = [row[0] for row in conn.execute(
                    "SELECT DISTINCT product_id FROM events_raw ORDER BY product_id ASC"
                )]
            self.assertEqual(storage_types, [("integer",)])
            self.assertEqual(ordered_ids, [999, 10000])
            self.assertAlmostEqual(
                sum(row["selected_row_share"] for row in summary["monthly"]), 1.0
            )
            self.assertAlmostEqual(
                sum(row["source_row_share"] for row in summary["monthly"]), 1.0
            )
            self.assertAlmostEqual(
                sum(row["purchase_row_share"] for row in summary["monthly"]), 1.0
            )


if __name__ == "__main__":
    unittest.main()
