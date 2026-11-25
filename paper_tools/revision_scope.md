# Revision scope and peer-review response

User authority: revise wording of the completed Markdown paper; retain the previous IEEE first draft's introduction/related work with modest adjustments; produce Chinese and English IEEE DOCX; increase references; keep guardrails in the separate sidecar; no new experiments.

The later user-supplied peer review is treated as feedback within that authority:

| Feedback | Revision |
|---|---|
| Explain relevance of grouped citations | Attribute findings to specific systems/authors; cite each supporting statement; correct original metadata and CausalMesh version |
| Incomplete results interrupt sequence | Populate results, discussion and conclusion from verified REES46 analysis |
| Claims need actual results | Six numeric tables and three figures; retain paired P95 definition and measured range |
| Dense background | Shorten the three original related-work subsections; remove repeated GET/miss/fill descriptions from later design |
| Consistent focus | Retain all three original RQs and brand-summary/Top20 use cases |
| More environment detail for reproducibility | Give workstation CPU/memory, local SQLite/Redis topology, connection reuse and timing conditions; complete package versions/settings stay in the existing README |
| Review item7 says insufficient information | No missing question is invented and no corresponding finding is fabricated |

Original introduction and related-work scope is retained. Experimental sections are updated to the executed protocol. Original DOCX and base Markdown remain unchanged, and final deliverables receive new filenames.

Current CPU/memory were queried read-only on this same workstation (Intel Core Ultra7 155H;31.61GiB installed≈32GB) to improve environment description. This is retrospective environment documentation, not a new experiment. All performance/freshness numbers remain from completed study artifacts.

ARS is used for scoped drafting/citation compliance and a source-bound language check, not a full peer-review panel. No author decisions are inferred beyond the user's explicit instructions; no research results or external model calls are added.
