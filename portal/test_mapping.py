from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from .connectors.api import SourceItem
from .graph import GraphStore, RDFStatement, VECTOR_DIMENSION
from .ingestion import ingest
from .models import MappingProposal, Membership, OntologyVersion, Tenant
from .ontology import TEMPLATE, EX


class MappingReviewTests(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(name='Mapping team', slug='mapping-team')
        self.user = get_user_model().objects.create_user('mapper')
        Membership.objects.create(tenant=self.tenant, user=self.user)
        self.client.force_login(self.user)
        self.ontology = OntologyVersion.objects.create(tenant=self.tenant, number=1,
            name='Products', source='template', rdf_text=TEMPLATE, active=True)
        self.embed = patch('portal.ingestion.embed', return_value=[1.0] + [0.0] * (VECTOR_DIMENSION - 1))
        self.embed.start()
        self.addCleanup(self.embed.stop)
        self.item = SourceItem('sentences', '1', 'Sentence evidence', 'Atlas depends on Search.', 'https://example.com/note')
        self.source = ingest(self.tenant, self.ontology, self.item)
        self.statement = RDFStatement('urn:example:Atlas', str(EX.dependsOn), 'urn:example:Search', False)
        self.proposal = MappingProposal.objects.create(tenant=self.tenant, source_revision=self.source,
            ontology_version=self.ontology, fingerprint='a' * 64, statement_data=self.statement.__dict__,
            evidence=self.item.content, anchor='https://example.com/note#L1', chunk_key='1',
            start=0, end=len(self.item.content), line_number=1, confidence=.9)
        self.url = reverse('mapping_action', args=[self.tenant.slug, self.proposal.pk])

    def test_approval_publishes_exact_evidence_once_and_search_can_cite(self):
        self.assertEqual(GraphStore().all_claims(self.tenant), [])
        response = self.client.post(self.url, {'action':'approve', 'reason':'Verified sentence'})
        self.assertEqual(response.status_code, 302)
        claims = GraphStore().all_claims(self.tenant)
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0].evidence.text, 'Atlas depends on Search.')
        self.assertEqual(claims[0].evidence.context['start'], 0)
        response = self.client.get(reverse('search', args=[self.tenant.slug]), {'q':'Atlas'})
        self.assertContains(response, 'https://example.com/note#L1')
        self.assertEqual(self.client.post(self.url, {'action':'approve', 'reason':'Retry'}).status_code, 400)
        self.assertEqual(len(GraphStore().all_claims(self.tenant)), 1)

    def test_stale_source_cannot_be_approved(self):
        ingest(self.tenant, self.ontology, SourceItem('sentences', '2', 'Changed note', 'Atlas no longer uses Search.', 'https://example.com/note'))
        self.assertEqual(self.client.post(self.url, {'action':'approve', 'reason':'Old sentence'}).status_code, 400)
        self.assertEqual(GraphStore().all_claims(self.tenant), [])

    def test_rejection_requires_reason_and_tenant_access(self):
        self.assertEqual(self.client.post(self.url, {'action':'reject'}).status_code, 400)
        self.assertEqual(self.client.post(self.url, {'action':'reject', 'reason':'Unsupported'}).status_code, 302)
        self.assertEqual(GraphStore().all_claims(self.tenant), [])
        self.client.force_login(get_user_model().objects.create_user('outsider'))
        self.assertEqual(self.client.get(reverse('mapping_queue', args=[self.tenant.slug])).status_code, 404)
        self.assertEqual(self.client.post(self.url, {'action':'approve', 'reason':'Intrusion'}).status_code, 404)
