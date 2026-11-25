#!/usr/bin/env python3
"""Build REES46 daily purchase aggregates, query indexes, and explain plans."""

from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import yaml


def load_config(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as stream:
        return yaml.safe_load(stream)


def _index_columns(config: dict[str, Any], key: str) -> str:
    columns = config[key]
    allowed = {"event_type", "brand", "event_date", "product_id"}
    if not columns or any(column not in allowed for column in columns):
        raise ValueError(f"Invalid columns for {key}: {columns!r}")
    return ", ".join(columns)


def _totals(conn: sqlite3.Connection, table: str) -> tuple[int, int]:
    if table == "events_raw":
        sql = """
            SELECT COUNT(*), COALESCE(SUM(price_cents), 0)
            FROM events_raw WHERE event_type = 'purchase'
        """
    else:
        sql = f"""
            SELECT COALESCE(SUM(purchase_event_count), 0),
                   COALESCE(SUM(purchase_value_cents), 0)
            FROM {table}
        """
    count, value = conn.execute(sql).fetchone()
    return int(count), int(value)


def build_aggregates(database_path: Path, sqlite_config: dict[str, Any]) -> dict[str, Any]:
    database_path = Path(database_path)
    with closing(sqlite3.connect(database_path)) as conn:
        conn.execute(f"PRAGMA busy_timeout={int(sqlite_config.get('busy_timeout_ms', 5000))}")
        table_info = conn.execute("PRAGMA table_info(events_raw)").fetchall()
        if not table_info:
            raise ValueError("events_raw table is missing")
        declared_types = {row[1]: row[2].upper() for row in table_info}
        if declared_types.get("product_id") != "INTEGER":
            raise ValueError("events_raw.product_id must be INTEGER for numeric Top-K tie ordering")

        conn.execute("BEGIN IMMEDIATE")
        conn.executescript("""
            DROP TABLE IF EXISTS daily_brand_product_metrics;
            DROP TABLE IF EXISTS daily_brand_metrics;

            CREATE TABLE daily_brand_metrics (
                event_date TEXT NOT NULL,
                brand TEXT NOT NULL,
                purchase_event_count INTEGER NOT NULL,
                purchase_value_cents INTEGER NOT NULL,
                PRIMARY KEY (event_date, brand)
            ) WITHOUT ROWID;

            CREATE TABLE daily_brand_product_metrics (
                event_date TEXT NOT NULL,
                brand TEXT NOT NULL,
                product_id INTEGER NOT NULL,
                purchase_event_count INTEGER NOT NULL,
                purchase_value_cents INTEGER NOT NULL,
                PRIMARY KEY (event_date, brand, product_id)
            ) WITHOUT ROWID;

            INSERT INTO daily_brand_metrics (
                event_date, brand, purchase_event_count, purchase_value_cents
            )
            SELECT event_date, brand, COUNT(*), SUM(price_cents)
            FROM events_raw
            WHERE event_type = 'purchase'
            GROUP BY event_date, brand;

            INSERT INTO daily_brand_product_metrics (
                event_date, brand, product_id, purchase_event_count, purchase_value_cents
            )
            SELECT event_date, brand, product_id, COUNT(*), SUM(price_cents)
            FROM events_raw
            WHERE event_type = 'purchase'
            GROUP BY event_date, brand, product_id;
        """)
        conn.execute(
            f"CREATE INDEX IF NOT EXISTS idx_events_raw_query ON events_raw ({_index_columns(sqlite_config, 'raw_index')})"
        )
        conn.execute(
            f"CREATE INDEX idx_daily_brand_query ON daily_brand_metrics ({_index_columns(sqlite_config, 'daily_brand_index')})"
        )
        conn.execute(
            "CREATE INDEX idx_daily_brand_product_query "
            f"ON daily_brand_product_metrics ({_index_columns(sqlite_config, 'daily_brand_product_index')})"
        )
        conn.execute("ANALYZE")

        raw_count, raw_value = _totals(conn, "events_raw")
        brand_count, brand_value = _totals(conn, "daily_brand_metrics")
        product_count, product_value = _totals(conn, "daily_brand_product_metrics")
        if (raw_count, raw_value) != (brand_count, brand_value):
            raise RuntimeError("daily_brand_metrics totals do not match raw purchase totals")
        if (raw_count, raw_value) != (product_count, product_value):
            raise RuntimeError("daily_brand_product_metrics totals do not match raw purchase totals")
        conn.commit()

        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        summary = {
            "database": str(database_path.resolve()),
            "integrity_check": integrity,
            "raw_purchase_event_count": raw_count,
            "raw_purchase_value_cents": raw_value,
            "daily_brand_event_count": brand_count,
            "daily_brand_value_cents": brand_value,
            "daily_brand_product_event_count": product_count,
            "daily_brand_product_value_cents": product_value,
            "daily_brand_rows": conn.execute("SELECT COUNT(*) FROM daily_brand_metrics").fetchone()[0],
            "daily_brand_product_rows": conn.execute("SELECT COUNT(*) FROM daily_brand_product_metrics").fetchone()[0],
            "indexes": [row[0] for row in conn.execute("""
                SELECT name FROM sqlite_master
                WHERE type = 'index' AND name NOT LIKE 'sqlite_autoindex%'
                ORDER BY name
            """)],
        }
    summary["database_size_bytes"] = database_path.stat().st_size
    return summary


def explain_queries(database_path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    with closing(sqlite3.connect(database_path)) as conn:
        candidate = conn.execute("""
            SELECT brand, MIN(event_date), MAX(event_date), COUNT(*) AS n
            FROM events_raw
            WHERE event_type = 'purchase' AND brand <> '__unknown__'
            GROUP BY brand
            ORDER BY n DESC, brand ASC
            LIMIT 1
        """).fetchone()
        if candidate is None:
            raise RuntimeError("No non-empty known-brand purchase data available for EXPLAIN")
        brand, start_date, max_date, purchase_events = candidate
        end_date = (date.fromisoformat(max_date) + timedelta(days=1)).isoformat()
        context = {
            "brand": brand, "start_date": start_date, "end_date_exclusive": end_date,
            "candidate_purchase_events": purchase_events,
        }
        queries = [
            ("Q1 Raw SQL", """
                SELECT COUNT(*), COALESCE(SUM(price_cents), 0)
                FROM events_raw
                WHERE event_type = 'purchase' AND brand = ?
                  AND event_date >= ? AND event_date < ?
            """, (brand, start_date, end_date)),
            ("Q1 Pre-aggregated SQL", """
                SELECT COALESCE(SUM(purchase_event_count), 0),
                       COALESCE(SUM(purchase_value_cents), 0)
                FROM daily_brand_metrics
                WHERE brand = ? AND event_date >= ? AND event_date < ?
            """, (brand, start_date, end_date)),
            ("Q2 Raw SQL", """
                SELECT product_id, COUNT(*), SUM(price_cents) AS purchase_value_cents
                FROM events_raw
                WHERE event_type = 'purchase' AND brand = ?
                  AND event_date >= ? AND event_date < ?
                GROUP BY product_id
                ORDER BY purchase_value_cents DESC, product_id ASC
                LIMIT 20
            """, (brand, start_date, end_date)),
            ("Q2 Pre-aggregated SQL", """
                SELECT product_id, SUM(purchase_event_count),
                       SUM(purchase_value_cents) AS purchase_value_cents
                FROM daily_brand_product_metrics
                WHERE brand = ? AND event_date >= ? AND event_date < ?
                GROUP BY product_id
                ORDER BY purchase_value_cents DESC, product_id ASC
                LIMIT 20
            """, (brand, start_date, end_date)),
        ]
        plans = []
        for name, sql, params in queries:
            plan_rows = conn.execute("EXPLAIN QUERY PLAN " + sql, params).fetchall()
            plans.append({"name": name, "sql": " ".join(sql.split()), "plan": [list(row) for row in plan_rows]})
    return context, plans


def write_explain_plans(path: Path, scale: str, context: dict[str, Any],
                        plans: list[dict[str, Any]]) -> None:
    lines = [f"Scale: {scale}", f"Context: {json.dumps(context, sort_keys=True)}", ""]
    for item in plans:
        lines.extend([f"[{item['name']}]", item["sql"]])
        lines.extend(" | ".join(str(value) for value in row) for row in item["plan"])
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def write_scale_explain_plans(results_dir: Path, scale: str,
                              context: dict[str, Any],
                              plans: list[dict[str, Any]]) -> Path:
    """Keep each scale's evidence separate while retaining the original S filename."""
    output = Path(results_dir) / f"explain_plans_{scale}.txt"
    write_explain_plans(output, scale, context, plans)
    if scale == "S":
        write_explain_plans(Path(results_dir) / "explain_plans.txt", scale, context, plans)
    return output


def main() -> int:
    project = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scale", choices=("S", "M", "L"), default="S")
    parser.add_argument("--config", type=Path, default=project / "configs" / "experiment.yaml")
    parser.add_argument("--database", type=Path)
    args = parser.parse_args()

    config = load_config(args.config)
    database = args.database or project / "data" / f"rees46_{args.scale}.db"
    summary = build_aggregates(database, config["sqlite"])
    context, plans = explain_queries(database)
    summary["explain_context"] = context
    summary["query_plans"] = plans
    results = project / "results"
    results.mkdir(parents=True, exist_ok=True)
    (results / f"aggregate_{args.scale}_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    write_scale_explain_plans(results, args.scale, context, plans)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
