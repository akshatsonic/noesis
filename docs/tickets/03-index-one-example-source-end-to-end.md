# 03: Index one example source end to end

**What to build:** A small example connector sends one source item through chunking, ontology-guided extraction, sourced claims, RDF, embeddings, and portal inspection.

**Blocked by:** 02: Choose or upload a customer ontology.

**Status:** ready-for-agent

- [ ] The item keeps a stable source ID, revision, canonical link, and evidence anchor.
- [ ] Extracted claims link to RDF statements and the ontology revision used; unmapped evidence remains inspectable.
- [ ] The graph and vector index can both retrieve the result, and the portal shows its evidence.
- [ ] Reprocessing the same revision does not duplicate claims.

