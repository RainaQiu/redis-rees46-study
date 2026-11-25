"""Independently recompute the D1 split, identity maps, aggregates and key truths."""
import csv
import hashlib
import json
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
FIELDS = ("source_file", "source_row_number", "event_date", "brand", "product_id", "price_cents")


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
    conn.execute("PRAGMA temp_store=MEMORY")
    return conn


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def raw_totals(conn):
    total = conn.execute("SELECT COUNT(*) FROM events_raw").fetchone()[0]
    count, value = conn.execute("SELECT COUNT(*),COALESCE(SUM(price_cents),0) FROM events_raw WHERE event_type='purchase'").fetchone()
    return total, count, value


def truth(conn, key, preagg=False):
    args = (key["brand"], key["start_date"], key["end_date_exclusive"])
    if key["query_type"] == "q1":
        if preagg:
            sql = "SELECT COALESCE(SUM(purchase_event_count),0),COALESCE(SUM(purchase_value_cents),0) FROM daily_brand_metrics WHERE brand=? AND event_date>=? AND event_date<?"
        else:
            sql = "SELECT COUNT(*),COALESCE(SUM(price_cents),0) FROM events_raw WHERE event_type='purchase' AND brand=? AND event_date>=? AND event_date<?"
        count, value = conn.execute(sql, args).fetchone()
        result = {"purchase_event_count": count, "purchase_value_cents": value}
    else:
        if preagg:
            sql = "SELECT product_id,SUM(purchase_event_count),SUM(purchase_value_cents) FROM daily_brand_product_metrics WHERE brand=? AND event_date>=? AND event_date<? GROUP BY product_id ORDER BY SUM(purchase_value_cents) DESC,product_id ASC LIMIT 20"
        else:
            sql = "SELECT product_id,COUNT(*),SUM(price_cents) FROM events_raw WHERE event_type='purchase' AND brand=? AND event_date>=? AND event_date<? GROUP BY product_id ORDER BY SUM(price_cents) DESC,product_id ASC LIMIT 20"
        result = [{"product_id": product, "purchase_event_count": count, "purchase_value_cents": value}
                  for product, count, value in conn.execute(sql, args)]
    return result, json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def main():
    if (OUT / "task4_review.json").exists() or (OUT / "task4_completion.md").exists():
        raise FileExistsError("Acceptance output already exists")
    pre = json.loads((OUT / "preflight.json").read_text(encoding="utf-8"))
    execution = json.loads((OUT / "execution.json").read_text(encoding="utf-8"))
    summary = json.loads((ROOT / "results/freshness_prepare_summary.json").read_text(encoding="utf-8"))
    selection = json.loads((ROOT / "results/freshness_key_selection.json").read_text(encoding="utf-8"))
    ids_csv = read_csv(ROOT / "results/freshness_heldout_event_ids.csv")
    mapping = read_csv(ROOT / "results/freshness_key_event_mapping.csv")
    assert pre["passed"] and execution["exit_code"] == 0 and summary["gate_4_passed"]
    source_path, t0_path, heldout_path = [ROOT / name for name in
        ("data/rees46_M.db", "data/refresh_M_T0.db", "data/refresh_M_heldout.db")]
    assert summary["disk_free_bytes_before"] >= 4 * 1024 ** 3
    keys = selection["keys"]
    assert len(keys) == 20 and len({key["key_id"] for key in keys}) == 20
    assert Counter(key["query_type"] for key in keys) == {"q1": 10, "q2": 10}
    proofs = []
    with closing(readonly(source_path)) as source, closing(readonly(t0_path)) as initial, closing(readonly(heldout_path)) as heldout:
        for label, conn in (("T0", initial), ("Heldout", heldout)):
            print(f"Independent D1 acceptance: checking final {label} integrity", flush=True)
            assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            print(f"Independent D1 acceptance: {label} integrity=ok", flush=True)
        assert initial.execute("PRAGMA table_info(events_raw)").fetchall() == source.execute("PRAGMA table_info(events_raw)").fetchall()
        assert heldout.execute("PRAGMA table_info(events_raw)").fetchall() == source.execute("PRAGMA table_info(events_raw)").fetchall()
        metadata = dict(initial.execute("SELECT key,value FROM build_metadata"))
        assert metadata["freshness_state"] == "T0" and metadata["complete"] == "true" and metadata["seed"] == "46046"
        assert dict(heldout.execute("SELECT key,value FROM build_metadata"))["complete"] == "true"
        source_total, source_purchase, source_value = raw_totals(source)
        initial_total, initial_purchase, initial_value = raw_totals(initial)
        heldout_total, heldout_purchase, heldout_value = raw_totals(heldout)
        assert (source_total, source_purchase, source_value) == (4998564, 310975, 153920206)
        assert initial_total + heldout_total == source_total
        assert initial_purchase + heldout_purchase == source_purchase
        assert initial_value + heldout_value == source_value
        assert heldout_total == heldout_purchase
        assert initial_total - initial_purchase == source_total - source_purchase
        assert 0.095 <= heldout_purchase / source_purchase <= 0.105
        for name in ("daily_brand_metrics", "daily_brand_product_metrics"):
            assert initial.execute(f"SELECT SUM(purchase_event_count),SUM(purchase_value_cents) FROM {name}").fetchone() == (initial_purchase, initial_value)
        print("Independent D1 acceptance: row/count/value and nonpurchase conservation passed", flush=True)
        initial.execute("ATTACH DATABASE ? AS excluded", (uri(heldout_path),))
        initial.execute("ATTACH DATABASE ? AS truth", (uri(source_path),))
        intersect = initial.execute("SELECT COUNT(*) FROM events_raw t JOIN excluded.events_raw h USING(source_file,source_row_number)").fetchone()[0]
        assert intersect == 0
        columns = [row[1] for row in source.execute("PRAGMA table_info(events_raw)")]
        for table, alias in (("excluded.events_raw", "h"), ("events_raw", "t")):
            different = " OR ".join(f'{alias}."{name}" IS NOT s."{name}"' for name in columns)
            count = initial.execute(f"SELECT COUNT(*) FROM {table} {alias} LEFT JOIN truth.events_raw s USING(source_file,source_row_number) WHERE s.source_file IS NULL OR {different}").fetchone()[0]
            assert count == 0, f"Missing or modified source payload in {table}"
        print("Independent D1 acceptance: disjoint partition and full original payloads verified", flush=True)
        expected_ids = set()
        for source_file, row_number in source.execute("SELECT source_file,source_row_number FROM events_raw NOT INDEXED WHERE event_type='purchase'"):
            payload = f"46046\0freshness\0{source_file}\0{row_number}".encode("utf-8")
            if int.from_bytes(hashlib.sha256(payload).digest(), "big") * 10 < 1 << 256:
                expected_ids.add((source_file, row_number))
        actual_ids = set(heldout.execute("SELECT source_file,source_row_number FROM events_raw"))
        assert expected_ids == actual_ids
        assert actual_ids == {(row["source_file"], int(row["source_row_number"])) for row in ids_csv}
        assert len(ids_csv) == heldout_purchase
        events = list(heldout.execute("SELECT " + ",".join(FIELDS) + " FROM events_raw ORDER BY source_file,source_row_number"))
        assert [tuple(str(value) for value in row) for row in events] == [tuple(row[field] for field in FIELDS) for row in ids_csv]
        print("Independent D1 acceptance: exact SHA-256 Heldout set and complete ID CSV verified", flush=True)
        expected_mapping = []
        for key in keys:
            start, end = date.fromisoformat(key["start_date"]), date.fromisoformat(key["end_date_exclusive"])
            assert end - start == timedelta(days=30) and key["start_date"] >= "2019-10-01" and key["end_date_exclusive"] <= "2020-03-01"
            assert key["brand"] != "__unknown__" and key["k"] == 20
            t0, t0_json = truth(initial, key)
            t1, t1_json = truth(source, key)
            assert t0_json == truth(initial, key, True)[1] and t1_json == truth(source, key, True)[1]
            assert t0_json == key["t0_response_json"] and t1_json == key["t1_response_json"] and t0_json != t1_json
            assert t0["purchase_event_count"] > 0 if key["query_type"] == "q1" else bool(t0)
            assert hashlib.sha256(t0_json.encode()).hexdigest() == key["t0_response_sha256"]
            assert hashlib.sha256(t1_json.encode()).hexdigest() == key["t1_response_sha256"]
            affected = [dict(zip(FIELDS, row)) for row in heldout.execute(
                "SELECT " + ",".join(FIELDS) + " FROM events_raw WHERE event_type='purchase' AND brand=? AND event_date>=? AND event_date<? ORDER BY source_file,source_row_number",
                (key["brand"], key["start_date"], key["end_date_exclusive"]))]
            assert affected and len(affected) == key["affected_heldout_event_count"]
            assert affected == key["heldout_events"]
            for event in affected:
                expected_mapping.append({"key_id": key["key_id"], "query_type": key["query_type"],
                     "start_date": key["start_date"], "end_date_exclusive": key["end_date_exclusive"], "k": key["k"], **event})
            proofs.append({"key_id": key["key_id"], "query_type": key["query_type"], "brand": key["brand"],
                           "start_date": key["start_date"], "end_date_exclusive": key["end_date_exclusive"],
                           "t0_sha256": key["t0_response_sha256"], "t1_sha256": key["t1_response_sha256"],
                           "heldout_events": len(affected), "recomputed": True})
        map_fields = ("key_id", "query_type", "start_date", "end_date_exclusive", "k") + FIELDS
        assert [tuple(str(row[field]) for field in map_fields) for row in expected_mapping] == [tuple(row[field] for field in map_fields) for row in mapping]
        print("Independent D1 acceptance: all20 T0/T1 Raw/Preagg truths, hashes and source mappings recomputed", flush=True)
    for name, before in {**pre["protected_inputs"], **pre["implementation"]}.items():
        assert fingerprint(ROOT / name) == before, f"Protected input changed: {name}"
    assert fingerprint(t0_path) == summary["t0_fingerprint"] and fingerprint(heldout_path) == summary["heldout_fingerprint"]
    assert not (ROOT / "data/refresh_M.db").exists() and not (ROOT / "results/freshness_results.csv").exists()
    targets = ("data/refresh_M_T0.db", "data/refresh_M_heldout.db", "results/freshness_prepare_summary.json",
               "results/freshness_key_selection.json", "results/freshness_heldout_event_ids.csv", "results/freshness_key_event_mapping.csv")
    result = {"task": 4, "run_id": OUT.name, "gate_4_passed": True, "stop_triggered": False,
              "counts": {"t1_events": source_total, "t0_events": initial_total, "heldout_events": heldout_total,
                         "t1_purchase": source_purchase, "t0_purchase": initial_purchase, "heldout_purchase": heldout_purchase,
                         "heldout_fraction": heldout_purchase / source_purchase,
                         "nonpurchase_preserved": source_total - source_purchase, "q1_keys": 10, "q2_keys": 10,
                         "mapping_rows": len(mapping), "unique_brands": len({key["brand"] for key in keys}),
                         "unique_start_dates": len({key["start_date"] for key in keys})},
              "integrity": {"T0": "ok", "Heldout": "ok"}, "source_identity_intersection": 0,
              "all_payloads_match_original_M": True, "hash_selected_set_exact": True,
              "source_M_and_C3_C3b_C4_unchanged": True, "all20_truths_and_maps_recomputed": True,
              "key_proofs": proofs, "disk_free_bytes_before": pre["disk_free_bytes"],
              "outputs": {name: fingerprint(ROOT / name) for name in targets},
              "next_task": "Task5 not executed; it must copy immutable T0 to a new working database and use these proven mappings."}
    with (OUT / "task4_review.json").open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    counts = result["counts"]
    lines = ["# Task 4 D1 完成报告", "", "日期：2026-11-24（America/New_York）", "", f"Run ID：`{OUT.name}`。", "",
             "**Gate 4 通过；未触发 Stop；Task 5 未执行。**", "", "## 修改与创建文件", "",
             "新增 `src/prepare_freshness.py`、`tests/test_prepare_freshness.py`，以及附录 Task 4 检查项和执行记录；未修改已有实现或 First Draft。",
             "创建 `data/refresh_M_T0.db`、`data/refresh_M_heldout.db` 和 `results/freshness_prepare_summary.json`、`freshness_key_selection.json`、`freshness_heldout_event_ids.csv`、`freshness_key_event_mapping.csv`。本记录目录保存命令、日志、源码快照、哈希和独立复算证据。", "",
             "## 实际命令与测试", "", "```powershell", "python -m unittest tests.test_prepare_freshness -v", "python -m unittest discover -s tests -v", execution["command"], "```", "",
             "先观察七个新增测试失败，再实现并通过针对性 7/7、全套 39/39。独立代码审查无 Critical/Important 问题；一项 Minor 见下方。", "",
             "## 实际计数与验收", "", f"执行前可用空间 {pre['disk_free_bytes']:,} bytes（{pre['disk_free_bytes']/1024**3:.2f} GiB），满足至少4GB。", "",
             "| 项目 | T1（原 M） | T0 | Heldout |", "|---|---:|---:|---:|",
             f"| 全部事件 | {source_total:,} | {initial_total:,} | {heldout_total:,} |",
             f"| purchase 事件 | {source_purchase:,} | {initial_purchase:,} | {heldout_purchase:,} |",
             f"| purchase_value_cents | {source_value:,} | {initial_value:,} | {heldout_value:,} |", "",
             f"Heldout 比例={heldout_purchase/source_purchase:.6%}；原 {source_total-source_purchase:,} 条非 purchase 全保留在 T0。两份新 DB 最终 integrity_check=ok；原 M 未改变。",
             "独立核对两份新 DB schema；T0/Heldout 来源身份交集=0；各自全部事件的原始 payload 均与 M 一致，事件并集构成完整 M。对原 M 的每条 purchase 独立重算 SHA-256，精确选中集合与 Heldout DB/ID CSV 一致。",
             "T0 两张 Daily Aggregation 的 count/value 与 Raw 一致；原 M、C3、C3b、C4、workload 和既有代码全部受保护文件哈希、大小及修改时间不变。", "",
             f"选择 Q1=10、Q2=10，共20个Key；覆盖{counts['unique_brands']}个品牌、{counts['unique_start_dates']}个起始日期。所有Key均已知品牌、完整30天、T0非空且 end_date_exclusive<=2020-03-01。",
             f"独立用 Raw/Preagg SQL 重算20个Key的T0/T1，规范JSON与SHA-256均与保存结果一致且两时点不同；Q2确认实际Top-20改变。{len(mapping):,}行来源映射均精确匹配对应品牌/窗口内的真实Heldout事件。", "",
             "## 执行裁定和审查记录", "",
             "按计划固定非 Git 目录执行，以独立 Run ID、SHA-256 和源码快照保留版本；代价是版本追溯依赖这些文件。",
             "Minor 暂留：Heldout 的 complete=true 早于 ANALYZE/integrity_check，失败时可能留下过早完成标记。成功运行不受影响；本次已独立核对两个最终 DB 的 integrity、数据、哈希和真值。未来不得仅凭 metadata.complete 使用失败残留，必须以完整 Gate4 证据为前置。",
             "独立审查只评价实现；真实数据、磁盘和最终完整性由本报告独立验证。Task5、缓存刷新协议与统计/性能结论未在本轮执行或宣称。", "",
             "## 后续依赖", "", "Gate4已满足。Task5应把不可变T0复制到全新的 refresh_M.db，按现有20个Key和Heldout执行刷新；原T0/Heldout和主M均不得被覆盖或修改。当前 refresh_M.db 与 freshness_results.csv 不存在。"]
    with (OUT / "task4_completion.md").open("x", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n")
    print(json.dumps({"gate_4_passed": True, "run_id": OUT.name, "counts": counts,
                      "integrity": result["integrity"], "all20_truths_and_maps_recomputed": True}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
