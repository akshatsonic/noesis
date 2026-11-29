# Noesis

Noesis is an open-source platform for building tenant-owned knowledge graphs from connected sources using customer ontologies. The administrator portal now includes ontology selection and a one-item example ingestion path.

See the [implementation roadmap](ROADMAP.md), [glossary](GLOSSARY.md), [architecture decisions](docs/adr/), and [agent tickets](docs/tickets/).

## Run locally

Requires Python 3.10 or newer, SQLite (included with Python), and Docker Compose. Memgraph is the graph and vector store.

```sh
python3 -m venv .venv
source .venv/bin/activate
docker compose up -d --wait memgraph
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Open <http://127.0.0.1:8000/>. Sign up, create a tenant, save the displayed join code, and open its setup page. A second administrator can sign up in another browser session and join using the tenant slug and code. Tenant members can generate a new code; the previous code stops working. Sign in again after a server restart using the same local database.

Before indexing, configure `NOESIS_EMBEDDING_API_KEY`; the default is OpenAI `text-embedding-3-large` with 3,072 dimensions. Set `NOESIS_EMBEDDING_PROVIDER`, `NOESIS_EMBEDDING_MODEL`, `NOESIS_EMBEDDING_BASE_URL`, and `NOESIS_EMBEDDING_DIMENSIONS` to select a compatible provider, model, endpoint, or supported dimension. A tenant administrator must approve the displayed embedding endpoint before source text is sent. Language and vision destinations remain separately configurable through `NOESIS_LANGUAGE_LABEL`, `NOESIS_LANGUAGE_URL`, `NOESIS_VISION_LABEL`, and `NOESIS_VISION_URL`. Endpoint changes need fresh approval. Set `NOESIS_MEMGRAPH_URI` if Memgraph is not at `bolt://127.0.0.1:7687`.

To use local `embeddinggemma`, start Ollama and set `NOESIS_EMBEDDING_PROVIDER=ollama`, `NOESIS_EMBEDDING_MODEL=embeddinggemma`, `NOESIS_EMBEDDING_BASE_URL=http://127.0.0.1:11434`, and `NOESIS_EMBEDDING_DIMENSIONS=768`. Set `NOESIS_EMBEDDING_ALLOW_DOWNLOAD=true` to allow Ollama to download the model automatically when it is missing. With the Ollama provider, embeddings run locally and do not use the tenant's remote embedding approval.

## Demo: ontology to evidence

1. Sign up and create a tenant. On its page, open **Choose or inspect ontology**, choose **Use provided template**, enter a name, and activate it.
2. Inspect the effective classes and properties, including their labels and comments, and the active revision number. To extend it, choose **Extend active ontology** and supply Turtle declarations. You can also start from scratch or upload a UTF-8 Turtle `.ttl` or RDF/XML `.owl` file. Invalid imports and unsupported constructs are shown on the form without changing the active revision.
3. Return to the tenant page and select **Index example item**. Inspect its stable `example:atlas` source ID, revision `1`, canonical link to the tenant-scoped original example page, claims, RDF relationships, working line anchors, and unmapped owner line. Press the button again to see idempotent processing.
4. In another terminal, run `python manage.py demo_retrieval YOUR_TENANT_SLUG` to see a Memgraph relationship traversal for `dependsOn` and a native vector-index lookup for `dependsOn Search`.

All administrators in a tenant can inspect its content; there are no per-administrator source ACLs. The example connector is deliberately one structured product note. It exercises the ingestion contracts without implementing GitHub, Slack, or Confluence.

## Verify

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
