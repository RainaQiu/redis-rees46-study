# Redis Cache-Aside for Cosmetics E-Commerce Analytics
## REES46 大规模实验详细执行计划（中文 / English Technical Terms）

**研究状态：** UCI Pilot Study 已完成；本计划是独立的 REES46 实验设计，尚未包含 REES46 的实测结果。  
**研究目标：** 理解和评估 Redis Cache-Aside 在真实美妆电商分析中的价值，识别 `Pre-aggregation`、`Cache Hit Rate`、`Backend Query Cost` 与 `End-to-End Latency` 的权衡；检验数据刷新后的 `Cache Invalidation`。  
**数据来源：** REES46 / Kaggle 的 *eCommerce Events History in Cosmetics Shop*（2019-10 至 2020-02 的真实行为事件）。  
**实验技术栈：** Python（导入、查询服务、Benchmark）+ SQLite（Raw Events 和 Pre-aggregated Tables）+ Redis（Cache-Aside）。不用 BigQuery、PySpark、模拟交易数据或前端 Dashboard。  
**研究定位：** NoSQL Research Report 的 Topic 2（Implement data storage and retrieval requirements），包含实证 Performance Evaluation。

---

## 0. 先确定最终研究问题与论文结构

**RQ1 — Pre-aggregation vs. Cache-Aside:** `Raw SQL`、`Pre-aggregated SQL`、`Pre-aggregated SQL + Redis Cache-Aside` 对相同业务查询的 P50/P95 Latency 有什么影响？

**RQ2 — Scalability and Query Complexity:** 随着真实 Event 数量增加，以及查询从单一汇总变成 `GROUP BY + ORDER BY + TOP K`，Redis 的额外通信成本什么时候可能被节省的 SQL 计算成本抵消？

**RQ3 — Freshness:** 在 Analytics 数据完成刷新后，`TTL-only` 和 `Post-refresh Invalidation` 对 `Stale Reads` 的影响有何不同？

**不预设结果：** 数据规模从 0.5M 增至全量，并不保证 Redis 比 Pre-aggregated SQLite 快。预聚合表可能依然很小、索引也可能使 SQL 查询极快；这本身就是有效结果。避免为追求“Redis 加速”而删索引、故意放慢 SQL 或添加 `sleep()`。

**对于最终论文：** 如果 REES46 实验完成、数据正确且结果可重现，5–7 页的 First Draft 可以只用 REES46 作为主要实证研究。保留 UCI Pilot 的源代码、CSV 和实验日志作为研究记录，不必都放进正文；不得因为 REES46 出现负面结果就只保留正面结果。

---

## 1. 数据集审计（Data Audit）：先理解真实 CSV，而不是直接导入

### 1.1 数据事实与使用限制

REES46 公布的 Cosmetics 行为事件字段：

| Column | 含义 | 在本实验中的使用 |
|---|---|---|
| `event_time` | UTC 时间 | 提取 `event_date`，按月/时间窗口聚合 |
| `event_type` | `view`、`cart`、`remove_from_cart`、`purchase` 等 | 核心分析只用 `purchase` |
| `product_id` | 产品 ID | Top-20 Product Ranking |
| `category_id` | 类目 ID | 审计，主实验不依赖 |
| `category_code` | 类目代码，可能缺失 | 审计，主实验不依赖 |
| `brand` | 小写品牌名，可能缺失 | Brand 查询及归一化 |
| `price` | 事件时商品价格 | 对 `purchase` 事件求价格之和，作为 observed purchase-event value |
| `user_id` | 用户 ID | 备选指标，不用于识别独立订单 |
| `user_session` | Session ID | 备选指标，不用于识别独立订单 |

**非常重要：这不是完整的 Orders 表。** 单条 `purchase` 是一次商品购买事件，不是唯一订单；`user_session` 可能包含多个 purchase 事件。不存在稳定的 `order_id`、`Country` 或 `Quantity` 字段，因此论文不能报告精确的 `Order Count`、`Average Order Value (AOV)`、跨国 Market Revenue，不能把 `SUM(price)` 不加限定地声称为财务确认净收入。论文统一用 `Purchase Event Count`、`Observed Purchase Value (SUM(price))`。原始价格的币种若数据源未明确，不臆测成 USD。

### 1.2 执行步骤

1. 确认下载的 5 个原始 CSV（可能按 `2019-Oct.csv` 至 `2020-Feb.csv` 命名；以实际文件为准），分别记录文件大小；不复制/生成新订单。
2. 仅读取首批行，确认字段分隔符、编码、日期格式、空值表示、`price` 是否有异常、真实 `event_type` 集合。不要一次 `pandas.read_csv` 加载全部到 RAM。
3. 用 `chunked read` / CSV stream 扫描全部文件，产出每月 `total_rows`、`purchase_rows`、`event_type_distribution`、`missing_brand_pct`、`missing_category_pct`、日期范围、非法/负价格计数、重复情况。
4. 统一字段：`event_date` 采用 UTC 日期；品牌做 `strip/lower`，空品牌映射到保留标签 `__unknown__`，并单独报告缺失比例；`price` 精确处理（建议在原始价格确认为两位小数后转换为整数 `price_cents`，若不满足须明确舍入规则并保存审计结果）。
5. 对非法价格、解析失败日期、完全无法识别的关键字段保留质量日志；不要无声删除大量数据。对于主 Brand 查询可排除 `__unknown__`，但需要解释这一过滤。
6. 保留原文件；生成 `audit_summary.csv` 和 `data_dictionary.md`。后续 Results 使用实测数量，不把约 2,000 万条当作已验证的精确行数。

**Check Point A — 通过标准：** 真实文件全部可读；每月行数相加正确；`purchase` 行数、缺失率、时间范围、价格处理规则均有记录。

---

## 2. 实验环境和资源（Environment）

**建议硬件预留：** SSD，至少约 15–30 GB 可用空间起步（实际需按 CSV、SQLite 原始表、多个索引、聚合表和临时构建文件调整；若为三个独立数据库，可能超过此值）；推荐 16 GB RAM，8 GB 也可尝试流式导入但会慢。这里是规划余量，不是数据集的官方准确占用量。

- Python（记录版本）、`redis-py`（记录版本）、SQLite (`sqlite3.sqlite_version`)、Redis Server（记录版本）；明确 Redis 是本机原生、WSL、Docker 还是远程。
- **固定 SQLite PRAGMA / Redis 配置**，不可在三组 Baseline 之间随意改。记录是否使用 `WAL`、`cache_size`、`synchronous`、`temp_store` 等。若调优，所有方法在同一设置下测试。
- Redis 客户端**复用连接池**，不要每个请求重新连接；所有方案用同一应用进程，端到端指标计入相同层级的函数/请求处理逻辑。
- 在实验开始前先检查 `redis-cli ping` 返回 `PONG`。记录 `redis-cli --latency` 的参考值，以识别本地 Redis 通信成本；这是诊断结果，不能直接等同于 Python GET 的 End-to-End Latency。Redis 官方延迟指南说明网络、操作系统和 VM 均会引入开销。
- 测试中不要执行数据导入、索引构建、SQLite `ANALYZE` 或 Dashboard 渲染；测试机尽量不运行其他重负载任务。

**输出：** `environment.json`（设备、CPU/RAM、OS、数据库版本、Redis 部署方式、SQLite PRAGMA、实验时间）。

---

## 3. 三个规模：来自同一份真实数据的可复现嵌套样本

| Dataset ID | 目标 Event 数量 | 用途 |
|---|---:|---|
| `S` | 0.5M（约 50 万） | 验证 Schema、Query、快速调试 |
| `M` | 5M（约 500 万） | 中等规模下的性能比较 |
| `L` | Full Dataset（约 20M，实际数以审计为准） | 论文主结果 |

**抽样规则：** 不能直接“取文件前 0.5M 行”，因为事件按时间排列，会导致小样本只包含较早月份，形成时间混杂因素。先为每条原始事件构造稳定、可复现的导入标识 `(source_file, source_row_number)`，并对该标识和固定 Seed 计算稳定哈希值。**推荐流式 Hash-threshold sampling**：数据审计得出总行数 `N` 后，令 `p_S≈500000/N`、`p_M≈5000000/N`；哈希归一值 `<p_S` 的行进入 S，`<p_M` 的行进入 M，全部行进入 L，从而得到近似目标数量与 `S ⊂ M ⊂ L`。无需把 2000 万个 Hash 全部读入 RAM 排序；实际行数以结果为准。三个规模均应覆盖相同的总体月份范围；记录各月和 `purchase` 类型占比，确认抽样没有显著失衡。

- 这只是对**真实事件进行抽样**，不是生成 Mock 数据。
- 每个规模独立保存 SQLite 文件：`data/rees46_S.db`、`data/rees46_M.db`、`data/rees46_L.db`；独立索引、聚合表和缓存命名空间。
- 可以先完成 S → M，再看磁盘和耗时决定何时跑 L。最终论文必须明确标明 L 是否完成，不得把 M 标成全量。
- 固定最终选用的 Brand/日期查询集合，优先从三个规模**都存在有效 Purchase 数据**的 Key 交集取样；记录各规模候选数量。

**Check Point B — 通过标准：** 三个规模可复现；样本行数与月份分布可核查；三个独立 DB 的原始行数准确；没有重复导入相同事件。

---

## 4. SQLite 数据模型、汇总表与正确性

### 4.1 三类核心 Table

**(a) `events_raw`：原始行为事件表**

保留 `source_file`、`source_row_number`（仅用于防重和可追溯）、`event_time`、`event_date`、`event_type`、`product_id`、`brand`、`price_cents`，以及需要的 `user_id/user_session`。创建一套合理的查询索引，至少覆盖主要过滤维度 `event_type + brand + event_date`；精确索引顺序通过 `EXPLAIN QUERY PLAN` 观察后确定，而不是故意不给 Raw SQL 索引。

**(b) `daily_brand_metrics`：轻量预聚合表**

粒度 = `(event_date, brand)`；字段 = `purchase_event_count`, `purchase_value_cents`；只来自 `event_type='purchase'` 的原始事件。

**(c) `daily_brand_product_metrics`：产品预聚合表**

粒度 = `(event_date, brand, product_id)`；字段 = `purchase_event_count`, `purchase_value_cents`；用于跨日汇总、按 Value 排序的 Top Products 查询。

### 4.2 一致性与公平性要求

- `daily_brand_metrics` 与 `daily_brand_product_metrics` 必须从**相同一份** `events_raw` 重建或增量更新。
- 建完索引运行 `ANALYZE`，用 `EXPLAIN QUERY PLAN` 保存实际访问路径、是否 `SEARCH`/`SCAN`、是否用了临时排序；SQLite 官方文档建议以此检查索引使用，而不是猜测。
- 计算：`SUM(price_cents)` 先在整数精度上完成，输出时再转换为同一格式；缓存结果采用相同字段命名、排序及 JSON 规范。
- 每个样本规模选择 **≥30 个覆盖不同 Brand/日期的 Query Keys**，用 Raw SQL 与 Pre-aggregated SQL 逐项核对 Value、Count、Top-20 排名，要求完全相同；如果不同，先修正导入/聚合再进行 Benchmark。
- 对 `Top-20` 的金额并列必须设明确稳定排序：`ORDER BY purchase_value_cents DESC, product_id ASC`。

**Check Point C — 通过标准：** S/M/L 各自都通过跨路径结果核对；至少保存 `validation_results.csv` 和 `explain_plans.txt`。

---

## 5. 业务查询定义（Query Templates）——必须确保三条路径结果一致

### Q1 — Brand Sales Summary（Simple Query）

**输入：** `brand`、`start_date`、`end_date`（区间采用 `[start_date, end_date)`，即含起始日、不含终止日）。建议使用真实历史数据中的固定 30 天窗口，如 `2019-12-01` 至 `2020-01-01`，前提是数据审计确认有该区间且 Brand 具有足够购买数据。

**返回：**

- `purchase_event_count`
- `purchase_value_cents`

**三个查询方法：**

1. `Raw SQL`: 在 `events_raw` 上执行 `event_type='purchase' AND brand=? AND event_date>=? AND event_date<?`，聚合 `COUNT(*)` + `SUM(price_cents)`。
2. `Pre-aggregated SQL`: 在 `daily_brand_metrics` 按日期范围汇总 `SUM(purchase_event_count)` + `SUM(purchase_value_cents)`。
3. `Redis Cache-Aside`: GET 对应规范化查询 Key；Cache Hit 返回缓存；Cache Miss **只**调用方法 2，随后用 `SET EX` 写入缓存；返回相同响应。

**科研作用：** Q1 特别适合验证前面 UCI Pilot 发现的“已经优化的 Pre-aggregated SQL 可能比 Redis GET 更快”。

### Q2 — Top-20 Products by Brand（Complex Query）

**输入：** `brand`、`start_date`、`end_date`、`k=20`。

**返回：** 该品牌在指定日期范围内按购买事件金额排序的前 20 个 Product：
`[{product_id, purchase_event_count, purchase_value_cents}, ...]`。

1. `Raw SQL`: 在原始 `purchase` 事件中按 `product_id` 执行 `GROUP BY`、`SUM(price_cents)`、`COUNT(*)`、`ORDER BY ... DESC, product_id ASC`、`LIMIT 20`。
2. `Pre-aggregated SQL`: 在 `daily_brand_product_metrics` 中跨日期汇总各 `product_id` 后进行相同的排序/截断。
3. `Redis Cache-Aside`: GET 对应 Query Key，Miss 时只走方法 2。

**科研作用：** Q2 的临时 `GROUP BY` 和 `TOP K` 计算比 Q1 复杂，有可能增大 SQL Backend Cost，测试 Redis 是否获得真正的 Latency Benefit。

### Query Complexity 的第二个维度（不额外新增独立大实验）

- 主矩阵固定 **Q2 = 30 天窗口**，避免实验组合爆炸。
- 在 **L（全量）** 上，额外对 Q2 运行 7 天与 90 天窗口，观察更大时间范围是否使 Pre-aggregated SQL 变慢。窗口必须在真实数据的日期范围内，并固定 Brand 与相同语义。
- 如果 L 的预聚合 Q2 仍然极快，**如实报告“Redis 未跨过 Break-even Point”**；不要为了证明提速引入不合理查询或删除索引。

---

## 6. Redis Cache-Aside 实现契约

**示意：**

```text
Client requests analytics(brand, date_range, query_type)
             |
             v
          Redis GET
          /       \
      Cache Hit   Cache Miss
          |           |
      Return      Preagg SQLite Query
                      |
                   Redis SET EX
                      |
                    Return
```

**Cache Key 规范（示例）：**

`rees46:{scale}:{query_type}:{brand}:{start_date}:{end_date}:{k}`

例如 `rees46:L:top_products:runail:2019-12-01:2020-01-01:20`。实际实现要保证 Brand 正规化、日期窗口、`k`、Query Version 不发生碰撞；若 Brand 可能包含分隔符，可使用规范化 JSON + Hash 生成 Key，同时把原始参数写入日志。

**固定默认 TTL：** 300 秒（Performance 测试）。不同 TTL 的横向比对不是主实验。Freshness 测试可用 3600 秒，以保证刷新期间 Key 不自然过期；必须在 Methodology 区分这两个 TTL。

**输出语义：** SQL-only 和 Redis 路径返回相同字段、单位、排序与 Response Format。若服务输出 JSON bytes，SQL-only 也必须完成相同层级的序列化；不要只计 SQL 执行时间，却把 Redis 的完整 Python 处理/解码时间都算进去。建议同时记录 `SQL_execution_ms`（组件指标）和 `end_to_end_ms`（主要指标）。

**运行隔离：** 每个规模、Query Type、Benchmark Repeat 均使用独立 Cache Namespace；不能让旧数据集/前一轮缓存影响下一轮。Redis 客户端连接复用，缓存中不存在的 Key 必须按服务定义回退 SQLite。

---

## 7. Experiment 1 — Performance × Scale × Query Complexity

### 7.1 主实验矩阵

| Dimension | Values |
|---|---|
| Data Size | S（0.5M）、M（5M）、L（full） |
| Query Type | Q1（Brand Summary）、Q2（Top-20 Products, 30 days） |
| Query Path | Raw SQL、Pre-aggregated SQL、Redis Cache-Aside |
| Repeat | 每组合至少 3 轮 |
| Requests | 先 100 次 Smoke Test；正式目标每轮 1,000 次，若 L×Raw SQL 过慢则采用预先声明的较小匹配样本并如实披露 |

**主矩阵合计：** `3 Sizes × 2 Queries × 3 Query Paths = 18 组配置`，每组 3 轮。它是**一项研究实验**中的多因素对照，不代表 18 个独立科研主题。若三轮测试来自同一组 Query Sequence，它们是运行重复而非独立 Workload 抽样。

### 7.2 Workload（工作负载）

1. 从数据中挑选一组真实存在且结果非空的 `brand + date range` Query Keys；主矩阵尽量使用三个规模的共同 Key 集。
2. 创建一份**确定性的请求序列**，而不是生成 Mock Sales。建议 1,000 个请求，其中常用 Key 占比更高（例如 70% 请求来自前 20% 热 Key，其余来自长尾 Key），并保存每个实际请求。**这些比例只是工作负载设计假设，不代表实测真实用户流量。**
3. 三条路径使用**完全相同的请求顺序和请求参数**。如需扩展，单独保存第二份更加均匀的 Workload，但不强制执行。
4. 每轮开始前先针对相同环境做一致的 Warm-up（例如 20–50 个不计时请求）；Redis 的 `Cold Start` 与 `Warm Cache` 不要混淆：主实验可以模拟从空 Cache 开始的重复读取，但需在日志中记录首次 Miss 和后续 Hit；另可单独量 Warm-Cache Hit。
5. 为避免 OS 文件缓存、运行顺序导致偏差，三条 Query Path 在不同 Repeat 中轮换执行顺序，记录执行顺序。测试时不重建索引、不导入数据。
6. 不要因 Raw SQL 太慢而默默减少该组请求数量。如果超过预算，对全部方法采用事前确定的**相同子序列**进行公平 Path Comparison，并将 1,000 次 Preagg/Redis 高重复负载作为**另一个明确标注**的 Serving Workload；不要把不同工作负载的 P95 放在同一三组表内直接比较。

### 7.3 必须记录的 Metrics

| Metric | 具体口径 | 作用 |
|---|---|---|
| `P50`, `P95` (ms) | 从请求开始至完整结果可返回；全路径同一计时边界 | 用户体验 |
| `P99` (ms) | 可选：至少足够请求数才有意义 | Tail Latency |
| `Backend Queries` | 每 1,000 Requests 真正调用 SQLite 的次数 | 数据库负载 |
| `Hit Rate` | `Cache Hits / Total Cache Requests` | 缓存复用情况 |
| `Hit Latency`, `Miss Latency` | 分开统计，不能只报告 Hits | 解释整体 P95 |
| `SQL_execution_ms` | SQLite 执行组件耗时 | 分辨缓存节省的计算成本 |
| `Request Throughput` | 请求数 / 测试墙钟时间（固定并发模式） | 可选，若记录需统一并发 |
| `Response Correctness` | 与 Raw SQL / Preagg 真值比对 | 排除“快但错”的结果 |
| `DB File Size`, `Redis used_memory` | 存储成本 | 成本与系统设计讨论 |

### 7.4 论文最重要的分析方法

- `Reduction_backend = 1 - BackendCalls_cache / TotalRequests`。
- `LatencyChange_vs_Preagg = (P95_cache - P95_preagg) / P95_preagg × 100%`（正值表示 Redis 更慢）。
- 理解平均耗时趋势可用：`E[T_cache] ≈ h·E[T_hit] + (1-h)·E[T_miss]`。**不要用平均公式直接计算 P95**，P95 必须来自完整请求耗时分布。
- `Break-even` 的经验判断是：在同一 Workload 下，Cache 的端到端成本是否小于 Preagg SQL 的端到端成本；不要只比较 Raw SQL 与 Redis，然后把全部收益归因于 Redis。

**Check Point D — 通过标准：** 至少完成 S/M/L × Q1/Q2 × 三路径的可核对结果；能解释每个 Query Path 的延迟、Backend Call Count、Hit Rate。保留所有结果（包含 Redis 慢的组）。

---

## 8. Experiment 2 — Post-refresh Cache Freshness

为了避免修改完整 L 数据集带来的高成本，建议在 **M（5M）** 上建立一个**单独的 Refresh Test DB/Namespace**；所有事件仍来自真实 CSV。

### 8.1 构造两个真实批次

1. 从 M 中确定性地留出约 10% 的**真实 purchase 事件**作为 `heldout_events`，其余作为 `initial_events`；必须保证留出事件跨越与测试 Query Key 相同的 Brand/日期窗口。
2. 建立只包含 Initial Events 的 Raw DB 与 Daily Aggregation；此阶段就是时间点 `t0` 的业务快照，不是伪造订单。
3. 选择 **至少 20 个会被后续导入改变**且当前结果非空的 Query Keys（Q1、Q2 各约 10 个），先执行 Preagg 查询并在 Redis 预热这些 Key，TTL=3600s。

### 8.2 操作与比较

| 顺序 | 动作 | 观察 |
|---|---|---|
| T0 | 缓存 Initial Aggregation 的结果 | Redis 与 SQL 值一致 |
| T1 | 导入 Held-out Events，事务性更新/重建 Aggregation，完成 Commit | SQL 真值改变 |
| T2 — TTL-only | **不执行 DEL**，在 TTL 未到期前立即读取相同 Key | 是否返回旧的 T0 值 |
| T3 — Invalidation | 数据库 Commit 后，显式 `DEL` 所有受影响且仍缓存的测试 Key | 删除数量、耗时 |
| T4 | 再次读取相同 Key（Expected Cache Miss → Preagg SQL → SET EX） | 是否返回 T1 的新值 |

实验中的旧值/新值必须与 `SQL Truth` 精确比较，而不是只靠返回时间来判断。这个串行实验验证受控 Key 在该流程中的行为，不证明并发条件下的强一致性。

**重要的设计限制：** 如果 Query Key 含数据版本号，并在刷新后自动切换版本，旧 Key 本就不会被读取，这不再是单纯的 TTL-only vs `DEL` 比较。为隔离 Invalidation 的作用，该实验使用**固定的查询 Key 格式**，仅通过显式 `DEL` 改变缓存状态。

**Metrics：** `affected_key_count`、`stale_before_invalidation`、`stale_after_invalidation`、`freshness_correctness_rate`、`deleted_keys`、`invalidation_time_ms`、`repopulation_miss_count`。

**可选更真实的后续改进：** 精确识别改变的 Brand/日期并映射到 Query Keys，而不是粗暴清空整个 Redis。正式系统避免用会阻塞 Redis 的 `KEYS *` 扫描整个数据库；Redis 官方建议使用可渐进迭代的 `SCAN`。本次 20 个受控测试 Key 可以维护一张应用侧依赖映射并直接 DEL。

**Check Point E — 通过标准：** 20 个 Key 全部具有可验证的更新前/后 SQL 真值；记录 TTL-only 和 Post-refresh 的正确率；清楚声明“受控串行”而非“并发安全”。

---

## 9. 可选增强：Concurrent Workload（不是必须完成）

**目的：** 单机 Serial Benchmark 不能代表服务端并发的请求排队、连接池压力与数据库负载。若 S/M/L + Q1/Q2 + Freshness 已完成，额外做：

- 只使用 **L × Q2（30 天）**；比较 `Preagg SQL` vs `Redis Cache-Aside`。
- Concurrency Levels：`1 / 8 / 32`（根据机器资源可降到 1/4/16）。每档相同总请求数量和 Key 分布。
- 使用线程/进程安全的连接管理：SQLite 每个执行线程独立连接，Redis 使用 Connection Pool；不共享同一个默认 `sqlite3.Connection` 对象跨线程。
- 测 `P95`, `throughput`, `Backend Queries`, `Hit Rate`，并区分 warm cache 与冷启动。
- 说明 Python GIL、SQLite 锁和本机资源争用可能主导结果；不据此声称已验证分布式 Redis 高可用性。

**不建议做的扩展：** 额外添加 30/120/300 秒的 TTL 因子矩阵、把所有 `view` 事件都重新定义为订单、引入 BigQuery、制造 Sleep Delay、为了“证明快”取消合理索引。

---

## 10. 推荐文件结构（目录与数据产物；不是论文正文）

```text
rees46-redis-study/
├── data/
│   ├── raw/                      # 原始 2019-Oct ... 2020-Feb CSV
│   ├── rees46_S.db
│   ├── rees46_M.db
│   ├── rees46_L.db
│   └── refresh_M.db
├── src/
│   ├── audit.py                  # 字段审计与数据质量
│   ├── prepare.py                # Chunk import / schema / aggregation / indexes
│   ├── queries.py                # Q1/Q2, raw/preagg, response canonicalization
│   ├── cache_service.py          # Redis Cache-Aside
│   ├── validate.py               # Raw vs Preagg vs Cache correctness
│   ├── benchmark.py              # Scale × Complexity × Path
│   └── freshness.py              # Controlled refresh + invalidation
├── configs/
│   ├── experiment.yaml           # Seed, sizes, TTL, sample rules, query windows
│   └── query_workload.csv        # Exact request sequence
├── results/
│   ├── audit_summary.csv
│   ├── environment.json
│   ├── validation_results.csv
│   ├── explain_plans.txt
│   ├── benchmark_raw.csv          # 每个 Request 的原始观测
│   ├── benchmark_summary.csv      # P50/P95/Hit Rate/BackendCalls
│   ├── freshness_results.csv
│   └── figures/
└── README.md                      # 可复现实验流程
```

**文件里的 Key Design / Query SQL / 脚本应独立于 First Draft；正文只展示真正有助于解释结果的少量伪代码或架构图，避免大量代码占用 IEEE 页数。**

---

## 11. 分阶段执行顺序与停止条件（推荐按此顺序）

| Stage | 任务 | 核查门槛 | 交付物 | AI 辅助估时 |
|---|---|---|---|---:|
| 1 | Data Audit | 5 个月文件可读、字段审计完成 | `audit_summary.csv` | 0.5–1.5h |
| 2 | S 数据导入和 Schema | 0.5M rows；聚合正确 | `rees46_S.db` | 1–2h |
| 3 | Q1/Q2 三路径服务 | ≥30 个 Key 校验相同结果；Redis GET/SET 正常 | `queries`, `cache_service` | 2–3h |
| 4 | S Smoke Benchmark | 3 Path × 2 Query 全部能跑、无 SQL 错误 | 小规模 Benchmark | 0.5–1h |
| 5 | M/L 构建与 Benchmark | 5M 和 full 的结果可核对、原始日志保留 | 三规模结果 CSV | 2–5h |
| 6 | Refresh/Invalidation | 20 个受影响 Key 的新旧真值可核对 | `freshness_results.csv` | 1–2h |
| 7 | Analysis & Charts | 2–3 个核心图 + 解释负面结果 | `figures`, 论文结果表 | 1–2h |

**总计：** 约 **8–17 小时**的动手时间，实际取决于 CSV 导入、索引构建、硬盘与运行环境，可能更长。并发可选扩展另加 2–4 小时。AI 可以帮助搭建脚本和排错，实验数据审计、结果复核与论文分析需要本人确认。

**如果时间不够，按以下降级顺序：** 先取消并发 → 取消 Q2 的 7/90 天额外窗口 → 将 Main Benchmark 的规模从 3 档缩为 M + L（保留 S 仅供调试）→ 绝不取消 `Correctness` 和 `Freshness`。如果全量构建失败，不要报告未完成的全量结果。

---

## 12. 从实验到 IEEE First Draft 的映射

论文只需 5–7 页实质内容（References 不算内容页），不必把每一个输出日志都放进去。

| IEEE Section | 应该用哪些真实证据 |
|---|---|
| I. Introduction | L’Oréal 风格的 analytics use case；Cache-Aside vs preaggregation 的问题，不声称复现企业内部系统 |
| II. Related Work | Redis Cache-Aside、Data Freshness、NoSQL/Caching consistency trade-offs |
| III. Dataset and System Design | REES46 数据来源与限制、Raw Events / Daily Aggregates / Redis 三层结构 |
| IV. Methodology | 3 Sizes × 2 Query Types × 3 Paths；环境、Workload、指标、Correctness |
| V. Results | 1 张 P95 图（Q1/Q2 × scale）；1 个 Hit/BackendCalls 表；1 个 Freshness 表；必要时 Q2 7/90 天补充图 |
| VI. Discussion | 预聚合是否让 SQL 足够快？Redis GET 和 Miss 成本的 Break-even；无效索引/不公平序列化是否已排除 |
| VII. Limitations & Conclusion | 单机 SQLite vs 分布式 Analytics 的外推限制；Event != Order；串行 Freshness 限制；未来并发评估 |

**写作原则：** 使用真实结果，不臆造效果，不将 UCI 的 84.6% Hit Rate、L’Oréal 简历中的 70% Hit Rate / 51.4% P95 Reduction 写成 REES46 的实测数据。若只用大实验作为 First Draft 的主体，也可以在 Introduction 中一句话说明早期小样本试验启发了更大规模的研究，但不是必需。

---

## 13. 最容易出问题的事项（预先排查）

1. **源数据不是订单：** `purchase` 行数 ≠ 独立订单数。不能计算真正的 AOV、库存或取消订单率。
2. **全量很大但 Preagg 很小：** Redis 仍然可能比 SQL 慢。成功标准是“正确测量并解释”，不是“Redis 必胜”。
3. **日期抽样偏差：** 不能按原始文件前 N 行截断。月份需覆盖同一时段。
4. **结果不一致：** `NULL brand`、价格处理、日期右边界、Top-K ties 必须统一。
5. **Benchmark 不公平：** 三条路径相同请求、相同返回结构、相同应用计时层级，记录 Warmup/Cold Cache、轮换顺序。
6. **缓存污染：** 缓存 Key 要包含 `scale`、Query Type、Brand、Date、`k`，每轮逻辑隔离。
7. **刷新无法改变 Key：** 留出的真实事件必须确实影响测试的 Brand/日期窗口，先计算差值再选 Key。
8. **TTL 自行到期：** Freshness 测试需要保证 T2/T3 发生在有效期内。
9. **操作系统/虚拟化开销：** Redis GET 可能受 WSL/Docker/网络栈影响，记录部署方式，不把网络开销当数据库计算能力。
10. **只报告正面结果：** 预先固定方法；所有结果保留，即便 Redis 变慢。

---

## 14. 参考资料（可用于 Methodology 和 IEEE References）

1. REES46 官方数据集目录，*Free Datasets with eCommerce Behavior Data*：https://rees46.com/en/datasets
2. Kaggle，*eCommerce Events History in Cosmetics Shop*：https://www.kaggle.com/datasets/mkechinov/ecommerce-events-history-in-cosmetics-shop
3. Redis，*Cache-Aside*：https://redis.io/docs/latest/develop/use-cases/cache-aside/
4. Redis，*Diagnosing Latency Issues*：https://redis.io/docs/latest/operate/oss_and_stack/management/optimization/latency/
5. Redis，*SCAN Command*：https://redis.io/docs/latest/commands/scan/
6. SQLite，*EXPLAIN QUERY PLAN*：https://www.sqlite.org/eqp.html
7. SQLite，*ANALYZE*：https://www.sqlite.org/lang_analyze.html

> 本文为实验执行计划，非已完成的 Results 报告。数据行数、硬件时间、缓存命中率和性能提升必须以运行记录为准。
