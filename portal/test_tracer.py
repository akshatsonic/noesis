from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from portal.ingestion import SourceItem, example_item, graph_search, ingest, vector_search
from portal.models import (Evidence, EvidenceVector, Membership, OntologyVersion,
                           SourceClaim, Tenant)
from portal.ontology import EX, TEMPLATE


class TracerTests(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(name='Acme', slug='acme')
        self.user = get_user_model().objects.create_user('alice', password='safe password 123')
        Membership.objects.create(tenant=self.tenant, user=self.user)
        self.client.force_login(self.user)

    def ontology_url(self):
        return reverse('ontology', args=[self.tenant.slug])

    def select_template(self):
        response = self.client.post(self.ontology_url(), {'mode': 'template', 'name': 'Product vocabulary'})
        self.assertRedirects(response, self.ontology_url())
        return OntologyVersion.objects.get(tenant=self.tenant, active=True)

    def test_template_extension_and_effective_vocabulary(self):
        first = self.select_template()
        self.assertContains(self.client.get(self.ontology_url()), 'A product component.')
        extension = '''@prefix ex: <https://noesis.example/ontology#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
ex:Release a owl:Class ; rdfs:label "Release" ; rdfs:comment "A shipped version." .'''
        self.client.post(self.ontology_url(), {'mode': 'extend', 'name': 'Extended', 'rdf_text': extension})
        first.refresh_from_db()
        self.assertFalse(first.active)
        page = self.client.get(self.ontology_url())
        self.assertContains(page, 'Active revision 2')
        self.assertContains(page, 'A shipped version.')
        self.assertContains(page, 'Object property: dependsOn')
        self.assertContains(page, 'Datatype property: name')

    def test_upload_rdfxml_and_reject_imports_and_unsupported_constructs(self):
        xml = b'''<?xml version="1.0"?><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:owl="http://www.w3.org/2002/07/owl#" xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"><owl:Class rdf:about="https://example.com/Thing"><rdfs:label>Thing</rdfs:label><rdfs:comment>A thing.</rdfs:comment></owl:Class></rdf:RDF>'''
        response = self.client.post(self.ontology_url(), {'mode': 'upload', 'name': 'Uploaded',
            'owl_file': SimpleUploadedFile('thing.owl', xml)})
        self.assertRedirects(response, self.ontology_url())
        self.assertContains(self.client.get(self.ontology_url()), 'A thing.')
        bad = TEMPLATE + '<https://example.com/schema> <http://www.w3.org/2002/07/owl#imports> <https://example.com/missing> .'
        page = self.client.post(self.ontology_url(), {'mode': 'scratch', 'name': 'Bad', 'rdf_text': bad})
        self.assertContains(page, 'Invalid import')
        unsupported = TEMPLATE + 'ex:Product <http://www.w3.org/2000/01/rdf-schema#subClassOf> ex:Component .'
        page = self.client.post(self.ontology_url(), {'mode': 'scratch', 'name': 'Bad', 'rdf_text': unsupported})
        self.assertContains(page, 'Unsupported OWL construct')
        undeclared = TEMPLATE + 'ex:Unknown rdfs:label "Hidden" .'
        page = self.client.post(self.ontology_url(), {'mode': 'scratch', 'name': 'Bad', 'rdf_text': undeclared})
        self.assertContains(page, 'Annotation on undeclared class or property')
        self.assertEqual(OntologyVersion.objects.filter(tenant=self.tenant).count(), 1)

    def test_ontology_and_source_routes_are_tenant_isolated(self):
        self.select_template()
        item = ingest(self.tenant, OntologyVersion.objects.get(active=True),
                      example_item('http://testserver/t/acme/example/source/'))
        other = Tenant.objects.create(name='Other', slug='other')
        outsider = get_user_model().objects.create_user('outsider', password='safe password 123')
        Membership.objects.create(tenant=other, user=outsider)
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(self.ontology_url()).status_code, 404)
        self.assertEqual(self.client.post(reverse('index_example', args=['acme'])).status_code, 404)
        self.assertEqual(self.client.get(reverse('source_revision', args=['acme', item.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('example_source', args=['acme'])).status_code, 404)
        self.assertEqual(list(graph_search(other, str(EX.dependsOn))), [])
        self.assertEqual(vector_search(other, 'Search'), [])

    def test_example_ingests_evidence_graph_vectors_and_is_idempotent(self):
        ontology = self.select_template()
        url = reverse('index_example', args=['acme'])
        first = self.client.post(url)
        self.assertEqual(first.status_code, 302)
        self.client.post(url)
        self.assertEqual(SourceClaim.objects.count(), 3)
        self.assertEqual(Evidence.objects.count(), 4)
        self.assertEqual(EvidenceVector.objects.count(), 4)
        claim = graph_search(self.tenant, str(EX.dependsOn)).get()
        self.assertEqual(claim.ontology_version, ontology)
        self.assertEqual(claim.source_revision.source_id, 'example:atlas')
        self.assertEqual(claim.source_revision.revision, '1')
        self.assertEqual(claim.source_revision.canonical_url, 'http://testserver/t/acme/example/source/')
        self.assertEqual(claim.evidence.anchor, 'http://testserver/t/acme/example/source/#L3')
        self.assertEqual(claim.evidence.text, 'dependsOn: Search')
        self.assertEqual(vector_search(self.tenant, 'dependsOn Search')[0][1], claim.evidence)
        page = self.client.get(first['Location'])
        self.assertContains(page, 'Source claims and RDF relationships')
        self.assertContains(page, 'Owner: Product team')
        self.assertContains(page, '#L3')
        self.assertContains(self.client.get(reverse('example_source', args=['acme'])),
                            '<li id="L3"><code>dependsOn: Search</code></li>', html=True)

    def test_index_requires_active_ontology(self):
        response = self.client.post(reverse('index_example', args=['acme']))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(SourceClaim.objects.count(), 0)

    def test_new_source_revision_replaces_derived_results(self):
        ontology = self.select_template()
        old = ingest(self.tenant, ontology,
                     example_item('http://testserver/t/acme/example/source/'))
        changed = SourceItem('example:atlas', '2', 'Atlas product note',
                             'Product: Atlas\nname: Atlas 2', 'https://example.com/notes/atlas')
        new = ingest(self.tenant, ontology, changed)
        self.assertNotEqual(old.pk, new.pk)
        self.assertEqual(SourceClaim.objects.filter(source_revision=old).count(), 0)
        self.assertEqual(EvidenceVector.objects.count(), 2)
        self.assertEqual(list(graph_search(self.tenant, str(EX.dependsOn))), [])
        self.assertEqual(SourceClaim.objects.filter(source_revision=new).count(), 2)
