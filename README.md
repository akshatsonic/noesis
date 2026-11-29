# Noesis

Noesis is an open-source platform for building tenant-owned knowledge graphs from connected sources using customer ontologies. This first implementation provides the tenant administrator portal and model processing approvals. Ontology selection, connectors, and actual model calls follow in later tickets.

See the [implementation roadmap](ROADMAP.md), [glossary](GLOSSARY.md), [architecture decisions](docs/adr/), and [agent tickets](docs/tickets/).

## Run locally

Requires Python 3.10 or newer and SQLite (included with Python).

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Open <http://127.0.0.1:8000/>. Sign up, create a tenant, save the displayed join code, and open its setup page. A second administrator can sign up in another browser session and join using the tenant slug and code. Tenant members can generate a new code; the previous code stops working. Sign in again after a server restart using the same local database.

Three processing destinations appear on the tenant setup page. The local defaults are labelled **OpenAI API** and point to `https://api.openai.com/v1`; this application does not make model calls. Set `NOESIS_LANGUAGE_LABEL`, `NOESIS_LANGUAGE_URL`, `NOESIS_VISION_LABEL`, `NOESIS_VISION_URL`, `NOESIS_EMBEDDING_LABEL`, and `NOESIS_EMBEDDING_URL` before starting the server to show other configured destinations. Each tenant must approve each processing type and exact URL separately. Changing a URL invalidates the effective approval until an administrator approves the new destination. Administrators can revoke approval at any time.

The content page is empty until a later ingestion ticket writes source items. Its read path and tenant isolation are implemented now. All administrators in a tenant can inspect the same ingested content; there are no per-administrator source ACLs.

## Verify

```sh
python manage.py check
python manage.py test
python manage.py makemigrations --check --dry-run
```

## Architecture and security boundary

This slice uses Django 5.2 LTS, server-rendered templates, and SQLite. Django provides session authentication, password hashing, CSRF protection, ORM migrations, and form validation without a separate frontend build. SQLite keeps local setup simple; use PostgreSQL and production Django settings when deploying. The choice is recorded in [ADR 0012](docs/adr/0012-use-django-for-the-admin-foundation.md).

Tenant membership is checked on every tenant route. `SourceRevision` carries a tenant foreign key, a stable source ID, and a revision ID; list and detail queries are tenant scoped. `DestinationApproval` records tenant, processing type, exact URL, approver, and time. Future model clients must invoke `portal.processing.send_source_content` as the outbound boundary; it rejects unapproved or changed destinations before calling the provided sender. No connector or model client is wired yet.

The default secret key and `NOESIS_DEBUG=1` are only for local development. Before deployment, set `NOESIS_SECRET_KEY`, `NOESIS_DEBUG=0`, and `NOESIS_ALLOWED_HOSTS`, and run Django's deployment checks. The local SQLite file is ignored by Git.
