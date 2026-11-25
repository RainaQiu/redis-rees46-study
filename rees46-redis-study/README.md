# REES46 Redis Experiment

## A1–C3 historical record

- A1 environment and source-file check completed on 2026-11-16.
- The five source CSV files are present under `../dataset/` relative to this project directory. Their names and byte sizes are recorded in `results/environment.json`.
- Python 3.14.3 and SQLite 3.50.4 are available. Redis 7 is running in Docker container `redis-nosql-course`; `redis-cli ping` returned `PONG`.
- `redis-py` 5.2.1 is installed in the active Python environment and recorded in `requirements.txt`.
- D: has 210.4 GB free.
- A2 completed with Pandas 3.0.2 in 250,000-row chunks. Audited 20,692,840 rows and 1,287,007 purchase events across all five files. Monthly counts reconcile to the totals in `results/audit_summary.csv` and `results/audit_quality.json`.
- Audit findings: 8,757,117 rows have blank brand, 20,339,246 have blank `category_code`, and 131 have negative prices. No invalid timestamps, malformed rows, or prices with more than two decimal places were found. The duplicate count (1,109,092) covers duplicates detected within each chunk only; duplicates crossing chunk boundaries are not counted.
- The initial S construction and correctness stage was followed by the M/L builds and completed C3 run recorded below.
- A3 completed: deterministic SHA-256 threshold sampling is configured with seed `46046`; S/M/L target 500,000 / 5,000,000 / 20,692,840 rows and nested membership. SQLite PRAGMA, indexes, data rules, and TTL values are fixed in `configs/experiment.yaml`.
- A 1,000-row-per-month validation selected 119 S rows and 1,227 M rows from 5,000 inspected source rows. All five months had S/M coverage; nestedness and repeatability violations were both 0, and a second run produced identical output.
- B1 completed: `data/rees46_S.db` contains 499,293 sampled rows across all five months (target ≈500,000), including 30,978 purchase events and 2 retained negative-price rows. A review corrected `product_id` from TEXT to INTEGER so Q2 tie ordering is numeric; the database was rebuilt with the same seed. Its pre-aggregation size was 80,613,376 bytes. SQLite `integrity_check` returned `ok`; all source keys are unique and all 499,293 pass the S hash predicate. A second prepare invocation skipped re-import.
- B2 completed: `daily_brand_metrics` has 6,257 rows and `daily_brand_product_metrics` has 29,856 rows. Raw and both aggregate paths reconcile to 30,978 purchase events and 15,194,112 cents. All four Q1/Q2 explain plans use their intended indexes. The post-index/aggregation database size is 107,524,096 bytes.
- B3 completed: `src/queries.py` provides Q1 and Q2 Raw/Pre-aggregated paths with shared brand/date validation, half-open windows, integer amounts, numeric stable product ordering, empty-result semantics, and canonical JSON bytes. On real S data, `runail` for `[2019-12-01, 2020-01-01)` produced 468 purchase events and 132,927 cents on both Q1 paths; both Q2 paths returned the same ordered Top-20 and identical serialized bytes. Evidence is in `results/query_smoke_S.json`.
- B4 completed: `src/cache_service.py` uses a reusable Redis connection pool, normalized SHA-256 cache identities, application namespaces, query versions, `SETEX`, Preagg-only miss fallback, and per-request Hit/Miss, backend-call, SQL-component, and end-to-end metrics. A real S smoke run issued Q1/Q2 Miss→Hit pairs: 4 requests, 2 misses, 2 hits, and 2 backend queries; both hits made 0 SQLite calls and returned the same JSON bytes as their misses. Evidence is in `results/cache_smoke_S.json`.
- B5 completed: seed `46046` selected 30 distinct non-empty 30-day Query Keys spanning 30 brands and 30 start dates. Q1 and Q2 produced 60 validation rows; Raw, Pre-aggregated, and Redis Cache Hit results, canonical bytes, Count/value fields, and ordered Top-20 content all matched. All 60 rows passed, Cache Hits made 0 backend queries, and no B5 Redis keys remained. Evidence is in `results/validation_results.csv` and `results/validation_key_selection.json`.
- B6 completed: `configs/query_workload.csv` contains 1,000 deterministic requests generated with seed `46046`. Six of the 30 validated keys are designated hot; every 100-request block contains exactly 70 hot-key and 30 tail-key requests. This is a synthetic workload design assumption, not observed user traffic.
- The S smoke ran Q1/Q2 × Raw/Preagg/Cache. Every group used the same 20 warm-up and 100 timed request parameters. The raw log contains 720 rows (120 warm-up and 600 timed); all six timed groups completed with zero SQL/Redis errors and zero cross-path response-digest mismatches. Both Cache groups recorded 82 Hits, 18 Misses, and 18 backend queries during their 100 timed requests. No B6 Redis keys remained. Evidence is in `results/benchmark_smoke_S_raw.csv` and `results/benchmark_smoke_S_summary.csv`. Smoke latency values are diagnostic only, not formal performance conclusions.
- C1 completed: `data/rees46_M.db` contains 4,998,564 deterministically sampled events across all five months, including 310,975 purchase events and 33 retained negative-price rows. Its final post-aggregation/index size is 1,063,518,208 bytes. Raw and both aggregate tables reconcile to 310,975 purchase events and 153,920,206 cents; `integrity_check=ok`, all intended indexes are present, and M query plans are isolated in `results/explain_plans_M.txt`.
- A complete source-identity anti-join checked all 499,293 S keys against M and found zero missing keys, proving `S ⊂ M`. M validation reused all 30 S keys and produced 60/60 passing Q1/Q2 Raw/Preagg/Cache rows with no Redis leftovers. Evidence is in `results/subset_S_M.json`, `results/validation_key_selection_M.json`, and `results/validation_results_M.csv`.
- C2 completed: `data/rees46_L.db` contains all 20,692,840 audited events across the five source months, including 1,287,007 purchase events and 131 retained negative-price rows. Monthly total and purchase counts exactly match the A2 audit. The final post-aggregation/index database size is 4,398,653,440 bytes.
- L Raw and both aggregate tables reconcile to 1,287,007 purchase events and 634,800,487 cents; `integrity_check=ok`, all intended indexes are present, and L query plans are isolated in `results/explain_plans_L.txt`. A complete source-identity anti-join checked all 4,998,564 M keys against L and found zero missing keys, proving `M ⊂ L`. L validation reused all 30 M keys and produced 60/60 passing Q1/Q2 Raw/Preagg/Cache rows with no Redis leftovers.
- C3 completed all 18 configurations across three rounds, with 54,000 timed requests and 1,080 warm-up requests. Every group used the same ordered workload on all three paths. Path order rotated each round. All response digests agreed across paths and the logs recorded zero request errors.

## Reproduce C3

From the study directory, run `python src/benchmark.py --formal --output-dir results/c3-repeat` with the three completed databases and local Redis available. Choose a fresh destination for each run. The command reads the B6 workload from `configs/query_workload.csv`.

Each group runs the same 20-request warm-up prefix before replaying the full 1,000-request sequence. Redis uses a fresh namespace for each group and clears that group's warm-up keys before timing. The SQLite connection stays open through warm-up and timing. A cold miss is the first timed lookup for an absent key. A subsequent miss uses the `miss` label. The runner logs Redis server-wide `used_memory` before and after each timed group.

The completed run is in `results/benchmark_raw.csv` and `results/benchmark_summary.csv`. The summary reports percentiles per round from timed requests using linear interpolation. Each cache group recorded 970 hits, 30 cold misses and 30 SQLite calls. All 54 group summaries used 1,000 timed requests.

## Project layout

Implementation and experiment outputs live in this directory. Original CSVs remain in the sibling `../dataset/` directory and must not be modified.

## Final study and reproduction guide (2026-11-24)

All addendum Tasks 0–7 have passed. Final acceptance and the completed manuscript handoff are recorded in `results/task_records/task7-e2-final-20261125T025641945858Z/task7_review.json` and `task7_completion.md`. The historical A1–C3 record above is retained. No experimental stage was skipped.

Study specification: [detailed plan](../Redis_REES46_Detailed_Experiment_Plan_CN.md), [addendum and Gate 0–7 records](../Redis_REES46_Experiment_Plan_Addendum_CN.md), [task checklist](../Redis_REES46_Luna_Task_Breakdown_CN.md). Interpretation limits and operational protections are collected in [Research Guardrails](../Redis_REES46_Research_Guardrails_CN.md).

### Environment and inputs

Run PowerShell commands from `D:\Course_MISM\Nosql\Project\Redis_REES46_Experiment\rees46-redis-study`. Python 3.14.3, SQLite 3.50.4, pandas 3.0.2, PyYAML 6.0.3, redis-py 5.2.1 and Matplotlib 3.11.2 are recorded in the environment reports and `requirements.txt`. Redis runs in Docker container `redis-nosql-course`, exposed at `127.0.0.1:6379`, DB 0. Task7 records the exact Redis server version and available disk space in `technical_acceptance.json`; the earlier A1 free-space reading is historical.

```powershell
python --version
python -m pip install -r requirements.txt
docker version
docker start redis-nosql-course
docker exec redis-nosql-course redis-cli ping
python -m unittest discover -s tests -v
```

If Docker Desktop is stopped, start it before the Docker commands. `PONG` and successful tests are the expected checks. The prior Matplotlib installation required removing an unavailable local proxy only for that installation subprocess; its logs are in the Task6 record. A working network/proxy is needed for a fresh dependency installation.

Five source files are read from `../dataset/`, covering `[2019-10-01, 2020-03-01)`:

| File | Bytes | Events | Purchase events |
|---|---:|---:|---:|
| 2019-Oct.csv | 482,542,278 | 4,102,283 | 245,624 |
| 2019-Nov.csv | 545,839,412 | 4,635,837 | 322,417 |
| 2019-Dec.csv | 415,302,972 | 3,533,286 | 213,176 |
| 2020-Jan.csv | 501,792,804 | 4,264,752 | 263,797 |
| 2020-Feb.csv | 488,799,986 | 4,156,682 | 241,993 |
| Total | 2,434,277,452 | 20,692,840 | 1,287,007 |

Dataset acquisition: [REES46 publisher directory](https://rees46.com/en/datasets) links to the Cosmetics dataset. Local file sizes and full audit outputs are in `results/environment.json`, `audit_summary.csv` and `audit_quality.json`.

### Recheck the completed evidence

The following checks do not repeat performance or refresh experiments:

```powershell
python -m unittest discover -s tests -v
```

The run-local `final_audit.py` performs the full final audit (tests, original/C3b/C4 counts and zero-error summaries, six read-only SQLite integrity checks and aggregation totals, known Redis namespaces, and prior-evidence fingerprints). It is tied to the recorded local baseline; use its saved reports for inspection. Running it again rewrites only its own audit reports. Tests use temporary fixture databases and owned Redis keys.

### Rebuild in an independent study copy

For a complete rebuild, copy the implementation, `requirements.txt` and `configs/experiment.yaml` into a new `rees46-redis-study` directory with a sibling `dataset` directory containing the same five source files. Start with empty `data`, `results`, `figures` and generated-workload destinations. `prepare.py` derives the project root from its script location, so changing the shell directory alone does not redirect its databases. The commands below describe that new copy. They are reproduction recipes, not commands rerun during Task7.

Use Seed 46046 throughout. SQLite uses WAL, synchronous NORMAL, 131072 KiB cache, MEMORY temp store and 5000 ms busy timeout. Index columns and sampling probabilities are in `configs/experiment.yaml`. Dates are half-open; Q2 uses k=20 and numeric product ID ascending for ties.

#### A2–B5 and C1–C2: audit, sampling, databases and correctness

```powershell
python src/audit.py --data-dir ../dataset --results-dir results
python src/sampling.py --config configs/experiment.yaml --data-dir ../dataset --rows-per-file 1000 --output results/sampling_validation.json
python src/prepare.py --scale S
python src/aggregate.py --scale S
python src/validate.py --scale S --database data/rees46_S.db --namespace reproduce-b5-S --output results/validation_results.csv --selection-output results/validation_key_selection.json
python src/prepare.py --scale M
python src/aggregate.py --scale M
python src/subset_check.py --smaller-database data/rees46_S.db --larger-database data/rees46_M.db --smaller-scale S --larger-scale M --output results/subset_S_M.json
python src/validate.py --scale M --database data/rees46_M.db --preferred-selection results/validation_key_selection.json --namespace reproduce-b5-M --output results/validation_results_M.csv --selection-output results/validation_key_selection_M.json
python src/prepare.py --scale L
python src/aggregate.py --scale L
python src/subset_check.py --smaller-database data/rees46_M.db --larger-database data/rees46_L.db --smaller-scale M --larger-scale L --output results/subset_M_L.json
python src/validate.py --scale L --database data/rees46_L.db --preferred-selection results/validation_key_selection_M.json --namespace reproduce-b5-L --output results/validation_results_L.csv --selection-output results/validation_key_selection_L.json
```

`prepare` reads the source CSVs and configuration, writing `data/rees46_{scale}.db` and prepare reports. `aggregate` reads that DB, creates daily tables and indexes, runs ANALYZE, and writes aggregate reports and explain plans. `validate` checks Q1/Q2 through Raw/Preagg/Cache and saves 60 correctness rows and the 30 selected keys per scale. The original A1–C3 file inventory remains in the historical record above; implementation files include `queries.py`, `cache_service.py`, `data_dictionary.md`, query/cache smoke JSONs, and their tests.

#### B6–C3: historical workload and three-round matrix

```powershell
python src/benchmark.py --selection results/validation_key_selection.json --workload configs/query_workload.csv --request-count 100 --warmup-count 20 --run-id reproduce-b6-smoke --raw-output results/benchmark_smoke_S_raw.csv --summary-output results/benchmark_smoke_S_summary.csv
python src/benchmark.py --formal --workload configs/query_workload.csv --request-count 1000 --warmup-count 20 --repeats 3 --run-id reproduce-c3 --output-dir results
```

The first command generates the 1,000-request workload and a 720-row smoke log with six summary rows. C3 produces 55,080 raw rows (54,000 timed plus 1,080 warm-up) and 54 summary rows. The existing historical Run ID is `c3-b79b891191354bd5951de3202bada2f8`.

#### C3b: full-coverage keys, smoke and five rounds

```powershell
python src/validate.py --database data/rees46_S.db --scale S --seed 46046 --key-count 30 --window-days 30 --k 20 --max-end-date-exclusive 2020-03-01 --namespace reproduce-c3b-S --output results/c3b/validation/validation_results_c3b.csv --selection-output results/c3b/validation/validation_key_selection_c3b.json
python src/validate.py --database data/rees46_M.db --scale M --preferred-selection results/c3b/validation/validation_key_selection_c3b.json --max-end-date-exclusive 2020-03-01 --namespace reproduce-c3b-M --output results/c3b/validation/validation_results_c3b_M.csv --selection-output results/c3b/validation/validation_key_selection_c3b_M.json
python src/validate.py --database data/rees46_L.db --scale L --preferred-selection results/c3b/validation/validation_key_selection_c3b.json --max-end-date-exclusive 2020-03-01 --namespace reproduce-c3b-L --output results/c3b/validation/validation_results_c3b_L.csv --selection-output results/c3b/validation/validation_key_selection_c3b_L.json
python src/benchmark.py --selection results/c3b/validation/validation_key_selection_c3b.json --workload configs/query_workload_c3b_full_coverage.csv --request-count 100 --warmup-count 20 --run-id reproduce-c3b-smoke --max-end-date-exclusive 2020-03-01 --raw-output results/c3b/smoke/benchmark_raw.csv --summary-output results/c3b/smoke/benchmark_summary.csv
python src/benchmark.py --formal --workload configs/query_workload_c3b_full_coverage.csv --request-count 1000 --warmup-count 20 --repeats 5 --run-id c3b-full-coverage-v1 --max-end-date-exclusive 2020-03-01 --output-dir results/c3b/formal
```

Existing Task1 evidence uses `results/c3b/validation/validation_results_c3b_S.csv`, `workload_smoke_raw.csv` and `workload_smoke_summary.csv` (the last two are in the same validation directory). The fresh-copy recipes above choose their own S/smoke output names.

The last command is the exact completed formal invocation. In the current evidence directory it refuses to overwrite existing output. C3b reuses the original scheduler, filtering complete 30-day candidate windows before seeded shuffling. Its actual latest end date is 2020-02-27. The corrected workload is the primary paper matrix: 90 summary rows and 91,800 raw rows (90,000 timed plus 1,800 warm-up). Every cache group has 970 hits and 30 backend calls. Each path runs the same request sequence; path order rotates across rounds; warm-up cache keys are removed before timing.

Original C3 remains a sensitivity comparison because five of its keys (166 requests in the workload) extend beyond full date coverage. C3b and C3 are separate datasets, with five and three rounds respectively. `results/analysis/c3_vs_c3b_sensitivity.csv` preserves both. Their six paired median P95 directions agree.

#### C4: L/Q2 window supplement

```powershell
python src/window_benchmark.py --database data/rees46_L.db --seed 46046 --brand-count 30 --requests 1000 --warmup-count 20 --repeats 3 --run-id c4-98a1f5ff2dec4677bdeffb3f89f910e0 --output-root results/c4
```

Reads L/config and selects 30 common eligible brands. Writes `common_brands.json`, `study_summary.json`, and each `window_7`/`window_90` directory's workload, correctness CSV, benchmark raw/summary. Each window has 30 passing validations, 9 summaries and 9,180 raw rows (9,000 timed plus 180 warm-up). The windows are `[2020-02-23,2020-03-01)` and `[2019-12-02,2020-03-01)`; brand/request identities are shared.

#### D1/D2: real-event snapshots and controlled refresh

```powershell
python src/prepare_freshness.py --source-database data/rees46_M.db --t0-database data/refresh_M_T0.db --heldout-database data/refresh_M_heldout.db --seed 46046 --heldout-fraction 0.10 --q1-count 10 --q2-count 10 --window-days 30 --max-end-date-exclusive 2020-03-01 --summary-output results/freshness_prepare_summary.json --selection-output results/freshness_key_selection.json --heldout-id-output results/freshness_heldout_event_ids.csv --mapping-output results/freshness_key_event_mapping.csv
python src/freshness.py --t0-database data/refresh_M_T0.db --working-database data/refresh_M.db --heldout-database data/refresh_M_heldout.db --selection results/freshness_key_selection.json --namespace d2-freshness-v1 --run-id d2-freshness-v1 --output results/freshness_results.csv --summary-output results/freshness_summary.json
```

D1 reads M, retaining all nonpurchase events and deterministically holding out 31,038 purchase events (9.980867%). It writes immutable T0/Heldout databases and four reports, including 20 changed keys and 863 event-to-key mapping rows. T0/Heldout purchase counts are 279,937/31,038. D2 copies T0 into the working DB, fills cache at TTL=3600, imports heldout and updates both aggregates in one transaction, observes TTL-only values, deletes the exact affected keys, and checks refill and subsequent hits. Its 20-row result has stale 20→0, DEL=20, refill misses=20, and T2/T3 TTL=3580 seconds. A run-local wrapper additionally created and verified an unrelated owned sentinel; this audit-only sentinel is not required by the CLI recipe.

#### E1: tables and figures

```powershell
python src/analyze_results.py --c3-original results/benchmark_summary.csv --c3b results/c3b/formal/benchmark_summary.csv --c4-root results/c4 --freshness results/freshness_results.csv --output-dir results/analysis --figure-dir figures
```

The exact completed invocation reads original C3, C3b, C4 and D2, plus their workloads/configuration. It writes six CSVs and `analysis_summary.json`, and three figures each in SVG/PDF/300-DPI PNG. Row counts: main P95=18, sensitivity=6, C4=6, backend=6, freshness=1, claims map=702. The claims map covers 697 numeric/Boolean table cells and five input-count records. Analysis Run ID: `e1-707d22988e2e4a87a6b99fbef05271c9`. The Task6 independent audit replays every evidence recipe and records figure inspection.

### Storage and run records

| Artifact | Final bytes | Additional space when building it |
|---|---:|---|
| S database | 107,524,096 | DB plus import/index temporary files |
| M database | 1,063,518,208 | DB plus import/index temporary files |
| L database | 4,398,653,440 | DB plus import/index temporary files |
| T0 database | 1,063,518,208 | M backup and aggregate workspace |
| Heldout database | 6,873,088 | Heldout plus report files |
| D2 working database | 1,064,349,696 | Another T0 copy plus refresh/WAL workspace |

Retaining the six final databases requires about 7.18 GiB, in addition to the 2.27 GiB source CSVs, results, dependencies and temporary files. For a fresh full build, allow at least 20 GiB free as a planning allowance; peak usage was not profiled. Before D1 the required additional free space is at least 4 GB. C3b CSV size is roughly 5/3 of original C3; C4 adds 18,360 raw rows. Exact result sizes and final free bytes are recorded in Task7's manifests/reports.

Each step reads only its stated inputs, except database preparation/aggregation and the D2 working copy, which write their named databases. Time, errors and negative latency findings remain in the logs. Complete commands, tests, fingerprints and acceptance reports for Tasks1–6 are in `results/task_records/task1-*` through `task6-*`; Task0 is under `results/preflight/`. Dates displayed in the plan use America/New_York; Run IDs and protocol timestamps use UTC.

### RQ-to-evidence map

| Research question | Primary evidence | Manuscript location |
|---|---|---|
| RQ1: three-path latency and backend calls | C3b raw/summary; `analysis/main_p95_table.csv`; `cache_backend_table.csv`; `figures/p95_by_scale_query.svg` | IV Methodology, V-A/B Results, VI Discussion |
| RQ2: scale, query and window effects | C3b scale/query groups; C4 window logs; `c4_window_table.csv`; `c3_vs_c3b_sensitivity.csv`; `figures/q2_window_p95.svg` | V-A/C/D Results, VI Discussion |
| RQ3: TTL-only and invalidation | D1 truth/selection/event mapping; `freshness_results.csv`; `freshness_summary.json`; `analysis/freshness_table.csv`; `figures/freshness_correctness.svg` | IV-C Methodology, V-E Freshness, VI Discussion; boundaries in separate Research Guardrails |

The latest manuscripts are [Chinese Word](../papers/Redis_Cache_Aside_Cosmetics_Final_IEEE_CN.docx), [English Word](../papers/Redis_Cache_Aside_Cosmetics_Final_IEEE_EN.docx), [Chinese Markdown](../papers/manuscript_cn.md), and [English Markdown](../papers/manuscript_en.md). The earlier source draft is preserved in [papers/archive](../papers/archive/). Its content is based on the verified analysis, not the historical pilot. Operational safeguards, scope restrictions, declarations needing author confirmation, and interpretation limits are in the separate Research Guardrails file linked above.

