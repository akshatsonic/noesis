# 14: Correct a source claim

**What to build:** An administrator can reject or suppress an incorrect claim while the graph, vector index, and audit record stay consistent.

**Blocked by:** 03: Index one example source end to end.

**Status:** ready-for-agent

- [ ] Rejecting one source claim leaves independent support from other sources intact.
- [ ] Suppressing a relationship across all sources is a separate explicit action.
- [ ] Corrections record a reason and survive retries and full reindexing.
- [ ] An edited source revision is reconsidered without silently restoring an unchanged rejected assertion.

