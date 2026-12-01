"""Tenant-scoped connector installation and cursor-safe synchronization."""

from dataclasses import replace

from django.utils import timezone
from urllib.parse import quote

from portal.graph import GraphStore
from portal.ingestion import ingest
from portal.models import ConnectorInstallation, OntologyVersion, SourceRevision

from .api import ConnectorError, ConnectorSyncError, registry


def install_source(tenant, connector_key, config, source_key):
    connector = registry.get(connector_key)
    try:
        sources = connector.discover_sources(config)
    except ConnectorError:
        raise
    except Exception as exc:
        raise ConnectorError(f'{connector.name} discovery failed: {exc}') from exc
    source = next((candidate for candidate in sources if candidate.key == source_key), None)
    if source is None:
        choices = ', '.join(candidate.key for candidate in sources) or 'none'
        raise ConnectorError(f'Source {source_key!r} was not discovered. Available source keys: {choices}.')
    installation, created = ConnectorInstallation.objects.get_or_create(
        tenant=tenant, connector_key=connector.key, source_key=source.key,
        defaults={'config': dict(config)},
    )
    if not created and installation.config != dict(config):
        installation.config = dict(config)
        installation.cursor = None
        installation.last_error = ''
        installation.save(update_fields=['config', 'cursor', 'last_error'])
    return installation


def _qualified_id(connector_key, source_key, source_id):
    return '/'.join(quote(part, safe='') for part in (connector_key, source_key, source_id))


def sync_source(installation):
    connector_name = installation.connector_key
    try:
        connector = registry.get(installation.connector_key)
        connector_name = connector.name
        ontology = OntologyVersion.objects.filter(tenant=installation.tenant, active=True).first()
        if ontology is None:
            raise ConnectorError('Choose an active tenant ontology before syncing this source.')
        sources = connector.discover_sources(installation.config)
        source = next((candidate for candidate in sources if candidate.key == installation.source_key), None)
        if source is None:
            raise ConnectorError(
                f'{connector.name} no longer discovers {installation.source_key!r}; '
                'check source permissions and connector configuration.'
            )
        batch = connector.fetch_changes(source, installation.cursor, installation.config)
        touched = set()
        for change in batch.changes:
            if change.item is not None:
                item = replace(
                    change.item,
                    source_id=_qualified_id(connector.key, source.key, change.item.source_id),
                    metadata={**dict(change.item.metadata), 'connector_key': connector.key,
                              'source_key': source.key,
                              **({'thread_context': dict(change.item.thread_context)}
                                 if change.item.thread_context else {})},
                    connector_key=connector.key, source_key=source.key,
                    parent_source_id=(_qualified_id(connector.key, source.key,
                                                   change.item.parent_source_id)
                                      if change.item.parent_source_id else ''),
                )
                ingest(installation.tenant, ontology, item, connector_key=connector.key,
                       source_key=source.key)
                SourceRevision.objects.filter(
                    tenant=installation.tenant, source_id=item.source_id,
                ).update(deleted=False)
                touched.add(change.item.source_id)
            else:
                source_id = _qualified_id(connector.key, source.key, change.deleted_source_id)
                GraphStore().delete_source(installation.tenant, source_id)
                SourceRevision.objects.filter(
                    tenant=installation.tenant, source_id=source_id,
                ).update(deleted=True)
                touched.add(change.deleted_source_id)
        reconciliation = batch.reconciliation
        if reconciliation and reconciliation.complete:
            live_ids = set(reconciliation.present_source_ids)
            prior_ids = set(SourceRevision.objects.filter(
                tenant=installation.tenant, connector_key=connector.key,
                source_key=source.key, deleted=False,
            ).values_list('source_id', flat=True))
            prefix = f'{connector.key}/{source.key}/'
            for source_id in prior_ids:
                stable_id = source_id[len(prefix):] if source_id.startswith(prefix) else source_id
                if stable_id not in live_ids:
                    GraphStore().delete_source(installation.tenant, source_id)
                    SourceRevision.objects.filter(
                        tenant=installation.tenant, source_id=source_id,
                    ).update(deleted=True)
        installation.cursor = batch.next_cursor
        installation.last_error = ''
        installation.last_synced_at = timezone.now()
        installation.save(update_fields=['cursor', 'last_error', 'last_synced_at'])
        return batch
    except Exception as exc:
        installation.last_error = str(exc)
        installation.save(update_fields=['last_error'])
        raise ConnectorSyncError(
            f'{connector_name} sync failed for {source.title if "source" in locals() and source else installation.source_key}: '
            f'{exc}. The saved cursor was not advanced; correct the issue and retry.'
        ) from exc
