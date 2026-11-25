#!/usr/bin/env python3
"""Run the REES46 smoke test or the formal S/M/L performance matrix."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
import sqlite3
import time
import uuid
from contextlib import ExitStack
from datetime import date
from functools import partial
from pathlib import Path
from typing import Any, Iterable

import redis
import yaml

import cache_service
import queries
from validate import parse_max_end_date_exclusive


WORKLOAD_FIELDS = [
    "request_id",
    "query_key_id",
    "traffic_class",
    "brand",
    "start_date",
    "end_date_exclusive",
    "k",
    "workload_seed",
    "traffic_design",
]


def _write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _check_new_outputs(*paths: Path) -> None:
    if len({path.resolve() for path in paths}) != len(paths):
        raise ValueError("Output files must be different paths")
    for path in paths:
        if path.exists():
            raise FileExistsError(f"{path} already exists; use fresh outputs")


def _check_workload_coverage(rows: Iterable[dict[str, Any]],
                             max_end_date_exclusive: str | None) -> None:
    bound = parse_max_end_date_exclusive(max_end_date_exclusive)
    if bound is not None:
        for row in rows:
            _, end = queries.validate_window(row["start_date"], row["end_date_exclusive"])
            if end > bound:
                raise ValueError(
                    f"Request {row['request_id']} end_date_exclusive {end} exceeds "
                    f"max_end_date_exclusive {bound}"
                )


def generate_workload(selection_path: Path, output_path: Path, seed: int = 46046,
                      total_requests: int = 1000, block_size: int = 100,
                      hot_key_fraction: float = 0.20,
                      hot_request_fraction: float = 0.70,
                      k: int = 20,
                      max_end_date_exclusive: str | None = None) -> list[dict[str, Any]]:
    """Build repeatable blocks whose request mix exactly follows the declared design."""
    _check_new_outputs(Path(output_path))
    if total_requests <= 0 or block_size <= 0 or total_requests % block_size:
        raise ValueError("total_requests must be a positive multiple of block_size")
    if not 0 < hot_key_fraction < 1 or not 0 < hot_request_fraction < 1:
        raise ValueError("hot key and request fractions must be between 0 and 1")
    selection = json.loads(Path(selection_path).read_text(encoding="utf-8"))
    keys = selection.get("keys", [])
    if len(keys) < 2:
        raise ValueError("at least two validated keys are required")
    hot_key_count = max(1, int(len(keys) * hot_key_fraction))
    if hot_key_count >= len(keys):
        raise ValueError("hot key fraction leaves no tail keys")
    hot_requests_per_block = int(round(block_size * hot_request_fraction))
    if hot_requests_per_block <= 0 or hot_requests_per_block >= block_size:
        raise ValueError("block size and request fraction must create hot and tail requests")

    indexed = [(index + 1, key) for index, key in enumerate(keys)]
    hot_keys = indexed[:hot_key_count]
    tail_keys = indexed[hot_key_count:]
    rng = random.Random(seed)
    rows: list[dict[str, Any]] = []
    block_count = total_requests // block_size
    for block_index in range(block_count):
        block: list[tuple[str, int, dict[str, Any]]] = []
        for offset in range(hot_requests_per_block):
            key_id, key = hot_keys[(block_index * hot_requests_per_block + offset) % len(hot_keys)]
            block.append(("hot", key_id, key))
        tail_count = block_size - hot_requests_per_block
        for offset in range(tail_count):
            key_id, key = tail_keys[(block_index * tail_count + offset) % len(tail_keys)]
            block.append(("tail", key_id, key))
        rng.shuffle(block)
        for traffic_class, key_id, key in block:
            rows.append(
                {
                    "request_id": len(rows) + 1,
                    "query_key_id": key_id,
                    "traffic_class": traffic_class,
                    "brand": key["brand"],
                    "start_date": key["start_date"],
                    "end_date_exclusive": key["end_date"],
                    "k": k,
                    "workload_seed": seed,
                    "traffic_design": "synthetic_70pct_hot_not_observed_user_traffic",
                }
            )
    _check_workload_coverage(rows, max_end_date_exclusive)
    _write_csv(Path(output_path), rows, WORKLOAD_FIELDS)
    return rows


def load_workload(path: Path, limit: int | None = None) -> list[dict[str, Any]]:
    with Path(path).open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    if limit is not None:
        if limit <= 0:
            raise ValueError("workload limit must be positive")
        rows = rows[:limit]
    converted: list[dict[str, Any]] = []
    for row in rows:
        converted.append(
            {
                **row,
                "request_id": int(row["request_id"]),
                "query_key_id": int(row["query_key_id"]),
                "k": int(row["k"]),
                "workload_seed": int(row["workload_seed"]),
            }
        )
    if not converted:
        raise ValueError("workload is empty")
    if len({row["request_id"] for row in converted}) != len(converted):
        raise ValueError("request_id values must be unique")
    return converted


def _sequence_digest(rows: Iterable[dict[str, Any]]) -> str:
    identity = [
        {
            "request_id": row["request_id"],
            "brand": row["brand"],
            "start_date": row["start_date"],
            "end_date_exclusive": row["end_date_exclusive"],
            "k": row["k"],
        }
        for row in rows
    ]
    canonical = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _percentile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * percentile
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def _response_for_sql(conn: sqlite3.Connection, query_type: str, query_path: str,
                      request: dict[str, Any]) -> tuple[bytes, float]:
    sql_start = time.perf_counter_ns()
    if query_type == "q1":
        response = queries.brand_summary(
            conn,
            query_path,
            request["brand"],
            request["start_date"],
            request["end_date_exclusive"],
        )
    else:
        response = queries.top_products(
            conn,
            query_path,
            request["brand"],
            request["start_date"],
            request["end_date_exclusive"],
            request["k"],
        )
    sql_execution_ms = (time.perf_counter_ns() - sql_start) / 1_000_000
    return queries.serialize_response(response), sql_execution_ms


RAW_FIELDS = [
    "run_id", "group_id", "execution_order", "namespace", "scale", "query_type",
    "query_path", "phase", "timed", "sequence_position", "request_id",
    "query_key_id", "traffic_class", "brand", "start_date", "end_date_exclusive",
    "k", "cache_hit", "cache_miss", "backend_queries", "sql_execution_ms",
    "end_to_end_ms", "response_sha256", "response_bytes", "response_matches_raw",
    "error_type", "error_message",
]


SUMMARY_FIELDS = [
    "run_id", "run_type", "group_id", "execution_order", "namespace", "scale",
    "query_type", "query_path", "warmup_requests", "timed_requests", "errors",
    "response_mismatches", "backend_queries", "cache_hits", "cache_misses",
    "hit_rate", "p50_ms", "p95_ms", "hit_p50_ms", "miss_p50_ms",
    "timed_wall_clock_ms", "workload_sequence_sha256", "warmup_sequence_sha256",
]


def run_smoke_benchmark(database_path: Path, workload_path: Path,
                        redis_client: redis.Redis, scale: str, run_id: str,
                        ttl_seconds: int, request_count: int,
                        warmup_count: int, raw_output_path: Path,
                        summary_output_path: Path,
                        max_end_date_exclusive: str | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Run Q1/Q2 over Raw, Preagg, and Cache using identical request sequences."""
    _check_new_outputs(Path(raw_output_path), Path(summary_output_path))
    _check_workload_coverage(load_workload(workload_path), max_end_date_exclusive)
    workload = load_workload(workload_path, request_count)
    raw_rows, summaries = _run_round(
        database_path, workload, redis_client, scale, run_id, ttl_seconds, warmup_count
    )
    _write_csv(Path(raw_output_path), raw_rows, RAW_FIELDS)
    _write_csv(Path(summary_output_path), summaries, SUMMARY_FIELDS)
    return raw_rows, summaries


FORMAL_RAW_FIELDS = RAW_FIELDS + ["repeat", "cache_state"]
FORMAL_SUMMARY_FIELDS = SUMMARY_FIELDS + [
    "repeat", "cold_misses", "warmup_errors", "sql_p50_ms", "sql_p95_ms",
    "hit_p95_ms", "miss_p95_ms", "database_size_bytes", "redis_used_memory_before_bytes",
    "redis_used_memory_after_bytes", "sqlite_pragmas", "ttl_seconds",
]
PATHS = ("raw", "preagg", "cache")


def _connect_formal(path: Path, settings: dict[str, Any]) -> sqlite3.Connection:
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        if conn.execute("PRAGMA journal_mode").fetchone()[0] != settings["journal_mode"].lower():
            raise ValueError(f"{path} does not use the configured SQLite journal mode")
        conn.execute(f"PRAGMA synchronous={settings['synchronous']}")
        conn.execute(f"PRAGMA temp_store={settings['temp_store']}")
        conn.execute(f"PRAGMA cache_size=-{int(settings['cache_size_kib'])}")
        conn.execute(f"PRAGMA busy_timeout={int(settings['busy_timeout_ms'])}")
        conn.execute("PRAGMA query_only=ON")
        return conn
    except BaseException:
        conn.close()
        raise


def _run_round(database_path, workload, redis_client, scale, run_id, ttl_seconds,
               warmup_count, *, repeat=1, sqlite_settings=None, report_group=None,
               query_types=("q1", "q2")):
    query_types = tuple(query_types)
    if not query_types or len(set(query_types)) != len(query_types) or any(
        query_type not in {"q1", "q2"} for query_type in query_types
    ):
        raise ValueError("query_types must be a nonempty unique subset of q1/q2")
    formal = sqlite_settings is not None
    if warmup_count < 0 or warmup_count > len(workload):
        raise ValueError("warmup_count must be between zero and request_count")
    warmup = workload[:warmup_count]
    workload_digest = _sequence_digest(workload)
    warmup_digest = _sequence_digest(warmup)
    shift = (repeat - 1) % len(PATHS)
    paths = PATHS[shift:] + PATHS[:shift]
    groups = [(query_type, path) for query_type in query_types for path in paths]
    raw_rows: list[dict[str, Any]] = []
    summaries: list[dict[str, Any]] = []
    connect = partial(_connect_formal, settings=sqlite_settings) if formal else sqlite3.connect

    for execution_order, (query_type, query_path) in enumerate(groups, start=1):
        group_id = f"{scale}-{query_type}-{query_path}"
        if not formal:
            group_id += "-smoke"
        namespace = f"{run_id}-{scale}-r{repeat}-{execution_order}-{query_type}-{query_path}"
        group_start = len(raw_rows)
        conn: sqlite3.Connection | None = None
        service: cache_service.CacheAsideService | None = None
        exact_cache_keys: set[str] = set()
        if query_path == "cache":
            for request in workload:
                normalized = cache_service.normalize_request(
                    query_type,
                    request["brand"],
                    request["start_date"],
                    request["end_date_exclusive"],
                    request["k"],
                )
                exact_cache_keys.add(
                    cache_service.build_cache_key(namespace, scale, "v1", normalized)
                )
            if exact_cache_keys:
                redis_client.delete(*exact_cache_keys)
            service = cache_service.CacheAsideService(
                database_path, redis_client, scale, namespace, ttl_seconds, connect=connect
            )
        else:
            conn = connect(database_path)
            conn.execute("PRAGMA query_only=ON")

        def execute_phase(phase: str, requests: list[dict[str, Any]]) -> None:
            seen_cache_keys: set[str] = set()
            for sequence_position, request in enumerate(requests, start=1):
                request_start = time.perf_counter_ns()
                response_bytes = b""
                sql_execution_ms = 0.0
                cache_hit: bool | str = "not_applicable"
                cache_miss: bool | str = "not_applicable"
                backend_queries = 0
                error_type = ""
                error_message = ""
                cache_key = None
                try:
                    if query_path == "cache":
                        assert service is not None
                        execution = service.execute(
                            query_type,
                            request["brand"],
                            request["start_date"],
                            request["end_date_exclusive"],
                            request["k"],
                        )
                        response_bytes = execution.response_bytes
                        sql_execution_ms = execution.sql_execution_ms
                        cache_hit = execution.cache_hit
                        cache_miss = execution.cache_miss
                        backend_queries = execution.backend_queries
                        cache_key = execution.cache_key
                    else:
                        assert conn is not None
                        response_bytes, sql_execution_ms = _response_for_sql(
                            conn, query_type, query_path, request
                        )
                        backend_queries = 1
                except Exception as exc:  # The raw log is the experiment failure record.
                    error_type = type(exc).__name__
                    error_message = str(exc)
                end_to_end_ms = (time.perf_counter_ns() - request_start) / 1_000_000
                digest = hashlib.sha256(response_bytes).hexdigest() if not error_type else ""
                cache_state = "not_applicable"
                if cache_key is not None:
                    if cache_hit:
                        cache_state = "hit"
                    else:
                        cache_state = "miss" if cache_key in seen_cache_keys else "cold_miss"
                    seen_cache_keys.add(cache_key)
                raw_rows.append(
                    {
                        "run_id": run_id,
                        "group_id": group_id,
                        "execution_order": execution_order,
                        "namespace": namespace,
                        "scale": scale,
                        "query_type": query_type,
                        "query_path": query_path,
                        "phase": phase,
                        "timed": phase == "timed",
                        "sequence_position": sequence_position,
                        "request_id": request["request_id"],
                        "query_key_id": request["query_key_id"],
                        "traffic_class": request["traffic_class"],
                        "brand": request["brand"],
                        "start_date": request["start_date"],
                        "end_date_exclusive": request["end_date_exclusive"],
                        "k": request["k"],
                        "cache_hit": cache_hit,
                        "cache_miss": cache_miss,
                        "backend_queries": backend_queries,
                        "sql_execution_ms": round(sql_execution_ms, 6),
                        "end_to_end_ms": round(end_to_end_ms, 6),
                        "response_sha256": digest,
                        "response_bytes": len(response_bytes),
                        "response_matches_raw": "not_available",
                        "error_type": error_type,
                        "error_message": error_message,
                    }
                )
                if formal:
                    raw_rows[-1].update(repeat=repeat, cache_state=cache_state)

        try:
            execute_phase("warmup", warmup)
            if formal and exact_cache_keys:
                redis_client.delete(*exact_cache_keys)
            memory_before = redis_client.info("memory")["used_memory"] if formal else None
            timed_start = time.perf_counter_ns()
            execute_phase("timed", workload)
            timed_wall_clock_ms = (time.perf_counter_ns() - timed_start) / 1_000_000
            memory_after = redis_client.info("memory")["used_memory"] if formal else None
        finally:
            if service is not None:
                service.close()
            if conn is not None:
                conn.close()
            if exact_cache_keys:
                redis_client.delete(*exact_cache_keys)

        group_rows = raw_rows[group_start:]
        timed_rows = [row for row in group_rows if row["phase"] == "timed"]
        successful = [row for row in timed_rows if not row["error_type"]]
        latencies = [float(row["end_to_end_ms"]) for row in successful]
        hit_latencies = [
            float(row["end_to_end_ms"]) for row in successful if row["cache_hit"] is True
        ]
        miss_latencies = [
            float(row["end_to_end_ms"]) for row in successful if row["cache_miss"] is True
        ]
        cache_hits = sum(row["cache_hit"] is True for row in timed_rows)
        cache_misses = sum(row["cache_miss"] is True for row in timed_rows)
        summaries.append(
            {
                "run_id": run_id,
                "run_type": "formal_matrix" if formal else "S_smoke_not_formal_performance_result",
                "group_id": group_id,
                "execution_order": execution_order,
                "namespace": namespace,
                "scale": scale,
                "query_type": query_type,
                "query_path": query_path,
                "warmup_requests": len(warmup),
                "timed_requests": len(timed_rows),
                "errors": sum(bool(row["error_type"]) for row in timed_rows),
                "response_mismatches": 0,
                "backend_queries": sum(int(row["backend_queries"]) for row in timed_rows),
                "cache_hits": cache_hits,
                "cache_misses": cache_misses,
                "hit_rate": cache_hits / len(timed_rows) if query_path == "cache" else "not_applicable",
                "p50_ms": _percentile(latencies, 0.50),
                "p95_ms": _percentile(latencies, 0.95),
                "hit_p50_ms": _percentile(hit_latencies, 0.50),
                "miss_p50_ms": _percentile(miss_latencies, 0.50),
                "timed_wall_clock_ms": timed_wall_clock_ms,
                "workload_sequence_sha256": workload_digest,
                "warmup_sequence_sha256": warmup_digest,
            }
        )
        if formal:
            sql_times = [row["sql_execution_ms"] for row in successful if row["backend_queries"]]
            summaries[-1].update(
                repeat=repeat,
                cold_misses=sum(row["cache_state"] == "cold_miss" for row in timed_rows),
                warmup_errors=sum(bool(row["error_type"]) for row in group_rows if not row["timed"]),
                sql_p50_ms=_percentile(sql_times, 0.50),
                sql_p95_ms=_percentile(sql_times, 0.95),
                hit_p95_ms=_percentile(hit_latencies, 0.95),
                miss_p95_ms=_percentile(miss_latencies, 0.95),
                database_size_bytes=database_path.stat().st_size,
                redis_used_memory_before_bytes=memory_before,
                redis_used_memory_after_bytes=memory_after,
                sqlite_pragmas=json.dumps(sqlite_settings, sort_keys=True),
                ttl_seconds=ttl_seconds,
            )
            if report_group:
                report_group(f"{scale} round {repeat} {query_type} {query_path} completed")

    def response_identity(row):
        return row["query_type"], row["phase"], row["sequence_position"]

    references = {
        response_identity(row): row["response_sha256"]
        for row in raw_rows if row["query_path"] == "raw" and row["response_sha256"]
    }
    by_group = {summary["group_id"]: summary for summary in summaries}
    for row in raw_rows:
        reference = references.get(response_identity(row))
        if row["response_sha256"] and reference:
            row["response_matches_raw"] = row["response_sha256"] == reference
            if not row["response_matches_raw"] and (formal or row["timed"]):
                by_group[row["group_id"]]["response_mismatches"] += 1
    return raw_rows, summaries


def run_formal_benchmark(databases: dict[str, Path], workload_path: Path, redis_client: redis.Redis,
                         config: dict[str, Any], run_id: str, request_count: int,
                         warmup_count: int, repeats: int, raw_output: Path,
                         summary_output: Path,
                         max_end_date_exclusive: str | None = None) -> bool:
    _check_new_outputs(raw_output, summary_output)
    full_workload = load_workload(workload_path)
    _check_workload_coverage(full_workload, max_end_date_exclusive)
    if request_count <= 0:
        raise ValueError("request_count must be positive")
    workload = full_workload[:request_count]
    if len(workload) != request_count:
        raise ValueError(f"Requested {request_count} rows, found {len(workload)} in the workload")
    if repeats < 3 or not 0 < warmup_count <= request_count:
        raise ValueError("Formal matrix requires three or more repeats and a valid warm-up prefix")
    for row in workload:
        days = date.fromisoformat(row["end_date_exclusive"]) - date.fromisoformat(row["start_date"])
        if days.days != 30 or row["k"] != 20:
            raise ValueError("Formal matrix requires 30-day windows and Top-20")
    for scale, database in databases.items():
        with ExitStack() as stack:
            conn = _connect_formal(database, config["sqlite"])
            stack.callback(conn.close)
            metadata = dict(conn.execute("SELECT key, value FROM build_metadata"))
            if metadata.get("scale") != scale or metadata.get("complete") != "true":
                raise ValueError(f"Build metadata does not identify a completed {scale} database")

    if raw_output.resolve() == summary_output.resolve():
        raise ValueError("Raw and summary outputs must be different files")
    for path in (raw_output, summary_output):
        if path.exists():
            raise FileExistsError(f"{path} already exists. Specify a fresh --output-dir.")
        path.parent.mkdir(parents=True, exist_ok=True)
    with raw_output.open("x", encoding="utf-8", newline="") as raw_stream, \
            summary_output.open("x", encoding="utf-8", newline="") as summary_stream:
        raw_writer = csv.DictWriter(raw_stream, fieldnames=FORMAL_RAW_FIELDS)
        summary_writer = csv.DictWriter(summary_stream, fieldnames=FORMAL_SUMMARY_FIELDS)
        raw_writer.writeheader()
        summary_writer.writeheader()
        for scale, database in databases.items():
            for repeat in range(1, repeats + 1):
                rows, summaries = _run_round(
                    database, workload, redis_client, scale, run_id,
                    config["redis"]["performance_ttl_seconds"], warmup_count,
                    repeat=repeat, sqlite_settings=config["sqlite"],
                    report_group=partial(print, flush=True),
                )
                raw_writer.writerows(rows)
                summary_writer.writerows(summaries)
                raw_stream.flush()
                summary_stream.flush()
                if any(row["error_type"] or row["response_matches_raw"] is not True for row in rows):
                    print(f"Failed request or missing/mismatched Raw reference: {scale}, round {repeat}")
                    return False
    return True


def main() -> int:
    project = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=project / "data" / "rees46_S.db")
    parser.add_argument("--config", type=Path, default=project / "configs" / "experiment.yaml")
    parser.add_argument(
        "--selection",
        type=Path,
        default=project / "results" / "validation_key_selection.json",
    )
    parser.add_argument(
        "--workload", type=Path, default=project / "configs" / "query_workload.csv"
    )
    parser.add_argument(
        "--raw-output",
        type=Path,
        default=project / "results" / "benchmark_smoke_S_raw.csv",
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=project / "results" / "benchmark_smoke_S_summary.csv",
    )
    parser.add_argument("--scale", default="S")
    parser.add_argument("--seed", type=int, default=46046)
    parser.add_argument("--total-workload-requests", type=int, default=1000)
    parser.add_argument("--request-count", type=int, default=100)
    parser.add_argument("--warmup-count", type=int, default=20)
    parser.add_argument("--run-id")
    parser.add_argument("--max-end-date-exclusive", type=parse_max_end_date_exclusive)
    parser.add_argument("--redis-host", default="127.0.0.1")
    parser.add_argument("--redis-port", type=int, default=6379)
    parser.add_argument("--redis-db", type=int, default=0)
    parser.add_argument("--formal", action="store_true", help="Run the S/M/L matrix")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output-dir", type=Path, default=project / "results")
    parser.set_defaults(request_count=None)
    args = parser.parse_args()

    if args.formal:
        config = yaml.safe_load(args.config.read_text(encoding="utf-8"))
        run_id = args.run_id or f"c3-{uuid.uuid4().hex}"
        print(f"Formal benchmark run: {run_id}", flush=True)
        with cache_service.create_redis_client(args.redis_host, args.redis_port, args.redis_db) as client:
            client.ping()
            passed = run_formal_benchmark(
                {scale: project / "data" / f"rees46_{scale}.db" for scale in ("S", "M", "L")},
                args.workload, client, config, run_id,
                args.request_count if args.request_count is not None else 1000,
                args.warmup_count, args.repeats,
                args.output_dir / "benchmark_raw.csv", args.output_dir / "benchmark_summary.csv",
                max_end_date_exclusive=args.max_end_date_exclusive,
            )
        return 0 if passed else 1

    if args.request_count is None:
        args.request_count = 100

    _check_new_outputs(args.workload, args.raw_output, args.summary_output)
    workload = generate_workload(
        args.selection,
        args.workload,
        seed=args.seed,
        total_requests=args.total_workload_requests,
        block_size=100,
        max_end_date_exclusive=args.max_end_date_exclusive,
    )
    run_id = args.run_id or f"b6-smoke-{uuid.uuid4().hex}"
    ttl_seconds = cache_service.load_redis_ttl(args.config, "performance_ttl_seconds")
    client = cache_service.create_redis_client(args.redis_host, args.redis_port, args.redis_db)
    try:
        client.ping()
        raw_rows, summaries = run_smoke_benchmark(
            database_path=args.database,
            workload_path=args.workload,
            redis_client=client,
            scale=args.scale,
            run_id=run_id,
            ttl_seconds=ttl_seconds,
            request_count=args.request_count,
            warmup_count=args.warmup_count,
            raw_output_path=args.raw_output,
            summary_output_path=args.summary_output,
            max_end_date_exclusive=args.max_end_date_exclusive,
        )
    finally:
        client.close()

    checks = {
        "six_groups_completed": len(summaries) == 6,
        "each_group_has_requested_timed_rows": all(
            row["timed_requests"] == args.request_count for row in summaries
        ),
        "identical_workload_sequence": len(
            {row["workload_sequence_sha256"] for row in summaries}
        ) == 1,
        "no_errors": sum(row["errors"] for row in summaries) == 0,
        "no_response_mismatches": sum(row["response_mismatches"] for row in summaries) == 0,
    }
    report = {
        "run_id": run_id,
        "run_type": "S smoke only; not a formal performance result",
        "workload_rows": len(workload),
        "smoke_requests_per_group": args.request_count,
        "warmup_requests_per_group": args.warmup_count,
        "raw_log_rows": len(raw_rows),
        "groups": summaries,
        "checks": checks,
        "outputs": {
            "workload": str(args.workload.resolve()),
            "raw": str(args.raw_output.resolve()),
            "summary": str(args.summary_output.resolve()),
        },
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
