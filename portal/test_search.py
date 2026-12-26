from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .graph import VECTOR_DIMENSION
from .ingestion import ingest
from .connectors.api import SourceItem
from .models import Membership, OntologyVersion, ReviewDecision, Tenant
from .ontology import TEMPLATE


class SearchTests(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(name='Search tenant', slug='search-tenant')
        self.user = get_user_model().objects.create_user('searcher')
        Membership.objects.create(tenant=self.tenant, user=self.user)
        self.client.force_login(self.user)
        self.ontology = OntologyVersion.objects.create(tenant=self.tenant, number=1,
            name='Products', source='template', rdf_text=TEMPLATE, active=True)
        self.url = reverse('search', args=[self.tenant.slug])
        self.embedding = patch('portal.ingestion.embed', return_value=[1.0] + [0.0] * (VECTOR_DIMENSION - 1))
        self.embedding.start()
        self.addCleanup(self.embedding.stop)

    def add_source(self, source_id, content):
        return ingest(self.tenant, self.ontology, SourceItem(source_id=source_id,
            revision='1', title=source_id, content=content,
            canonical_url=f'https://github.com/example/project/blob/abc/{source_id}'))

    def test_text_search_finds_code_when_vector_provider_is_unavailable(self):
        self.add_source('cache.py', 'def refresh_cache():\n    return invalidate_cache()')
        with patch('portal.search.vector_search', side_effect=RuntimeError('offline')):
            response = self.client.get(self.url, {'q': 'refresh_cache'})
        self.assertContains(response, 'def refresh_cache():')
        self.assertContains(response, 'blob/abc/cache.py#L1')
        self.assertContains(response, 'Vector retrieval is unavailable')

    def test_search_abstains_on_conflicts_and_never_returns_rejected_vector_evidence(self):
        self.add_source('product.txt', 'name: Atlas\nname: Borealis\ndependsOn: SecretService')
        from .graph import GraphStore
        claims = GraphStore().all_claims(self.tenant)
        ReviewDecision.objects.create(tenant=self.tenant, kind='conflict_policy',
            predicate=next(c.statement.predicate for c in claims if 'name: Atlas' == c.evidence.text),
            reason='Product names must be single valued', created_by=self.user)
        secret = next(c for c in claims if 'SecretService' in c.evidence.text)
        ReviewDecision.objects.create(tenant=self.tenant, kind='reject',
            source_id=secret.source_revision.source_id, statement_key=secret.statement.key,
            reason='Incorrect', created_by=self.user)
        response = self.client.get(self.url, {'q': 'name SecretService'})
        self.assertContains(response, 'Unresolved evidence')
        self.assertContains(response, 'I do not have sufficient resolved evidence')
        self.assertNotContains(response, 'dependsOn: SecretService')

    def test_search_cites_resolved_claim_and_denies_other_tenant(self):
        self.add_source('product.txt', 'dependsOn: Search')
        response = self.client.get(self.url, {'q': 'Search'})
        self.assertContains(response, 'dependsOn: Search')
        self.assertContains(response, 'blob/abc/product.txt#L1')
        other = Tenant.objects.create(name='Other', slug='other-search')
        self.assertEqual(self.client.get(reverse('search', args=[other.slug])).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)
