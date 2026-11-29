# Use Django for the administrator portal foundation

The first implementation ticket needs a working tenant administrator portal, persistent accounts, and a reliable approval boundary. We use Django 5.2 LTS with server-rendered templates and SQLite for local development.

Django supplies password hashing, sessions, CSRF protection, forms, migrations, and a test client in one maintained framework. Server rendering keeps the first slice small and accessible without introducing a frontend build or a second authorization layer. SQLite needs no separate service for a fresh contributor. Production deployments should use PostgreSQL and production Django settings.

Tenant membership is the portal access boundary. Every tenant route resolves the tenant through the signed-in user's membership, and content queries include the tenant. All members are administrators who can inspect that tenant's ingested content. The model dispatch boundary checks approval for the tenant, processing type, and exact configured URL immediately before sending source content. Destination changes therefore require fresh approval. Later ingestion agents must route outbound model requests through this boundary.

This decision does not select RDF storage, vector indexing, or supported OWL semantics. Those belong to the later ontology and end-to-end source tickets.
