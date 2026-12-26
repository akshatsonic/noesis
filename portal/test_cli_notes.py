from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase

from .graph import GraphStore, VECTOR_DIMENSION
from .models import OntologyVersion, SourceRevision, Tenant
from .ontology import TEMPLATE


class CliNoteTests(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(name='CLI team', slug='cli-team')
        OntologyVersion.objects.create(tenant=self.tenant, number=1, name='Products',
            source='template', rdf_text=TEMPLATE, active=True)
        self.embed = patch('portal.ingestion.embed', return_value=[1.0] + [0.0] * (VECTOR_DIMENSION - 1))
        self.embed.start()
        self.addCleanup(self.embed.stop)

    def note(self, text, **options):
        call_command('ingest_text', self.tenant.slug, text=text, stdout=StringIO(), **options)

    def test_separate_default_notes_do_not_replace_each_other(self):
        self.note('Atlas exposes Search.')
        self.note('Atlas is a service.')
        notes = list(SourceRevision.objects.filter(tenant=self.tenant))
        self.assertEqual(len({note.source_id for note in notes}), 2)
        for note in notes:
            self.assertEqual(GraphStore().current_revision(self.tenant, note.source_id), note.revision)
        self.note('Atlas is a service.')
        self.assertEqual(SourceRevision.objects.filter(tenant=self.tenant).count(), 2)

    def test_explicit_append_keeps_context_in_the_active_revision(self):
        self.note('Atlas exposes Search.', source_id='cli:atlas')
        self.note('Atlas is a service.', source_id='cli:atlas', append=True)
        revision = GraphStore().current_revision(self.tenant, 'cli:atlas')
        note = SourceRevision.objects.get(tenant=self.tenant, source_id='cli:atlas', revision=revision)
        self.assertEqual(note.content, 'Atlas exposes Search.\nAtlas is a service.')
