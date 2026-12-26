from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .dependency_models import ExtractionRun, MappingDependency, ReconsiderationJob
from .evidence_models import EvidencePolicy
from .models import Membership, OntologyVersion, SourceRevision, Tenant
from .ontology import EX, TEMPLATE


class LifecyclePortalTests(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(name='Lifecycle', slug='lifecycle')
        self.user = get_user_model().objects.create_user('lifecycle-user')
        Membership.objects.create(tenant=self.tenant, user=self.user)
        self.client.force_login(self.user)
        self.ontology = OntologyVersion.objects.create(
            tenant=self.tenant, number=1, name='Products', source='template',
            rdf_text=TEMPLATE, active=True,
        )
        self.source = SourceRevision.objects.create(
            tenant=self.tenant, source_id='cli:lifecycle', revision='a' * 64,
            title='Lifecycle note', canonical_url='https://noesis.example/lifecycle',
            connector_key='cli', source_key='lifecycle', content='Product: Atlas', metadata={}, attachments=[],
            ontology_version=self.ontology,
        )
        self.run = ExtractionRun.objects.create(
            tenant=self.tenant, source_revision=self.source,
            ontology_version=self.ontology, chunk_key='1', chunk_hash='b' * 64,
            chunk_text='Product: Atlas', chunk_anchor=self.source.canonical_url + '#L1',
            status='unresolved', reason='missing_context', model='local-model',
            provider='ollama', model_version='v1', extractor_version='extractor-v2',
            prompt_version='prompt-v3', context_fingerprint='c' * 64,
        )

    def test_tenant_policy_screen_saves_retention_controls_and_lists_lineage(self):
        response = self.client.post(reverse('lifecycle', args=[self.tenant.slug]), {
            'keep_source_snapshots': 'on', 'retention_days': '30',
        })
        self.assertEqual(response.status_code, 302)
        policy = EvidencePolicy.objects.get(tenant=self.tenant)
        self.assertTrue(policy.keep_source_snapshots)
        self.assertEqual(policy.retention_days, 30)
        response = self.client.get(reverse('lifecycle', args=[self.tenant.slug]))
        self.assertContains(response, 'missing_context')
        self.assertContains(response, reverse('source_lineage', args=[self.tenant.slug, self.source.pk]))

    def test_lineage_screen_shows_run_configuration_and_dependencies(self):
        MappingDependency.objects.create(
            tenant=self.tenant, run=self.run, kind='entity_name',
            target_key='atlas', snapshot={'mention_iris': ['urn:atlas']},
        )
        response = self.client.get(reverse('source_lineage', args=[self.tenant.slug, self.source.pk]))
        self.assertContains(response, 'extractor-v2')
        self.assertContains(response, 'prompt-v3')
        self.assertContains(response, 'missing_context')
        self.assertContains(response, 'entity_name')

    def test_ontology_preview_shows_structured_impact_and_does_not_activate(self):
        proposed = TEMPLATE.replace('ex:dependsOn a owl:ObjectProperty', 'ex:needs a owl:ObjectProperty')
        with patch('portal.impact.GraphStore.all_claims', return_value=[]):
            response = self.client.post(reverse('ontology_impact', args=[self.tenant.slug]), {'rdf_text': proposed})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Full validation and rebuild')
        self.assertContains(response, 'Current structured claims affected: 0')
        self.assertContains(response, 'extraction runs whose context changes: 1')
        self.assertTrue(OntologyVersion.objects.get(pk=self.ontology.pk).active)
        self.assertEqual(OntologyVersion.objects.filter(tenant=self.tenant).count(), 1)

    def test_ontology_preview_rejects_invalid_rdf_without_changing_active_version(self):
        response = self.client.post(reverse('ontology_impact', args=[self.tenant.slug]), {'rdf_text': 'not turtle ['})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'rdf_text')
        self.assertTrue(OntologyVersion.objects.get(pk=self.ontology.pk).active)

    def test_lifecycle_routes_are_tenant_scoped(self):
        outsider_tenant = Tenant.objects.create(name='Other lifecycle', slug='other-lifecycle')
        outsider = get_user_model().objects.create_user('lifecycle-outsider')
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(reverse('lifecycle', args=[self.tenant.slug])).status_code, 404)
        self.assertEqual(self.client.get(reverse('ontology_impact', args=[self.tenant.slug])).status_code, 404)
        self.assertEqual(self.client.get(reverse('source_lineage', args=[self.tenant.slug, self.source.pk])).status_code, 404)
        self.assertEqual(EvidencePolicy.objects.filter(tenant=outsider_tenant).count(), 0)

    def test_job_retry_action_is_tenant_scoped_and_posts_only(self):
        job = ReconsiderationJob.objects.create(
            tenant=self.tenant, run=self.run, trigger_key='d' * 64,
            trigger_kind='entity_changed', status='failed', attempts=1,
        )
        url = reverse('run_reconsideration', args=[self.tenant.slug, job.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.force_login(get_user_model().objects.create_user('job-outsider'))
        self.assertEqual(self.client.post(url).status_code, 404)
