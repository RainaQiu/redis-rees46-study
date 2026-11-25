import importlib
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


SQLITE_CONFIG = {
    "raw_index": ["event_type", "brand", "event_date"],
    "daily_brand_index": ["brand", "event_date"],
    "daily_brand_product_index": ["brand", "event_date", "product_id"],
}


class AggregateBuildTests(unittest.TestCase):
    def test_m_explain_output_does_not_overwrite_s_evidence(self):
        """Catches replacing the saved S query plan when M aggregation is executed."""
        aggregate = importlib.import_module("aggregate")
        with tempfile.TemporaryDirectory() as temp:
            results = Path(temp)
            legacy_s = results / "explain_plans.txt"
            legacy_s.write_text("S evidence", encoding="utf-8")

            output = aggregate.write_scale_explain_plans(
                results, "M", {"brand": "x"}, []
            )

            self.assertEqual(legacy_s.read_text(encoding="utf-8"), "S evidence")
            self.assertEqual(output, results / "explain_plans_M.txt")
            self.assertIn("Scale: M", output.read_text(encoding="utf-8"))

    def test_purchase_aggregates_match_hand_checked_raw_values(self):
        """Catches aggregating non-purchase rows or grouping at the wrong grain."""
        try:
            aggregate = importlib.import_module("aggregate")
        except ModuleNotFoundError:
            self.fail("aggregate module is not implemented")

        with tempfile.TemporaryDirectory() as temp:
            database = Path(temp) / "fixture.db"
            with closing(sqlite3.connect(database)) as conn:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("""
                    CREATE TABLE events_raw (
                        source_file TEXT NOT NULL,
                        source_row_number INTEGER NOT NULL,
                        event_time TEXT NOT NULL,
                        event_date TEXT NOT NULL,
                        event_type TEXT NOT NULL,
                        product_id INTEGER NOT NULL,
                        category_id TEXT,
                        category_code TEXT,
                        brand TEXT NOT NULL,
                        price_cents INTEGER NOT NULL,
                        user_id TEXT,
                        user_session TEXT,
                        PRIMARY KEY (source_file, source_row_number)
                    ) WITHOUT ROWID
                """)
                rows = [
                    ("f", 1, "2019-12-01 00:00:00", "2019-12-01", "purchase", 999, "a", 100),
                    ("f", 2, "2019-12-01 00:00:01", "2019-12-01", "purchase", 10000, "a", 200),
                    ("f", 3, "2019-12-02 00:00:00", "2019-12-02", "purchase", 999, "a", 300),
                    ("f", 4, "2019-12-02 00:00:01", "2019-12-02", "purchase", 5, "b", 400),
                    ("f", 5, "2019-12-02 00:00:02", "2019-12-02", "view", 999, "a", 999),
                ]
                conn.executemany("""
                    INSERT INTO events_raw (
                        source_file, source_row_number, event_time, event_date, event_type,
                        product_id, brand, price_cents
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, rows)
                conn.commit()

            summary = aggregate.build_aggregates(database, SQLITE_CONFIG)

            with closing(sqlite3.connect(database)) as conn:
                brand_rows = conn.execute("""
                    SELECT event_date, brand, purchase_event_count, purchase_value_cents
                    FROM daily_brand_metrics ORDER BY event_date, brand
                """).fetchall()
                product_rows = conn.execute("""
                    SELECT event_date, brand, product_id, purchase_event_count, purchase_value_cents
                    FROM daily_brand_product_metrics ORDER BY event_date, brand, product_id
                """).fetchall()
                indexes = {row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='index'"
                )}

            self.assertEqual(brand_rows, [
                ("2019-12-01", "a", 2, 300),
                ("2019-12-02", "a", 1, 300),
                ("2019-12-02", "b", 1, 400),
            ])
            self.assertEqual(product_rows, [
                ("2019-12-01", "a", 999, 1, 100),
                ("2019-12-01", "a", 10000, 1, 200),
                ("2019-12-02", "a", 999, 1, 300),
                ("2019-12-02", "b", 5, 1, 400),
            ])
            self.assertEqual(summary["raw_purchase_event_count"], 4)
            self.assertEqual(summary["raw_purchase_value_cents"], 1000)
            self.assertEqual(summary["database_size_bytes"], database.stat().st_size)
            self.assertTrue({
                "idx_events_raw_query", "idx_daily_brand_query",
                "idx_daily_brand_product_query",
            }.issubset(indexes))


if __name__ == "__main__":
    unittest.main()
