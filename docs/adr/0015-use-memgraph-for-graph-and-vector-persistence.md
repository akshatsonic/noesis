---
status: accepted
---

# Use Memgraph for graph and vector persistence

The first end-to-end ingestion path must persist extracted knowledge in a running Memgraph instance. Memgraph holds tenant-scoped entities, relationships, source claims, evidence links, ontology IRIs, and embeddings with a native vector index. Graph traversal and vector lookup must both work against that instance; an in-process graph or a SQLite table of triples is insufficient for this tracer bullet. This replaces the SQLite graph and Python vector scan selected in ADR-0014.

Memgraph is a labeled property graph, so the application must define an explicit mapping from each RDF statement to graph data while retaining its subject, predicate, object, literal datatype or language where relevant, and ontology version. Separate source claims must remain distinct when they support the same statement. OWL parsing and any supported ontology semantics stay in the application; Memgraph is not assumed to provide RDF/SPARQL storage or OWL reasoning.

Use a local Memgraph service and integration tests that exercise persistence, graph traversal, vector lookup, tenant isolation, and idempotent re-ingestion. Django's relational database can continue to hold portal and administrative state. Any outbound embedding or model call containing source content must continue through the tenant-approved destination gate established in ADR-0012.
