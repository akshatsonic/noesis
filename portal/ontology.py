"""Supported OWL vocabulary and immutable effective ontology snapshots."""

from rdflib import Graph, Namespace, RDF, RDFS, OWL, URIRef, Literal

EX = Namespace('https://noesis.example/ontology#')
TEMPLATE = '''@prefix ex: <https://noesis.example/ontology#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
ex:Product a owl:Class ; rdfs:label "Product" ; rdfs:comment "A customer product." .
ex:Component a owl:Class ; rdfs:label "Component" ; rdfs:comment "A product component." .
ex:dependsOn a owl:ObjectProperty ; rdfs:label "dependsOn" ; rdfs:comment "A product depends on a component." ; rdfs:domain ex:Product ; rdfs:range ex:Component .
ex:name a owl:DatatypeProperty ; rdfs:label "name" ; rdfs:comment "The display name." .
'''
TYPES = {OWL.Class: 'Class', OWL.ObjectProperty: 'Object property', OWL.DatatypeProperty: 'Datatype property'}
PREDICATES = {RDF.type, RDFS.label, RDFS.comment, RDFS.domain, RDFS.range}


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
    declared = {subject for owl_type in TYPES for subject in graph.subjects(RDF.type, owl_type)}
    classes = set(graph.subjects(RDF.type, OWL.Class))
    for subject, predicate, obj in graph:
        if predicate == OWL.imports:
            diagnostics.append(f'Invalid import {obj}: external imports are not loaded; include its declarations in the upload.')
        elif predicate == RDF.type and obj not in TYPES and obj != OWL.Ontology:
            diagnostics.append(f'Unsupported OWL construct: rdf:type {obj}.')
        elif predicate not in PREDICATES:
            diagnostics.append(f'Unsupported OWL construct or predicate: {predicate}.')
        if not isinstance(subject, URIRef):
            diagnostics.append('Unsupported blank-node ontology declaration.')
        if predicate in (RDFS.label, RDFS.comment):
            if subject not in declared:
                diagnostics.append(f'Annotation on undeclared class or property: {subject}.')
            if not isinstance(obj, Literal):
                diagnostics.append(f'Annotation must have a literal value: {subject}.')
        if predicate in (RDFS.domain, RDFS.range):
            if subject not in set(graph.subjects(RDF.type, OWL.ObjectProperty)):
                diagnostics.append(f'Domain and range are only supported for object properties: {subject}.')
            if obj not in classes:
                diagnostics.append(f'Object property endpoint must be a declared class: {obj}.')
    if diagnostics:
        raise OntologyError('\n'.join(sorted(set(diagnostics))))
    return graph


def describe(graph):
    return [
        {'uri': str(subject), 'kind': kind,
         'label': ', '.join(sorted(str(value) for value in graph.objects(subject, RDFS.label))),
         'comment': '; '.join(sorted(str(value) for value in graph.objects(subject, RDFS.comment)))}
        for owl_type, kind in TYPES.items()
        for subject in sorted(graph.subjects(RDF.type, owl_type), key=str)
    ]


def describe_graph(graph):
    """Return explicit ontology graph nodes and object-property edges."""
    terms = describe(graph)
    nodes = [{**term, 'node_type': 'class'} for term in terms if term['kind'] == 'Class']
    properties = {term['uri']: term for term in terms if term['kind'] == 'Object property'}
    edges = []
    for prop in sorted(graph.subjects(RDF.type, OWL.ObjectProperty), key=str):
        domains = sorted(str(value) for value in graph.objects(prop, RDFS.domain))
        ranges = sorted(str(value) for value in graph.objects(prop, RDFS.range))
        term = properties[str(prop)]
        for domain in domains:
            for range_ in ranges:
                edges.append({
                    'source': domain, 'target': range_, 'uri': str(prop),
                    'label': term['label'],
                    'comment': term['comment'],
                })
        if not domains or not ranges:
            nodes.append({**term, 'id': f'object-property:{prop}',
                          'node_type': 'unbound-property',
                          'missing': 'domain and range' if not domains and not ranges
                          else 'domain' if not domains else 'range'})
    return nodes, edges
