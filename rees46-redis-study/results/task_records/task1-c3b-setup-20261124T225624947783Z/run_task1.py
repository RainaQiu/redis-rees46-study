"""Execute only the Task 1 real-data commands, with immutable evidence and gates."""
import csv
import hashlib
import json
import os
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
import subprocess
import sys

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
sys.path.insert(0, str(ROOT / "src"))
import cache_service

TARGET = ROOT / "results/c3b/validation"
SELECTION = TARGET / "validation_key_selection_c3b.json"
WORKLOAD = ROOT / "configs/query_workload_c3b_full_coverage.csv"
COMMANDS = []


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def execute(label, command):
    log = OUT / f"{label}.log"
    if log.exists():
        raise FileExistsError(log)
    result = subprocess.run(command, cwd=ROOT, env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                            capture_output=True, text=True, encoding="utf-8")
    with log.open("x", encoding="utf-8") as stream:
        stream.write(result.stdout + result.stderr)
    entry = {"label": label, "argv": command, "command": subprocess.list2cmdline(command),
             "exit_code": result.returncode, "log": str(log.relative_to(ROOT))}
    COMMANDS.append(entry)
    with (OUT / "commands.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(entry) + "\n")
    if result.returncode:
        raise RuntimeError(f"{label} failed; retained log: {log}")
    return result.stdout


def main():
    for path in (TARGET, WORKLOAD, OUT / "task1_review.json", OUT / "commands.jsonl"):
        if path.exists():
            raise FileExistsError(f"Refusing existing target: {path}")
    baseline = json.loads((OUT / "before_manifest.json").read_text(encoding="utf-8"))
    common = ["--seed", "46046", "--key-count", "30", "--window-days", "30",
              "--max-end-date-exclusive", "2020-03-01"]
    counts, leftovers = {}, {}
    with cache_service.create_redis_client() as client:
        assert client.ping()
        for scale in ("S", "M", "L"):
            output = TARGET / f"validation_results_c3b_{scale}.csv"
            selection_output = SELECTION if scale == "S" else TARGET / f"validation_key_selection_c3b_{scale}.json"
            command = ["python", "src/validate.py", "--database", f"data/rees46_{scale}.db",
                       "--scale", scale, *common, "--namespace", f"c3b-validation-{scale}",
                       "--output", str(output.relative_to(ROOT)),
                       "--selection-output", str(selection_output.relative_to(ROOT))]
            if scale != "S":
                command += ["--preferred-selection", str(SELECTION.relative_to(ROOT))]
            execute(f"validation_{scale}", command)
            selection = json.loads(selection_output.read_text(encoding="utf-8"))
            truth = json.loads(SELECTION.read_text(encoding="utf-8"))
            assert selection["keys"] == truth["keys"]
            assert selection["selected_key_count"] == 30
            assert selection["max_end_date_exclusive"] == "2020-03-01"
            assert scale == "S" or selection["preferred_keys_selected"] == 30
            assert all(date.fromisoformat(key["end_date"]) - date.fromisoformat(key["start_date"])
                       == timedelta(days=30) and key["end_date"] <= "2020-03-01" for key in selection["keys"])
            rows = read_csv(output)
            assert len(rows) == 60 and Counter(row["query_type"] for row in rows) == {"q1": 30, "q2": 30}
            assert all(row["passed"] == "True" and row["serialized_equal"] == "True"
                       and row["difference"] == "" and int(row["cache_hit_backend_queries"]) == 0 for row in rows)
            leftovers[scale] = len(list(client.scan_iter(match=f"rees46:c3b-validation-{scale}:*", count=1000)))
            assert leftovers[scale] == 0
            counts[scale] = {"keys": 30, "rows": len(rows), "passed": 60, "failed": 0,
                             "preferred_keys_reused": selection["preferred_keys_selected"]}
            print(f"{scale}: 60/60 passed; Redis leftovers=0", flush=True)

        execute("workload_smoke", ["python", "src/benchmark.py", "--selection", str(SELECTION.relative_to(ROOT)),
                "--workload", str(WORKLOAD.relative_to(ROOT)), "--seed", "46046",
                "--total-workload-requests", "1000", "--request-count", "100", "--warmup-count", "20",
                "--run-id", "c3b-workload-smoke", "--max-end-date-exclusive", "2020-03-01",
                "--raw-output", "results/c3b/validation/workload_smoke_raw.csv",
                "--summary-output", "results/c3b/validation/workload_smoke_summary.csv"])
        workload = read_csv(WORKLOAD)
        assert [int(row["request_id"]) for row in workload] == list(range(1, 1001))
        assert len({row["query_key_id"] for row in workload}) == 30
        hot_keys = {row["query_key_id"] for row in workload if row["traffic_class"] == "hot"}
        assert len(hot_keys) == 6
        blocks = [dict(Counter(row["traffic_class"] for row in workload[i:i+100])) for i in range(0, 1000, 100)]
        assert all(block == {"hot": 70, "tail": 30} for block in blocks)
        assert all(date.fromisoformat(row["end_date_exclusive"]) - date.fromisoformat(row["start_date"])
                   == timedelta(days=30) and row["end_date_exclusive"] <= "2020-03-01" and row["k"] == "20"
                   and row["workload_seed"] == "46046" for row in workload)
        summary = read_csv(TARGET / "workload_smoke_summary.csv")
        raw = read_csv(TARGET / "workload_smoke_raw.csv")
        assert len(summary) == 6 and len(raw) == 720
        assert Counter(row["phase"] for row in raw) == {"timed": 600, "warmup": 120}
        assert all(row["errors"] == "0" and row["response_mismatches"] == "0"
                   and row["timed_requests"] == "100" and row["warmup_requests"] == "20" for row in summary)
        assert len({row["workload_sequence_sha256"] for row in summary}) == 1
        assert all(not row["error_type"] and row["response_matches_raw"] == "True" for row in raw)
        digests, sequences = defaultdict(set), defaultdict(list)
        for row in raw:
            digests[(row["query_type"], row["phase"], row["sequence_position"])].add(row["response_sha256"])
            if row["phase"] == "timed":
                sequences[row["group_id"]].append(tuple(row[name] for name in
                    ("request_id", "brand", "start_date", "end_date_exclusive", "k")))
            if row["query_path"] == "cache" and row["cache_hit"] == "True":
                assert row["backend_queries"] == "0"
        assert all(len(values) == 1 for values in digests.values())
        assert len({tuple(values) for values in sequences.values()}) == 1
        leftovers["smoke"] = len(list(client.scan_iter(match="rees46:c3b-workload-smoke-*", count=1000)))
        assert leftovers["smoke"] == 0

    original_evidence = {}
    for name in ("results/benchmark_raw.csv", "results/benchmark_summary.csv", "configs/query_workload.csv"):
        path = ROOT / name
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        assert digest == baseline[name]["sha256"] and path.stat().st_mtime_ns == baseline[name]["mtime_ns"]
        original_evidence[name] = digest
    assert not (ROOT / "results/c3b/formal").exists()
    report = {"task": 1, "run_id": OUT.name, "smoke_run_id": "c3b-workload-smoke", "gate_1_passed": True,
              "stop_triggered": False, "validation": counts, "redis_leftovers": leftovers,
              "workload": {"rows": len(workload), "unique_keys": 30, "hot_keys": 6,
                           "blocks": blocks, "window_days": 30, "max_end_date_exclusive_constraint": "2020-03-01",
                           "actual_max_end_date_exclusive": max(row["end_date_exclusive"] for row in workload)},
              "smoke": {"summary_rows": len(summary), "raw_rows": len(raw), "timed_rows": 600, "warmup_rows": 120,
                        "errors": 0, "response_mismatches": 0,
                        "workload_sequence_sha256": summary[0]["workload_sequence_sha256"],
                        "cache_groups": [{name: row[name] for name in ("query_type", "cache_hits", "cache_misses", "backend_queries")}
                                         for row in summary if row["query_path"] == "cache"]},
              "original_c3_sha256_unchanged": original_evidence, "commands": COMMANDS,
              "rulings": ["Filter before the existing seeded shuffle as specified. The actual selected maximum is 2020-02-27, within the <=2020-03-01 constraint; do not force inclusion of a boundary key or change the selection rule to match the plan's anticipated maximum.",
                          "No-bound valid-input selection/workload semantics are retained. Outputs now refuse overwriting as required by global constraints; repeatability tests use distinct destinations.",
                          "Task 1 only; no full formal matrix or Task 2 outputs. Formal CLI unit test uses tiny temporary fixture databases."],
              "next_task_dependencies": "Gate 1 satisfied; Task 2 must perform its own integrity/build metadata/Redis/output preflight."}
    with (OUT / "task1_review.json").open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps({key: report[key] for key in ("gate_1_passed", "validation", "workload", "smoke", "redis_leftovers")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
