from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .graph import ClaimView, EvidenceView, OntologyView, RDFStatement, SourceView
from .models import Membership, ReviewDecision, Tenant
from .governance import effective_claims


def claim(source='one', obj='urn:service:Search'):
    return ClaimView(RDFStatement('urn:service:Atlas', 'urn:dependsOn', obj, False),
                     EvidenceView(1, 'Atlas depends on Search', 'https://example.com/#L1', True),
                     OntologyView(1), SourceView(source, '1', 'https://example.com/'))


class KnowledgeReviewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('reviewer', password='password')
        self.tenant = Tenant.objects.create(name='Team', slug='team')
        Membership.objects.create(user=self.user, tenant=self.tenant)
        self.client.force_login(self.user)
        self.url = reverse('review_action', args=['team'])

    @patch('portal.review_views.tenant_claims')
    def test_reject_survives_revision_and_keeps_independent_support(self, claims):
        original = claim()
        claims.return_value = [original, claim('two')]
        response = self.client.post(self.url, {'kind': 'reject', 'statement_key': original.statement.key,
                                             'source_id': 'one', 'reason': 'Incorrect dependency'})
        self.assertEqual(response.status_code, 302)
        changed = ClaimView(original.statement, original.evidence, original.ontology_version,
                            SourceView('one', '2', 'https://example.com/'))
        effective = effective_claims(self.tenant, [changed, claim('two')])
        self.assertEqual([c.source_revision.source_id for c in effective], ['two'])
        self.assertEqual(ReviewDecision.objects.get().reason, 'Incorrect dependency')

    @patch('portal.review_views.tenant_claims')
    def test_suppression_removes_all_support_from_effective_view(self, claims):
        original = claim()
        claims.return_value = [original, claim('two')]
        response = self.client.post(self.url, {'kind': 'suppress', 'statement_key': original.statement.key,
                                             'source_id': 'one', 'reason': 'Invalid relationship'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(effective_claims(self.tenant, claims.return_value), [])

    @patch('portal.review_views.tenant_claims')
    def test_conflicts_require_rule_and_retain_alternative_for_inspection(self, claims):
        claims.return_value = [claim(), claim('two', 'urn:service:Other')]
        self.client.post(self.url, {'kind': 'conflict_policy', 'predicate': 'urn:dependsOn', 'reason': 'One dependency expected'})
        self.assertEqual(effective_claims(self.tenant, claims.return_value), [])
        response = self.client.post(self.url, {'kind': 'priority', 'source_id': 'two',
                                             'priority': '5', 'reason': 'Verified source'})
        self.assertEqual(response.status_code, 302)
        effective = effective_claims(self.tenant, claims.return_value)
        self.assertEqual([(c.source_revision.source_id, c.status) for c in effective], [('two', 'preferred')])
        page = self.client.get(reverse('review_queue', args=['team']))
        self.assertContains(page, 'conflicting')
        self.assertContains(page, 'Verified source')

    @patch('portal.review_views.tenant_claims')
    def test_entity_decision_updates_effective_reference_and_can_be_reversed(self, claims):
        claims.return_value = [claim(), claim('two', 'urn:other:Search')]
        data = {'kind': 'link', 'subject': 'urn:service:Search', 'object': 'urn:other:Search',
                'reason': 'Same service'}
        self.assertEqual(self.client.post(self.url, data).status_code, 302)
        self.assertEqual(len({c.statement.object for c in effective_claims(self.tenant, claims.return_value)}), 1)
        self.client.post(self.url, {'kind': 'conflict_policy', 'predicate': 'urn:dependsOn', 'reason': 'Single value'})
        data.update(kind='separate', reason='Different service')
        self.assertEqual(self.client.post(self.url, data).status_code, 302)
        self.assertEqual(effective_claims(self.tenant, claims.return_value), [])

    @patch('portal.review_views.tenant_claims')
    def test_reviewed_identity_is_stable_without_rewriting_raw_claims(self, claims):
        from .entity_models import EntityMention, EntityResolutionEvent

        claims.return_value = [claim(), claim('two', 'urn:other:Search')]
        keys = [source_claim.statement.key for source_claim in claims.return_value]
        data = {'kind': 'link', 'subject': 'urn:service:Search', 'object': 'urn:other:Search',
                'reason': 'Independent source evidence identifies the same service'}
        self.assertEqual(self.client.post(self.url, data).status_code, 302)
        linked = effective_claims(self.tenant, claims.return_value)
        canonical = {source_claim.statement.object for source_claim in linked}
        self.assertEqual(len(canonical), 1)
        self.assertIn('/canonical/', next(iter(canonical)))
        self.assertEqual([source_claim.statement.key for source_claim in claims.return_value], keys)
        self.assertEqual(EntityResolutionEvent.objects.filter(tenant=self.tenant).count(), 1)
        self.assertEqual(len(set(EntityMention.objects.filter(tenant=self.tenant,
            iri__in=[data['subject'], data['object']]).values_list('canonical_entity_id', flat=True))), 1)
        data.update(kind='separate', reason='Later evidence distinguishes the services')
        self.assertEqual(self.client.post(self.url, data).status_code, 302)
        self.assertEqual({source_claim.statement.object for source_claim in
            effective_claims(self.tenant, claims.return_value)}, {'urn:service:Search', 'urn:other:Search'})
        data.update(kind='link', reason='Reviewed again against authoritative source IDs')
        self.assertEqual(self.client.post(self.url, data).status_code, 302)
        self.assertEqual({source_claim.statement.object for source_claim in
            effective_claims(self.tenant, claims.return_value)}, canonical)

    def test_other_tenant_and_missing_reason_cannot_write_decisions(self):
        Tenant.objects.create(name='Other', slug='other')
        response = self.client.post(reverse('review_action', args=['other']), {'kind': 'priority', 'reason': 'x'})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.client.post(self.url, {'kind': 'priority'}).status_code, 400)
        self.assertFalse(ReviewDecision.objects.exists())

    @patch('portal.ingestion.embed')
    def test_same_name_github_references_require_review_before_linking(self, embed):
        from .graph import GraphStore, VECTOR_DIMENSION
        from .ingestion import ingest
        from .connectors.api import SourceItem
        from .models import OntologyVersion
        from .ontology import TEMPLATE

        embed.return_value = [1.0] + [0.0] * (VECTOR_DIMENSION - 1)
        ontology = OntologyVersion.objects.create(tenant=self.tenant, number=1, name='Products',
                                                  source='template', rdf_text=TEMPLATE, active=True)
        for path in ('one.txt', 'two.txt'):
            ingest(self.tenant, ontology, SourceItem(
                source_id=f'github:owner/repo:main:{path}', revision='commit1', title=path,
                content='dependsOn: Search', canonical_url=f'https://github.com/owner/repo/blob/commit1/{path}',
            ), connector_key='github', source_key='owner/repo:main')
        claims = GraphStore().all_claims(self.tenant)
        references = sorted({c.statement.object for c in claims})
        self.assertEqual(len(references), 2)
        page = self.client.get(reverse('review_queue', args=['team']))
        self.assertContains(page, 'Suggestions share a local name')
        self.assertContains(page, references[0])
        self.assertContains(page, references[1])
        response = self.client.post(self.url, {'kind': 'link', 'subject': references[0],
                                              'object': references[1], 'reason': 'Verified same service'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len({c.statement.object for c in effective_claims(self.tenant, claims)}), 1)

    @patch('portal.review_views.tenant_claims')
    def test_suppression_covers_linked_references_and_survives_missing_original(self, claims):
        original, alternate = claim(), claim('two', 'urn:other:Search')
        claims.return_value = [original, alternate]
        self.client.post(self.url, {'kind': 'link', 'subject': original.statement.object,
                                   'object': alternate.statement.object, 'reason': 'Verified alias'})
        self.client.post(self.url, {'kind': 'suppress', 'statement_key': original.statement.key,
                                   'source_id': 'one', 'reason': 'Invalid across all sources'})
        self.assertEqual(effective_claims(self.tenant, [alternate]), [])
