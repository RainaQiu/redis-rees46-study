# Task 5 D2 完成报告

日期：2026-11-24（America/New_York）

Run ID：`d2-freshness-v1`；记录目录：`task5-d2-freshness-20261125T002054657865Z`。

**Gate 5 通过；未触发 Stop；Task 6 未执行。**

## 文件与命令

新增 `src/freshness.py`、`tests/test_freshness.py`；创建 `data/refresh_M.db`、`results/freshness_results.csv`、`results/freshness_summary.json`。附录只更新 Task 5 检查项及执行记录。

```powershell
python -m unittest tests.test_freshness -v
python -m unittest discover -s tests -v
python src/freshness.py --t0-database data/refresh_M_T0.db --working-database data/refresh_M.db --heldout-database data/refresh_M_heldout.db --selection results/freshness_key_selection.json --config configs/experiment.yaml --namespace d2-freshness-v1 --run-id d2-freshness-v1 --output results/freshness_results.csv --summary-output results/freshness_summary.json
```

先观察新增七项测试失败，再实现并通过针对性 7/7、全套 46/46；真实 SQLite 触发器验证事务失败整笔回滚，真实 Redis 验证缓存状态、TTL 到期停止、命名空间保护和哨兵保留。

## T0–T4 实际证据

| 阶段 | 20 个 Key 的结果 |
|---|---|
| T0a | 20 Miss，Backend=20，均等于 T0 Truth |
| T0b | 20 Hit，Backend=0 |
| T1 | 单事务插入31,038条 Heldout，更新两张聚合、核对count/value、更新T1状态后COMMIT |
| T2 | 全部仍 Hit、Backend=0，仍等于T0且不同于T1；TTL=3580–3580秒；stale_before=20 |
| T3 | DEL精确20个受控Key；删除前TTL最小3580秒；总耗时32.252700ms |
| T4a | 20 Miss，Backend=20，全部等于T1 |
| T4b | 20 Hit，Backend=0，全部等于T1；stale_after=0 |
| Cleanup | 仅删除20个明确维护的缓存Key，Namespace遗留=0，外部哨兵仍保留 |

CSV共20行，每个Key包含规范新旧值与SHA、各阶段Hit/Backend/响应、T2及T3 TTL、DEL、时点、回填、stale与全局计数。独立逐字段核对全部阶段，并用Raw SQL重算20个Key的T0/T1。

## 数据与清理核查

工作DB integrity_check=ok，状态T1。Raw events 4,998,564行、daily_brand_metrics 15,346行、daily_brand_product_metrics 247,625行，与原M逐行完整payload/聚合值均一致；purchase=310,975、value_cents=153,920,206。
不可变T0、Heldout、主M、D1结果、原C3、C3b、C4、workload和受保护实现/配置的SHA-256、大小及修改时间未变。
独立验收再次读到本Run创建的命名空间外哨兵原值，证明它在T3和受控缓存Cleanup后未被误删。验收后仅删除该明确自有哨兵1个，单独记录为控制Fixture清理，不计入T3的20个DEL；最终无本Run Redis遗留。

## 审查与执行裁定

独立代码审查无Critical/Important。Minor暂留：TTL快照与GET/DEL之间恰好到期时会记录为unexpected_t2_state/invalid_deleted_count，尚未细分为invalid_ttl_expired；这些运行均停止且不可能通过。本次T2/T3全部TTL远大于零，不受影响。
接口保留原前五个位置参数，新增显式heldout_database关键字以提供刷新输入；直接调用者须显式提供该路径。每个缓存读取阶段使用新CacheAsideService。
在固定非Git目录执行，以独立Run ID、SHA-256、源码快照及状态留痕。协议仅解释为受控串行实验，不声称并发一致性或生产因果结论。

## 下一依赖

Gate5已满足；Task6图表、统计表和结论尚未执行。First Draft未修改。
