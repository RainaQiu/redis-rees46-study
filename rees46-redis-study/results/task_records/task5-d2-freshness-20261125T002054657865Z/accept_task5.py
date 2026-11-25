"""Independently verify every D2 stage, full T1 data equality and sentinel safety."""
import csv
import hashlib
import json
import math
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sys

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
sys.path.insert(0, str(ROOT / "src"))
import cache_service


def fingerprint(path):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"sha256": digest, "size_bytes": path.stat().st_size, "mtime_ns": path.stat().st_mtime_ns}


def uri(path):
    return path.resolve().as_uri() + "?mode=ro"


def readonly(path):
    conn = sqlite3.connect(uri(path), uri=True)
    conn.execute("PRAGMA query_only=ON")
    conn.execute("PRAGMA cache_size=-131072")
    return conn


def truth_json(conn, key):
    args = (key["brand"], key["start_date"], key["end_date_exclusive"])
    if key["query_type"] == "q1":
        count, value = conn.execute("SELECT COUNT(*),COALESCE(SUM(price_cents),0) FROM events_raw WHERE event_type='purchase' AND brand=? AND event_date>=? AND event_date<?", args).fetchone()
        value = {"purchase_event_count": count, "purchase_value_cents": value}
    else:
        value = [{"product_id": product, "purchase_event_count": count, "purchase_value_cents": cents}
                 for product, count, cents in conn.execute("SELECT product_id,COUNT(*),SUM(price_cents) FROM events_raw WHERE event_type='purchase' AND brand=? AND event_date>=? AND event_date<? GROUP BY product_id ORDER BY SUM(price_cents) DESC,product_id ASC LIMIT 20", args)]
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def main():
    if (OUT / "task5_review.json").exists() or (OUT / "task5_completion.md").exists():
        raise FileExistsError("Acceptance evidence exists; do not overwrite")
    pre = json.loads((OUT / "preflight.json").read_text(encoding="utf-8"))
    execution = json.loads((OUT / "execution.json").read_text(encoding="utf-8"))
    summary = json.loads((ROOT / "results/freshness_summary.json").read_text(encoding="utf-8"))
    selection = json.loads((ROOT / "results/freshness_key_selection.json").read_text(encoding="utf-8"))
    with (ROOT / "results/freshness_results.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert pre["passed"] and execution["exit_code"] == 0 and summary["gate_5_passed"] and summary["passed"]
    assert summary["status"] == "passed" and summary["run_id"] == summary["namespace"] == "d2-freshness-v1"
    assert len(rows) == 20 and len({row["key_id"] for row in rows}) == 20
    assert sum(row["query_type"] == "q1" for row in rows) == sum(row["query_type"] == "q2" for row in rows) == 10
    expected_keys = {key["key_id"]: key for key in selection["keys"]}
    assert {row["key_id"] for row in rows} == set(expected_keys)
    assert summary["affected_key_count"] == summary["t0_first_misses"] == summary["t0_second_hits"] == 20
    assert summary["stale_before"] == summary["deleted_keys_total"] == summary["repopulation_miss_count_total"] == summary["t4_second_hits"] == 20
    assert summary["stale_after"] == summary["namespace_leftovers"] == 0
    assert summary["ttl_seconds"] == 3600 and summary["refresh"]["committed"]
    assert summary["refresh"]["inserted_events"] == 31038
    assert summary["refresh"]["after_total_rows"] == 4998564
    assert summary["refresh"]["purchase_event_count"] == 310975 and summary["refresh"]["purchase_value_cents"] == 153920206
    assert summary["working_purchase_totals"] == summary["truth_purchase_totals"] == [310975, 153920206]
    assert summary["sentinel_owned_by_run"] and summary["sentinel_preserved_after_invalidation"] and summary["sentinel_preserved_after_cleanup"]
    timeline = summary["timeline"]
    assert [entry["phase"] for entry in timeline] == ["T0a", "T0b", "T2", "T4a", "T4b"]
    for previous, following in zip(timeline, timeline[1:]):
        assert datetime.fromisoformat(previous["finished_at_utc"]) <= datetime.fromisoformat(following["started_at_utc"])
    commit_time = datetime.fromisoformat(summary["refresh"]["committed_at_utc"])
    ttl_values, pre_del_ttls, cache_keys = [], [], set()
    for row in rows:
        key = expected_keys[row["key_id"]]
        for name in ("query_type", "brand", "start_date", "end_date_exclusive", "k", "t0_response_json", "t1_response_json", "t0_response_sha256", "t1_response_sha256"):
            assert row[name] == str(key[name]), (row["key_id"], name)
        assert row["run_id"] == row["namespace"] == "d2-freshness-v1" and row["scale"] == "M"
        assert row["ttl"] == "3600" and row["affected_key_count"] == "20"
        assert row["protocol_status"] == "passed" and row["deleted"] == "1"
        assert row["stale_before"] == "1" and row["stale_after"] == "0"
        assert row["deleted_keys_total"] == row["repopulation_miss_count_total"] == "20"
        assert math.isclose(float(row["invalidation_time_ms"]), summary["invalidation_time_ms"], abs_tol=1e-10)
        assert float(row["key_invalidation_time_ms"]) >= 0
        ttl_values.append(int(row["t2_ttl"]))
        pre_del_ttls.append(int(row["t3_ttl_before_del"]))
        assert 0 < int(row["t3_ttl_before_del"]) <= int(row["t2_ttl"]) <= 3600
        assert row["t2_equals_t0"] == "True" and row["t2_equals_t1"] == "False"
        assert commit_time == datetime.fromisoformat(row["t1_committed_at_utc"])
        assert commit_time <= datetime.fromisoformat(row["t2_observed_at_utc"]) <= datetime.fromisoformat(row["t3_invalidated_at_utc"]) <= datetime.fromisoformat(timeline[3]["started_at_utc"])
        for prefix, expected, hit, backend in (("t0_first", "t0", False, 1), ("t0_second", "t0", True, 0),
                ("t2", "t0", True, 0), ("t4_first", "t1", False, 1), ("t4_second", "t1", True, 0)):
            assert row[f"{prefix}_hit"] == str(hit) and row[f"{prefix}_backend_queries"] == str(backend)
            assert row[f"{prefix}_equals_truth"] == "True"
            assert row[f"{prefix}_response_json"] == key[f"{expected}_response_json"]
            assert hashlib.sha256(row[f"{prefix}_response_json"].encode()).hexdigest() == row[f"{prefix}_sha256"] == key[f"{expected}_response_sha256"]
        identity = {"namespace": row["namespace"], "scale": "M", "query_version": "v1", "query_type": key["query_type"],
                    "brand": key["brand"], "start_date": key["start_date"], "end_date": key["end_date_exclusive"],
                    "k": None if key["query_type"] == "q1" else 20}
        digest = hashlib.sha256(json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        assert row["cache_key"] == f"rees46:d2-freshness-v1:M:{key['query_type']}:{digest}"
        cache_keys.add(row["cache_key"])
    assert len(cache_keys) == 20
    print("D2 independent acceptance: all20 T0/T2/T4 cache states, positive TTLs, canonical responses, keys and DEL counts verified", flush=True)
    with cache_service.create_redis_client() as client:
        assert client.get(summary["sentinel_key"]) == summary["sentinel_expected_value"].encode()
        assert not list(client.scan_iter(match="rees46:d2-freshness-v1:*", count=1000))
    working_path = ROOT / "data/refresh_M.db"
    with closing(readonly(working_path)) as working, closing(readonly(ROOT / "data/rees46_M.db")) as source, closing(readonly(ROOT / "data/refresh_M_T0.db")) as initial:
        assert working.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        metadata = dict(working.execute("SELECT key,value FROM build_metadata"))
        assert metadata["freshness_state"] == "T1" and metadata["immutable_snapshot"] == "false"
        working.execute("ATTACH DATABASE ? AS truth", (uri(ROOT / "data/rees46_M.db"),))
        table_counts = {}
        for table, first_key in (("events_raw", "source_file"), ("daily_brand_metrics", "event_date"), ("daily_brand_product_metrics", "event_date")):
            working_info = working.execute(f"PRAGMA main.table_info({table})").fetchall()
            assert working_info == source.execute(f"PRAGMA table_info({table})").fetchall()
            columns = [item[1] for item in working_info]
            pk = [item[1] for item in sorted((item for item in working_info if item[5]), key=lambda item: item[5])]
            count = working.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            assert count == source.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            different = " OR ".join(f'w."{name}" IS NOT s."{name}"' for name in columns)
            differences = working.execute(f"SELECT COUNT(*) FROM {table} w LEFT JOIN truth.{table} s USING({','.join(pk)}) WHERE s.{first_key} IS NULL OR {different}").fetchone()[0]
            assert differences == 0
            table_counts[table] = count
            print(f"D2 independent acceptance: full {table} equality to original M verified ({count} rows)", flush=True)
        for key in selection["keys"]:
            assert truth_json(initial, key) == key["t0_response_json"]
            assert truth_json(working, key) == truth_json(source, key) == key["t1_response_json"]
    for name, old in {**pre["protected_inputs"], **pre["implementation"]}.items():
        assert fingerprint(ROOT / name) == old, f"Protected input changed: {name}"
    # This is separate control-fixture cleanup, never part of the20-key T3 DEL metric.
    with cache_service.create_redis_client() as client:
        assert client.get(summary["sentinel_key"]) == summary["sentinel_expected_value"].encode()
        sentinel_verified_at = datetime.now(timezone.utc).isoformat()
        sentinel_cleanup_count = client.delete(summary["sentinel_key"])
        assert sentinel_cleanup_count == 1 and client.get(summary["sentinel_key"]) is None
        assert not list(client.scan_iter(match="rees46:d2-freshness-v1:*", count=1000))
    result = {"task": 5, "run_id": "d2-freshness-v1", "record_run_id": OUT.name, "gate_5_passed": True,
              "stop_triggered": False, "rows": 20, "affected_key_count": 20, "t0_first_misses": 20, "t0_second_hits": 20,
              "t2_ttl_min": min(ttl_values), "t2_ttl_max": max(ttl_values), "t3_ttl_min": min(pre_del_ttls),
              "stale_before": 20, "deleted_keys": 20, "repopulation_misses": 20, "stale_after": 0,
              "post_invalidation_correctness": 1.0, "namespace_leftovers": 0, "sentinel_preserved_through_independent_audit": True,
              "sentinel_verified_at_utc": sentinel_verified_at, "owned_sentinel_final_cleanup_deleted": sentinel_cleanup_count,
              "working_integrity_check": "ok", "working_tables_exactly_equal_original_M": table_counts,
              "all20_raw_truths_independently_recomputed": True, "protected_inputs_unchanged": True,
              "invalidation_time_ms": summary["invalidation_time_ms"],
              "outputs": {name: fingerprint(ROOT / name) for name in ("data/refresh_M.db", "results/freshness_results.csv", "results/freshness_summary.json")}}
    with (OUT / "task5_review.json").open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    lines = ["# Task 5 D2 完成报告", "", "日期：2026-11-24（America/New_York）", "", f"Run ID：`d2-freshness-v1`；记录目录：`{OUT.name}`。", "",
             "**Gate 5 通过；未触发 Stop；Task 6 未执行。**", "", "## 文件与命令", "",
             "新增 `src/freshness.py`、`tests/test_freshness.py`；创建 `data/refresh_M.db`、`results/freshness_results.csv`、`results/freshness_summary.json`。附录只更新 Task 5 检查项及执行记录。", "",
             "```powershell", "python -m unittest tests.test_freshness -v", "python -m unittest discover -s tests -v", execution["command"], "```", "",
             f"先观察新增七项测试失败，再实现并通过针对性 7/7、全套 {pre['tests_passed']}/{pre['tests_passed']}；真实 SQLite 触发器验证事务失败整笔回滚，真实 Redis 验证缓存状态、TTL 到期停止、命名空间保护和哨兵保留。", "",
             "## T0–T4 实际证据", "", "| 阶段 | 20 个 Key 的结果 |", "|---|---|",
             "| T0a | 20 Miss，Backend=20，均等于 T0 Truth |", "| T0b | 20 Hit，Backend=0 |",
             "| T1 | 单事务插入31,038条 Heldout，更新两张聚合、核对count/value、更新T1状态后COMMIT |",
             f"| T2 | 全部仍 Hit、Backend=0，仍等于T0且不同于T1；TTL={min(ttl_values)}–{max(ttl_values)}秒；stale_before=20 |",
             f"| T3 | DEL精确20个受控Key；删除前TTL最小{min(pre_del_ttls)}秒；总耗时{summary['invalidation_time_ms']:.6f}ms |",
             "| T4a | 20 Miss，Backend=20，全部等于T1 |", "| T4b | 20 Hit，Backend=0，全部等于T1；stale_after=0 |",
             "| Cleanup | 仅删除20个明确维护的缓存Key，Namespace遗留=0，外部哨兵仍保留 |", "",
             "CSV共20行，每个Key包含规范新旧值与SHA、各阶段Hit/Backend/响应、T2及T3 TTL、DEL、时点、回填、stale与全局计数。独立逐字段核对全部阶段，并用Raw SQL重算20个Key的T0/T1。", "",
             "## 数据与清理核查", "", "工作DB integrity_check=ok，状态T1。Raw events 4,998,564行、daily_brand_metrics 15,346行、daily_brand_product_metrics 247,625行，与原M逐行完整payload/聚合值均一致；purchase=310,975、value_cents=153,920,206。",
             "不可变T0、Heldout、主M、D1结果、原C3、C3b、C4、workload和受保护实现/配置的SHA-256、大小及修改时间未变。",
             "独立验收再次读到本Run创建的命名空间外哨兵原值，证明它在T3和受控缓存Cleanup后未被误删。验收后仅删除该明确自有哨兵1个，单独记录为控制Fixture清理，不计入T3的20个DEL；最终无本Run Redis遗留。", "",
             "## 审查与执行裁定", "", "独立代码审查无Critical/Important。Minor暂留：TTL快照与GET/DEL之间恰好到期时会记录为unexpected_t2_state/invalid_deleted_count，尚未细分为invalid_ttl_expired；这些运行均停止且不可能通过。本次T2/T3全部TTL远大于零，不受影响。",
             "接口保留原前五个位置参数，新增显式heldout_database关键字以提供刷新输入；直接调用者须显式提供该路径。每个缓存读取阶段使用新CacheAsideService。",
             "在固定非Git目录执行，以独立Run ID、SHA-256、源码快照及状态留痕。协议仅解释为受控串行实验，不声称并发一致性或生产因果结论。", "",
             "## 下一依赖", "", "Gate5已满足；Task6图表、统计表和结论尚未执行。First Draft未修改。"]
    with (OUT / "task5_completion.md").open("x", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n")
    print(json.dumps({key: result[key] for key in ("gate_5_passed", "affected_key_count", "t2_ttl_min", "t2_ttl_max", "stale_before", "deleted_keys", "repopulation_misses", "stale_after", "post_invalidation_correctness", "namespace_leftovers", "working_tables_exactly_equal_original_M")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
