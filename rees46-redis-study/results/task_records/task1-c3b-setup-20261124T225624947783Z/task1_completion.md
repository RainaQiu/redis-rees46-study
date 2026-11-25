# Task 1 完成报告

日期：2026-11-24（America/New_York）
Run ID：`task1-c3b-setup-20261124T225624947783Z`；Smoke Run ID：`c3b-workload-smoke`。

## 结果

**Gate 1 通过；本次未触发 Stop；Task 2 尚未执行。**

| 项目 | 实际结果 |
|---|---|
| 针对性测试 | 14/14 通过 |
| 全套测试 | 24/24 通过；0 errors / failures / skipped |
| S / M / L 正确性 | 各 60/60 通过；Q1/Q2 各 30 行 |
| M/L Key 复用 | 各完整复用 S 的 30 个 Key，顺序一致 |
| 工作负载 | 1,000 行；request_id 1–1000 唯一；30 个 Key；6 个 Hot Key |
| 流量 | 每个连续 100 请求块严格 70 Hot + 30 Tail |
| 日期 | 均为 30 天，实际最大 end_date_exclusive=2020-02-27，上限=2020-03-01 |
| S Smoke | 6 组，720 行：600 Timed + 120 Warmup |
| Smoke 错误/响应差异 | 0 / 0；请求序列与三路径响应摘要一致 |
| Smoke Cache | Q1/Q2 各 82 Hits、18 Misses、18 Backend Queries；Hit 的 Backend Queries=0 |
| Redis 清理 | S/M/L/Smoke Namespace 遗留均为 0 |
| 原 C3 | 三个证据文件 SHA-256、大小及修改时间未变 |
| 独立审查 | 通过；0 Critical / Important / Minor |

## 修改与创建文件

修改：`src/validate.py`、`src/benchmark.py`、`tests/test_validate.py`、`tests/test_benchmark.py`，以及附录 Task 1 检查项和执行记录。
增加严格日期上限及元数据、过滤后的确定性选择、正式显式 Run ID、全量 workload 边界检查、新输出覆盖保护。未改项目数据库或原始 CSV。

生成：`configs/query_workload_c3b_full_coverage.csv`，以及 `results/c3b/validation/` 下的 S/M/L 验证 CSV、S/M/L 选择 JSON、Smoke Raw/Summary CSV。
本独立记录目录保存修改前/后代码快照、SHA-256 清单、RED/GREEN 测试日志、实际命令与运行日志、兼容性核查和独立审查记录。

## 实际运行命令

代码工作目录：`D:/Course_MISM/Nosql/Project/Redis_REES46_Experiment/rees46-redis-study`。

以下两种测试命令先经历预期 RED，再于实现后通过；完整输出在 `tests_red.log`、`tests_guards_red.log`、`tests_targeted_green.log`、`tests_full_green.log`。

```powershell
python -m unittest tests.test_validate tests.test_benchmark -v
python -m unittest discover -s tests -v
python src/validate.py --database data/rees46_S.db --scale S --seed 46046 --key-count 30 --window-days 30 --max-end-date-exclusive 2020-03-01 --namespace c3b-validation-S --output results\c3b\validation\validation_results_c3b_S.csv --selection-output results\c3b\validation\validation_key_selection_c3b.json
python src/validate.py --database data/rees46_M.db --scale M --seed 46046 --key-count 30 --window-days 30 --max-end-date-exclusive 2020-03-01 --namespace c3b-validation-M --output results\c3b\validation\validation_results_c3b_M.csv --selection-output results\c3b\validation\validation_key_selection_c3b_M.json --preferred-selection results\c3b\validation\validation_key_selection_c3b.json
python src/validate.py --database data/rees46_L.db --scale L --seed 46046 --key-count 30 --window-days 30 --max-end-date-exclusive 2020-03-01 --namespace c3b-validation-L --output results\c3b\validation\validation_results_c3b_L.csv --selection-output results\c3b\validation\validation_key_selection_c3b_L.json --preferred-selection results\c3b\validation\validation_key_selection_c3b.json
python src/benchmark.py --selection results\c3b\validation\validation_key_selection_c3b.json --workload configs\query_workload_c3b_full_coverage.csv --seed 46046 --total-workload-requests 1000 --request-count 100 --warmup-count 20 --run-id c3b-workload-smoke --max-end-date-exclusive 2020-03-01 --raw-output results/c3b/validation/workload_smoke_raw.csv --summary-output results/c3b/validation/workload_smoke_summary.csv
```

真实数据命令由本目录 `run_task1.py` 顺序执行，任一命令或 Gate 检查失败即退出；每条命令的参数和退出码见 `commands.jsonl`。

## 执行裁定与边界

1. 计划规定固定目录且无 Git，使用独立 Run ID、修改前后代码快照、SHA-256 和日志留痕。代价：版本追溯依赖这些产物而非 Git 历史。
2. 原 Expected 预测最大结束日期会取到 2020-03-01，指定算法实际选到 2020-02-27。采用 Global Constraints 的 `<=2020-03-01` 约束，保留“过滤后再固定 Seed shuffle”的算法，不加入强制末端 Key。代价：这组工作负载没有恰好结束于最终数据边界的窗口；日期等号边界在 Fixture 测试中覆盖。
3. 未提供上限时，30 个选择 Key 与修改前一致；生成 workload 的 bytes 与旧版本及原 C3 文件完全相同。输出存在时拒绝覆盖是全局要求，重复性测试改用两个新目标。代价：复跑必须使用新输出路径。
4. 独立审查未将既有 preferred supplementation/异常清理路径判为本次问题：实际 M/L 全量复用、未触发异常，保留既有补充机制；今后异常仍需 Stop 并诊断。代价：本次成功证据不构成对所有故障清理分支的证明。
5. 独立审查未对恶意并发文件系统变更做额外设计：当前使用存在性检查与独占创建，不承诺多文件事务。代价：并发或磁盘故障可留下部分新文件，必须保留并停止。
6. 独立审查未评价性能结论或代替 Task 2 核查：Smoke 仅用于正确性，不写正式性能结论。代价：正式结果与数据库完整性仍由后续 Task 验收。

## 下一 Task 依赖

Gate 1 已满足；Task 2 可使用当前选择和 workload。开始前仍须执行其要求的 S/M/L integrity_check、build_metadata、Redis PONG 和新目标不存在检查。当前 `results/c3b/formal` 不存在。

原 C3 及失败的 Task 0 运行均保留；未修改 First Draft，未执行其他附录 Task。
