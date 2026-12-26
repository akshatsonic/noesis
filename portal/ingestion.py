"""A runnable, local example connector and ontology-guided extraction path."""

import json
import math
import os
import urllib.error
import urllib.request
from dataclasses import asdict, replace
from urllib.parse import quote

from django.db import transaction
from rdflib import Graph, RDF, RDFS, OWL, URIRef, Literal

from .graph import EvidenceRecord, GraphStore, RDFStatement
from .models import SourceRevision
from .processing import send_source_content
from .connectors.api import SourceItem
from .connectors.api import ContentChunk


EXAMPLE_CONTENT = 'Product: Atlas\nname: Atlas\ndependsOn: Search\nOwner: Product team'


def example_item(canonical_url):
    return SourceItem(
        source_id='example:atlas', revision='1', title='Atlas product note',
        canonical_url=canonical_url,
        content=EXAMPLE_CONTENT,
    )


def embed(text, tenant):
    """Create an embedding through the configured remote or local provider."""
    provider = os.environ.get('NOESIS_EMBEDDING_PROVIDER', 'ollama').lower()
    if provider == 'ollama':
        return _ollama_embed(text)
    if provider != 'openai' and provider != 'openai-compatible':
        raise ValueError(f'Unsupported embedding provider: {provider}')
    model = os.environ.get('NOESIS_EMBEDDING_MODEL', 'text-embedding-3-large')
    dimensions = int(os.environ.get('NOESIS_EMBEDDING_DIMENSIONS', '3072'))
    base_url = os.environ.get('NOESIS_EMBEDDING_BASE_URL', 'https://api.openai.com/v1').rstrip('/')
    api_key = os.environ.get('NOESIS_EMBEDDING_API_KEY', '')
    if not api_key:
        raise RuntimeError('Set NOESIS_EMBEDDING_API_KEY before indexing source content.')
    url = f'{base_url}/embeddings'
    payload = json.dumps({'model': model, 'input': text, 'dimensions': dimensions}).encode()

    def send(destination, content):
        request = urllib.request.Request(destination, data=content, method='POST', headers={
            'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json',
        })
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                result = json.loads(response.read())
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise RuntimeError(f'Embedding request failed: {exc}') from exc
        try:
            vector = result['data'][0]['embedding']
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError('Embedding response has no vector.') from exc
        if len(vector) != dimensions or not all(
            isinstance(value, (int, float)) and math.isfinite(value) for value in vector
        ):
            raise RuntimeError(f'Embedding response must contain {dimensions} numeric dimensions.')
        return [float(value) for value in vector]

    return send_source_content(tenant, 'embedding', payload, url, send)


def _ollama_embed(text):
    base_url = os.environ.get('NOESIS_EMBEDDING_BASE_URL', 'http://127.0.0.1:11434').rstrip('/')
    model = os.environ.get('NOESIS_EMBEDDING_MODEL', 'embeddinggemma')
    dimensions = int(os.environ.get('NOESIS_EMBEDDING_DIMENSIONS', '768'))
    allow_download = os.environ.get('NOESIS_EMBEDDING_ALLOW_DOWNLOAD', '').lower() in ('1', 'true', 'yes')

    def post(path, body):
        request = urllib.request.Request(
            f'{base_url}{path}', data=json.dumps(body).encode(), method='POST',
            headers={'Content-Type': 'application/json'},
        )
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.loads(response.read())

    try:
        result = post('/api/embed', {'model': model, 'input': text})
    except urllib.error.HTTPError as exc:
        response_text = exc.read().decode(errors='replace')
        if exc.code != 404 or not allow_download or 'not found' not in response_text.lower():
            raise RuntimeError(f'Ollama embedding request failed: {response_text or exc}') from exc
        try:
            post('/api/pull', {'model': model, 'stream': False})
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as pull_exc:
            raise RuntimeError(f'Could not download Ollama model {model}: {pull_exc}') from pull_exc
        try:
            result = post('/api/embed', {'model': model, 'input': text})
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError,
                json.JSONDecodeError) as retry_exc:
            raise RuntimeError(f'Ollama embedding failed after model download: {retry_exc}') from retry_exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise RuntimeError(f'Cannot reach local Ollama at {base_url}: {exc}') from exc
    vectors = result.get('embeddings')
    vector = vectors[0] if isinstance(vectors, list) and vectors else None
    if not isinstance(vector, list) or len(vector) != dimensions or not all(
        isinstance(value, (int, float)) and math.isfinite(value) for value in vector
    ):
        actual = len(vector) if isinstance(vector, list) else 'missing'
        raise RuntimeError(f'Ollama model {model} returned {actual} dimensions; expected {dimensions}.')
    return [float(value) for value in vector]


def vector_search(tenant, query):
    from .governance import effective_claims

    store = GraphStore()
    claims = store.all_claims(tenant)
    # Sentence proposals on one line must retain separate correction identities.
    def identity(evidence):
        return evidence.anchor, (evidence.context or {}).get('mapping_proposal')
    allowed = {identity(claim.evidence) for claim in effective_claims(tenant, claims)}
    return [(score, evidence) for score, evidence in store.vector_search(tenant, embed(query, tenant))
            if not evidence.mapped or identity(evidence) in allowed]


def graph_search(tenant, predicate):
    from .governance import effective_claims

    # Review entity links before selecting a predicate so conflict groups retain
    # their complete support across source aliases.
    return [claim for claim in effective_claims(tenant, GraphStore().all_claims(tenant))
            if claim.statement.predicate == predicate]


def ingest(tenant, ontology_version, item, *, connector_key='legacy', source_key='', extract=None):
    if ontology_version.tenant_id != tenant.id or not ontology_version.active:
        raise ValueError('An active ontology for this tenant is required.')
    item = replace(item, connector_key=connector_key, source_key=source_key)
    from .evidence import previous_revision, reusable_chunks, record_revision
    previous = previous_revision(tenant, item.source_id)
    existing_row = SourceRevision.objects.filter(tenant=tenant, source_id=item.source_id, revision=item.revision).first()
    if existing_row and not existing_row.deleted and existing_row.content != item.content:
        raise ValueError('A source revision is immutable; changed content requires a new revision token.')
    if existing_row and existing_row.ontology_version_id not in (None, ontology_version.pk):
        raise ValueError('This source revision belongs to another ontology; use the ontology rebuild workflow.')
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
    chunks = tuple(item.chunks) or tuple(
        ContentChunk(str(number), line, f'{item.canonical_url}#L{number}')
        for number, line in enumerate(item.content.splitlines(), start=1) if line.strip()
    )
    located = []
    ordinal = 1
    for chunk in chunks:
        located.append(replace(chunk, context={**dict(chunk.context), '_evidence_line': ordinal}))
        ordinal += len(chunk.text.splitlines() or [chunk.text])
    chunks = tuple(located)
    reusable = reusable_chunks(previous, chunks)
    vectors = {}
    evidence = []
    line_number = 0
    for chunk in chunks:
        cached = reusable.get(chunk.key)
        chunk_vectors = []
        for chunk_line, line in enumerate(chunk.text.splitlines() or [chunk.text], start=1):
            line_number += 1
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
                    scope = f'{quote(item.source_id, safe="")}/'
                    obj = URIRef(f'https://noesis.example/entity/{tenant.graph_id}/{scope}'
                                 f'{quote(value.strip().casefold(), safe="")}')
                else:
                    predicate, obj = term, Literal(value.strip())
                statement = RDFStatement.from_terms(subject, predicate, obj)
            anchor = chunk.anchor
            if chunk_line > 1:
                anchor = f'{anchor}&line={chunk_line}'
            vector = cached.embeddings[chunk_line - 1] if cached and len(cached.embeddings) >= chunk_line else embed(line, tenant)
            chunk_vectors.append(vector)
            evidence.append(EvidenceRecord(line_number, line, anchor, mapped,
                                           vector, statement,
                                           context={**dict(chunk.context),
                                                    **({'thread_context': dict(item.thread_context)}
                                                       if item.thread_context else {})},
                                           chunk_key=chunk.key))
        vectors[chunk.key] = chunk_vectors
    terms = [(str(term), str(owl_type)) for owl_type in (OWL.Class, OWL.ObjectProperty,
             OWL.DatatypeProperty) for term in graph.subjects(RDF.type, owl_type)]
    GraphStore().write_revision(tenant, ontology_version, item, terms, evidence)
    # The SQL row is a portal navigation read model. Graph writes are idempotent,
    # so a failed SQL write can be safely retried without duplicating claims.
    with transaction.atomic():
        revision, _ = SourceRevision.objects.get_or_create(
            tenant=tenant, source_id=item.source_id, revision=item.revision,
            defaults={'title': item.title, 'content': item.content,
                      'canonical_url': item.canonical_url, 'ontology_version': ontology_version,
                      'connector_key': connector_key, 'source_key': source_key,
                      'metadata': {**dict(item.metadata), '_chunks': [asdict(chunk) for chunk in chunks]},
                      'attachments': [attachment.__dict__ for attachment in item.attachments],
                      'parent_source_id': item.parent_source_id},
        )
        if revision.deleted:
            revision.deleted = False
            revision.content = item.content
            revision.title = item.title
            revision.canonical_url = item.canonical_url
            revision.metadata = {**dict(item.metadata), '_chunks': [asdict(chunk) for chunk in chunks]}
            revision.attachments = [attachment.__dict__ for attachment in item.attachments]
            revision.parent_source_id = item.parent_source_id
            revision.save(update_fields=['deleted', 'content', 'title', 'canonical_url', 'metadata',
                                         'attachments', 'parent_source_id'])
    record_revision(tenant, revision, chunks, vectors, reusable, previous)
    from .mapping import carry_forward_proposals
    if previous and previous.pk != revision.pk and previous.ontology_version_id == ontology_version.pk:
        carry_forward_proposals(previous, revision, reusable)
    from .dependencies import record_not_attempted, notify_source_change, chunk_needs_extraction
    changed = tuple(chunk for chunk in chunks if chunk.key not in reusable)
    if previous is None or previous.pk != revision.pk:
        notify_source_change(tenant, item.source_id, item.revision, event='updated')
    if extract is None:
        extract = os.environ.get('NOESIS_EXTRACTION_ENABLED', '').lower() in ('1', 'true', 'yes')
    if extract:
        from .mapping import propose
        requested = tuple(chunk for chunk in chunks if chunk.key not in reusable
                          or chunk_needs_extraction(tenant, revision, chunk.key))
        if requested:
            propose(tenant, ontology_version, item, requested)
    else:
        record_not_attempted(tenant, ontology_version, item, changed)
    return revision
