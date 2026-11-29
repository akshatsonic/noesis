"""Supported OWL vocabulary and immutable effective ontology snapshots."""

from rdflib import Graph, Namespace, RDF, RDFS, OWL, URIRef

EX = Namespace('https://noesis.example/ontology#')
TEMPLATE = '''@prefix ex: <https://noesis.example/ontology#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
ex:Product a owl:Class ; rdfs:label "Product" ; rdfs:comment "A customer product." .
ex:Component a owl:Class ; rdfs:label "Component" ; rdfs:comment "A product component." .
ex:dependsOn a owl:ObjectProperty ; rdfs:label "dependsOn" ; rdfs:comment "A product depends on a component." .
ex:name a owl:DatatypeProperty ; rdfs:label "name" ; rdfs:comment "The display name." .
'''
TYPES = {OWL.Class: 'Class', OWL.ObjectProperty: 'Object property', OWL.DatatypeProperty: 'Datatype property'}
PREDICATES = {RDF.type, RDFS.label, RDFS.comment}


class OntologyError(ValueError):
    pass


def parse_ontology(data, format='turtle'):
    if '<!DOCTYPE' in data.upper() or '<!ENTITY' in data.upper():
        raise OntologyError('XML entities and DOCTYPE declarations are not supported.')
    graph = Graph()
    try:
        graph.parse(data=data, format=format)
    except Exception as exc:
        raise OntologyError(f'Invalid ontology syntax: {exc}') from exc
    diagnostics = []
    for subject, predicate, obj in graph:
        if predicate == OWL.imports:
            diagnostics.append(f'Invalid import {obj}: external imports are not loaded; include its declarations in the upload.')
        elif predicate == RDF.type and obj not in TYPES and obj != OWL.Ontology:
            diagnostics.append(f'Unsupported OWL construct: rdf:type {obj}.')
        elif predicate not in PREDICATES:
            diagnostics.append(f'Unsupported OWL construct or predicate: {predicate}.')
        if not isinstance(subject, URIRef):
            diagnostics.append('Unsupported blank-node ontology declaration.')
    if diagnostics:
        raise OntologyError('\n'.join(sorted(set(diagnostics))))
    return graph


def describe(graph):
    return [
        {'uri': str(subject), 'kind': kind,
         'label': str(next(iter(graph.objects(subject, RDFS.label)), '')),
         'comment': str(next(iter(graph.objects(subject, RDFS.comment)), ''))}
        for owl_type, kind in TYPES.items()
        for subject in sorted(graph.subjects(RDF.type, owl_type), key=str)
    ]
