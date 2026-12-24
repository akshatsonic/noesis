# 20: Map sentences to the customer ontology

Build ontology-constrained sentence extraction as reviewable proposals.

- [ ] Ingestion and existing portal sources can request extraction through a configured language model.
- [ ] Proposals use only active ontology classes/properties and retain exact quoted evidence and offsets.
- [ ] Malformed or unsupported model claims never enter the graph.
- [ ] All proposals require tenant administrator approval; confidence is advisory.
- [ ] Approval publishes cited claims; rejection records reviewer, time and reason.
- [ ] Source revisions and ontology changes prevent approval of stale proposals.
- [ ] Retry is idempotent; approved claims participate in correction, matching, conflicts and search.
- [ ] Local setup and CLI usage are documented and verified through review/search tests.

Model extraction proposes interpretations; validation does not guarantee correctness. Existing structured extraction remains available. Remote processing requires tenant destination approval.
