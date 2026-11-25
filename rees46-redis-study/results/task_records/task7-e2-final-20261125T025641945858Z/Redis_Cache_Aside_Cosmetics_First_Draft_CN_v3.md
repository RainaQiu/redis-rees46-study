# Design and Evaluation of Redis Cache-Aside for Cosmetics E-Commerce Analytics

**中文题目：** 面向美妆电商分析的 Redis Cache-Aside 设计与评估：预聚合、查询性能和数据新鲜度  
**课程作业方向：** Topic 2 — Implement a Set of Data Storage and Retrieval Requirements Using a NoSQL Database  
**版本：** First Draft（中文研究初稿，2026-11-16）

> **稿件状态（写作说明，不属于最终论文正文）：** 本稿在已有 UCI Online Retail 小规模实验的基础上，重新确立 **REES46 Cosmetics E-Commerce Events** 为主研究数据集。REES46 的大型实验尚未完成，因此 III–V 节描述的是可实施的研究设计，而不是已经发生的实验；VI-A 节的少量数值**仅来自已经完成的 UCI Pilot Study**，不能被当作 REES46 的结果。完成 REES46 实验后，将删除 VI-A 的 Pilot Study 段落，并以真实的大规模结果替换 VI-B。实验脚本及运行命令单独保存，不纳入论文正文。

## Abstract（摘要，First Draft）

美妆电商分析平台需要反复回答品牌销售表现、指定时间范围内的购买金额以及热门商品排名等查询。常见实现方式是先将原始交易或行为数据预聚合，再对重复访问的查询结果使用 Redis Cache-Aside。虽然缓存可以减少后端数据库调用，但额外的缓存访问、结果序列化以及 Cache Miss 也会带来延迟和数据新鲜度问题。本文以 REES46 公开的真实美妆电商行为事件数据为研究对象，提出一个使用 SQLite 作为权威数据源、Redis 作为查询结果缓存的可复现实验系统。实验分别比较 Raw SQL、Pre-aggregated SQL 与 Pre-aggregated SQL + Redis Cache-Aside，研究两个业务查询在不同数据规模下的端到端性能，并通过分批导入真实事件比较 TTL-only 与 Post-refresh Invalidation 对 Stale Reads 的影响。前期小规模验证发现，Redis 虽减少了后端查询，却可能因预聚合 SQL 本身足够快而增加延迟。因此，本研究不预设 Redis 必然加速，而是尝试识别其性能收益与访问成本之间的边界，并讨论缓存正确性与维护复杂度的权衡。REES46 的最终测量结果将在完成实验后补入。

**Index Terms—** Redis, NoSQL, Cache-Aside, E-Commerce Analytics, Pre-aggregation, Query Complexity, P95 Latency, Cache Invalidation, Data Freshness.

## I. Introduction（引言）

### A. 研究背景

电商团队在日常经营中需要持续观察销售和商品表现。例如，运营人员可能要求系统展示某个品牌过去一个月的购买金额及购买事件数量，也可能希望查看该品牌在同一时间窗口内最受欢迎的 20 件商品。类似查询会由于多人打开同一 Dashboard、重复刷新报表或自动化报告任务而反复发生。如果每次请求都直接从行为事件明细中执行筛选、分组和求和，系统可能重复计算相同的结果。在数据量和访问量增大时，这些重复操作会带来数据库资源消耗与响应延迟。

这里存在两个经常被混在一起的优化阶段。首先，**Pre-aggregation** 把明细数据提前汇总成按日期、品牌或商品组织的较小数据表，从而降低每次 SQL 查询需要处理的数据量。其次，**Redis Cache-Aside** 将已经计算完成的查询结果缓存到 Redis；后续相同请求若命中缓存，就不再访问底层数据库。第一项优化减少单次查询的计算工作，第二项优化减少重复查询发生的次数。两者可以组合使用，但带来的性能收益必须分别衡量，否则容易把预聚合产生的加速错误归因于 Redis。

本研究的动机来自实际电商数据工程中的一种架构：销售或用户行为记录经批处理后生成 Aggregation Tables，分析服务再对热门查询结果使用 Redis 缓存，并在数据刷新后执行 Cache Invalidation。本文只模拟这一技术模式，不复现任何企业内部架构，也不使用企业私有记录。与之前的初步验证相比，本研究改用更贴近美妆业务、规模更大的公开数据，从而观察数据规模与业务查询复杂度是否改变 Redis 的价值。

### B. 问题定义与研究问题

缓存的效果不应该只看 Cache Hit Rate。假设一个查询直接访问已经建立索引的聚合表只需很短时间，而读取 Redis 涉及额外客户端/服务端通信、数据解码与可能的回源操作，那么即使大部分请求命中缓存，Redis 的整体 P95 Latency 仍可能更高。相反，如果后端聚合需要处理大量数据，或者复杂排名查询计算昂贵，缓存重复结果就可能更有价值。两种情况都值得报告，前提是使用相同业务请求、相同返回结果和可比较的计时边界。

本文提出三个 Research Questions：

**RQ1 — Pre-aggregation and Cache-Aside.** 对同一美妆电商分析查询，Raw SQL、Pre-aggregated SQL 与 Redis Cache-Aside 各自的 Query Latency 和 Backend Query Count 有何不同？

**RQ2 — Scale and Query Complexity.** 当原始 Event 数据从小规模扩展至全量，或者查询从 Brand Summary 变为 Top-20 Product Ranking 时，Redis 的增量收益是否发生变化？哪些成本决定其是否值得引入？

**RQ3 — Data Freshness.** 数据刷新后，TTL-only 与 Post-refresh Invalidation 对缓存结果的正确性、Stale Reads 和额外回源请求有何影响？

本研究的主要贡献不是开发一个新缓存算法，而是将真实美妆电商数据、三条可比较的查询路径与一个可验证的刷新场景结合起来，在有限的课程实验环境中明确区分性能、数据库负载与数据新鲜度。这也符合 NoSQL 系统选型的核心思路：选择数据库或缓存层应由具体业务需求和工作负载决定，而不是仅凭技术标签判断优劣。

## II. Background and Related Work（技术背景与相关研究）

### A. Redis 及 Cache-Aside Pattern

Redis 是支持 Key-Value 访问的内存数据系统。在本文中，Redis 并不替代 SQL 数据库，也不直接承担全量行为事件的权威存储；它仅保存 Analytics Service 已计算过的少量查询响应。缓存 Key 由业务查询类型、品牌、时间窗口及 Top-K 参数等构成，缓存 Value 为规范化后的指标或排名结果。将其视为派生数据意味着：即使 Redis 中没有某个 Key，系统仍可从权威数据源计算正确答案。

**Cache-Aside** 由应用程序而非数据库透明地控制缓存访问。对于每次查询，应用先执行 Redis `GET`；命中时读取并返回 Value；未命中时调用后端 SQL 查询，然后通过 Redis `SET` 保存结果，并设置 TTL。业务数据被更新后，应用再对受影响的 Key 执行 `DEL`。这一模式的优点是只缓存实际被请求的结果，并能通过应用逻辑决定哪些业务查询值得缓存；它的代价则是增加了额外系统调用、Cache Key 管理、故障回退以及数据一致性维护工作 [2]。

Redis 本身访问内存的速度较快，但“内存系统”并不等价于“任何场景下的请求端到端延迟更低”。在本实验采用的架构中，SQLite 是嵌入应用进程的数据库，而 Redis 是需要经客户端通信访问的独立服务。因此，比较时必须同时计算应用层的 Redis 访问开销和 SQL 路径开销，不能仅比较 Redis 服务端执行一个 `GET` 与 SQLite 扫描原始事件表的理论成本。

### B. Pre-aggregation 与 Query Result Caching 的区别

电商指标通常具有可以重复使用的分组粒度。例如先按 `event_date × brand` 汇总 Purchase Event Count 与 Purchase Value，便能用少量日级结果回答跨日期范围的品牌汇总问题；先按 `event_date × brand × product_id` 汇总，则能够在日期区间内再次聚合并计算 Top-20 Products。Pre-aggregation 降低每次读取的计算成本，却需要额外存储汇总表，并在原始数据新增或修正时维护这些表。

缓存进一步把某个“最终查询响应”存为一个 Key-Value 对。例如，相同的品牌和日期范围再次出现时，应用不必重新查询日级汇总表。但是缓存加速的潜在上限受到**被省掉的 Backend Query Cost** 限制：如果后端聚合本身已经很便宜，那么 Redis 即使实现很高的命中率，也可能只是用更贵的外部查询替代了一次廉价的进程内 SQL 查询。因此本研究把 Raw SQL、Pre-aggregated SQL、Redis 三者同时列为 Baseline，而不是只比较“有 Redis”和“没 Redis”。

### C. Cache Expiration、Invalidation 与 Consistency

**TTL（Time to Live）** 能够使某个缓存 Key 在设定时间后失效，却不保证在 TTL 有效期内数据库和缓存始终同步。例如上午生成的品牌购买金额被写入缓存后，后台在上午稍晚重新导入了一批真实 Purchase Events；如果 Cache Key 尚未过期，用户仍可能看到更新前的金额。这类返回值就是 **Stale Read**。

另一种方式是在刷新权威数据库及其 Aggregation Tables 成功提交之后，主动删除相关 Key。下一次查询会发生 Cache Miss、回源 SQL 并重新填充 Redis。主动失效通常能够缩短串行流程中的旧值窗口，但需要追踪受哪些业务维度影响的缓存，而且刷新与删除分属两个系统，不能简单视为同一原子事务。Meta Engineering 的缓存一致性案例进一步说明，并发 Cache Fill 与 Invalidation 的交错可能让旧值重新进入缓存 [3]。本文的主要刷新实验限定为受控串行操作，不声称已经解决生产级并发竞态。

上述问题属于缓存**数据新鲜度与业务正确性**，不能直接等同于 CAP Theorem 中在网络分区条件下的强一致性与可用性不可能性。Gilbert 与 Lynch 的理论强调分布式系统在故障条件下需要明确一致性保证和响应保证之间的取舍 [4]；本文将这一广义设计思想用于解释缓存层的实际权衡，但不会利用单机测试去“验证 CAP 定理”。

## III. Dataset and Application Requirements（数据集与业务需求）

### A. 数据来源：REES46 Cosmetics E-Commerce Events

本文拟采用 **REES46 / Kaggle 的 *eCommerce Events History in Cosmetics Shop***，该数据集来自真实美妆电商网站的用户行为记录，公开说明覆盖 2019 年 10 月至 2020 年 2 月，规模约为 2,000 万条 Events [1]。原始数据按月份提供，并包含事件发生时间、产品、品牌、价格及用户会话等字段。与此前用于方法验证的英国礼品零售数据相比，该数据集不仅规模更大，而且具有真实的 `brand` 字段，更适合模拟美妆品牌分析报表。

需要特别指出，**REES46 是 Event-level Dataset，不是完整订单明细数据库**。一行 `purchase` 代表一个购买行为事件，而不必然等同于一张完整订单；同一会话也可以对应多个购买事件。由于缺少可靠的独立订单 ID、商品数量与完整付款记录，本文不计算正式意义上的 Order Count、Average Order Value（AOV）或财务口径 Net Sales。本文统一使用两个更准确的指标：

- **Purchase Event Count**：满足过滤条件且 `event_type='purchase'` 的事件行数；
- **Observed Purchase Value**：相同 Purchase Events 的 `price` 数值之和，表示数据集观察到的购买事件金额，而非经财务确认的净收入。

原始 `price` 的币种若未被官方数据说明明确标注，论文不会自行解释为美元。实际实验将在 Data Audit 阶段检查价格小数精度、无效值与异常值，再确定金额如何标准化。对于没有 `brand` 的事件，会记录缺失比例，并说明是否将其归入 `unknown` 或从以品牌为条件的查询中排除。

核心字段及用途如下。

| 原始字段 | 含义 | 研究用途 |
|---|---|---|
| `event_time` | UTC 时间戳 | 构建 `event_date` 与时间范围 |
| `event_type` | view / cart / purchase 等事件类型 | 核心购买分析筛选 `purchase` |
| `brand` | 品牌名称，可能缺失 | Brand-level 查询 |
| `product_id` | 商品标识 | Top-20 Product Ranking |
| `price` | 事件对应商品价格 | Observed Purchase Value |
| `category_code` | 商品类目代码，可能缺失 | 数据审计与后续扩展 |
| `user_id`, `user_session` | 用户和会话标识 | 数据质量检查，不当作订单 ID |

该数据集约 2,000 万行的规模是发布方的概述值，而不是本文已完成审计的精确数量。正式结果应记录实际下载文件数量、每月有效行数、Purchase Events 比例和清洗后的样本规模。Kaggle 的字段说明对事件类型有个别表述不一致之处，因此实验将以实际文件内容的 Data Audit 为准，而非预先假定每个文件中各类型事件的比例。

### B. Application Requirements

系统面向两个典型 Analytics Requests。第一个请求由用户提供 `brand`、`start_date` 和 `end_date`，返回这一日期范围内的 Purchase Event Count 与 Observed Purchase Value。第二个请求增加 Top-K 商品排名要求：在同一日期区间内，对品牌下的 `product_id` 按购买事件金额降序排序，返回前 20 个产品及其对应指标。所有日期窗口使用统一的半开区间 `[start_date, end_date)`，避免不同路径出现一天的边界偏差。

围绕这些业务需求，系统需要满足四项功能约束：首先，三条查询路径必须产生相同数值及 Top-20 排序；其次，Redis Cache Miss 或 Redis 无法访问时仍能够从 SQLite 回源；再次，数据刷新后能够按照选定策略处理缓存中的旧结果；最后，系统必须记录每条请求路径的 End-to-End Latency、实际 Backend SQL Calls、Cache Hits/Misses 和正确性检验结果。本文研究的是 Redis 缓存作为系统组件的收益和代价，不扩展实现前端 Dashboard 或企业级云工作流。

### C. 为什么同时研究 Data Size 和 Query Complexity

原始事件量扩大，通常会增加 Raw SQL 需要处理的潜在记录数；但是，它未必同比增加 Pre-aggregated SQL 的负担。预聚合表的行数取决于日期、品牌和商品维度的不同组合数量，而不仅取决于原始事件总数。因此，**仅将原始表从 50 万行增加到 2,000 万行，并不能保证 Redis 比预聚合 SQLite 更快**。为了区分两个因素，本文同时改变 Data Size 与 Query Complexity，并测量两类 SQL 查询的真实执行成本。这样，即使结果显示 Pre-aggregation 仍然足够快、Redis 没有实现加速，也能够给出有意义的设计解释。

## IV. System Design（系统设计）

### A. 数据存储与预聚合模型

实验系统由公开 CSV、SQLite 和 Redis 构成。Python 程序负责逐块导入、数据清洗、业务查询、缓存管理与性能测量。SQLite 是 Source of Truth，保存 Raw Events 以及由其派生的两类 Aggregation Tables；Redis 仅保存最终查询响应。这样的设计既保留了真实数据与预聚合查询的主要流程，也避免引入 BigQuery、PySpark 或外部云服务器，使实验重点集中在 NoSQL 缓存层。

系统拟包含三个核心数据表：

**`events_raw`** 保存可追溯的原始事件，至少包括事件时间、事件日期、事件类型、品牌、商品 ID 与金额数值。导入时保留源文件与行位置标识，用于检查重复导入；正式测试将创建合理索引，避免为了衬托 Redis 而故意让 Raw SQL 缺少索引。

**`daily_brand_metrics`** 按 `(event_date, brand)` 聚合，只统计购买事件数量和购买事件金额。它用于回答 Q1，不需要重复读取完整 Event 表。

**`daily_brand_product_metrics`** 按 `(event_date, brand, product_id)` 聚合，保留每个商品每天的购买事件数量和金额。Q2 查询跨日期再次汇总产品并排序，返回 Top-20。与 Q1 相比，它可能涉及更多行、分组和排序，但其查询成本高低仍需由实测决定。

两张汇总表都必须从同一套已清洗的 Raw Events 计算，确保 Raw SQL 与 Pre-aggregated SQL 在口径上保持一致。针对不同规模，将分别构建独立 SQLite 数据库文件及独立 Redis 命名空间，避免较大数据集的缓存结果污染较小数据集测试。数据加载完成后，将使用 SQLite `EXPLAIN QUERY PLAN` 检查索引是否实际被利用 [5]。

### B. 三条 Query Paths

本文同时评估三个 Baselines：

| 方法 | 读取路径 | 主要作用 |
|---|---|---|
| **B0 — Raw SQL** | 从 `events_raw` 直接执行过滤、聚合与排序 | 代表未预计算时的查询成本 |
| **B1 — Pre-aggregated SQL** | 从日级 Aggregation Tables 查询 | 衡量 Pre-aggregation 本身带来的改善 |
| **B2 — Redis Cache-Aside** | Redis Hit 返回缓存；Miss 时使用 B1 并缓存 | 衡量 Redis 相对 B1 的增量价值 |

对于任一业务请求，B0、B1、B2 使用相同品牌和日期条件，输出相同的指标字段、数值单位与排序方式。B2 在 Cache Miss 时只调用 B1，不能改用不同 SQL，以免把查询算法差异混入缓存效果。为了实现公平的 End-to-End Comparison，SQL-only 路径与 Redis 路径都应包含相同层级的应用处理及必要的结果序列化，而不只是比较 SQLite 的纯 SQL 执行时间与 Redis 的完整请求时间。

Cache Key 必须包含数据规模、查询类型、规范化品牌、时间范围，以及 Q2 的 `k` 值。不同版本的数据若可能共存，还需要在实验隔离或缓存命名空间中明确版本。缓存响应可序列化后存为 Redis String，性能实验默认设置固定 TTL（计划为 300 秒）。TTL 的多参数扫描不作为本次研究重点，以免进一步扩大实验矩阵。

### C. Refresh 与 Cache Invalidation 的设计

缓存的 Value 是由数据库计算出的派生结果，而不是原始事实。系统完成数据刷新之后，即使 SQL 表已经是最新状态，Redis 仍可能存在过期前的旧结果。为了检查这个问题，本文将一部分**真实的 REES46 Purchase Events** 暂缓导入：初始批次形成第一版数据快照并预热缓存，后续再导入保留批次、更新 Aggregation Tables 并 Commit。测试会事先挑选确实受到新批次影响的 Brand/日期 Query Keys，避免出现“数据确实变了但测试 Key 根本没变”的无效对比。

接下来比较两种策略。**P1 — TTL-only** 在数据库更新后不主动删除缓存，而是立即读取仍在有效期内的旧 Key。**P2 — Post-refresh Invalidation** 在数据库提交后，对受影响 Key 执行 `DEL`，让下一次查询重新从 B1 获取结果。为避免 TTL 自然到期干扰结果，该测试将使用比数据刷新过程更长的 TTL，并在读取前检查 Key 是否仍有效。两种策略需要从可比较的相同初始数据库及缓存快照开始，而不是把 P1 的更新状态直接当作 P2 的全新试验条件。

本实验将以刷新后的 SQLite 结果作为 Ground Truth，记录哪些 Key 返回了 Stale Data、删除缓存后是否恢复正确，以及 Cache Miss 带来的请求成本。该串行验证能够解释 Invalidation 的作用，但不证明复杂并发情况下不会发生 Cache Stampede 或 Cache Fill Race。对这些未覆盖的失效模式，论文将在 Limitations 中说明。

## V. Experimental Methodology（实验方法）

### A. 数据审计与规模设置

大型实验采用三个相互嵌套的数据规模：**S ≈ 0.5M Events**、**M ≈ 5M Events** 和 **L = Full REES46 Dataset**（约 20M，实际数量以审计为准）。这三个规模全部从同一批真实事件中提取，不使用生成的模拟订单。为避免按 CSV 前 N 行截取导致不同规模覆盖不同月份，抽样将依据稳定的源文件与行号标识进行 Hash-based Sampling；同一规则下 S 应为 M 的子集，M 应为 L 的子集，并让各规模尽量覆盖相同的月份分布。

正式导入前，首先审计每个 CSV 的记录数、起止日期、`event_type` 比例、品牌缺失比例、价格非法值及重复情况。由于本研究只在购买事件上计算价值指标，还要分别报告 **Total Events** 与 **Valid Purchase Events**；不能把 20M 总行为事件直接解释成 20M 购买记录。对于非整数金额，将在统一精度规则下进行累加与结果核对，不能因为浮点舍入差异而错误判定三条路径的结果不一致。

### B. Query Templates

**Q1 — Brand Purchase Summary（Simple Query）**：输入品牌与日期范围，返回该区间的 Purchase Event Count 和 Observed Purchase Value。B0 对 Raw Events 直接筛选后 `COUNT`/`SUM`；B1 将 `daily_brand_metrics` 中相同品牌及日期范围的日级指标相加；B2 命中缓存时直接返回，未命中时调用 B1。

**Q2 — Top-20 Products（Complex Query）**：输入品牌与日期范围，按每个 `product_id` 的 Observed Purchase Value 排序，返回前 20 个商品以及各自的 Purchase Event Count。B0 在 Raw Events 上按商品执行分组和排序；B1 使用 `daily_brand_product_metrics` 跨日汇总后执行相同的 Top-K 排名；B2 缓存最终排名结果。对于金额并列的商品，三条路径统一采用 `product_id` 升序作为 Tie-breaker，确保输出完全可比较。

两类查询的主实验优先使用真实数据中存在购买记录的固定 30 天窗口。如果全量导入后资源允许，还可在 Q2 上增加不同日期长度的补充分析；这属于可选 Extension，不影响主研究问题。

### C. Experiment 1 — Performance × Data Scale × Query Complexity

实验矩阵包含 **3 个 Data Sizes × 2 个 Query Templates × 3 个 Query Paths = 18 组配置**。每种配置拟重复至少三轮；先用 100 次请求进行 Smoke Test，正式运行可使用 1,000 次请求/轮的相同 Workload。对全量 Raw SQL，如果执行时间过高，需要事先为三条路径共同确定同一批较小请求序列并明确报告，而不能只减少 Raw SQL 的次数后仍把三者 P95 放在同一张表中比较。

Query Workload 将使用真实数据中确有结果的 Brand/Date 组合，但请求访问顺序由研究者按固定 Seed 构造，以模拟 Dashboard 中部分热门报表被反复访问的情形。生成的是**查询请求序列，不是模拟商品、订单或事件**。本实验没有真实用户 Dashboard 请求日志，所以所选 Hot-Key 比例只能作为实验假设，而不能被描述为真实业务访问分布。不同 Query Paths 必须使用同一份已保存的请求序列、相同返回字段和相同计时边界，并对运行顺序进行轮换。

每种配置记录 End-to-End P50/P95 Latency、实际 Backend SQL Query Count，以及 Redis 的 Hit/Miss 数量。必要时进一步拆分 Redis GET、Cache Hit、Cache Miss、SQLite Query 和 Redis SET 的应用侧耗时，用于解释延迟差异。测试在固定硬件与 Redis 部署方式下进行，复用数据库连接和 Redis Connection Pool；SQLite 数据导入、索引构建及聚合表更新不与性能测试同时执行。除了延迟，还记录数据库文件规模与 Redis Memory Usage，以便讨论性能改善是否伴随额外资源成本。

比较有两个层次。**B0 → B1** 回答预聚合能够减少多少 SQL 计算；**B1 → B2** 则回答 Redis 是否在已经优化的 SQL 之上进一步降低延迟和数据库负载。对于 Redis，需要同时报告总体 P95 与 Hit/Miss 分别的延迟，防止只选择最快的 Cache Hit 结果。较高的 Cache Hit Rate 可以降低 Backend Query Count，但不构成 P95 必然改善的证据。

### D. Experiment 2 — Data Refresh and Freshness

选择 M 规模建立独立的 Refresh Test Database，将部分真实 Purchase Events 作为后续更新批次。先从初始数据库中计算并缓存一批确实会受到更新影响的 Q1/Q2 Query Keys，再完成第二批数据导入与聚合表刷新。之后比较 P1（TTL-only）和 P2（Post-refresh Invalidation）在 TTL 尚未到期时返回值是否与最新 SQLite 真值一致。

指标包括 `Affected Keys`、`Stale Read Count`、`Fresh Read Count`、`Cache Hits/Misses after Refresh`、`Invalidation Time` 与 `Refill Latency`。实验的首要验证标准是结果正确性，而不是缓存是否产生漂亮的加速。为了排除错误比较，还需要确认刷新确实改变了每个测试 Key 对应的业务指标，并保留刷新前与刷新后的 SQL 值作为证据。

### E. Correctness、Reproducibility 与 Threats to Validity

在任何计时之前，先对每个数据规模的一组不同 Brand/Date Keys 逐项比较 Raw SQL 与 Pre-aggregated SQL 的查询结果，再验证 Redis Cache Hit 与 Cache Miss 返回的内容一致。对于 Q2，除了指标数值，还需核对 Top-20 商品顺序。结果一致性是进入 Benchmark 的前置条件；如果 Raw SQL 与 Pre-aggregation 不一致，则性能数字不具备可解释性。

本研究存在几项预期限制。首先，SQLite 是本机嵌入式数据库，不能代表远程数据仓库的通信开销、并行执行能力和查询成本；Redis 是否加速因而与部署架构紧密相关。其次，REES46 是用户行为事件数据，并不支持严格的订单收入、AOV 或财务报表结论。再次，研究者构造的重复访问 Workload 不能推断真实 Analytics 用户的 Cache Hit Rate。最后，单机环境下的三轮重复只能反映特定设置下的运行波动，不能自动外推到高并发或生产级分布式系统。

## VI. Preliminary Findings and Results Plan（初步发现与结果安排）

### A. 已完成的 Pilot Study：为何需要扩大实验范围

**本小节是过渡性内容，只报告此前 UCI Online Retail 实验；REES46 实测完成后将从论文正文删除。** 在先前约 54 万条英国电商交易明细的本地原型中，使用固定 1,000 次重复请求比较 Raw SQL、Pre-aggregated SQL 和 Redis Cache-Aside。Redis 每轮命中 846 次、未命中 154 次，因而减少了 84.6% 的 SQLite 查询，但端到端 P95 没有下降。原有报告给出的三轮实测范围为：Raw SQL **0.404–0.543 ms**，Pre-aggregated SQL **0.050–0.088 ms**，Redis Cache-Aside **1.562–1.791 ms**。另外的应用侧诊断显示，仅 Redis GET 的 P50 通常已有约 **0.6 ms**，高于一次已索引预聚合 SQLite 查询的耗时。

该结果的意义不是“Redis 没有价值”，而是揭示了一个需要进一步研究的边界：若被缓存的查询已经廉价，Redis 的独立服务访问成本可能超过它所省去的 SQL 计算。先前实验也通过受控数据刷新验证：在特意选取的 10 个受影响 Key 上，TTL-only 返回旧值 10/10；Post-refresh Invalidation 后返回新值 10/10。此结果仅证明所选 Key 在串行刷新测试中的行为，既不是生产流量的 Stale Read Rate，也不是 REES46 的刷新结果。

正是上述现象促使本研究扩大数据规模并增加更复杂的商品排名查询。研究目的不再是简单证明“Redis 比 SQL 快”，而是识别 Redis 的边界条件：**什么情况下 Pre-aggregation 已经足够；什么情况下后端复杂查询、重复访问与缓存开销之间的平衡可能改变**。

### B. REES46 Large-Scale Results（待实验后填写）

本节将在实际运行后分别报告：(1) S/M/L 三个规模下 Q1、Q2 的 B0/B1/B2 P50/P95；(2) Redis Cache Hit/Miss、Backend SQL Calls 与缓存内存开销；(3) Q2 的 Query Complexity 是否明显增加 B1 的执行成本；(4) TTL-only 与 Invalidation 刷新后的正确性结果。所有性能结论均来自真实运行结果，而非假设或 Pilot Study 数值。

结果将围绕两种有可能出现的现象进行解释。第一种是 Raw SQL 随数据规模增加显著变慢，但预聚合表仍使 B1 很快，因此 B2 依旧没有延迟优势。第二种是某些复杂查询的 B1 成本足够高，使热门请求在 Redis Hit 后获得增量收益。两者均是可接受的研究结果；论文应解释观测到的原因，而不应为了支持 Redis 而调整工作负载或省略不利数据。

## VII. Discussion（讨论：拟围绕的论证）

### A. Backend Load 与 End-to-End Latency 是不同目标

Cache-Aside 的直接效果之一是把重复的数据库读取转换为缓存读取。当 Cache Hit Rate 较高时，Backend SQL Calls 可能明显减少，但这并不保证用户看到更低的延迟。对于廉价的预聚合查询，缓存增加的客户端通信、Redis GET、解码以及 Miss 后 SET 可能抵消节省的 SQL 工作。对于复杂的、后端成本较高的查询，重复计算的节省可能更大。大规模实验将通过 B1 与 B2 的**同路径口径**对照，而不是通过 Raw SQL 与 Redis 的直接对比来判断缓存的增量收益。

另一个需要注意的问题是数据规模与聚合后数据规模的不同增长速度。2000 万条行为事件可能只形成数量相对有限的日级品牌汇总行。因此，更大的 Raw Dataset 并不自动意味着 Query Result Cache 更有效。Q1 与 Q2 的比较能够检验：带有产品分组与排名的查询是否更容易触及缓存值得使用的门槛。无论结果如何，都需要报告 Pre-aggregation 自身的贡献，而不是把所有收益归因于 Redis。

### B. Freshness、Invalidation Granularity 与运维成本

在报表数据按批次刷新时，业务通常希望新数据提交后能够尽快可见。TTL-only 使用简单，且最终会在 Key 到期后回源；但在有效期内可能继续展示旧数据。Post-refresh Invalidation 则减少了受控刷新后的 Stale Read 风险，却同时增加了 Cache Miss、缓存重建与失效范围管理成本。若为了实现简单而删除整个命名空间，未受影响的报表也会重新查询数据库；若只删除受影响的 Key，又需要维护查询参数与更新数据之间的依赖关系。

Redis 在本系统中使重复读取、TTL 管理以及失效操作更容易实现；困难主要来自它与 SQLite 之间的状态协调，以及缓存结果的正确性验证。对于完整生产系统，还需要考虑并发读写、缓存击穿、故障重试和多实例同步等问题，但这些问题不应被尚未实施的串行实验错误地宣称为已经解决。

### C. Database Choice 与研究范围

本项目选择 Redis 是因为它适合保存可通过确定性 Key 访问的短小查询结果，且能直接设置 TTL 和删除 Key；选择 SQLite 是因为它在本机可重复运行并支持原始查询、索引与预聚合表。这个组合能分析**缓存设计是否值得**，但无法全面模拟数据仓库的分布式计算或跨网络调用成本。若实验发现本机预聚合 SQLite 已经满足延迟需求，那么完全不增加 Redis 也可能是合理的设计结论。相反，若复杂或热门查询体现了明显收益，则仍须结合真实部署成本、更新频率和工作负载判断是否值得采用 Redis。

## VIII. Conclusion（初稿性结论，待 REES46 结果更新）

本文提出了一种面向真实美妆电商行为数据的 Redis Cache-Aside 评估框架：由 Raw Events 产生日级 Pre-aggregation，之后比较不使用预聚合、使用预聚合以及在预聚合之上加入 Redis 的三种查询路径，并通过真实事件分批更新检查缓存新鲜度。与单纯比较“Redis 快不快”相比，这种设计能够将 SQL 计算优化、缓存命中收益和缓存自身开销分开讨论，也能通过业务指标的正确性检验避免错误加速结论。

先前小规模原型提示：缓存可能显著减少 Backend Queries，却无法改善极快的本机 SQL 查询延迟。REES46 主实验将进一步检验这一现象在更大的真实美妆事件集、更复杂的商品排名查询以及数据刷新场景下是否仍然成立。最终结论将以 REES46 的实际测量和正确性验证为依据，而不会预先假设 Redis 一定带来性能优势。

## References

[1] REES46, “Free Datasets with eCommerce Behavior Data,” *REES46 Datasets*. [Online]. Available: https://rees46.com/en/datasets. See also M. Kechinov, “eCommerce Events History in Cosmetics Shop,” *Kaggle*. [Online]. Available: https://www.kaggle.com/datasets/mkechinov/ecommerce-events-history-in-cosmetics-shop.

[2] Redis, “Redis cache-aside,” *Redis Documentation*. [Online]. Available: https://redis.io/docs/latest/develop/use-cases/cache-aside/.

[3] Meta Engineering, “Cache made consistent,” Jun. 8, 2022. [Online]. Available: https://engineering.fb.com/2022/06/08/core-infra/cache-made-consistent/.

[4] S. Gilbert and N. Lynch, “Brewer’s conjecture and the feasibility of consistent, available, partition-tolerant web services,” *ACM SIGACT News*, vol. 33, no. 2, pp. 51–59, 2002.

[5] SQLite, “EXPLAIN QUERY PLAN,” *SQLite Documentation*. [Online]. Available: https://www.sqlite.org/eqp.html.

[6] D. Chen, “Online Retail,” *UCI Machine Learning Repository*, 2015, doi: 10.24432/C5BW33. [Online]. Available: https://archive.ics.uci.edu/dataset/352/online+retail.

---

### 本次修订说明（非论文正文，最终提交时删除）

- 已把研究主体从 **UCI 礼品电商**切换为 **REES46 Cosmetics Events**；新的 Abstract、Introduction、Dataset、System Design 与 Methodology 不再以小实验为结论中心。
- 已把 UCI 中的 `Country / StockCode / Order Count / AOV` 改为适用于 REES46 的 `Brand / Product ID / Purchase Event Count / Observed Purchase Value`。不会把 Event 数据伪装为完整订单数据。
- 保留 **Raw SQL / Pre-aggregated SQL / Redis Cache-Aside** 三种路径，新增 **Q1 简单汇总与 Q2 商品排名**，以及 **0.5M / 5M / Full** 三个规模；这些目前属于计划，尚未写成已完成的事实。
- 已将 UCI 实测结果浓缩到 **VI-A Preliminary Findings**，清楚标注为过渡性 Pilot Study。REES46 完成后可以整节删除 VI-A，并用 VI-B 中的真实结果替代，不影响前面章节结构。
- 不包含 Python 或 SQL 脚本；IEEE References 已放在文末。正式提交仍需翻译为英文、按教师指定的 IEEE 模板排版，并核实页数不少于 5 页正文（不含 References）。
