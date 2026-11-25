# Task 3 C4 窗口实验完成报告

日期：2026-11-24（America/New_York）

Run ID：`c4-98a1f5ff2dec4677bdeffb3f89f910e0`；记录 Run ID：`task3-c4-window-20261124T234956274530Z`。

**Gate 3 通过；未触发 Stop；Task 4 未执行。**

## 修改与产物

新增 `src/window_benchmark.py`、`tests/test_window_benchmark.py`；`src/benchmark.py` 仅增加 Round Runner 的 query_types 参数与校验，默认仍为 Q1/Q2。附录 Task 3 检查项和状态同步更新。
生成 `results/c4/common_brands.json`、`study_summary.json`、`c4_review.json`，以及 window_7/window_90 各自的 query_workload.csv、validation_results.csv、benchmark_raw.csv、benchmark_summary.csv。
原 C3、C3b、原 workload 和 L 主数据库的 SHA-256、大小及修改时间均未改变；未修改 dataset 或 First Draft。

## 命令和测试

```powershell
python -m unittest tests.test_window_benchmark -v
python -m unittest discover -s tests -v
python src/window_benchmark.py --database data/rees46_L.db --end-date-exclusive 2020-03-01 --windows 7 90 --brand-count 30 --seed 46046 --requests 1000 --warmup-count 20 --repeats 3 --output-root results/c4
```

已观察新增测试 RED，再实现并通过针对性 8/8、全套 32/32；完整测试和正式日志保存在本目录。

## 验收

两个窗口使用同一组 30 个品牌、同一顺序和 Hot/Tail 身份；Seed=46046、k=20、TTL=300。每份 workload 1,000 行，6 Hot Keys，每百条精确 70 Hot+30 Tail。
7 天为 [2020-02-23,2020-03-01)；90 天为 [2019-12-02,2020-03-01)。每个窗口先通过 30/30 个 Q2 Raw/Preagg/Cache 规范 bytes 验证，两个窗口全部通过后才计时。
每窗口 Summary=9、Raw=9,180（Timed=9,000、Warmup=180）；errors=0、response_mismatches=0。每个 Cache repeat 为 970 Hits、30 Cold Misses、30 Backend Queries，所有 Hit Backend=0。实验 Namespace 遗留=0。
逐请求身份/顺序一致，响应摘要与验证真值一致；从 Raw 重新计算的 P50/P95 与 Summary 一致。两个窗口日期字段以外的请求序列完全一致。

## 描述性 P95（毫秒，L-only/Q2-only/supplemental）

| Window | Path | 三轮 Median | Min | Max |
|---:|---|---:|---:|---:|
| 7 | raw | 1.018170 | 0.796265 | 1.081180 |
| 7 | preagg | 0.626565 | 0.536520 | 0.729370 |
| 7 | cache | 1.299500 | 1.294040 | 1.484290 |
| 90 | raw | 25.030350 | 24.755065 | 26.076645 |
| 90 | preagg | 4.228725 | 4.134820 | 4.425100 |
| 90 | cache | 1.669170 | 1.353675 | 1.777555 |

## 执行裁定与后续依赖

按原计划固定目录执行，使用独立 Run ID、源码修改前后快照及 SHA-256 留痕；不创建 Git 工作树或提交。代价是版本追溯依赖这些记录。
仅执行 C4 补充实验，不与 C3b 合并、不挑选较快轮次、不声明统计显著性；窗口对比解释与图表留待 E1。Gate 3 依赖满足；Task 4 尚未执行，需要检查至少 4 GB 可用磁盘与 D1 新目标无冲突。

## 独立代码审查与非阻塞改进

审查无 Critical/Important 问题；实现可运行指定命令。一项 Minor 暂留：测试目前检查共同品牌集合及可重复性，但未用多于 30 个候选固定 Seed 对选择及顺序的影响。当前实现正确，本次预检已独立核对实际全部候选排序后用 Seed46046 shuffle 得到的前 30 个及其顺序；永久回归测试可后续增强。

审查范围裁定：可配置小工作负载用于 Fixture，本次命令固定使用 30 品牌/1000请求/3轮；study_summary.passed 表示执行成功，完整 CSV 数量与缓存计数由独立验收确认；既有 Runner 的未修改行为沿用原测试；性能解释仍由 E1 完成。相应代价是小型调用不能冒充默认规模验收，成功状态须与 CSV 验收同时使用，本次结果不证明所有未修改路径或生产性能。
