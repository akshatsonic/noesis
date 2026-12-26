# Phase 3: Incremental knowledge and evidence lifecycle

**Status:** implemented for the current GitHub and CLI source model. Ticket 17 still owns full rebuild validation and atomic index cutover; ticket 18 still owns extraction/retrieval quality thresholds. Slack and Confluence remain deferred.

**Position:** after ingestion and claim review, before safe rebuilds, evaluation, and the full search release. Start with GitHub and CLI notes now; Slack and Confluence remain deferred. Existing source IDs and ticket numbers remain unchanged.

**Goal:** new knowledge enriches an entity without re-extracting every source that mentions it. Source changes update their dependent knowledge, and each claim remains traceable to the evidence actually used.

## Tasks and acceptance criteria

| ID | Task | Acceptance criteria | Depends on |
| --- | --- | --- | --- |
| P3.01 | Separate source mentions from canonical entities | Independent Atlas mentions can link to one stable entity. Merge and split decisions preserve original evidence and can be reversed or reconsidered. Name similarity alone does not establish identity. | Existing 15 |
| P3.02 | Keep claim identity independent of entity resolution | Linking entities changes the resolved graph view without replacing source claims, losing independent support, or bypassing existing corrections. | P3.01 |
| P3.03 | Persist unresolved extraction results | Store candidates, evidence, and explicit reasons such as missing context, ambiguous identity, unsupported property, or conflicting support. An empty model response is distinguishable from extraction not attempted or failed. | Existing 20 |
| P3.04 | Track mapping and inference dependencies | Record the entity decisions, type assertions, ontology versions, context claims, and source revisions each result used. Extracted and inferred assertions remain distinguishable. | P3.02, P3.03 |
| P3.05 | Selectively reconsider unresolved mappings | Relevant changes enqueue only affected mappings. Jobs are idempotent, retryable, observable, and preserve human decisions. Unrelated valid claims and embeddings remain intact. | P3.04 |
| P3.06 | Process changed source content incrementally | Identify added, changed, and removed chunks using stable identity and content hashes. Re-extract and re-embed affected content; withdraw obsolete support while retaining support from other sources. Document any connector that requires document-level replacement. | P3.02, P3.07, P3.08 |
| P3.07 | Formalize evidence retention | Retain immutable source revision identifiers, exact evidence text, hashes, locations, and canonical links. Full original-file snapshots are optional and controlled by tenant retention policy. Define behavior when external evidence changes or disappears. | Existing 03 |
| P3.08 | Record complete extraction provenance | Persist model identifier/version when available, prompt and extractor versions, ontology version, context dependencies, confidence, threshold, and publication/review decisions. | P3.04, P3.07 |
| P3.09 | Plan ontology-change impact | Identify affected classes, predicates, mappings, and inference rules; preview selective work or explain why a broader rebuild is required. Ticket 17 executes and switches rebuilt index versions. | P3.05, P3.06 |
| P3.10 | Apply permissions and deletion throughout the lifecycle | Enforce tenant boundaries across context retrieval, entity resolution, jobs, graph claims, retained evidence, snapshots, vectors, and caches. Propagate deletion and retention expiry without leaving accessible derived content. | P3.05, P3.06, P3.07, P3.08 |
| P3.11 | Expose lineage and verify incremental behavior | Show why a claim exists, its support and dependencies, and its reconsideration history. Verify late context, source edits, independent support, merges/splits, corrections, deletions, and job retries. Measure the affected work; ticket 18 sets product quality and release thresholds. | P3.09, P3.10 |

Implement P3.01–P3.05 first. Evidence retention and provenance can progress alongside them; source incrementality follows once identity and provenance contracts are established.

## Exit demonstration

1. Ingest an API statement and a separate statement identifying Atlas with a class declared in the active ontology. Keep both sources and their evidence independently addressable.
2. Resolve the Atlas mentions using an explicit decision or a justified matching rule. Add the type assertion without rerunning unrelated extractions or embeddings.
3. If the API mapping was unresolved because it needed type context, reconsider that mapping and record which new assertion enabled it. Ambiguous API counts or missing names remain unresolved rather than being invented.
4. Edit one source. Update its changed content and dependent claims while preserving independent support, evidence history according to retention policy, and human corrections.
5. Delete or expire evidence and verify the tenant's configured behavior across stored content, graph results, vectors, and citations.

The implemented path stores chunk hashes and embedding signatures per source revision, reuses unchanged vectors, records `not_attempted`, `empty`, `unresolved`, `failed`, and published outcomes, and exposes extraction dependencies and reconsideration jobs in the tenant lifecycle pages. `process_reconsiderations` is an explicit bounded worker command; deployment scheduling is an operations choice. Source deletion and expiry scrub retained quotes, snapshots, context copies, and vectors. Memgraph keeps content-free evidence tombstones after removing indexed vectors so the vector index does not return deleted nodes.

Ontology impact preview compares the supported vocabulary and reports current structured claims, model proposals, affected sources, and extraction runs whose prompt context changes. It does not activate an ontology or execute a rebuild. The supported ontology remains the restricted vocabulary in ADR 0013; this phase does not add general OWL inference or claim that inference-rule impact has been computed.

## Architecture boundaries

- The ontology defines vocabulary and supported semantics; source assertions populate a knowledge graph governed by that ontology.
- Entity resolution, extraction, inference, and embedding are separate operations with separate invalidation rules.
- Appending CLI notes is a convenience for editing one source. It is not the platform's cross-source knowledge-update strategy.
- Whole-document replacement can be appropriate for a changed document. A new fact about an entity does not by itself invalidate all documents mentioning that entity.
- Full reindexing continues to refetch current sources by default. This phase defines optional snapshot retention; it does not promise that all original files have already been archived.
- Confidence thresholds route validated model proposals; they do not establish calibrated accuracy. Evaluation remains required.

## References and what they establish

These references informed the design; they do not imply that each vendor implements every task above or automatically retries unresolved LLM mappings.

| Reference | Relevant documented behavior | Application to Noesis |
| --- | --- | --- |
| [Palantir: introductory concepts](https://www.palantir.com/docs/foundry/getting-started/introductory-concepts) | Separates datasets in a data layer from objects in an object layer; preserves dataset lineage. | Separate retained source/evidence data from the entity view and record transformation lineage. |
| [Palantir: Ontology architecture](https://www.palantir.com/docs/foundry/object-backend) | Describes ontology metadata services, backing datasources, object indexing, and user edits as distinct backend responsibilities. | Give schema, ingestion, indexed knowledge, and review decisions explicit ownership and contracts. |
| [Stardog: Virtual Graphs](https://docs.stardog.com/virtual-graphs/) | Maps external structured data and rewrites queries against sources in place. | Evidence storage can combine retained content and external references; a graph need not contain a copy of every source. |
| [Stardog: unstructured data with Voicebox](https://docs.stardog.com/voicebox/using-unstructured-data-with-voicebox/) | Documents chunk indexing, optional relationship extraction, source lineage, entity-resolution configuration, and document-level replacement during re-indexing. | Track document/chunk provenance and define source update boundaries explicitly. Document-level replacement is a supported design, not evidence of universal sentence-level updates. |
| [GraphDB 11.0: reasoning](https://graphdb.ontotext.com/documentation/11.0/reasoning.html) | Distinguishes asserted and inferred statements and documents inference/retraction maintenance and full reinference operations. | Track support for derived knowledge separately from language-model extraction. A schema or rule change can require broader recomputation. |

Stardog's legacy built-in document store was removed in version 12; its [migration guide](https://docs.stardog.com/additional-resources/migration-guide) directs unstructured processing to Voicebox. Use the current Voicebox documentation when assessing document-storage behavior rather than treating older BITES examples as the current server architecture.
