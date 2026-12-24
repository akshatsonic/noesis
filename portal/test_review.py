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

    def test_other_tenant_and_missing_reason_cannot_write_decisions(self):
        Tenant.objects.create(name='Other', slug='other')
        response = self.client.post(reverse('review_action', args=['other']), {'kind': 'priority', 'reason': 'x'})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.client.post(self.url, {'kind': 'priority'}).status_code, 400)
        self.assertFalse(ReviewDecision.objects.exists())
