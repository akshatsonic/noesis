import os
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from neo4j import GraphDatabase
from rdflib import BNode, Literal, URIRef
from rdflib.namespace import XSD

from portal.ingestion import SourceItem, example_item, graph_search, ingest, vector_search
from portal.graph import EvidenceRecord, GraphStore, RDFStatement, VECTOR_DIMENSION
from portal.models import DestinationApproval, Membership, OntologyVersion, Tenant
from portal.ontology import EX, TEMPLATE
from portal.processing import ProcessingNotApproved, send_source_content


def test_embedding(text, tenant):
    coordinates = [0.0] * VECTOR_DIMENSION
    coordinates[0 if 'search' in text.lower() else 1] = 1.0
    return coordinates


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

    def test_embedding_request_requires_exact_tenant_approval_before_transmission(self):
        with self.settings(NOESIS_PROCESSING_DESTINATIONS={
            'embedding': ('OpenAI embeddings', 'https://api.openai.com/v1/embeddings'),
        }), patch.dict(os.environ, {
            'NOESIS_EMBEDDING_PROVIDER': 'openai',
            'NOESIS_EMBEDDING_API_KEY': 'test-key',
            'NOESIS_EMBEDDING_DIMENSIONS': '3072',
        }, clear=False):
            with self.assertRaises(ProcessingNotApproved):
                from portal.ingestion import embed
                embed('private source text', self.tenant)

    def test_approved_embedding_response_uses_configured_model_and_dimensions(self):
        import json
        from portal.ingestion import embed

        url = 'https://api.openai.com/v1/embeddings'
        DestinationApproval.objects.create(tenant=self.tenant, kind='embedding',
                                           url=url, approved_by=self.user)
        class Response:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return json.dumps({'data': [{'embedding': [0.0] * 3072}]}).encode()

        with self.settings(NOESIS_PROCESSING_DESTINATIONS={
            'embedding': ('OpenAI embeddings', url),
        }), patch.dict(os.environ, {'NOESIS_EMBEDDING_PROVIDER': 'openai',
                                    'NOESIS_EMBEDDING_API_KEY': 'test-key',
                                    'NOESIS_EMBEDDING_DIMENSIONS': '3072'}, clear=False):
            with patch('portal.ingestion.urllib.request.urlopen', return_value=Response()) as urlopen:
                vector = embed('example source', self.tenant)
        self.assertEqual(len(vector), 3072)
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, url)
        self.assertEqual(json.loads(request.data)['model'], 'text-embedding-3-large')
        self.assertEqual(json.loads(request.data)['dimensions'], 3072)

    def test_embeddinggemma_uses_local_ollama_and_configured_dimensions(self):
        import json
        from portal.ingestion import embed

        vector = [0.25] * 768

        class Response:
            def __init__(self, payload):
                self.payload = payload
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return json.dumps(self.payload).encode()

        with patch.dict(os.environ, {
            'NOESIS_EMBEDDING_PROVIDER': 'ollama',
            'NOESIS_EMBEDDING_MODEL': 'embeddinggemma',
            'NOESIS_EMBEDDING_BASE_URL': 'http://127.0.0.1:11434',
            'NOESIS_EMBEDDING_DIMENSIONS': '768',
        }, clear=False):
            with patch('portal.ingestion.urllib.request.urlopen',
                       return_value=Response({'embeddings': [vector]})) as urlopen:
                self.assertEqual(embed('private source', self.tenant), vector)
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, 'http://127.0.0.1:11434/api/embed')
        self.assertEqual(json.loads(request.data), {'model': 'embeddinggemma', 'input': 'private source'})

    def test_embeddinggemma_pulls_missing_model_only_when_enabled(self):
        import json
        from portal.ingestion import embed
        from urllib.error import HTTPError

        vector = [0.5] * 768
        embed_response = json.dumps({'embeddings': [vector]}).encode()
        pull_response = json.dumps({'status': 'success'}).encode()

        class Response:
            def __init__(self, payload): self.payload = payload
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return self.payload

        missing = HTTPError('http://127.0.0.1:11434/api/embed', 404,
                            'model "embeddinggemma" not found', {},
                            __import__('io').BytesIO(b'model "embeddinggemma" not found'))
        with patch.dict(os.environ, {
            'NOESIS_EMBEDDING_PROVIDER': 'ollama',
            'NOESIS_EMBEDDING_MODEL': 'embeddinggemma',
            'NOESIS_EMBEDDING_DIMENSIONS': '768',
            'NOESIS_EMBEDDING_ALLOW_DOWNLOAD': 'true',
        }, clear=False):
            with patch('portal.ingestion.urllib.request.urlopen',
                       side_effect=[missing, Response(pull_response), Response(embed_response)]) as urlopen:
                self.assertEqual(embed('private source', self.tenant), vector)
        self.assertEqual(urlopen.call_count, 3)
        self.assertIn('/api/pull', urlopen.call_args_list[1].args[0].full_url)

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
        with patch('portal.ingestion.embed', side_effect=test_embedding):
            item = ingest(self.tenant, OntologyVersion.objects.get(active=True),
                          example_item('http://testserver/t/acme/example/source/'))
        other = Tenant.objects.create(name='Other', slug='other')
        self.assertNotEqual(self.tenant.graph_id, other.graph_id)
        other_ontology = OntologyVersion.objects.create(
            tenant=other, number=1, name='Other vocabulary', source='template',
            rdf_text=TEMPLATE, active=True,
        )
        with patch('portal.ingestion.embed', side_effect=test_embedding):
            ingest(other, other_ontology, SourceItem(
                'example:atlas', '1', 'Other note', 'dependsOn: Private Search',
                'https://other.example/atlas',
            ))
        outsider = get_user_model().objects.create_user('outsider', password='safe password 123')
        Membership.objects.create(tenant=other, user=outsider)
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(self.ontology_url()).status_code, 404)
        self.assertEqual(self.client.post(reverse('index_example', args=['acme'])).status_code, 404)
        self.assertEqual(self.client.get(reverse('source_revision', args=['acme', item.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('example_source', args=['acme'])).status_code, 404)
        self.assertEqual(len(graph_search(other, str(EX.dependsOn))), 1)
        self.assertEqual(len(graph_search(self.tenant, str(EX.dependsOn))), 1)
        self.assertEqual(graph_search(other, str(EX.dependsOn))[0].evidence.text,
                         'dependsOn: Private Search')
        with patch('portal.ingestion.embed', side_effect=test_embedding):
            self.assertTrue(all('other.example' in evidence.anchor
                                for _, evidence in vector_search(other, 'Search')))
            self.assertTrue(all('testserver' in evidence.anchor
                                for _, evidence in vector_search(self.tenant, 'Search')))

    def test_example_ingests_evidence_graph_vectors_and_is_idempotent(self):
        ontology = self.select_template()
        url = reverse('index_example', args=['acme'])
        with patch('portal.ingestion.embed', side_effect=test_embedding):
            first = self.client.post(url)
            self.assertEqual(first.status_code, 302)
            self.client.post(url)
        self.assertEqual(GraphStore().count(self.tenant, 'Claim'), 3)
        self.assertEqual(GraphStore().count(self.tenant, 'Evidence'), 4)
        self.assertEqual(GraphStore().count(self.tenant, 'Statement'), 3)
        self.assertEqual(GraphStore().vector_index_info()['dimension'], VECTOR_DIMENSION)
        with GraphDatabase.driver(os.environ['NOESIS_MEMGRAPH_URI'], auth=None) as driver:
            with driver.session() as session:
                iris = {row['iri'] for row in session.run('''
                    MATCH (t:Tenant {key: $tenant_key})-[:HAS_ONTOLOGY]->
                          (:OntologyVersion)-[:DECLARES]->(term:OntologyTerm)
                    RETURN term.iri AS iri''', tenant_key=str(self.tenant.graph_id))}
        self.assertIn(str(EX.dependsOn), iris)
        claim = graph_search(self.tenant, str(EX.dependsOn))[0]
        self.assertEqual(claim.ontology_version.number, ontology.number)
        self.assertEqual(claim.source_revision.source_id, 'example:atlas')
        self.assertEqual(claim.source_revision.revision, '1')
        self.assertEqual(claim.source_revision.canonical_url, 'http://testserver/t/acme/example/source/')
        self.assertEqual(claim.evidence.anchor, 'http://testserver/t/acme/example/source/#L3')
        self.assertEqual(claim.evidence.text, 'dependsOn: Search')
        with patch('portal.ingestion.embed', side_effect=test_embedding):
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
        self.assertEqual(GraphStore().count(self.tenant, 'Claim'), 0)

    def test_new_source_revision_replaces_derived_results(self):
        ontology = self.select_template()
        with patch('portal.ingestion.embed', side_effect=test_embedding):
            old = ingest(self.tenant, ontology,
                         example_item('http://testserver/t/acme/example/source/'))
        changed = SourceItem('example:atlas', '2', 'Atlas product note',
                             'Product: Atlas\nname: Atlas 2', 'https://example.com/notes/atlas')
        with patch('portal.ingestion.embed', side_effect=test_embedding):
            new = ingest(self.tenant, ontology, changed)
        self.assertNotEqual(old.pk, new.pk)
        self.assertEqual(GraphStore().claims_for_revision(self.tenant, old.source_id, old.revision), [])
        self.assertEqual(GraphStore().count(self.tenant, 'Evidence'), 2)
        self.assertEqual(graph_search(self.tenant, str(EX.dependsOn)), [])
        self.assertEqual(len(GraphStore().claims_for_revision(self.tenant, new.source_id, new.revision)), 2)

    def test_two_claims_support_one_rdf_statement_and_graph_traversal(self):
        ontology = self.select_template()
        item = SourceItem('example:two', '1', 'Two sources of support',
                          'dependsOn: Search\ndependsOn: Search',
                          'http://testserver/t/acme/example/source/')
        with patch('portal.ingestion.embed', side_effect=test_embedding):
            ingest(self.tenant, ontology, item)
        claims = graph_search(self.tenant, str(EX.dependsOn))
        self.assertEqual(len(claims), 2)
        self.assertEqual(GraphStore().count(self.tenant, 'Statement'), 1)
        self.assertEqual(claims[0].statement, claims[1].statement)
        self.assertEqual([claim.evidence.line_number for claim in claims], [1, 2])

    def test_two_source_items_can_support_one_statement(self):
        ontology = self.select_template()
        statement = RDFStatement.from_terms(
            URIRef('https://example.com/products/atlas'), EX.dependsOn,
            URIRef('https://example.com/components/search'),
        )
        for source_id in ('example:first', 'example:second'):
            item = SourceItem(source_id, '1', source_id, 'dependsOn: Search',
                              f'https://example.com/{source_id}')
            GraphStore().write_revision(self.tenant, ontology, item, [], [
                EvidenceRecord(1, item.content, f'{item.canonical_url}#L1', True,
                               [0.0] * (VECTOR_DIMENSION - 1) + [1.0], statement),
            ])
        claims = graph_search(self.tenant, str(EX.dependsOn))
        self.assertEqual(GraphStore().count(self.tenant, 'Statement'), 1)
        self.assertEqual(GraphStore().count(self.tenant, 'Claim'), 2)
        self.assertEqual({claim.source_revision.source_id for claim in claims},
                         {'example:first', 'example:second'})

    def test_rdf_literal_terms_round_trip_through_memgraph(self):
        ontology = self.select_template()
        subject, predicate = URIRef('https://example.com/item'), URIRef('https://example.com/title')
        for revision, literal in [('lang', Literal('Bonjour', lang='fr')),
                                  ('typed', Literal('007', datatype=XSD.integer,
                                                    normalize=False))]:
            item = SourceItem(f'example:{revision}', '1', revision, 'title: value',
                              'https://example.com/item')
            statement = RDFStatement.from_terms(subject, predicate, literal)
            GraphStore().write_revision(self.tenant, ontology, item, [], [
                EvidenceRecord(1, 'title: value', 'https://example.com/item#L1', True,
                               [0.0] * (VECTOR_DIMENSION - 1) + [1.0], statement),
            ])
            restored = GraphStore().claims_for_revision(self.tenant, item.source_id, '1')[0].statement
            self.assertEqual(restored.to_terms(), (subject, predicate, literal))
            self.assertEqual(str(restored.to_terms()[2]), str(literal))

    def test_rdf_blank_node_terms_round_trip_through_memgraph(self):
        ontology = self.select_template()
        terms = (BNode('subject-1'), URIRef('https://example.com/related'), BNode('object-1'))
        item = SourceItem('example:blank', '1', 'Blank nodes', 'related: object',
                          'https://example.com/blank')
        GraphStore().write_revision(self.tenant, ontology, item, [], [
            EvidenceRecord(1, item.content, 'https://example.com/blank#L1', True,
                           [0.0] * (VECTOR_DIMENSION - 1) + [1.0], RDFStatement.from_terms(*terms)),
        ])
        restored = GraphStore().claims_for_revision(self.tenant, item.source_id, '1')[0].statement
        self.assertEqual(restored.to_terms(), terms)
        another = SourceItem('example:blank-2', '1', 'Another blank graph', 'related: object',
                             'https://example.com/blank-2')
        GraphStore().write_revision(self.tenant, ontology, another, [], [
            EvidenceRecord(1, another.content, 'https://example.com/blank-2#L1', True,
                           [0.0] * (VECTOR_DIMENSION - 1) + [1.0], RDFStatement.from_terms(*terms)),
        ])
        self.assertEqual(GraphStore().count(self.tenant, 'Statement'), 2)
        other_statement = GraphStore().claims_for_revision(
            self.tenant, another.source_id, '1')[0].statement
        self.assertEqual(other_statement.to_terms(), terms)
        self.assertNotEqual(restored.blank_node_scope, other_statement.blank_node_scope)
        self.assertNotEqual(restored.to_terms(scoped=True)[0],
                            other_statement.to_terms(scoped=True)[0])
