import json
import os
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
        self.tenant = Tenant.objects.create(name='Mapping team', slug='mapping-team', mapping_confidence_threshold=1)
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

    def extraction_response(self, claim):
        class Response:
            def __init__(self, value):
                self.value = value
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self, limit):
                return json.dumps(self.value).encode()
        claims = claim if isinstance(claim, list) else [claim]
        return [Response({'model_info': {'general.architecture': 'gemma2'}}),
                Response({'message': {'content': json.dumps({'claims': claims})}})]

    def sentence_claim(self):
        return {'subject': 'Atlas', 'predicate': str(EX.dependsOn), 'object': 'Search',
                'object_is_literal': False, 'evidence': 'Atlas depends on Search.',
                'start': 0, 'end': 24, 'confidence': .9}

    def test_model_sentence_extraction_proposes_but_does_not_publish(self):
        self.proposal.delete()
        with patch('portal.extraction.urllib.request.build_opener') as build:
            build.return_value.open.side_effect = self.extraction_response(self.sentence_claim())
            response = self.client.post(reverse('extract_source', args=[self.tenant.slug, self.source.pk]))
        self.assertEqual(response.status_code, 302)
        queue = self.client.get(reverse('mapping_queue', args=[self.tenant.slug]))
        self.assertContains(queue, 'Atlas depends on Search.')
        self.assertContains(queue, 'pending')
        self.assertEqual(GraphStore().all_claims(self.tenant), [])

    def test_explicit_dependency_does_not_publish_reverse_model_claim(self):
        self.proposal.delete()
        forward = {**self.sentence_claim(), 'confidence': 1.0}
        reverse_claim = {**forward, 'subject': 'Search', 'object': 'Atlas'}
        with patch('portal.extraction.urllib.request.build_opener') as build:
            build.return_value.open.side_effect = self.extraction_response([forward, reverse_claim])
            response = self.client.post(reverse('extract_source', args=[self.tenant.slug, self.source.pk]))
        self.assertEqual(response.status_code, 302)
        claims = GraphStore().all_claims(self.tenant)
        self.assertEqual(len(claims), 1)
        self.assertTrue(claims[0].statement.object.endswith('/search'))

    def test_threshold_publishes_high_confidence_and_leaves_lower_for_review(self):
        self.proposal.delete()
        self.tenant.mapping_confidence_threshold = .9
        self.tenant.save()
        claim = self.sentence_claim()
        with patch('portal.extraction.urllib.request.build_opener') as build:
            build.return_value.open.side_effect = self.extraction_response(claim)
            response = self.client.post(reverse('extract_source', args=[self.tenant.slug, self.source.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(GraphStore().all_claims(self.tenant)), 1)
        queue = self.client.get(reverse('mapping_queue', args=[self.tenant.slug]))
        self.assertContains(queue, 'Auto-approved')
        source = ingest(self.tenant, self.ontology, SourceItem('uncertain', '1', 'Uncertain',
            self.item.content, 'https://example.com/uncertain'))
        with patch('portal.extraction.urllib.request.build_opener') as build:
            build.return_value.open.side_effect = self.extraction_response({**claim, 'confidence': .89})
            response = self.client.post(reverse('extract_source', args=[self.tenant.slug, source.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(GraphStore().all_claims(self.tenant)), 1)
        self.assertContains(self.client.get(reverse('mapping_queue', args=[self.tenant.slug])), 'pending')

    def test_policy_change_processes_pending_but_preserves_human_rejection(self):
        queue_url = reverse('mapping_queue', args=[self.tenant.slug])
        response = self.client.post(queue_url, {'threshold': '.9'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(GraphStore().all_claims(self.tenant)), 1)
        self.assertContains(self.client.get(queue_url), 'Auto-approved')
        self.client.force_login(get_user_model().objects.create_user('policy-outsider'))
        self.assertEqual(self.client.post(queue_url, {'threshold': '0'}).status_code, 404)

    def test_policy_retry_does_not_restore_rejected_mapping(self):
        self.client.post(self.url, {'action': 'reject', 'reason': 'Incorrect interpretation'})
        response = self.client.post(reverse('mapping_queue', args=[self.tenant.slug]), {'threshold': '0'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(GraphStore().all_claims(self.tenant), [])
        self.assertContains(self.client.get(reverse('mapping_queue', args=[self.tenant.slug])), 'rejected')

    def test_source_citation_page_has_line_anchor_and_requires_tenant_access(self):
        url = reverse('source_original', args=[self.tenant.slug, self.source.pk])
        response = self.client.get(url)
        self.assertContains(response, 'id="L1"')
        self.assertContains(response, 'Atlas depends on Search.')
        self.client.force_login(get_user_model().objects.create_user('source-outsider'))
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_extraction_receives_document_context_but_keeps_per_chunk_evidence(self):
        content = 'Atlas depends on Search.\nAtlas is a Product.'
        source = ingest(self.tenant, self.ontology, SourceItem('context', '1', 'Context',
            content, 'https://example.com/context'))
        type_claim = {**self.sentence_claim(), 'predicate':
            'http://www.w3.org/1999/02/22-rdf-syntax-ns#type', 'object': str(EX.Product),
            'evidence': 'Atlas is a Product.', 'end': 19}
        with patch('portal.extraction.urllib.request.build_opener') as build:
            build.return_value.open.side_effect = (self.extraction_response(self.sentence_claim())
                + self.extraction_response(type_claim))
            response = self.client.post(reverse('extract_source', args=[self.tenant.slug, source.pk]))
        self.assertEqual(response.status_code, 302)
        payloads = [json.loads(call.args[0].data) for call in build.return_value.open.call_args_list
                    if call.args[0].full_url.endswith('/api/chat')]
        contexts = [json.loads(payload['messages'][-1]['content']) for payload in payloads]
        self.assertEqual([context['document_context'] for context in contexts], [content, content])
        self.assertEqual([context['source'] for context in contexts], content.splitlines())

    def test_model_unknown_predicate_cannot_create_a_proposal(self):
        self.proposal.delete()
        claim = {**self.sentence_claim(), 'predicate': 'https://example.com/invented'}
        with patch('portal.extraction.urllib.request.build_opener') as build:
            build.return_value.open.side_effect = self.extraction_response(claim)
            response = self.client.post(reverse('extract_source', args=[self.tenant.slug, self.source.pk]))
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, 'not allowed by the ontology', status_code=400)
        self.assertEqual(GraphStore().all_claims(self.tenant), [])

    def test_exact_unique_quote_repairs_model_offsets_before_review(self):
        self.proposal.delete()
        claim = {**self.sentence_claim(), 'start': 1, 'end': 99}
        with patch('portal.extraction.urllib.request.build_opener') as build:
            build.return_value.open.side_effect = self.extraction_response(claim)
            response = self.client.post(reverse('extract_source', args=[self.tenant.slug, self.source.pk]))
        self.assertEqual(response.status_code, 302)
        queue = self.client.get(reverse('mapping_queue', args=[self.tenant.slug]))
        self.assertContains(queue, 'characters 0–24')
        self.assertContains(queue, 'Atlas depends on Search.')
        self.assertEqual(GraphStore().all_claims(self.tenant), [])

    def test_model_invented_evidence_cannot_create_a_proposal(self):
        self.proposal.delete()
        claim = {**self.sentence_claim(), 'evidence': 'Atlas never depends on Search.'}
        with patch('portal.extraction.urllib.request.build_opener') as build:
            build.return_value.open.side_effect = self.extraction_response(claim)
            response = self.client.post(reverse('extract_source', args=[self.tenant.slug, self.source.pk]))
        self.assertContains(response, 'exactly match', status_code=400)
        self.assertEqual(GraphStore().all_claims(self.tenant), [])

    def test_model_added_final_period_keeps_original_source_evidence(self):
        self.proposal.delete()
        source = ingest(self.tenant, self.ontology, SourceItem('no-period', '1', 'No period',
            'Atlas depends on Search\n', 'https://example.com/no-period'))
        with patch('portal.extraction.urllib.request.build_opener') as build:
            build.return_value.open.side_effect = self.extraction_response(self.sentence_claim())
            response = self.client.post(reverse('extract_source', args=[self.tenant.slug, source.pk]))
        self.assertEqual(response.status_code, 302)
        queue = self.client.get(reverse('mapping_queue', args=[self.tenant.slug]))
        self.assertContains(queue, '<blockquote>Atlas depends on Search</blockquote>', html=True)
        self.assertContains(queue, 'characters 0–23')

    def test_repeated_quote_with_wrong_offsets_is_not_guessed(self):
        self.proposal.delete()
        source = ingest(self.tenant, self.ontology, SourceItem('repeated', '1', 'Repeated quote',
            'Atlas depends on Search. Atlas depends on Search.', 'https://example.com/repeated'))
        claim = {**self.sentence_claim(), 'start': 1, 'end': 99}
        with patch('portal.extraction.urllib.request.build_opener') as build:
            build.return_value.open.side_effect = self.extraction_response(claim)
            response = self.client.post(reverse('extract_source', args=[self.tenant.slug, source.pk]))
        self.assertContains(response, 'occurs more than once', status_code=400)
        self.assertContains(self.client.get(reverse('mapping_queue', args=[self.tenant.slug])), 'No proposals.')

    def test_remote_extraction_requires_approval_before_sending_source(self):
        with patch.dict(os.environ, {'NOESIS_EXTRACTION_PROVIDER': 'openai',
            'NOESIS_EXTRACTION_MODEL': 'example-model', 'NOESIS_EXTRACTION_API_KEY': 'test-key',
            'NOESIS_EXTRACTION_BASE_URL': 'https://example.com/v1'}), self.settings(
                NOESIS_PROCESSING_DESTINATIONS={'language': ('Remote extraction', 'https://example.com/v1/chat/completions')}):
            with patch('portal.extraction.urllib.request.build_opener') as build:
                response = self.client.post(reverse('extract_source', args=[self.tenant.slug, self.source.pk]))
        self.assertContains(response, 'not approved', status_code=400)
        build.assert_not_called()
