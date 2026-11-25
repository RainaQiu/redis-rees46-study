#!/usr/bin/env python3
"""Chunked pandas audit of the five REES46 cosmetics event CSVs."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import pandas as pd

FILES = ("2019-Oct.csv", "2019-Nov.csv", "2019-Dec.csv", "2020-Jan.csv", "2020-Feb.csv")
COLUMNS = ("event_time", "event_type", "product_id", "category_id", "category_code",
           "brand", "price", "user_id", "user_session")
DATE_FORMAT = "%Y-%m-%d %H:%M:%S UTC"
CHUNK_SIZE = 250_000


def arguments() -> argparse.Namespace:
    project = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=project.parent / "dataset")
    parser.add_argument("--results-dir", type=Path, default=project / "results")
    parser.add_argument("--sample-rows", type=int, default=0,
                        help="Rows per file to read; 0 means all rows.")
    return parser.parse_args()


def audit_file(path: Path, sample_rows: int = 0) -> dict[str, Any]:
    header = pd.read_csv(path, nrows=0, encoding="utf-8-sig").columns.tolist()
    if tuple(header) != COLUMNS:
        raise ValueError(f"Unexpected columns in {path.name}: {header!r}")

    stats: dict[str, Any] = {
        "file": path.name, "path": str(path.resolve()), "file_size_bytes": path.stat().st_size,
        "total_rows": 0, "purchase_rows": 0, "event_type_distribution": {},
        "missing_brand_rows": 0, "missing_category_code_rows": 0,
        "invalid_price_rows": 0, "negative_price_rows": 0,
        "price_more_than_two_decimals_rows": 0, "invalid_event_time_rows": 0,
        "malformed_rows": 0, "duplicate_rows_within_chunk": 0,
        "min_event_time_utc": None, "max_event_time_utc": None,
    }
    distribution: dict[str, int] = {}

    for chunk in pd.read_csv(path, encoding="utf-8-sig", chunksize=CHUNK_SIZE, dtype=str,
                             keep_default_na=False, on_bad_lines="error"):
        if sample_rows:
            remaining = sample_rows - stats["total_rows"]
            if remaining <= 0:
                break
            chunk = chunk.iloc[:remaining]
        stats["total_rows"] += len(chunk)
        types = chunk["event_type"].str.strip().value_counts()
        for key, value in types.items():
            distribution[str(key)] = distribution.get(str(key), 0) + int(value)
        stats["purchase_rows"] += int(chunk["event_type"].str.strip().eq("purchase").sum())
        stats["missing_brand_rows"] += int(chunk["brand"].str.strip().eq("").sum())
        stats["missing_category_code_rows"] += int(chunk["category_code"].str.strip().eq("").sum())

        times = pd.to_datetime(chunk["event_time"], format=DATE_FORMAT, errors="coerce", utc=True)
        stats["invalid_event_time_rows"] += int(times.isna().sum())
        valid_times = times.dropna()
        if not valid_times.empty:
            lo = valid_times.min().strftime("%Y-%m-%d %H:%M:%S")
            hi = valid_times.max().strftime("%Y-%m-%d %H:%M:%S")
            stats["min_event_time_utc"] = min(filter(None, (stats["min_event_time_utc"], lo)))
            stats["max_event_time_utc"] = max(filter(None, (stats["max_event_time_utc"], hi)))

        price = chunk["price"].str.strip()
        valid_price = price.str.fullmatch(r"[+-]?\d+(?:\.\d{1,2})?").fillna(False)
        stats["invalid_price_rows"] += int((~valid_price).sum())
        stats["price_more_than_two_decimals_rows"] += int(price.str.fullmatch(r"[+-]?\d+\.\d{3,}").sum())
        stats["negative_price_rows"] += int((pd.to_numeric(price, errors="coerce") < 0).sum())
        stats["duplicate_rows_within_chunk"] += int(chunk.duplicated(keep="first").sum())
        print(f"  {path.name}: scanned {stats['total_rows']:,} rows", flush=True)

    stats["event_type_distribution"] = dict(sorted(distribution.items()))
    return stats


def main() -> int:
    args = arguments()
    args.results_dir.mkdir(parents=True, exist_ok=True)
    missing = [name for name in FILES if not (args.data_dir / name).is_file()]
    if missing:
        print(f"Missing source files: {', '.join(missing)}", file=sys.stderr)
        return 2

    rows = []
    for name in FILES:
        row = audit_file(args.data_dir / name, args.sample_rows)
        rows.append(row)
        print(f"{name}: {row['total_rows']:,} rows; {row['purchase_rows']:,} purchases", flush=True)

    fields = ["file", "path", "file_size_bytes", "total_rows", "purchase_rows",
              "event_type_distribution", "missing_brand_rows", "missing_brand_pct",
              "missing_category_code_rows", "missing_category_pct", "invalid_price_rows",
              "negative_price_rows", "price_more_than_two_decimals_rows",
              "invalid_event_time_rows", "malformed_rows", "duplicate_rows_within_chunk",
              "min_event_time_utc", "max_event_time_utc"]
    with (args.results_dir / "audit_summary.csv").open("w", encoding="utf-8", newline="") as f:
        import csv
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            n = row["total_rows"]
            writer.writerow({**row,
                "event_type_distribution": json.dumps(row["event_type_distribution"], ensure_ascii=False),
                "missing_brand_pct": round(100 * row["missing_brand_rows"] / n, 6) if n else 0,
                "missing_category_pct": round(100 * row["missing_category_code_rows"] / n, 6) if n else 0,
            })

    totals: dict[str, Any] = {
        "files_audited": len(rows), "sample_rows_per_file": args.sample_rows or None,
        "total_rows": sum(r["total_rows"] for r in rows),
        "purchase_rows": sum(r["purchase_rows"] for r in rows),
        "event_type_distribution": {},
        "missing_brand_rows": sum(r["missing_brand_rows"] for r in rows),
        "missing_category_code_rows": sum(r["missing_category_code_rows"] for r in rows),
        "invalid_price_rows": sum(r["invalid_price_rows"] for r in rows),
        "negative_price_rows": sum(r["negative_price_rows"] for r in rows),
        "price_more_than_two_decimals_rows": sum(r["price_more_than_two_decimals_rows"] for r in rows),
        "invalid_event_time_rows": sum(r["invalid_event_time_rows"] for r in rows),
        "malformed_rows": sum(r["malformed_rows"] for r in rows),
        "duplicate_rows_within_chunk": sum(r["duplicate_rows_within_chunk"] for r in rows),
        "duplicate_check_scope": "Exact duplicates are counted within each 250,000-row chunk; cross-chunk duplicates are not detected.",
        "date_range_utc": {
            "min": min((r["min_event_time_utc"] for r in rows if r["min_event_time_utc"]), default=None),
            "max": max((r["max_event_time_utc"] for r in rows if r["max_event_time_utc"]), default=None),
        },
        "price_rule": "Parse decimal text; convert to integer cents only when it has at most two decimal places; do not round silently.",
    }
    for row in rows:
        for kind, count in row["event_type_distribution"].items():
            totals["event_type_distribution"][kind] = totals["event_type_distribution"].get(kind, 0) + count
    (args.results_dir / "audit_quality.json").write_text(json.dumps(totals, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(totals, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
