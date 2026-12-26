from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .evidence_models import EvidencePolicy, EvidenceSnapshot, SourceChunk, SourceLifecycleEvent, SourceState
from .graph import GraphStore, VECTOR_DIMENSION
from .models import MappingProposal, Membership, OntologyVersion, SourceRevision, Tenant
from .ontology import EX, TEMPLATE


class EvidenceLifecycleTests(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(name='Evidence team', slug='evidence-team', mapping_confidence_threshold=1)
        self.user = get_user_model().objects.create_user('evidence-reviewer')
        Membership.objects.create(tenant=self.tenant, user=self.user)
        self.client.force_login(self.user)
        OntologyVersion.objects.create(tenant=self.tenant, number=1, name='Products',
            source='template', rdf_text=TEMPLATE, active=True)
        self.embed = patch('portal.ingestion.embed', return_value=[1.0] + [0.] * (VECTOR_DIMENSION - 1))
        self.embedder = self.embed.start()
        self.addCleanup(self.embed.stop)

    def ingest_note(self, text, **options):
        call_command('ingest_text', self.tenant.slug, source_id='cli:evidence', text=text,
            stdout=StringIO(), **options)
        return SourceState.objects.get(tenant=self.tenant, source_id='cli:evidence').current_revision

    def test_changed_note_embeds_only_changed_chunk_and_same_revision_is_noop(self):
        self.ingest_note('Product: Atlas\ndependsOn: Search\nOwner: Platform')
        self.assertEqual(self.embedder.call_count, 3)
        self.embedder.reset_mock()
        current = self.ingest_note('Product: Atlas\ndependsOn: Search\nOwner: Infrastructure')
        self.assertEqual(self.embedder.call_count, 1)
        event = SourceLifecycleEvent.objects.filter(tenant=self.tenant, kind='indexed').latest('pk')
        self.assertEqual(event.details['reused_embeddings'], 2)
        self.assertEqual(event.details['changed_chunks'], ['3'])
        self.assertEqual(len(GraphStore().claims_for_revision(self.tenant, current.source_id, current.revision)), 2)
        self.embedder.reset_mock()
        self.ingest_note(current.content)
        self.embedder.assert_not_called()

    def test_unique_moved_chunk_reuses_embedding_and_retains_original_snapshot(self):
        EvidencePolicy.objects.create(tenant=self.tenant, keep_source_snapshots=True)
        old = self.ingest_note('Product: Atlas\ndependsOn: Search')
        self.embedder.reset_mock()
        current = self.ingest_note('Owner: Platform\nProduct: Atlas\ndependsOn: Search')
        self.assertEqual(self.embedder.call_count, 1)
        self.assertEqual(EvidenceSnapshot.objects.get(source_revision=old).content, 'Product: Atlas\ndependsOn: Search')
        claim = next(c for c in GraphStore().all_claims(self.tenant) if c.statement.predicate == str(EX.dependsOn))
        self.assertTrue(claim.evidence.anchor.endswith('#L3'))
        self.assertEqual(SourceChunk.objects.filter(source_revision=current).count(), 3)

    def test_reviewed_unchanged_mapping_survives_other_chunk_edit_without_model_call(self):
        old = self.ingest_note('Atlas depends on Search.\nUnrelated original note')
        statement = {'subject': f'urn:atlas', 'predicate': str(EX.dependsOn), 'object': 'urn:search',
            'object_is_literal': False}
        proposal = MappingProposal.objects.create(tenant=self.tenant, source_revision=old,
            ontology_version=old.ontology_version, fingerprint='f' * 64, statement_data=statement,
            evidence='Atlas depends on Search.', anchor=old.canonical_url+'#L1', chunk_key='1',
            start=0, end=24, line_number=1, confidence=.8)
        self.assertEqual(self.client.post(reverse('mapping_action', args=[self.tenant.slug, proposal.pk]),
            {'action': 'approve', 'reason': 'Verified source'}).status_code, 302)
        self.embedder.reset_mock()
        with patch('portal.extraction.urllib.request.build_opener') as transport:
            current = self.ingest_note('Atlas depends on Search.\nUnrelated updated note')
        transport.assert_not_called()
        self.assertEqual(self.embedder.call_count, 1)
        claims = GraphStore().claims_for_revision(self.tenant, current.source_id, current.revision)
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0].evidence.text, 'Atlas depends on Search.')
        self.assertEqual(MappingProposal.objects.get(source_revision=current).status, 'approved')

    def test_delete_command_removes_snapshots_quotes_and_vectors_only_for_target_tenant(self):
        EvidencePolicy.objects.create(tenant=self.tenant, keep_source_snapshots=True)
        source = self.ingest_note('Product: Atlas\ndependsOn: Search')
        other = Tenant.objects.create(name='Other evidence team', slug='other-evidence-team')
        ontology = OntologyVersion.objects.create(tenant=other, number=1, name='Other ontology',
            source='template', rdf_text=TEMPLATE, active=True)
        call_command('ingest_text', other.slug, source_id='cli:evidence', text='Product: Atlas', stdout=StringIO())
        call_command('delete_source', self.tenant.slug, 'cli:evidence', stdout=StringIO())
        source.refresh_from_db()
        self.assertTrue(source.deleted)
        self.assertEqual(source.content, '')
        self.assertFalse(SourceChunk.objects.filter(source_revision=source).exists())
        self.assertFalse(EvidenceSnapshot.objects.filter(source_revision=source).exists())
        self.assertEqual(GraphStore().count(self.tenant, 'Evidence'), 0)
        self.assertEqual(GraphStore().all_claims(self.tenant), [])
        self.assertEqual(len(GraphStore().all_claims(other)), 1)
        self.assertEqual(self.client.get(reverse('source_original', args=[self.tenant.slug, source.pk])).status_code, 404)

    def test_retention_command_previews_and_applies_tenant_policy(self):
        EvidencePolicy.objects.create(tenant=self.tenant, retention_days=1)
        self.ingest_note('Product: Atlas')
        SourceState.objects.filter(tenant=self.tenant).update(updated_at=timezone.now() - timedelta(days=2))
        output = StringIO()
        call_command('expire_evidence', self.tenant.slug, stdout=output)
        self.assertIn('Would expire 1 source(s).', output.getvalue())
        self.assertEqual(len(GraphStore().all_claims(self.tenant)), 1)
        call_command('expire_evidence', self.tenant.slug, apply=True, stdout=StringIO())
        self.assertEqual(GraphStore().all_claims(self.tenant), [])
        self.assertTrue(SourceState.objects.get(tenant=self.tenant).deleted)

    def test_source_deletion_action_requires_reason_and_tenant_access(self):
        source = self.ingest_note('Product: Atlas')
        url = reverse('delete_evidence_source', args=[self.tenant.slug, source.pk])
        self.assertEqual(self.client.post(url, {}).status_code, 400)
        self.client.force_login(get_user_model().objects.create_user('evidence-outsider'))
        self.assertEqual(self.client.post(url, {'reason': 'Not allowed'}).status_code, 404)
        self.assertEqual(len(GraphStore().all_claims(self.tenant)), 1)
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(url, {'reason': 'Remove obsolete note'}).status_code, 302)
        self.assertEqual(GraphStore().all_claims(self.tenant), [])

    def test_retention_expires_historical_revision_without_touching_current_support(self):
        EvidencePolicy.objects.create(tenant=self.tenant, retention_days=1, keep_source_snapshots=True)
        old = self.ingest_note('Product: Atlas\ndependsOn: Search')
        current = self.ingest_note('Product: Atlas\ndependsOn: Storage')
        SourceChunk.objects.filter(source_revision=old).update(created_at=timezone.now() - timedelta(days=2))
        call_command('expire_evidence', self.tenant.slug, apply=True, stdout=StringIO())
        old.refresh_from_db()
        current.refresh_from_db()
        self.assertTrue(old.deleted)
        self.assertEqual(old.content, '')
        self.assertFalse(current.deleted)
        self.assertEqual(current.content, 'Product: Atlas\ndependsOn: Storage')
        self.assertEqual(len(GraphStore().all_claims(self.tenant)), 2)
        self.assertEqual(SourceState.objects.get(tenant=self.tenant).current_revision_id, current.pk)
