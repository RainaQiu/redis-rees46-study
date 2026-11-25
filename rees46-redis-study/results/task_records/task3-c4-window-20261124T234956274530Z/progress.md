# Execution ledger — Task 3 C4

Plan: ../Redis_REES46_Experiment_Plan_Addendum_CN.md
Task3: in progress
Scope: Task3 only; L/Q2 supplemental; 7/90 day windows; same30brands, seed46046, k20, TTL300, requests1000, warmup20, repeats3.
Ruling: use plan fixed non-Git directory and SHA-256 plus snapshots; no worktree/commit scaffolding.
Pre-flight shared interfaces: extend benchmark._run_round(query_types=...) with q1/q2 default; C4 passes q2 only. Existing C3/C3b output schemas reused for future E1 consumption, with C4 supplemental run_type.
RED observed: tests_red.log records missing C4 module and query_types interface. GREEN: targeted8/8 and full32/32.
Independent review: no Critical/Important findings; implementation ready for specified C4 command.
Final: minor (deferred): pin seeded brand selection/order regression with >30 eligible fixture brands; current code correct, real preflight independently verifies full candidate shuffle and selection.
Rulings on declined scope: small fixture parameters allowed but actual command uses required30/1000/3; passed flag needs independent full CSV acceptance; unchanged legacy runner behavior retained; E1 handles performance conclusions.
Real preflight: 204 common brands; independently sorted/shuffled Seed46046 selection of30 and exact order verified. L DB remains same SHA as Task2 integrity=ok.
Task 3: complete — targeted8/8, full32/32; both windows30/30 canonical validation before timing; each9summary/9180raw/9000timed/180warmup; all Cache970hit30cold30backend; errors0/mismatches0; Namespace0; Gate3passed; Stopfalse.
Final: independent pandas round P95 median/min/max checks match, all output hashes match, implementation unchanged since green tests, original C3/C3b/L preserved, Task4 pending. One nonblocking seeded-selection regression test improvement remains recorded.
