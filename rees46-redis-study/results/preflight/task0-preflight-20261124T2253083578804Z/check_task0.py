"""Read-only Task 0 checks; write evidence only to this new run directory."""
import csv
import hashlib
import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import re
import subprocess
import sys

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
RUN_ID = OUT.name
SOURCE = ["results/benchmark_summary.csv", "results/benchmark_raw.csv", "configs/query_workload.csv"]


def fingerprint(name):
    path = ROOT / name
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"sha256": digest,
            "size_bytes": path.stat().st_size, "mtime_ns": path.stat().st_mtime_ns}


def run(command, log_name):
    completed = subprocess.run(command, cwd=ROOT, env={**os.environ, "PYTHONIOENCODING": "utf-8"}, capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
    output = completed.stdout + completed.stderr
    (OUT / log_name).write_text(output, encoding="utf-8")
    return {"command": subprocess.list2cmdline(command), "exit_code": completed.returncode,
            "log": log_name, "output": output}


def rows(name):
    with (ROOT / name).open(newline="", encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def main():
    for name in ("python.log", "redis.log", "tests.log", "task0_report.json", "task0_report.md"):
        if (OUT / name).exists():
            raise FileExistsError(f"Refusing to overwrite evidence: {OUT / name}; use a fresh run directory")
    before = {name: fingerprint(name) for name in SOURCE}
    python = run(["python", "--version"], "python.log")
    redis = run(["docker", "exec", "redis-nosql-course", "redis-cli", "ping"], "redis.log")
    tests = run(["python", "-m", "unittest", "discover", "-s", "tests", "-v"], "tests.log")
    summary, raw, workload = [rows(name) for name in SOURCE]
    phases = dict(Counter(row["phase"] for row in raw))
    errors = sum(int(row["errors"]) for row in summary)
    mismatches = sum(int(row["response_mismatches"]) for row in summary)
    raw_errors = sum(bool(row["error_type"] or row["error_message"]) for row in raw)
    raw_mismatches = sum(row["response_matches_raw"].lower() != "true" for row in raw)
    unique_keys = len({(row["brand"], row["start_date"], row["end_date_exclusive"], row["k"]) for row in workload})
    unique_key_ids = len({row["query_key_id"] for row in workload})
    conflicts = {name: (ROOT / name).exists() for name in [
        "results/c3b/formal", "data/refresh_M_T0.db", "data/refresh_M_heldout.db",
        "results/freshness_results.csv"]}
    after = {name: fingerprint(name) for name in SOURCE}
    match = re.search(r"Ran (\d+) tests?", tests["output"])
    skipped = re.search(r"skipped=(\d+)", tests["output"])
    checks = {
        "python": python["exit_code"] == 0 and "3.14.3" in python["output"],
        "redis_pong": redis["exit_code"] == 0 and redis["output"].strip() == "PONG",
        "existing_tests": tests["exit_code"] == 0 and bool(match) and
                          bool(re.search(r"^OK(?:\s|$)", tests["output"], re.MULTILINE)),
        "summary_rows_54": len(summary) == 54,
        "raw_rows_55080": len(raw) == 55080,
        "timed_54000_warmup_1080": phases == {"timed": 54000, "warmup": 1080},
        "errors_zero": errors == 0 and raw_errors == 0,
        "response_mismatches_zero": mismatches == 0 and raw_mismatches == 0,
        "workload_1000_keys_30": len(workload) == 1000 and unique_keys == 30 and unique_key_ids == 30,
        "new_targets_absent": not any(conflicts.values()),
        "c3_evidence_unchanged": before == after,
    }
    report = {
        "run_id": RUN_ID, "task": 0, "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "user_date": "2026-11-24", "user_timezone": "America/New_York", "working_directory": str(ROOT),
        "checks": checks, "gate_0_passed": all(checks.values()),
        "stop_triggered": not all(checks.values()),
        "stop_reasons": [name for name, passed in checks.items() if not passed],
        "counts": {"summary_rows": len(summary), "raw_rows": len(raw), "phases": phases,
                   "summary_errors": errors, "summary_response_mismatches": mismatches,
                   "raw_errors": raw_errors, "raw_response_mismatches": raw_mismatches,
                   "workload_rows": len(workload), "unique_keys": unique_keys, "unique_key_ids": unique_key_ids,
                   "tests_run": int(match[1]) if match else None,
                   "tests_skipped": int(skipped[1]) if skipped else 0,
                   "tests_errors": int(re.search(r"errors=(\d+)", tests["output"])[1]) if re.search(r"errors=(\d+)", tests["output"]) else 0,
                   "tests_failures": int(re.search(r"failures=(\d+)", tests["output"])[1]) if re.search(r"failures=(\d+)", tests["output"]) else 0},
        "target_conflicts": conflicts, "evidence_before": before, "evidence_after": after,
        "commands": {"python": python, "redis": redis,
                     "tests": {key: value for key, value in tests.items() if key != "output"}},
        "scope": "Task 0 only. Docker Desktop and the existing redis-nosql-course container were started as explicitly requested. Existing tests may create and clean their own controlled Redis keys and temporary fixture databases. No project database, dataset or original C3 evidence was modified; Task 1 was not executed.",
        "rulings": ["The plan's fixed directory, no-Git constraint and Task 0-only request take precedence over skill worktree/commit and whole-plan execution defaults. Evidence is retained in an independent Run ID directory.",
                    "User explicitly requested starting Docker and connecting Redis. Start Docker Desktop and the existing container, then rerun all Task 0 checks under a fresh Run ID; retain the prior failed run."],
    }
    (OUT / "task0_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# Task 0 前置核查记录", "", f"Run ID：`{RUN_ID}`", "",
             "日期：2026-11-24（America/New_York）", "",
             f"Gate 0：{'通过' if report['gate_0_passed'] else '未通过'}；Stop：{'已触发' if report['stop_triggered'] else '未触发'}。", "",
             "## 检查结果", "", "| 检查 | 结果 |", "|---|---|"]
    lines += [f"| {name} | {'PASS' if passed else 'FAIL'} |" for name, passed in checks.items()]
    lines += ["", "## 实际计数", "", "```json", json.dumps(report["counts"], ensure_ascii=False, indent=2), "```", "",
              "## 实际命令", "", "```powershell", f"Set-Location '{ROOT}'", "python --version",
              "docker exec redis-nosql-course redis-cli ping", "python -m unittest discover -s tests -v",
              f"python '{Path(__file__).resolve()}'", "```", "",
              "## Redis 检查输出", "", "```text", redis["output"].strip(), "```", "",
              "## 文件和范围", "", "本目录新增 check_task0.py、python.log、redis.log、tests.log、task0_report.json 和 task0_report.md。",
              "原 C3 三个证据文件的 SHA-256、大小与修改时间前后相同，详见 JSON。未修改项目代码、项目数据库或原始 CSV；现有测试使用自身临时 Fixture 与受控 Redis Key。", "",
              "## 执行裁定", "", "仅执行用户指定的 Task 0，使用计划规定的固定目录；不创建 Git 工作树或提交，不进入 Task 1。",
              "按用户明确要求启动 Docker Desktop 与现有 redis-nosql-course 容器后，以新 Run ID 重跑核查，保留前次失败证据。", "",
              "## 下一任务依赖", "", "Task 1 的 Gate 0 前置依赖已满足。" if report["gate_0_passed"] else "Gate 0 尚未通过，不开始 Task 1。"]
    (OUT / "task0_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in ["run_id", "gate_0_passed", "stop_triggered", "stop_reasons", "counts", "checks"]}, ensure_ascii=False, indent=2))
    print("Evidence:", OUT)
    return 0 if report["gate_0_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
