---
status: superseded by ADR-0015
---

# Store the tracer graph and vectors in SQLite

For the one-item tracer bullet, Django models in the local SQLite database store tenant-scoped RDF statement terms, source claims, evidence anchors, source revisions, ontology revisions, and vector coordinates. RDFLib handles ontology parsing, while `RDFStatement` is the persisted triple index. A graph lookup filters claims by tenant and predicate so a statement without current source support is not returned. A uniqueness constraint deduplicates identical statements while separate source claims retain their evidence and provenance.

The vector index stores 64-dimensional, normalized, locally computed hashed-token vectors in JSON. Retrieval computes cosine similarity in the application over that tenant's vectors. This is deterministic and runnable without model credentials or network access; it is suitable for a tiny demonstration, not semantic search at scale. It produces no outbound embedding request. Any future language-model or remote embedding client sending source content must call `portal.processing.send_source_content` with the configured exact URL before transmission. The existing tenant approval boundary rejects unapproved destinations.

SQLite and a Python vector scan minimize setup and keep the graph, claims, and vectors in one transaction. The trade-offs are limited query planning for RDF patterns, no OWL entailment, coarse lexical similarity, and linear vector search. A larger deployment can move statements to a graph store and vectors to an indexed engine behind the retrieval functions, while preserving tenant filters, claim provenance, and approval checks.
