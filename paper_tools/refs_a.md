# 原稿参考文献 [1]–[10] 核查

日期：2026-11-25。核查范围：出版方页面、作者机构页面、论文首页/摘要及必要的引言，不声称逐篇阅读全文；没有实验重跑或正文修改。下列编号沿用旧稿，最终稿可重排。

## 结论

十条均能找到相符研究/官方文档。原稿 [1] 的会议名称需改为 **SIGMOD-Companion '24** 并补页码；[6] 2026 卷期虽在 2024 年 online，现刊信息正确；[7] 补 DOI/页码，作者按所引 PDF 保留 **K. V. Rashmi**。原稿中的 [9] 较偏时间序列可视化，只适合明确描述为相邻应用；不能用它直接支持 Redis 本机端到端性能主张。

## 可用 IEEE 条目及证据用途

### [1] Predicate Caching

T. Schmidt, A. Kipf, D. Horn, G. Saxena, and T. Kraska, “Predicate caching: Query-driven secondary indexing for cloud data warehouses,” in *Companion of the 2024 International Conference on Management of Data (SIGMOD-Companion '24)*, 2024, pp. 347–359, doi: 10.1145/3626246.3653395.

作者和 DOI 正确。Amazon 作者机构页面及链接论文首页确认题名、五作者、Companion 会名与 13 页篇幅；参考页引用给出 347–359。可以支持“分析工作负载存在重复扫描/连接，通过复用工作可减少重复查询计算”，或在相关工作说明谓词级缓存与最终响应缓存的粒度差异。不能直接声称该研究验证了 Redis 在 SQLite 前的收益。

来源：[Amazon Science 页面](https://www.amazon.science/publications/predicate-caching-query-driven-secondary-indexing-for-cloud-data-warehouses)，[作者版论文](https://cdn.amazon.science/11/0e/3a9288554485b616fa0c99fe4067/predicate-caching-query-driven-secondary-indexing-for-cloud-data-warehouses.pdf)。

### [2] Workload Analysis

B. Atikoglu, Y. Xu, E. Frachtenberg, S. Jiang, and M. Paleczny, “Workload analysis of a large-scale key-value store,” in *Proc. ACM SIGMETRICS/PERFORMANCE Joint International Conference on Measurement and Modeling of Computer Systems*, 2012, pp. 53–64, doi: 10.1145/2254756.2254766.

与原稿相符。论文首页/摘要和引言确认五作者、Facebook Memcached 请求轨迹、不同应用工作负载的差异以及缓存效果对访问模式的依赖。可支持引言“缓存收益需要结合工作负载评估”。它并未证明本实验合成的 70/30 分布来自生产观测。

来源：[原论文的课程镜像，原研究文本](https://tddg.github.io/cs675-spring20/public/papers/fbkvs_sigmetrics12.pdf)。ACM DOI 页面本次返回 403；DOI、53–64 的会议信息另与书目索引一致。注意另有 ACM SIGMETRICS Performance Evaluation Review 40(1) 重印记录 DOI 10.1145/2318857.2254766；当前条目引用会议版本，勿混用。

### [3] Scaling Memcache

R. Nishtala et al., “Scaling Memcache at Facebook,” in *Proc. 10th USENIX Symposium on Networked Systems Design and Implementation (NSDI 13)*, 2013, pp. 385–398.

官方 USENIX 元数据、作者列表、BibTeX 和摘要与原稿一致，页面未列 DOI。可支持应用侧缓存、数据库前置缓存架构和大型缓存部署的系统背景。保持引用范围为系统设计，避免把其生产规模数字移用于本研究。

来源：[USENIX 官方论文页](https://www.usenix.org/conference/nsdi13/technical-sessions/presentation/nishtala)。

### [4] CacheLib

B. Berg et al., “The CacheLib caching engine: Design and experiences at scale,” in *Proc. 14th USENIX Symposium on Operating Systems Design and Implementation (OSDI 20)*, 2020, pp. 753–768.

USENIX 页面给出 11 名作者、会名和页码，与原稿相符；未列 DOI。可支持“应用数据缓存存在共同的管理、维护和扩展成本，设计依赖具体工作负载”，也适合相邻系统背景。它是缓存引擎研究，不是 SQLite/Redis 直接比较。

来源：[USENIX 官方论文页](https://www.usenix.org/conference/osdi20/presentation/berg)。

### [5] Data Cubes

V. Harinarayan, A. Rajaraman, and J. D. Ullman, “Implementing data cubes efficiently,” in *Proc. ACM SIGMOD International Conference on Management of Data*, 1996, pp. 205–216, doi: 10.1145/233269.233333.

题名、三作者、年份和会议 DOI/页码与原稿相符。作者论文摘要说明用物化聚合替代每次从原始数据计算，并研究空间与查询时间的折中，直接适用于预聚合背景。所获 PDF 是 25 页作者版本，字体编码使逐行正文提取失真；搜索索引可读摘要与题名，未据此宣称全文逐页核验。ACM DOI 页本次 403。另有 SIGMOD Record 重印 DOI，保留会议 DOI。

来源：[原研究 PDF 镜像](https://sfu-db.github.io/cmpt884-fall16/Papers/implementing_data_cube.pdf)，[斯坦福课程的作者/会议记录](https://theory.stanford.edu/~rajeev/cs361-2002.html)。

### [6] Multi-Query Optimization

B. Gurumurthy, V. R. Bidarkar, D. Broneske, T. Pionteck, and G. Saake, “Exploiting shared sub-expression and materialized view reuse for multi-query optimization,” *Information Systems Frontiers*, vol. 28, no. 3, pp. 941–956, 2026, doi: 10.1007/s10796-024-10506-w.

Springer 官方页面确认作者、卷 28、页码、2024-06-25 首次发表、2026-06 issue date，现刊 2026 是正确引用年。正文区分共享子表达式和物化视图重用，并讨论低重用率下物化创建/缓存/探测成本可超过收益。可用于预计算与缓存的重用收益和管理成本，勿把该系统 2× 数字当成本研究数据。

来源：[Springer 官方文章](https://link.springer.com/article/10.1007/s10796-024-10506-w)。

### [7] FIFO Queues

J. Yang, Y. Zhang, Z. Qiu, Y. Yue, and K. V. Rashmi, “FIFO queues are all you need for cache eviction,” in *Proc. 29th Symposium on Operating Systems Principles (SOSP '23)*, 2023, pp. 130–149, doi: 10.1145/3600006.3613147.

原稿应补 DOI/页码。**作者机构的当前摘要页面显示 Rashmi Vinayak，但链接正式论文 PDF 首页与 ACM Reference Format 使用 K. V. Rashmi，按 2023 被引版本保留后者。** 摘要和引言将缓存效率（低 miss ratio）、访问路径开销和扩展性区分，支持“不应只以命中率评价缓存”的背景。论文研究替换算法，不能说本实验评估了其算法。

来源：[CMU PDL 机构页](https://www.pdl.cmu.edu/PDL-FTP/Storage/FIFOqueues-SOSP23_abs.shtml)，[正式论文 PDF](https://www.pdl.cmu.edu/PDL-FTP/Storage/FIFOqueues-SOSP23.pdf)。

### [8] Catalyst

K. Wang and F. Chen, “Catalyst: Optimizing cache management for large in-memory key-value systems,” *Proc. VLDB Endowment*, vol. 16, no. 13, pp. 4339–4352, 2023, doi: 10.14778/3625054.3625068.

官方 PVLDB PDF 首页元数据、摘要和引言确认原稿条目。它指出以命中率为目标的细粒度元数据管理也有实际 CPU/内存开销，适用于“命中率之外还需考虑缓存自身处理成本”。本研究并未分离测量 Catalyst 所研究的元数据瓶颈，不能将它归因为本次延迟差异的已证实原因。

来源：[PVLDB 官方 PDF](https://www.vldb.org/pvldb/vol16/p4339-chen.pdf)。

### [9] Visualization-Aware Caching

S. Maroulis, V. Stamatopoulos, G. Papastefanatos, and M. Terrovitis, “Visualization-aware time series min-max caching with error bound guarantees,” *Proc. VLDB Endowment*, vol. 17, no. 8, pp. 2091–2103, 2024, doi: 10.14778/3659437.3659460.

官方 PDF 首页核对题名、四作者、卷期页码和 DOI，原稿正确。摘要明确是复用时间序列查询结果、动态聚合粒度与误差界的可视化缓存。建议只在相关工作用一句具体比较其缓存复用方式；不宜放在泛泛的“查询更复杂缓存更有价值”之后当作直接支持。

来源：[PVLDB 官方 PDF](https://www.vldb.org/pvldb/vol17/p2091-maroulis.pdf)。

### [10] Redis 官方 Cache-Aside

Redis, “Redis cache-aside,” *Redis Documentation*. Accessed: Nov. 25, 2026. [Online]. Available: https://redis.io/docs/latest/develop/use-cases/cache-aside/.

官方页面可读。可支持应用侧读取、未命中回源、填充和 TTL 管理的基本模式；不将文档宣传中的普遍性能预期作为本研究性能证据。正文里的具体实现由本地代码和已完成实验支持。

来源：[Redis 官方文档](https://redis.io/docs/latest/develop/use-cases/cache-aside/)。
