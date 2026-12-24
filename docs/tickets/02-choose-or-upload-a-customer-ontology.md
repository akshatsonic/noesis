# 02: Choose or upload a customer ontology

**What to build:** An administrator chooses a provided schema, extends one, or uploads an OWL ontology and sees the effective classes and properties.

**Blocked by:** 01: Tenant admin portal and model processing approvals.

**Status:** implemented and merged

- [x] The portal displays classes, object properties, datatype properties, labels, and comments.
- [x] An administrator can choose a template, extend it, or start from scratch.
- [x] Unsupported OWL constructs and invalid imports are reported without silently discarding them.
- [x] The chosen ontology revision is identifiable in the portal.

