"""GitHub connector contract tests with representative source API responses."""
import base64
from unittest.mock import patch

from django.test import SimpleTestCase

from portal.connectors.api import ConnectorError
from portal.connectors.github import GitHubConnector


class GitHubConnectorTests(SimpleTestCase):
    def setUp(self):
        self.connector = GitHubConnector()
        self.config = {'repository': 'example/code', 'branch': 'feature/search'}
        self.source = self.connector.discover_sources(self.config)[0]

    def response(self, path, config):
        if '/branches/' in path:
            return {'commit': {'sha': 'commit-1', 'commit': {'tree': {'sha': 'tree-1'}}}}
        if '/trees/' in path:
            return {'truncated': False, 'tree': [
                {'path': 'src/app.py', 'type': 'blob', 'mode': '100644', 'sha': 'blob-1', 'size': 80},
                {'path': 'link', 'type': 'blob', 'mode': '120000', 'sha': 'link-1'},
                {'path': 'vendor', 'type': 'commit', 'mode': '160000', 'sha': 'submodule-1'},
            ]}
        return {'encoding': 'base64', 'content': base64.b64encode(b'\nname: Search\n\nprint("hello")').decode()}

    def test_selected_branch_preserves_original_lines_and_commit_links(self):
        with patch.object(self.connector, '_get', side_effect=self.response) as api:
            batch = self.connector.fetch_changes(self.source, None, self.config)
        self.assertEqual(api.call_args_list[0].args[0], '/repos/example/code/branches/feature%2Fsearch')
        item = batch.changes[0].item
        self.assertEqual(item.source_id, 'src/app.py')
        self.assertEqual(item.revision, 'commit-1')
        self.assertEqual(item.chunks[0].anchor, 'https://github.com/example/code/blob/commit-1/src/app.py#L2')
        self.assertEqual(item.chunks[1].context['start_line'], 4)
        self.assertEqual(batch.reconciliation.present_source_ids, frozenset({'src/app.py'}))

    def test_unchanged_commit_does_not_fetch_or_duplicate_files(self):
        with patch.object(self.connector, '_get', side_effect=self.response) as api:
            batch = self.connector.fetch_changes(self.source, {'commit': 'commit-1'}, self.config)
        self.assertEqual(batch.changes, ())
        self.assertEqual(api.call_count, 1)

    def test_truncated_scan_cannot_report_deletions(self):
        def response(path, config):
            return {'truncated': True, 'tree': []} if '/trees/' in path else self.response(path, config)
        with patch.object(self.connector, '_get', side_effect=response):
            with self.assertRaisesMessage(ConnectorError, 'truncated'):
                self.connector.fetch_changes(self.source, None, self.config)

    def test_config_cannot_use_arbitrary_server_credentials(self):
        with patch.dict('os.environ', {'OTHER_SECRET': 'private'}):
            with self.assertRaises(ConnectorError):
                self.connector.discover_sources({**self.config, 'token_env': 'OTHER_SECRET'})


class GitHubCredentialPolicyTests(SimpleTestCase):
    def test_install_denies_another_tenants_token_before_discovery(self):
        from types import SimpleNamespace
        from portal.connectors.sync import install_source
        config = {'repository': 'example/code', 'branch': 'main', 'token_env': 'NOESIS_GITHUB_TOKEN_OTHER'}
        with patch.dict('os.environ', {'NOESIS_GITHUB_TENANT_TOKENS': '{"other":["NOESIS_GITHUB_TOKEN_OTHER"]}'}), patch.object(GitHubConnector, 'discover_sources') as discover:
            with self.assertRaisesMessage(ConnectorError, 'not assigned'):
                install_source(SimpleNamespace(slug='acme'), 'github', config, 'example/code@main')
        discover.assert_not_called()

    def test_sync_rechecks_revoked_credential_before_source_access(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from portal.connectors.sync import sync_source
        from portal.connectors.api import ConnectorSyncError
        installation = SimpleNamespace(tenant=SimpleNamespace(slug='acme'), connector_key='github',
            config={'token_env': 'NOESIS_GITHUB_TOKEN_ACME'}, save=Mock(), last_error='')
        with patch.dict('os.environ', {'NOESIS_GITHUB_TENANT_TOKENS': '{}'}), patch.object(GitHubConnector, 'discover_sources') as discover:
            with self.assertRaisesMessage(ConnectorSyncError, 'not assigned'):
                sync_source(installation)
        discover.assert_not_called()

    def test_assigned_token_and_public_access_are_allowed(self):
        from types import SimpleNamespace
        from portal.connectors.sync import validate_tenant_credentials
        with patch.dict('os.environ', {'NOESIS_GITHUB_TENANT_TOKENS': '{"acme":["NOESIS_GITHUB_TOKEN_ACME"]}'}):
            validate_tenant_credentials(SimpleNamespace(slug='acme'), 'github', {'token_env': 'NOESIS_GITHUB_TOKEN_ACME'})
            validate_tenant_credentials(SimpleNamespace(slug='other'), 'github', {})


from django.test import TestCase, override_settings
from django.contrib.auth import get_user_model
from django.urls import reverse
from portal.graph import VECTOR_DIMENSION
from portal.models import Membership, OntologyVersion, Tenant
from portal.ontology import TEMPLATE


@override_settings(NOESIS_CONNECTORS_ENABLED=True)
class GitHubProductFlowTests(TestCase):
    def test_install_inspect_search_and_correct_github_claim(self):
        tenant = Tenant.objects.create(name='Code team', slug='code-team')
        user = get_user_model().objects.create_user('code-admin')
        Membership.objects.create(tenant=tenant, user=user)
        OntologyVersion.objects.create(tenant=tenant, number=1, name='Products',
                                       source='template', rdf_text=TEMPLATE, active=True)
        self.client.force_login(user)
        setup_url = reverse('connector_setup', args=[tenant.slug])
        config = {'connector_key': 'github', 'github_repository': 'example/code',
                  'github_branch': 'feature/search', 'config_json': '{}'}
        discovery = self.client.post(setup_url, config)
        self.assertContains(discovery, 'example/code@feature/search')
        with patch.object(GitHubConnector, '_get', side_effect=GitHubConnectorTests().response), patch(
                'portal.ingestion.embed', return_value=[1.0] + [0.0] * (VECTOR_DIMENSION - 1)):
            installed = self.client.post(setup_url, {**config, 'source_key': 'example/code@feature/search'})
        self.assertRedirects(installed, setup_url)
        content = self.client.get(reverse('source_list', args=[tenant.slug]))
        self.assertContains(content, 'src/app.py')
        search_url = reverse('search', args=[tenant.slug])
        with patch('portal.search.vector_search', side_effect=RuntimeError('offline')):
            answer = self.client.get(search_url, {'q': 'Search'})
        self.assertContains(answer, 'name: Search')
        self.assertContains(answer, 'blob/commit-1/src/app.py#L2')
        review = self.client.get(reverse('review_queue', args=[tenant.slug]))
        row = next(row for row in review.context['rows'] if row['raw_claim'].evidence.text == 'name: Search')
        rejected = self.client.post(reverse('review_action', args=[tenant.slug]), {
            'kind': 'reject', 'statement_key': row['statement_key'],
            'source_id': row['raw_claim'].source_revision.source_id,
            'reason': 'Incorrect product name',
        })
        self.assertEqual(rejected.status_code, 302)
        with patch('portal.search.vector_search', side_effect=RuntimeError('offline')):
            answer = self.client.get(search_url, {'q': 'Search'})
        self.assertNotContains(answer, 'name: Search')
        self.assertContains(answer, 'I do not have sufficient resolved evidence')
