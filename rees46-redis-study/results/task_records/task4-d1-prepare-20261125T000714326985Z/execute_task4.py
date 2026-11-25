"""Freeze protected inputs and execute only the prescribed D1 preparation command."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime, timezone

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
TARGETS = ["data/refresh_M_T0.db", "data/refresh_M_heldout.db", "results/freshness_prepare_summary.json",
           "results/freshness_key_selection.json", "results/freshness_heldout_event_ids.csv", "results/freshness_key_event_mapping.csv"]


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
        raise FileExistsError("Preflight evidence exists")
    for name in TARGETS + ["data/refresh_M.db", "results/freshness_results.csv"]:
        if (ROOT / name).exists():
            raise FileExistsError(f"Unexpected experiment target exists: {name}")
    for name in TARGETS[:2]:
        for suffix in ("-wal", "-shm", "-journal"):
            if (ROOT / (name + suffix)).exists():
                raise FileExistsError(name + suffix)
    before = json.loads((OUT / "before_manifest.json").read_text(encoding="utf-8"))
    for name, old in before.items():
        assert fingerprint(ROOT / name) == old, f"Protected input changed: {name}"
    prior = json.loads((ROOT / "results/c3b/formal/c3b_review.json").read_text(encoding="utf-8"))
    assert before["data/rees46_M.db"] == prior["databases_after"]["M"]
    database = ROOT / "data/rees46_M.db"
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as conn:
        metadata = dict(conn.execute("SELECT key,value FROM build_metadata"))
        assert metadata["complete"] == "true" and metadata["scale"] == "M"
        count, value = conn.execute("SELECT COUNT(*),SUM(price_cents) FROM events_raw WHERE event_type='purchase'").fetchone()
    assert count == 310975 and value == 153920206
    disk_free = shutil.disk_usage(ROOT).free
    assert disk_free >= 4 * 1024 ** 3
    tests = (OUT / "tests_full_green.log").read_text(encoding="utf-8-sig")
    assert "Ran 39 tests" in tests and "\nOK" in tests
    code = {name: fingerprint(ROOT / name) for name in ["src/prepare_freshness.py", "tests/test_prepare_freshness.py"]}
    save("preflight.json", {"passed": True, "record_run_id": OUT.name, "protected_inputs": before,
                           "implementation": code, "tests_passed": 39, "disk_free_bytes": disk_free,
                           "source_purchase_count": count, "source_purchase_value_cents": value,
                           "source_build_metadata": metadata, "targets_absent": TARGETS,
                           "M_integrity_provenance": "Identical SHA-256/size/mtime to M checked integrity=ok in Task2"})
    print(f"D1 preflight passed: M purchases={count}, value_cents={value}, disk_free_bytes={disk_free}; targets absent", flush=True)


def run():
    pre = json.loads((OUT / "preflight.json").read_text(encoding="utf-8"))
    assert pre["passed"]
    for name in TARGETS:
        if (ROOT / name).exists():
            raise FileExistsError(name)
    if (OUT / "prepare.log").exists():
        raise FileExistsError("Preparation log exists")
    for name, expected in {**pre["protected_inputs"], **pre["implementation"]}.items():
        assert fingerprint(ROOT / name) == expected, name
    command = ["python", "src/prepare_freshness.py", "--source-database", "data/rees46_M.db",
               "--t0-database", "data/refresh_M_T0.db", "--heldout-database", "data/refresh_M_heldout.db",
               "--config", "configs/experiment.yaml", "--seed", "46046", "--heldout-fraction", "0.10",
               "--q1-count", "10", "--q2-count", "10", "--window-days", "30",
               "--max-end-date-exclusive", "2020-03-01", "--summary-output", "results/freshness_prepare_summary.json",
               "--selection-output", "results/freshness_key_selection.json",
               "--heldout-id-output", "results/freshness_heldout_event_ids.csv",
               "--mapping-output", "results/freshness_key_event_mapping.csv"]
    started = datetime.now(timezone.utc).isoformat()
    with (OUT / "prepare.log").open("x", encoding="utf-8") as log:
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
        raise RuntimeError(f"D1 failed ({code}); preserve artifacts and stop")
    print("D1 process complete; independent acceptance pending", flush=True)


if __name__ == "__main__":
    {"preflight": preflight, "run": run}[sys.argv[1]]()
