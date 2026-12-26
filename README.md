# Noesis

Noesis is an open-source platform for building tenant-owned knowledge graphs from documents using customer ontologies. The current product path starts with manual document uploads; connector-based pulling can follow later.

## Document-first pilot

Any signed-in member of a tenant can upload a PDF, DOCX, Markdown, or UTF-8 text file from any source under **Add documents**. An optional source name and original URL preserve where it came from. Noesis retains the original file privately, indexes normalized text with passage links and PDF page context, and can propose ontology mappings using the active tenant ontology and confidence threshold. Scanned PDFs need OCR before upload. Files are limited to 10 MB, 100 PDF pages, and 200 extracted passages. Deleting a source also deletes its uploaded original.

The portal's **Content** and **Search** pages inspect the indexed evidence. Uploads require an active ontology and working graph and embedding services. If mapping is unavailable, the document remains indexed and proposals can be retried from its content page. Google Workspace and Confluence document pulling are later connector work. Existing connector code remains in the codebase, but connector setup is disabled in this document pilot. Set `NOESIS_CONNECTORS_ENABLED=1` to reopen it for development or existing installations.

See the [implementation roadmap](ROADMAP.md), [glossary](GLOSSARY.md), [architecture decisions](docs/adr/), and [agent tickets](docs/tickets/).

Contributors can add source integrations through the [public connector interface](docs/connectors.md). The Release bulletin example demonstrates connector discovery, tenant-scoped config, incremental sync, source-specific section chunks, attachment metadata and portal inspection without depending on GitHub, Slack or Confluence.

## GitHub to search skeleton

An earlier GitHub ingestion skeleton, durable claim review, and a separate **Search** page remain in the codebase. Quantitative retrieval evaluation and a broader access model are pending.

1. Create a tenant and activate the provided ontology as above.
2. Open **Connectors**, enter a GitHub repository (`owner/repository`) and branch, discover it, and install/sync the selected source. For private repositories, configure a server environment variable such as `NOESIS_GITHUB_TOKEN_ACME` and enter its name. Grant the token read access only to the selected repository. See [connector configuration](docs/connectors.md).
3. Open **Content** and inspect files, commit metadata, source claims, and evidence links pinned to exact GitHub commit lines. The [example code](docs/examples/product_note.py) can be copied into a repository to exercise ontology mapping.
4. Open **Review claims** to reject an individual source claim or suppress a relationship across sources, with a reason. Review entity references and configure claim priority rules; inspect the audit history and unresolved alternatives.
5. Ask a question in **Search**, follow its evidence citations, then repeat after a correction or entity decision to inspect the effect. Results present extracted source assertions and relevant code passages. Unsupported or unresolved evidence can cause abstention.
6. Change a file in the selected GitHub branch and press **Sync**. The connector replaces obsolete derived evidence and reconciles removed files. Repeating sync at the same commit is a no-op.

Code is retained as searchable evidence. Graph extraction currently maps explicit ontology `key: value` lines, including declarations in code documentation; it does not infer arbitrary code semantics. Search combines text/vector matching with a graph expansion and uses reviewed claims. Vector provider failures fall back to claim text matching with a visible notice. GitHub history and automatic background sync, large/binary file parsing, full reindex orchestration, and retrieval quality measurement remain planned.

## Install with Docker Compose

This Compose setup runs the portal, Memgraph, and Ollama on one computer. It binds the portal to `127.0.0.1`. It stores portal records, graph data, and local models in Docker volumes.

1. Install Docker Desktop or Docker Engine with the Compose plugin.
2. Clone this repository and enter its directory:

   ```sh
   git clone https://github.com/akshatsonic/noesis.git
   cd noesis
   ```

3. Copy the example settings file:

   ```sh
   cp .env.example .env
   ```

4. Replace `NOESIS_SECRET_KEY` in `.env` with a private value.
5. Build and start the services:

   ```sh
   docker compose up --build -d
   ```

   The web service runs database migrations when it starts.

6. Download the default local models:

   ```sh
   docker compose exec ollama ollama pull embeddinggemma
   docker compose exec ollama ollama pull gemma2:2b
   ```

7. Open <http://127.0.0.1:8000/>. Create an account and tenant, activate an ontology, then open **Add documents** and upload a text document or PDF.

Run `docker compose ps` to check the services. Run `docker compose logs -f web` to view portal logs. Run `docker compose down` to stop the services. This keeps their data volumes. Run `docker compose down -v` only when you want to delete the portal database, graph data, and local model files.

This setup uses Django's development server, SQLite, and the development secret in `.env`. Keep it on a local computer. Do not expose it to the internet. Use production Django settings and a production database before deployment.

## Run from source

Install [Python 3.10+](https://www.python.org/downloads/), [Docker](https://docs.docker.com/get-docker/), and [Ollama](https://ollama.com/download). Memgraph runs in Docker; Ollama runs the local embedding model.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
docker compose up -d --wait memgraph
python manage.py migrate
python manage.py runserver
```

Start the Ollama app (or run `ollama serve` in another terminal), then download the default model once:

```sh
ollama pull embeddinggemma
```

Open <http://127.0.0.1:8000/>, sign up, create a tenant, choose an ontology, then select **Index example item**. The default embedding model is local `embeddinggemma` (768 dimensions); no API key or remote approval is needed. To let Noesis download the model on demand instead, set `NOESIS_EMBEDDING_ALLOW_DOWNLOAD=true` before starting Django. For a remote OpenAI-compatible provider, configure `NOESIS_EMBEDDING_PROVIDER=openai`, `NOESIS_EMBEDDING_MODEL=text-embedding-3-large`, `NOESIS_EMBEDDING_DIMENSIONS=3072`, and `NOESIS_EMBEDDING_API_KEY`; a tenant administrator must approve its destination. Set `NOESIS_MEMGRAPH_URI` only when Memgraph is not at `bolt://127.0.0.1:7687`.

If Memgraph reports a vector index dimension mismatch after switching models, rebuild its index and re-embed stored evidence. To reset a disposable local graph instead, run `docker compose down -v` then `docker compose up -d --wait memgraph`; this deletes all Memgraph graph data.

## Demo: ontology to evidence

1. Sign up and create a tenant. On its page, open **Choose or inspect ontology**, choose **Use provided template**, enter a name, and activate it.
2. Inspect the effective classes and properties, including their labels and comments, and the active revision number. To extend it, choose **Extend active ontology** and supply Turtle declarations. You can also start from scratch or upload a UTF-8 Turtle `.ttl` or RDF/XML `.owl` file. Invalid imports and unsupported constructs are shown on the form without changing the active revision.
3. Return to the tenant page and select **Index example item**. Inspect its stable `example:atlas` source ID, revision `1`, canonical link to the tenant-scoped original example page, claims, RDF relationships, working line anchors, and unmapped owner line. Press the button again to see idempotent processing.
4. In another terminal, run `python manage.py demo_retrieval YOUR_TENANT_SLUG` to see a Memgraph relationship traversal for `dependsOn` and a native vector-index lookup for `dependsOn Search`.

All administrators in a tenant can inspect its content; there are no per-administrator source ACLs. The example connector is deliberately one structured product note. It exercises the ingestion contracts without implementing GitHub, Slack, or Confluence.

The ontology explorer ships with compiled assets served by Django. After editing its React source, run `npm ci --prefix frontend` and `npm run build --prefix frontend` to rebuild them.

## Verify

### Ingest text from the CLI

With a tenant and active ontology, index sentences as searchable evidence:

```sh
.venv/bin/python manage.py ingest_text OS --source-id cli:note-1 --text 'Atlas depends on the Search service.'
.venv/bin/python manage.py ingest_text OS --source-id cli:note-2 < notes.txt
```

Replace `OS` with your tenant slug. Reusing a source ID replaces its previous content; unchanged text has the same revision. CLI notes get a local source page with line citations. Add `--url https://...` when the text has an external original source. Plain sentences remain unmapped evidence; use ontology lines such as `dependsOn: Search` to produce graph claims. The command prints a portal inspection link; search is available in the tenant sidebar.

To propose ontology mappings from ordinary sentences, start Ollama with an installed language model and use:

```sh
ollama pull gemma2:2b
.venv/bin/python manage.py ingest_text OS --source-id cli:atlas-sentences --extract \
  --text 'Atlas depends on the Search service.'
```

Open **Ontology mappings**, inspect each proposed relationship and its quoted evidence, then approve or reject it with a reason. Validated proposals at confidence 0.90 or above publish automatically by default; lower confidence proposals need review. Change the threshold per tenant on Ontology mappings. Confidence is a model estimate. Existing content has a **Propose ontology mappings** action on its detail page. Approved claims enter the graph and use the same corrections, entity matching, conflict rules, and search as structured claims.

Extraction is optional. Set `NOESIS_EXTRACTION_ENABLED=true` to request it on every ingestion, or use `--extract` for individual CLI calls. Model and remote provider configuration are documented in [sentence extraction](docs/extraction.md). Invalid model output fails explicitly; source evidence may already have been indexed, so correct the configuration and retry extraction.

Each CLI note now gets an identity based on its text when `--source-id` is omitted, so a later note does not replace the previous one. An explicit source ID still means replace that source. To accumulate related statements and re-extract them with shared document context:

```sh
.venv/bin/python manage.py ingest_text OS --source-id cli:atlas --text 'Atlas exposes Search, Post, and Delete APIs.'
.venv/bin/python manage.py ingest_text OS --source-id cli:atlas --append --extract --text 'Atlas is a service.'
```

The second command indexes a combined revision and revisits both lines. Extraction also receives a bounded set of relevant approved claims from the same tenant as background context. Quote evidence must still come from the current chunk, and references remain source scoped until reviewed. Existing notes are not automatically re-extracted when a separate note arrives; use their extraction action to revisit them.

### Incremental lineage and retention

The tenant's **Knowledge lifecycle** page shows source revision state, extraction outcomes, reconsideration jobs, source processing metrics, entity-resolution history, and the evidence-retention policy. Open a source's **Lineage** page to inspect its chunk hash, model and prompt versions, context dependencies, evidence, publication decision, and job history. **Preview ontology change impact** lists directly affected claims, mappings, sources, and extraction runs whose prompt context changes; previewing never activates a revision or starts a rebuild.

Reconsideration jobs run explicitly in bounded batches, so a deployment can schedule the worker with its own process manager:

```sh
.venv/bin/python manage.py process_reconsiderations --tenant-slug OS --limit 20
```

Failed jobs can be retried with `--retry-failed`. Neither operation re-embeds source chunks. Configure retention days and optional normalized-text snapshots on the lifecycle page. **Apply retention expiry now** executes the current tenant policy. The CLI supports a dry run by default and requires `--apply` to purge:

```sh
.venv/bin/python manage.py expire_evidence OS
.venv/bin/python manage.py expire_evidence OS --apply
.venv/bin/python manage.py delete_source OS cli:note-1 --reason 'Remove obsolete note'
```

Snapshots retain normalized source text, not original binary attachments. Source deletion scrubs evidence, vectors, snapshots, extraction context copies, and source-specific identity support while preserving content-free audit IDs. See the [Phase 3 lifecycle spec](docs/phases/03-incremental-knowledge-and-evidence.md) for design boundaries and vendor references.

```sh
docker compose --profile test up -d --wait
python manage.py check
python manage.py test
python manage.py makemigrations --check --dry-run
```

The test profile starts a separate Memgraph instance on port 7688 with temporary storage. `manage.py test` uses that test instance by default and fails if it is unavailable. The development instance uses a named Docker volume, so graph data survives container restarts. The first ingestion creates the Memgraph constraints and vector index. Tests query that real instance; there is no in-memory graph substitute.

## Architecture and security boundary

This slice uses Django 5.2 LTS, server-rendered templates, SQLite for portal administration, and Memgraph for extracted graph and vector data. Django provides session authentication, password hashing, CSRF protection, ORM migrations, and form validation. Use production database and Django settings when deploying. The foundation choice is recorded in [ADR 0012](docs/adr/0012-use-django-for-the-admin-foundation.md).

Tenant membership is checked on every tenant route. `SourceRevision` carries a tenant foreign key, a stable source ID, and a revision ID for portal navigation. Memgraph holds the source, evidence, RDF statements, claims, ontology IRIs, and model-generated vectors. `DestinationApproval` records tenant, processing type, exact URL, approver, and time. Embedding requests pass through `portal.processing.send_source_content` and fail before transmission when the destination is not approved. OWL semantics are recorded in [ADR 0013](docs/adr/0013-use-a-restricted-owl-vocabulary.md); the RDF-to-property-graph mapping and embedding configuration are in [ADR 0015](docs/adr/0015-use-memgraph-for-graph-and-vector-persistence.md).

The default secret key and `NOESIS_DEBUG=1` are only for local development. Before deployment, set `NOESIS_SECRET_KEY`, `NOESIS_DEBUG=0`, and `NOESIS_ALLOWED_HOSTS`, and run Django's deployment checks. The local SQLite file is ignored by Git.

### Private GitHub credentials

Set a server environment variable such as `NOESIS_GITHUB_TOKEN_ACME` to a GitHub
token with Contents read permission, then assign it to the tenant slug:

```sh
export NOESIS_GITHUB_TENANT_TOKENS='{"acme":["NOESIS_GITHUB_TOKEN_ACME"]}'
```

In connector setup select GitHub, enter repository and branch, and use
`NOESIS_GITHUB_TOKEN_ACME` as the server token variable. Unassigned credentials
are denied during discovery, installation and sync. Public repositories can use
unauthenticated access without a token. See [connector setup](docs/connectors.md).
