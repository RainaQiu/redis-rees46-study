"""Independently accept both C4 windows without rerunning or changing results."""
import csv
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median, quantiles
import sys

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
TARGET = ROOT / "results/c4"
sys.path.insert(0, str(ROOT / "src"))
import cache_service


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def fingerprint(path):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"sha256": digest, "size_bytes": path.stat().st_size, "mtime_ns": path.stat().st_mtime_ns}


def main():
    if (TARGET / "c4_review.json").exists() or (OUT / "task3_completion.md").exists():
        raise FileExistsError("Acceptance evidence exists; do not overwrite")
    pre = json.loads((OUT / "preflight.json").read_text(encoding="utf-8"))
    execution = json.loads((OUT / "execution.json").read_text(encoding="utf-8"))
    study = json.loads((TARGET / "study_summary.json").read_text(encoding="utf-8"))
    common = json.loads((TARGET / "common_brands.json").read_text(encoding="utf-8"))
    assert pre["passed"] and execution["exit_code"] == 0 and study["passed"]
    assert study["brands"] == common["brands"] == pre["selected_brands"] and len(common["brands"]) == 30
    assert common["seed"] == study["seed"] == 46046 and study["ttl_seconds"] == 300
    assert study["repeats"] == 3 and study["warmup_count"] == 20
    projection, reports, statistics = None, {}, []
    for days, start in ((7, "2020-02-23"), (90, "2019-12-02")):
        folder = TARGET / f"window_{days}"
        workload = read_csv(folder / "query_workload.csv")
        raw = read_csv(folder / "benchmark_raw.csv")
        summary = read_csv(folder / "benchmark_summary.csv")
        validation = read_csv(folder / "validation_results.csv")
        assert len(workload) == 1000 and len(raw) == 9180 and len(summary) == 9 and len(validation) == 30
        assert [int(row["request_id"]) for row in workload] == list(range(1, 1001))
        identity_fields = ("request_id", "query_key_id", "traffic_class", "brand", "k", "workload_seed", "traffic_design")
        raw_identity_fields = identity_fields[:5]
        identity = [tuple(row[field] for field in identity_fields) for row in workload]
        assert projection is None or projection == identity
        projection = identity
        assert {int(row["query_key_id"]): row["brand"] for row in workload} == dict(enumerate(common["brands"], 1))
        assert len({row["query_key_id"] for row in workload if row["traffic_class"] == "hot"}) == 6
        for block in range(0, 1000, 100):
            assert Counter(row["traffic_class"] for row in workload[block:block+100]) == {"hot": 70, "tail": 30}
        assert Counter(row["phase"] for row in raw) == {"timed": 9000, "warmup": 180}
        assert all(row["start_date"] == start and row["end_date_exclusive"] == "2020-03-01" and row["k"] == "20" for row in workload + raw + validation)
        assert all(row["scale"] == "L" and row["query_type"] == "q2" for row in raw + summary + validation)
        truth = {}
        for row in validation:
            assert row["passed"] == row["cache_first_miss"] == row["cache_second_hit"] == "True"
            assert row["difference"] == "" and row["cache_hit_backend_queries"] == "0"
            assert row["raw_response_json"] == row["preagg_response_json"] == row["cache_response_json"]
            decoded = json.loads(row["raw_response_json"])
            assert decoded and len(decoded) <= 20
            assert decoded == sorted(decoded, key=lambda item: (-item["purchase_value_cents"], item["product_id"]))
            digest = hashlib.sha256(row["raw_response_json"].encode()).hexdigest()
            assert digest == row["raw_response_sha256"] == row["preagg_response_sha256"] == row["cache_response_sha256"]
            truth[row["key_id"]] = digest
        expected = {(repeat, path) for repeat in (1, 2, 3) for path in ("raw", "preagg", "cache")}
        assert Counter((int(row["repeat"]), row["query_path"]) for row in summary) == Counter({key: 1 for key in expected})
        assert all(row["run_type"] == "C4_L_Q2_supplemental" and row["ttl_seconds"] == "300" for row in summary)
        assert all(row["errors"] == row["response_mismatches"] == row["warmup_errors"] == "0" for row in summary)
        assert all(not row["error_type"] and not row["error_message"] and row["response_matches_raw"] == "True" for row in raw)
        assert all(row["response_sha256"] == truth[row["query_key_id"]] for row in raw)
        assert {row["run_id"] for row in raw + summary} == {study["run_id"] + f"-w{days}"}
        assert len({row["namespace"] for row in summary}) == 9
        assert len({row["workload_sequence_sha256"] for row in summary}) == 1
        assert len({row["warmup_sequence_sha256"] for row in summary}) == 1
        assert len({row["sqlite_pragmas"] for row in summary}) == 1
        groups = defaultdict(list)
        for row in raw:
            groups[(int(row["repeat"]), row["query_path"])].append(row)
        for entry in summary:
            key = int(entry["repeat"]), entry["query_path"]
            rows = groups[key]
            timed = [row for row in rows if row["phase"] == "timed"]
            warmup = [row for row in rows if row["phase"] == "warmup"]
            assert len(timed) == 1000 and len(warmup) == 20
            assert entry["timed_requests"] == "1000" and entry["warmup_requests"] == "20"
            for phase_rows, planned in ((timed, workload), (warmup, workload[:20])):
                assert [tuple(row[field] for field in raw_identity_fields) for row in phase_rows] == [tuple(row[field] for field in raw_identity_fields) for row in planned]
                assert [int(row["sequence_position"]) for row in phase_rows] == list(range(1, len(planned)+1))
            values = [float(row["end_to_end_ms"]) for row in timed]
            assert math.isclose(float(entry["p95_ms"]), quantiles(values, n=100, method="inclusive")[94], rel_tol=1e-10, abs_tol=1e-9)
            assert math.isclose(float(entry["p50_ms"]), median(values), rel_tol=1e-10, abs_tol=1e-9)
            if entry["query_path"] == "cache":
                assert entry["cache_hits"] == "970" and entry["cache_misses"] == entry["cold_misses"] == entry["backend_queries"] == "30"
                assert Counter(row["cache_state"] for row in timed) == {"hit": 970, "cold_miss": 30}
                assert all(row["backend_queries"] == ("0" if row["cache_hit"] == "True" else "1") for row in timed)
            else:
                assert entry["backend_queries"] == "1000"
        for path in ("raw", "preagg", "cache"):
            p95 = [float(row["p95_ms"]) for row in summary if row["query_path"] == path]
            statistics.append({"window_days": days, "scale": "L", "query_type": "q2", "query_path": path,
                               "round_p95_ms": p95, "p95_median_ms": median(p95), "p95_min_ms": min(p95), "p95_max_ms": max(p95)})
        reports[str(days)] = {"start_date": start, "end_date_exclusive": "2020-03-01", "validation_rows": 30,
                             "validation_passed": 30, "summary_rows": 9, "raw_rows": 9180, "timed_rows": 9000,
                             "warmup_rows": 180, "errors": 0, "response_mismatches": 0,
                             "cache_hits_each_repeat": 970, "cache_cold_misses_each_repeat": 30, "cache_backend_queries_each_repeat": 30}
    with cache_service.create_redis_client() as client:
        assert client.ping()
        assert not list(client.scan_iter(match=f"rees46:{study['run_id']}-*", count=1000))
    for name, before in {**pre["protected_inputs"], **pre["implementation"]}.items():
        assert fingerprint(ROOT / name) == before, f"Input/evidence changed: {name}"
    log = (OUT / "benchmark.log").read_text(encoding="utf-8")
    assert log.index("C4 window 7: Q2 validation 30/30") < log.index("C4 window 90: Q2 validation 30/30") < log.index("round 1")
    result = {"task": 3, "record_run_id": OUT.name, "run_id": study["run_id"], "gate_3_passed": True,
              "stop_triggered": False, "label": "L-only Q2-only supplemental", "windows": reports,
              "same_30_brands_and_order": True, "same_traffic_identity_ignoring_dates": True,
              "all_validation_before_any_timing": True, "namespace_leftovers": 0,
              "p95_round_statistics": statistics, "original_C3_C3b_and_L_database_unchanged": True,
              "next_task": "Task4 D1 has not started; it must check its own disk and snapshot targets.",
              "outputs": {str(path.relative_to(ROOT)): fingerprint(path) for path in TARGET.rglob("*") if path.is_file()}}
    with (TARGET / "c4_review.json").open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    lines = ["# Task 3 C4 窗口实验完成报告", "", "日期：2026-11-24（America/New_York）", "",
             f"Run ID：`{study['run_id']}`；记录 Run ID：`{OUT.name}`。", "", "**Gate 3 通过；未触发 Stop；Task 4 未执行。**", "",
             "## 修改与产物", "", "新增 `src/window_benchmark.py`、`tests/test_window_benchmark.py`；`src/benchmark.py` 仅增加 Round Runner 的 query_types 参数与校验，默认仍为 Q1/Q2。附录 Task 3 检查项和状态同步更新。",
             "生成 `results/c4/common_brands.json`、`study_summary.json`、`c4_review.json`，以及 window_7/window_90 各自的 query_workload.csv、validation_results.csv、benchmark_raw.csv、benchmark_summary.csv。",
              "原 C3、C3b、原 workload 和 L 主数据库的 SHA-256、大小及修改时间均未改变；未修改 dataset 或 First Draft。", "",
             "## 命令和测试", "", "```powershell", "python -m unittest tests.test_window_benchmark -v", "python -m unittest discover -s tests -v", execution["command"], "```", "",
             "已观察新增测试 RED，再实现并通过针对性 8/8、全套 32/32；完整测试和正式日志保存在本目录。", "",
             "## 验收", "", "两个窗口使用同一组 30 个品牌、同一顺序和 Hot/Tail 身份；Seed=46046、k=20、TTL=300。每份 workload 1,000 行，6 Hot Keys，每百条精确 70 Hot+30 Tail。",
             "7 天为 [2020-02-23,2020-03-01)；90 天为 [2019-12-02,2020-03-01)。每个窗口先通过 30/30 个 Q2 Raw/Preagg/Cache 规范 bytes 验证，两个窗口全部通过后才计时。",
             "每窗口 Summary=9、Raw=9,180（Timed=9,000、Warmup=180）；errors=0、response_mismatches=0。每个 Cache repeat 为 970 Hits、30 Cold Misses、30 Backend Queries，所有 Hit Backend=0。实验 Namespace 遗留=0。",
             "逐请求身份/顺序一致，响应摘要与验证真值一致；从 Raw 重新计算的 P50/P95 与 Summary 一致。两个窗口日期字段以外的请求序列完全一致。", "",
             "## 描述性 P95（毫秒，L-only/Q2-only/supplemental）", "", "| Window | Path | 三轮 Median | Min | Max |", "|---:|---|---:|---:|---:|"]
    for row in statistics:
        lines.append(f"| {row['window_days']} | {row['query_path']} | {row['p95_median_ms']:.6f} | {row['p95_min_ms']:.6f} | {row['p95_max_ms']:.6f} |")
    lines += ["", "## 执行裁定与后续依赖", "", "按原计划固定目录执行，使用独立 Run ID、源码修改前后快照及 SHA-256 留痕；不创建 Git 工作树或提交。代价是版本追溯依赖这些记录。",
              "仅执行 C4 补充实验，不与 C3b 合并、不挑选较快轮次、不声明统计显著性；窗口对比解释与图表留待 E1。Gate 3 依赖满足；Task 4 尚未执行，需要检查至少 4 GB 可用磁盘与 D1 新目标无冲突。", "",
              "## 独立代码审查与非阻塞改进", "", "审查无 Critical/Important 问题；实现可运行指定命令。一项 Minor 暂留：测试目前检查共同品牌集合及可重复性，但未用多于 30 个候选固定 Seed 对选择及顺序的影响。当前实现正确，本次预检已独立核对实际全部候选排序后用 Seed46046 shuffle 得到的前 30 个及其顺序；永久回归测试可后续增强。", "",
              "审查范围裁定：可配置小工作负载用于 Fixture，本次命令固定使用 30 品牌/1000请求/3轮；study_summary.passed 表示执行成功，完整 CSV 数量与缓存计数由独立验收确认；既有 Runner 的未修改行为沿用原测试；性能解释仍由 E1 完成。相应代价是小型调用不能冒充默认规模验收，成功状态须与 CSV 验收同时使用，本次结果不证明所有未修改路径或生产性能。"]
    with (OUT / "task3_completion.md").open("x", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n")
    print(json.dumps({"gate_3_passed": True, "run_id": study["run_id"], "windows": reports,
                      "same_brands_traffic": True, "namespace_leftovers": 0, "p95": statistics}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
