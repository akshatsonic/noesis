# 18: Measure extraction and retrieval quality

**What to build:** The team can run a repeatable evaluation covering product questions, provenance, conflicts, freshness, and a text/vector baseline.

**Blocked by:** 06: Show what changed in GitHub history; 09: Index Slack attachments; 11: Index Confluence pages and attachments; 13: Extract evidence from images; 15: Review uncertain entity matches; 16: Resolve conflicting source claims; 17: Version ontologies and reindex safely.

**Status:** ready-for-agent

- [ ] The dataset includes ordinary and multi-step questions, stale sources, conflicts, and source changes.
- [ ] The dataset covers the phase 3 lifecycle: late context, selective reconsideration, entity merges/splits, retained independent support, correction persistence, and evidence deletion/expiry. Report affected extraction/embedding work as well as answer quality.
- [ ] Results report grounded accuracy, citation quality, freshness, latency, and cost.
- [ ] The graph approach is compared against text/vector retrieval on the same questions.
- [ ] The evaluation identifies release thresholds before a database or model stack is treated as final.

