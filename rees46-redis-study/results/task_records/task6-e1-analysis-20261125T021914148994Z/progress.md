# Execution ledger — Task6 E1

Plan: ../Redis_REES46_Experiment_Plan_Addendum_CN.md
Task6: in progress
Scope: E1 only; six tables, analysis_summary.json, three SVG figures; no E2 or First Draft edit.
Ruling: fixed non-Git directory, independent Run ID/SHA-256/source snapshots; no worktree or commits.
Shared interfaces: read formal round summaries (5C3b,3C3,3C4) and20-row D2 CSV, preserve warmup exclusion, paired repeats, affected-key denominator, separate Hit/MissP95.
Dependency setup: first pip failed due HTTP/HTTPS/ALL_PROXY localhost9674 unavailable (initial mirror hypothesis corrected). Per-process env removed only proxy/index overrides and used official PyPI; Matplotlib3.11.2 installed, exact version appended to requirements, global config unchanged. Logs retained.
TDD:9missing-module RED; initial9GREEN; added data-driven interpretation test had Pandas3 int-assignment setup error, corrected fixture, removed new helper and observed intended missing-feature RED, then implemented fresh;10GREEN.
Independent review Important fixes: failed-warmup guard and exact provenance recipes both RED->GREEN; targeted12/12, full58/58;697 real numeric/bool table cells covered before official output.
Final: minor (deferred): generic summarizer can drop missing/nonfinite Hit/MissP95; actual source components finite/complete in preflight.
Final: minor (deferred): overlapping output trees not generally rejected; registered actual outputs are disjoint and checked.
Ruling: user requires SVG and plotting skill asks PDF/PNG, so export three matching sets of SVG/PDF/PNG without new experiment factors. One src/analyze_results.py is the reproducible figure generator instead of redundant per-figure wrappers.
Ruling: show marginal path P95 medians in figures and separately paired changes in tables/JSON, explicitly noting L/Q2 estimator-direction discrepancy; no ratio of medians substitutes for paired changes.
Official analysis: e1-707d22988e2e4a87a6b99fbef05271c9; main18/sensitivity6/C4six/backend6/freshness1/claims702, one summaryJSON, three SVG/PDF/PNG sets.
Independent acceptance: all702 source/operator/unit recipes recomputed without analysis implementation; every697numeric/bool table cell covered; allthreePNG visually inspected and SVG/PDF/PNG validated.
Final: original coverage5keys/166requests independently recalculated; allimmutable inputs/DB/results unchanged; allnine unstable configs retained; LQ2 paired-vs-marginal estimator discrepancy explicit.
Task6: complete — targeted12/12 full58/58; twoImportantreviewfindings RED->GREEN, twoMinorsdeferred but actualinputs/dirs checked; Gate6passed, Stopfalse; Task7pending, FirstDraftuntouched.
