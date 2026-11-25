# REES46 Redis 实验计划附录 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking. 如果执行者没有该 Skill，也必须严格按本文一次只执行一个任务，完成验收后再继续。

**Goal:** 保留原 C3 的全部证据，修正 30 天窗口覆盖边界，完成 C3b、C4、D1、D2、E1、E2，并形成可以直接更新 IEEE First Draft 的完整 REES46 证据链。

**Architecture:** 原 C3 作为不可覆盖的原始正式实验保留。C3b 使用完整落在数据日期范围内的 30 天窗口重新执行性能矩阵。C4 在 L 上用同一组品牌补做 Q2 的 7 天与 90 天窗口。D1/D2 使用独立 M 快照和 Redis Namespace 执行受控刷新。所有补充实验使用独立目录、Run ID 和结果文件。

**Tech Stack:** Windows PowerShell、Python 3.14.3、SQLite 3.50.4、Redis 7、redis-py 5.2.1、Pandas 3.0.2、PyYAML 6.0.3。E1 可增加与 Python 3.14 兼容的 Matplotlib，并把实际安装版本固定到 requirements.txt。

**Spec:**

- D:\Course_MISM\Nosql\Project\Redis_REES46_Experiment\Redis_REES46_Detailed_Experiment_Plan_CN.md
- D:\Course_MISM\Nosql\Project\Redis_REES46_Experiment\Redis_REES46_Luna_Task_Breakdown_CN.md

## Global Constraints

- 实验根目录固定为 D:\Course_MISM\Nosql\Project\Redis_REES46_Experiment。
- 代码工作目录固定为 D:\Course_MISM\Nosql\Project\Redis_REES46_Experiment\rees46-redis-study。
- 原始 CSV 只读。禁止修改、移动、重命名或覆盖 dataset。
- Seed 固定为 46046；日期区间采用 [start_date, end_date)。
- 数据完整范围为 2019-10-01 至 2020-03-01。C3b、C4、D1 的 end_date_exclusive 不得晚于 2020-03-01。
- Q2 固定 k=20；同金额时 product_id 按数字升序。
- Performance TTL=300 秒；Freshness TTL=3600 秒。
- Raw、Preagg、Cache 使用同一请求序列、返回结构、计时边界和 SQLite 配置。
- Cache Miss 只调用 Preagg SQL；Cache Hit 的 Backend Queries 必须为 0。
- Redis 只删除本 Run 明确维护的 Key。禁止 FLUSHALL、FLUSHDB 和 KEYS *。
- 原 C3 的 benchmark_raw.csv、benchmark_summary.csv 和 query_workload.csv 为只读证据，禁止覆盖。
- 所有新实验使用新目录。目标输出存在时停止，不能静默覆盖。
- 保留 Redis 较慢、假设未支持、环境抖动和异常轮次的结果。
- purchase 是购买事件，不是独立订单。币种未知，不写 USD。
- 当前目录不是 Git 仓库，不要求 Commit。使用独立输出、Run ID、SHA-256 和状态记录保留版本。

## Review Focus

1. **窗口越界：** C3b、C4、D1 的 Key 必须满足 end_date_exclusive <= 2020-03-01。
2. **结果覆盖：** 任一新结果文件存在时必须停止。
3. **路径公平性：** 请求身份、顺序摘要和响应摘要必须一致。
4. **刷新无实际变化：** D1 只选择 T0 与 T1 规范响应不同的 Key，Q1/Q2 各至少 10 个。
5. **TTL 到期或误删：** D2 的 T2 必须发生在 TTL > 0 时，只 DEL 20 个受控 Key。

---

## 1. 本附录的原因

原 C3 已正确完成：

- 18 个配置 × 3 轮。
- 54,000 条正式计时请求，1,080 条预热请求。
- 0 请求错误，0 跨路径响应差异。
- 每个 Cache 组 970 Hits、30 Cold Misses、30 Backend Queries。

中期审查发现：

- 原工作负载 30 个 Key 中 5 个 Key 的 end_date_exclusive 晚于 2020-03-01。
- 影响 166/1000 个请求，其中热 Key severina 占 116 个请求。
- 三路径公平性和正确性未被破坏，但这些请求不能解释为完整覆盖 30 天数据。
- S 第一轮出现未在后两轮重复的延迟尖峰。

因此不删除原 C3，而是增加完整覆盖敏感性实验 C3b，并继续完成原计划剩余部分。

## 2. 执行顺序

| 顺序 | 任务 | 必要性 | 回答的问题 |
|---:|---|---|---|
| 0 | 前置核查 | 必须 | 原证据和环境是否完整 |
| 1 | C3b Key、正确性和工作负载 | 必须 | 修正工作负载是否有效 |
| 2 | C3b 正式矩阵 | 必须 | C3 方向是否稳健 |
| 3 | C4 7/90 天窗口 | 本附录默认执行 | Break-even 是否随窗口变化 |
| 4 | D1 刷新快照与受影响 Key | 必须 | T0/T1 是否可复算 |
| 5 | D2 TTL-only 与 Invalidation | 必须 | RQ3 Freshness |
| 6 | E1 图表与结论 | 必须 | RQ1/RQ2/RQ3 结果 |
| 7 | E2 复现与最终核查 | 必须 | 是否可以宣布完成 |

不得跳过 D1、D2、E1、E2。

## 3. 文件规划

### 新建代码

| 文件 | 职责 |
|---|---|
| src/prepare_freshness.py | 构建不可变 T0、Heldout 和 T0/T1 Truth |
| src/freshness.py | 在工作副本上执行 T0–T4 |
| src/window_benchmark.py | 运行 L/Q2 的 7/90 天 C4 |
| src/analyze_results.py | 生成论文表、图和结论 JSON |
| tests/test_prepare_freshness.py | D1 测试 |
| tests/test_freshness.py | D2 测试 |
| tests/test_window_benchmark.py | C4 测试 |
| tests/test_analyze_results.py | E1 计算测试 |

### 修改代码

| 文件 | 目的 |
|---|---|
| src/validate.py | 增加最大 end_date_exclusive 约束 |
| src/benchmark.py | 接受显式 Run ID、最大日期和受限 Query Type |
| tests/test_validate.py | 固定完整覆盖选择 |
| tests/test_benchmark.py | 固定日期拒绝和 Run ID |
| requirements.txt | 记录实际 Matplotlib 版本 |
| README.md | E2 最终复现说明 |
| Redis_REES46_Luna_Task_Breakdown_CN.md | E2 更新状态和附录链接 |

### 新结果结构

~~~text
rees46-redis-study/
├── configs/query_workload_c3b_full_coverage.csv
├── data/
│   ├── refresh_M_T0.db
│   ├── refresh_M_heldout.db
│   └── refresh_M.db
├── results/
│   ├── c3b/validation/
│   ├── c3b/formal/
│   ├── c4/window_7/
│   ├── c4/window_90/
│   ├── freshness_prepare_summary.json
│   ├── freshness_key_selection.json
│   ├── freshness_heldout_event_ids.csv
│   ├── freshness_key_event_mapping.csv
│   ├── freshness_results.csv
│   ├── freshness_summary.json
│   └── analysis/
└── figures/
~~~

---

## Task 0：前置核查

**Consumes:** A1–C3 已有数据库、代码和结果。

**Produces:** 可安全开始 C3b 的检查点。

- [x] 切换目录并确认 Python：

~~~powershell
Set-Location 'D:\Course_MISM\Nosql\Project\Redis_REES46_Experiment\rees46-redis-study'
python --version
~~~

- [x] 确认 Redis：

~~~powershell
docker exec redis-nosql-course redis-cli ping
~~~

Expected: PONG。

- [x] 运行全部现有测试：

~~~powershell
python -m unittest discover -s tests -v
~~~

- [x] 用 Python 核对原 C3：

  - benchmark_summary.csv 54 行。
  - benchmark_raw.csv 55,080 行。
  - timed 54,000，warmup 1,080。
  - errors=0，response_mismatches=0。
  - query_workload.csv 1,000 行、30 个唯一 Key。

- [x] 确认 results/c3b/formal、data/refresh_M_T0.db、data/refresh_M_heldout.db、results/freshness_results.csv 不存在。

**Acceptance Gate 0:** 测试通过，Redis PONG，原 C3 数量一致，新目标无冲突。

**Stop:** 原 C3 计数不一致、测试失败、Redis 不可用或目标来源不明。

**2026-11-24 执行记录（America/New_York）：** 已执行 Task 0 全部核查，Gate 0 未通过，Stop 已触发，未进入 Task 1。Python 3.14.3；原 C3 Summary=54、Raw=55,080（Timed=54,000、Warmup=1,080），errors=0、response_mismatches=0；Workload=1,000 行、30 个唯一 Key；四个新目标均不存在；三个原 C3 证据文件 SHA-256、大小和修改时间前后一致。Docker Linux 引擎管道不存在，Redis 未返回 PONG；全套测试 `Ran 13 tests`、`FAILED (errors=3)`，两个测试方法及一个类初始化均因本机 Redis 连接被拒绝而报错。Redis 与测试项保留未勾选，恢复后使用新 Run ID 重跑核查。详细命令、日志及哈希见 [Task 0 检查报告](rees46-redis-study/results/preflight/task0-preflight-20261124T2249328525118Z/task0_report.md)。

**2026-11-24 恢复后复核（America/New_York，当前状态）：** 按用户要求启动 Docker Desktop，再执行 `docker start redis-nosql-course` 启动现有容器；`docker exec redis-nosql-course redis-cli ping` 返回 `PONG`，Python `redis.Redis(host='127.0.0.1', port=6379).ping()` 返回 `True`。使用新 Run ID `task0-preflight-20261124T2253083578804Z` 重跑全部 Task 0 检查：现有测试 15/15 通过、0 errors、0 failures、0 skipped；原 C3 数量、零错误和零响应差异再次确认；Workload=1,000 行、30 个唯一 Key；四个新目标均不存在；原 C3 三个证据文件 SHA-256、大小、修改时间均未改变。**Gate 0 通过，本次未触发 Stop，Task 1 前置依赖满足；未执行 Task 1。** 前次失败记录永久保留；上方“未勾选”描述为前次运行时状态，当前核查项均已勾选。见 [恢复后检查报告](rees46-redis-study/results/preflight/task0-preflight-20261124T2253083578804Z/task0_report.md)。

---

## Task 1：C3b Key、正确性与工作负载

**Files:** 修改 src/validate.py、src/benchmark.py、tests/test_validate.py、tests/test_benchmark.py。生成 results/c3b/validation 和 configs/query_workload_c3b_full_coverage.csv。

**Interfaces:**

- select_validation_keys(conn, seed, count, window_days=30, max_end_date_exclusive=None) -> list[ValidationKey]
- select_validation_keys_with_preferred(..., max_end_date_exclusive=None) -> tuple[list[ValidationKey], int]
- validate.py 新增 --max-end-date-exclusive。
- benchmark.py 新增 --max-end-date-exclusive；正式模式使用 args.run_id 或自动 ID。

- [x] **先写失败测试**

新增：

- test_selection_respects_max_end_date_exclusive
- test_selection_fails_when_full_coverage_keys_are_insufficient
- test_formal_rejects_workload_beyond_max_end_date
- test_formal_uses_explicit_run_id

- [x] **确认新测试失败**

~~~powershell
python -m unittest tests.test_validate tests.test_benchmark -v
~~~

- [x] **实现最小修改**

  - 解析并验证 max_end_date_exclusive。
  - 候选 Key 先过滤 candidate.end_date <= 上限。
  - selection JSON 写入上限和规则。
  - benchmark 在打开计时循环前检查全部请求。
  - 未提供上限时保持原 C3 行为。

- [x] **运行针对性测试和全套测试**

~~~powershell
python -m unittest tests.test_validate tests.test_benchmark -v
python -m unittest discover -s tests -v
~~~

- [x] **在 S 上选择并验证 30 个 Key**

~~~powershell
python src/validate.py --database data/rees46_S.db --scale S --seed 46046 --key-count 30 --window-days 30 --max-end-date-exclusive 2020-03-01 --namespace c3b-validation-S --output results/c3b/validation/validation_results_c3b_S.csv --selection-output results/c3b/validation/validation_key_selection_c3b.json
~~~

Expected: 30 Keys；所有窗口 30 天；最大 end_date 为 2020-03-01；Q1/Q2 共 60 行全部通过。

- [x] **在 M/L 复用同一 Key**

分别运行 validate.py，使用 --preferred-selection results/c3b/validation/validation_key_selection_c3b.json，输出独立 M/L CSV。不得重新选择 Key。

Expected: M 60/60、L 60/60，0 差异，0 Redis 遗留。

- [x] **生成工作负载并运行 S Smoke**

~~~powershell
python src/benchmark.py --selection results/c3b/validation/validation_key_selection_c3b.json --workload configs/query_workload_c3b_full_coverage.csv --seed 46046 --total-workload-requests 1000 --request-count 100 --warmup-count 20 --run-id c3b-workload-smoke --raw-output results/c3b/validation/workload_smoke_raw.csv --summary-output results/c3b/validation/workload_smoke_summary.csv
~~~

- [x] **工作负载验收**

  - 1,000 行，request_id 1–1000 且唯一。
  - 30 个唯一 Key，6 个 Hot Keys。
  - 每个 100 请求块恰好 70 Hot + 30 Tail。
  - 所有窗口 30 天且 end_date_exclusive <= 2020-03-01。
  - Smoke 6 组，0 错误，0 响应差异。

**Acceptance Gate 1:** S/M/L 正确性、日期、流量设计和 Smoke 全部通过。

**Stop:** 少于 30 个 Key、响应不一致、M/L 复用失败或日期越界。

**2026-11-24 执行记录（America/New_York）：** Task 1 完成，Run ID=`task1-c3b-setup-20261124T225624947783Z`，Smoke Run ID=`c3b-workload-smoke`。已先观察新增测试失败，再实现严格日期上限、候选先过滤后 shuffle、selection 元数据、正式模式显式 Run ID、计时前完整 workload 检查及输出拒绝覆盖。针对性测试 14/14、全套 24/24 通过；独立只读审查无 Critical/Important/Minor 问题。S/M/L 各 60/60 行验证通过，M/L 均按相同顺序完整复用 S 的 30 个 Key，所有窗口 30 天；workload=1,000 行、30 个 Key、6 个 Hot Key，十个 100 请求块均严格 70 Hot + 30 Tail。S Smoke 六组共 720 行（600 Timed、120 Warmup），errors=0、response_mismatches=0，Q1/Q2 Cache 各 82 Hits、18 Misses、18 Backend Queries；所有 Hit 的 Backend Queries=0，S/M/L/Smoke Namespace 遗留均为 0。原 C3 三证据 SHA-256、大小及修改时间未变；未设日期上限时选择和 workload 内容与修改前一致。**Gate 1 通过，未触发 Stop；Task 2 依赖满足，尚未执行。**

**Expected 差异记录：** 按原有固定 Seed 选取规则，在 shuffle 前过滤 `end_date <= 2020-03-01` 后，实际最大结束日期为 **2020-02-27**，并未取到上方 Expected 预测的 2020-03-01；30 个 Key 覆盖 30 个品牌、30 个起始日期，均完整落在数据范围内。以 Global Constraints 和接口定义的 `<=` 为约束，不临时增加强制边界 Key，以免改变规定的选择规则。代价是本 workload 未包含恰好结束于最终边界的窗口；等号边界已由 Fixture 测试覆盖。

**产物和命令：** `configs/query_workload_c3b_full_coverage.csv`、`results/c3b/validation/validation_key_selection_c3b.json`、独立 M/L selection JSON、S/M/L correctness CSV、`workload_smoke_raw.csv` 和 `workload_smoke_summary.csv`。实际命令、日志、修改前后代码与 SHA-256、裁定及后续依赖见 [Task 1 完成报告](rees46-redis-study/results/task_records/task1-c3b-setup-20261124T225624947783Z/task1_completion.md)；数量验收见同目录 `task1_review.json`。Task 2 开始前仍须执行其数据库完整性等前置核查。

---

## Task 2：C3b 五轮正式矩阵

**Creates:** results/c3b/formal/benchmark_raw.csv、benchmark_summary.csv、c3b_review.json。

- [x] 检查 S/M/L integrity_check=ok、build_metadata complete=true、Redis PONG、目标 CSV 不存在。

- [x] 运行：

~~~powershell
python src/benchmark.py --formal --workload configs/query_workload_c3b_full_coverage.csv --request-count 1000 --warmup-count 20 --repeats 5 --run-id c3b-full-coverage-v1 --max-end-date-exclusive 2020-03-01 --output-dir results/c3b/formal
~~~

- [x] 数量验收：

  - Summary 90 行。
  - Raw 91,800 行，其中 Timed 90,000、Warmup 1,800。
  - 每个 Cache 组 970 Hits、30 Cold Misses、30 Backend Queries。
  - 所有组 1,000 Timed Requests。
  - workload_sequence_sha256 一致。
  - errors=0，response_mismatches=0。
  - C3b Namespace 无遗留。

- [x] 稳定性审查：

  - 按 Scale × Query × Path 报告五轮 P95 Median、Min、Max。
  - max(P95)/min(P95) > 3 标记为 unstable_local_timing，不删除。
  - Cache vs Preagg 按相同 repeat 配对计算百分比变化，再报告 Median 和范围。
  - 不用两个 Median 的比率代替配对变化。

- [x] 固定结果使用规则：

  - 论文主性能表使用 C3b。
  - 原 C3 永久保留，说明其窗口边界问题。
  - 方向一致时写“敏感性实验支持该方向”。
  - 任一方向变化时同时报告两套结果，以 C3b 为主，不选择较好结果。
  - 不声明统计显著性。

**Acceptance Gate 2:** 数量、正确性、日期、缓存状态和五轮证据完整。

**Stop:** 请求错误、响应差异、日期越界或输出不完整。性能不符合假设不是失败。

**2026-11-24 执行记录（America/New_York）：** Task 2 完成，正式 Run ID=`c3b-full-coverage-v1`，记录 Run ID=`task2-c3b-formal-20261124T233528825820Z`。前置测试 24/24 通过；S/M/L `integrity_check=ok`、build_metadata `complete=true` 且 scale 正确；Redis PONG，输出及本 Run Namespace 均无冲突。按上方原命令运行五轮，进程退出码 0；Summary=90、Raw=91,800，其中 Timed=90,000、Warmup=1,800。18 个配置各五轮，每组 1,000 条计时请求；全部 30 个 Cache 组均为 970 Hits、30 Cold Misses、30 Backend Queries，所有 Hit 的 Backend Queries=0。请求身份和顺序一致、同 Scale/Query/Key 的五轮三路径响应摘要一致；逐请求重新计算的 P50/P95 与 Summary 一致。errors=0、response_mismatches=0、warmup_errors=0；所有窗口 30 天且最大 end_date_exclusive=2020-02-27 <=2020-03-01；Namespace 遗留=0。原 C3 三证据、Task 1 workload、所核查代码/配置/测试及 S/M/L 主数据库 SHA-256、大小、修改时间前后均未变。**Gate 2 通过，未触发 Stop；Task 3 尚未执行。**

**稳定性与使用规则：** 18 个配置中 9 个满足 `max(P95)/min(P95)>3`，已标记 `unstable_local_timing`，全部轮次保留。Cache 相对同轮 Preagg 的 P95 百分比变化按五个 repeat 配对计算，负值表示更快；中位数分别为 S/Q1 +7630.10%、S/Q2 +748.48%、M/Q1 +5266.38%、M/Q2 +131.59%、L/Q1 +3397.77%、L/Q2 -39.24%。M/Q2、L/Q2 的单轮方向混合；L/Q2 配对范围 -52.99% 至 +149.86%，不可将中位数解释为每轮均改善。六个组合的配对中位数方向均与原 C3 一致，描述性敏感性实验支持相应中位数方向；不声明统计显著性。完整 18 组 P95 Median/Min/Max、五轮配对明细、原 C3 对照与固定结果使用规则见 `results/c3b/formal/c3b_review.json`。论文主性能表以后使用 C3b，永久保留原 C3 并解释其窗口边界问题，不合并原始行、不挑选较好结果。

**创建文件与实际命令：** `results/c3b/formal/benchmark_raw.csv`、`benchmark_summary.csv`、`c3b_review.json`。只更新本附录 Task 2 状态；未改项目实现、原始 CSV 或 First Draft。命令、测试日志、DB 完整性及哈希、运行日志和完整统计表见 [Task 2 完成报告](rees46-redis-study/results/task_records/task2-c3b-formal-20261124T233528825820Z/task2_completion.md)。Gate 2 依赖满足；后续 C4、D1、D2、E1、E2 仍待执行。

---

## Task 3：C4 L/Q2 的 7 天与 90 天窗口

**Files:** 新建 src/window_benchmark.py、tests/test_window_benchmark.py；最小修改 src/benchmark.py；生成 results/c4。

**Interfaces:**

- select_common_brands(conn, end_date_exclusive='2020-03-01', window_days=(7,90), count=30, seed=46046) -> list[str]
- build_window_workload(brands, window_days, end_date_exclusive, output_path, seed=46046, total_requests=1000) -> list[dict]
- run_window_study(database_path, workloads, redis_client, repeats=3, warmup_count=20, output_root=...) -> bool
- benchmark Round Runner 增加 query_types 参数，默认仍为 q1/q2；C4 只传 q2。

- [x] **写失败测试**

断言：

- 7 天窗口为 2020-02-23 至 2020-03-01。
- 90 天窗口为 2019-12-02 至 2020-03-01。
- 两个窗口使用相同 30 个品牌和相同顺序。
- 每个品牌在两个窗口的 Q2 都非空。
- 两份 workload 忽略日期后，request_id、key_id、traffic_class、brand、k 完全一致。
- 每个窗口恰好 9 个 Summary Rows。
- 输出存在时拒绝覆盖。

- [x] **确认失败、实现并运行全套测试**

~~~powershell
python -m unittest tests.test_window_benchmark -v
python -m unittest discover -s tests -v
~~~

品牌选择规则：

- 排除 __unknown__。
- 同时在 7 天和 90 天窗口至少有一条 purchase。
- 排序后用 Seed 46046 做确定性 shuffle。
- 取前 30 个；相同顺序决定相同 Hot/Tail 身份。

- [x] **先验证两个窗口的三路径响应**

30 品牌 × Q2 的 Raw、Preagg、Cache 规范 bytes 必须一致，正确性输出写入各自目录。

- [x] **运行 C4**

~~~powershell
python src/window_benchmark.py --database data/rees46_L.db --end-date-exclusive 2020-03-01 --windows 7 90 --brand-count 30 --seed 46046 --requests 1000 --warmup-count 20 --repeats 3 --output-root results/c4
~~~

- [x] **验收**

每个窗口：

- 9 Summary Rows。
- 9,180 Raw Rows，其中 9,000 Timed、180 Warmup。
- errors=0，response_mismatches=0。
- Cache 每轮 970 Hits、30 Cold Misses、30 Backend Queries。
- 三路径请求顺序一致；两个窗口品牌与流量顺序一致。
- 结果单独保存，不并入 C3b CSV。

**Acceptance Gate 3:** 7/90 天结果完整、同品牌、日期真实且可追溯。

**Stop:** 公共品牌不足 30、响应差异、日期错误或输出混入 C3b。

**2026-11-24 执行记录（America/New_York）：** Task 3 完成，C4 Run ID=`c4-98a1f5ff2dec4677bdeffb3f89f910e0`，记录 Run ID=`task3-c4-window-20261124T234956274530Z`。新增 `src/window_benchmark.py`、`tests/test_window_benchmark.py`；`src/benchmark.py` 仅为 Round Runner 增加 `query_types` 参数和校验，默认仍为 Q1/Q2，C4 限为 Q2。已先观察测试失败，再实现并通过针对性 8/8、全套 32/32 测试。独立只读审查无 Critical/Important 问题；一项非阻塞改进为将 Seed 对品牌选择及顺序的影响固定到更强的回归测试中，已记录，当前实现正确。

**品牌、日期与正确性：** 实测共同候选品牌 204 个，独立核对“排序后 Seed 46046 shuffle 取前 30 个”及顺序；两个窗口使用同一组 30 个已知品牌，k=20、TTL=300、6 个 Hot Keys，1,000 条 workload 的每百条均严格 70 Hot + 30 Tail。7 天窗口为 `[2020-02-23,2020-03-01)`，90 天窗口为 `[2019-12-02,2020-03-01)`。两个窗口均先完成 30/30 个 Q2 Raw/Preagg/Cache 规范 bytes 正确性验证，之后才开始任何正式计时；两份 workload 忽略日期后的所有请求身份和流量顺序完全一致。

**数量验收：** 每窗口三轮 × 三路径，Summary=9、Raw=9,180（Timed=9,000、Warmup=180）；两窗口合计 Summary=18、Raw=18,360。errors=0、response_mismatches=0；每个 Cache repeat 均为 970 Hits、30 Cold Misses、30 Backend Queries，所有 Hit 的 Backend Queries=0；逐请求响应摘要与验证真值一致，Raw 重新计算的 P50/P95 与 Summary 一致。Namespace 遗留=0。原 C3、C3b、原 workload 和 L 主数据库 SHA-256、大小及修改时间均未变。**Gate 3 通过，未触发 Stop；Task 4 尚未执行。**

**描述性结果（L-only、Q2-only、supplemental）：** 7 天 Raw/Preagg/Cache 的三轮 P95 Median 分别为 1.018170 / 0.626565 / 1.299500 ms；90 天分别为 25.030350 / 4.228725 / 1.669170 ms。各轮结果及范围均保留，不与 C3b 合并、不挑选最快轮次、不声明统计显著性；窗口解释和图表留待 E1。

**文件与命令：** `results/c4/common_brands.json`、`study_summary.json`、`c4_review.json`，以及 `window_7`/`window_90` 各自的 `query_workload.csv`、`validation_results.csv`、`benchmark_raw.csv` 和 `benchmark_summary.csv`。实际执行上方 C4 命令，参数未改变；源码快照、SHA-256、测试和运行日志、审查记录及完整验收见 [Task 3 完成报告](rees46-redis-study/results/task_records/task3-c4-window-20261124T234956274530Z/task3_completion.md)。未改 First Draft。Gate 3 依赖满足，D1 仍需检查至少 4 GB 可用空间及新快照目标无冲突。

---

## Task 4：D1 M 的 T0、Heldout 和受影响 Key

**Files:** 新建 src/prepare_freshness.py、tests/test_prepare_freshness.py、data/refresh_M_T0.db、data/refresh_M_heldout.db，以及四个 freshness_prepare 结果文件。

**Interfaces:**

- is_heldout_purchase(source_file: str, source_row_number: int, seed=46046, fraction=0.10) -> bool
- create_freshness_snapshot(source_db, t0_db, heldout_db, config, seed=46046, heldout_fraction=0.10) -> dict
- select_affected_keys(t0_db, t1_db, heldout_db, seed=46046, q1_count=10, q2_count=10, window_days=30, k=20, max_end_date_exclusive='2020-03-01') -> list[dict]
- T1 Truth 来自只读 data/rees46_M.db。

- [x] **写失败测试**

Fixture 要覆盖：

- 确定性 Heldout。
- Q1 响应改变。
- Q2 Top-20 响应改变。
- 有 Heldout 但 Top-20 规范响应不变的候选必须被跳过。
- T0 与 Heldout source identity 不相交。
- T0 + Heldout purchase 数等于 T1。
- 输出存在时拒绝覆盖。

- [x] **确认失败**

~~~powershell
python -m unittest tests.test_prepare_freshness -v
~~~

- [x] **实现 Heldout**

Hash identity 固定为：

~~~text
seed + NUL + freshness + NUL + source_file + NUL + source_row_number
~~~

使用 SHA-256 阈值选择约 10% purchase。所有非 purchase 保留在 T0。

要求：

- 不修改 rees46_M.db。
- T0 和 Heldout 为独立数据库。
- Heldout 列与 events_raw 相同。
- 从 T0 移除 Heldout 后重建两张 Daily Aggregation。
- 写入 freshness_state=T0、Seed、比例和 complete=true。
- 执行 ANALYZE、integrity_check。

- [x] **选择 Key**

候选必须：

- 非 __unknown__，完整 30 天，T0 非空。
- Q1 10 个，T0/T1 规范 bytes 不同。
- Q2 10 个，Top-20 规范 bytes 不同。
- 优先最大化不同品牌和 start_date。

每个 Key 保存 key_id、query_type、brand、日期、k、T0/T1 JSON 与 SHA-256、受影响 Heldout 数和 source identity 映射。

- [x] **运行测试和 D1**

~~~powershell
python -m unittest tests.test_prepare_freshness -v
python src/prepare_freshness.py --source-database data/rees46_M.db --t0-database data/refresh_M_T0.db --heldout-database data/refresh_M_heldout.db --config configs/experiment.yaml --seed 46046 --heldout-fraction 0.10 --q1-count 10 --q2-count 10 --window-days 30 --max-end-date-exclusive 2020-03-01 --summary-output results/freshness_prepare_summary.json --selection-output results/freshness_key_selection.json --heldout-id-output results/freshness_heldout_event_ids.csv --mapping-output results/freshness_key_event_mapping.csv
~~~

- [x] **验收**

  - 两个新 DB integrity_check=ok。
  - Heldout purchase 比例 9.5%–10.5%。
  - T0 purchase + Heldout purchase = 310,975。
  - T0/Heldout source identity 交集为 0；Heldout 全部存在于 M。
  - Q1 10、Q2 10，共至少 20。
  - 每个 Key 的 T0/T1 SHA-256 不同且可重新查询。
  - 映射 source identity 确实落入对应品牌/日期。

**Acceptance Gate 4:** 20 个 Key 的 T0/T1、Heldout 来源和拆分可复算。

**Stop:** 计数不守恒、T0/T1 未改变、Q2 只后台改变但 Top-20 不变、主 M 被修改。

**2026-11-24 执行记录（America/New_York）：** Task 4 完成，Run ID=`task4-d1-prepare-20261125T000714326985Z`（Run ID 使用 UTC 时间，用户日期仍为 2026-11-24）。新增 `src/prepare_freshness.py`、`tests/test_prepare_freshness.py`；已先观察七项新增测试失败，再实现并通过针对性 7/7、全套 39/39。独立只读代码审查无 Critical/Important 问题。执行前空闲空间 211,019,317,248 bytes，满足至少 4 GB；六个 D1 目标及 DB sidecar 均无冲突。按上方命令生成独立 T0/Heldout，不修改原 M。

**拆分和完整性：** 原 M 4,998,564 行、310,975 条 purchase；T0 4,967,526 行、279,937 条 purchase；Heldout 31,038 行且全部为 purchase，比例 **9.980867%**。T0 purchase + Heldout purchase = 310,975，金额也精确守恒；原 4,687,589 条非 purchase 全保留在 T0。两份最终新 DB 均独立复查 `integrity_check=ok`，events_raw schema 与 M 一致；T0/Heldout 来源身份交集=0，全部原始 payload 均与 M 一致，二者并集精确构成 M。对原 M 每条 purchase 独立重算指定 freshness-domain SHA-256，精确选中集合与 Heldout DB/ID CSV 完全一致。T0 两张 Daily Aggregation 均与 Raw count/value 一致，并已 ANALYZE。

**Key 与映射：** Q1=10、Q2=10，共 20 个 Key，覆盖 20 个品牌、20 个起始日期；均为已知品牌、完整 30 天、T0 非空且 `end_date_exclusive<=2020-03-01`。全部 20 个 Key 的 T0/T1 Raw 与 Preagg SQL 真值、规范 JSON 和 SHA-256 已独立复算且两时点响应不同；Q2 均为实际 Top-20 响应改变，不接纳仅后台改变的候选。863 行映射均精确匹配对应品牌和窗口内的真实 Heldout source identity。原 M、C3、C3b、C4、workload 和受保护代码/配置的 SHA-256、大小及修改时间均未变。**Gate 4 通过，未触发 Stop；Task 5 尚未执行，refresh_M.db 与 freshness_results.csv 不存在。**

**审查与核查记录：** 一项非阻塞 Minor 暂留：Heldout 的 `complete=true` 写入早于 ANALYZE/integrity_check，异常时可能留下过早完成标记；成功运行不受影响，本轮已独立核对两个最终 DB 的完整性、数据、哈希和真值，后续必须以完整 Gate 4 为依据而非单看 metadata。独立验收脚本首轮因遗漏 sqlite3 导入在打开 DB 前报错，已保留失败记录并修复后完整重跑验收；未重跑 D1 实验或改动正式产物。

**文件与命令：** `data/refresh_M_T0.db`、`data/refresh_M_heldout.db`、`results/freshness_prepare_summary.json`、`freshness_key_selection.json`、`freshness_heldout_event_ids.csv`、`freshness_key_event_mapping.csv`。实际命令、测试与执行日志、来源及真值复算、审查、源码快照和哈希见 [Task 4 完成报告](rees46-redis-study/results/task_records/task4-d1-prepare-20261125T000714326985Z/task4_completion.md)。未修改 First Draft。Task 5 应从不可变 T0 创建新的工作副本，不能修改 T0/Heldout 或主 M。

---

## Task 5：D2 TTL-only 与精确 Invalidation

**Files:** 新建 src/freshness.py、tests/test_freshness.py；生成 data/refresh_M.db、results/freshness_results.csv、freshness_summary.json。

**Interfaces:**

- copy_t0_to_working(t0_db, working_db) -> None
- apply_heldout_transaction(working_db, heldout_db) -> dict
- execute_freshness_protocol(working_db, selection, redis_client, namespace, ttl_seconds=3600) -> tuple[list[dict], dict]

- [x] **写失败测试**

覆盖：

- T0 首次 Miss，第二次 Hit。
- T1 Commit 后，未 DEL 的 T2 仍 Hit 且等于 T0。
- T2 TTL > 0。
- 精确 DEL 数等于受控 Key 数。
- T4 首次 Miss、Backend=1、等于 T1；第二次 Hit、Backend=0。
- 非本 Namespace 哨兵 Key 保留。
- Cleanup 后本 Namespace 无遗留。
- Working DB 存在时拒绝覆盖。

- [x] **确认失败**

~~~powershell
python -m unittest tests.test_freshness -v
~~~

- [x] **实现单事务 Refresh**

顺序固定：

1. BEGIN IMMEDIATE。
2. 插入 Heldout 到 events_raw。
3. 用 Heldout 分组结果 UPSERT daily_brand_metrics。
4. UPSERT daily_brand_product_metrics。
5. 核对 Raw 与两张聚合表 count/value。
6. 写 freshness_state=T1。
7. COMMIT；异常时 ROLLBACK。

- [x] **实现 T0–T4**

  - T0a：20 个 Miss，响应等于 T0 Truth。
  - T0b：20 个 Hit。
  - T1：执行 Refresh 和 Commit。
  - T2：不 DEL，立即读取并记录 TTL、Hit/Miss、响应。
  - T3：用 build_cache_key 计算精确 Key，记录 DEL 数和耗时。
  - T4a：重新读取并记录 Miss、Backend、T1 正确性。
  - T4b：再读一次确认 Hit 和 T1。
  - Cleanup：只删除受控 Key；SCAN 只用于确认 Namespace 遗留。

每阶段使用新的 CacheAsideService，避免 SQLite 连接状态影响观察。

- [x] **CSV 每 Key 至少包含**

run_id、key_id、query_type、brand、日期、k、cache_key、ttl、T0/T1 JSON 与 SHA、T0 首/二次 Hit、T2 TTL/Hit/Backend/SHA/Truth 比较、deleted、invalidation_time_ms、T4 Hit/Backend/SHA/Truth 比较、stale_before、stale_after、affected_key_count、deleted_keys_total、repopulation_miss_count_total。

- [x] **运行测试和 D2**

~~~powershell
python -m unittest tests.test_freshness -v
python src/freshness.py --t0-database data/refresh_M_T0.db --working-database data/refresh_M.db --heldout-database data/refresh_M_heldout.db --selection results/freshness_key_selection.json --config configs/experiment.yaml --namespace d2-freshness-v1 --run-id d2-freshness-v1 --output results/freshness_results.csv --summary-output results/freshness_summary.json
~~~

- [x] **验收**

预期：

- affected_key_count=20。
- T0 首次 Miss=20，第二次 Hit=20。
- T2 TTL 全部 >0，stale_before=20。
- deleted_keys=20。
- T4 Repopulation Miss=20。
- stale_after=0，T4 与 T1 正确率 100%。
- 哨兵 Key 保留，Cleanup 后 Namespace 遗留 0。
- refresh_M.db T1 totals 与 rees46_M.db 一致。

TTL 在 T2 前到期时，保留日志并标记 invalid_ttl_expired，使用新 Run ID 重跑。TTL 有效但结果不同则保留并诊断，不改写。

**Acceptance Gate 5:** 每个 Key 都有 T0、T1、TTL-only、DEL 和回填证据。

**Stop:** 事务不完整、TTL 到期、删除数不符、真值不可复算或误删其他 Key。

**2026-11-24 执行记录（America/New_York）：** Task 5 完成，Run ID/Namespace=`d2-freshness-v1`，记录 Run ID=`task5-d2-freshness-20261125T002054657865Z`（记录目录使用 UTC）。新增 `src/freshness.py`、`tests/test_freshness.py`，未修改既有实现。先观察七个新增测试失败，再实现并通过针对性 7/7、全套 46/46；真实 SQLite 触发器验证产品聚合失败时 Raw、品牌聚合和状态整笔回滚，SQL trace 验证单次 BEGIN IMMEDIATE/COMMIT。另验证 TTL 到期停止、占用 Namespace 不被误清理、新工作 DB/结果/sidecar 拒绝覆盖。独立只读审查无 Critical/Important 问题。

**真实 T0–T4：** 从不可变 T0 创建独立 `refresh_M.db`。20 个 Key 的 T0a 均 Miss（Backend=20）且等于 T0 Truth，T0b 均 Hit（Backend=0）。T1 在单事务中插入 31,038 条 Heldout，更新两张 Daily Aggregation，核对 Raw/聚合 count/value，写 T1 状态并 COMMIT。未 DEL 的 T2 全部仍 Hit（Backend=0）、等于 T0 且不同于 T1；20 个 Key 的 TTL 均为 **3,580 秒**，stale_before=20。T3 删除前 TTL 全部 >0，按精确 cache_key DEL **20** 个受控 Key。T4a 为 20 Miss（Backend=20）且全部等于 T1，T4b 为 20 Hit（Backend=0）且仍等于 T1；stale_after=0，T1 正确率 100%。每个缓存读取阶段均使用新的 CacheAsideService。

**独立验收和保留：** CSV 共 20 行，保存每 Key 的身份、TTL、T0/T1 JSON 与 SHA、T0/T2/T4 Hit/Backend/响应比较、DEL、耗时、阶段时点及全局计数。全部字段和 20 个 Key 的 Raw SQL 真值已独立复核。工作 DB `integrity_check=ok`、freshness_state=T1；Raw 4,998,564 行、daily_brand_metrics 15,346 行、daily_brand_product_metrics 247,625 行，均与原 M 完整逐行 payload/聚合值一致；purchase=310,975、value_cents=153,920,206。原 M、不可变 T0/Heldout、D1 结果、C3/C3b/C4、workload 和受保护源码/配置的 SHA-256、大小、修改时间未变。受控 Namespace Cleanup 遗留=0；命名空间外本 Run 自建哨兵在 T3、Cleanup 及独立验收时均保持原值。验收后仅移除该明确自有哨兵 1 个，单独记录为控制 Fixture 清理，不计入 T3 的 20 个 DEL。**Gate 5 通过，未触发 Stop；Task 6 尚未执行。**

**审查与接口裁定：** 非阻塞 Minor 暂留：若 Key 恰在 TTL 快照与 GET/DEL 之间到期，当前会以 unexpected_t2_state/invalid_deleted_count 停止，而未细分为 invalid_ttl_expired；这些运行均不能通过。本次 T2/T3 TTL 均远大于 0，不受影响。协议保留原前五个位置参数，新增显式 heldout_database 关键字提供刷新输入；Run ID/config/sentinel 为可选关键字。哨兵以独立 Namespace、有界 TTL 留到验收后再精确清理。实验仅为 controlled serial，不声明 concurrent consistency 或生产因果外推。

**文件和命令：** `data/refresh_M.db`、`results/freshness_results.csv`、`results/freshness_summary.json`；执行上方 D2 原命令，TTL 从配置取 3600。测试、运行日志、源码快照、全部哈希、哨兵核查、完整表相等证明和实际命令见 [Task 5 完成报告](rees46-redis-study/results/task_records/task5-d2-freshness-20261125T002054657865Z/task5_completion.md)。未改 First Draft、未执行 E1。Gate 5 依赖满足，Task 6 图表与结论待执行。

---

## Task 6：E1 图表、表格与结论

**Files:** 新建 src/analyze_results.py、tests/test_analyze_results.py；必要时修改 requirements.txt；生成 results/analysis 和 figures。

**Interfaces:**

- summarize_round_p95(summary_df) -> DataFrame
- paired_latency_change(summary_df, baseline_path='preagg', comparison_path='cache') -> DataFrame
- summarize_backend(summary_df) -> DataFrame
- summarize_freshness(freshness_df) -> DataFrame
- generate_figures(tables, output_dir) -> list[Path]

- [x] **写失败测试**

断言：

- 使用 Round-level P95 的 Median/Min/Max。
- Cache vs Preagg 按同一 Repeat 配对后取 Median。
- 不用平均公式推导 P95。
- 不混入 Warmup。
- errors/mismatches 非 0 时拒绝正式图。
- Freshness 分母是 affected Key。
- 输出存在时拒绝覆盖。

- [x] **安装绘图库并固定实际版本**

~~~powershell
python -m pip install 'matplotlib>=3.10'
python -c "import matplotlib; print(matplotlib.__version__)"
~~~

将实际兼容 Python 3.14 的精确版本写入 requirements.txt。

- [x] **实现分析口径**

主性能：

- 使用 C3b 五轮。
- 报告 Scale × Query × Path 的 P50/P95 Round Median 和 Min–Max。
- Cache vs Preagg 使用配对 Repeat。
- Backend Reduction = 1 - BackendCalls_cache / TotalRequests。
- 分开报告 Hit P95 和 Miss P95。

敏感性：

- 原 C3 与 C3b 只比较方向和范围，不合并 Raw Rows。

C4：

- 7 天与 90 天分别报告三轮 P95 Median/Range，标注 L-only、Q2-only、supplemental。

Freshness：

- TTL-only Stale Rate = stale_before / affected_key_count。
- Post-invalidation Correctness = 1 - stale_after / affected_key_count。
- 标注 controlled serial，不写 concurrent consistency。

- [x] **运行**

~~~powershell
python -m unittest tests.test_analyze_results -v
python src/analyze_results.py --c3-original results/benchmark_summary.csv --c3b results/c3b/formal/benchmark_summary.csv --c4-root results/c4 --freshness results/freshness_results.csv --output-dir results/analysis --figure-dir figures
~~~

- [x] **必须生成**

- main_p95_table.csv
- c3_vs_c3b_sensitivity.csv
- c4_window_table.csv
- cache_backend_table.csv
- freshness_table.csv
- claims_evidence_map.csv
- analysis_summary.json
- figures/p95_by_scale_query.svg
- figures/q2_window_p95.svg
- figures/freshness_correctness.svg

- [x] **结论边界**

analysis_summary.json 明确哪些组合中 Cache 比 Preagg 快/慢、Backend 降低是否伴随 Latency 改善、Q1 Preagg 是否已足够快、L/Q2 是否出现 Break-even、C4 是否支持窗口解释、TTL-only 与 DEL 的差异，以及单机/串行/合成热度/五个月限制。

禁止使用 UCI 数字、把 97% Hit Rate 解释为真实流量、把 purchase 写成订单、隐藏负面结果、声称统计显著性或生产因果外推。

**Acceptance Gate 6:** 每个数字可回溯到真实 CSV，计算测试通过。

**2026-11-24 执行记录（America/New_York）：** Task 6 完成，分析 Run ID=`e1-707d22988e2e4a87a6b99fbef05271c9`，记录 Run ID=`task6-e1-analysis-20261125T021914148994Z`（目录时间为 UTC）。新增 `src/analyze_results.py`、`tests/test_analyze_results.py`；`requirements.txt` 仅追加实际兼容 Python 3.14.3 的 `matplotlib==3.11.2`。初次安装因本地 HTTP(S) 代理 127.0.0.1:9674 不可用失败；仅本次安装子进程绕过代理，从官方 PyPI 成功安装，未改全局代理/索引配置，失败与成功日志均保留。

**测试与审查：** 已先观察新增计算测试失败，再实现。独立审查发现两项 Important：预热错误可能在过滤时被忽略、部分证据单位/来源/运算描述不精确；均以新增失败测试复现，再修复并通过针对性 **12/12**、全套 **58/58** 测试。预热仍不参与延迟计算，但全部输入失败标志先检查；每条数字证据都显式记录源文件与 SHA、行筛选、源列、运算、参数和单位。新增数据变化测试确认结论不写死为既定方向。

**产物与可回溯性：** `results/analysis/main_p95_table.csv`=18 行；`c3_vs_c3b_sensitivity.csv`=6 行；`c4_window_table.csv`=6 行；`cache_backend_table.csv`=6 行；`freshness_table.csv`=1 行；`claims_evidence_map.csv`=702 行；并生成 `analysis_summary.json`。独立验收未调用分析实现，而是重新解释全部 **702** 条源证据配方，覆盖五张数值表的 **697** 个数值/布尔单元格及五项输入行数，全部与源 CSV 和输出单元格一致。主表使用 C3b 五轮，P50/P95 各轮 Median/Min/Max；百分比变化按相同 repeat 配对；Hit/Miss P95 单独报告；Freshness 分母为唯一受影响 Key，不累加重复的 affected_key_count 或全局耗时。

**图形验收：** `figures/p95_by_scale_query.svg`、`q2_window_p95.svg`、`freshness_correctness.svg` 三张正式图均已生成；按 academic-plotting 数据图规范额外导出同图 PDF 和 300DPI PNG（共九个导出文件），未新增实验因子。三张 PNG 已逐一视觉检查，SVG 可解析、PDF 有效，标签/图例/范围线无实质遮挡或裁切。性能图展示各路径轮次中位数与完整 Min–Max，明确不是置信区间；C4 标为 L-only/Q2-only/supplemental，Freshness 标为 controlled serial。

**结论与边界：** 所有 Cache 组 Backend 降低 97%，但按同轮 P95 百分比变化中位数，仅 L/Q2 改善（-39.240237%），其余五个 Scale×Query 组合更慢；Backend Reduction 不等于 Latency 改善。9/18 个 C3b 配置的轮间 P95 Max/Min>3，全部轮次保留。L/Q2 配对范围 -52.986352% 至 +149.858606%，方向混合，不能称每轮改善；其 Cache 路径 P95 中位数 4.838270ms 高于 Preagg 的 4.409670ms，这是不同估计量，图中边际中位数与表中配对变化同时保留。Q1 Preagg 本地 P95 中位数约 0.161–0.163ms，三规模 Cache 均按配对中位数更慢；未给业务 SLO，不宣称通用“足够快”。C4 7 天 Cache 较慢、90 天更快，支持本机 L/Q2 的窗口/SQL 成本解释，不给通用阈值或生产因果。原 C3 与 C3b 六组配对中位数方向均一致，分别报告方向与范围、不合并 Raw 行，保留原窗口边界说明。D2 TTL-only Stale Rate=100%，失效后 Correctness=100%，仅限受控串行20个受影响Key。JSON 明确单机、串行、合成热度、五个月、purchase非独立订单、币种未知、无统计显著性或并发一致性/生产外推的限制。

**暂留 Minor 与状态：** 通用汇总器对缺失/非有限 Hit/Miss P95 的拒绝可加强；通用 CLI 对嵌套输出目录的拒绝可加强。本次所有 Cache 组件百分位完整有限，指定输出目录分离且初始不存在，预检已确认，不影响真实结果。原数据、数据库、D1/D2、C3/C3b/C4 和 workload 的 SHA-256、大小及修改时间均未变。**Gate 6 通过，未触发 Stop；Task 7 尚未执行，First Draft 未修改。** 完整命令、统计与证据复算、源码快照、哈希及视觉记录见 [Task 6 完成报告](rees46-redis-study/results/task_records/task6-e1-analysis-20261125T021914148994Z/task6_completion.md)。

---

## Task 7：E2 复现、最终核查与论文交接

**Files:** 修改 README.md、Redis_REES46_Luna_Task_Breakdown_CN.md 和本附录执行记录。First Draft 只在 Gate 0–7 全通过后修改。

- [x] **README 写明**

  1. 环境与 Redis 检查。
  2. A1–C3 已有产物。
  3. C3b Key、Smoke、五轮命令。
  4. C4 命令。
  5. D1/D2 命令。
  6. E1 命令。
  7. 每步输入、输出、参数和磁盘要求。
  8. 原 C3 与 C3b 的关系。
  9. 已知限制和禁止解释。

- [x] **更新任务清单**

保留 A1–C3 状态，增加本附录链接；只写实际 Run ID、文件和数量；未完成项不能预写成功。

- [x] **RQ 映射**

| RQ | 证据 | 论文位置 |
|---|---|---|
| RQ1 | C3b 三路径 P50/P95 | Methodology, Results, Discussion |
| RQ2 | C3b Scale/Query + C4 | Results, Discussion |
| RQ3 | D2 TTL-only/Invalidation | Results, Freshness, Limitations |

- [x] **最终测试和数量核查**

~~~powershell
python -m unittest discover -s tests -v
~~~

再检查：

- C3b Summary=90，Raw=91,800。
- C4 每窗口 Summary=9，Raw=9,180。
- Freshness 至少 20 Rows。
- 正式结果 errors=0、mismatches=0。
- 图、表、JSON 存在且非空。
- Redis 实验 Namespace 无遗留。
- S/M/L/Refresh DB integrity_check=ok。

- [x] **论文交接**

只在全部 Gate 通过后修改 D:\Course_MISM\Nosql\Project\Redis_Cache_Aside_Cosmetics_First_Draft_CN_v3.md：

- Dataset 使用 REES46 真实计数。
- Methodology 使用 C3b、C4、D2。
- Results 只引用 analysis 已核验数字。
- Discussion 解释 Preaggregation、Redis Overhead、Break-even、Backend Reduction。
- Freshness 使用 D2，不使用旧 UCI Freshness。
- Limitations 写明单机、合成热度、受控串行、五个月范围。

**Task 7 执行结果（2026-11-24，America/New_York）：** E2 完成，Gate 0–7 全部通过，未触发 Stop。Run/记录目录为 `task7-e2-final-20261125T025641945858Z`。最终测试 **58/58**；C3b Summary90/Raw91,800；C4 两窗口各 Summary9/Raw9,180；Freshness20行；正式结果 errors/mismatches=0；图表与JSON非空；165个已知 Redis 实验模式无遗留；S/M/L、Refresh、T0/Heldout 六库 `integrity_check=ok`，Raw/日级聚合计数与金额一致。旧实现、配置、数据库及全部既有结果的 SHA-256、大小、修改时间未变。

**复现与论文交接：** README 已补全环境、输入、重跑隔离、Audit→Benchmark→Freshness→E1顺序、24条CLI命令、参数、输出、磁盘和RQ1–RQ3映射；Luna清单保留A1–C3历史并补充所有实际阶段状态。先写入 Gate7 验收凭据，再修改指定 First Draft。正文采用 REES46 实测表和三图，区分配对变化与路径中位数，移除旧UCI结果和待办说明。按用户本轮要求，原Task7中拟置于正文的 Limitations/防护语句集中到 [Research Guardrails](Redis_REES46_Research_Guardrails_CN.md)；方法事实、统计定义和实测波动保留在正文。引用由官方原始页面核对；Kaggle正文不可读的访问情况在独立说明和引用记录中披露。没有重跑性能或刷新实验。

**核查细节：** 本轮审计脚本最初将数值型stale标记按布尔字符串解析，已修正检查器后通过；CLI检查器正则最初漏掉选项中的数字，已修正，不涉及实验实现；文稿检查移除了残留防护表述。只读文档核查的三项表述建议及实际Smoke路径补充已落实。详见 [Task7完成报告](rees46-redis-study/results/task_records/task7-e2-final-20261125T025641945858Z/task7_completion.md)、同目录技术验收/交接凭据/最终清单。

**Acceptance Gate 7:** README 可复现，状态真实，测试通过，RQ1–RQ3 都有文件证据。

---

## 4. Luna 执行规则

每次只执行一个 Task。完成后必须报告：

1. 修改/创建文件。
2. 实际运行命令。
3. 测试结果。
4. 关键计数。
5. Gate 是否通过。
6. 是否触发 Stop。
7. 下一 Task 依赖是否满足。

禁止一次执行 Task 1–7。

## 5. 结果标签

| 标签 | 定义 |
|---|---|
| Confirmatory | 原计划预先定义的 C3、C4、D1、D2 |
| Corrected sensitivity | C3b，修正完整日期覆盖 |
| Diagnostic | C3b 五轮对首轮尖峰的观察 |
| Exploratory | 原计划未定义的额外分析 |

## 6. “实验全部完成”的定义

- [x] 原 C3 完整。
- [x] C3b 五轮通过。
- [x] C4 7/90 天通过；若资源原因跳过，必须明确记录。本附录默认执行。
- [x] D1 至少 20 个 T0/T1 Key 通过。
- [x] D2 TTL-only 与 Invalidation 通过。
- [x] E1 图表和结论可回溯。
- [x] E2 README、状态、RQ 映射和测试通过。
- [x] First Draft 不把 UCI Pilot 数字作为 REES46 结果。

## 7. 禁止临时新增

除非另写预注册附录，不增加 TTL 因子矩阵、并发、Redis Cluster、BigQuery、人工 sleep，也不删除合理索引或只保留最快轮次。

## 8. 失败处理

- 代码/正确性失败：修复当前 Task 后从测试重新开始。
- 性能不符合假设：保留并继续。
- C3b 与 C3 方向不同：两者都报告，以 C3b 为主。
- C4 合格品牌不足 30：报告实际可用数；少于 20 时停止审查。
- D1 Q2 改变 Key 不足：扩大候选扫描，不降低 T0/T1 响应必须不同的条件。
- D2 TTL 到期：标为 invalid_ttl_expired，保留日志，用新 Run ID 重跑。
- 磁盘不足：报告精确缺口，禁止删除原 C3 或 S/M/L。

## 9. 资源

- C3b CSV 约为原 C3 的 5/3。
- C4 合计约 18,360 Raw Rows。
- D1 新增接近 M 大小的 T0 DB 和较小 Heldout DB。
- D2 再复制一个 M 工作 DB。
- D1 前至少保留 4 GB 可用空间，并记录实际值。

## 10. 不预写的研究问题

- Preaggregation 是否已让简单查询足够快。
- Redis 固定开销何时被 SQL 节省抵消。
- Backend Calls 大幅下降是否伴随 Latency 改善。
- 7 到 90 天是否改变 Break-even。
- TTL-only 是否在刷新后保留旧值。
- 精确 Invalidation 是否恢复 T1。

结论只能由 E1 的真实 CSV 产生。

## 11. 最终主文件

1. results/c3b/formal/benchmark_summary.csv
2. results/c3b/formal/benchmark_raw.csv
3. results/c4/window_7/benchmark_summary.csv
4. results/c4/window_90/benchmark_summary.csv
5. results/freshness_results.csv
6. results/analysis/analysis_summary.json

原 C3 两个 CSV 永久保留。

## 12. 执行记录

| Task | 状态 | Run ID | 关键输出 | 验收 | 日期 |
|---|---|---|---|---|---|
| 0 前置核查 | 已完成（Docker/Redis 恢复后复核） | task0-preflight-20261124T2253083578804Z | [恢复后检查报告](rees46-redis-study/results/preflight/task0-preflight-20261124T2253083578804Z/task0_report.md)、同目录 JSON/日志；前次失败记录保留 | Gate 0 通过；PONG；测试 15/15；C3 数量正确；目标无冲突；本次无 Stop | 2026-11-24 |
| 1 C3b Key/Workload | 已完成 | task1-c3b-setup-20261124T225624947783Z；c3b-workload-smoke | [完成报告](rees46-redis-study/results/task_records/task1-c3b-setup-20261124T225624947783Z/task1_completion.md)、results/c3b/validation、configs/query_workload_c3b_full_coverage.csv | Gate 1 通过；测试 24/24；S/M/L 各 60/60；Smoke 六组零错误/差异；无 Stop | 2026-11-24 |
| 2 C3b Formal | 已完成 | c3b-full-coverage-v1 | results/c3b/formal 三文件；[完成报告](rees46-redis-study/results/task_records/task2-c3b-formal-20261124T233528825820Z/task2_completion.md) | Gate 2 通过；Summary90/Raw91,800；零错误/差异；9 配置抖动标记已保留；无 Stop | 2026-11-24 |
| 3 C4 Window | 已完成 | c4-98a1f5ff2dec4677bdeffb3f89f910e0 | results/c4 两窗口结果；[完成报告](rees46-redis-study/results/task_records/task3-c4-window-20261124T234956274530Z/task3_completion.md) | Gate 3 通过；测试32/32；每窗口正确性30/30、Summary9/Raw9,180；零错误/差异；无 Stop | 2026-11-24 |
| 4 D1 Snapshot | 已完成 | task4-d1-prepare-20261125T000714326985Z | T0/Heldout 两DB、四结果文件；[完成报告](rees46-redis-study/results/task_records/task4-d1-prepare-20261125T000714326985Z/task4_completion.md) | Gate 4 通过；测试39/39；purchase279,937+31,038=310,975；20变更Key、863映射；无 Stop | 2026-11-24 |
| 5 D2 Freshness | 已完成 | d2-freshness-v1 | refresh_M.db、freshness_results.csv、freshness_summary.json；[完成报告](rees46-redis-study/results/task_records/task5-d2-freshness-20261125T002054657865Z/task5_completion.md) | Gate 5 通过；测试46/46；stale20→0、DEL20、回填20；T2 TTL3580；无 Stop | 2026-11-24 |
| 6 E1 Analysis | 已完成 | e1-707d22988e2e4a87a6b99fbef05271c9 | results/analysis 六CSV+JSON、figures 三图；[完成报告](rees46-redis-study/results/task_records/task6-e1-analysis-20261125T021914148994Z/task6_completion.md) | Gate 6 通过；测试58/58；702证据覆盖697单元格；三图已核验；无 Stop | 2026-11-24 |
| 7 E2 Final Check | 已完成 | task7-e2-final-20261125T025641945858Z | README、Luna状态、Guardrails、First Draft；[完成报告](rees46-redis-study/results/task_records/task7-e2-final-20261125T025641945858Z/task7_completion.md) | Gate7通过；58/58测试；六库完整；全部数量正确；无遗留；论文已交接；无Stop | 2026-11-24 |

