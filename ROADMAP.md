# Noesis implementation roadmap

Noesis builds a tenant-owned knowledge graph from GitHub, Slack, and Confluence. Customer ontologies guide extraction; every extracted RDF statement retains source claims and evidence. The first product is an administrator portal. End-user GraphRAG search follows after an evidence-based evaluation.

## Delivery order

**GitHub to search skeleton:** Selected GitHub branch ingestion (05), durable claim corrections (14), entity review (15), and configurable conflict handling (16) are implemented on the current branch. An administrator-only, cited search skeleton (19) is available early to exercise the product end to end. Ticket 19 remains partial until ticket 18 evaluation and release thresholds are complete. See [the session checklist](docs/SESSION_TASKS.md) and the README demo flow. Slack and Confluence are deferred.

**Merged foundation:** Tickets 01–04 are implemented and merged across [PR #20](https://github.com/akshatsonic/noesis/pull/20), [PR #21](https://github.com/akshatsonic/noesis/pull/21), and [PR #24](https://github.com/akshatsonic/noesis/pull/24). This includes the tenant admin portal and approvals, ontology upload and modelling, the end-to-end example source path, and the public connector interface.

### 1. Establish one complete path

- [01 Tenant admin portal and model processing approvals](docs/tickets/01-tenant-admin-portal-and-model-processing-approvals.md)
- [02 Choose or upload a customer ontology](docs/tickets/02-choose-or-upload-a-customer-ontology.md)
- [03 Index one example source end to end](docs/tickets/03-index-one-example-source-end-to-end.md)

Ticket 03 is the tracer bullet: a source item passes through the public connector shape, source-aware chunking, ontology-guided extraction, RDF and vector indexing, and portal inspection. It fixes the core contracts before several agents build integrations in parallel.

### 2. Expand ingestion and review in parallel

These tickets can start after 03 and should be assigned to separate agents or worktrees:

- [04 Prove the public connector interface](docs/tickets/04-prove-the-public-connector-interface.md)
- [05 Index current code from a selected GitHub branch](docs/tickets/05-index-current-code-from-a-selected-github-branch.md)
- [08 Index Slack threads](docs/tickets/08-index-slack-threads.md)
- [11 Index Confluence pages and attachments](docs/tickets/11-index-confluence-pages-and-attachments.md)
- [14 Correct a source claim](docs/tickets/14-correct-a-source-claim.md)
- [15 Review uncertain entity matches](docs/tickets/15-review-uncertain-entity-matches.md)
- [16 Resolve conflicting source claims](docs/tickets/16-resolve-conflicting-source-claims.md)

Then extend each source path:

- [06 Show what changed in GitHub history](docs/tickets/06-show-what-changed-in-github-history.md)
- [07 Keep GitHub knowledge current](docs/tickets/07-keep-github-knowledge-current.md)
- [09 Index Slack attachments](docs/tickets/09-index-slack-attachments.md)
- [10 Keep Slack knowledge current](docs/tickets/10-keep-slack-knowledge-current.md)
- [12 Keep Confluence knowledge current](docs/tickets/12-keep-confluence-knowledge-current.md)
- [13 Extract evidence from images](docs/tickets/13-extract-evidence-from-images.md)

GitHub indexes selected repositories and branches, current code, and reachable commits with actual diffs. Slack treats a thread as one logical extraction unit and splits long threads only for processing. Confluence uses document structure for chunking. Supported attachments use Docling and retain canonical links to their parent source item.

### 3. Establish incremental knowledge and the evidence lifecycle

Build on the existing ingestion and review skeleton so new facts enrich entities without re-extracting every source that mentions them. This phase starts with GitHub and CLI notes; Slack and Confluence remain deferred.

The [phase plan and task checklist](docs/phases/03-incremental-knowledge-and-evidence.md) defines P3.01–P3.11, acceptance criteria, task dependencies, and the Stardog, Palantir, and GraphDB references informing the design:

- Separate source mentions, canonical entities, and stable source-claim identity (P3.01–P3.02).
- Persist unresolved results, track dependencies, and selectively reconsider affected mappings (P3.03–P3.05).
- Update changed chunks, formalize evidence retention, and persist extraction provenance (P3.06–P3.08).
- Preview ontology-change impact, enforce permissions and deletion, and expose/test lineage (P3.09–P3.11).

Start with P3.01–P3.05. The exit demonstration adds a separate Atlas type assertion, resolves identity, and revisits only dependent unresolved mappings while preserving unrelated claims and embeddings. Source evidence remains independently addressable; optional original-file snapshots follow tenant retention policy. This phase is planned, rather than complete through the existing append/context conveniences.

### 4. Rebuild and measure

- [17 Version ontologies and reindex safely](docs/tickets/17-version-ontologies-and-reindex-safely.md)
- [18 Measure extraction and retrieval quality](docs/tickets/18-measure-extraction-and-retrieval-quality.md)

Full reindex refetches current source data, builds a new graph and vector version, validates it, and switches users after completion. The evaluation compares graph-supported retrieval with a text/vector baseline on the same product questions. Release targets for accuracy, citations, freshness, latency, and cost are set using the first evaluation dataset.

### 5. Later search product

- [19 Deliver end-user GraphRAG search](docs/tickets/19-deliver-end-user-graphrag-search.md)

End-user search is outside the initial administrator portal. Decide its access model before exposing it beyond tenant administrators.

## Dependency map

```mermaid
flowchart LR
  T01[01 Tenant portal] --> T02[02 Ontology]
  T02 --> T03[03 End-to-end source]
  T03 --> T04[04 Contributor connector]
  T03 --> T05[05 GitHub code] --> T06[06 GitHub history] --> T07[07 GitHub sync]
  T03 --> T08[08 Slack threads] --> T09[09 Slack files] --> T10[10 Slack sync]
  T03 --> T11[11 Confluence] --> T12[12 Confluence sync]
  T09 --> T13[13 Vision]
  T11 --> T13
  T03 --> T14[14 Corrections]
  T03 --> T15[15 Entity matches]
  T03 --> T16[16 Conflict rules]
  T03 --> T20[20 Sentence extraction]
  T05 --> P3[Phase 3 Incremental knowledge and evidence]
  T14 --> P3
  T15 --> P3
  T16 --> P3
  T20 --> P3
  P3 --> T17
  T07 --> T17[17 Reindex]
  T10 --> T17
  T12 --> T17
  T14 --> T17
  T15 --> T17
  T16 --> T17
  T17 --> T18[18 Evaluation] --> T19[19 GraphRAG search]
  T06 --> T18
  T09 --> T18
  T11 --> T18
  T13 --> T18
  T15 --> T18
  T16 --> T18
```

## Rules that span tickets

- A connector owns its source-specific cursor, stable item identity, revision, deletion signal, attachments, and canonical links. No universal `updated_at` assumption is imposed.
- Source revisions replace obsolete derived claims and embeddings. Processing is idempotent, and reconciliation catches missed changes.
- Claims remain distinct from RDF triples so multiple sources can support or contradict the same relationship.
- Corrections go through the platform API and survive retries and reindexing.
- Customers can use a provided ontology, extend it, or supply their own. Document which OWL constructs the platform actually interprets.
- Tenant administrators can inspect all content their tenant's connector ingests. Model processing destinations require tenant approval.
- A full reindex refetches currently available data. Phase 3 defines evidence retention and optional original-file snapshots per tenant; retained raw snapshots are not an existing platform guarantee.

## Decisions to make during implementation

The foundation tickets must select and document the application stack, RDF storage and vector indexing approach, and the supported OWL semantics. Ticket 18 sets numerical release thresholds from representative data. Ticket 19 must settle the end-user access model.

The [glossary](GLOSSARY.md) and [architecture decisions](docs/adr/) are the source of truth for terms and agreed behavior. Each [ticket](docs/tickets/) is sized as a demoable end-to-end slice and lists only its blocking predecessors.


## Sentence extraction extension

[20: Map sentences to the customer ontology](docs/tickets/20-map-sentences-to-customer-ontology.md) adds opt-in model extraction and confidence-based publication of grounded claims. CLI `ingest_text --extract` and the source detail extraction action feed **Ontology mappings**. Validated proposals at or above the tenant threshold publish automatically; lower-confidence proposals need review. This is an input to phase 3, and model quality remains subject to ticket 18 evaluation.
