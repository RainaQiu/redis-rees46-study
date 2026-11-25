# Task 2 C3b 五轮正式矩阵完成报告

日期：2026-11-24（America/New_York）

Run ID：`c3b-full-coverage-v1`；记录目录：`task2-c3b-formal-20261124T233528825820Z`。

**Gate 2 通过；未触发 Stop；Task 3 未执行。**

## 验收与文件

全套现有测试 24/24 通过；S/M/L 预检 integrity_check=ok、complete=true。Redis PONG，开始前命名空间无遗留。
Summary=90；Raw=91,800（Timed=90,000；Warmup=1,800）；18 个配置各 5 轮，每组 1,000 计时请求。
30 个 Cache 组均为 970 Hits、30 Cold Misses、30 Backend Queries；所有 Hit 的 Backend Queries=0。请求身份/顺序/响应摘要一致，errors=0、mismatches=0。
所有窗口 30 天，实际最大 end_date_exclusive=2020-02-27 <=2020-03-01。实验 Namespace 遗留=0。
原 C3 三证据、修正 workload、项目代码/配置/测试及 S/M/L 主数据库 SHA-256、大小和修改时间均未改变。

创建 `results/c3b/formal/benchmark_raw.csv`、`benchmark_summary.csv`、`c3b_review.json`；本记录目录保留预检、测试日志、实际命令和正式执行日志。仅附录 Task 2 状态会更新；不改项目实现或论文。

## 实际命令

```powershell
python -m unittest discover -s tests -v
python src/benchmark.py --formal --workload configs/query_workload_c3b_full_coverage.csv --request-count 1000 --warmup-count 20 --repeats 5 --run-id c3b-full-coverage-v1 --max-end-date-exclusive 2020-03-01 --output-dir results/c3b/formal
```

另以只读 SQLite 连接执行每个 DB 的 `PRAGMA integrity_check` 和 build_metadata 核查。运行包装与独立验收逻辑见 `execute_task2.py`、`review_task2.py`。

## 五轮 P95（毫秒）

| Scale | Query | Path | Median | Min | Max | Max/Min | 标记 |
|---|---|---|---:|---:|---:|---:|---|
| L | q1 | cache | 3.822390 | 0.982450 | 15.191020 | 15.462 | unstable_local_timing |
| L | q1 | preagg | 0.162875 | 0.030115 | 0.369900 | 12.283 | unstable_local_timing |
| L | q1 | raw | 69.164125 | 17.996590 | 72.993430 | 4.056 | unstable_local_timing |
| L | q2 | cache | 4.838270 | 1.146590 | 11.017940 | 9.609 | unstable_local_timing |
| L | q2 | preagg | 4.409670 | 2.353235 | 16.235680 | 6.899 | unstable_local_timing |
| L | q2 | raw | 29.288210 | 21.174780 | 82.208885 | 3.882 | unstable_local_timing |
| M | q1 | cache | 9.710210 | 7.828210 | 15.633370 | 1.997 | — |
| M | q1 | preagg | 0.161540 | 0.148885 | 0.182225 | 1.224 | — |
| M | q1 | raw | 9.659495 | 8.009105 | 19.433775 | 2.426 | — |
| M | q2 | cache | 10.908720 | 9.567345 | 14.632650 | 1.529 | — |
| M | q2 | preagg | 5.970075 | 3.572825 | 9.669735 | 2.706 | — |
| M | q2 | raw | 12.808155 | 9.868080 | 15.700980 | 1.591 | — |
| S | q1 | cache | 9.362320 | 5.141395 | 13.285230 | 2.584 | — |
| S | q1 | preagg | 0.161005 | 0.038705 | 0.208275 | 5.381 | unstable_local_timing |
| S | q1 | raw | 1.237425 | 0.248440 | 5.831225 | 23.471 | unstable_local_timing |
| S | q2 | cache | 12.082715 | 9.072650 | 14.656850 | 1.615 | — |
| S | q2 | preagg | 1.582695 | 1.104365 | 2.065785 | 1.871 | — |
| S | q2 | raw | 2.161630 | 1.071340 | 7.136255 | 6.661 | unstable_local_timing |

## Cache vs Preagg 同轮配对变化

公式为 `100 × (Cache P95 / 同轮 Preagg P95 − 1)`，负值表示 Cache 更快；对五个配对变化取 Median/Min/Max。

| Scale | Query | Median % | Min % | Max % | 五轮方向混合 |
|---|---|---:|---:|---:|---|
| S | q1 | 7630.10 | 3017.32 | 24088.92 | False |
| S | q2 | 748.48 | 339.19 | 1002.31 | False |
| M | q1 | 5266.38 | 4334.74 | 9577.71 | False |
| M | q2 | 131.59 | -1.06 | 194.29 | True |
| L | q1 | 3397.77 | 1507.41 | 5771.13 | False |
| L | q2 | -39.24 | -52.99 | 149.86 | True |

## 原 C3 与 C3b 方向敏感性

两套数据分别计算，不合并原始请求。以下百分比同样为同轮配对变化的 Median。

| Scale | Query | 原 C3 % | C3b % | 方向一致 |
|---|---|---:|---:|---|
| S | q1 | 2837.90 | 7630.10 | True |
| S | q2 | 442.47 | 748.48 | True |
| M | q1 | 2136.60 | 5266.38 | True |
| M | q2 | 56.48 | 131.59 | True |
| L | q1 | 3554.63 | 3397.77 | True |
| L | q2 | -27.80 | -39.24 | True |

## 固定使用规则与下一依赖

主性能表使用 C3b；永久保留原 C3 并说明原窗口边界问题。仅在方向一致的组合写“敏感性实验支持该方向”；方向变化时同时报告两套结果，以 C3b 为主。
所有较慢、负面、抖动及异常轮次均保留；Max/Min>3 只作 unstable_local_timing 标记，不删除、不挑最快轮次。不声明统计显著性。
本轮仅执行 Task 2。Gate 2 已满足；Task 3 尚需实现 C4 及对应测试。D1、D2、E1、E2 和最终论文交接仍未完成。
