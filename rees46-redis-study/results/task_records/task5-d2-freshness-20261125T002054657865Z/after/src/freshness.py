#!/usr/bin/env python3
"""Execute the controlled serial D2 TTL-only and exact invalidation protocol."""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from functools import partial
from pathlib import Path

import aggregate
import benchmark
import cache_service
import prepare
import prepare_freshness
import queries

PROJECT = Path(__file__).resolve().parents[1]


def _now():
    return datetime.now(timezone.utc).isoformat()


def copy_t0_to_working(t0_db: Path, working_db: Path) -> None:
    """Create a separately writable copy; never alter the immutable D1 snapshot."""
    t0_db, working_db = Path(t0_db), Path(working_db)
    prepare_freshness._check_targets((working_db,), (working_db,))
    before = prepare_freshness._fingerprint(t0_db)
    with closing(prepare_freshness._readonly(t0_db)) as source:
        metadata = dict(source.execute("SELECT key,value FROM build_metadata"))
        if metadata.get("freshness_state") != "T0" or metadata.get("complete") != "true":
            raise ValueError("D2 requires a completed immutable T0 snapshot")
        working_db.parent.mkdir(parents=True, exist_ok=True)
        working_db.open("xb").close()
        with closing(sqlite3.connect(working_db)) as working:
            source.backup(working)
            prepare_freshness._metadata(working, {"immutable_snapshot": "false", "working_copy_of": str(t0_db.resolve())})
    if prepare_freshness._fingerprint(t0_db) != before:
        raise RuntimeError("Immutable T0 changed during copy")


def apply_heldout_transaction(working_db: Path, heldout_db: Path, config: dict | None = None) -> dict:
    """Insert Heldout and increment both aggregate grains in one atomic transaction."""
    working_db, heldout_db = Path(working_db), Path(heldout_db)
    if working_db.resolve() == heldout_db.resolve():
        raise ValueError("Working and Heldout databases must be distinct")
    config = config or prepare.load_config(PROJECT / "configs/experiment.yaml")
    started = time.perf_counter_ns()
    with closing(sqlite3.connect(working_db.resolve().as_uri() + "?mode=rw", uri=True)) as conn:
        prepare.configure_database(conn, config)
        metadata = dict(conn.execute("SELECT key,value FROM build_metadata"))
        if metadata.get("freshness_state") != "T0" or metadata.get("immutable_snapshot") != "false":
            raise ValueError("Refresh requires the writable T0 working copy, not an immutable or T1 DB")
        conn.execute("ATTACH DATABASE ? AS heldout", (prepare_freshness._uri(heldout_db),))
        if conn.execute("PRAGMA main.table_info(events_raw)").fetchall() != conn.execute("PRAGMA heldout.table_info(events_raw)").fetchall():
            raise ValueError("Heldout events_raw schema must match working events_raw")
        heldout_count, heldout_value = conn.execute(
            "SELECT COUNT(*),COALESCE(SUM(price_cents),0) FROM heldout.events_raw"
        ).fetchone()
        if conn.execute("SELECT COUNT(*) FROM heldout.events_raw WHERE event_type<>'purchase'").fetchone()[0]:
            raise ValueError("Heldout must contain purchase events only")
        before_rows = conn.execute("SELECT COUNT(*) FROM events_raw").fetchone()[0]
        before_count, before_value = aggregate._totals(conn, "events_raw")
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("INSERT INTO events_raw SELECT * FROM heldout.events_raw")
            conn.execute("""
                INSERT INTO daily_brand_metrics(event_date,brand,purchase_event_count,purchase_value_cents)
                SELECT event_date,brand,COUNT(*),SUM(price_cents) FROM heldout.events_raw
                WHERE event_type='purchase' GROUP BY event_date,brand
                ON CONFLICT(event_date,brand) DO UPDATE SET
                  purchase_event_count=daily_brand_metrics.purchase_event_count+excluded.purchase_event_count,
                  purchase_value_cents=daily_brand_metrics.purchase_value_cents+excluded.purchase_value_cents
            """)
            conn.execute("""
                INSERT INTO daily_brand_product_metrics(event_date,brand,product_id,purchase_event_count,purchase_value_cents)
                SELECT event_date,brand,product_id,COUNT(*),SUM(price_cents) FROM heldout.events_raw
                WHERE event_type='purchase' GROUP BY event_date,brand,product_id
                ON CONFLICT(event_date,brand,product_id) DO UPDATE SET
                  purchase_event_count=daily_brand_product_metrics.purchase_event_count+excluded.purchase_event_count,
                  purchase_value_cents=daily_brand_product_metrics.purchase_value_cents+excluded.purchase_value_cents
            """)
            totals = {table: aggregate._totals(conn, table) for table in
                      ("events_raw", "daily_brand_metrics", "daily_brand_product_metrics")}
            after_rows = conn.execute("SELECT COUNT(*) FROM events_raw").fetchone()[0]
            expected = (before_count + heldout_count, before_value + heldout_value)
            if any(value != expected for value in totals.values()) or after_rows != before_rows + heldout_count:
                raise RuntimeError("Refresh count/value conservation failed before COMMIT")
            conn.executemany("INSERT INTO build_metadata(key,value) VALUES (?,?) "
                             "ON CONFLICT(key) DO UPDATE SET value=excluded.value", [
                ("freshness_state", "T1"), ("selected_rows", str(after_rows)),
                ("purchase_rows", str(expected[0])), ("refresh_inserted_rows", str(heldout_count))])
            conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    return {"committed": True, "committed_at_utc": _now(), "inserted_events": heldout_count,
            "before_total_rows": before_rows, "after_total_rows": after_rows,
            "purchase_event_count": expected[0], "purchase_value_cents": expected[1],
            "table_totals": {key: list(value) for key, value in totals.items()},
            "refresh_time_ms": (time.perf_counter_ns() - started) / 1_000_000}


class _ProtocolStop(RuntimeError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _validate_keys(selection):
    keys = selection["keys"] if isinstance(selection, dict) else selection
    if not keys or len({key["key_id"] for key in keys}) != len(keys):
        raise ValueError("Selection must contain distinct affected key IDs")
    for key in keys:
        request = cache_service.normalize_request(key["query_type"], key["brand"], key["start_date"], key["end_date_exclusive"], key["k"])
        if request["brand"] == "__unknown__" or key["k"] != 20 or key["start_date"] < "2019-10-01" or key["end_date_exclusive"] > "2020-03-01":
            raise ValueError("D2 requires covered known-brand Top20 keys")
        if date.fromisoformat(key["end_date_exclusive"]) - date.fromisoformat(key["start_date"]) != timedelta(days=30):
            raise ValueError("D2 requires 30-day windows")
        for label in ("t0", "t1"):
            raw = key[f"{label}_response_json"].encode("utf-8")
            if queries.serialize_response(json.loads(raw)) != raw or hashlib.sha256(raw).hexdigest() != key[f"{label}_response_sha256"]:
                raise ValueError("D1 canonical truth JSON/SHA is invalid")
        if key["t0_response_sha256"] == key["t1_response_sha256"]:
            raise ValueError("Every affected key must have changed canonical truth")
    return keys


def execute_freshness_protocol(working_db: Path, selection, redis_client, namespace: str,
                               ttl_seconds: int = 3600, *, heldout_database: Path | None = None,
                               run_id: str | None = None, config: dict | None = None,
                               sentinel_key: str | None = None, sentinel_value: bytes | None = None) -> tuple[list[dict], dict]:
    """Run fresh service instances per phase; return all evidence even on failure."""
    keys = _validate_keys(selection)
    if heldout_database is None:
        raise ValueError("heldout_database must be supplied explicitly")
    if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int) or ttl_seconds <= 0:
        raise ValueError("ttl_seconds must be positive")
    config = config or prepare.load_config(PROJECT / "configs/experiment.yaml")
    run_id = run_id or namespace
    controlled = [cache_service.build_cache_key(namespace, "M", "v1", cache_service.normalize_request(
        key["query_type"], key["brand"], key["start_date"], key["end_date_exclusive"], key["k"])) for key in keys]
    if len(set(controlled)) != len(keys):
        raise ValueError("Selection contains duplicate Redis identities")
    redis_client.ping()
    if list(redis_client.scan_iter(match=f"rees46:{namespace}:*", count=1000)):
        raise ValueError("Namespace is already occupied; do not delete unproven keys")
    owned_sentinel = sentinel_key is None
    sentinel_key = sentinel_key or f"rees46:d2-sentinel:{run_id}"
    if sentinel_key.startswith(f"rees46:{namespace}:"):
        raise ValueError("Sentinel must be outside the experiment namespace")
    if owned_sentinel:
        sentinel_value = f"d2-owned-sentinel:{run_id}:{uuid.uuid4().hex}".encode()
        if not redis_client.set(sentinel_key, sentinel_value, nx=True, ex=max(ttl_seconds, 3600)):
            raise ValueError("Sentinel key exists; use a fresh Run ID")
    elif sentinel_value is None or redis_client.get(sentinel_key) != sentinel_value:
        raise ValueError("Provided sentinel does not have its expected value")
    rows = []
    for key, cache_key in zip(keys, controlled):
        row = {field: key[field] for field in ("key_id", "query_type", "brand", "start_date", "end_date_exclusive", "k",
                 "t0_response_json", "t1_response_json", "t0_response_sha256", "t1_response_sha256")}
        row.update(run_id=run_id, namespace=namespace, scale="M", cache_key=cache_key, ttl=ttl_seconds,
                   affected_key_count=len(keys), deleted="", invalidation_time_ms="", key_invalidation_time_ms="",
                   t2_ttl="", t3_ttl_before_del="", t2_equals_t0="", t2_equals_t1="", stale_before="", stale_after="",
                   t1_committed_at_utc="", t2_observed_at_utc="", t3_invalidated_at_utc="")
        for prefix in ("t0_first", "t0_second", "t2", "t4_first", "t4_second"):
            for field in ("hit", "backend_queries", "response_json", "sha256", "equals_truth"):
                row[f"{prefix}_{field}"] = ""
        rows.append(row)
    summary = {"run_id": run_id, "namespace": namespace, "protocol": "controlled serial T0-T4; not concurrent consistency",
               "ttl_seconds": ttl_seconds, "affected_key_count": len(keys), "status": "running", "passed": False,
               "deleted_keys_total": 0, "repopulation_miss_count_total": 0, "invalidation_time_ms": 0,
               "timeline": [], "sentinel_key": sentinel_key, "sentinel_expected_value": sentinel_value.decode(),
               "sentinel_owned_by_run": owned_sentinel, "sentinel_preserved_after_cleanup": False}
    phase = "T0a"
    connect = partial(benchmark._connect_formal, settings=config["sqlite"])

    def run_phase(label, prefix, expected):
        summary["timeline"].append({"phase": label, "started_at_utc": _now()})
        with cache_service.CacheAsideService(working_db, redis_client, "M", namespace, ttl_seconds, connect=connect) as service:
            for key, row in zip(keys, rows):
                execution = service.execute(key["query_type"], key["brand"], key["start_date"], key["end_date_exclusive"], key["k"])
                digest = hashlib.sha256(execution.response_bytes).hexdigest()
                row.update({f"{prefix}_hit": execution.cache_hit, f"{prefix}_backend_queries": execution.backend_queries,
                    f"{prefix}_response_json": execution.response_bytes.decode("utf-8", errors="replace"),
                    f"{prefix}_sha256": digest, f"{prefix}_equals_truth": digest == key[f"{expected}_response_sha256"]})
                if prefix == "t2":
                    row.update(t2_equals_t0=digest == key["t0_response_sha256"], t2_equals_t1=digest == key["t1_response_sha256"],
                               stale_before=int(digest != key["t1_response_sha256"]), t2_observed_at_utc=_now())
        summary["timeline"][-1]["finished_at_utc"] = _now()
        print(f"D2: {label} completed for {len(keys)} keys", flush=True)

    try:
        run_phase("T0a", "t0_first", "t0")
        phase = "T0b"
        run_phase("T0b", "t0_second", "t0")
        if not all(not row["t0_first_hit"] and row["t0_first_backend_queries"] == 1 and row["t0_first_equals_truth"]
                   and row["t0_second_hit"] and row["t0_second_backend_queries"] == 0 and row["t0_second_equals_truth"] for row in rows):
            raise _ProtocolStop("invalid_t0_cache_state", "T0 Miss/Hit or T0 truth did not match")
        phase = "T1"
        summary["refresh"] = apply_heldout_transaction(working_db, heldout_database, config=config)
        for row in rows:
            row["t1_committed_at_utc"] = summary["refresh"]["committed_at_utc"]
        print("D2: T1 refresh committed", flush=True)
        phase = "T2"
        for row in rows:
            row["t2_ttl"] = redis_client.ttl(row["cache_key"])
        if any(row["t2_ttl"] <= 0 for row in rows):
            raise _ProtocolStop("invalid_ttl_expired", "T2 TTL expired or key missing; preserve evidence and use a new Run ID")
        run_phase("T2", "t2", "t0")
        if not all(row["t2_hit"] and row["t2_backend_queries"] == 0 and row["t2_equals_t0"] and not row["t2_equals_t1"] for row in rows):
            raise _ProtocolStop("unexpected_t2_state", "Valid-TTL observation differs from expected cached T0; retain and diagnose")
        phase = "T3"
        for row in rows:
            row["t3_ttl_before_del"] = redis_client.ttl(row["cache_key"])
        if any(row["t3_ttl_before_del"] <= 0 for row in rows):
            raise _ProtocolStop("invalid_ttl_expired", "TTL expired before T3 invalidation")
        start = time.perf_counter_ns()
        for row in rows:
            key_start = time.perf_counter_ns()
            row["deleted"] = redis_client.delete(row["cache_key"])
            row["key_invalidation_time_ms"] = (time.perf_counter_ns() - key_start) / 1_000_000
            row["t3_invalidated_at_utc"] = _now()
            summary["deleted_keys_total"] += row["deleted"]
        summary["invalidation_time_ms"] = (time.perf_counter_ns() - start) / 1_000_000
        if summary["deleted_keys_total"] != len(keys):
            raise _ProtocolStop("invalid_deleted_count", "Exact DEL count does not equal controlled key count")
        print(f"D2: T3 precisely deleted {summary['deleted_keys_total']} keys", flush=True)
        phase = "T4a"
        run_phase("T4a", "t4_first", "t1")
        phase = "T4b"
        run_phase("T4b", "t4_second", "t1")
        for row in rows:
            row["stale_after"] = int(not (row["t4_first_equals_truth"] and row["t4_second_equals_truth"]))
        with closing(connect(Path(working_db))) as conn:
            for key in keys:
                args = (key["brand"], key["start_date"], key["end_date_exclusive"])
                for path in ("raw", "preagg"):
                    value = queries.brand_summary(conn, path, *args) if key["query_type"] == "q1" else queries.top_products(conn, path, *args, key["k"])
                    if hashlib.sha256(queries.serialize_response(value)).hexdigest() != key["t1_response_sha256"]:
                        raise _ProtocolStop("invalid_working_truth", "Committed working Raw/Preagg does not match D1 T1 truth")
        summary["sentinel_preserved_after_invalidation"] = redis_client.get(sentinel_key) == sentinel_value
        summary["status"] = "passed"
    except Exception as exc:
        summary.update(status=exc.status if isinstance(exc, _ProtocolStop) else "failed_protocol",
                       failed_phase=phase, error_type=type(exc).__name__, error_message=str(exc))
    finally:
        try:
            summary["cleanup_deleted_keys"] = redis_client.delete(*controlled)
            summary["namespace_leftovers"] = len(list(redis_client.scan_iter(match=f"rees46:{namespace}:*", count=1000)))
            summary["sentinel_preserved_after_cleanup"] = redis_client.get(sentinel_key) == sentinel_value
        except Exception as exc:
            summary.update(status="failed_cleanup", cleanup_error=str(exc), namespace_leftovers=None)
    summary.update(t0_first_misses=sum(row["t0_first_hit"] is False for row in rows),
                   t0_second_hits=sum(row["t0_second_hit"] is True for row in rows),
                   stale_before=sum(row["stale_before"] == 1 for row in rows),
                   stale_after=sum(row["stale_after"] == 1 for row in rows),
                   repopulation_miss_count_total=sum(row["t4_first_hit"] is False for row in rows),
                   t4_second_hits=sum(row["t4_second_hit"] is True for row in rows))
    summary["passed"] = summary["status"] == "passed" and summary["namespace_leftovers"] == 0 and summary["sentinel_preserved_after_cleanup"] and all(
        row["t4_first_hit"] is False and row["t4_first_backend_queries"] == 1 and row["t4_first_equals_truth"]
        and row["t4_second_hit"] is True and row["t4_second_backend_queries"] == 0 and row["t4_second_equals_truth"] for row in rows)
    if not summary["passed"] and summary["status"] == "passed":
        summary["status"] = "invalid_final_checks"
    for row in rows:
        row.update(invalidation_time_ms=summary["invalidation_time_ms"], deleted_keys_total=summary["deleted_keys_total"],
                   repopulation_miss_count_total=summary["repopulation_miss_count_total"], protocol_status=summary["status"])
    return rows, summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--t0-database", type=Path, default=PROJECT / "data/refresh_M_T0.db")
    parser.add_argument("--working-database", type=Path, default=PROJECT / "data/refresh_M.db")
    parser.add_argument("--heldout-database", type=Path, default=PROJECT / "data/refresh_M_heldout.db")
    parser.add_argument("--selection", type=Path, default=PROJECT / "results/freshness_key_selection.json")
    parser.add_argument("--config", type=Path, default=PROJECT / "configs/experiment.yaml")
    parser.add_argument("--namespace", default="d2-freshness-v1")
    parser.add_argument("--run-id", default="d2-freshness-v1")
    parser.add_argument("--output", type=Path, default=PROJECT / "results/freshness_results.csv")
    parser.add_argument("--summary-output", type=Path, default=PROJECT / "results/freshness_summary.json")
    args = parser.parse_args()
    prepare_freshness._check_targets((args.working_database, args.output, args.summary_output), (args.working_database,))
    config = prepare.load_config(args.config)
    selection = json.loads(args.selection.read_text(encoding="utf-8"))
    keys = _validate_keys(selection)
    if len(keys) != 20 or sum(key["query_type"] == "q1" for key in keys) != 10:
        raise ValueError("Formal D2 requires the D1 Q1=10/Q2=10 affected keys")
    protected = {str(path.resolve()): prepare_freshness._fingerprint(path) for path in
                 (args.t0_database, args.heldout_database, args.selection, Path(selection["truth_source"]))}
    with cache_service.create_redis_client() as client:
        client.ping()
        if list(client.scan_iter(match=f"rees46:{args.namespace}:*", count=1000)):
            raise ValueError("Run namespace already exists")
        copy_t0_to_working(args.t0_database, args.working_database)
        rows, summary = execute_freshness_protocol(args.working_database, selection, client, args.namespace,
            ttl_seconds=config["redis"]["freshness_ttl_seconds"], heldout_database=args.heldout_database,
            run_id=args.run_id, config=config)
    with closing(prepare_freshness._readonly(args.working_database)) as working:
        summary["working_integrity_check"] = working.execute("PRAGMA integrity_check").fetchone()[0]
        summary["working_purchase_totals"] = list(aggregate._totals(working, "events_raw"))
    with closing(prepare_freshness._readonly(Path(selection["truth_source"]))) as truth_conn:
        summary["truth_purchase_totals"] = list(aggregate._totals(truth_conn, "events_raw"))
    summary["protected_inputs"] = protected
    summary["protected_inputs_unchanged"] = all(prepare_freshness._fingerprint(Path(path)) == old for path, old in protected.items())
    summary["gate_5_passed"] = summary["passed"] and summary["working_integrity_check"] == "ok" and summary["working_purchase_totals"] == summary["truth_purchase_totals"] and summary["protected_inputs_unchanged"]
    prepare_freshness._write_csv(args.output, list(rows[0]), rows)
    prepare_freshness._write_json(args.summary_output, summary)
    print(json.dumps({field: summary[field] for field in ("run_id", "status", "gate_5_passed", "affected_key_count", "stale_before", "stale_after", "deleted_keys_total", "repopulation_miss_count_total", "namespace_leftovers")}))
    return 0 if summary["gate_5_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
