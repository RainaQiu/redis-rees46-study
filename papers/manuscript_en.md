# Design and Evaluation of Redis Cache-Aside for Cosmetics E-Commerce Analytics

## Abstract

Cosmetics e-commerce analytics repeatedly answers brand summaries and product-ranking queries. Pre-aggregation reduces the work performed by each query, while result caching avoids repeated database access. We evaluate their separate contributions using 20.69 million REES46 events and three read paths: raw SQL, pre-aggregated SQL, and pre-aggregated SQL with Redis Cache-Aside. The evaluation covers three dataset sizes, two query templates, and a supplementary comparison of time windows. With a 97% hit rate, caching reduced backend calls from 1,000 to 30 per run, yet its median paired P95 change was positive in five of six size–query combinations. The full-scale product-ranking query had a median paired change of −39.24%, with substantial variation across runs. In the window comparison, the paired change shifted from +136.89% for seven days to −62.28% for 90 days. A separate refresh experiment imported 31,038 held-out purchase events. All 20 affected keys returned old values while their time to live (TTL) remained valid; targeted invalidation and refill restored the updated responses. These results show that the value of Redis depends on the cost remaining after pre-aggregation and on how cached results are maintained after updates.

Index Terms— Redis, Cache-Aside, e-commerce analytics, pre-aggregation, query performance, cache invalidation.

## I. Introduction

E-commerce teams routinely monitor sales and product performance. An analyst may request a brand’s purchase value and purchase-event count for the past month or a ranking of its 20 most popular products over the same period. Such requests recur when employees open the same dashboard, refresh reports, or run scheduled reporting tasks. Executing filters, grouping, and aggregation over raw events for every request repeats work that could be reused. Query-driven caching in analytical databases [1] and workload studies of key-value stores [2] both illustrate why repeated access matters when designing a serving layer.

Pre-aggregation summarizes event-level data into smaller tables organized by date, brand, or product. Redis Cache-Aside stores completed query results so that repeated requests can be answered without another database call. Large-scale cache systems, including Memcache at Facebook [3] and CacheLib [4], demonstrate the role of caching in application serving. Pre-aggregation and caching operate at different levels: the former reduces query-time computation, while the latter reuses a completed response. Their contributions should therefore be evaluated separately. This distinction follows the broader use of materialized aggregates [5] and reusable query expressions [6].

Cache hit rate alone does not describe the full performance outcome. Work on FIFO-based eviction distinguishes cache efficiency from access-path overhead [7], while Catalyst examines the cost of cache management itself [8]. For an inexpensive indexed aggregation, Redis communication and response handling may cost more than the SQL work avoided. More expensive grouping and ranking queries may offer greater opportunities for reuse.

We investigate three research questions:

RQ1—Pre-aggregation and Cache-Aside. How do raw SQL, pre-aggregated SQL, and Redis Cache-Aside differ in query latency and backend query count for the same cosmetics e-commerce analytics requests?

RQ2—Scale and query complexity. How does Redis’s incremental benefit change as the event dataset grows or the query shifts from a brand summary to a Top-20 product ranking? Which costs determine whether caching is worthwhile?

RQ3—Data freshness. After a data refresh, how do expiration based only on time to live (TTL) and post-refresh invalidation affect result correctness, stale reads, and additional backend queries?

This study examines an e-commerce data architecture in which behavioral records are summarized into daily tables and frequently requested results are cached in Redis. Using real cosmetics events, we compare three read paths under the same requests and examine cached responses after a batch refresh. The evaluation connects query latency, backend query count, and data freshness within one implementation.

## II. Background and Related Work

### A. Redis and the Cache-Aside Pattern

In Cache-Aside, the application reads the cache first, executes the database query on a miss, and stores the resulting response with a TTL. Redis documents this application-managed pattern [9]. The cached response is derived data that can be recomputed from the database.

Caching can also operate below the final-response level. Predicate Caching reuses query-dependent intermediate data in a cloud warehouse [1]. MinMaxCache reuses time-series summaries at a granularity suited to visualization [10]. These approaches place reusable state at different points in the computation. Our system caches the exact response to a brand-and-date request. For analytical input caching, HPCache explicitly considers potential query speedup rather than access frequency alone [11], reinforcing the need to measure benefit against the underlying query cost.

### B. Pre-aggregation and Query Result Caching

Materialized aggregates trade storage and maintenance work for lower query-time cost, as developed in data-cube research [5]. More recent work combines shared expressions and materialized-view reuse across queries [6]. Noria maintains partially materialized query state for web applications [12]. These systems motivate separating reusable daily summaries from the final results stored in Redis.

Precomputed state also needs maintenance when source data changes. DBToaster uses higher-order delta processing to maintain views [13], and F-IVM combines factorized computation with incremental maintenance [14]. In this study, daily brand summaries answer range totals, while daily brand–product summaries support ranking. The refresh experiment updates these summaries before invalidating their dependent result keys.

### C. Expiration and Cache Consistency

Expiration and invalidation provide different ways to maintain cached data. The survey by Hasslinger et al. discusses TTL models and the costs associated with caching strategies [15]. TTL removes a key after a chosen interval; explicit invalidation responds to a change in the underlying data. Meta’s cache-consistency case study describes how invalidations can interact with concurrent fills [16]. CausalMesh studies causal guarantees for cached state in serverless computing [17], while An et al. examine monotonicity and consistency in caching [18]. These works treat freshness as a coordination problem as well as a storage problem. Gilbert and Lynch provide the broader consistency–availability framework for partitioned services [19]. Here, freshness is measured through a sequential database refresh and the subsequent cache reads.

## III. Dataset and Application Requirements

### A. REES46 Cosmetics Events

We use the REES46 cosmetics dataset, whose published coverage is October 2019 through February 2020 [20]. Auditing the five monthly files yielded 20,692,840 events, including 1,287,007 purchase events. The monthly event counts were 4,102,283, 4,635,837, 3,533,286, 4,264,752, and 4,156,682.

The import process normalized timestamps to UTC dates, standardized brand names, and represented missing brands with a common unknown label. Prices were converted exactly to integer hundredths for aggregation. The audit recorded 8,757,117 missing brands and 131 negative-price events; these events were retained. We report purchase-event count and observed purchase value, defined as the sum of prices on the selected purchase-event rows.

Three nested datasets were generated by deterministic hash sampling on source-file and row identifiers. All subsets cover the five months. Table I gives their measured sizes and the number of rows in the daily summary tables.

**Table I. DATASET SIZES AND DAILY SUMMARY ROW COUNTS**

| Scale | Events | Purchases | Brand daily | Product daily |
| --- | --- | --- | --- | --- |
| S | 499,293 | 30,978 | 6,257 | 29,856 |
| M | 4,998,564 | 310,975 | 15,346 | 247,625 |
| L | 20,692,840 | 1,287,007 | 21,863 | 737,673 |

### B. Business Queries

Q1 returns purchase-event count and observed purchase value for a specified brand and date range. Q2 groups the same events by product and returns the 20 products with the highest observed purchase value. Ties are resolved by ascending numeric product identifier. Both queries use half-open date intervals, [start, end).

These queries represent two levels of analytical work. Q1 adds daily brand totals; Q2 combines daily product records across the interval and sorts the resulting products. The system returns the same metrics, ordering, and response format through each read path.

## IV. System Design

### A. Storage and Read Paths

The system comprises SQLite storage, a Python query service, and Redis result caching. SQLite holds the raw events and two daily summary tables. The brand table is grouped by date and brand; the product table adds product identifier to that grain. Each table has indexes aligned with its query filters. After construction, database statistics were collected and the access paths were inspected with EXPLAIN QUERY PLAN [21].

**Table II. THREE READ PATHS**

| Path | Data access | Purpose |
| --- | --- | --- |
| B0 | Raw events | No precomputation |
| B1 | Daily summaries | Pre-aggregation |
| B2 | Redis; B1 on a miss | Incremental caching |

The comparison between B0 and B1 captures the contribution of pre-aggregation. Comparing B1 with B2 measures Redis’s incremental effect. B2 always uses the same B1 query on a miss. A cache key identifies the dataset, query type, normalized brand, date interval, and ranking parameter. Redis stores the serialized final response; separate namespaces isolate experimental groups.

### B. Refresh and Invalidation

For the freshness experiment, a deterministic subset of M-scale purchase events was held out from the initial snapshot. The system first populated the cache from that snapshot. It then imported the held-out events and updated both summary tables in one SQLite transaction.

After the commit, TTL-only reads were issued against the existing keys. The system then deleted the affected keys and measured the first refill and the following cache hit. This sequence compares the old cached response and the refreshed response against the same post-commit database state. The selected keys had nonempty initial responses and changed results after the import, including changed Top-20 responses for Q2.

## V. Experimental Methodology

### A. Experimental Setting

The experiments ran on a Windows workstation with an Intel Core Ultra 7 155H processor and 32 GB of memory. SQLite executed within the Python service, and Redis 7 ran in a local Docker container. The service reused database connections and a Redis connection pool. All paths used the same indexed databases, response representation, and timing boundary; end-to-end latency included query or cache access and response serialization. The accompanying reproduction guide records software versions and database settings.

Correctness was checked before timing by comparing the raw, pre-aggregated, and cached responses. Counts, integer values, product order, and serialized responses had to agree. Each group received 20 warm-up requests before replaying the 1,000-request timed workload. Warm-up cache entries were removed before timing, while SQLite connections remained open. Read-path order rotated across rounds.

### B. Performance Workloads

The main matrix contained three dataset sizes, two queries, and three read paths. Thirty valid 30-day query keys were selected within the dataset’s coverage. A fixed seed generated a repeated-access workload: six keys were designated hot, and each block of 100 requests contained 70 hot-key accesses and 30 accesses to the remaining keys. The identical sequence was replayed by all paths.

The main results use five rounds of the complete-coverage workload, designated C3b, for 90,000 timed requests and 1,800 warm-up requests. Its candidate windows were filtered to end on or before March 1, 2020 before seeded selection. The earlier three-round workload, C3, was retained as a date-coverage sensitivity comparison. The performance TTL was 300 s.

A supplementary experiment, C4, tested Q2 on L using seven- and 90-day windows ending on March 1, 2020. Both windows used the same 30 brands and access sequence, with three rounds per path. This comparison examines the effect of processing a longer range while preserving the brand-access pattern.

### C. Metrics and Refresh Protocol

P50 and P95 were calculated from the timed requests in each round. We report the median and observed range across rounds. For Cache and Preagg, the within-round P95 change was calculated as 100 × (P95_Cache / P95_Preagg − 1), followed by the median across paired rounds. Negative values indicate a faster cache path. Backend reduction was calculated as one minus cache-path SQL calls divided by timed requests.

The refresh protocol held out 31,038 purchase events from M, or 9.98% of its purchase events. The initial snapshot contained 279,937 purchases; importing the held-out batch restored 310,975. Ten Q1 and ten Q2 keys were populated with a TTL of 3,600 s. After the import committed, their cached responses were compared with the updated SQL truth, then invalidated, refilled, and read again. The measurements include stale responses, deleted keys, backend calls, invalidation time, and the remaining TTL.

## VI. Results

### A. Latency Across Scales and Queries

All 60 cross-path correctness checks passed at each scale. No request errors or response mismatches were recorded in the main matrix or the window experiment. Table III reports the five-round medians of P50 and P95.

**Table III. FIVE-ROUND P50 / P95 MEDIANS (ms)**

| Scale/Q | Raw | Preagg | Cache |
| --- | --- | --- | --- |
| S/Q1 | 0.134 / 1.237 | 0.041 / 0.161 | 1.288 / 9.362 |
| M/Q1 | 1.476 / 9.659 | 0.082 / 0.162 | 1.428 / 9.710 |
| L/Q1 | 7.407 / 69.164 | 0.079 / 0.163 | 1.211 / 3.822 |
| S/Q2 | 0.339 / 2.162 | 0.251 / 1.583 | 1.414 / 12.083 |
| M/Q2 | 2.047 / 12.808 | 0.785 / 5.970 | 1.506 / 10.909 |
| L/Q2 | 3.676 / 29.288 | 0.925 / 4.410 | 0.930 / 4.838 |

For Q1, raw-SQL P95 increased from 1.237 ms at S to 69.164 ms at L. Preagg remained close to 0.16 ms across all three scales. The L dataset’s 20.69 million events were summarized into 21,863 daily brand records, allowing Q1 to operate on a much smaller relation. Adding Redis increased Q1 latency at every scale.

Q2 retained more grouping and sorting work after pre-aggregation. Its Preagg P95 medians were 1.583, 5.970, and 4.410 ms at S, M, and L. Cache was slower at S and M, while the L-scale path medians were relatively close. Figure 1 shows both the path medians and their across-round ranges.

![p95_main](figures/p95_main.png)

### B. Paired Changes and Backend Calls

**Table IV. PAIRED P95 CHANGE RELATIVE TO PREAGG (%)**

| Scale/Q | Median | Minimum | Maximum |
| --- | --- | --- | --- |
| S/Q1 | +7630.10 | +3017.32 | +24088.92 |
| M/Q1 | +5266.38 | +4334.74 | +9577.71 |
| L/Q1 | +3397.77 | +1507.41 | +5771.13 |
| S/Q2 | +748.48 | +339.19 | +1002.31 |
| M/Q2 | +131.59 | −1.06 | +194.29 |
| L/Q2 | −39.24 | −52.99 | +149.86 |

The median paired P95 change was positive in five of the six combinations. L/Q2 had a median of −39.24%, with one positive round followed by four negative rounds. Its observed range was −52.99% to +149.86%. The separate path medians in Table III were 4.838 ms for Cache and 4.410 ms for Preagg. These differ from the paired estimate because each path median is calculated independently, whereas Table IV first forms a ratio within each round.

Every cache group recorded 970 hits, 30 cold misses, and 30 backend SQL calls. Both SQL-only paths made 1,000 calls, so caching reduced backend calls by 97% in every combination. The latency outcome nevertheless varied by query and scale. For L/Q2, the median hit P95 was 3.526 ms and the median miss P95 was 19.898 ms. The miss path performs the cache lookup, SQL query, and cache fill before returning the response.

### C. Time-Window Comparison

**Table V. L/Q2 WINDOW P95 (ms) AND PAIRED CHANGE (%)**

| Days | Raw | Preagg | Cache | Change % |
| --- | --- | --- | --- | --- |
| 7 | 1.018 | 0.627 | 1.300 | +136.89 |
| 90 | 25.030 | 4.229 | 1.669 | −62.28 |

With seven days of data, Preagg had a P95 median of 0.627 ms and Cache 1.300 ms; the paired change was positive in every round. With 90 days, Preagg reached 4.229 ms and Cache 1.669 ms. The median paired change was −62.28%, with all three rounds between −67.99% and −57.01%. The longer window increased the SQL work associated with product aggregation, while cached responses continued to reuse a completed ranking.

![p95_windows](figures/p95_windows.png)

### D. Coverage and Round Variation

The original C3 workload contained five keys, accounting for 166 requests, whose windows extended beyond complete date coverage. After correcting candidate selection, the six median paired-change directions remained the same. For L/Q2, the median changed from −27.80% in C3 to −39.24% in C3b.

Across C3b, nine of the 18 configurations had a maximum round P95 more than three times their minimum. L/Q2 ranged from 2.353 to 16.236 ms for Preagg and from 1.147 to 11.018 ms for Cache. These differences are visible in Figure 1 and in the paired ranges in Table IV.

### E. Freshness After Refresh

The refresh restored 310,975 purchase events and a total of 153,920,206 integer value units in both the raw table and daily summaries. All 20 selected keys had different pre- and post-refresh responses.

**Table VI. REFRESH RESPONSES FOR 20 AFFECTED KEYS**

| Phase | Hits | SQL calls | Correct |
| --- | --- | --- | --- |
| T0 first read | 0 | 20 | 20 |
| T0 repeat | 20 | 0 | 20 |
| After T1: TTL-only | 20 | 0 | 0 |
| After invalidation | 0 | 20 | 20 |
| After refill: repeat | 20 | 0 | 20 |

After the commit, every key still returned its initial response, with 3,580 s remaining on its TTL. Targeted deletion removed all 20 keys in 32.253 ms. The next 20 reads missed, queried the updated summaries, and returned the new values. A further read of every key hit the refreshed response. Among these affected keys, TTL-only reads had a 100% stale rate, and post-invalidation reads had 100% agreement with the updated SQL truth.

![freshness](figures/freshness.png)

## VII. Discussion

The effect of raw data scale on caching benefit is mediated by the representation produced through pre-aggregation. Q1's event count grew from S to L, yet the pre-aggregated path's P95 remained close to 0.16 ms. Summarizing many events into relatively few daily brand records prevented growth in the raw table from translating proportionally into query-time work. Q2 retained the work of combining products across dates and sorting the results. The computation avoided by caching therefore depends on the operations that remain after pre-aggregation, as well as the number of raw events.

The time-window experiment revealed a further trade-off. For the 90-day window, the P95 medians for Preagg and Cache were 4.229 ms and 1.669 ms, respectively, while their P50 medians were 0.319 ms and 0.814 ms. Caching reduced tail latency but increased the response time of a typical request. Whether the cache is faster thus depends on the performance objective. A service concerned with routine interactive response may favor the lower P50; one concerned with the wait experienced by slower requests may place greater weight on P95. The same results can support different system choices because these objectives address different parts of the response-time distribution.

Reducing backend calls also has value in its own right. Every cache group reduced SQL calls from 1,000 to 30, but their latency outcomes differed. Evaluation should consider both the number of hits and the query work replaced by each hit.

These findings support selecting cache candidates by query. Simple brand summaries can read the compact daily table directly, while repeated ranking queries with substantial remaining computation are stronger candidates for result caching. This concentrates caching and its maintenance work on responses with greater reuse value.

The refresh experiment extended the maintenance problem to the level of query conditions. After the database commit, the 20 affected keys still returned old responses; targeted deletion and refill replaced them with updated results. Performing the deletion presupposes that the application knows which keys are affected. Under this study's key model, a new event for a brand may fall within several overlapping date ranges and affect both brand summaries and product rankings. The design therefore needs to maintain dependencies between data changes and query results. The computation saved during reads and the range of results that must be identified and maintained during updates jointly determine the cost of using a result cache.

## VIII. Conclusion

The three-path comparison identifies the query cost remaining after pre-aggregation as a direct basis for assessing Redis's incremental value. Cache selection should reflect median latency, tail latency, and backend-access objectives, while data refreshes should maintain both summary tables and their dependent cached results. Caching consequently becomes a design choice tied to particular queries and service objectives.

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
