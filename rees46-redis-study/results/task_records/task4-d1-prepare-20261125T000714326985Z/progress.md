# Execution ledger — Task 4 D1

Plan: ../Redis_REES46_Experiment_Plan_Addendum_CN.md
Task4: in progress
Scope: D1 only; no working refresh_M.db or D2 cache protocol.
Ruling: append-only run evidence and SHA-256 in fixed non-Git directory, no worktree/commit.
Pre-flight shared interface: T0 immutable clone plus separate Heldout events_raw schema; T1 truth from read-only main M; future Task5 will copy T0 and apply Heldout, not mutate T0.
RED: seven new tests failed for missing module. GREEN: targeted7/7, full39/39.
Independent read-only review: ready; no Critical/Important.
Final: minor (deferred): Heldout metadata complete flag is set before final ANALYZE/integrity; successful runs unaffected, failed runs must not be consumed from metadata alone. Full Gate4 will independently check final integrity/counts/truth before Task5 is eligible.
Ruling: review covered implementation only; real M counts/disk/output verification follows. No Task5 or performance/statistical claims in Task4. Cost: code readiness alone is not a Gate4 pass.
Audit helper failure: first independent acceptance attempt raised NameError for missing sqlite3 import before any DB opened. Root cause identified from traceback; fix helper only and rerun full acceptance. Formal D1 files retained unchanged; no split rerun.
Actual D1: T0purchase279937 + Heldout31038 = source310975; fraction9.980867%; mapping863; keys20 across20brands20startdates.
Independent acceptance: final bothDB integrityok, exact full source payload partition, exact rational hash-selected set, count/value/nonpurchase conservation,20 Raw/Preagg truths and863mapping rows recomputed; source/earlier results unchanged.
Audit import omission fixed and full acceptance rerun successfully; no experiment rerun and no formal output mutation.
Task4: complete — tests7/7 targeted,39/39 full; Gate4passed; Stopfalse; Task5 pending and working/result targets absent. Final manifest includes source snapshots, producedDB/CSV/JSON and updated plan. One nonblocking failure-marker minor retained in review/report.
