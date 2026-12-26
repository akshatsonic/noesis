# GitHub to search skeleton

Starting point: `966d08f`. Work stays on the current branch, with a commit for each completed slice.

- [x] GitHub selected repository/branch ingestion with pinned evidence links and repeatable sync (05).
- [x] Durable source claim rejection and relationship suppression with reasons (14).
- [x] Evidence-backed entity link/separate review (15).
- [x] Source priority rules and inspectable unresolved conflicts (16).
- [x] Tenant administrator search combining retrieval and graph evidence with citations and abstention (19 skeleton).
- [x] Connect portal navigation and document a full demo flow.
- [x] Run focused checks, full suite, and review changes against the starting point.

Scope: Slack and Confluence are deferred. GitHub history (06), automated sync (07), full reindex (17), and quantitative evaluation (18) remain follow-up work. Search is an administrator-only skeleton until evaluation and a broader access model are complete.

Validation: all 48 Django tests passed against the real test Memgraph instance; Django system checks and migration drift checks passed; mypy passed for the six new connector, review, and search modules. Local migrations 0006 and 0007 are applied. Standards and spec reviews found timestamp, RDF literal identity, retrieval filtering, credential isolation, source identity, and alias suppression issues; all were corrected in follow-up commits.
