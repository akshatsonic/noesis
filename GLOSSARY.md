# Business Knowledge Platform

Terms for a platform that organizes a customer's knowledge about its products using an ontology supplied by that customer.

## Language

**Tenant**:
A customer organization whose knowledge and access are isolated from other customer organizations.
_Avoid_: Business, account, workspace when referring to the isolation boundary

**Customer Ontology**:
The concepts and relationships a tenant chooses to describe its business knowledge. It may start from a provided schema, extend one, or start from scratch.
_Avoid_: Platform ontology, universal business schema

**Source Claim**:
A statement attributed to a source revision, with its evidence, ontology version, and correction status retained. Several source claims can support the same relationship, and conflicting source claims can coexist.
_Avoid_: Fact when the statement has not been resolved

**Evidence Anchor**:
A precise location in a source revision that supports a source claim, such as a code range, message and thread, page section, or image region.
_Avoid_: Source link when it only points to an entire item

**Source Link**:
A canonical link to the original source item or attachment that a reader can follow from a claim or answer.
_Avoid_: Evidence anchor when the link does not identify the supporting location

**Source Item**:
An identifiable message, page, repository artifact, or attachment from a connected system that can change or disappear over time.

**Source Revision**:
A particular state of a source item from which evidence was extracted.

**Connector Source**:
A tenant-configured collection or endpoint discovered by a connector. Its connector-owned cursor and item identity are scoped to that source.

**Preferred Claim**:
The source claim selected by a tenant's priority, recency, and verification rules for a particular use and time. Other source claims remain available as evidence.
_Avoid_: Ground truth

**Claim Correction**:
A recorded decision to reject or suppress a source claim, with a reason, without erasing the history that produced it. A correction can target one source claim or explicitly suppress a relationship across sources.
_Avoid_: Triple deletion

**Ontology Version**:
One immutable revision of a tenant's customer ontology. Knowledge mapped under that revision retains its association with it.

**Unmapped Evidence**:
Source material retained for search because it cannot yet be mapped to a concept or relationship in the customer ontology.
_Avoid_: Invalid data

**Entity Match**:
A determination that references from different sources identify the same thing. An uncertain match does not establish shared identity.
_Avoid_: Name match

**Implemented Capability**:
A product behavior supported by evidence in its codebase. It does not establish that the behavior is available in a deployed environment.
_Avoid_: Live feature

**Deployed Behavior**:
A product behavior observed or established for a specific deployed environment and time.
_Avoid_: Implemented capability
