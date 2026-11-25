#!/usr/bin/env python3
"""Run the supplemental L/Q2 study with matched 7-day and 90-day workloads."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import sqlite3
import tempfile
import uuid
from contextlib import closing
from datetime import date, timedelta
from functools import partial
from pathlib import Path

import yaml

import benchmark
import cache_service
import queries
from validate import parse_max_end_date_exclusive

PROJECT = Path(__file__).resolve().parents[1]
DATA_START = "2019-10-01"
DATA_END = "2020-03-01"


def _window_dates(window_days: int, end_date_exclusive: str) -> tuple[str, str]:
    if isinstance(window_days, bool) or not isinstance(window_days, int) or window_days <= 0:
        raise ValueError("window_days must be a positive integer")
    end = parse_max_end_date_exclusive(end_date_exclusive)
    if end is None:
        raise ValueError("end_date_exclusive is required")
    start = (date.fromisoformat(end) - timedelta(days=window_days)).isoformat()
    if start < DATA_START or end > DATA_END:
        raise ValueError(f"window must fall inside [{DATA_START}, {DATA_END})")
    return start, end


def select_common_brands(conn: sqlite3.Connection, end_date_exclusive: str = DATA_END,
                         window_days=(7, 90), count: int = 30, seed: int = 46046) -> list[str]:
    """Intersect nonempty purchase brands, then sort and deterministically shuffle."""
    if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
        raise ValueError("count must be a positive integer")
    windows = tuple(window_days)
    if not windows or len(set(windows)) != len(windows):
        raise ValueError("window_days must contain distinct windows")
    common = None
    for days in windows:
        start, end = _window_dates(days, end_date_exclusive)
        brands = {row[0] for row in conn.execute(
            "SELECT brand FROM daily_brand_metrics WHERE brand <> '__unknown__' "
            "AND event_date >= ? AND event_date < ? AND purchase_event_count > 0 GROUP BY brand",
            (start, end),
        )}
        common = brands if common is None else common & brands
    candidates = sorted(common)
    if len(candidates) < count:
        raise ValueError(f"only {len(candidates)} common purchase brands available; requested {count}")
    random.Random(seed).shuffle(candidates)
    return candidates[:count]


def build_window_workload(brands: list[str], window_days: int, end_date_exclusive: str,
                          output_path: Path, seed: int = 46046,
                          total_requests: int = 1000) -> list[dict]:
    """Reuse the existing 70/30 scheduler; only the window dates differ."""
    benchmark._check_new_outputs(Path(output_path))
    start, end = _window_dates(window_days, end_date_exclusive)
    normalized = [queries.normalize_brand(brand) for brand in brands]
    if len(set(normalized)) != len(normalized) or "__unknown__" in normalized:
        raise ValueError("brands must be distinct known brands")
    selection = {"keys": [{"brand": brand, "start_date": start, "end_date": end} for brand in normalized]}
    with tempfile.TemporaryDirectory(prefix="rees46-c4-selection-") as temp:
        source = Path(temp) / "selection.json"
        source.write_text(json.dumps(selection), encoding="utf-8")
        return benchmark.generate_workload(source, Path(output_path), seed=seed,
                                            total_requests=total_requests, k=20,
                                            max_end_date_exclusive=DATA_END)


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def _validate_window(database_path, workload, redis_client, namespace, ttl, settings, output):
    """Save Q2 nonempty Raw/Preagg/Miss/Hit canonical-response evidence."""
    connect = partial(benchmark._connect_formal, settings=settings)
    identities = {}
    for row in workload:
        identities.setdefault(row["query_key_id"], row)
    owned = set()
    rows = []
    try:
        with closing(connect(database_path)) as conn, cache_service.CacheAsideService(
            database_path, redis_client, "L", namespace, ttl, connect=connect
        ) as service:
            for key_id, request in sorted(identities.items()):
                brand, start, end = request["brand"], request["start_date"], request["end_date_exclusive"]
                normalized = cache_service.normalize_request("q2", brand, start, end, 20)
                owned.add(cache_service.build_cache_key(namespace, "L", "v1", normalized))
                raw = queries.top_products(conn, "raw", brand, start, end, 20)
                preagg = queries.top_products(conn, "preagg", brand, start, end, 20)
                first = service.execute("q2", brand, start, end, 20)
                second = service.execute("q2", brand, start, end, 20)
                raw_bytes, preagg_bytes = queries.serialize_response(raw), queries.serialize_response(preagg)
                passed = bool(raw) and bool(preagg) and (
                    raw_bytes == preagg_bytes == first.response_bytes == second.response_bytes
                    and first.cache_miss and first.backend_queries == 1
                    and second.cache_hit and second.backend_queries == 0
                )
                rows.append({"key_id": key_id, "scale": "L", "query_type": "q2", "brand": brand,
                             "start_date": start, "end_date_exclusive": end, "k": 20,
                             "raw_response_json": raw_bytes.decode("utf-8"),
                             "preagg_response_json": preagg_bytes.decode("utf-8"),
                             "cache_response_json": second.response_bytes.decode("utf-8"),
                             "raw_response_sha256": hashlib.sha256(raw_bytes).hexdigest(),
                             "preagg_response_sha256": hashlib.sha256(preagg_bytes).hexdigest(),
                             "cache_response_sha256": hashlib.sha256(second.response_bytes).hexdigest(),
                             "cache_first_miss": first.cache_miss, "cache_second_hit": second.cache_hit,
                             "cache_hit_backend_queries": second.backend_queries,
                             "passed": passed, "difference": "" if passed else "nonempty/canonical response/cache state mismatch"})
    finally:
        if owned:
            redis_client.delete(*owned)
    benchmark._write_csv(output, rows, list(rows[0]))
    return rows


def run_window_study(database_path: Path, workloads: dict[int, Path], redis_client,
                      repeats: int = 3, warmup_count: int = 20,
                      output_root: Path = PROJECT / "results/c4", *,
                      config_path: Path = PROJECT / "configs/experiment.yaml",
                      run_id: str | None = None) -> bool:
    """Validate every window before Q2-only timing, retaining independent CSVs."""
    database_path, output_root = Path(database_path), Path(output_root)
    if not workloads:
        raise ValueError("at least one window workload is required")
    report_path = output_root / "study_summary.json"
    outputs = [report_path]
    for days in workloads:
        outputs += [output_root / f"window_{days}" / name for name in
                    ("validation_results.csv", "benchmark_raw.csv", "benchmark_summary.csv")]
    benchmark._check_new_outputs(*outputs)
    if repeats < 3:
        raise ValueError("C4 requires at least three repeats")
    loaded, brands, reference_identity, common_end = {}, None, None, None
    traffic_fields = ("request_id", "query_key_id", "traffic_class", "brand", "k", "workload_seed", "traffic_design")
    for days, path in workloads.items():
        rows = benchmark.load_workload(Path(path))
        start, end = _window_dates(days, rows[0]["end_date_exclusive"])
        if not 0 < warmup_count <= len(rows):
            raise ValueError("warmup_count must be between one and the workload size")
        if any(row["start_date"] != start or row["end_date_exclusive"] != end or row["k"] != 20 for row in rows):
            raise ValueError("workload has inconsistent window dates or k")
        identity = [tuple(row[field] for field in traffic_fields) for row in rows]
        ordered = sorted({(row["query_key_id"], row["brand"]) for row in rows})
        if reference_identity is not None and (identity != reference_identity or common_end != end):
            raise ValueError("windows must use the same brands, key order and request/traffic sequence")
        reference_identity, common_end = identity, end
        brands = [brand for _, brand in ordered]
        if len(set(brands)) != len(brands) or "__unknown__" in brands:
            raise ValueError("workload must identify distinct non-unknown brands")
        loaded[days] = rows
    config = yaml.safe_load(Path(config_path).read_text(encoding="utf-8"))
    with closing(benchmark._connect_formal(database_path, config["sqlite"])) as conn:
        metadata = dict(conn.execute("SELECT key,value FROM build_metadata"))
        if metadata.get("scale") != "L" or metadata.get("complete") != "true":
            raise ValueError("C4 requires a completed L database")
    run_id = run_id or f"c4-{uuid.uuid4().hex}"
    redis_client.ping()
    if list(redis_client.scan_iter(match=f"rees46:{run_id}-*", count=1000)):
        raise ValueError("C4 Run ID namespace is already occupied")
    report = {"run_id": run_id, "study": "C4 L-only Q2-only supplemental", "seed": config["sampling"]["seed"],
              "repeats": repeats, "warmup_count": warmup_count, "brands": brands,
              "cross_window_sequence_sha256": hashlib.sha256(json.dumps(reference_identity, separators=(",", ":")).encode()).hexdigest(),
              "ttl_seconds": config["redis"]["performance_ttl_seconds"], "windows": {}, "passed": False}

    def finish(passed):
        report["namespace_leftovers"] = len(list(redis_client.scan_iter(match=f"rees46:{run_id}-*", count=1000)))
        report["passed"] = passed and report["namespace_leftovers"] == 0
        _write_json(report_path, report)
        return report["passed"]

    # Both windows pass this gate before any benchmark output is opened.
    for days, workload in loaded.items():
        rows = _validate_window(database_path, workload, redis_client, f"{run_id}-w{days}-validation",
                                report["ttl_seconds"], config["sqlite"],
                                output_root / f"window_{days}/validation_results.csv")
        passed = sum(row["passed"] for row in rows)
        report["windows"][str(days)] = {"start_date": workload[0]["start_date"], "end_date_exclusive": common_end,
                                       "validation_rows": len(rows), "validation_passed": passed,
                                       "timed_requests_per_group": len(workload)}
        print(f"C4 window {days}: Q2 validation {passed}/{len(rows)}", flush=True)
        if passed != len(rows):
            return finish(False)

    for days, workload in loaded.items():
        folder = output_root / f"window_{days}"
        raw_count = summary_count = 0
        with (folder / "benchmark_raw.csv").open("x", encoding="utf-8", newline="") as raw_stream, \
                (folder / "benchmark_summary.csv").open("x", encoding="utf-8", newline="") as summary_stream:
            raw_writer = csv.DictWriter(raw_stream, fieldnames=benchmark.FORMAL_RAW_FIELDS)
            summary_writer = csv.DictWriter(summary_stream, fieldnames=benchmark.FORMAL_SUMMARY_FIELDS)
            raw_writer.writeheader()
            summary_writer.writeheader()
            for repeat in range(1, repeats + 1):
                rows, summaries = benchmark._run_round(
                    database_path, workload, redis_client, "L", f"{run_id}-w{days}", report["ttl_seconds"],
                    warmup_count, repeat=repeat, sqlite_settings=config["sqlite"], query_types=("q2",),
                    report_group=lambda message: print(f"C4 window {days}: {message}", flush=True),
                )
                for summary in summaries:
                    summary["run_type"] = "C4_L_Q2_supplemental"
                raw_writer.writerows(rows)
                summary_writer.writerows(summaries)
                raw_stream.flush()
                summary_stream.flush()
                raw_count += len(rows)
                summary_count += len(summaries)
                if any(row["error_type"] or row["response_matches_raw"] is not True for row in rows):
                    report["failure"] = {"window_days": days, "repeat": repeat, "reason": "request error or response mismatch"}
                    return finish(False)
        report["windows"][str(days)].update(raw_rows=raw_count, summary_rows=summary_count)
    return finish(True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=PROJECT / "data/rees46_L.db")
    parser.add_argument("--config", type=Path, default=PROJECT / "configs/experiment.yaml")
    parser.add_argument("--end-date-exclusive", default=DATA_END)
    parser.add_argument("--windows", type=int, nargs="+", default=[7, 90])
    parser.add_argument("--brand-count", type=int, default=30)
    parser.add_argument("--seed", type=int, default=46046)
    parser.add_argument("--requests", type=int, default=1000)
    parser.add_argument("--warmup-count", type=int, default=20)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output-root", type=Path, default=PROJECT / "results/c4")
    parser.add_argument("--run-id")
    parser.add_argument("--redis-host", default="127.0.0.1")
    parser.add_argument("--redis-port", type=int, default=6379)
    parser.add_argument("--redis-db", type=int, default=0)
    args = parser.parse_args()
    if args.output_root.exists():
        raise FileExistsError(f"{args.output_root} already exists; choose a fresh output root")
    with closing(sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        brands = select_common_brands(conn, args.end_date_exclusive, args.windows, args.brand_count, args.seed)
    _write_json(args.output_root / "common_brands.json", {"seed": args.seed, "brands": brands,
                "window_days": args.windows, "end_date_exclusive": args.end_date_exclusive,
                "rule": "Exclude __unknown__; intersect purchase brands in all windows; sort; seeded shuffle; take first count."})
    workloads = {}
    for days in args.windows:
        path = args.output_root / f"window_{days}/query_workload.csv"
        build_window_workload(brands, days, args.end_date_exclusive, path, args.seed, args.requests)
        workloads[days] = path
    with cache_service.create_redis_client(args.redis_host, args.redis_port, args.redis_db) as client:
        passed = run_window_study(args.database, workloads, client, args.repeats, args.warmup_count,
                                  args.output_root, config_path=args.config, run_id=args.run_id)
    print(json.dumps({"passed": passed, "output_root": str(args.output_root.resolve())}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
