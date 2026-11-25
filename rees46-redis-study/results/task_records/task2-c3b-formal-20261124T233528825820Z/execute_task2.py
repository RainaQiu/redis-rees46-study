"""Task 2 preflight and exact formal command; preserve every output and log."""
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import date, timedelta, datetime, timezone

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
FORMAL = ROOT / "results/c3b/formal"
RUN_ID = "c3b-full-coverage-v1"
sys.path.insert(0, str(ROOT / "src"))
import cache_service


def fingerprint(path):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"sha256": digest, "size_bytes": path.stat().st_size, "mtime_ns": path.stat().st_mtime_ns}


def save_json(name, value):
    with (OUT / name).open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def preflight():
    if FORMAL.exists():
        raise FileExistsError(f"Formal target already exists: {FORMAL}")
    if (OUT / "preflight.json").exists() or (OUT / "tests.log").exists():
        raise FileExistsError("Preflight evidence already exists; use a fresh run directory")
    prior = json.loads((ROOT / "results/task_records/task1-c3b-setup-20261124T225624947783Z/after_manifest.json").read_text(encoding="utf-8"))
    inputs = {}
    names = ["results/benchmark_raw.csv", "results/benchmark_summary.csv", "configs/query_workload.csv",
             "configs/query_workload_c3b_full_coverage.csv", "results/c3b/validation/validation_key_selection_c3b.json",
             "src/benchmark.py", "src/validate.py", "configs/experiment.yaml",
             "tests/test_benchmark.py", "tests/test_validate.py"]
    original = json.loads((ROOT / "results/task_records/task1-c3b-setup-20261124T225624947783Z/before_manifest.json").read_text(encoding="utf-8"))
    for name in names:
        path = ROOT / name
        inputs[name] = fingerprint(path)
        if str(path) in prior:
            assert inputs[name]["sha256"] == prior[str(path)]["sha256"], f"Input changed since Task 1: {name}"
        if name in original and name.startswith(("results/benchmark", "configs/query_workload.csv")):
            assert inputs[name] == original[name], f"Original C3 evidence changed: {name}"
    with (ROOT / "configs/query_workload_c3b_full_coverage.csv").open(encoding="utf-8", newline="") as stream:
        workload = list(csv.DictReader(stream))
    assert len(workload) == 1000
    assert [int(row["request_id"]) for row in workload] == list(range(1, 1001))
    assert len({row["query_key_id"] for row in workload}) == 30
    assert all(date.fromisoformat(row["end_date_exclusive"]) - date.fromisoformat(row["start_date"])
               == timedelta(days=30) and row["end_date_exclusive"] <= "2020-03-01" and row["k"] == "20"
               and row["workload_seed"] == "46046" for row in workload)
    with cache_service.create_redis_client() as client:
        assert client.ping()
        assert not list(client.scan_iter(match=f"rees46:{RUN_ID}-*", count=1000)), "Run namespace already exists"
        redis_version = client.info("server")["redis_version"]
    command = ["python", "-m", "unittest", "discover", "-s", "tests", "-v"]
    tests = subprocess.run(command, cwd=ROOT, env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                           capture_output=True, text=True, encoding="utf-8")
    with (OUT / "tests.log").open("x", encoding="utf-8") as stream:
        stream.write(tests.stdout + tests.stderr)
    assert tests.returncode == 0, "Existing tests failed; see tests.log"
    print("Existing test suite passed", flush=True)
    databases = {}
    for scale in ("S", "M", "L"):
        path = ROOT / "data" / f"rees46_{scale}.db"
        before = fingerprint(path)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
            conn.execute("PRAGMA query_only=ON")
            integrity = [row[0] for row in conn.execute("PRAGMA integrity_check")]
            metadata = dict(conn.execute("SELECT key, value FROM build_metadata"))
            journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        assert integrity == ["ok"] and metadata.get("complete") == "true" and metadata.get("scale") == scale
        assert journal_mode.lower() == "wal"
        databases[scale] = {"path": str(path.relative_to(ROOT)), "fingerprint": before,
                            "integrity_check": integrity, "metadata": metadata, "journal_mode": journal_mode}
        print(f"{scale}: integrity_check=ok, complete=true, SHA-256 recorded", flush=True)
    disk = shutil.disk_usage(ROOT)
    assert disk.free >= 100 * 1024 * 1024, "Insufficient free space for new CSV evidence"
    result = {"task": 2, "record_run_id": OUT.name, "benchmark_run_id": RUN_ID,
              "checked_at_utc": datetime.now(timezone.utc).isoformat(), "passed": True,
              "inputs": inputs, "databases": databases, "redis_pong": True, "redis_version": redis_version,
              "run_namespace_preexisting_keys": 0, "new_formal_directory_absent": not FORMAL.exists(),
              "tests": {"command": subprocess.list2cmdline(command), "exit_code": tests.returncode, "log": "tests.log"},
              "disk_free_bytes": disk.free,
              "actual_workload_max_end_date_exclusive": max(row["end_date_exclusive"] for row in workload)}
    save_json("preflight.json", result)
    with (OUT / "progress.md").open("a", encoding="utf-8") as stream:
        stream.write("Preflight: tests passed, S/M/L integrity=ok and complete=true, original evidence and Task1 inputs unchanged, Redis PONG, run namespace empty, formal output absent.\n")
    print("Task 2 preflight PASSED", flush=True)


def benchmark():
    report = json.loads((OUT / "preflight.json").read_text(encoding="utf-8"))
    assert report["passed"]
    if FORMAL.exists() or (OUT / "benchmark.log").exists() or (OUT / "execution.json").exists():
        raise FileExistsError("Refusing existing formal evidence")
    for name, expected in report["inputs"].items():
        assert fingerprint(ROOT / name) == expected, f"Input changed after preflight: {name}"
    command = ["python", "src/benchmark.py", "--formal", "--workload", "configs/query_workload_c3b_full_coverage.csv",
               "--request-count", "1000", "--warmup-count", "20", "--repeats", "5", "--run-id", RUN_ID,
               "--max-end-date-exclusive", "2020-03-01", "--output-dir", "results/c3b/formal"]
    started = datetime.now(timezone.utc).isoformat()
    with (OUT / "benchmark.log").open("x", encoding="utf-8") as log:
        process = subprocess.Popen(command, cwd=ROOT, env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
        for line in process.stdout:
            log.write(line)
            log.flush()
            print(line, end="", flush=True)
        code = process.wait()
    save_json("execution.json", {"command": subprocess.list2cmdline(command), "argv": command,
              "started_at_utc": started, "finished_at_utc": datetime.now(timezone.utc).isoformat(),
              "exit_code": code, "benchmark_run_id": RUN_ID})
    if code:
        raise RuntimeError(f"Formal matrix failed ({code}); retain all output and stop")
    print("Formal benchmark process completed successfully; independent result acceptance pending", flush=True)


if __name__ == "__main__":
    {"preflight": preflight, "benchmark": benchmark}[sys.argv[1]]()
