#!/usr/bin/env python3
"""Validate Q1/Q2 Raw, Pre-aggregated, and Redis Cache paths on real keys."""

from __future__ import annotations

import argparse
import csv
import json
import random
import sqlite3
import uuid
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable

import redis

import cache_service
import queries


@dataclass(frozen=True)
class ValidationKey:
    brand: str
    start_date: str
    end_date: str


def parse_max_end_date_exclusive(value: str | None) -> str | None:
    """Normalize an optional strict ISO coverage boundary shared by both CLIs."""
    if value is None:
        return None
    try:
        parsed = date.fromisoformat(value).isoformat()
        if parsed != value:
            raise ValueError("noncanonical date")
    except (TypeError, ValueError) as exc:
        raise ValueError("max_end_date_exclusive must use YYYY-MM-DD") from exc
    return parsed


def _validation_candidates(conn: sqlite3.Connection, window_days: int,
                           max_end_date_exclusive: str | None) -> list[ValidationKey]:
    if isinstance(window_days, bool) or not isinstance(window_days, int) or window_days <= 0:
        raise ValueError("window_days must be a positive integer")
    bound = parse_max_end_date_exclusive(max_end_date_exclusive)
    rows = conn.execute(
        """
        SELECT brand, event_date
        FROM daily_brand_metrics
        WHERE brand <> '__unknown__' AND purchase_event_count > 0
        ORDER BY brand, event_date
        """
    ).fetchall()
    candidates = [
        ValidationKey(
            brand=str(brand),
            start_date=str(event_date),
            end_date=(date.fromisoformat(str(event_date)) + timedelta(days=window_days)).isoformat(),
        )
        for brand, event_date in rows
    ]
    return [key for key in candidates if bound is None or key.end_date <= bound]


def select_validation_keys(conn: sqlite3.Connection, seed: int, count: int,
                           window_days: int = 30,
                           max_end_date_exclusive: str | None = None) -> list[ValidationKey]:
    """Choose deterministic non-empty purchase windows while maximizing diversity."""
    if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
        raise ValueError("count must be a positive integer")
    candidates = _validation_candidates(conn, window_days, max_end_date_exclusive)
    random.Random(seed).shuffle(candidates)

    selected: list[ValidationKey] = []
    selected_set: set[ValidationKey] = set()
    brands: set[str] = set()
    dates: set[str] = set()

    def take(candidate: ValidationKey) -> None:
        selected.append(candidate)
        selected_set.add(candidate)
        brands.add(candidate.brand)
        dates.add(candidate.start_date)

    for candidate in candidates:
        if len(selected) == count:
            break
        if candidate.brand not in brands and candidate.start_date not in dates:
            take(candidate)
    for candidate in candidates:
        if len(selected) == count:
            break
        if candidate not in selected_set and (
            candidate.brand not in brands or candidate.start_date not in dates
        ):
            take(candidate)
    for candidate in candidates:
        if len(selected) == count:
            break
        if candidate not in selected_set:
            take(candidate)

    if len(selected) < count:
        raise ValueError(f"only {len(selected)} valid distinct keys available; requested {count}")
    return selected


def select_validation_keys_with_preferred(
    conn: sqlite3.Connection,
    seed: int,
    count: int,
    window_days: int,
    preferred_selection_path: Path,
    max_end_date_exclusive: str | None = None,
) -> tuple[list[ValidationKey], int]:
    """Prefer previously validated non-empty keys, then deterministically supplement."""
    bound = parse_max_end_date_exclusive(max_end_date_exclusive)
    if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
        raise ValueError("count must be a positive integer")
    if isinstance(window_days, bool) or not isinstance(window_days, int) or window_days <= 0:
        raise ValueError("window_days must be a positive integer")
    report = json.loads(Path(preferred_selection_path).read_text(encoding="utf-8"))
    selected: list[ValidationKey] = []
    selected_set: set[ValidationKey] = set()
    for item in report.get("keys", []):
        brand = queries.normalize_brand(item["brand"])
        start_date, end_date = queries.validate_window(item["start_date"], item["end_date"])
        key = ValidationKey(brand, start_date, end_date)
        if bound is not None and (
            key.end_date > bound
            or date.fromisoformat(end_date) - date.fromisoformat(start_date) != timedelta(days=window_days)
        ):
            continue
        if key in selected_set:
            continue
        purchase_count = conn.execute(
            """
            SELECT COALESCE(SUM(purchase_event_count), 0)
            FROM daily_brand_metrics
            WHERE brand = ? AND event_date >= ? AND event_date < ?
            """,
            (key.brand, key.start_date, key.end_date),
        ).fetchone()[0]
        if int(purchase_count) > 0:
            selected.append(key)
            selected_set.add(key)
        if len(selected) == count:
            return selected, len(selected)

    preferred_count = len(selected)
    available = len(_validation_candidates(conn, window_days, bound))
    supplement_count = min(available, count + preferred_count)
    if supplement_count == 0:
        raise ValueError(f"only {len(selected)} valid distinct keys available; requested {count}")
    for candidate in select_validation_keys(conn, seed, supplement_count, window_days, bound):
        if candidate not in selected_set:
            selected.append(candidate)
            selected_set.add(candidate)
        if len(selected) == count:
            break
    if len(selected) < count:
        raise ValueError(f"only {len(selected)} valid distinct keys available; requested {count}")
    return selected, preferred_count


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _write_results(output_path: Path, rows: list[dict[str, Any]]) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def validate_keys(database_path: Path, redis_client: redis.Redis, scale: str,
                  namespace: str, ttl_seconds: int, keys: Iterable[ValidationKey],
                  output_path: Path, k: int = 20) -> tuple[list[dict[str, Any]], list[str]]:
    """Compare all three paths and write one evidence row per key and query type."""
    if output_path.exists():
        raise FileExistsError(f"{output_path} already exists; use a fresh output")
    rows: list[dict[str, Any]] = []
    redis_keys: set[str] = set()
    service = cache_service.CacheAsideService(
        database_path=database_path,
        redis_client=redis_client,
        scale=scale,
        namespace=namespace,
        ttl_seconds=ttl_seconds,
    )
    raw_conn = sqlite3.connect(database_path)
    raw_conn.execute("PRAGMA query_only=ON")
    try:
        for key_id, key in enumerate(keys, start=1):
            for query_type in ("q1", "q2"):
                if query_type == "q1":
                    raw = queries.brand_summary(
                        raw_conn, "raw", key.brand, key.start_date, key.end_date
                    )
                    preagg = queries.brand_summary(
                        raw_conn, "preagg", key.brand, key.start_date, key.end_date
                    )
                else:
                    raw = queries.top_products(
                        raw_conn, "raw", key.brand, key.start_date, key.end_date, k
                    )
                    preagg = queries.top_products(
                        raw_conn, "preagg", key.brand, key.start_date, key.end_date, k
                    )

                first = service.execute(
                    query_type, key.brand, key.start_date, key.end_date, k
                )
                second = service.execute(
                    query_type, key.brand, key.start_date, key.end_date, k
                )
                redis_keys.add(first.cache_key)
                cache = json.loads(second.response_bytes)
                raw_preagg_equal = raw == preagg
                preagg_cache_equal = preagg == cache
                serialized_equal = (
                    queries.serialize_response(raw)
                    == queries.serialize_response(preagg)
                    == second.response_bytes
                )
                count_equal: bool | str = "not_applicable"
                value_equal: bool | str = "not_applicable"
                top20_equal: bool | str = "not_applicable"
                if query_type == "q1":
                    count_equal = (
                        raw["purchase_event_count"]
                        == preagg["purchase_event_count"]
                        == cache["purchase_event_count"]
                    )
                    value_equal = (
                        raw["purchase_value_cents"]
                        == preagg["purchase_value_cents"]
                        == cache["purchase_value_cents"]
                    )
                    query_values_equal = bool(count_equal and value_equal)
                else:
                    top20_equal = raw == preagg == cache
                    query_values_equal = bool(top20_equal)

                passed = all(
                    (
                        raw_preagg_equal,
                        preagg_cache_equal,
                        serialized_equal,
                        query_values_equal,
                        not first.cache_hit,
                        second.cache_hit,
                        second.backend_queries == 0,
                    )
                )
                difference = ""
                if not passed:
                    difference = _json(
                        {
                            "raw": raw,
                            "preagg": preagg,
                            "cache": cache,
                            "cache_first_hit": first.cache_hit,
                            "cache_second_hit": second.cache_hit,
                            "cache_hit_backend_queries": second.backend_queries,
                        }
                    )
                rows.append(
                    {
                        "key_id": key_id,
                        "scale": scale,
                        "query_type": query_type,
                        "brand": key.brand,
                        "start_date": key.start_date,
                        "end_date_exclusive": key.end_date,
                        "k": "" if query_type == "q1" else k,
                        "raw_response_json": _json(raw),
                        "preagg_response_json": _json(preagg),
                        "cache_response_json": _json(cache),
                        "raw_preagg_equal": raw_preagg_equal,
                        "preagg_cache_equal": preagg_cache_equal,
                        "serialized_equal": serialized_equal,
                        "count_equal": count_equal,
                        "value_cents_equal": value_equal,
                        "top20_content_and_order_equal": top20_equal,
                        "cache_first_miss": not first.cache_hit,
                        "cache_second_hit": second.cache_hit,
                        "cache_hit_backend_queries": second.backend_queries,
                        "passed": passed,
                        "difference": difference,
                    }
                )
        if not rows:
            raise ValueError("no validation rows were produced")
        _write_results(output_path, rows)
        return rows, sorted(redis_keys)
    except Exception:
        if redis_keys:
            redis_client.delete(*redis_keys)
        raise
    finally:
        raw_conn.close()
        service.close()


def main() -> int:
    project = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=project / "data" / "rees46_S.db")
    parser.add_argument("--config", type=Path, default=project / "configs" / "experiment.yaml")
    parser.add_argument("--scale", default="S")
    parser.add_argument("--seed", type=int, default=46046)
    parser.add_argument("--key-count", type=int, default=30)
    parser.add_argument("--window-days", type=int, default=30)
    parser.add_argument("--max-end-date-exclusive", type=parse_max_end_date_exclusive)
    parser.add_argument("--k", type=int, default=20)
    parser.add_argument("--namespace")
    parser.add_argument("--preferred-selection", type=Path)
    parser.add_argument("--redis-host", default="127.0.0.1")
    parser.add_argument("--redis-port", type=int, default=6379)
    parser.add_argument("--redis-db", type=int, default=0)
    parser.add_argument(
        "--output", type=Path, default=project / "results" / "validation_results.csv"
    )
    parser.add_argument(
        "--selection-output",
        type=Path,
        default=project / "results" / "validation_key_selection.json",
    )
    args = parser.parse_args()

    if args.output.resolve() == args.selection_output.resolve():
        raise ValueError("Validation CSV and selection outputs must be different files")
    for output in (args.output, args.selection_output):
        if output.exists():
            raise FileExistsError(f"{output} already exists; use a fresh output")

    namespace = args.namespace or f"b5-validation-{uuid.uuid4().hex}"
    preferred_keys_selected = 0
    with closing(sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        if args.preferred_selection:
            selected, preferred_keys_selected = select_validation_keys_with_preferred(
                conn,
                args.seed,
                args.key_count,
                args.window_days,
                args.preferred_selection,
                args.max_end_date_exclusive,
            )
        else:
            selected = select_validation_keys(
                conn, args.seed, args.key_count, args.window_days, args.max_end_date_exclusive
            )

    selection_report = {
        "scale": args.scale,
        "seed": args.seed,
        "requested_key_count": args.key_count,
        "selected_key_count": len(selected),
        "window_days": args.window_days,
        "max_end_date_exclusive": args.max_end_date_exclusive,
        "k": args.k,
        "preferred_selection": (
            str(args.preferred_selection.resolve()) if args.preferred_selection else None
        ),
        "preferred_keys_selected": preferred_keys_selected,
        "rule": (
            "Start with non-unknown brand/event_date rows having purchases in "
            "daily_brand_metrics; sort, seeded-shuffle, then greedily maximize new brand "
            "and start-date coverage before filling remaining distinct window_days keys. "
            "When max_end_date_exclusive is set, filter candidates by end_date <= "
            "the boundary before shuffle and selection, including preferred keys."
        ),
        "unique_brands": len({item.brand for item in selected}),
        "unique_start_dates": len({item.start_date for item in selected}),
        "keys": [asdict(item) for item in selected],
    }
    args.selection_output.parent.mkdir(parents=True, exist_ok=True)
    with args.selection_output.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(selection_report, ensure_ascii=False, indent=2) + "\n")

    ttl_seconds = cache_service.load_redis_ttl(args.config, "performance_ttl_seconds")
    client = cache_service.create_redis_client(args.redis_host, args.redis_port, args.redis_db)
    redis_keys: list[str] = []
    try:
        client.ping()
        rows, redis_keys = validate_keys(
            database_path=args.database,
            redis_client=client,
            scale=args.scale,
            namespace=namespace,
            ttl_seconds=ttl_seconds,
            keys=selected,
            output_path=args.output,
            k=args.k,
        )
        failures = [row for row in rows if not row["passed"]]
        summary = {
            **selection_report,
            "namespace": namespace,
            "validation_rows": len(rows),
            "q1_rows": sum(row["query_type"] == "q1" for row in rows),
            "q2_rows": sum(row["query_type"] == "q2" for row in rows),
            "passed_rows": len(rows) - len(failures),
            "failed_rows": len(failures),
            "results_csv": str(args.output.resolve()),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        if failures:
            print(json.dumps({"failures": failures}, ensure_ascii=False, indent=2))
            return 1
        return 0
    finally:
        if redis_keys:
            client.delete(*redis_keys)
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
