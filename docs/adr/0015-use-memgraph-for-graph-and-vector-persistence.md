---
status: accepted
---

# Use Memgraph for graph and vector persistence

The first end-to-end ingestion path must persist extracted knowledge in a running Memgraph instance. Memgraph holds tenant-scoped entities, relationships, source claims, evidence links, ontology IRIs, and embeddings with a native vector index. Graph traversal and vector lookup must both work against that instance; an in-process graph or a SQLite table of triples is insufficient for this tracer bullet. This replaces the SQLite graph and Python vector scan selected in ADR-0014.

Memgraph is a labeled property graph, so the application must define an explicit mapping from each RDF statement to graph data while retaining its subject, predicate, object, literal datatype or language where relevant, and ontology version. Separate source claims must remain distinct when they support the same statement. OWL parsing and any supported ontology semantics stay in the application; Memgraph is not assumed to provide RDF/SPARQL storage or OWL reasoning.

Use a local Memgraph service and integration tests that exercise persistence, graph traversal, vector lookup, tenant isolation, and idempotent re-ingestion. Django's relational database can continue to hold portal and administrative state. Any outbound embedding or model call containing source content must continue through the tenant-approved destination gate established in ADR-0012.

## Tracer-bullet mapping

Memgraph 3.14 runs through Docker Compose with a named data volume. Django retains accounts, tenant membership, destination approvals, ontology text, and a `SourceRevision` portal read model. The active ingestion path writes graph and vector data to Memgraph. Legacy SQLite graph tables from ADR-0014 remain physically present for recovery, but Django no longer exposes their models or writes to them.

| RDF or provenance element | Memgraph representation |
| --- | --- |
| Tenant identity | `Tenant` node with a persistent Django tenant UUID as its unique key. Every derived node also has `tenant_key`. Recreating SQLite cannot attach a new tenant to an old tenant's graph by reusing a numeric ID. |
| Ontology revision and vocabulary | `OntologyVersion` node, linked to `OntologyTerm` nodes that retain declaration IRIs and kinds. A claim has `MAPPED_UNDER` to the revision. |
| RDF subject and resource object | `Entity` nodes with exact term value and `iri` or `bnode` kind. A resource statement also has a direct `RDF_RELATION` edge carrying its predicate IRI and statement key. |
| Complete RDF statement | One `Statement` node stores subject value and kind, predicate IRI, object value and kind, literal datatype IRI, language tag, and blank-node scope. The application reconstructs RDFLib terms without changing literal lexical form. For a combined RDF graph, scoped reconstruction replaces local blank-node IDs with stable, distinct IDs. |
| Source provenance | `SourceRevision` links to `Claim` and `Evidence`. Each claim links to one statement, one evidence line, and one ontology revision. The evidence node retains text and the precise anchor. |
| Embedding | A model-generated vector on each `Evidence` node. Memgraph's `evidence_embedding` vector index and `vector_search.search` perform lookup. |

Stable keys and uniqueness constraints make writes idempotent. Two evidence lines can produce two distinct `Claim` nodes that both `ASSERTS` the same `Statement` node. A new source revision removes obsolete claims and marks prior evidence inactive, so vector retrieval excludes it. The Memgraph write completes before the SQL portal read model updates; a retry repairs a failed read-model write without duplicating graph results. These two stores do not share a distributed transaction.

The embedding provider, model, API key, endpoint, and output dimensions are configured through environment variables (`NOESIS_EMBEDDING_PROVIDER`, `NOESIS_EMBEDDING_MODEL`, `NOESIS_EMBEDDING_API_KEY`, `NOESIS_EMBEDDING_BASE_URL`, and `NOESIS_EMBEDDING_DIMENSIONS`). Default to local Ollama `embeddinggemma` with 768-dimensional output. If the Ollama model is absent, Noesis downloads it only when `NOESIS_EMBEDDING_ALLOW_DOWNLOAD=true`; this is explicit operator consent to let Ollama download the selected model. Local inference sends no source text to a remote service. A remote OpenAI-compatible provider can be selected explicitly with provider `openai`, model `text-embedding-3-large`, and its 3,072-dimensional output. If dimensions are changed, the configured Memgraph vector index must use that same dimension; changing dimensions requires rebuilding the index and re-embedding stored evidence. Index and query text must always use the same provider, model, and dimensions. Credentials are never stored in the database or exposed in the portal. A compatible remote provider or model change must be configured explicitly and kept consistent for indexing and querying.

Language-model extraction is configured separately, so a tenant may use OpenAI for embeddings and Claude for extraction, or another supported combination. Claude is a language model, not an Anthropic embedding model/API; do not send embedding requests to the Claude Messages API. A Claude extraction choice requires its own provider, model, API key, endpoint, and the existing approval gate. If an OpenAI-compatible third-party embedding endpoint is selected, configure it as an explicit compatible provider and validate its response dimensions.

All remote embedding requests containing source content pass through the tenant-approved processing destination gate before transmission. Ollama requests target the configured local service. The local hashed-token embedding implementation is removed from the production path; deterministic test vectors may be used only in tests. The vector index is global to this local instance. The tracer query fetches up to its 10,000-candidate capacity and filters by tenant before returning results. This preserves isolation but is not a scalable tenant-aware retrieval strategy. OWL interpretation remains in the application as specified in ADR-0013; Memgraph does not supply RDF/SPARQL or OWL reasoning.
