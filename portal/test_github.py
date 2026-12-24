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
