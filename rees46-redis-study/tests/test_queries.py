import importlib
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import aggregate


SQLITE_CONFIG = {
    "raw_index": ["event_type", "brand", "event_date"],
    "daily_brand_index": ["brand", "event_date"],
    "daily_brand_product_index": ["brand", "event_date", "product_id"],
}


def create_fixture(database: Path) -> None:
    with closing(sqlite3.connect(database)) as conn:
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
            ("f", 1, "2019-12-01 00:00:00", "2019-12-01", "purchase", 999, "brand", 100),
            ("f", 2, "2019-12-01 00:00:01", "2019-12-01", "purchase", 10000, "brand", 100),
            ("f", 3, "2019-12-02 00:00:00", "2019-12-02", "purchase", 5, "brand", 300),
            ("f", 4, "2019-12-03 00:00:00", "2019-12-03", "purchase", 7, "brand", 500),
            ("f", 5, "2019-12-02 00:00:01", "2019-12-02", "view", 5, "brand", 999),
        ]
        conn.executemany("""
            INSERT INTO events_raw (
                source_file, source_row_number, event_time, event_date, event_type,
                product_id, brand, price_cents
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, rows)
        conn.commit()
    aggregate.build_aggregates(database, SQLITE_CONFIG)


class QueryTests(unittest.TestCase):
    def load_queries(self):
        try:
            return importlib.import_module("queries")
        except ModuleNotFoundError:
            self.fail("queries module is not implemented")

    def test_q1_raw_and_preagg_use_same_half_open_window(self):
        """Catches including end_date or allowing Raw and Preagg totals to diverge."""
        queries = self.load_queries()
        with tempfile.TemporaryDirectory() as temp:
            database = Path(temp) / "fixture.db"
            create_fixture(database)
            with closing(sqlite3.connect(database)) as conn:
                raw = queries.brand_summary(conn, "raw", " Brand ", "2019-12-01", "2019-12-03")
                preagg = queries.brand_summary(conn, "preagg", " Brand ", "2019-12-01", "2019-12-03")
        expected = {"purchase_event_count": 3, "purchase_value_cents": 500}
        self.assertEqual(raw, expected)
        self.assertEqual(preagg, expected)

    def test_q2_raw_and_preagg_apply_numeric_stable_tie_order(self):
        """Catches unstable or lexical product ordering when purchase values tie."""
        queries = self.load_queries()
        with tempfile.TemporaryDirectory() as temp:
            database = Path(temp) / "fixture.db"
            create_fixture(database)
            with closing(sqlite3.connect(database)) as conn:
                raw = queries.top_products(conn, "raw", "brand", "2019-12-01", "2019-12-03", 20)
                preagg = queries.top_products(conn, "preagg", "brand", "2019-12-01", "2019-12-03", 20)
        expected = [
            {"product_id": 5, "purchase_event_count": 1, "purchase_value_cents": 300},
            {"product_id": 999, "purchase_event_count": 1, "purchase_value_cents": 100},
            {"product_id": 10000, "purchase_event_count": 1, "purchase_value_cents": 100},
        ]
        self.assertEqual(raw, expected)
        self.assertEqual(preagg, expected)

    def test_sql_paths_serialize_empty_and_nonempty_results_identically(self):
        """Catches charging JSON work to only one SQL path or changing empty-result semantics."""
        queries = self.load_queries()
        with tempfile.TemporaryDirectory() as temp:
            database = Path(temp) / "fixture.db"
            create_fixture(database)
            with closing(sqlite3.connect(database)) as conn:
                raw_q1 = queries.brand_summary(conn, "raw", "missing", "2019-12-01", "2019-12-03")
                preagg_q1 = queries.brand_summary(conn, "preagg", "missing", "2019-12-01", "2019-12-03")
                raw_q2 = queries.top_products(conn, "raw", "missing", "2019-12-01", "2019-12-03", 20)
                preagg_q2 = queries.top_products(conn, "preagg", "missing", "2019-12-01", "2019-12-03", 20)
        self.assertEqual(raw_q1, {"purchase_event_count": 0, "purchase_value_cents": 0})
        self.assertEqual(raw_q2, [])
        self.assertEqual(queries.serialize_response(raw_q1), queries.serialize_response(preagg_q1))
        self.assertEqual(queries.serialize_response(raw_q2), queries.serialize_response(preagg_q2))


if __name__ == "__main__":
    unittest.main()
