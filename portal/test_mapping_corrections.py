from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .connectors.api import SourceItem
from .graph import GraphStore, RDFStatement, VECTOR_DIMENSION
from .ingestion import ingest, vector_search
from .models import MappingProposal, Membership, OntologyVersion, Tenant
from .ontology import EX, TEMPLATE


class MappingCorrectionTests(TestCase):
    def test_rejecting_one_quote_does_not_return_it_via_same_anchor_support(self):
        tenant = Tenant.objects.create(name='Quotes', slug='quotes')
        user = get_user_model().objects.create_user('quote-reviewer')
        Membership.objects.create(tenant=tenant, user=user)
        self.client.force_login(user)
        ontology = OntologyVersion.objects.create(tenant=tenant, number=1,
            name='Products', source='template', rdf_text=TEMPLATE, active=True)
        content = 'Atlas depends on Search. Atlas depends on Storage.'
        with patch('portal.ingestion.embed', return_value=[1.0] + [0.0] * (VECTOR_DIMENSION - 1)):
            source = ingest(tenant, ontology, SourceItem('quotes', '1', 'Quotes', content,
                'https://example.com/quotes'), extract=False)
            for number, (value, quote) in enumerate((('Search', 'Atlas depends on Search.'),
                                                   ('Storage', 'Atlas depends on Storage.'))):
                statement = RDFStatement('urn:Atlas', str(EX.dependsOn), f'urn:{value}', False)
                proposal = MappingProposal.objects.create(tenant=tenant, source_revision=source,
                    ontology_version=ontology, fingerprint=str(number) * 64,
                    statement_data=statement.__dict__, evidence=quote,
                    anchor='https://example.com/quotes#L1', chunk_key='1',
                    start=content.index(quote), end=content.index(quote) + len(quote),
                    line_number=1, confidence=.8)
                response = self.client.post(reverse('mapping_action', args=[tenant.slug, proposal.pk]),
                    {'action':'approve', 'reason':'Source supports this quote'})
                self.assertEqual(response.status_code, 302)
            claim = next(c for c in GraphStore().all_claims(tenant) if c.statement.object == 'urn:Search')
            response = self.client.post(reverse('review_action', args=[tenant.slug]),
                {'kind':'reject', 'source_id':'quotes', 'statement_key':claim.statement.key,
                 'reason':'Dependency was incorrect'})
            self.assertEqual(response.status_code, 302)
            results = vector_search(tenant, 'Atlas')
            self.assertEqual([e.text for _, e in results], ['Atlas depends on Storage.'])
            response = self.client.get(reverse('search', args=[tenant.slug]), {'q':'Atlas'})
            self.assertContains(response, 'Atlas depends on Storage.')
            self.assertNotContains(response, 'Atlas depends on Search.')
