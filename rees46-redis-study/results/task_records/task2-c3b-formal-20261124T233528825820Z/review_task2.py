"""Independently accept Task 2 CSVs and preserve all five-round timing results."""
import csv
import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import date, timedelta, datetime, timezone
from pathlib import Path
from statistics import median, quantiles
import sys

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


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def group_stats(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[(row["scale"], row["query_type"], row["query_path"])].append(row)
    table = []
    for (scale, query, path), values in sorted(groups.items()):
        p95 = [float(row["p95_ms"]) for row in sorted(values, key=lambda row: int(row["repeat"]))]
        ratio = max(p95) / min(p95) if min(p95) > 0 else None
        table.append({"scale": scale, "query_type": query, "query_path": path, "rounds": len(values),
                      "round_p95_ms": p95, "p95_median_ms": median(p95), "p95_min_ms": min(p95),
                      "p95_max_ms": max(p95), "max_min_ratio": ratio,
                      "unstable_local_timing": ratio is None or ratio > 3})
    return table


def paired_changes(rows):
    lookup = {(row["scale"], row["query_type"], int(row["repeat"]), row["query_path"]): float(row["p95_ms"]) for row in rows}
    table = []
    for scale in ("S", "M", "L"):
        for query in ("q1", "q2"):
            repeats = sorted({key[2] for key in lookup if key[:2] == (scale, query)})
            pairs = [{"repeat": repeat, "preagg_p95_ms": lookup[(scale, query, repeat, "preagg")],
                      "cache_p95_ms": lookup[(scale, query, repeat, "cache")],
                      "cache_vs_preagg_change_pct": 100 * (lookup[(scale, query, repeat, "cache")] /
                                                               lookup[(scale, query, repeat, "preagg")] - 1)} for repeat in repeats]
            changes = [pair["cache_vs_preagg_change_pct"] for pair in pairs]
            middle = median(changes)
            table.append({"scale": scale, "query_type": query, "pairs": pairs,
                          "paired_change_median_pct": middle, "paired_change_min_pct": min(changes),
                          "paired_change_max_pct": max(changes),
                          "median_direction": "cache_slower" if middle > 0 else "cache_faster" if middle < 0 else "equal",
                          "round_directions_mixed": min(changes) < 0 < max(changes)})
    return table


def main():
    target = FORMAL / "c3b_review.json"
    if target.exists() or (OUT / "task2_completion.md").exists():
        raise FileExistsError("Review output already exists; do not overwrite evidence")
    pre = json.loads((OUT / "preflight.json").read_text(encoding="utf-8"))
    execution = json.loads((OUT / "execution.json").read_text(encoding="utf-8"))
    assert pre["passed"] and execution["exit_code"] == 0
    summary = read_csv(FORMAL / "benchmark_summary.csv")
    raw = read_csv(FORMAL / "benchmark_raw.csv")
    workload = read_csv(ROOT / "configs/query_workload_c3b_full_coverage.csv")
    assert len(summary) == 90 and len(raw) == 91800
    phases = dict(Counter(row["phase"] for row in raw))
    assert phases == {"warmup": 1800, "timed": 90000}
    expected_groups = {(scale, query, path, repeat) for scale in ("S", "M", "L")
                       for query in ("q1", "q2") for path in ("raw", "preagg", "cache") for repeat in range(1, 6)}
    def identity(row):
        return row["scale"], row["query_type"], row["query_path"], int(row["repeat"])
    assert Counter(identity(row) for row in summary) == Counter({key: 1 for key in expected_groups})
    assert all(row["run_id"] == RUN_ID for row in summary + raw)
    assert all(row["run_type"] == "formal_matrix" and row["ttl_seconds"] == "300" for row in summary)
    assert len({row["namespace"] for row in summary}) == 90
    assert all(row["errors"] == row["response_mismatches"] == row["warmup_errors"] == "0" for row in summary)
    assert all(not row["error_type"] and not row["error_message"] and row["response_matches_raw"] == "True" for row in raw)
    assert all(date.fromisoformat(row["end_date_exclusive"]) - date.fromisoformat(row["start_date"])
               == timedelta(days=30) and row["end_date_exclusive"] <= "2020-03-01" and row["k"] == "20" for row in raw)
    by_group, response_digests = defaultdict(list), defaultdict(set)
    fields = ("request_id", "query_key_id", "traffic_class", "brand", "start_date", "end_date_exclusive", "k")
    for row in raw:
        by_group[identity(row)].append(row)
        response_digests[(row["scale"], row["query_type"], row["query_key_id"])].add(row["response_sha256"])
    assert set(by_group) == expected_groups
    assert all(len(values) == 1 and next(iter(values)) for values in response_digests.values())
    for report in summary:
        key = identity(report)
        rows = by_group[key]
        timed = [row for row in rows if row["phase"] == "timed"]
        warmup = [row for row in rows if row["phase"] == "warmup"]
        assert len(timed) == 1000 and len(warmup) == 20
        assert report["timed_requests"] == "1000" and report["warmup_requests"] == "20"
        for phase_rows, expected in ((timed, workload), (warmup, workload[:20])):
            assert [int(row["sequence_position"]) for row in phase_rows] == list(range(1, len(expected) + 1))
            assert [tuple(row[name] for name in fields) for row in phase_rows] == [tuple(row[name] for name in fields) for row in expected]
            assert all(row["namespace"] == report["namespace"] and row["execution_order"] == report["execution_order"] for row in phase_rows)
        assert all(row["timed"] == "True" for row in timed) and all(row["timed"] == "False" for row in warmup)
        latencies = [float(row["end_to_end_ms"]) for row in timed]
        hits = [float(row["end_to_end_ms"]) for row in timed if row["cache_hit"] == "True"]
        misses = [float(row["end_to_end_ms"]) for row in timed if row["cache_miss"] == "True"]
        for field, value in (("p50_ms", median(latencies)), ("p95_ms", quantiles(latencies, n=100, method="inclusive")[94])):
            assert math.isclose(float(report[field]), value, rel_tol=1e-10, abs_tol=1e-9), (key, field)
        assert int(report["backend_queries"]) == sum(int(row["backend_queries"]) for row in timed)
        if report["query_path"] == "cache":
            assert report["cache_hits"] == "970" and report["cache_misses"] == report["cold_misses"] == report["backend_queries"] == "30"
            assert len(hits) == 970 and len(misses) == 30
            assert Counter(row["cache_state"] for row in timed) == {"hit": 970, "cold_miss": 30}
            for row in timed:
                assert row["backend_queries"] == ("0" if row["cache_hit"] == "True" else "1")
            assert all(row["sql_execution_ms"] == "0.0" or float(row["sql_execution_ms"]) == 0 for row in timed if row["cache_hit"] == "True")
            for field, values in (("hit_p95_ms", hits), ("miss_p95_ms", misses)):
                assert math.isclose(float(report[field]), quantiles(values, n=100, method="inclusive")[94], rel_tol=1e-10, abs_tol=1e-9)
        else:
            assert report["backend_queries"] == "1000" and report["cache_hits"] == report["cache_misses"] == "0"
    def sequence_digest(rows):
        values = [{"request_id": int(row["request_id"]), "brand": row["brand"], "start_date": row["start_date"],
                   "end_date_exclusive": row["end_date_exclusive"], "k": int(row["k"])} for row in rows]
        return hashlib.sha256(json.dumps(values, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    assert {row["workload_sequence_sha256"] for row in summary} == {sequence_digest(workload)}
    assert {row["warmup_sequence_sha256"] for row in summary} == {sequence_digest(workload[:20])}
    assert len({row["sqlite_pragmas"] for row in summary}) == 1
    with cache_service.create_redis_client() as client:
        assert client.ping()
        leftovers = list(client.scan_iter(match=f"rees46:{RUN_ID}-*", count=1000))
        assert not leftovers
    preserved = {}
    for name, before in pre["inputs"].items():
        after = fingerprint(ROOT / name)
        assert after == before, f"Input changed during matrix: {name}"
        preserved[name] = after
    databases_after = {}
    for scale, info in pre["databases"].items():
        after = fingerprint(ROOT / info["path"])
        assert after == info["fingerprint"], f"Database changed: {scale}"
        databases_after[scale] = after
    old = read_csv(ROOT / "results/benchmark_summary.csv")
    p95, pairs = group_stats(summary), paired_changes(summary)
    old_p95, old_pairs = group_stats(old), paired_changes(old)
    sensitivity = []
    for new, original in zip(pairs, old_pairs):
        assert (new["scale"], new["query_type"]) == (original["scale"], original["query_type"])
        sensitivity.append({"scale": new["scale"], "query_type": new["query_type"],
                            "c3_original_paired_median_pct": original["paired_change_median_pct"],
                            "c3b_paired_median_pct": new["paired_change_median_pct"],
                            "c3_original_direction": original["median_direction"], "c3b_direction": new["median_direction"],
                            "direction_agrees": new["median_direction"] == original["median_direction"]})
    result = {"task": 2, "run_id": RUN_ID, "record_run_id": OUT.name,
              "reviewed_at_utc": datetime.now(timezone.utc).isoformat(), "gate_2_passed": True, "stop_triggered": False,
              "counts": {"summary_rows": 90, "raw_rows": 91800, "timed_rows": 90000, "warmup_rows": 1800,
                         "configurations": 18, "repeats": 5, "cache_groups": 30, "errors": 0, "response_mismatches": 0,
                         "requests_per_group": 1000, "cache_hits_per_group": 970, "cold_misses_per_group": 30,
                         "cache_backend_queries_per_group": 30},
              "checks": {"counts": True, "groups_complete_unique": True, "all_dates_covered": True,
                         "request_identity_order_equal": True, "response_digests_equal_across_paths_rounds": True,
                         "raw_derived_p50_p95_matches_summary": True, "cache_hit_miss_backend_states": True,
                         "redis_namespace_leftovers_zero": True, "inputs_and_databases_unchanged": True},
              "actual_max_end_date_exclusive": max(row["end_date_exclusive"] for row in raw),
              "workload_sequence_sha256": sequence_digest(workload), "namespace_leftovers": len(leftovers),
              "p95_round_statistics": p95, "cache_vs_preagg_paired_p95_changes": pairs,
              "unstable_local_timing": [row for row in p95 if row["unstable_local_timing"]],
              "original_c3_p95_round_statistics": old_p95,
              "original_c3_cache_vs_preagg_paired_changes": old_pairs,
              "c3_vs_c3b_direction_sensitivity": sensitivity,
              "change_formula": "100*(cache_p95_repeat/preagg_p95_same_repeat - 1); negative means Cache faster. Median/min/max are computed from paired repeat changes, not a ratio of medians.",
              "result_use_rules": {"main_performance_evidence": "C3b corrected full-coverage sensitivity, five rounds",
                  "original_c3": "Permanent original formal evidence; 5 of 30 keys exceeded the complete-data end boundary; do not overwrite or combine raw rows with C3b.",
                  "agreement_wording": "敏感性实验支持该方向，仅在对应组合方向一致时使用。",
                  "direction_change": "Report both result sets whenever direction differs; use C3b as main evidence; never select only the better result.",
                  "timing_policy": "Preserve every slow/unstable/negative round; max/min P95>3 flags unstable_local_timing and is not an acceptance failure.",
                  "statistical_significance": "Not claimed; descriptive single-machine serial timing only.",
                  "next_tasks": "Task 3–7 remain pending. No figures or First Draft changes in Task 2."},
              "inputs_after": preserved, "databases_after": databases_after,
              "outputs": {str(path.relative_to(ROOT)): fingerprint(path) for path in (FORMAL / "benchmark_raw.csv", FORMAL / "benchmark_summary.csv")},
              "execution": execution}
    with target.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    lines = ["# Task 2 C3b 五轮正式矩阵完成报告", "", "日期：2026-11-24（America/New_York）", "",
             f"Run ID：`{RUN_ID}`；记录目录：`{OUT.name}`。", "", "**Gate 2 通过；未触发 Stop；Task 3 未执行。**", "",
             "## 验收与文件", "", "全套现有测试 24/24 通过；S/M/L 预检 integrity_check=ok、complete=true。Redis PONG，开始前命名空间无遗留。",
             "Summary=90；Raw=91,800（Timed=90,000；Warmup=1,800）；18 个配置各 5 轮，每组 1,000 计时请求。",
             "30 个 Cache 组均为 970 Hits、30 Cold Misses、30 Backend Queries；所有 Hit 的 Backend Queries=0。请求身份/顺序/响应摘要一致，errors=0、mismatches=0。",
             "所有窗口 30 天，实际最大 end_date_exclusive=2020-02-27 <=2020-03-01。实验 Namespace 遗留=0。",
             "原 C3 三证据、修正 workload、项目代码/配置/测试及 S/M/L 主数据库 SHA-256、大小和修改时间均未改变。", "",
             "创建 `results/c3b/formal/benchmark_raw.csv`、`benchmark_summary.csv`、`c3b_review.json`；本记录目录保留预检、测试日志、实际命令和正式执行日志。仅附录 Task 2 状态会更新；不改项目实现或论文。", "",
             "## 实际命令", "", "```powershell", "python -m unittest discover -s tests -v", execution["command"], "```", "",
             "另以只读 SQLite 连接执行每个 DB 的 `PRAGMA integrity_check` 和 build_metadata 核查。运行包装与独立验收逻辑见 `execute_task2.py`、`review_task2.py`。", "",
             "## 五轮 P95（毫秒）", "", "| Scale | Query | Path | Median | Min | Max | Max/Min | 标记 |", "|---|---|---|---:|---:|---:|---:|---|"]
    for row in p95:
        lines.append(f"| {row['scale']} | {row['query_type']} | {row['query_path']} | {row['p95_median_ms']:.6f} | {row['p95_min_ms']:.6f} | {row['p95_max_ms']:.6f} | {row['max_min_ratio']:.3f} | {'unstable_local_timing' if row['unstable_local_timing'] else '—'} |")
    lines += ["", "## Cache vs Preagg 同轮配对变化", "", "公式为 `100 × (Cache P95 / 同轮 Preagg P95 − 1)`，负值表示 Cache 更快；对五个配对变化取 Median/Min/Max。", "", "| Scale | Query | Median % | Min % | Max % | 五轮方向混合 |", "|---|---|---:|---:|---:|---|"]
    for row in pairs:
        lines.append(f"| {row['scale']} | {row['query_type']} | {row['paired_change_median_pct']:.2f} | {row['paired_change_min_pct']:.2f} | {row['paired_change_max_pct']:.2f} | {row['round_directions_mixed']} |")
    lines += ["", "## 原 C3 与 C3b 方向敏感性", "", "两套数据分别计算，不合并原始请求。以下百分比同样为同轮配对变化的 Median。", "", "| Scale | Query | 原 C3 % | C3b % | 方向一致 |", "|---|---|---:|---:|---|"]
    for row in sensitivity:
        lines.append(f"| {row['scale']} | {row['query_type']} | {row['c3_original_paired_median_pct']:.2f} | {row['c3b_paired_median_pct']:.2f} | {row['direction_agrees']} |")
    lines += ["", "## 固定使用规则与下一依赖", "", "主性能表使用 C3b；永久保留原 C3 并说明原窗口边界问题。仅在方向一致的组合写“敏感性实验支持该方向”；方向变化时同时报告两套结果，以 C3b 为主。",
              "所有较慢、负面、抖动及异常轮次均保留；Max/Min>3 只作 unstable_local_timing 标记，不删除、不挑最快轮次。不声明统计显著性。",
              "本轮仅执行 Task 2。Gate 2 已满足；Task 3 尚需实现 C4 及对应测试。D1、D2、E1、E2 和最终论文交接仍未完成。"]
    with (OUT / "task2_completion.md").open("x", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n")
    with (OUT / "progress.md").open("a", encoding="utf-8") as stream:
        stream.write("Task 2: complete — tests24/24, integrity S/M/L ok, formal Summary90/Raw91800/Timed90000/Warmup1800; errors0/mismatches0; all Cache970hit30cold30backend; Gate2passed, Stopfalse.\n")
        stream.write(f"Timing review: {len(result['unstable_local_timing'])} unstable configuration(s); all retained. Paired changes and C3/C3b direction comparison stored in c3b_review.json.\n")
    print(json.dumps({"gate_2_passed": True, "counts": result["counts"], "unstable_configurations": len(result["unstable_local_timing"]),
                      "paired_changes": [{k: v for k, v in row.items() if k != "pairs"} for row in pairs],
                      "direction_sensitivity": sensitivity}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
