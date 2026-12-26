# Building a Noesis connector

Noesis connectors are independent Python packages that translate one source system into the public contracts in `portal.connectors.api`. They own source discovery, authentication/configuration shape, source-native cursors, item identity and revision rules, deletion reporting, normalization, attachment handling and chunk boundaries. Core ingestion owns tenant checks, ontology-guided extraction, source claims, RDF persistence, embeddings and portal read models. A connector must not write directly to Memgraph or bypass `portal.ingestion.ingest`.

## Contract

Implement a `Connector` with a stable package key, display name, `discover_sources(config)` and `fetch_changes(source, cursor, config)`:

```python
class Connector(Protocol):
    key: str
    name: str

    def discover_sources(self, config: Mapping[str, Any]) -> Sequence[ConnectorSource]: ...

    def fetch_changes(
        self, source: ConnectorSource, cursor: Any, config: Mapping[str, Any],
    ) -> SyncBatch: ...
```

`discover_sources` validates configuration and returns stable source keys, human-readable titles and canonical source links. Configuration is persisted on a `ConnectorInstallation` keyed by tenant, connector and source; never keep tenant credentials or cursors in process-global connector state. Do not include secrets in connector errors or source metadata.

`fetch_changes` receives only that installation's source descriptor, configuration and cursor. The cursor is opaque to Noesis and belongs to the source API: it may be a change token, event offset, commit, ETag, compound version map or timestamp with deliberate overlap. Return `SyncBatch(changes, next_cursor)` only after the source page is complete. The runner persists `next_cursor` after every change is ingested or withdrawn. If fetching, normalization, embedding, extraction or graph persistence fails, the prior cursor stays in place. Retrying already processed items is expected and must be safe.

Each `SourceItem` carries a stable `source_id` within its connector source, a source-native `revision` that changes whenever normalized evidence changes, display title, full normalized content, canonical item URL, JSON-compatible metadata, attachment descriptors, and optional parent ID and thread/document context. The runner qualifies IDs as `connector/source/item`, preventing collisions between connector packages and sources in one tenant. Do not use a mutable title or URL as identity.

Report edits as an item with its new revision. Report explicit removals as `SourceChange(deleted_source_id=...)`. A periodic or full enumeration may also return `Reconciliation(complete=True, present_source_ids=...)`; the runner withdraws previously indexed IDs absent from that complete live set. An incomplete or interrupted enumeration must use `complete=False` or omit reconciliation entirely. Never infer deletion from a missing item in a partial page or from a cursor gap.

Use `Attachment` to retain attachment identity, canonical URL, media type and JSON metadata. If an attachment has extractable content, emit it as a separate `SourceItem` with a parent reference and anchors that point to the attachment, while retaining a link to the parent item. Unsupported attachment types can remain metadata and should not discard the parent item.

Connectors may supply `ContentChunk` values for source-specific chunking. Each chunk has a stable key, normalized text, a precise canonical evidence anchor, and JSON-compatible context such as a section heading, message author, timestamp, thread ID or parent document. A chunk is the extraction unit; it is not a new source identity. Include thread/document context on every chunk when splitting long content so each claim remains attributable. Without explicit chunks, core ingestion uses line chunks with line anchors.

Ontology extraction matches structured `key: value` lines against the tenant's active ontology. Connectors should normalize source content to that shape when it is appropriate, but must retain the original location through precise anchors. Unmapped evidence remains available in the portal and vector retrieval. This interface does not add universal ontology semantics or force one source's chunking strategy onto another.

## Add a connector package

1. Implement and locally exercise the two methods above. Raise `ConnectorError` with a concrete correction when config, access, pagination or source data is invalid. Noesis records connector exceptions in server logs and shows a general correction in the portal so upstream error text cannot disclose credentials.
2. Add an entry point to the package metadata:

   ```toml
   [project.entry-points."noesis.connectors"]
   my-source = "my_package.connector:MyConnector"
   ```

   The entry point may refer to a connector instance or a no-argument connector class. Noesis discovers installed entry points without changes to core ingestion.
   The entry point name must match the connector's `key`. A failed package load or constructor is shown on the setup page; other connectors remain available.
3. Keep configuration, credentials, cursor and last failure scoped to the tenant's `ConnectorInstallation`. When configuration changes, the existing source cursor resets so the source can be safely rediscovered.
4. Return normalized `SourceItem` records and `SyncBatch` changes. Do not call model or embedding providers directly. Core extraction and embedding continue to enforce tenant approval for the exact configured remote destination through `send_source_content`.
5. Add conformance tests for discovery/configuration, repeated delivery, changed revisions, explicit and reconciled deletion, cursor retry behavior, tenant isolation, useful failures, anchors, attachments, and portal inspection.

## Run the fourth example connector

The Release bulletin connector is a standalone, offline example unrelated to GitHub, Slack and Confluence. It demonstrates a source-native revision map, section chunks, canonical section anchors, attachment metadata, and a document context on each chunk.

1. Start the test graph or development stack, migrate the portal database, sign in and create a tenant.
2. Open the tenant's **Choose or inspect ontology** page and activate **Use provided template**. `dependsOn` and `name` are the ontology terms used by the fixture.
3. Approve the displayed embedding destination if a remote embedding provider is configured. The default local Ollama embedding provider needs no remote approval.
4. Open **Set up a connector**, select `release-bulletin`, enter `{"catalog":"product-releases"}`, and choose **Discover sources**. Select `product-releases` and choose **Install and sync**.
5. Open the tenant's **Ingested content**. The release bulletin shows its canonical source URL, attachment, metadata, claims, section anchors and unmapped evidence. Its `dependsOn` claim is also stored as a Memgraph RDF mapping and evidence vector.
6. **Sync now** retries the same source-native revision map safely. Change the example entry revision to exercise replacement; an empty, complete fixture reconciles the item as deleted and withdraws its claims and vectors.

Run conformance tests with the real disposable Memgraph test service:

```sh
docker compose --profile test up -d --wait memgraph-test
python manage.py test portal.test_connectors
```

The conformance suite covers portal discovery through inspection, repeated sync, revision replacement, reconciliation deletion, cursor preservation on failure, tenant isolation, section anchors, attachment metadata and Memgraph graph/vector visibility.

## GitHub current code

Select **GitHub code** in the connector portal and fill in the repository (`owner/repository`)
and branch fields, then discover and install the selected source. Alternatively use JSON:

```json
{"repository":"octocat/Hello-World","branch":"master"}
```

Private repositories require a server environment variable named `NOESIS_GITHUB_TOKEN`
(or a name beginning with that prefix) containing a GitHub token with Contents read
permission. Add `"token_env":"NOESIS_GITHUB_TOKEN"` to configuration or fill in the
server token variable field. Tokens stay on the server and are never put in item metadata.
Server operators must explicitly assign allowed token variables per tenant slug using
`NOESIS_GITHUB_TENANT_TOKENS`, for example:

```sh
export NOESIS_GITHUB_TENANT_TOKENS='{"acme":["NOESIS_GITHUB_TOKEN_ACME"]}'
```

Without this assignment private token selection is denied. The portal checks before
discovery, installation and every sync, so removing an assignment revokes future
source access. Use distinct tokens per tenant. Public unauthenticated access needs no assignment.

Each scan resolves the selected branch once, reads the immutable commit tree and
indexes UTF-8 text files up to 1 MB. Binary/empty/oversized files, symlinks and submodules
are skipped; skipped text/blob paths appear in the saved cursor. Every evidence line
links to its exact line at the pinned commit and carries repository, branch, path and
commit metadata. An unchanged head produces no changes. A changed head replaces current
file evidence and a complete tree reconciles removals. Truncated trees fail without
advancing the cursor or inferring deletions. Sync is administrator initiated with **Sync now**;
commit history and scheduled/webhook synchronization are future slices.
