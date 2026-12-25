import json
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from .connectors.api import SourceItem
from .graph import VECTOR_DIMENSION
from .ingestion import ingest
from .models import Membership, OntologyVersion, Tenant
from .ontology import EX, TEMPLATE


class ReconsiderationWorkflowTests(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(name='Dependency team', slug='dependency-team')
        user = get_user_model().objects.create_user('dependency-reviewer')
        Membership.objects.create(tenant=self.tenant, user=user)
        self.client.force_login(user)
        self.ontology = OntologyVersion.objects.create(tenant=self.tenant, number=1,
            name='Product vocabulary', source='template', active=True, rdf_text=TEMPLATE)
        self.embedding = patch('portal.ingestion.embed', return_value=[1.] + [0.] * (VECTOR_DIMENSION - 1))
        self.embed = self.embedding.start()
        self.addCleanup(self.embedding.stop)

    def source(self, identifier, text):
        return ingest(self.tenant, self.ontology, SourceItem(identifier, '1', identifier,
            text, f'https://example.com/{identifier}'), extract=False)

    def responses(self, result):
        class Response:
            def __init__(self, data): self.data = data
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, limit): return json.dumps(self.data).encode()
        return [Response({'model_info': {'general.architecture': 'gemma2'}}),
                Response({'message': {'content': json.dumps(result)}})]

    def request_extraction(self, source, result):
        with patch('portal.extraction.urllib.request.build_opener') as build:
            build.return_value.open.side_effect = self.responses(result)
            response = self.client.post(reverse('extract_source', args=[self.tenant.slug, source.pk]))
        self.assertEqual(response.status_code, 302)

    def test_late_type_reconsiders_only_related_unresolved_chunk_without_embeddings(self):
        source = self.source('atlas-note', 'Atlas depends on Search.')
        self.request_extraction(source, {'claims': [], 'unresolved': [{'reason': 'missing_context',
            'detail': 'Need to identify Atlas', 'evidence': source.content}]})
        unrelated = self.source('zephyr-note', 'Zephyr connects to Nimbus.')
        self.request_extraction(unrelated, {'claims': [], 'unresolved': [{'reason': 'missing_context',
            'detail': 'Unknown relationship', 'evidence': unrelated.content}]})
        self.source('atlas-type', 'Product: Atlas')
        embedded_before = self.embed.call_count
        claim = {'subject': 'Atlas', 'predicate': str(EX.dependsOn), 'object': 'Search',
            'object_is_literal': False, 'evidence': source.content, 'start': 0, 'end': 24, 'confidence': .95}
        with patch('portal.extraction.urllib.request.build_opener') as build:
            build.return_value.open.side_effect = self.responses({'claims': [claim], 'unresolved': []})
            output = StringIO()
            call_command('process_reconsiderations', tenant_slug=self.tenant.slug, stdout=output)
        self.assertIn('succeeded', output.getvalue())
        self.assertIn('Processed 1 jobs', output.getvalue())
        self.assertEqual(self.embed.call_count, embedded_before)
        page = self.client.get(reverse('search', args=[self.tenant.slug]), {'q': 'Atlas Search'})
        self.assertContains(page, str(EX.dependsOn))
        with patch('portal.extraction.urllib.request.build_opener') as build:
            output = StringIO()
            call_command('process_reconsiderations', tenant_slug=self.tenant.slug, stdout=output)
        self.assertIn('Processed 0 jobs', output.getvalue())
        build.assert_not_called()

    def test_worker_refuses_unknown_tenant(self):
        from django.core.management.base import CommandError
        with self.assertRaises(CommandError):
            call_command('process_reconsiderations', tenant_slug='other-team', stdout=StringIO())

    def test_failed_attempt_is_retryable_without_reindexing_source(self):
        source = self.source('atlas-retry', 'Atlas depends on Search.')
        self.request_extraction(source, {'claims': [], 'unresolved': []})
        self.source('atlas-type', 'Product: Atlas')
        claim = {'subject': 'Atlas', 'predicate': 'https://example.com/unsupported', 'object': 'Search',
            'object_is_literal': False, 'evidence': source.content, 'start': 0, 'end': 24, 'confidence': .95}
        with patch('portal.extraction.urllib.request.build_opener') as build:
            build.return_value.open.side_effect = self.responses({'claims': [claim], 'unresolved': []})
            output = StringIO()
            call_command('process_reconsiderations', tenant_slug=self.tenant.slug, stdout=output)
        self.assertIn('failed', output.getvalue())
        before = self.embed.call_count
        claim['predicate'] = str(EX.dependsOn)
        with patch('portal.extraction.urllib.request.build_opener') as build:
            build.return_value.open.side_effect = self.responses({'claims': [claim], 'unresolved': []})
            output = StringIO()
            call_command('process_reconsiderations', tenant_slug=self.tenant.slug,
                         retry_failed=True, stdout=output)
        self.assertIn('succeeded (attempt 2)', output.getvalue())
        self.assertEqual(before, self.embed.call_count)
