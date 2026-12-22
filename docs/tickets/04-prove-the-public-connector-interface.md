# 04: Prove the public connector interface

**What to build:** A contributor can add a fourth example connector without changing the ingestion core and see its content in the portal.

**Blocked by:** 03: Index one example source end to end.

**Status:** implemented on `feat/public-connector-interface`

- [x] The public contract covers discovery, stable identity, revisions, cursors, deletions, links, attachments, and normalized content.
- [x] A contributor guide and conformance checks exercise a new connector from setup through inspection.
- [x] A failing connector reports actionable errors without corrupting previously indexed knowledge.

