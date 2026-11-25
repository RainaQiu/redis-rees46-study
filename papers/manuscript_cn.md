# 面向美妆电商分析的 Redis Cache-Aside 设计与评估

## 摘要

美妆电商分析需要反复执行品牌汇总和商品排名查询。预聚合减少单次查询的计算量，结果缓存则复用已完成的响应。本文使用 REES46 的 2,069 万条真实事件，比较原始 SQL、预聚合 SQL 和预聚合加 Redis Cache-Aside 三条路径，考察三个数据规模、两类查询及不同时间窗口下的表现。缓存命中率为 97% 时，每轮后端调用由 1,000 次降至 30 次，但六个规模与查询组合中，五个组合的配对 P95 变化中位数仍为正。全量商品排名查询的配对变化中位数为 −39.24%，轮次间波动较大；窗口实验中，配对变化由 7 天的 +136.89% 转为 90 天的 −62.28%。另一个刷新实验导入了 31,038 条留出购买事件。20 个受影响键在缓存有效期内均返回旧值，精确失效并回填后恢复更新结果。研究表明，Redis 的增量价值取决于预聚合后剩余的查询成本，以及数据更新后缓存结果的维护方式。

关键词— Redis，Cache-Aside，电商分析，预聚合，查询性能，缓存失效。

## I. 引言

电商团队需要持续观察销售和商品表现。运营人员可能查询某个品牌过去一个月的购买金额和购买事件数，也可能要求列出同一时期排名前 20 的商品。这些请求会随着多人打开同一报表、刷新页面或执行定时报表任务而重复发生。每次都从原始事件中筛选、分组和求和，会重复计算已有结果。分析数据库中的查询驱动缓存研究 [1]，以及大型键值存储的工作负载分析 [2]，都说明了重复访问对数据服务设计的重要性。

预聚合将事件明细整理为按日期、品牌或商品组织的较小表；Redis Cache-Aside 则保存已经计算完成的查询响应。Facebook 的 Memcache 系统 [3] 和 CacheLib [4] 展示了缓存在应用服务中的作用。两种优化对应不同层次：预聚合降低每次查询的计算量，缓存减少重复执行查询的次数。因此，二者的贡献需要分别衡量。这一区分也与物化聚合 [5] 和查询表达式复用 [6] 的研究思路一致。

命中率不足以完整描述缓存的性能。FIFO 缓存替换研究区分了缓存效率与访问路径开销 [7]，Catalyst 则分析了缓存管理本身的成本 [8]。当有索引的汇总查询已经很快时，Redis 通信和响应处理可能比省去的 SQL 计算更昂贵；需要较多分组和排序的查询，则可能获得更大的复用收益。

本文围绕三个研究问题展开：

RQ1——预聚合与 Cache-Aside。 对相同的美妆电商分析请求，原始 SQL、预聚合 SQL 和 Redis Cache-Aside 的查询延迟及后端调用次数有何差异？

RQ2——规模与查询复杂度。 当事件规模扩大，或查询由品牌汇总变为 Top-20 商品排名时，Redis 的增量收益如何变化？哪些成本决定缓存是否值得引入？

RQ3——数据新鲜度。 数据刷新后，仅依赖存活时间（Time to Live，TTL）的策略与提交后主动失效，对响应正确性、旧值读取和额外回源有何影响？

本文研究一种将行为事件汇总为日级表、再通过 Redis 保存常用分析结果的数据架构。实验使用真实美妆电商事件，以相同请求比较三条读取路径，并观察批量刷新后的缓存响应，将查询延迟、后端调用和数据新鲜度联系起来。

## II. 技术背景与相关工作

### A. Redis 与 Cache-Aside

Cache-Aside 由应用先读取缓存，未命中时查询数据库，再将响应写入缓存并设置 TTL。Redis 官方文档给出了这一应用侧管理模式 [9]。缓存保存的是可由数据库重新计算的派生结果。

缓存也可以位于最终响应之前。Predicate Caching 在云数据仓库中复用查询相关的中间数据 [1]；MinMaxCache 复用适合时间序列可视化的汇总结果 [10]。两者将可复用状态放在不同的计算阶段，本文则缓存具体品牌与日期条件对应的完整响应。在分析输入缓存方面，HPCache 按潜在查询加速收益而非仅按访问频率配置缓存 [11]，也体现了结合底层查询成本评估缓存的必要性。

### B. 预聚合与查询结果复用

物化聚合通过增加存储和维护工作降低查询成本，数据立方体研究对此进行了系统讨论 [5]。后续研究进一步结合共享表达式与物化视图复用 [6]；Noria 则为 Web 应用维护部分物化的查询状态 [12]。这些工作为区分日级汇总与 Redis 最终结果缓存提供了背景。

源数据变化时，预计算状态也需要更新。DBToaster 通过高阶增量处理维护视图 [13]，F-IVM 将因子化计算与增量维护结合起来 [14]。本文使用品牌日表回答范围汇总，使用品牌商品日表支持排名；刷新时先更新这两类汇总，再处理依赖它们的缓存键。

### C. 到期机制与缓存一致性

到期和主动失效对应不同的维护方式。Hasslinger 等综述了 TTL 模型与缓存策略的评价成本 [15]。TTL 在设定时间后淘汰键，主动失效则响应数据源的变化。Meta 的案例分析了失效通知与并发填充的交错 [16]；CausalMesh 研究无服务器计算中缓存状态的因果保证 [17]，An 等则讨论缓存的单调性与一致性 [18]。这些工作将新鲜度视为存储与协调共同作用的结果。Gilbert 与 Lynch 的研究提供了网络分区下的一致性和可用性框架 [19]。本文通过依次执行数据库刷新和缓存读取，观察响应的新旧变化。

## III. 数据集与应用需求

### A. REES46 美妆事件

实验采用 REES46 美妆电商数据，公开覆盖时间为 2019 年 10 月至 2020 年 2 月 [20]。对五个月 CSV 的审计得到 20,692,840 条事件，其中 1,287,007 条为购买事件。各月事件数依次为 4,102,283、4,635,837、3,533,286、4,264,752 和 4,156,682。

导入时将时间统一为 UTC 日期，规范品牌名称，并将缺失品牌归入统一的未知类别。价格乘以 100 后精确转换为整数，用于聚合。审计记录了 8,757,117 条品牌缺失和 131 条负价格事件，这些事件均保留在数据中。本文使用购买事件数及观察购买金额两个指标，后者定义为所选购买事件的价格和。

以源文件和行号为身份进行确定性哈希抽样，构建 S、M、L 三个嵌套规模。各规模均覆盖五个月。实测事件数及日级表行数见表 I。

**Table I. 数据规模及日级表行数**

| 规模 | 事件数 | 购买事件 | 品牌日表 | 商品日表 |
| --- | --- | --- | --- | --- |
| S | 499,293 | 30,978 | 6,257 | 29,856 |
| M | 4,998,564 | 310,975 | 15,346 | 247,625 |
| L | 20,692,840 | 1,287,007 | 21,863 | 737,673 |

### B. 业务查询

Q1 返回指定品牌和日期范围的购买事件数与观察购买金额。Q2 在相同条件下按商品分组，返回购买金额最高的 20 个商品，同金额时按数值型商品标识升序排列。日期统一使用半开区间 [start, end)。

两类查询具有不同的计算要求。Q1 对品牌日指标求和；Q2 需要跨日期合并商品记录，再对汇总结果排序。三条路径返回相同的指标、排序和响应结构。

## IV. 系统设计

### A. 存储与读取路径

系统由 SQLite 存储、Python 查询服务和 Redis 结果缓存组成。SQLite 保存原始事件及两张日级汇总表。品牌表按日期与品牌分组，商品表在此基础上增加商品维度。各表建立与筛选条件对应的索引，构建后收集数据库统计信息，并通过 EXPLAIN QUERY PLAN 检查访问路径 [21]。

**Table II. 三条读取路径**

| 路径 | 访问数据 | 比较目的 |
| --- | --- | --- |
| B0 | 原始事件 | 未预计算的成本 |
| B1 | 日级汇总 | 预聚合效果 |
| B2 | Redis；未命中读 B1 | 缓存增量效果 |

B0 与 B1 的比较衡量预聚合的作用，B1 与 B2 的比较衡量 Redis 的增量效果。B2 未命中时始终调用同一个 B1 查询。缓存键包含数据规模、查询类型、规范化品牌、日期范围和排名参数；值为序列化后的最终响应。不同实验组使用独立命名空间。

### B. 刷新与失效

新鲜度实验从 M 的购买事件中确定性留出一部分数据。系统先基于初始快照填充缓存，再在同一个 SQLite 事务中导入留出事件并更新两张汇总表。

提交后先读取尚未主动失效的键，再删除受影响键，观察首次回源和后续命中。这一顺序使旧缓存与刷新后的响应都对应同一个提交后数据库状态。所选键在初始快照上均非空，且导入后响应改变；Q2 的 Top-20 响应也满足这一条件。

## V. 实验方法

### A. 实验环境与计时

实验在配备 Intel Core Ultra 7 155H 处理器和 32 GB 内存的 Windows 工作站上完成。SQLite 在 Python 服务内执行，Redis 7 部署于本机 Docker 容器。服务复用数据库连接和 Redis 连接池。三条路径使用相同的索引数据库、响应形式和计时边界，端到端延迟包含查询或缓存访问以及响应序列化。完整软件版本和数据库配置见配套复现说明。

性能测量前先比较原始、预聚合和缓存响应，核对计数、整数金额、商品顺序及序列化结果。每组执行 20 次预热后，按相同顺序重放 1,000 次计时请求。计时前移除预热产生的缓存值，SQLite 连接保持打开，各轮轮换读取路径的执行顺序。

### B. 性能工作负载

主矩阵包含三个数据规模、两类查询及三条路径。选择数据覆盖范围内的 30 个有效 30 天查询键，以固定种子生成重复访问序列：其中 6 个为热键，每连续 100 个请求包含 70 次热键访问和 30 次其余键访问。所有路径重放同一序列。

主结果采用完整覆盖工作负载 C3b 的五轮测量，共 90,000 次计时请求和 1,800 次预热请求。其候选窗口在随机选择前先过滤为结束时间不晚于 2020 年 3 月 1 日。此前三轮 C3 保留为日期覆盖的敏感性对照。性能实验 TTL 为 300 秒。

补充实验 C4 固定 L 与 Q2，比较截至 2020 年 3 月 1 日的 7 天和 90 天窗口。两者使用相同的 30 个品牌和访问顺序，每条路径各执行三轮，用于观察处理更长日期范围后的表现。

### C. 指标与刷新流程

每轮根据计时请求计算 P50 和 P95，再报告轮次中位数及实测范围。Cache 与 Preagg 的 P95 按同轮计算 100 × (P95_Cache / P95_Preagg − 1)，随后对配对变化求中位数；负值表示缓存路径更快。后端减少率为 1 减去缓存路径的 SQL 调用数与计时请求数之比。

刷新实验从 M 中留出 31,038 条购买事件，占其购买事件的 9.98%。初始快照包含 279,937 条购买事件，回补后恢复为 310,975 条。Q1、Q2 各选 10 个受影响键，以 3,600 秒 TTL 填充。提交后比较缓存响应与最新 SQL 真值，再执行精确删除、回填和再次读取，记录旧值数、删除键数、后端调用、失效耗时及剩余 TTL。

## VI. 实验结果

### A. 不同规模与查询的延迟

每个规模的 60 项跨路径检查全部通过。主矩阵和窗口实验均未记录请求错误或响应差异。表 III 给出五轮 P50、P95 的中位数。

**Table III. P50 / P95 五轮中位数（ms）**

| Scale/Q | Raw | Preagg | Cache |
| --- | --- | --- | --- |
| S/Q1 | 0.134 / 1.237 | 0.041 / 0.161 | 1.288 / 9.362 |
| M/Q1 | 1.476 / 9.659 | 0.082 / 0.162 | 1.428 / 9.710 |
| L/Q1 | 7.407 / 69.164 | 0.079 / 0.163 | 1.211 / 3.822 |
| S/Q2 | 0.339 / 2.162 | 0.251 / 1.583 | 1.414 / 12.083 |
| M/Q2 | 2.047 / 12.808 | 0.785 / 5.970 | 1.506 / 10.909 |
| L/Q2 | 3.676 / 29.288 | 0.925 / 4.410 | 0.930 / 4.838 |

Q1 的 Raw P95 从 S 的 1.237 ms 增至 L 的 69.164 ms，而 Preagg 在三个规模中均接近 0.16 ms。L 的 2,069 万条事件汇总为 21,863 条品牌日记录，使 Q1 能够在较小的关系上完成计算。加入 Redis 后，三个规模的 Q1 延迟均高于 Preagg。

Q2 在预聚合后仍保留较多分组与排序工作。S、M、L 的 Preagg P95 中位数分别为 1.583、5.970 和 4.410 ms。Cache 在 S、M 上较慢，在 L 上两条路径的中位数较为接近。图 1 同时展示路径中位数及轮次范围。

![p95_main](figures/p95_main.png)

### B. 配对变化与后端调用

**Table IV. Cache 相对 Preagg 的配对 P95 变化（%）**

| Scale/Q | 中位数 | 最小值 | 最大值 |
| --- | --- | --- | --- |
| S/Q1 | +7630.10 | +3017.32 | +24088.92 |
| M/Q1 | +5266.38 | +4334.74 | +9577.71 |
| L/Q1 | +3397.77 | +1507.41 | +5771.13 |
| S/Q2 | +748.48 | +339.19 | +1002.31 |
| M/Q2 | +131.59 | −1.06 | +194.29 |
| L/Q2 | −39.24 | −52.99 | +149.86 |

六个组合中，五个的配对 P95 变化中位数为正。L/Q2 为 −39.24%，首轮为正，后四轮为负，实测范围为 −52.99% 至 +149.86%。表 III 中两条路径各自的中位数为 Cache 4.838 ms、Preagg 4.410 ms。它们与配对结果的差异来自计算顺序：路径中位数分别汇总，表 IV 则先计算同轮比值。

每个 Cache 组均记录 970 次命中、30 次冷未命中和 30 次后端 SQL 调用。两条纯 SQL 路径各调用 1,000 次，因此缓存在所有组合中均减少 97% 后端调用，而延迟表现仍随查询和规模而变化。L/Q2 的命中 P95 中位数为 3.526 ms，未命中为 19.898 ms；未命中需要依次完成缓存访问、SQL 查询和缓存填充。

### C. 时间窗口比较

**Table V. L/Q2 窗口 P95（ms）与配对变化（%）**

| 天数 | Raw | Preagg | Cache | 变化% |
| --- | --- | --- | --- | --- |
| 7 | 1.018 | 0.627 | 1.300 | +136.89 |
| 90 | 25.030 | 4.229 | 1.669 | −62.28 |

7 天窗口中，Preagg 的 P95 中位数为 0.627 ms，Cache 为 1.300 ms，三轮配对变化均为正。90 天窗口中，Preagg 增至 4.229 ms，Cache 为 1.669 ms，配对变化中位数为 −62.28%，三轮均位于 −67.99% 至 −57.01%。较长窗口增加了商品聚合对应的 SQL 工作量，缓存仍复用已经完成的排名响应。

![p95_windows](figures/p95_windows.png)

### D. 日期覆盖与轮次波动

原 C3 工作负载包含 5 个超出完整日期覆盖的窗口键，对应 166 次请求。修正候选选择后，六个组合的配对变化中位数方向均保持一致。L/Q2 从 C3 的 −27.80% 变为 C3b 的 −39.24%。

C3b 的 18 个配置中，9 个配置的轮次 P95 最大值超过最小值的三倍。L/Q2 的 Preagg 为 2.353–16.236 ms，Cache 为 1.147–11.018 ms。这些差异在图 1 和表 IV 的范围中予以保留。

### E. 刷新后的新鲜度

回补后，原始表与两张日级表均核对为 310,975 条购买事件、153,920,206 个整数金额单位。20 个所选键的新旧响应均不同。

**Table VI. 20 个受影响键的刷新响应**

| 阶段 | 命中 | SQL调用 | 正确 |
| --- | --- | --- | --- |
| T0 首次读取 | 0 | 20 | 20 |
| T0 再次读取 | 20 | 0 | 20 |
| T1 后 TTL-only | 20 | 0 | 0 |
| 失效后首次读取 | 0 | 20 | 20 |
| 回填后再次读取 | 20 | 0 | 20 |

提交后，所有键仍返回初始响应，TTL 均剩余 3,580 秒。精确删除 20 个键耗时 32.253 ms，随后 20 次读取全部未命中，查询更新后的汇总表并返回新值；再次读取全部命中刷新后的响应。以这些受影响键为分母，TTL-only 的旧值率为 100%，失效后与新 SQL 真值的一致率为 100%。

![freshness](figures/freshness.png)

## VII. 讨论

原始数据规模对缓存收益的影响，需要通过预聚合后的数据表示来理解。Q1 的事件量从 S 增至 L，但预聚合路径的 P95 始终接近 0.16 ms。大量事件被压缩为较少的品牌日记录，使原始表的增长没有等比例传递到查询阶段。Q2 则保留了跨日期商品合并与排序工作。因此，缓存能够省去多少计算，取决于预聚合后仍需执行的操作，而不只是原始数据的行数。

时间窗口实验揭示了另一项取舍。在 90 天窗口中，Preagg 与 Cache 的 P95 中位数分别为 4.229 ms 和 1.669 ms，但 P50 分别为 0.319 ms 和 0.814 ms。缓存降低了尾部延迟，同时提高了典型请求的响应时间。这使“缓存是否更快”成为一个需要明确评价目标的问题。对于重视常见交互响应的服务，较低的 P50 更有吸引力；对于需要控制较慢请求等待时间的服务，P95 的改善可能更重要。同一组结果可以支持不同的系统选择，因为两类目标关注的是响应时间分布的不同部分。

后端调用减少也有独立价值。本实验各缓存组均将 SQL 调用从 1,000 次降至 30 次，延迟表现却不同。评价缓存时，需要同时考虑命中次数，以及每次命中替代的查询工作量。

这些发现支持按查询选择缓存对象。简单品牌汇总可以直接读取紧凑的日级表；预聚合后仍有较多计算的重复排名查询，更值得考虑结果缓存。这样可以将缓存及其维护工作集中在复用价值较高的响应上。

刷新实验则把维护问题推进到了查询条件这一层。数据库提交后，20 个受影响键仍返回旧响应；精确删除并回填后，响应转为更新结果。删除操作能够完成的前提，是应用已经知道哪些键受到影响。按照本文的键模型，同一品牌的一条新增事件可能落入多个重叠日期范围，并同时影响品牌汇总和商品排名。因此，实际设计中需要维护从数据变化到查询结果的依赖关系。读取时节省的计算，与更新时需要识别和处理的结果范围，共同构成结果缓存的使用成本。

## VIII. 结论

本文的三路径比较表明，预聚合后的剩余查询成本是判断 Redis 增量价值的直接依据。缓存对象的选择应结合中位延迟、尾部延迟和后端访问目标；数据刷新流程则需要同时维护汇总表及其关联的缓存结果。由此，缓存成为针对具体查询和服务目标的设计选择。

## References

[1] T. Schmidt, A. Kipf, D. Horn, G. Saxena, and T. Kraska, “Predicate caching: Query-driven secondary indexing for cloud data warehouses,” in Companion of the 2024 International Conference on Management of Data (SIGMOD-Companion ’24), 2024, pp. 347–359, doi: 10.1145/3626246.3653395.

[2] B. Atikoglu, Y. Xu, E. Frachtenberg, S. Jiang, and M. Paleczny, “Workload analysis of a large-scale key-value store,” in Proc. ACM SIGMETRICS/PERFORMANCE Joint Int. Conf. Measurement and Modeling of Computer Systems, 2012, pp. 53–64, doi: 10.1145/2254756.2254766.

[3] R. Nishtala et al., “Scaling Memcache at Facebook,” in Proc. 10th USENIX Symposium on Networked Systems Design and Implementation (NSDI), pp. 385–398, 2013. [Online]. Available: https://www.usenix.org/conference/nsdi13/technical-sessions/presentation/nishtala.

[4] B. Berg et al., “The CacheLib caching engine: Design and experiences at scale,” in Proc. 14th USENIX Symposium on Operating Systems Design and Implementation (OSDI), pp. 753–768, 2020. [Online]. Available: https://www.usenix.org/conference/osdi20/presentation/berg.

[5] V. Harinarayan, A. Rajaraman, and J. D. Ullman, “Implementing data cubes efficiently,” in Proc. ACM SIGMOD, pp. 205–216, 1996, doi: 10.1145/233269.233333.

[6] B. Gurumurthy, V. R. Bidarkar, D. Broneske, T. Pionteck, and G. Saake, “Exploiting shared sub-expression and materialized view reuse for multi-query optimization,” Information Systems Frontiers, vol. 28, no. 3, pp. 941–956, 2026, doi: 10.1007/s10796-024-10506-w.

[7] J. Yang, Y. Zhang, Z. Qiu, Y. Yue, and K. V. Rashmi, “FIFO queues are all you need for cache eviction,” in Proc. 29th ACM Symp. Operating Systems Principles (SOSP ’23), 2023, pp. 130–149, doi: 10.1145/3600006.3613147.

[8] K. Wang and F. Chen, “Catalyst: Optimizing cache management for large in-memory key-value systems,” Proc. VLDB Endowment, vol. 16, no. 13, pp. 4339–4352, 2023, doi: 10.14778/3625054.3625068.

[9] Redis, “Redis cache-aside,” Redis Documentation. Accessed: Nov. 25, 2026. [Online]. Available: https://redis.io/docs/latest/develop/use-cases/cache-aside/.

[10] S. Maroulis, V. Stamatopoulos, G. Papastefanatos, and M. Terrovitis, “Visualization-aware time series min-max caching with error bound guarantees,” Proc. VLDB Endowment, vol. 17, no. 8, pp. 2091–2103, 2024, doi: 10.14778/3659437.3659460.

[11] H. Nicholson, P. Chrysogelos, and A. Ailamaki, “HPCache: Memory-efficient OLAP through proportional caching revisited,” The VLDB Journal, vol. 33, pp. 1775–1791, 2024, doi: 10.1007/s00778-023-00828-7.

[12] J. Gjengset, M. Schwarzkopf, J. Behrens, L. T. Araújo, M. Ek, E. Kohler, M. F. Kaashoek, and R. Morris, “Noria: Dynamic, partially-stateful data-flow for high-performance web applications,” in Proc. 13th USENIX Symp. Operating Systems Design and Implementation (OSDI 18), 2018, pp. 213–231.

[13] Y. Ahmad, O. Kennedy, C. Koch, and M. Nikolic, “DBToaster: Higher-order delta processing for dynamic, frequently fresh views,” Proc. VLDB Endow., vol. 5, no. 10, pp. 968–979, 2012, doi: 10.14778/2336664.2336670.

[14] A. Kara, M. Nikolic, D. Olteanu, and H. Zhang, “F-IVM: Analytics over relational databases under updates,” The VLDB Journal, vol. 33, pp. 903–929, 2024, doi: 10.1007/s00778-023-00817-w.

[15] G. Hasslinger, M. Okhovatzadeh, K. Ntougias, F. Hasslinger, and O. Hohlfeld, “An overview of analysis methods and evaluation results for caching strategies,” Computer Networks, vol. 228, Art. no. 109583, 2023, doi: 10.1016/j.comnet.2023.109583.

[16] Meta Engineering, “Cache made consistent,” Jun. 8, 2022. [Online]. Available: https://engineering.fb.com/2022/06/08/core-infra/cache-made-consistent/.

[17] H. Zhang, S. Mu, S. Angel, and V. Liu, “CausalMesh: A causal cache for stateful serverless computing,” Proc. VLDB Endow., vol. 17, no. 13, pp. 4599–4613, 2024, doi: 10.14778/3704965.3704969.

[18] S. An, Y. Cao, J. Li, and Y. Li, “Caching with monotonicity and consistency,” ACM Trans. Database Syst., early access, 2026, doi: 10.1145/3845609.

[19] S. Gilbert and N. Lynch, “Brewer’s conjecture and the feasibility of consistent, available, partition-tolerant web services,” ACM SIGACT News, vol. 33, no. 2, pp. 51–59, 2002, doi: 10.1145/564585.564601.

[20] REES46, “Free datasets with eCommerce behavior data,” Cosmetics, Oct. 2019–Feb. 2020. Accessed: Nov. 25, 2026. [Online]. Available: https://rees46.com/en/datasets.

[21] SQLite, “EXPLAIN QUERY PLAN,” SQLite Documentation. Accessed: Nov. 25, 2026. [Online]. Available: https://www.sqlite.org/eqp.html.
