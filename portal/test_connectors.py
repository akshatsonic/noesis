"""Conformance tests at the public connector and tenant portal boundary."""

import json
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import quote

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from portal.apps import PortalConfig
from portal.connectors.api import (ConnectorError, ConnectorRegistry, ConnectorSource,
                                   ConnectorSyncError, SourceChange, SourceItem, SyncBatch, registry)
from portal.connectors.sync import install_source, sync_source
from portal.graph import GraphStore, VECTOR_DIMENSION
from portal.ingestion import vector_search
from portal.models import ConnectorInstallation, Membership, OntologyVersion, SourceRevision, Tenant
from portal.ontology import EX, TEMPLATE


def fixture_embedding(text, tenant):
    vector = [0.0] * VECTOR_DIMENSION
    vector[0 if 'search' in text.lower() else 1] = 1.0
    return vector


class ExternalExampleConnector:
    key = 'external-example'
    name = 'External example'

    def discover_sources(self, config):
        return (ConnectorSource('demo', 'Demo source', 'https://external.example/demo'),)

    def fetch_changes(self, source, cursor, config):
        return SyncBatch((SourceChange(item=SourceItem(
            source_id='item-1', revision='1', title='External item',
            content='name: External item', canonical_url='https://external.example/demo/item-1',
        )),), {'last': 'item-1'})


class ConnectorRegistryTests(SimpleTestCase):
    def test_django_startup_does_not_load_broken_external_entry_point(self):
        isolated = ConnectorRegistry()
        broken = SimpleNamespace(name='broken', load=lambda: (_ for _ in ()).throw(
            RuntimeError('secret=should-stay-in-server-logs')))
        with patch('portal.connectors.api.registry', isolated), patch(
                'portal.connectors.api.entry_points', return_value={'noesis.connectors': [broken]}):
            PortalConfig('portal', __import__('portal')).ready()
            self.assertTrue(isolated.contains('release-bulletin', load=False))
            with self.assertLogs('portal.connectors.api', level='ERROR'):
                self.assertEqual([connector.key for connector in isolated.all()], ['github', 'release-bulletin'])
        self.assertIn('broken', isolated.load_errors()[0])
        self.assertNotIn('secret=', isolated.load_errors()[0])

    def test_external_entry_point_loads_without_core_registration(self):
        isolated = ConnectorRegistry()
        point = SimpleNamespace(name='external-example', load=lambda: ExternalExampleConnector)
        with patch('portal.connectors.api.entry_points',
                   return_value={'noesis.connectors': [point]}):
            self.assertIsInstance(isolated.get('external-example'), ExternalExampleConnector)
        self.assertEqual(isolated.load_errors(), ())

    def test_bad_constructor_does_not_block_other_connectors(self):
        class BrokenConnector:
            def __init__(self):
                raise RuntimeError('secret=should-stay-in-server-logs')

        isolated = ConnectorRegistry()
        points = [SimpleNamespace(name='broken', load=lambda: BrokenConnector),
                  SimpleNamespace(name='external-example', load=lambda: ExternalExampleConnector)]
        with patch('portal.connectors.api.entry_points',
                   return_value={'noesis.connectors': points}), \
                self.assertLogs('portal.connectors.api', level='ERROR'):
            self.assertIsInstance(isolated.get('external-example'), ExternalExampleConnector)
        self.assertEqual(len(isolated.load_errors()), 1)
        self.assertNotIn('secret=', isolated.load_errors()[0])


@override_settings(NOESIS_CONNECTORS_ENABLED=True)
class ConnectorConformanceTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('connector-admin', password='safe password 123')
        self.tenant = Tenant.objects.create(name='Acme', slug='acme')
        Membership.objects.create(user=self.user, tenant=self.tenant)
        self.client.force_login(self.user)
        self.client.post(reverse('ontology', args=[self.tenant.slug]), {
            'mode': 'template', 'name': 'Product vocabulary',
        })
        self.ontology = OntologyVersion.objects.get(tenant=self.tenant, active=True)

    def post_setup(self, config, source_key='product-releases'):
        url = reverse('connector_setup', args=[self.tenant.slug])
        response = self.client.post(url, {
            'connector_key': 'release-bulletin', 'config_json': json.dumps(config),
        })
        self.assertContains(response, source_key)
        return self.client.post(url, {
            'connector_key': 'release-bulletin', 'config_json': json.dumps(config),
            'source_key': source_key, 'action': 'install',
        })

    def test_discovery_setup_sync_and_portal_inspection_conform(self):
        with patch('portal.ingestion.embed', side_effect=fixture_embedding):
            response = self.post_setup({'catalog': 'product-releases'})
        self.assertRedirects(response, reverse('connector_setup', args=[self.tenant.slug]))
        installation = ConnectorInstallation.objects.get(tenant=self.tenant)
        self.assertEqual(installation.cursor, {'revisions': {'2026.1': 'sha256:release-2026-1'}})
        self.assertEqual(installation.last_error, '')
        item = SourceRevision.objects.get(tenant=self.tenant, deleted=False)
        self.assertEqual(item.connector_key, 'release-bulletin')
        self.assertEqual(item.source_key, 'product-releases')
        self.assertEqual(len(item.attachments), 1)
        self.assertEqual(item.metadata['format'], 'sectioned-bulletin')
        page = self.client.get(reverse('source_revision', args=[self.tenant.slug, item.pk]))
        self.assertContains(page, 'Atlas 2026.1 release bulletin')
        self.assertContains(page, 'release-notes.pdf')
        self.assertContains(page, '#section=dependencies')
        self.assertEqual(GraphStore().count(self.tenant, 'Claim'), 3)
        claim = GraphStore().graph_search(self.tenant, str(EX.dependsOn))[0]
        self.assertEqual(claim.source_revision.source_id,
                         'release-bulletin/product-releases/2026.1')
        self.assertEqual(claim.evidence.context['section'], 'dependencies')
        self.assertEqual(claim.evidence.context['thread_context']['release_catalog'], 'product-releases')
        self.assertEqual(claim.evidence.chunk_key, 'dependencies')
        self.assertEqual(claim.source_revision.canonical_url,
                         'https://bulletins.example/catalogs/product-releases/2026.1')
        with patch('portal.ingestion.embed', side_effect=fixture_embedding):
            sync_source(installation)
        self.assertEqual(GraphStore().count(self.tenant, 'Claim'), 3)
        with patch('portal.ingestion.embed', side_effect=fixture_embedding):
            results = vector_search(self.tenant, 'dependsOn Search')
        self.assertEqual(results[0][1].anchor,
                         'https://bulletins.example/catalogs/product-releases/2026.1#section=dependencies')
        self.assertEqual(GraphStore().count(self.tenant, 'Evidence'), 4)
        self.assertEqual(self.client.get(reverse('source_list', args=[self.tenant.slug])).status_code, 200)

    def test_revision_replaces_claims_and_complete_reconciliation_withdraws_deleted_item(self):
        initial = {'catalog': 'product-releases'}
        with patch('portal.ingestion.embed', side_effect=fixture_embedding):
            self.post_setup(initial)
            installation = ConnectorInstallation.objects.get(tenant=self.tenant)
            revised = {'catalog': 'product-releases', 'entries': [{
                'id': '2026.1', 'revision': 'sha256:release-2026-1b',
                'title': 'Atlas 2026.1 revised',
                'url': 'https://bulletins.example/catalogs/product-releases/2026.1',
                'sections': [{'id': 'overview', 'text': 'Product: Atlas\nname: Atlas 2026.1'},
                             {'id': 'dependencies', 'text': 'dependsOn: Storage'}],
            }]}
            install_source(self.tenant, 'release-bulletin', revised, 'product-releases')
            installation.refresh_from_db()
            sync_source(installation)
        revisions = list(SourceRevision.objects.filter(tenant=self.tenant, deleted=False))
        self.assertEqual(len(revisions), 2)
        current = next(item for item in revisions if item.revision == 'sha256:release-2026-1b')
        previous = next(item for item in revisions if item.revision == 'sha256:release-2026-1')
        self.assertEqual(GraphStore().claims_for_revision(
            self.tenant, previous.source_id, previous.revision), [])
        self.assertEqual(GraphStore().graph_search(self.tenant, str(EX.dependsOn))[0].statement.object,
                         f'https://noesis.example/entity/{self.tenant.graph_id}/{quote(current.source_id, safe="")}/storage')
        with patch('portal.ingestion.embed', side_effect=fixture_embedding):
            install_source(self.tenant, 'release-bulletin', {
                'catalog': 'product-releases', 'entries': [],
            }, 'product-releases')
            installation.refresh_from_db()
            sync_source(installation)
        self.assertFalse(SourceRevision.objects.filter(tenant=self.tenant, deleted=False).exists())
        self.assertEqual(GraphStore().graph_search(self.tenant, str(EX.dependsOn)), [])
        with patch('portal.ingestion.embed', side_effect=fixture_embedding):
            self.assertEqual(GraphStore().vector_search(self.tenant, fixture_embedding('Search', self.tenant)), [])
        self.assertEqual(self.client.get(reverse('source_revision', args=[self.tenant.slug,
                              current.pk])).status_code, 404)

    def test_each_tenant_has_separate_connector_configuration_and_graph_results(self):
        with patch('portal.ingestion.embed', side_effect=fixture_embedding):
            self.post_setup({'catalog': 'product-releases', 'entries': [{
                'id': 'shared', 'revision': '1', 'title': 'Acme release',
                'url': 'https://acme.example/shared',
                'sections': [{'id': 'dependency', 'text': 'dependsOn: Search'}],
            }]})
        other = Tenant.objects.create(name='Other', slug='other')
        other_user = get_user_model().objects.create_user('other-admin', password='safe password 456')
        Membership.objects.create(user=other_user, tenant=other)
        OntologyVersion.objects.create(tenant=other, number=1, name='Other ontology', source='template',
                                       rdf_text=TEMPLATE, active=True)
        config = {'catalog': 'product-releases', 'entries': [{
            'id': 'shared', 'revision': '1', 'title': 'Other release',
            'url': 'https://other.example/shared',
            'sections': [{'id': 'dependency', 'text': 'dependsOn: Billing'}],
        }]}
        with patch('portal.ingestion.embed', side_effect=fixture_embedding):
            installation = install_source(other, 'release-bulletin', config, 'product-releases')
            sync_source(installation)
        self.assertIn('search', GraphStore().graph_search(self.tenant, str(EX.dependsOn))[0].statement.object)
        self.assertIn('billing', GraphStore().graph_search(other, str(EX.dependsOn))[0].statement.object)
        other_item = SourceRevision.objects.get(tenant=other, deleted=False)
        self.assertEqual(other_item.content, 'dependsOn: Billing')
        self.assertEqual(self.client.get(reverse('source_revision', args=[other.slug,
                              other_item.pk])).status_code, 404)

    def test_failed_connector_preserves_cursor_and_existing_indexed_content(self):
        config = {'catalog': 'product-releases'}
        with patch('portal.ingestion.embed', side_effect=fixture_embedding):
            self.post_setup(config)
        installation = ConnectorInstallation.objects.get(tenant=self.tenant)
        old_cursor = installation.cursor
        old_content = SourceRevision.objects.get(tenant=self.tenant, deleted=False).content
        with patch.object(registry.get('release-bulletin'), 'fetch_changes',
                          side_effect=RuntimeError('upstream returned malformed page token')), \
                self.assertLogs('portal.connectors.sync', level='ERROR'):
            with self.assertRaises(ConnectorSyncError) as error:
                sync_source(installation)
        self.assertIn('Fetching source changes failed', str(error.exception))
        self.assertIn('cursor was not advanced', str(error.exception))
        self.assertNotIn('malformed page token', str(error.exception))
        installation.refresh_from_db()
        self.assertEqual(installation.cursor, old_cursor)
        self.assertIn('Fetching source changes failed', installation.last_error)
        self.assertNotIn('malformed page token', installation.last_error)
        self.assertEqual(SourceRevision.objects.get(tenant=self.tenant, deleted=False).content, old_content)
        self.assertEqual(GraphStore().count(self.tenant, 'Claim'), 3)

    def test_connector_entry_point_load_failure_is_actionable_in_setup_page(self):
        isolated = ConnectorRegistry()
        broken = SimpleNamespace(name='broken', load=lambda: (_ for _ in ()).throw(
            RuntimeError('secret=should-stay-in-server-logs')))
        with patch('portal.views.registry', isolated), patch(
                'portal.connectors.api.entry_points', return_value={'noesis.connectors': [broken]}), \
                self.assertLogs('portal.connectors.api', level='ERROR'):
            response = self.client.get(reverse('connector_setup', args=[self.tenant.slug]))
        self.assertContains(response, 'Could not load connector entry point')
        self.assertContains(response, 'broken')
        self.assertContains(response, 'check its package, dependencies')
        self.assertNotContains(response, 'secret=')

    def test_external_entry_point_works_through_setup_and_sync(self):
        isolated = ConnectorRegistry()
        point = SimpleNamespace(name='external-example', load=lambda: ExternalExampleConnector)
        with patch('portal.views.registry', isolated), patch('portal.connectors.sync.registry', isolated), \
                patch('portal.connectors.api.entry_points',
                      return_value={'noesis.connectors': [point]}), \
                patch('portal.connectors.sync.ingest') as ingest_item:
            response = self.client.post(reverse('connector_setup', args=[self.tenant.slug]), {
                'connector_key': 'external-example', 'config_json': '{}',
            })
            self.assertContains(response, 'Demo source')
            response = self.client.post(reverse('connector_setup', args=[self.tenant.slug]), {
                'connector_key': 'external-example', 'config_json': '{}',
                'source_key': 'demo', 'action': 'install',
            })
        self.assertRedirects(response, reverse('connector_setup', args=[self.tenant.slug]))
        installation = ConnectorInstallation.objects.get(tenant=self.tenant, connector_key='external-example')
        self.assertEqual(installation.cursor, {'last': 'item-1'})
        self.assertEqual(ingest_item.call_args.args[2].source_id, 'external-example/demo/item-1')

    def test_reconciliation_handles_qualified_source_ids_with_reserved_characters(self):
        config = {'catalog': 'releases/2026', 'entries': [{
            'id': 'v1/notes', 'revision': '1', 'title': 'Release notes',
            'url': 'https://bulletins.example/releases/2026/v1/notes',
            'sections': [{'id': 'dependencies', 'text': 'dependsOn: Search'}],
        }]}
        with patch('portal.ingestion.embed', side_effect=fixture_embedding):
            installation = install_source(self.tenant, 'release-bulletin', config, 'releases/2026')
            sync_source(installation)
            indexed = SourceRevision.objects.get(tenant=self.tenant, deleted=False)
            self.assertEqual(indexed.source_id,
                             'release-bulletin/releases%2F2026/v1%2Fnotes')
            install_source(self.tenant, 'release-bulletin', {
                'catalog': 'releases/2026', 'entries': [],
            }, 'releases/2026')
            installation.refresh_from_db()
            sync_source(installation)
        indexed.refresh_from_db()
        self.assertTrue(indexed.deleted)
        self.assertEqual(GraphStore().graph_search(self.tenant, str(EX.dependsOn)), [])
