"""Freeze D1 and prior evidence, then execute exactly the authorized D2 command."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
sys.path.insert(0, str(ROOT / "src"))
import cache_service


def fingerprint(path):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"sha256": digest, "size_bytes": path.stat().st_size, "mtime_ns": path.stat().st_mtime_ns}


def save(name, value):
    with (OUT / name).open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def preflight():
    if (OUT / "preflight.json").exists():
        raise FileExistsError("Preflight evidence already exists")
    for name in ("data/refresh_M.db", "results/freshness_results.csv", "results/freshness_summary.json"):
        if (ROOT / name).exists():
            raise FileExistsError(f"D2 target exists: {name}")
    for suffix in ("-wal", "-shm", "-journal"):
        if (ROOT / ("data/refresh_M.db" + suffix)).exists():
            raise FileExistsError("Unknown working DB sidecar")
    before = json.loads((OUT / "before_manifest.json").read_text(encoding="utf-8"))
    for name, old in before.items():
        assert fingerprint(ROOT / name) == old, name
    d1 = json.loads((ROOT / "results/task_records/task4-d1-prepare-20261125T000714326985Z/task4_review.json").read_text(encoding="utf-8"))
    assert d1["gate_4_passed"] and d1["all20_truths_and_maps_recomputed"]
    for name, old in d1["outputs"].items():
        assert before[name] == old, f"D1 accepted artifact changed: {name}"
    with cache_service.create_redis_client() as client:
        assert client.ping()
        assert not list(client.scan_iter(match="rees46:d2-freshness-v1:*", count=1000))
        assert client.get("rees46:d2-sentinel:d2-freshness-v1") is None
    tests = (OUT / "tests_full_green.log").read_text(encoding="utf-8-sig")
    match = re.search(r"Ran (\d+) tests", tests)
    assert match and re.search(r"^OK\s*$", tests, re.MULTILINE)
    disk = shutil.disk_usage(ROOT).free
    assert disk >= 4 * 1024 ** 3
    code = {name: fingerprint(ROOT / name) for name in ("src/freshness.py", "tests/test_freshness.py")}
    save("preflight.json", {"passed": True, "run_id": "d2-freshness-v1", "record_run_id": OUT.name,
             "protected_inputs": before, "implementation": code, "D1_gate_4_proven": True,
             "tests_passed": int(match[1]), "redis_pong": True, "namespace_preexisting_keys": 0,
             "sentinel_name_unoccupied": True, "disk_free_bytes": disk})
    print(f"D2 preflight passed: D1 hashes unchanged, tests={match[1]}, Redis PONG, targets/namespace/sentinel unoccupied, disk_free={disk}", flush=True)


def run():
    pre = json.loads((OUT / "preflight.json").read_text(encoding="utf-8"))
    assert pre["passed"]
    if (OUT / "protocol.log").exists():
        raise FileExistsError("Protocol log already exists")
    for name in ("data/refresh_M.db", "results/freshness_results.csv", "results/freshness_summary.json"):
        if (ROOT / name).exists():
            raise FileExistsError(name)
    for name, expected in {**pre["protected_inputs"], **pre["implementation"]}.items():
        assert fingerprint(ROOT / name) == expected, name
    command = ["python", "src/freshness.py", "--t0-database", "data/refresh_M_T0.db",
               "--working-database", "data/refresh_M.db", "--heldout-database", "data/refresh_M_heldout.db",
               "--selection", "results/freshness_key_selection.json", "--config", "configs/experiment.yaml",
               "--namespace", "d2-freshness-v1", "--run-id", "d2-freshness-v1",
               "--output", "results/freshness_results.csv", "--summary-output", "results/freshness_summary.json"]
    started = datetime.now(timezone.utc).isoformat()
    with (OUT / "protocol.log").open("x", encoding="utf-8") as log:
        process = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        for line in process.stdout:
            log.write(line)
            log.flush()
            print(line, end="", flush=True)
        code = process.wait()
    save("execution.json", {"command": subprocess.list2cmdline(command), "argv": command, "exit_code": code,
                            "started_at_utc": started, "finished_at_utc": datetime.now(timezone.utc).isoformat()})
    if code:
        raise RuntimeError(f"D2 failed ({code}); retain all evidence and stop")
    print("D2 process complete; independent acceptance and owned-sentinel verification pending", flush=True)


if __name__ == "__main__":
    {"preflight": preflight, "run": run}[sys.argv[1]]()
