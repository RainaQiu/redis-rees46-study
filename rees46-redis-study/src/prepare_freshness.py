#!/usr/bin/env python3
"""Build immutable D1 T0/Heldout snapshots and recomputable changed-key truth."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import shutil
import sqlite3
from contextlib import closing
from fractions import Fraction
from pathlib import Path

import aggregate
import prepare
import queries
import validate

PROJECT = Path(__file__).resolve().parents[1]
EVENT_FIELDS = ("source_file", "source_row_number", "event_date", "brand", "product_id", "price_cents")


def _fraction(value):
    try:
        result = Fraction(str(value))
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError("heldout fraction must be finite and between zero and one") from exc
    if not 0 < result < 1:
        raise ValueError("heldout fraction must be between zero and one")
    return result


def _heldout(source_file, source_row_number, seed, fraction):
    identity = f"{seed}\0freshness\0{source_file}\0{source_row_number}".encode("utf-8")
    score = int.from_bytes(hashlib.sha256(identity).digest(), "big")
    return score * fraction.denominator < fraction.numerator * (1 << 256)


def is_heldout_purchase(source_file: str, source_row_number: int, seed: int = 46046,
                         fraction: float = 0.10) -> bool:
    """Use exact rational SHA-256 thresholding in the dedicated freshness domain."""
    if not isinstance(source_file, str) or not source_file:
        raise ValueError("source_file must be nonempty")
    if isinstance(source_row_number, bool) or not isinstance(source_row_number, int) or source_row_number <= 0:
        raise ValueError("source_row_number must be a positive integer")
    return _heldout(source_file, source_row_number, seed, _fraction(fraction))


def _uri(path):
    return Path(path).resolve().as_uri() + "?mode=ro"


def _readonly(path):
    conn = sqlite3.connect(_uri(path), uri=True)
    conn.execute("PRAGMA query_only=ON")
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.execute("PRAGMA cache_size=-131072")
    return conn


def _fingerprint(path):
    path = Path(path)
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"sha256": digest, "size_bytes": path.stat().st_size, "mtime_ns": path.stat().st_mtime_ns}


def _check_targets(paths, databases=()):
    paths = [Path(path) for path in paths]
    if len({path.resolve() for path in paths}) != len(paths):
        raise ValueError("all outputs must have distinct paths")
    for path in paths:
        if path.exists():
            raise FileExistsError(f"{path} already exists; use fresh D1 outputs")
    for path in databases:
        for suffix in ("-wal", "-shm", "-journal"):
            sidecar = Path(str(path) + suffix)
            if sidecar.exists():
                raise FileExistsError(f"{sidecar} has unknown provenance; refusing output reuse")


def _metadata(conn, values):
    conn.executemany("INSERT INTO build_metadata(key,value) VALUES (?,?) "
                     "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     [(key, str(value)) for key, value in values.items()])
    conn.commit()


def create_freshness_snapshot(source_db: Path, t0_db: Path, heldout_db: Path, config: dict,
                              seed: int = 46046, heldout_fraction: float = 0.10) -> dict:
    """Clone read-only M, extract purchase Heldout, then rebuild T0 aggregates."""
    source_db, t0_db, heldout_db = map(Path, (source_db, t0_db, heldout_db))
    _check_targets((t0_db, heldout_db), (t0_db, heldout_db))
    fraction = _fraction(heldout_fraction)
    source_before = _fingerprint(source_db)
    source_wal = Path(str(source_db) + "-wal")
    if source_wal.exists() and source_wal.stat().st_size:
        raise ValueError("source M has a nonempty WAL; stop until its immutable state is established")
    for parent in (t0_db.parent, heldout_db.parent):
        parent.mkdir(parents=True, exist_ok=True)
    free_before = min(shutil.disk_usage(t0_db.parent).free, shutil.disk_usage(heldout_db.parent).free)
    if free_before < 4 * 1024 ** 3:
        raise OSError(f"D1 requires at least 4 GiB free; actual {free_before} bytes")
    with closing(_readonly(source_db)) as source:
        original_metadata = dict(source.execute("SELECT key,value FROM build_metadata"))
        if original_metadata.get("scale") != "M" or original_metadata.get("complete") != "true":
            raise ValueError("source must be a completed M database")
        raw_schema = source.execute("SELECT sql FROM sqlite_master WHERE name='events_raw' AND type='table'").fetchone()[0]
        meta_schema = source.execute("SELECT sql FROM sqlite_master WHERE name='build_metadata' AND type='table'").fetchone()[0]
        source_total = source.execute("SELECT COUNT(*) FROM events_raw").fetchone()[0]
        # Exclusive reservations ensure neither database can overwrite earlier evidence.
        t0_db.open("xb").close()
        heldout_db.open("xb").close()
        with closing(sqlite3.connect(t0_db)) as initial:
            source.backup(initial)
            prepare.configure_database(initial, config)
            _metadata(initial, {"complete": "false", "freshness_state": "building_T0"})
        print("D1: copied read-only M to new T0 working snapshot", flush=True)
        source_purchase = source_value = excluded_count = excluded_value = 0
        with closing(sqlite3.connect(heldout_db)) as excluded:
            prepare.configure_database(excluded, config)
            excluded.execute(raw_schema)
            excluded.execute(meta_schema)
            _metadata(excluded, {"complete": "false", "scale": "M", "freshness_state": "building_Heldout"})
            cursor = source.execute("SELECT * FROM events_raw NOT INDEXED WHERE event_type='purchase'")
            columns = [item[0] for item in cursor.description]
            file_index, row_index, value_index = [columns.index(name) for name in ("source_file", "source_row_number", "price_cents")]
            placeholders = ",".join("?" for _ in columns)
            while batch := cursor.fetchmany(10000):
                selected = []
                for row in batch:
                    source_purchase += 1
                    source_value += row[value_index]
                    if _heldout(row[file_index], row[row_index], seed, fraction):
                        selected.append(row)
                        excluded_count += 1
                        excluded_value += row[value_index]
                excluded.executemany(f"INSERT INTO events_raw VALUES ({placeholders})", selected)
            excluded.commit()
            excluded.execute("CREATE INDEX idx_events_raw_query ON events_raw (" +
                             aggregate._index_columns(config["sqlite"], "raw_index") + ")")
            _metadata(excluded, {"complete": "true", "scale": "M", "freshness_state": "Heldout",
                      "seed": seed, "heldout_fraction": str(heldout_fraction), "selected_rows": excluded_count,
                      "source_database_sha256": source_before["sha256"], "immutable_snapshot": "true"})
            excluded.execute("ANALYZE")
            excluded.commit()
            heldout_integrity = [row[0] for row in excluded.execute("PRAGMA integrity_check")]
        if heldout_integrity != ["ok"]:
            raise RuntimeError("Heldout integrity check failed")
    print(f"D1: held out {excluded_count} / {source_purchase} purchase events", flush=True)
    with closing(sqlite3.connect(t0_db, uri=True)) as initial:
        prepare.configure_database(initial, config)
        initial.execute("ATTACH DATABASE ? AS heldout", (_uri(heldout_db),))
        initial.execute("DELETE FROM events_raw WHERE (source_file,source_row_number) IN "
                        "(SELECT source_file,source_row_number FROM heldout.events_raw)")
        initial.commit()
        initial_total = initial.execute("SELECT COUNT(*) FROM events_raw").fetchone()[0]
        intersection = initial.execute("SELECT COUNT(*) FROM heldout.events_raw h JOIN events_raw t "
                                       "ON h.source_file=t.source_file AND h.source_row_number=t.source_row_number").fetchone()[0]
        initial.execute("ATTACH DATABASE ? AS truth", (_uri(source_db),))
        missing = initial.execute("SELECT COUNT(*) FROM heldout.events_raw h LEFT JOIN truth.events_raw s "
                                  "ON h.source_file=s.source_file AND h.source_row_number=s.source_row_number "
                                  "WHERE s.source_file IS NULL").fetchone()[0]
        mismatch_terms = " OR ".join(f'h."{name}" IS NOT s."{name}"' for name in columns)
        payload_differences = initial.execute("SELECT COUNT(*) FROM heldout.events_raw h JOIN truth.events_raw s "
                                              "ON h.source_file=s.source_file AND h.source_row_number=s.source_row_number "
                                              f"WHERE {mismatch_terms}").fetchone()[0]
        if initial_total + excluded_count != source_total or intersection or missing or payload_differences:
            raise RuntimeError("Heldout/T0 identity, payload or row conservation verification failed")
        _metadata(initial, {"complete": "false", "freshness_state": "T0", "seed": seed,
                  "heldout_fraction": str(heldout_fraction), "selected_rows": initial_total,
                  "source_selected_rows": source_total, "source_database_sha256": source_before["sha256"],
                  "immutable_snapshot": "true"})
    print("D1: T0/Heldout identities disjoint and conserved; rebuilding T0 aggregates", flush=True)
    aggregates = aggregate.build_aggregates(t0_db, config["sqlite"])
    initial_purchase = aggregates["raw_purchase_event_count"]
    if (initial_purchase + excluded_count != source_purchase
            or aggregates["raw_purchase_value_cents"] + excluded_value != source_value
            or initial_total - initial_purchase != source_total - source_purchase
            or aggregates["integrity_check"] != "ok"):
        raise RuntimeError("T0/Heldout purchase count/value or non-purchase conservation failed")
    if _fingerprint(source_db) != source_before:
        raise RuntimeError("Main M database changed during D1 snapshot construction")
    with closing(sqlite3.connect(t0_db)) as conn:
        _metadata(conn, {"complete": "true"})
    result = {"source_database": str(source_db.resolve()), "t0_database": str(t0_db.resolve()),
              "heldout_database": str(heldout_db.resolve()), "seed": seed, "heldout_fraction": heldout_fraction,
              "heldout_fraction_actual": excluded_count / source_purchase if source_purchase else 0,
              "t1_total_rows": source_total, "t0_total_rows": initial_total,
              "t1_purchase_count": source_purchase, "t0_purchase_count": initial_purchase,
              "heldout_purchase_count": excluded_count, "t1_purchase_value_cents": source_value,
              "t0_purchase_value_cents": aggregates["raw_purchase_value_cents"], "heldout_purchase_value_cents": excluded_value,
              "t0_nonpurchase_count": initial_total - initial_purchase,
              "t1_nonpurchase_count": source_total - source_purchase,
              "source_identity_intersection": intersection, "heldout_missing_from_source": missing,
              "heldout_payload_differences_from_source": payload_differences,
              "t0_integrity_check": aggregates["integrity_check"], "heldout_integrity_check": heldout_integrity[0],
              "aggregates": aggregates, "disk_free_bytes_before": free_before,
              "source_fingerprint_unchanged": source_before, "t0_fingerprint": _fingerprint(t0_db),
              "heldout_fingerprint": _fingerprint(heldout_db)}
    print("D1: immutable T0 and Heldout snapshot gates passed", flush=True)
    return result


def _truth(conn, query_type, key, k):
    args = (key.brand, key.start_date, key.end_date)
    if query_type == "q1":
        raw, preagg = [queries.brand_summary(conn, path, *args) for path in ("raw", "preagg")]
    else:
        raw, preagg = [queries.top_products(conn, path, *args, k) for path in ("raw", "preagg")]
    raw_bytes = queries.serialize_response(raw)
    if raw_bytes != queries.serialize_response(preagg):
        raise RuntimeError(f"Raw/Preagg truth mismatch: {query_type}, {key}")
    return raw, raw_bytes


def select_affected_keys(t0_db: Path, t1_db: Path, heldout_db: Path, seed: int = 46046,
                         q1_count: int = 10, q2_count: int = 10, window_days: int = 30,
                         k: int = 20, max_end_date_exclusive: str = "2020-03-01") -> list[dict]:
    """Choose changed canonical responses, prioritizing new brands and start dates."""
    bound = validate.parse_max_end_date_exclusive(max_end_date_exclusive)
    if bound is None or bound > "2020-03-01" or window_days != 30 or k != 20:
        raise ValueError("D1 requires fully covered 30-day windows ending no later than 2020-03-01 and k=20")
    if any(isinstance(n, bool) or not isinstance(n, int) or n <= 0 for n in (q1_count, q2_count)):
        raise ValueError("q1_count and q2_count must be positive integers")
    selected, brands, dates = [], set(), set()
    with closing(_readonly(t0_db)) as initial, closing(_readonly(t1_db)) as truth, closing(_readonly(heldout_db)) as excluded:
        candidates = [key for key in validate._validation_candidates(initial, window_days, bound) if key.start_date >= "2019-10-01"]
        random.Random(seed).shuffle(candidates)
        excluded.row_factory = sqlite3.Row
        for query_type, count in (("q1", q1_count), ("q2", q2_count)):
            chosen, evaluated = set(), {}
            for level in (0, 1, 2):
                for key in candidates:
                    if len(chosen) == count:
                        break
                    if key in chosen:
                        continue
                    new_brand, new_date = key.brand not in brands, key.start_date not in dates
                    if level == 0 and not (new_brand and new_date):
                        continue
                    if level == 1 and not (new_brand or new_date):
                        continue
                    if key not in evaluated:
                        events = [dict(row) for row in excluded.execute(
                            "SELECT " + ",".join(EVENT_FIELDS) + " FROM events_raw WHERE event_type='purchase' "
                            "AND brand=? AND event_date>=? AND event_date<? ORDER BY source_file,source_row_number",
                            (key.brand, key.start_date, key.end_date),
                        )]
                        evaluated[key] = None
                        if events:
                            t0, t0_bytes = _truth(initial, query_type, key, k)
                            t1, t1_bytes = _truth(truth, query_type, key, k)
                            nonempty = t0["purchase_event_count"] > 0 if query_type == "q1" else bool(t0)
                            if nonempty and t0_bytes != t1_bytes:
                                evaluated[key] = {"query_type": query_type, "scale": "M", "brand": key.brand,
                                    "start_date": key.start_date, "end_date_exclusive": key.end_date, "k": k,
                                    "t0_response_json": t0_bytes.decode("utf-8"), "t1_response_json": t1_bytes.decode("utf-8"),
                                    "t0_response_sha256": hashlib.sha256(t0_bytes).hexdigest(),
                                    "t1_response_sha256": hashlib.sha256(t1_bytes).hexdigest(),
                                    "affected_heldout_event_count": len(events), "heldout_events": events}
                    if evaluated[key] is not None:
                        selected.append({"key_id": f"d1-{query_type}-{len(chosen)+1:02d}", **evaluated[key]})
                        chosen.add(key)
                        brands.add(key.brand)
                        dates.add(key.start_date)
            if len(chosen) < count:
                raise ValueError(f"{query_type} only {len(chosen)} changed canonical keys available; requested {count}")
    return selected


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def _write_csv(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-database", type=Path, default=PROJECT / "data/rees46_M.db")
    parser.add_argument("--t0-database", type=Path, default=PROJECT / "data/refresh_M_T0.db")
    parser.add_argument("--heldout-database", type=Path, default=PROJECT / "data/refresh_M_heldout.db")
    parser.add_argument("--config", type=Path, default=PROJECT / "configs/experiment.yaml")
    parser.add_argument("--seed", type=int, default=46046)
    parser.add_argument("--heldout-fraction", type=float, default=0.10)
    parser.add_argument("--q1-count", type=int, default=10)
    parser.add_argument("--q2-count", type=int, default=10)
    parser.add_argument("--window-days", type=int, default=30)
    parser.add_argument("--max-end-date-exclusive", default="2020-03-01")
    parser.add_argument("--summary-output", type=Path, default=PROJECT / "results/freshness_prepare_summary.json")
    parser.add_argument("--selection-output", type=Path, default=PROJECT / "results/freshness_key_selection.json")
    parser.add_argument("--heldout-id-output", type=Path, default=PROJECT / "results/freshness_heldout_event_ids.csv")
    parser.add_argument("--mapping-output", type=Path, default=PROJECT / "results/freshness_key_event_mapping.csv")
    args = parser.parse_args()
    _check_targets((args.t0_database, args.heldout_database, args.summary_output, args.selection_output,
                    args.heldout_id_output, args.mapping_output), (args.t0_database, args.heldout_database))
    config = prepare.load_config(args.config)
    snapshot = create_freshness_snapshot(args.source_database, args.t0_database, args.heldout_database,
                                         config, args.seed, args.heldout_fraction)
    keys = select_affected_keys(args.t0_database, args.source_database, args.heldout_database, args.seed,
                                args.q1_count, args.q2_count, args.window_days, 20, args.max_end_date_exclusive)
    if not 0.095 <= snapshot["heldout_fraction_actual"] <= 0.105:
        raise RuntimeError("Actual Heldout purchase fraction is outside the D1 9.5%-10.5% acceptance range")
    for path, expected in ((args.source_database, snapshot["source_fingerprint_unchanged"]),
                            (args.t0_database, snapshot["t0_fingerprint"]),
                            (args.heldout_database, snapshot["heldout_fingerprint"])):
        if _fingerprint(path) != expected:
            raise RuntimeError(f"Immutable truth changed during key selection: {path}")
    with closing(_readonly(args.heldout_database)) as excluded:
        excluded.row_factory = sqlite3.Row
        events = (dict(row) for row in excluded.execute("SELECT " + ",".join(EVENT_FIELDS) +
                    " FROM events_raw ORDER BY source_file,source_row_number"))
        _write_csv(args.heldout_id_output, EVENT_FIELDS, events)
    mapping_fields = ("key_id", "query_type", "start_date", "end_date_exclusive", "k") + EVENT_FIELDS
    mapping = [{**{name: key[name] for name in mapping_fields if name in key}, **event}
               for key in keys for event in key["heldout_events"]]
    _write_csv(args.mapping_output, mapping_fields, mapping)
    selection = {"seed": args.seed, "window_days": args.window_days, "k": 20,
                 "max_end_date_exclusive": args.max_end_date_exclusive,
                 "truth_source": str(args.source_database.resolve()), "selected_key_count": len(keys),
                 "q1_count": args.q1_count, "q2_count": args.q2_count,
                 "unique_brands": len({key["brand"] for key in keys}),
                 "unique_start_dates": len({key["start_date"] for key in keys}),
                 "rule": "Known-brand nonempty full30day T0 candidates; sorted then Seed shuffle; prioritize new brands/start dates; require heldout purchase and changed canonical Q1/Q2 response; compare Raw/Preagg for both truths.",
                 "keys": keys}
    _write_json(args.selection_output, selection)
    _write_json(args.summary_output, {**snapshot, "gate_4_passed": True, "selected_key_count": len(keys),
                 "q1_count": args.q1_count, "q2_count": args.q2_count, "mapping_rows": len(mapping),
                 "heldout_id_rows": snapshot["heldout_purchase_count"],
                 "selection_output": str(args.selection_output.resolve()), "mapping_output": str(args.mapping_output.resolve())})
    print(json.dumps({"gate_4_passed": True, "heldout_purchase_count": snapshot["heldout_purchase_count"],
                      "heldout_fraction_actual": snapshot["heldout_fraction_actual"], "keys": len(keys),
                      "q1": args.q1_count, "q2": args.q2_count, "mapping_rows": len(mapping)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
