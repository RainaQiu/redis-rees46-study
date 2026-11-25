#!/usr/bin/env python3
"""Q1/Q2 Raw and Pre-aggregated SQLite queries with canonical responses."""

from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Any, Literal


QueryPath = Literal["raw", "preagg"]


def normalize_brand(brand: str) -> str:
    if not isinstance(brand, str):
        raise TypeError("brand must be a string")
    return brand.strip().lower() or "__unknown__"


def validate_window(start_date: str, end_date: str) -> tuple[str, str]:
    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
    except (TypeError, ValueError) as exc:
        raise ValueError("start_date and end_date must use YYYY-MM-DD") from exc
    if start >= end:
        raise ValueError("start_date must be earlier than end_date")
    return start.isoformat(), end.isoformat()


def _validate_path(path: str) -> QueryPath:
    if path not in {"raw", "preagg"}:
        raise ValueError("path must be 'raw' or 'preagg'")
    return path  # type: ignore[return-value]


def brand_summary(conn: sqlite3.Connection, path: QueryPath, brand: str,
                  start_date: str, end_date: str) -> dict[str, int]:
    path = _validate_path(path)
    brand = normalize_brand(brand)
    start_date, end_date = validate_window(start_date, end_date)
    if path == "raw":
        row = conn.execute("""
            SELECT COUNT(*), COALESCE(SUM(price_cents), 0)
            FROM events_raw
            WHERE event_type = 'purchase' AND brand = ?
              AND event_date >= ? AND event_date < ?
        """, (brand, start_date, end_date)).fetchone()
    else:
        row = conn.execute("""
            SELECT COALESCE(SUM(purchase_event_count), 0),
                   COALESCE(SUM(purchase_value_cents), 0)
            FROM daily_brand_metrics
            WHERE brand = ? AND event_date >= ? AND event_date < ?
        """, (brand, start_date, end_date)).fetchone()
    return {"purchase_event_count": int(row[0]), "purchase_value_cents": int(row[1])}


def top_products(conn: sqlite3.Connection, path: QueryPath, brand: str,
                 start_date: str, end_date: str, k: int = 20) -> list[dict[str, int]]:
    path = _validate_path(path)
    brand = normalize_brand(brand)
    start_date, end_date = validate_window(start_date, end_date)
    if isinstance(k, bool) or not isinstance(k, int) or k <= 0:
        raise ValueError("k must be a positive integer")
    if path == "raw":
        rows = conn.execute("""
            SELECT product_id, COUNT(*) AS purchase_event_count,
                   SUM(price_cents) AS purchase_value_cents
            FROM events_raw
            WHERE event_type = 'purchase' AND brand = ?
              AND event_date >= ? AND event_date < ?
            GROUP BY product_id
            ORDER BY purchase_value_cents DESC, product_id ASC
            LIMIT ?
        """, (brand, start_date, end_date, k)).fetchall()
    else:
        rows = conn.execute("""
            SELECT product_id, SUM(purchase_event_count) AS purchase_event_count,
                   SUM(purchase_value_cents) AS purchase_value_cents
            FROM daily_brand_product_metrics
            WHERE brand = ? AND event_date >= ? AND event_date < ?
            GROUP BY product_id
            ORDER BY purchase_value_cents DESC, product_id ASC
            LIMIT ?
        """, (brand, start_date, end_date, k)).fetchall()
    return [
        {
            "product_id": int(product_id),
            "purchase_event_count": int(event_count),
            "purchase_value_cents": int(value_cents),
        }
        for product_id, event_count, value_cents in rows
    ]


def serialize_response(response: Any) -> bytes:
    return json.dumps(
        response, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def compare_paths(conn: sqlite3.Connection, brand: str, start_date: str,
                  end_date: str, k: int = 20) -> dict[str, Any]:
    q1_raw = brand_summary(conn, "raw", brand, start_date, end_date)
    q1_preagg = brand_summary(conn, "preagg", brand, start_date, end_date)
    q2_raw = top_products(conn, "raw", brand, start_date, end_date, k)
    q2_preagg = top_products(conn, "preagg", brand, start_date, end_date, k)
    return {
        "parameters": {
            "brand_input": brand,
            "brand_normalized": normalize_brand(brand),
            "start_date": start_date,
            "end_date_exclusive": end_date,
            "k": k,
        },
        "q1": {
            "raw": q1_raw,
            "preagg": q1_preagg,
            "values_equal": q1_raw == q1_preagg,
            "serialized_equal": serialize_response(q1_raw) == serialize_response(q1_preagg),
        },
        "q2": {
            "raw": q2_raw,
            "preagg": q2_preagg,
            "values_equal": q2_raw == q2_preagg,
            "serialized_equal": serialize_response(q2_raw) == serialize_response(q2_preagg),
        },
    }


def main() -> int:
    project = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=project / "data" / "rees46_S.db")
    parser.add_argument("--brand", default="runail")
    parser.add_argument("--start-date", default="2019-12-01")
    parser.add_argument("--end-date", default="2020-01-01")
    parser.add_argument("--k", type=int, default=20)
    parser.add_argument("--output", type=Path, default=project / "results" / "query_smoke_S.json")
    args = parser.parse_args()

    with closing(sqlite3.connect(args.database)) as conn:
        result = compare_paths(conn, args.brand, args.start_date, args.end_date, args.k)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["q1"]["values_equal"] and result["q1"]["serialized_equal"] \
        and result["q2"]["values_equal"] and result["q2"]["serialized_equal"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
