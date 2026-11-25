# Task 4 D1 完成报告

日期：2026-11-24（America/New_York）

Run ID：`task4-d1-prepare-20261125T000714326985Z`。

**Gate 4 通过；未触发 Stop；Task 5 未执行。**

## 修改与创建文件

新增 `src/prepare_freshness.py`、`tests/test_prepare_freshness.py`，以及附录 Task 4 检查项和执行记录；未修改已有实现或 First Draft。
创建 `data/refresh_M_T0.db`、`data/refresh_M_heldout.db` 和 `results/freshness_prepare_summary.json`、`freshness_key_selection.json`、`freshness_heldout_event_ids.csv`、`freshness_key_event_mapping.csv`。本记录目录保存命令、日志、源码快照、哈希和独立复算证据。

## 实际命令与测试

```powershell
python -m unittest tests.test_prepare_freshness -v
python -m unittest discover -s tests -v
python src/prepare_freshness.py --source-database data/rees46_M.db --t0-database data/refresh_M_T0.db --heldout-database data/refresh_M_heldout.db --config configs/experiment.yaml --seed 46046 --heldout-fraction 0.10 --q1-count 10 --q2-count 10 --window-days 30 --max-end-date-exclusive 2020-03-01 --summary-output results/freshness_prepare_summary.json --selection-output results/freshness_key_selection.json --heldout-id-output results/freshness_heldout_event_ids.csv --mapping-output results/freshness_key_event_mapping.csv
```

先观察七个新增测试失败，再实现并通过针对性 7/7、全套 39/39。独立代码审查无 Critical/Important 问题；一项 Minor 见下方。

## 实际计数与验收

执行前可用空间 211,019,317,248 bytes（196.53 GiB），满足至少4GB。

| 项目 | T1（原 M） | T0 | Heldout |
|---|---:|---:|---:|
| 全部事件 | 4,998,564 | 4,967,526 | 31,038 |
| purchase 事件 | 310,975 | 279,937 | 31,038 |
| purchase_value_cents | 153,920,206 | 138,534,851 | 15,385,355 |

Heldout 比例=9.980867%；原 4,687,589 条非 purchase 全保留在 T0。两份新 DB 最终 integrity_check=ok；原 M 未改变。
独立核对两份新 DB schema；T0/Heldout 来源身份交集=0；各自全部事件的原始 payload 均与 M 一致，事件并集构成完整 M。对原 M 的每条 purchase 独立重算 SHA-256，精确选中集合与 Heldout DB/ID CSV 一致。
T0 两张 Daily Aggregation 的 count/value 与 Raw 一致；原 M、C3、C3b、C4、workload 和既有代码全部受保护文件哈希、大小及修改时间不变。

选择 Q1=10、Q2=10，共20个Key；覆盖20个品牌、20个起始日期。所有Key均已知品牌、完整30天、T0非空且 end_date_exclusive<=2020-03-01。
独立用 Raw/Preagg SQL 重算20个Key的T0/T1，规范JSON与SHA-256均与保存结果一致且两时点不同；Q2确认实际Top-20改变。863行来源映射均精确匹配对应品牌/窗口内的真实Heldout事件。

## 执行裁定和审查记录

按计划固定非 Git 目录执行，以独立 Run ID、SHA-256 和源码快照保留版本；代价是版本追溯依赖这些文件。
Minor 暂留：Heldout 的 complete=true 早于 ANALYZE/integrity_check，失败时可能留下过早完成标记。成功运行不受影响；本次已独立核对两个最终 DB 的 integrity、数据、哈希和真值。未来不得仅凭 metadata.complete 使用失败残留，必须以完整 Gate4 证据为前置。
独立审查只评价实现；真实数据、磁盘和最终完整性由本报告独立验证。Task5、缓存刷新协议与统计/性能结论未在本轮执行或宣称。

## 后续依赖

Gate4已满足。Task5应把不可变T0复制到全新的 refresh_M.db，按现有20个Key和Heldout执行刷新；原T0/Heldout和主M均不得被覆盖或修改。当前 refresh_M.db 与 freshness_results.csv 不存在。

## 独立核查脚本修复记录

验收脚本首轮因缺少 sqlite3 导入，在打开数据库前报 NameError；保留 accept_attempt1_failure.log。修复仅涉及本记录目录的核查脚本，完整验收随后通过。未重跑 D1 拆分、未修改六个正式产物，已再次核对哈希。
