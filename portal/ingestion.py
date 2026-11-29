"""A runnable, local example connector and ontology-guided extraction path."""

import hashlib
import math
import re
from dataclasses import dataclass
from urllib.parse import quote

from django.db import transaction
from rdflib import Graph, RDF, RDFS, OWL, URIRef, Literal

from .graph import EvidenceRecord, GraphStore, RDFStatement
from .models import SourceRevision


@dataclass(frozen=True)
class SourceItem:
    source_id: str
    revision: str
    title: str
    content: str
    canonical_url: str


EXAMPLE_CONTENT = 'Product: Atlas\nname: Atlas\ndependsOn: Search\nOwner: Product team'


def example_item(canonical_url):
    return SourceItem(
        source_id='example:atlas', revision='1', title='Atlas product note',
        canonical_url=canonical_url,
        content=EXAMPLE_CONTENT,
    )


def embed(text):
    """Small local hashed token vector; no source content leaves the process."""
    coordinates = [0.0] * 64
    for token in re.findall(r'[a-z0-9]+', text.lower()):
        digest = hashlib.sha256(token.encode()).digest()
        index = int.from_bytes(digest[:2], 'big') % len(coordinates)
        coordinates[index] += 1 if digest[2] % 2 else -1
    norm = math.sqrt(sum(value * value for value in coordinates)) or 1
    return [value / norm for value in coordinates]


def vector_search(tenant, query):
    return GraphStore().vector_search(tenant, embed(query))


def graph_search(tenant, predicate):
    return GraphStore().graph_search(tenant, predicate)


def ingest(tenant, ontology_version, item):
    if ontology_version.tenant_id != tenant.id or not ontology_version.active:
        raise ValueError('An active ontology for this tenant is required.')
    graph = Graph().parse(data=ontology_version.rdf_text, format='turtle')
    declarations = {}
    for owl_type in (OWL.Class, OWL.ObjectProperty, OWL.DatatypeProperty):
        for subject in graph.subjects(RDF.type, owl_type):
            names = {str(subject).rsplit('#', 1)[-1]}
            names.update(str(label) for label in graph.objects(subject, RDFS.label))
            for name in names:
                declarations[name.casefold()] = (subject, owl_type)

    subject = URIRef(f'https://noesis.example/source/{tenant.graph_id}/'
                     f'{quote(item.source_id, safe="")}')
    evidence = []
    for line_number, line in enumerate(item.content.splitlines(), start=1):
        anchor = f'{item.canonical_url}#L{line_number}'
        key, separator, value = line.partition(':')
        declaration = declarations.get(key.strip().casefold()) if separator and value.strip() else None
        mapped = declaration is not None
        statement = None
        if mapped:
            term, kind = declaration
            if kind == OWL.Class:
                predicate, obj = RDF.type, term
            elif kind == OWL.ObjectProperty:
                predicate = term
                obj = URIRef(f'https://noesis.example/entity/{tenant.graph_id}/'
                             f'{quote(value.strip().casefold(), safe="")}')
            else:
                predicate, obj = term, Literal(value.strip())
            statement = RDFStatement.from_terms(subject, predicate, obj)
        evidence.append(EvidenceRecord(line_number, line, anchor, mapped, embed(line), statement))
    terms = [(str(term), str(owl_type)) for owl_type in (OWL.Class, OWL.ObjectProperty,
             OWL.DatatypeProperty) for term in graph.subjects(RDF.type, owl_type)]
    GraphStore().write_revision(tenant, ontology_version, item, terms, evidence)
    # The SQL row is a portal navigation read model. Graph writes are idempotent,
    # so a failed SQL write can be safely retried without duplicating claims.
    with transaction.atomic():
        revision, _ = SourceRevision.objects.get_or_create(
            tenant=tenant, source_id=item.source_id, revision=item.revision,
            defaults={'title': item.title, 'content': item.content,
                      'canonical_url': item.canonical_url, 'ontology_version': ontology_version},
        )
    return revision
