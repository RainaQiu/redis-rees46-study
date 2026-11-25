# Execution ledger — Task5 D2

Plan: ../Redis_REES46_Experiment_Plan_Addendum_CN.md
Task5: in progress
Scope: Task5 only, controlled serial T0-T4 freshness, TTL3600, run_id/namespace d2-freshness-v1. No Task6 analysis.
Ruling: fixed non-Git project directory; use independent Run ID, SHA-256 and source snapshots in place of git worktree/commits.
Pre-flight shared interfaces: consume immutable D1 T0/Heldout,20key canonical truths; create separate working refresh_M.db; CSV provides affected_key_count/stale_before/stale_after and perstage truth/hit/backend/TTL for future E1.
RED:7 failures for missing D2 module; targeted GREEN7/7; full GREEN46/46 after dead conditional cleanup.
Independent code review: ready; no Critical/Important.
Final: minor (deferred): TTL expiry between bulk TTL snapshot and GET/DEL stops with a generic state/delete-count failure rather than invalid_ttl_expired. Such runs remain failed and cannot satisfy Gate5. Boundary-classification tests can be strengthened later.
Ruling: explicit heldout_database keyword extends protocol interface while preserving first5 positional args; no hidden path inference. Cost: direct callers must supply Heldout explicitly.
Ruling: owned external sentinel remains with TTL3600 through independent audit, which verifies preservation then removes only that exact run-owned sentinel; this cleanup is separate from20-key T3 DEL metric. Interrupted audit may leave the bounded-TTL sentinel.
Review scope rulings: exclude concurrent external mutation under controlled serial design; independently audit actual DB equality/hashes after run; no Task6 or broad redesign. Code readiness is not Gate5 acceptance.
Real D2: all20 T0miss/hit; T1 atomic31,038heldoutcommit; T2all20hit/T0/backend0/TTL3580; exactDEL20 withTTL3580; T4miss20/backend20 thenhit20/backend0; stale20->0.
Independent acceptance: all20 phase records/canonicalbytes/SHA/TTL/order/cacheidentities validated; working integrityok; full raw4,998,564 and aggregate15,346/247,625 rows exactly equal originalM; frozen inputs unchanged.
Sentinel preserved through protocol and independent audit, then only that explicitly owned sentinel removed as separate fixture cleanup. No owned Redis leftovers.
Task5: complete; targeted7/7, full46/46; Gate5passed, Stopfalse; Task6pending. CSV/summary/workingDB hashes verified; implementation unchanged since tests. One nonblocking TTL-boundary failure-classification minor retained in report.
