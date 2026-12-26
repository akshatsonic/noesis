# 17: Version ontologies and reindex safely

**What to build:** An administrator adopts an ontology revision and rebuilds knowledge from current source data without exposing a partial index.

**Blocked by:** 07: Keep GitHub knowledge current; 10: Keep Slack knowledge current; 12: Keep Confluence knowledge current; 14: Correct a source claim; 15: Review uncertain entity matches; 16: Resolve conflicting source claims.

**Status:** ready-for-agent

**Additional phase gate:** [Phase 3: Incremental knowledge and evidence lifecycle](../phases/03-incremental-knowledge-and-evidence.md), including ontology impact planning (P3.09) and lifecycle verification (P3.11), precedes delivery of this rebuild workflow.

- [ ] A tenant opts into template updates or uploads a new ontology revision.
- [ ] A full reindex refetches currently available selected sources and rebuilds graph and vector results.
- [ ] The new version is validated before an atomic cutover; the prior version remains queryable until then.
- [ ] Correction and review decisions are preserved or surfaced for explicit reconsideration.

