# Phase 3 implementation session

Base commit: `5c7c975`. Spec: [phase plan](phases/03-incremental-knowledge-and-evidence.md).

- [x] P3.01–P3.02: durable mentions, canonical entities, reversible resolution, stable source claims.
- [x] P3.03–P3.05: explicit extraction outcomes, dependencies, selective reconsideration jobs.
- [x] P3.06: chunk comparison, unchanged embedding/claim reuse, withdrawal of obsolete support.
- [x] P3.07–P3.08: evidence policy, snapshots with declared fidelity, complete extraction provenance.
- [x] P3.09: ontology impact preview and explicit rebuild requirements.
- [x] P3.10: tenant policy, deletion and expiry across source and derived state.
- [x] P3.11: lineage, job inspection/retry, exit demonstration and affected-work metrics.
- [x] Integrate migrations and portal routes; document local worker and retention operations.
- [x] Run focused and full checks, review standards/spec, commit fixes, apply local migrations.

Parallel ownership: identity/resolution; extraction/dependencies/jobs; evidence/incremental ingestion. Root owns migration integration, portal lifecycle/lineage/impact views, and validation. Commits remain on the current branch.


Validation: focused identity, evidence, reconsideration, and lifecycle portal tests passed; the full suite passed (83 tests) against a freshly restarted disposable Memgraph test instance. `manage.py check` and `makemigrations --check --dry-run` passed. Migrations 0010–0012 are applied to the local development database. A Playwright MCP browser run covered account and tenant creation, ontology setup, destination approvals, source ingestion, web extraction, claim correction, search citations, lineage, retention controls, ontology impact preview, and source deletion. The run found an inverse relation with confidence 1.0; the review page rejected it, and the next search returned only the supported relation. Docker Compose configuration and image build passed. The container applied all migrations and passed `manage.py check`. `mypy` is not configured for this Django project and reported missing Django stubs plus an existing `EntryPoints.get` typing issue in `portal/connectors/api.py`; it is not treated as a passing check. Parallel reviewer agents exhausted their usage allowance, so the final standards/spec review was performed directly against the phase spec and repository conventions.
