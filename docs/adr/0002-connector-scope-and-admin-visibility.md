# Use connector scope and tenant isolation for admin visibility

The first portal is admin only. A connector can ingest only the source material its credentials can access, and every administrator within that tenant may inspect all material ingested for that tenant. The portal does not perform per-administrator checks against original source permissions. Tenant isolation remains required. The access model for a later end-user GraphRAG search product is a separate decision.
