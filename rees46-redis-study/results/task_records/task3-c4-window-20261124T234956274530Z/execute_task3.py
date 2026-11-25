"""Freeze C4 inputs and run only the exact Task 3 CLI command."""
import hashlib
import json
import os
import random
from pathlib import Path
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime, timezone

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
TARGET = ROOT / "results/c4"
sys.path.insert(0, str(ROOT / "src"))
import cache_service
import window_benchmark


def fingerprint(path):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"sha256": digest, "size_bytes": path.stat().st_size, "mtime_ns": path.stat().st_mtime_ns}


def save(name, value):
    with (OUT / name).open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def preflight():
    if TARGET.exists() or (OUT / "preflight.json").exists():
        raise FileExistsError("Refusing existing C4/preflight evidence")
    before = json.loads((OUT / "before_manifest.json").read_text(encoding="utf-8"))
    protected = {}
    for name, old in before.items():
        if name != "src/benchmark.py":
            protected[name] = fingerprint(ROOT / name)
            assert protected[name] == old, f"Protected evidence changed: {name}"
    prior = json.loads((ROOT / "results/c3b/formal/c3b_review.json").read_text(encoding="utf-8"))
    assert prior["gate_2_passed"] and protected["data/rees46_L.db"] == prior["databases_after"]["L"]
    database = ROOT / "data/rees46_L.db"
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as conn:
        metadata = dict(conn.execute("SELECT key,value FROM build_metadata"))
        assert metadata["scale"] == "L" and metadata["complete"] == "true"
        brands = window_benchmark.select_common_brands(conn)
        eligible = [row[0] for row in conn.execute(
            "SELECT brand FROM (SELECT brand FROM daily_brand_metrics WHERE brand<>'__unknown__' "
            "AND purchase_event_count>0 AND event_date>='2020-02-23' AND event_date<'2020-03-01' "
            "INTERSECT SELECT brand FROM daily_brand_metrics WHERE brand<>'__unknown__' "
            "AND purchase_event_count>0 AND event_date>='2019-12-02' AND event_date<'2020-03-01') ORDER BY brand"
        )]
        candidates = len(eligible)
        random.Random(46046).shuffle(eligible)
        assert brands == eligible[:30], "Selected brand order does not match sorted + Seed46046 rule"
    assert len(brands) == 30
    with cache_service.create_redis_client() as client:
        assert client.ping()
    tests = (OUT / "tests_full_green.log").read_text(encoding="utf-8-sig")
    assert "Ran 32 tests" in tests and "\nOK" in tests
    code = {name: fingerprint(ROOT / name) for name in ["src/benchmark.py", "src/window_benchmark.py", "tests/test_window_benchmark.py"]}
    save("preflight.json", {"passed": True, "protected_inputs": protected, "implementation": code,
             "candidate_common_brands": candidates, "selected_brands": brands, "seed": 46046,
             "L_integrity_provenance": "Same SHA-256/size/mtime as Task2 integrity_check=ok database",
             "build_metadata": metadata, "tests_passed": 32, "redis_pong": True})
    print(f"Preflight passed: {candidates} common brands; selected30; original/C3b evidence and L DB unchanged; Redis PONG", flush=True)


def run():
    pre = json.loads((OUT / "preflight.json").read_text(encoding="utf-8"))
    assert pre["passed"]
    if TARGET.exists() or (OUT / "benchmark.log").exists():
        raise FileExistsError("Refusing existing C4 outputs")
    for name, expected in {**pre["protected_inputs"], **pre["implementation"]}.items():
        assert fingerprint(ROOT / name) == expected, name
    command = ["python", "src/window_benchmark.py", "--database", "data/rees46_L.db",
               "--end-date-exclusive", "2020-03-01", "--windows", "7", "90", "--brand-count", "30",
               "--seed", "46046", "--requests", "1000", "--warmup-count", "20", "--repeats", "3",
               "--output-root", "results/c4"]
    started = datetime.now(timezone.utc).isoformat()
    with (OUT / "benchmark.log").open("x", encoding="utf-8") as log:
        child = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        for line in child.stdout:
            log.write(line)
            log.flush()
            print(line, end="", flush=True)
        code = child.wait()
    save("execution.json", {"argv": command, "command": subprocess.list2cmdline(command), "exit_code": code,
                            "started_at_utc": started, "finished_at_utc": datetime.now(timezone.utc).isoformat()})
    if code:
        raise RuntimeError(f"C4 exited {code}; preserve all evidence and stop")
    print("C4 process completed; independent acceptance pending", flush=True)


if __name__ == "__main__":
    {"preflight": preflight, "run": run}[sys.argv[1]]()
