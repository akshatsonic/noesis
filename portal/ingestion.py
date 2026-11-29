"""A runnable, local example connector and ontology-guided extraction path."""

import hashlib
import math
import re
from dataclasses import dataclass
from urllib.parse import quote

from django.db import transaction
from rdflib import Graph, RDF, RDFS, OWL

from .models import Evidence, EvidenceVector, RDFStatement, SourceClaim, SourceRevision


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
    target = embed(query)
    rows = EvidenceVector.objects.filter(tenant=tenant).select_related('evidence__source_revision')
    return sorted(((sum(a * b for a, b in zip(target, row.coordinates)), row.evidence)
                   for row in rows), key=lambda result: result[0], reverse=True)


def graph_search(tenant, predicate):
    return SourceClaim.objects.filter(
        source_revision__tenant=tenant, statement__tenant=tenant,
        statement__predicate=predicate,
    ).select_related('statement', 'evidence', 'source_revision', 'ontology_version')


@transaction.atomic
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

    revision, created = SourceRevision.objects.get_or_create(
        tenant=tenant, source_id=item.source_id, revision=item.revision,
        defaults={'title': item.title, 'content': item.content,
                  'canonical_url': item.canonical_url, 'ontology_version': ontology_version},
    )
    if not created:
        return revision
    # An updated item replaces obsolete derived results while retaining its old revision record.
    Evidence.objects.filter(source_revision__tenant=tenant,
                            source_revision__source_id=item.source_id).exclude(source_revision=revision).delete()
    RDFStatement.objects.filter(tenant=tenant, claims__isnull=True).delete()
    subject = f'https://noesis.example/source/{tenant.pk}/{item.source_id}'
    for line_number, line in enumerate(item.content.splitlines(), start=1):
        anchor = f'{item.canonical_url}#L{line_number}'
        key, separator, value = line.partition(':')
        declaration = declarations.get(key.strip().casefold()) if separator and value.strip() else None
        mapped = declaration is not None
        evidence = Evidence.objects.create(source_revision=revision, line_number=line_number,
                                           text=line, anchor=anchor, mapped=mapped)
        EvidenceVector.objects.create(evidence=evidence, tenant=tenant, coordinates=embed(line))
        if not mapped:
            continue
        term, kind = declaration
        if kind == OWL.Class:
            predicate, obj, literal = str(RDF.type), str(term), False
        elif kind == OWL.ObjectProperty:
            predicate = str(term)
            obj = f'https://noesis.example/entity/{tenant.pk}/{quote(value.strip().casefold(), safe="")}'
            literal = False
        else:
            predicate, obj, literal = str(term), value.strip(), True
        statement, _ = RDFStatement.objects.get_or_create(
            tenant=tenant, subject=subject, predicate=predicate, object=obj,
            object_is_literal=literal,
        )
        SourceClaim.objects.create(source_revision=revision, evidence=evidence,
                                   ontology_version=ontology_version, statement=statement)
    return revision
