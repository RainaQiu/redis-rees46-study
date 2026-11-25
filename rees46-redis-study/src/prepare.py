#!/usr/bin/env python3
"""Build one nested-sample REES46 raw-events SQLite database."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sqlite3
import tempfile
from collections import Counter
from contextlib import closing
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import yaml


EXPECTED_COLUMNS = ["event_time", "event_type", "product_id", "category_id", "category_code",
                    "brand", "price", "user_id", "user_session"]
DATE_FORMAT = "%Y-%m-%d %H:%M:%S UTC"
INSERT_SQL = """INSERT INTO events_raw (
    source_file, source_row_number, event_time, event_date, event_type,
    product_id, category_id, category_code, brand, price_cents, user_id, user_session
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"""


def load_config(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as stream:
        return yaml.safe_load(stream)


def price_cents(raw: str) -> int:
    try:
        value = Decimal(raw.strip())
    except InvalidOperation as exc:
        raise ValueError(f"Invalid price {raw!r}") from exc
    if not value.is_finite() or value * 100 != (value * 100).to_integral_value():
        raise ValueError(f"Price cannot be represented exactly in cents: {raw!r}")
    return int(value * 100)


def included_s(source_file: str, row_number: int, seed: int, population: int,
               target: int) -> bool:
    identity = f"{seed}\0{source_file}\0{row_number}".encode("utf-8")
    score = int.from_bytes(hashlib.sha256(identity).digest(), "big")
    return score * population < target * (1 << 256)


def configure_database(conn: sqlite3.Connection, config: dict[str, Any]) -> None:
    settings = config["sqlite"]
    conn.execute(f"PRAGMA journal_mode={settings['journal_mode']}")
    conn.execute(f"PRAGMA synchronous={settings['synchronous']}")
    conn.execute(f"PRAGMA cache_size=-{int(settings['cache_size_kib'])}")
    conn.execute(f"PRAGMA temp_store={settings['temp_store']}")
    conn.execute(f"PRAGMA busy_timeout={int(settings['busy_timeout_ms'])}")


def create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE build_metadata (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        ) WITHOUT ROWID;
        CREATE TABLE events_raw (
            source_file TEXT NOT NULL,
            source_row_number INTEGER NOT NULL CHECK (source_row_number > 0),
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
        ) WITHOUT ROWID;
    """)


def existing_complete_database(path: Path, expected_scale: str, expected_seed: int,
                               expected_rows: int, expected_target: int) -> bool:
    if not path.exists():
        return False
    try:
        with closing(sqlite3.connect(path)) as conn:
            metadata = dict(conn.execute("SELECT key, value FROM build_metadata"))
            count = conn.execute("SELECT COUNT(*) FROM events_raw").fetchone()[0]
            return (metadata.get("complete") == "true" and
                    metadata.get("scale") == expected_scale and
                    metadata.get("seed") == str(expected_seed) and
                    metadata.get("expected_rows") == str(expected_rows) and
                    metadata.get("target_rows") == str(expected_target) and
                    count == int(metadata.get("selected_rows", "-1")))
    except sqlite3.DatabaseError:
        return False


def add_month_shares(per_month: list[dict[str, Any]]) -> None:
    totals = {
        "source_rows": sum(int(row["source_rows"]) for row in per_month),
        "selected_rows": sum(int(row["selected_rows"]) for row in per_month),
        "purchase_rows": sum(int(row["purchase_rows"]) for row in per_month),
    }
    for row in per_month:
        row["source_row_share"] = (
            int(row["source_rows"]) / totals["source_rows"] if totals["source_rows"] else 0.0
        )
        row["selected_row_share"] = (
            int(row["selected_rows"]) / totals["selected_rows"]
            if totals["selected_rows"] else 0.0
        )
        row["purchase_row_share"] = (
            int(row["purchase_rows"]) / totals["purchase_rows"]
            if totals["purchase_rows"] else 0.0
        )


def write_prepare_reports(project_dir: Path, scale: str, summary: dict[str, Any]) -> None:
    results_dir = project_dir / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / f"prepare_{scale}_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    monthly = summary["monthly"]
    with (results_dir / f"prepare_{scale}_monthly.csv").open(
        "w", encoding="utf-8", newline=""
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=list(monthly[0]))
        writer.writeheader()
        writer.writerows(monthly)


def build(scale: str, config_path: Path, data_dir: Path, project_dir: Path,
          overwrite: bool = False) -> dict[str, Any]:
    config = load_config(config_path)
    if scale not in config["sampling"]["sizes"]:
        raise ValueError(f"Unknown scale: {scale}")
    scale_spec = config["sampling"]["sizes"][scale]
    target = int(scale_spec["target_rows"])
    population = int(config["dataset"]["expected_rows"])
    seed = int(config["sampling"]["seed"])
    database_path = project_dir / "data" / f"rees46_{scale}.db"
    database_path.parent.mkdir(parents=True, exist_ok=True)
    if database_path.exists() and not overwrite:
        if existing_complete_database(database_path, scale, seed, population, target):
            summary_path = project_dir / "results" / f"prepare_{scale}_summary.json"
            if summary_path.exists():
                existing_summary = json.loads(summary_path.read_text(encoding="utf-8"))
                add_month_shares(existing_summary["monthly"])
                write_prepare_reports(project_dir, scale, existing_summary)
            return {"status": "already_built", "database": str(database_path),
                    "note": "Existing complete database verified; no rows were re-imported."}
        raise FileExistsError(f"{database_path} exists but is not a verified completed build; use --overwrite to rebuild it.")

    handle = tempfile.NamedTemporaryFile(prefix=f"rees46_{scale}_", suffix=".building.db",
                                         dir=database_path.parent, delete=False)
    temp_db = Path(handle.name)
    handle.close()
    conn: sqlite3.Connection | None = None
    selected_rows = 0
    malformed_rows = 0
    negative_prices = 0
    per_month: list[dict[str, Any]] = []
    try:
        conn = sqlite3.connect(temp_db)
        configure_database(conn, config)
        create_schema(conn)
        conn.execute("BEGIN")
        batch: list[tuple[Any, ...]] = []
        for filename in config["dataset"]["source_files"]:
            source_path = data_dir / filename
            month_rows = 0
            month_selected = 0
            month_purchases = 0
            month_negative = 0
            with source_path.open("r", encoding="utf-8-sig", newline="") as f:
                reader = csv.reader(f)
                header = next(reader, None)
                if header != EXPECTED_COLUMNS:
                    raise ValueError(f"Unexpected CSV header in {source_path}: {header!r}")
                for row_number, row in enumerate(reader, start=1):
                    month_rows += 1
                    if len(row) != len(EXPECTED_COLUMNS):
                        malformed_rows += 1
                        raise ValueError(f"Malformed row: {filename}:{row_number}; expected {len(EXPECTED_COLUMNS)} columns, found {len(row)}")
                    if not included_s(filename, row_number, seed, population, target):
                        continue
                    event_time_text = row[0].strip()
                    try:
                        event_time = datetime.strptime(event_time_text, DATE_FORMAT)
                        cents = price_cents(row[6])
                    except (ValueError, InvalidOperation) as exc:
                        raise ValueError(f"Invalid selected source row {filename}:{row_number}: {exc}") from exc
                    event_type = row[1].strip()
                    brand = row[5].strip().lower() or "__unknown__"
                    if cents < 0:
                        negative_prices += 1
                        month_negative += 1
                    values = (
                        filename, row_number, event_time.strftime("%Y-%m-%d %H:%M:%S"),
                        event_time.strftime("%Y-%m-%d"), event_type, int(row[2].strip()),
                        row[3].strip() or None, row[4].strip() or None, brand, cents,
                        row[7].strip() or None, row[8].strip() or None,
                    )
                    batch.append(values)
                    selected_rows += 1
                    month_selected += 1
                    month_purchases += int(event_type == "purchase")
                    if len(batch) >= 10_000:
                        conn.executemany(INSERT_SQL, batch)
                        batch.clear()
            if batch:
                conn.executemany(INSERT_SQL, batch)
                batch.clear()
            conn.commit()
            conn.execute("BEGIN")
            per_month.append({
                "source_file": filename, "source_rows": month_rows,
                "selected_rows": month_selected, "purchase_rows": month_purchases,
                "negative_price_rows": month_negative,
            })
            print(f"{filename}: {month_selected:,} selected / {month_rows:,} source rows", flush=True)

        actual_count = conn.execute("SELECT COUNT(*) FROM events_raw").fetchone()[0]
        duplicate_keys = conn.execute("""
            SELECT COUNT(*) FROM (
                SELECT source_file, source_row_number, COUNT(*) AS n
                FROM events_raw GROUP BY source_file, source_row_number HAVING n > 1
            )
        """).fetchone()[0]
        if actual_count != selected_rows or duplicate_keys:
            raise RuntimeError(f"Row verification failed: inserted={actual_count}, selected={selected_rows}, duplicate_keys={duplicate_keys}")
        metadata = {
            "complete": "true", "scale": scale, "seed": str(seed),
            "expected_rows": str(population), "target_rows": str(target),
            "selected_rows": str(selected_rows), "negative_price_rows": str(negative_prices),
        }
        conn.executemany("INSERT INTO build_metadata(key, value) VALUES (?, ?)", metadata.items())
        conn.commit()
        conn.close()
        conn = None
        if database_path.exists() and overwrite:
            database_path.unlink()
        os.replace(temp_db, database_path)
        size_bytes = database_path.stat().st_size
        add_month_shares(per_month)
        summary = {
            "status": "built", "scale": scale, "database": str(database_path.resolve()),
            "database_size_bytes": size_bytes, "database_size_gb": round(size_bytes / (1024 ** 3), 4),
            "expected_population_rows": population, "target_rows": target,
            "selected_rows": selected_rows, "purchase_rows": sum(m["purchase_rows"] for m in per_month),
            "purchase_share": (sum(m["purchase_rows"] for m in per_month) / selected_rows) if selected_rows else 0,
            "negative_price_rows_retained": negative_prices, "malformed_rows": malformed_rows,
            "duplicate_source_keys": duplicate_keys, "seed": seed, "monthly": per_month,
            "sqlite_pragmas": config["sqlite"],
        }
        write_prepare_reports(project_dir, scale, summary)
        return summary
    finally:
        if conn is not None:
            conn.rollback()
            conn.close()
        for suffix in ("", "-wal", "-shm"):
            Path(str(temp_db) + suffix).unlink(missing_ok=True)


def main() -> int:
    project_dir = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scale", choices=("S", "M", "L"), default="S")
    parser.add_argument("--config", type=Path, default=project_dir / "configs" / "experiment.yaml")
    parser.add_argument("--data-dir", type=Path, default=project_dir.parent / "dataset")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    result = build(args.scale, args.config, args.data_dir, project_dir, args.overwrite)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
