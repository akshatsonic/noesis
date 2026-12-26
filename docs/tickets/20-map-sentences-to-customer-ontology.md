# 20: Map sentences to the customer ontology

Build ontology-constrained sentence extraction as reviewable proposals.

- [x] Ingestion and existing portal sources can request extraction through a configured language model.
- [x] Proposals use only active ontology classes/properties and retain exact quoted evidence and offsets.
- [x] Malformed or unsupported model claims never enter the graph.
- [x] A tenant confidence threshold routes validated proposals to automatic publication or manual review; automated decisions remain audited.
- [x] Approval publishes cited claims; rejection records reviewer, time and reason.
- [x] Source revisions and ontology changes prevent approval of stale proposals.
- [x] Retry is idempotent; approved claims participate in correction, matching, conflicts and search.
- [x] Local setup and CLI usage are documented and verified through review/search tests.

Model extraction proposes interpretations; validation does not guarantee correctness. Existing structured extraction remains available. Remote processing requires tenant destination approval.

Validation: full 56-test Django suite passed against Memgraph; all 8 mapping tests passed again after the final prompt clarification. Django checks, migration drift checks, and mypy passed. Live local gemma2:2b produced the supported dependsOn claim for “Atlas depends on Search.” with exact offsets 0–24. Migration 0008 is applied locally.
