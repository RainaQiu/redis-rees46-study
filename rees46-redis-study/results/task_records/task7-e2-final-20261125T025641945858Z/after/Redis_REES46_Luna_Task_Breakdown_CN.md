# REES46 Redis 实验：Luna 小任务执行清单

**依据：** [Redis_REES46_Detailed_Experiment_Plan_CN.md](Redis_REES46_Detailed_Experiment_Plan_CN.md)。本清单是执行拆分；原计划仍是研究口径的最终依据。  
**A1–C3 历史状态（2026-11-17）：** 本实验根目录为 `D:\Course_MISM\Nosql\Project\Redis_REES46_Experiment`；五个月原始 CSV 位于 `dataset/`。A1–A3、B1–B6、C1–C3 已完成；A2 实测 20,692,840 行，其中 1,287,007 条 `purchase`。不要把 UCI 数据或结果混入本实验。  
**执行方式：** 一次只交给 Luna 一项任务；它完成并给出证据后，再发下一项。若某项未通过验收，原地修复，不跳到后续任务。

## 给 Luna 的通用约束

每次发任务时，把下面这段和对应任务卡一起发送：

> 工作目录是 `D:\Course_MISM\Nosql\Project\Redis_REES46_Experiment`，原始 CSV 在 `dataset/`。先阅读本目录下 `Redis_REES46_Detailed_Experiment_Plan_CN.md` 的相关章节及本任务的已有产物。只做本任务，不提前执行后续实验。实验代码、数据库和结果放在本目录的 `rees46-redis-study/` 下；不要覆盖 `dataset/` 或已有结果。真实数据、实际计数和性能结果必须来自运行记录，不得编造。每次完成后报告：修改/生成的文件、运行命令、关键输出、验收是否通过、下一项的阻碍。数据文件或磁盘空间不足时说明确切缺口并停在当前任务。

**统一科研口径：** `purchase` 是购买事件，不是独立订单；金额为 `Observed Purchase Value`，币种未知时不写 USD；价格用整数 `price_cents`；日期区间为 `[start_date,end_date)`；Top-K 同金额时按 `product_id ASC`；性能比较必须使用相同请求序列、返回结构、计时边界和 SQLite 配置；保留 Redis 较慢的结果。主实验 TTL=300 秒，刷新实验 TTL=3600 秒。

## 阶段 A：输入与实验基础

### A1. 核查真实数据和资源

**发给 Luna：** 核查本机 REES46 Cosmetics 2019-10 至 2020-02 的五个月原始 CSV（本目录 `dataset/`），记录绝对路径、文件大小、可用磁盘空间、Python/SQLite/redis-py/Redis 版本及 Redis 部署方式。更新 `rees46-redis-study/README.md` 状态节和 `rees46-redis-study/results/environment.json`，只记实际查到的值。若 CSV 缺失，列出缺少的月份并停止，不得用 UCI 或生成数据代替。

**验收：** 五个月文件与磁盘余量已确认，或明确报告缺失并停住；`environment.json` 没有猜测值。**依赖：** 无。

### A2. 实现流式数据审计

**发给 Luna：** 只实现 `rees46-redis-study/src/audit.py` 和必要的最小配置。它应分块/流式读取 `../dataset/` 下五个月 CSV，检查列、编码、分隔符、日期、事件类型、价格、缺失 `brand/category`、各月总行数和 `purchase` 行数，输出 `rees46-redis-study/results/audit_summary.csv`、质量问题记录和 `rees46-redis-study/data_dictionary.md`。明确 `brand=__unknown__`、UTC 日期及 `price_cents` 转换规则；异常不得无声丢弃。先用少量真实行验证解析，再全量扫描。

**状态：已完成。** 使用 Pandas 3.0.2 按 250,000 行分块扫描五个月 CSV；月计数合计与 JSON 汇总一致。报告 131 条负价格、0 条非法精度/日期/坏行；brand 缺失 8,757,117 行，category_code 缺失 20,339,246 行。重复行数按 chunk 内检查为 1,109,092，跨 chunk 的重复未计入。交付物：`rees46-redis-study/src/audit.py`、`rees46-redis-study/results/audit_summary.csv`、`rees46-redis-study/results/audit_quality.json`、`rees46-redis-study/data_dictionary.md`。**验收通过；下一步 A3。**

**验收：** 五个月扫描完成；每月与合计计数可复核；价格精度和异常处置写入字典。**依赖：** A1。

### A3. 固定抽样与数据库构建规则

**发给 Luna：** 根据 A2 的实测总行数，在 `configs/experiment.yaml` 固定 seed、S≈0.5M、M≈5M、L=全量、价格和空值规则、SQLite PRAGMA、索引方案、TTL。实现对 `(source_file, source_row_number, seed)` 的稳定哈希阈值抽样，让 `S ⊂ M ⊂ L`，不得按文件前 N 行截断。先用小型真实 CSV 片段验证嵌套性、重复运行一致性和五个月覆盖；此任务不构建正式 S/M/L 数据库。

**验收：** 同一输入两次抽样结果一致，S 的标识全在 M 内、M 全在 L 内，规则写清。**依赖：** A2。

**状态：已完成。** 在 `configs/experiment.yaml` 固定 Seed `46046`、审计人口数 `20,692,840`、S/M/L 目标值与精确概率、数据清洗规则、SQLite PRAGMA / 索引以及两种 TTL。`src/sampling.py` 使用 `(source_file_basename, source_row_number_1_based, seed)` 的 SHA-256 整数阈值实现嵌套抽样。用每个月前 1,000 行做验证，两次独立运行输出相同；5,000 行样本全部覆盖五个月，S/M 均有五个月样本，嵌套与重复性违规均为 0。报告位于 `results/sampling_validation.json`（复跑证据：`results/sampling_validation_repeat.json`）。未构建正式数据库。**验收通过；下一步 B1。**

## 阶段 B：S 规模跑通三条查询路径

### B1. 构建 S 原始表

**发给 Luna：** 实现 `src/prepare.py` 的 S 导入：流式写入 `data/rees46_S.db` 的 `events_raw`，保留来源行标识和计划指定字段，应用 A2/A3 的清洗和抽样规则，建立来源唯一约束。保存导入行数、各月分布、purchase 占比、异常处置数量和 DB 大小。支持安全重跑，不能重复导入。

**验收：** 实际 S 行数接近目标但按真实抽样记录；无重复来源标识；五个月分布可查；重复运行不加倍。**依赖：** A3。

**状态：已完成。** 已生成 `rees46-redis-study/data/rees46_S.db`，使用 A3 的 Seed 和 SHA-256 阈值规则。共导入 499,293 行（目标约 500,000），覆盖五个月；含 30,978 条 purchase 事件及 2 条保留的负价格记录。前置复核发现原实现把数字 `product_id` 存为 TEXT，会破坏 Q2 并列时的数字升序；现已改为 INTEGER、加入回归用例并用相同 Seed 重建。聚合前 DB 大小为 80,613,376 bytes；SQLite `integrity_check=ok`，主键行数与总行数均为 499,293，全部 499,293 个来源键均重新验证为 S 哈希成员。重复执行命令识别到完整数据库并跳过导入，未重复累加。月度统计见 `results/prepare_S_monthly.csv`，汇总见 `results/prepare_S_summary.json`。**验收通过。**

### B2. 建 S 聚合表与索引

**发给 Luna：** 在 S DB 中建立 `daily_brand_metrics` 和 `daily_brand_product_metrics`，只汇总 purchase；建立合理的 Raw/聚合查询索引，执行 `ANALYZE`，保存 Q1/Q2 的 `EXPLAIN QUERY PLAN` 到 `results/explain_plans.txt`。检查按天品牌汇总与原始 purchase 的总 Count/整数金额一致；记录表行数和 SQLite 设置。

**验收：** 两张聚合表与原始 purchase 的全局 Count/金额一致，查询计划有记录。**依赖：** B1。

**状态：已完成。** 已在 S DB 中建立 `daily_brand_metrics`（6,257 行）和 `daily_brand_product_metrics`（29,856 行），并建立 `idx_events_raw_query`、`idx_daily_brand_query`、`idx_daily_brand_product_query`。Raw、品牌日汇总及品牌商品日汇总均核对为 30,978 条 purchase、15,194,112 cents；执行 `ANALYZE` 后 `sqlite_stat1` 有 7 行。四条 Q1/Q2 查询计划均显示使用预定索引，Q2 另使用临时 B-Tree 完成 GROUP BY/ORDER BY。最终 DB 大小 107,524,096 bytes，`integrity_check=ok`。交付物：`src/aggregate.py`、`results/aggregate_S_summary.json`、`results/explain_plans.txt`。**验收通过。**

### B3. 实现 Q1/Q2 的 Raw 与 Preagg 查询

**发给 Luna：** 实现 `src/queries.py`：Q1 品牌购买事件 Count/金额，Q2 按金额排序的 Top-20 商品；每种查询各有 Raw SQL 和 Pre-aggregated SQL 路径。统一 brand 归一化、半开日期区间、空结果、整数金额、返回字段及稳定排序。SQL-only 路径也走同级别的 JSON 序列化。用真实 S 数据做小规模人工核对。

**验收：** Q1/Q2 的两条 SQL 路径返回同一格式和相同值；Top-20 并列顺序稳定。**依赖：** B2。

**状态：已完成。** `rees46-redis-study/src/queries.py` 已实现 Q1 品牌购买汇总和 Q2 Top-K 商品的 Raw/Preagg 路径；统一 brand `strip/lower`、空品牌标签、ISO 日期校验、`[start_date,end_date)` 边界、正整数 `k`、空结果语义、整数金额及 `purchase_value_cents DESC, product_id ASC` 稳定排序。两条 SQL 路径使用同一 `serialize_response()` 生成规范 JSON bytes。真实 S 数据核对使用 `runail` 和 `[2019-12-01,2020-01-01)`：Q1 两路径均为 468 条 purchase、132,927 cents；Q2 Top-20 内容、顺序、值和序列化均一致。结果保存于 `results/query_smoke_S.json`。**验收通过。**

### B4. 实现 Cache-Aside 查询路径

**发给 Luna：** 实现 `src/cache_service.py`：Redis 连接池复用；规范化参数构成无碰撞 Key，包含数据规模、查询版本、Query Type、brand、日期、k 和运行 namespace；GET 命中返回与 SQL 同格式的结果，Miss 只调用 Preagg SQL 并用 `SET EX` 写入。默认 TTL=300 秒，独立配置刷新实验 TTL=3600 秒。记录 Hit/Miss、SQLite 调用次数、SQL 组件时间和端到端时间；只使用本项目专属 namespace，不清空整个 Redis。

**验收：** 同一有效 Key 首次 Miss、再次 Hit；值与 Preagg 一致；Hit 不调用 SQLite；不同参数/namespace 不串值。**依赖：** B3，Redis 可用。

**状态：已完成。** `rees46-redis-study/src/cache_service.py` 已实现 Redis Connection Pool 复用和 Cache-Aside；Key 身份包含 namespace、scale、query version、query type、规范化 brand、日期窗口与 k，并以规范 JSON 的 SHA-256 避免分隔符碰撞，同时日志保留原始及规范化参数。Miss 只调用 Preagg SQL 并 `SETEX`，Hit 直接返回相同 JSON bytes；逐请求记录 Hit/Miss、Backend Queries、SQL 组件时间和从参数处理开始的 End-to-End 时间。主 TTL 从配置读取为 300 秒，Freshness TTL 保留为 3600 秒。真实 S Smoke 对 Q1/Q2 各执行 Miss→Hit，共 4 请求、2 Hits、2 Misses、2 Backend Queries；两次 Hit 的 Backend Queries 和 SQL time 均为 0，响应 bytes 与 Miss 一致。测试及 Smoke 只删除其明确维护的 Key，没有清空 Redis。交付物：`src/cache_service.py`、`tests/test_cache_service.py`、`results/cache_smoke_S.json`。**验收通过；下一步 B5。**

### B5. S 跨路径正确性检查

**发给 Luna：** 实现 `src/validate.py`，在真实 S 数据上选至少 30 个覆盖不同 brand/日期的有效 Query Keys，分别比较 Q1/Q2 的 Raw、Preagg、Cache 路径。核对 Count、整数金额、Top-20 内容与顺序，输出 `results/validation_results.csv`；失败时列出参数与差异并停止，不进入 Benchmark。保存选 Key 的规则和随机 seed。

**验收：** 至少 30 个不同 Key 的 Q1/Q2 三路径全部一致，失败数为 0。**依赖：** B4。

**状态：已完成。** `rees46-redis-study/src/validate.py` 使用 Seed `46046`，从 `daily_brand_metrics` 中筛选非空、非 `__unknown__` 的真实购买日期，先排序并做确定性 shuffle，再优先最大化品牌和起始日期覆盖，选出 30 个不同的 30 天 Query Keys。本次实际覆盖 30 个品牌和 30 个不同起始日期，且 30 个窗口全部非空。每个 Key 的 Q1/Q2 均比较 Raw、Preagg 与 Redis Cache Hit 路径，并额外核查首次 Miss、再次 Hit、Hit 的 Backend Queries=0 及规范序列化；共 60 行验证，60 行通过、0 行失败。运行结束只删除本次精确维护的 Redis Key，B5 namespace 遗留数为 0。交付物：`src/validate.py`、`tests/test_validate.py`、`results/validation_results.csv`、`results/validation_key_selection.json`。**验收通过；下一步 B6。**

### B6. 固定工作负载并跑 S Smoke

**发给 Luna：** 从经验证的真实 Key 中生成确定性的 `configs/query_workload.csv`，记录每个请求，约 70% 请求来自前 20% 热 Key（这是设计假设，不称为真实流量）。编写 `src/benchmark.py` 的最小可运行版：每条路径使用同一请求顺序、同一计时边界和返回序列化，先统一 warm-up，再跑 S×Q1/Q2×三路径各 100 次 Smoke。记录运行顺序、namespace、Hit/Miss、BackendCalls、每请求延迟和错误，保存独立 smoke 输出。

**验收：** 六组 Smoke 都完成；同一组路径请求参数完全一致；原始日志可追溯；没有 SQL/Redis 错误。**依赖：** B5。

**状态：已完成。** `rees46-redis-study/src/benchmark.py` 使用 Seed `46046` 从 B5 的 30 个已验证 Key 生成 1,000 条确定性请求；前 20%（6 个）Key 被标记为热 Key，每个连续 100 条区块精确包含 70 条热 Key 请求和 30 条长尾请求。该比例明确记录为合成工作负载设计假设，不代表真实用户流量。S×Q1/Q2×Raw/Preagg/Cache 六组均先执行相同的 20 条 warm-up，再按完全相同的参数顺序执行 100 条 timed 请求。原始日志共 720 行（120 warm-up + 600 timed），六组各 100 条 timed，参数序列 SHA-256 相同；SQL/Redis 错误为 0，跨路径响应摘要差异为 0。两个 Cache 组 timed 阶段均记录 82 Hits、18 Misses、18 次 Backend Queries；结束后 B6 Redis namespace 遗留 Key 为 0。交付物：`configs/query_workload.csv`、`src/benchmark.py`、`tests/test_benchmark.py`、`results/benchmark_smoke_S_raw.csv`、`results/benchmark_smoke_S_summary.csv`。本结果只用于 Smoke 验证，不作为正式性能结论。**验收通过；下一步 C1。**

## 阶段 C：扩大规模并做正式性能实验

### C1. 构建并验证 M

**发给 Luna：** 用 A3 同一抽样规则构建 `data/rees46_M.db`，重建两张聚合表与索引并执行 `ANALYZE`；保存实测行数、月份占比、DB 大小和查询计划。运行 B5 的跨路径验证，优先使用 S/M 共用且非空的 Key；有差异先修复。

**验收：** `S ⊂ M` 可通过来源标识抽样核查；M 的至少 30 个 Key 三路径一致。**依赖：** B6。

**状态：已完成。** 使用 A3 的 Seed `46046` 和相同 SHA-256 阈值规则生成 `rees46-redis-study/data/rees46_M.db`，实测 4,998,564 行（目标约 5,000,000），覆盖五个月，含 310,975 条 purchase 和 33 条保留的负价格记录；月度 source/selected/purchase 占比已写入 M 报告。原始库聚合前大小为 800,174,080 bytes；建立两张聚合表、三个索引并执行 `ANALYZE` 后为 1,063,518,208 bytes，`sqlite_stat1` 有 7 行，`integrity_check=ok`。Raw、品牌日聚合和品牌商品日聚合均核对为 310,975 条 purchase、153,920,206 cents；聚合表分别为 15,346 和 247,625 行，四条查询计划使用预定索引并保存为独立的 `explain_plans_M.txt`，未覆盖 S 计划。通过完整来源主键 anti-join 核查全部 499,293 个 S Key，M 中缺失 0，确认 `S ⊂ M`。M 验证优先且完整复用 B5 的 30 个 S Key；Q1/Q2 共 60 行，60 行通过、0 行失败，Redis 遗留 Key 为 0。安全重跑返回 `already_built`，未重复导入。交付物：`results/prepare_M_summary.json`、`results/prepare_M_monthly.csv`、`results/aggregate_M_summary.json`、`results/explain_plans_M.txt`、`results/subset_S_M.json`、`results/validation_key_selection_M.json`、`results/validation_results_M.csv`，以及可复用的 `src/subset_check.py`。**验收通过；下一步 C2。**

### C2. 构建并验证 L

**发给 Luna：** 先检查磁盘剩余空间，再把五个月真实数据全量导入 `data/rees46_L.db`；建立相同模型、索引和 SQLite 设置，运行 `ANALYZE`，记录真实总行数、月份分布、DB 大小和查询计划。检查 `M ⊂ L`，对至少 30 个 Key 做 Q1/Q2 三路径验证。若资源不足，记录实际失败点，不把 M 标为 L。

**验收：** L 的行数与审计的可导入行数对得上；至少 30 Key 正确性通过。**依赖：** C1。

**状态：已完成。** 在构建前确认 D 盘约有 208.57 GB 可用空间；随后使用 A3 的 Seed `46046` 和 L=100% 阈值全量生成 `rees46-redis-study/data/rees46_L.db`。实测 20,692,840 行、1,287,007 条 purchase、131 条保留的负价格记录，五个月的总行数与 purchase 数均逐月精确匹配 A2 审计，来源重复为 0。原始库聚合前大小为 3,329,466,368 bytes；建立两张聚合表、三个索引并执行 `ANALYZE` 后为 4,398,653,440 bytes，`sqlite_stat1` 有 7 行，`integrity_check=ok`。Raw、品牌日聚合和品牌商品日聚合均为 1,287,007 条 purchase、634,800,487 cents；聚合表分别为 21,863 和 737,673 行，四条查询计划使用预定索引并保存为独立的 `explain_plans_L.txt`。通过完整来源主键 anti-join 核查全部 4,998,564 个 M Key，L 中缺失 0，确认 `M ⊂ L`。L 验证完整复用 M 的 30 个 Key；Q1/Q2 共 60 行，60 行通过、0 行失败，Redis 遗留 Key 为 0。安全重跑返回 `already_built`，未重复导入。交付物：`results/prepare_L_summary.json`、`results/prepare_L_monthly.csv`、`results/aggregate_L_summary.json`、`results/explain_plans_L.txt`、`results/subset_M_L.json`、`results/validation_key_selection_L.json`、`results/validation_results_L.csv`。**验收通过；下一步 C3。**

### C3. 正式主矩阵 Benchmark

**发给 Luna：** 完成 `src/benchmark.py` 的正式运行：S/M/L × Q1/Q2（30 天）× Raw/Preagg/Cache，共 18 组配置，每组至少 3 轮；目标每轮 1,000 请求。三路径用同一序列，轮换运行顺序，每轮独立 namespace，记录 warm-up、Cold/Miss/Hit、P50/P95、BackendCalls、Hit Rate、SQL 组件时间、DB 大小、Redis used_memory。保存逐请求 `results/benchmark_raw.csv` 与汇总 `results/benchmark_summary.csv`。若 L×Raw 太慢，先固定所有路径共用的较短子序列，再另列 1,000 次 Serving Workload；不可混算或覆盖原日志。

**验收：** 各组请求数和工作负载一致且可核查，三轮完整；异常与资源限制有明确记录；Redis 慢的结果也保留。**依赖：** C2。

**状态：已完成。** `python src/benchmark.py --formal` 完成 18 个配置各 3 轮。每组每轮按同一顺序执行 20 条预热请求和 1,000 条计时请求。原始日志为 55,080 条，汇总为 54 行。逐条核对确认请求顺序一致、错误 0、跨路径响应差异 0。正式计时前清理该组预热产生的 Redis 键，使计时从空 Redis 缓存开始。每个 Cache 组的计时阶段均为 30 次首次未命中、970 次命中、30 次 SQLite 调用。输出为 `results/benchmark_raw.csv` 与 `results/benchmark_summary.csv`。**验收通过。**

### C4. Q2 时间窗口补充实验

**发给 Luna：** 只在已验证的 L 上，用真实日期范围和固定 brand，补做 Q2 的 7 天及 90 天窗口；Raw/Preagg/Cache 使用一致请求序列、计时边界和运行隔离。先验证三路径结果一致，再保存单独输出，不混入 30 天主矩阵。

**验收：** 两个窗口的正确性及延迟结果可追溯，使用的数据日期真实存在。**依赖：** C3。**时间不足时可跳过并在报告注明。**

## 阶段 D：刷新与缓存新旧值

### D1. 建立 M 刷新快照与受影响 Key

**发给 Luna：** 从 M 中确定性留出约 10% 真实 purchase 事件，建独立 `data/refresh_M.db` 的初始 Raw 与 Daily Aggregation；留出数据只进入后续刷新。选择至少 20 个初始结果非空且导入留出事件后真值会改变的 Key，Q1/Q2 各约 10 个。分别算并保存 T0/T1 的 SQL Truth，写出受影响 Key 清单和来源事件标识；不伪造事件。

**验收：** 至少 20 Key 的 T0 与 T1 精确值不同且可复算；快照与主 M DB/namespace 隔离。**依赖：** C1、B4；可与 C3 分时进行，避免同时占资源。

### D2. 执行受控刷新与 Invalidation

**发给 Luna：** 实现并运行 `src/freshness.py`。对 D1 的固定 Key 用 TTL=3600 秒预热 T0；事务性导入 heldout 并更新/重建聚合，Commit 后读取 SQL 真值；先不 DEL 读取并记录 TTL-only Stale Reads；随后只 DEL 已维护的受影响 Key 清单，再读取并记录 Miss、回填和 T1 正确性。保存 `results/freshness_results.csv`，包括 affected_key_count、stale_before/after、deleted_keys、invalidation_time_ms、repopulation_miss_count 和完整新旧值。T2/T3 时核查 TTL 未到期，不用 `KEYS *`。

**验收：** 至少 20 个 Key 的 T0/T1、TTL-only 和 DEL 后结果均可逐项核对；清楚标注这是受控串行实验。**依赖：** D1。

## 阶段 E：分析与交付

### E1. 生成图表与研究结论

**发给 Luna：** 只根据 C3/C4/D2 的真实 CSV 生成 2–3 张核心图及论文用表：主矩阵 P95（按 Q1/Q2 和规模）、Hit Rate/BackendCalls、Freshness 正确率。计算 `Reduction_backend` 和相对 Preagg 的 P95 变化；解释 SQL 执行成本、Redis Hit/Miss 和 Break-even。不要用均值公式推导 P95，不筛掉负面结果；若 C4 跳过，图表不应暗示已执行。

**验收：** 每个图表数值可回溯到原始日志；结论不超过实测证据。**依赖：** C3、D2。

### E2. 复现说明与最终核查

**发给 Luna：** 更新 `rees46-redis-study/README.md`，给出原始数据位置约定、环境与依赖、从 Audit 到 Benchmark/Freshness/图表的运行顺序、参数、输出文件、已完成/跳过项目和资源限制。检查 Check Point A–E 的产物与通过情况，并做一张“研究问题 RQ1/RQ2/RQ3 → 实测证据 → IEEE 章节”的映射。论文中只能引用已核验的 REES46 数值；UCI Pilot 只作为独立研究记录。

**验收：** 别人能按 README 复现；所有声明的结果都有文件证据；未完成项明确写出。**依赖：** E1。

## 建议停靠点

| 停靠点 | 可核查成果 | 此时可否进入下一阶段 |
|---|---|---|
| A3 | CSV 审计、环境、固定抽样规则 | A1/A2/A3 均通过 |
| B5 | S 数据库、三路径、≥30 Key 正确性 | B1–B5 均通过 |
| B6 | 六组 100 次 Smoke | 无错误且公平性可查 |
| C2 | S/M/L 三库与各自正确性 | 数据规模与分布已核对 |
| C3 | 18 组 × ≥3 轮正式数据 | 原始请求日志齐全 |
| D2 | ≥20 Key 新旧真值与失效结果 | TTL 与 DEL 流程可复核 |
| E2 | 图、表、复现说明、RQ 映射 | 所有论文数字有来源 |

**优先级：** A1–C3、D1–D2、E1–E2 为主线；C4 可在时间紧张时省略。并发扩展是原计划第 9 节的可选工作，不在本轮任务卡内。若全量 L 无法构建，按原计划第 11 节的降级原则说明实际完成规模，不用未运行的数据补表。


## 附录执行结果（2026-11-24）

依据 [实施附录](Redis_REES46_Experiment_Plan_Addendum_CN.md) 完成后续实验。上文 A1–C3 的原状态与证据保留，C4 的可选性质是历史计划；本轮实际已完成 C4。防护与解释边界统一见 [Research Guardrails](Redis_REES46_Research_Guardrails_CN.md)。

| 阶段 | 实际状态及 Run ID | 文件与计数 |
|---|---|---|
| C3b | 已完成；c3b-full-coverage-v1 | results/c3b/formal；Summary90、Raw91,800；90,000计时、1,800预热；S/M/L正确性各60/60 |
| C4 | 已完成；c4-98a1f5ff2dec4677bdeffb3f89f910e0 | results/c4；7/90天各Summary9、Raw9,180、正确性30/30 |
| D1 | 已完成；task4-d1-prepare-20261125T000714326985Z | refresh_M_T0/Heldout；279,937+31,038购买事件；20变更键、863映射 |
| D2 | 已完成；d2-freshness-v1 | refresh_M.db、freshness_results.csv/summary.json；20键；stale20→0；DEL20；回填20 |
| E1 | 已完成；e1-707d22988e2e4a87a6b99fbef05271c9 | analysis六CSV+JSON、三图各三格式；702证据记录覆盖697数值/布尔单元格 |
| E2 | 已完成；Gate7通过，论文已交接 | task7-e2-final-20261125T025641945858Z；测试58/58；六库integrity_check=ok；正式结果零错误/差异；165个已知Redis模式无遗留 |

文件路径相对 `rees46-redis-study/`。README 包含完整复现顺序、参数、输入输出与资源说明；RQ1–RQ3 的证据与论文章节映射在 README 的 RQ-to-evidence map。各阶段完整报告保存在 `results/task_records/`，Gate0 在 `results/preflight/`。UTC Run ID 与本地日期可能相差一天。
