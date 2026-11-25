import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path


PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))

import subset_check  # noqa: E402


def _create_source_database(path: Path, keys: list[tuple[str, int]]) -> None:
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE events_raw(source_file TEXT, source_row_number INTEGER, "
        "PRIMARY KEY(source_file, source_row_number)) WITHOUT ROWID"
    )
    conn.executemany("INSERT INTO events_raw VALUES (?, ?)", keys)
    conn.commit()
    conn.close()


class SubsetCheckTests(unittest.TestCase):
    def test_source_identity_anti_join_reports_missing_keys(self):
        """Catches declaring nested samples from row counts without checking identities."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            smaller = root / "S.db"
            larger = root / "M.db"
            output = root / "subset.json"
            _create_source_database(smaller, [("a.csv", 1), ("a.csv", 2), ("b.csv", 1)])
            _create_source_database(larger, [("a.csv", 1), ("b.csv", 1), ("c.csv", 1)])

            report = subset_check.check_source_subset(
                smaller, larger, "S", "M", output
            )

            self.assertEqual(report["smaller_rows"], 3)
            self.assertEqual(report["larger_rows"], 3)
            self.assertEqual(report["missing_source_keys"], 1)
            self.assertFalse(report["is_subset"])
            self.assertEqual(
                report["missing_examples"],
                [{"source_file": "a.csv", "source_row_number": 2}],
            )
            self.assertEqual(json.loads(output.read_text(encoding="utf-8")), report)


if __name__ == "__main__":
    unittest.main()
