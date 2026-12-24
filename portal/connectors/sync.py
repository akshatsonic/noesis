"""Tenant-scoped connector installation and cursor-safe synchronization."""

from dataclasses import replace
from urllib.parse import quote, unquote
import logging
import json
import os

from django.utils import timezone

from portal.graph import GraphStore
from portal.ingestion import ingest
from portal.models import ConnectorInstallation, OntologyVersion, SourceRevision

from .api import ConnectorError, ConnectorSyncError, registry


logger = logging.getLogger(__name__)


class SafeSyncError(ConnectorError):
    """A platform-authored sync message that is safe to show to administrators."""


def validate_tenant_credentials(tenant, connector_key, config):
    """Only server-assigned GitHub credentials may be selected by a tenant."""
    if connector_key != 'github' or not config.get('token_env'):
        return
    try:
        assignments = json.loads(os.environ.get('NOESIS_GITHUB_TENANT_TOKENS', '{}'))
        allowed = assignments.get(tenant.slug, []) if isinstance(assignments, dict) else []
    except (TypeError, ValueError):
        allowed = []
    if not isinstance(allowed, list) or config['token_env'] not in allowed:
        raise SafeSyncError('This GitHub credential is not assigned to this tenant. Contact the server administrator.')


def install_source(tenant, connector_key, config, source_key):
    validate_tenant_credentials(tenant, connector_key, config)
    connector = registry.get(connector_key)
    try:
        sources = connector.discover_sources(config)
    except Exception as exc:
        logger.exception('Connector discovery failed for %s', connector_key)
        raise ConnectorError(
            'Source discovery failed. Check connector configuration and server logs.'
        ) from exc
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
    try:
        validate_tenant_credentials(installation.tenant, installation.connector_key, installation.config)
        connector = registry.get(installation.connector_key)
        ontology = OntologyVersion.objects.filter(tenant=installation.tenant, active=True).first()
        if ontology is None:
            raise SafeSyncError('Choose an active tenant ontology before syncing this source.')
        try:
            sources = connector.discover_sources(installation.config)
        except Exception as exc:
            logger.exception('Connector discovery failed during sync for %s', installation.connector_key)
            raise SafeSyncError('Source discovery failed. Check connector configuration and server logs.') from exc
        source = next((candidate for candidate in sources if candidate.key == installation.source_key), None)
        if source is None:
            raise SafeSyncError(
                'The connector no longer discovers this source; '
                'check source permissions and connector configuration.'
            )
        try:
            batch = connector.fetch_changes(source, installation.cursor, installation.config)
        except Exception as exc:
            logger.exception('Connector fetch failed for %s', installation.connector_key)
            raise SafeSyncError('Fetching source changes failed. Check connector access and server logs.') from exc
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
            else:
                source_id = _qualified_id(connector.key, source.key, change.deleted_source_id)
                GraphStore().delete_source(installation.tenant, source_id)
                SourceRevision.objects.filter(
                    tenant=installation.tenant, source_id=source_id,
                ).update(deleted=True)
        reconciliation = batch.reconciliation
        if reconciliation and reconciliation.complete:
            live_ids = set(reconciliation.present_source_ids)
            prior_ids = set(SourceRevision.objects.filter(
                tenant=installation.tenant, connector_key=connector.key,
                source_key=source.key, deleted=False,
            ).values_list('source_id', flat=True))
            prefix = f'{quote(connector.key, safe="")}/{quote(source.key, safe="")}/'
            for source_id in prior_ids:
                stable_id = unquote(source_id[len(prefix):]) if source_id.startswith(prefix) else source_id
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
        if isinstance(exc, SafeSyncError):
            detail = str(exc)
        else:
            logger.exception('Connector sync failed for %s', installation.connector_key)
            detail = 'Processing source changes failed. Check server logs.'
        installation.last_error = detail
        installation.save(update_fields=['last_error'])
        raise ConnectorSyncError(
            f'Connector {installation.connector_key} sync failed: '
            f'{detail} The saved cursor was not advanced; correct the issue and retry.'
        ) from exc
