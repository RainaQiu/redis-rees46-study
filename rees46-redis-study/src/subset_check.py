#!/usr/bin/env python3
"""Verify nested REES46 databases using their complete source-row identities."""

from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any


def check_source_subset(smaller_database: Path, larger_database: Path,
                        smaller_scale: str, larger_scale: str,
                        output_path: Path, example_limit: int = 20) -> dict[str, Any]:
    if example_limit < 0:
        raise ValueError("example_limit must not be negative")
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute("ATTACH DATABASE ? AS smaller", (str(Path(smaller_database).resolve()),))
        conn.execute("ATTACH DATABASE ? AS larger", (str(Path(larger_database).resolve()),))
        conn.execute("PRAGMA query_only=ON")
        smaller_rows = int(conn.execute("SELECT COUNT(*) FROM smaller.events_raw").fetchone()[0])
        larger_rows = int(conn.execute("SELECT COUNT(*) FROM larger.events_raw").fetchone()[0])
        missing_sql = """
            FROM smaller.events_raw AS s
            WHERE NOT EXISTS (
                SELECT 1 FROM larger.events_raw AS l
                WHERE l.source_file = s.source_file
                  AND l.source_row_number = s.source_row_number
            )
        """
        missing_count = int(conn.execute("SELECT COUNT(*) " + missing_sql).fetchone()[0])
        examples = conn.execute(
            "SELECT s.source_file, s.source_row_number " + missing_sql
            + " ORDER BY s.source_file, s.source_row_number LIMIT ?",
            (example_limit,),
        ).fetchall()

    report = {
        "smaller_scale": smaller_scale,
        "larger_scale": larger_scale,
        "smaller_database": str(Path(smaller_database).resolve()),
        "larger_database": str(Path(larger_database).resolve()),
        "method": "complete source_file/source_row_number anti-join",
        "smaller_rows": smaller_rows,
        "larger_rows": larger_rows,
        "checked_source_keys": smaller_rows,
        "missing_source_keys": missing_count,
        "is_subset": missing_count == 0,
        "missing_examples": [
            {"source_file": source_file, "source_row_number": source_row_number}
            for source_file, source_row_number in examples
        ],
    }
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_path.with_suffix(output_path.suffix + ".tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(output_path)
    return report


def main() -> int:
    project = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smaller-database", type=Path, required=True)
    parser.add_argument("--larger-database", type=Path, required=True)
    parser.add_argument("--smaller-scale", required=True)
    parser.add_argument("--larger-scale", required=True)
    parser.add_argument(
        "--output", type=Path, default=project / "results" / "subset_check.json"
    )
    args = parser.parse_args()
    report = check_source_subset(
        args.smaller_database,
        args.larger_database,
        args.smaller_scale,
        args.larger_scale,
        args.output,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["is_subset"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
