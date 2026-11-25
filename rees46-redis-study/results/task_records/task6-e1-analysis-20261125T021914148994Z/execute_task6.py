"""Freeze all prior evidence and execute the exact E1 analysis command once."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from datetime import datetime, timezone

import matplotlib

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]


def fingerprint(path):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"sha256": digest, "size_bytes": path.stat().st_size, "mtime_ns": path.stat().st_mtime_ns}


def save(name, value):
    with (OUT / name).open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def preflight():
    for path in (ROOT / "results/analysis", ROOT / "figures", OUT / "preflight.json"):
        if path.exists():
            raise FileExistsError(path)
    before = json.loads((OUT / "before_manifest.json").read_text(encoding="utf-8"))
    protected = {key: value for key, value in before.items() if key != "requirements.txt"}
    for name, old in protected.items():
        assert fingerprint(ROOT / name) == old, name
    prior = json.loads((ROOT / "results/task_records/task5-d2-freshness-20261125T002054657865Z/task5_review.json").read_text(encoding="utf-8"))
    assert prior["gate_5_passed"]
    for name, old in prior["outputs"].items():
        assert protected[name] == old, f"D2 accepted artifact changed: {name}"
    old_requirements = (OUT / "requirements.before.txt").read_text(encoding="utf-8").splitlines()
    new_requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    assert new_requirements == old_requirements + [f"matplotlib=={matplotlib.__version__}"]
    tests = (OUT / "tests_full_final_green.log").read_text(encoding="utf-8-sig")
    match = re.search(r"Ran (\d+) tests", tests)
    assert match and re.search(r"^OK\s*$", tests, re.MULTILINE)
    code = {name: fingerprint(ROOT / name) for name in ("src/analyze_results.py", "tests/test_analyze_results.py", "requirements.txt")}
    import pandas as pd
    import numpy as np
    for path in (ROOT / "results/benchmark_summary.csv", ROOT / "results/c3b/formal/benchmark_summary.csv",
                 ROOT / "results/c4/window_7/benchmark_summary.csv", ROOT / "results/c4/window_90/benchmark_summary.csv"):
        frame = pd.read_csv(path)
        cache = frame[frame["query_path"] == "cache"]
        assert np.isfinite(cache[["hit_p95_ms", "miss_p95_ms"]].to_numpy()).all(), "Actual Cache component percentiles missing/nonfinite"
    analysis_dir, figure_dir = (ROOT / "results/analysis").resolve(), (ROOT / "figures").resolve()
    assert analysis_dir not in figure_dir.parents and figure_dir not in analysis_dir.parents
    save("preflight.json", {"passed": True, "record_run_id": OUT.name, "protected_inputs": protected,
                            "implementation": code, "tests_passed": int(match[1]), "matplotlib": matplotlib.__version__,
                            "Gate5_proven": True, "analysis_and_figure_targets_absent": True})
    print(f"E1 preflight passed: prior evidence unchanged; tests={match[1]}; Matplotlib={matplotlib.__version__}; fresh targets", flush=True)


def run():
    pre = json.loads((OUT / "preflight.json").read_text(encoding="utf-8"))
    assert pre["passed"]
    for path in (ROOT / "results/analysis", ROOT / "figures", OUT / "analysis.log"):
        if path.exists():
            raise FileExistsError(path)
    for name, old in {**pre["protected_inputs"], **pre["implementation"]}.items():
        assert fingerprint(ROOT / name) == old, name
    command = ["python", "src/analyze_results.py", "--c3-original", "results/benchmark_summary.csv",
        "--c3b", "results/c3b/formal/benchmark_summary.csv", "--c4-root", "results/c4",
        "--freshness", "results/freshness_results.csv", "--output-dir", "results/analysis", "--figure-dir", "figures"]
    started = datetime.now(timezone.utc).isoformat()
    with (OUT / "analysis.log").open("x", encoding="utf-8") as log:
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
        raise RuntimeError(f"E1 failed ({code}); preserve partial outputs and stop")
    print("E1 process complete; independent number/provenance and visual acceptance pending", flush=True)


if __name__ == "__main__":
    {"preflight": preflight, "run": run}[sys.argv[1]]()
