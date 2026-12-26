"""Document parsing, upload, and tenant access at the portal boundary."""

from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from docx import Document
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from .document_ingestion import parse_document
from .evidence import delete_source
from .graph import GraphStore, VECTOR_DIMENSION
from .models import Membership, OntologyVersion, Tenant, UploadedDocument
from .ontology import TEMPLATE


class DocumentParsingTests(TestCase):
    def test_text_and_docx_keep_normalized_lines(self):
        text = parse_document('notes.md', b'Title\n\nService: Search\n')
        self.assertEqual(text.lines, ('Title', 'Service: Search'))
        document = Document()
        document.add_paragraph('Service: Search')
        data = BytesIO()
        document.save(data)
        self.assertEqual(parse_document('notes.docx', data.getvalue()).lines, ('Service: Search',))

    def test_pdf_text_has_page_context_and_scans_are_rejected(self):
        writer = PdfWriter()
        page = writer.add_blank_page(width=612, height=792)
        font = DictionaryObject({NameObject('/Type'): NameObject('/Font'),
                                 NameObject('/Subtype'): NameObject('/Type1'),
                                 NameObject('/BaseFont'): NameObject('/Helvetica')})
        page[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'):
            DictionaryObject({NameObject('/F1'): writer._add_object(font)})})
        stream = DecodedStreamObject()
        stream.set_data(b'BT /F1 12 Tf 72 720 Td (Service: Search) Tj ET')
        page[NameObject('/Contents')] = writer._add_object(stream)
        data = BytesIO()
        writer.write(data)
        parsed = parse_document('guide.pdf', data.getvalue())
        self.assertEqual(parsed.lines, ('Service: Search',))
        self.assertEqual(parsed.pages, (1,))
        blank = PdfWriter()
        blank.add_blank_page(width=612, height=792)
        scanned = BytesIO()
        blank.write(scanned)
        with self.assertRaisesRegex(ValueError, 'No selectable text'):
            parse_document('scan.pdf', scanned.getvalue())


class DocumentUploadTests(TestCase):
    def setUp(self):
        self.media = TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        self.settings_override = override_settings(MEDIA_ROOT=self.media.name)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        self.tenant = Tenant.objects.create(name='Docs team', slug='docs-team')
        self.other = Tenant.objects.create(name='Other', slug='other')
        self.user = get_user_model().objects.create_user(username='reader', password='secret-123')
        self.outsider = get_user_model().objects.create_user(username='outsider', password='secret-123')
        Membership.objects.create(tenant=self.tenant, user=self.user)
        Membership.objects.create(tenant=self.other, user=self.outsider)
        OntologyVersion.objects.create(tenant=self.tenant, number=1, name='Template',
                                       source='template', rdf_text=TEMPLATE, active=True)

    def test_member_uploads_any_source_and_outsider_cannot_read_it(self):
        self.client.force_login(self.user)
        with patch('portal.document_views.ingest') as ingest:
            response = self.client.post(reverse('document_upload', args=[self.tenant.slug]), {
                'file': SimpleUploadedFile('guide.txt', b'Service: Search', content_type='text/plain'),
                'source_label': 'Team wiki', 'source_url': 'https://example.org/guide',
            })
        document = UploadedDocument.objects.get(tenant=self.tenant)
        self.assertRedirects(response, reverse('document_detail', args=[self.tenant.slug, document.id]))
        self.assertEqual(document.status, 'ready')
        self.assertEqual(document.source_label, 'Team wiki')
        item = ingest.call_args.args[2]
        self.assertEqual(item.content, 'Service: Search')
        self.assertEqual(item.chunks[0].anchor, f'http://testserver/t/docs-team/documents/{document.id}/#L1')
        download = self.client.get(reverse('document_download', args=[self.tenant.slug, document.id]))
        self.assertEqual(download.status_code, 200)
        self.assertIn('guide.txt', download['Content-Disposition'])
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(reverse('document_detail', args=[self.tenant.slug, document.id])).status_code, 404)
        self.assertEqual(self.client.get(reverse('document_download', args=[self.tenant.slug, document.id])).status_code, 404)

    def test_upload_requires_active_ontology_and_rejects_scanned_pdf(self):
        self.client.force_login(self.user)
        OntologyVersion.objects.filter(tenant=self.tenant).update(active=False)
        response = self.client.post(reverse('document_upload', args=[self.tenant.slug]), {
            'file': SimpleUploadedFile('guide.txt', b'Service: Search'),
        })
        self.assertContains(response, 'Activate an ontology first')
        self.assertFalse(UploadedDocument.objects.exists())

    def test_connector_setup_is_not_exposed_in_document_pilot(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('connector_setup', args=[self.tenant.slug])).status_code, 404)

    def test_uploaded_document_reaches_graph_and_cited_search(self):
        self.client.force_login(self.user)
        vector = [1.0] + [0.0] * (VECTOR_DIMENSION - 1)
        with patch('portal.ingestion.embed', return_value=vector), patch('portal.mapping.generate_proposals') as mappings:
            response = self.client.post(reverse('document_upload', args=[self.tenant.slug]), {
                'file': SimpleUploadedFile('guide.txt', b'dependsOn: Search', content_type='text/plain'),
                'propose_mappings': 'on',
            })
        document = UploadedDocument.objects.get(tenant=self.tenant)
        self.assertEqual(document.status, 'ready')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(mappings.call_count, 1)
        claims = GraphStore().all_claims(self.tenant)
        self.assertTrue(any(claim.evidence.text == 'dependsOn: Search' for claim in claims))
        with patch('portal.search.vector_search', side_effect=RuntimeError('offline')):
            search = self.client.get(reverse('search', args=[self.tenant.slug]), {'q': 'Search'})
        self.assertContains(search, 'dependsOn: Search')
        self.assertContains(search, f'/documents/{document.id}/#L1')
        stored_file = document.file.path
        delete_source(self.tenant, document.source_id, reason='test deletion')
        document.refresh_from_db()
        self.assertEqual(document.status, 'deleted')
        self.assertFalse(Path(stored_file).exists())
        self.assertEqual(self.client.get(reverse('document_download', args=[self.tenant.slug, document.id])).status_code, 404)
