"""Memgraph persistence for sourced RDF statements and evidence vectors.

Memgraph is the working graph and vector store. Django keeps administrative
state and a source-list read model. All Cypher queries use bound parameters.
"""

import hashlib
import json
import os
from dataclasses import dataclass, replace

from neo4j import GraphDatabase
from rdflib import BNode, Literal, URIRef


VECTOR_INDEX = 'evidence_embedding'
_DEFAULT_DIMENSIONS = '768' if os.environ.get('NOESIS_EMBEDDING_PROVIDER', 'ollama').lower() == 'ollama' else '3072'
VECTOR_DIMENSION = int(os.environ.get('NOESIS_EMBEDDING_DIMENSIONS', _DEFAULT_DIMENSIONS))
LABELS = ('Tenant', 'OntologyVersion', 'OntologyTerm', 'SourceRevision',
          'Evidence', 'Entity', 'Statement', 'Claim')


def key_for(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


@dataclass(frozen=True)
class RDFStatement:
    subject: str
    predicate: str
    object: str
    object_is_literal: bool
    datatype_iri: str = ''
    language: str = ''
    subject_kind: str = 'iri'
    object_kind: str = 'iri'
    blank_node_scope: str = ''

    def __post_init__(self):
        if self.subject_kind not in ('iri', 'bnode') or self.object_kind not in ('iri', 'bnode', 'literal'):
            raise ValueError('Unsupported RDF term kind.')
        if self.object_is_literal != (self.object_kind == 'literal'):
            raise ValueError('Literal flag and RDF object kind disagree.')
        if self.object_kind != 'literal' and (self.datatype_iri or self.language):
            raise ValueError('Only an RDF literal can have a datatype or language.')
        if self.datatype_iri and self.language:
            raise ValueError('An RDF literal cannot have both a datatype and language.')

    @classmethod
    def from_terms(cls, subject, predicate, obj):
        if not isinstance(subject, (URIRef, BNode)) or not isinstance(predicate, URIRef):
            raise TypeError('RDF subject must be an IRI or blank node; predicate must be an IRI.')
        subject_kind = 'bnode' if isinstance(subject, BNode) else 'iri'
        if isinstance(obj, URIRef):
            return cls(str(subject), str(predicate), str(obj), False,
                       subject_kind=subject_kind)
        if isinstance(obj, BNode):
            return cls(str(subject), str(predicate), str(obj), False,
                       subject_kind=subject_kind, object_kind='bnode')
        if isinstance(obj, Literal):
            return cls(str(subject), str(predicate), str(obj), True,
                       str(obj.datatype or ''), obj.language or '',
                       subject_kind, 'literal')
        raise TypeError('Unsupported RDF object term.')

    def to_terms(self, scoped=False):
        def blank(value):
            identifier = (key_for(self.blank_node_scope, value)
                          if scoped and self.blank_node_scope else value)
            return BNode(identifier)

        if self.object_kind == 'literal':
            obj = Literal(self.object, lang=self.language or None,
                          datatype=URIRef(self.datatype_iri) if self.datatype_iri else None,
                          normalize=False)
        elif self.object_kind == 'bnode':
            obj = blank(self.object)
        else:
            obj = URIRef(self.object)
        subject = blank(self.subject) if self.subject_kind == 'bnode' else URIRef(self.subject)
        return subject, URIRef(self.predicate), obj

    @property
    def key(self):
        return key_for(self.subject, self.predicate, self.object,
                       self.object_is_literal, self.datatype_iri, self.language,
                       self.subject_kind, self.object_kind, self.blank_node_scope)


@dataclass(frozen=True)
class EvidenceRecord:
    line_number: int
    text: str
    anchor: str
    mapped: bool
    embedding: list[float]
    statement: RDFStatement | None = None
    context: dict | None = None
    chunk_key: str = ''


@dataclass(frozen=True)
class EvidenceView:
    line_number: int
    text: str
    anchor: str
    mapped: bool
    context: dict | None = None
    chunk_key: str = ''


@dataclass(frozen=True)
class OntologyView:
    number: int


@dataclass(frozen=True)
class SourceView:
    source_id: str
    revision: str
    canonical_url: str


@dataclass(frozen=True)
class ClaimView:
    statement: RDFStatement
    evidence: EvidenceView
    ontology_version: OntologyView
    source_revision: SourceView
    status: str = 'extracted'


def _driver():
    return GraphDatabase.driver(os.environ.get('NOESIS_MEMGRAPH_URI', 'bolt://127.0.0.1:7687'), auth=None)


def _statement_from_row(row):
    return RDFStatement(row['subject'], row['predicate'], row['object'],
                        row['object_is_literal'], row['datatype_iri'], row['language'],
                        row['subject_kind'], row['object_kind'], row['blank_node_scope'])


def _claim_from_row(row):
    return ClaimView(
        _statement_from_row(row),
        EvidenceView(row['line_number'], row['text'], row['anchor'], True,
                     json.loads(row['context_json'] or '{}'), row['chunk_key'] or ''),
        OntologyView(row['ontology_number']),
        SourceView(row['source_id'], row['revision'], row['canonical_url']),
        row['status'],
    )


CLAIM_FIELDS = '''st.subject_value AS subject, st.subject_kind AS subject_kind,
st.predicate_iri AS predicate, st.object_kind AS object_kind,
st.blank_node_scope AS blank_node_scope,
st.object_value AS object, st.object_is_literal AS object_is_literal,
st.datatype_iri AS datatype_iri, st.language AS language,
e.line_number AS line_number, e.text AS text, e.anchor AS anchor,
e.context_json AS context_json, e.chunk_key AS chunk_key,
o.number AS ontology_number, r.source_id AS source_id,
r.revision AS revision, r.canonical_url AS canonical_url, c.status AS status'''


class GraphStore:
    def current_revision(self, tenant, source_id):
        with _driver() as driver, driver.session() as session:
            rows = list(session.run('''MATCH (r:SourceRevision {tenant_key:$tenant_key, source_id:$source_id})
                -[:HAS_EVIDENCE]->(e:Evidence)
                WHERE r.deleted=false AND e.active=true
                RETURN DISTINCT r.revision AS revision LIMIT 2''',
                tenant_key=str(tenant.graph_id), source_id=source_id))
        if len(rows) > 1:
            raise ValueError('Source has multiple active revisions; reconcile it before appending.')
        return rows[0]['revision'] if rows else None

    def relink_revision(self, tenant, source_id, revision, old_url, new_url):
        """Repair a source URL without changing its claims or evidence identity."""
        revision_key = key_for(str(tenant.graph_id), source_id, revision)
        def write(tx):
            tx.run('''MATCH (r:SourceRevision {key:$key})
                SET r.canonical_url=$new_url
                WITH r MATCH (r)-[:HAS_EVIDENCE]->(e:Evidence)
                WHERE e.anchor STARTS WITH $old_url
                SET e.anchor=$new_url + substring(e.anchor, size($old_url))''',
                key=revision_key, old_url=old_url, new_url=new_url).consume()
        with _driver() as driver, driver.session() as session:
            session.execute_write(write)

    def vector_index_info(self):
        with _driver() as driver, driver.session() as session:
            return next((row.data() for row in session.run('SHOW VECTOR INDEX INFO')
                         if row['index_name'] == VECTOR_INDEX), None)

    def ensure_schema(self):
        with _driver() as driver, driver.session() as session:
            existing = {row['label'] for row in session.run('SHOW CONSTRAINT INFO')
                        if row['constraint type'] == 'unique' and row['properties'] == ['key']}
            for label in LABELS:
                if label not in existing:
                    session.run(f'CREATE CONSTRAINT ON (n:{label}) ASSERT n.key IS UNIQUE').consume()
            indexes = {row['index_name']: row for row in session.run('SHOW VECTOR INDEX INFO')}
            if VECTOR_INDEX not in indexes:
                session.run("CREATE VECTOR INDEX evidence_embedding ON :Evidence(embedding) "
                            f"WITH CONFIG {{'dimension': {VECTOR_DIMENSION}, "
                            "'capacity': 10000, 'metric': 'cos'}").consume()
            elif indexes[VECTOR_INDEX]['dimension'] != VECTOR_DIMENSION:
                raise RuntimeError('Memgraph evidence vector index has the wrong dimension.')

    def write_revision(self, tenant, ontology, item, terms, evidence):
        self.ensure_schema()
        tenant_key = str(tenant.graph_id)
        ontology_key = key_for(tenant_key, 'ontology', ontology.number)
        revision_key = key_for(tenant_key, item.source_id, item.revision)

        def write(tx):
            existing = tx.run('MATCH (r:SourceRevision {key: $key}) '
                              'OPTIONAL MATCH (r)-[:HAS_EVIDENCE]->(e:Evidence) WHERE e.active=true '
                              'RETURN r.ingested AS ingested, r.deleted AS deleted, '
                              'r.ontology_key AS ontology_key, count(e) AS active_evidence',
                              key=revision_key).single()
            if (existing and existing['ingested'] and not existing['deleted']
                    and existing['active_evidence'] and existing['ontology_key'] == ontology_key):
                return False
            tx.run('MERGE (t:Tenant {key: $key}) SET t.slug = $slug',
                   key=tenant_key, slug=tenant.slug).consume()
            tx.run('''MATCH (t:Tenant {key: $tenant_key})
                MERGE (o:OntologyVersion {key: $key})
                SET o.number = $number, o.name = $name, o.tenant_key = $tenant_key
                MERGE (t)-[:HAS_ONTOLOGY]->(o)''',
                   tenant_key=tenant_key, key=ontology_key, number=ontology.number,
                   name=ontology.name).consume()
            for iri, kind in terms:
                tx.run('''MATCH (o:OntologyVersion {key: $ontology_key})
                    MERGE (term:OntologyTerm {key: $key})
                    SET term.iri = $iri, term.kind = $kind, term.tenant_key = $tenant_key
                    MERGE (o)-[:DECLARES]->(term)''',
                       ontology_key=ontology_key, key=key_for(ontology_key, iri),
                       iri=iri, kind=kind, tenant_key=tenant_key).consume()
            # A new source revision removes obsolete derived claims and vectors.
            tx.run('''MATCH (r:SourceRevision {tenant_key: $tenant_key, source_id: $source_id})
                WHERE r.key <> $revision_key
                MATCH (r)-[:HAS_CLAIM]->(c:Claim) DETACH DELETE c''',
                   tenant_key=tenant_key, source_id=item.source_id,
                   revision_key=revision_key).consume()
            tx.run('''MATCH (r:SourceRevision {tenant_key: $tenant_key, source_id: $source_id})
                WHERE r.key <> $revision_key
                MATCH (r)-[:HAS_EVIDENCE]->(e:Evidence) SET e.active = false''',
                   tenant_key=tenant_key, source_id=item.source_id,
                   revision_key=revision_key).consume()
            tx.run('''MATCH (t:Tenant {key: $tenant_key})
                MERGE (r:SourceRevision {key: $key})
                SET r.tenant_key = $tenant_key, r.source_id = $source_id,
                    r.revision = $revision, r.title = $title,
                    r.content = $content, r.canonical_url = $canonical_url,
                    r.ontology_key = $ontology_key, r.deleted = false,
                    r.connector_key = $connector_key, r.source_key = $source_key,
                    r.metadata_json = $metadata_json, r.attachments_json = $attachments_json
                MERGE (t)-[:HAS_SOURCE_REVISION]->(r)''',
                   tenant_key=tenant_key, key=revision_key, source_id=item.source_id,
                   revision=item.revision, title=item.title, content=item.content,
                   canonical_url=item.canonical_url, ontology_key=ontology_key,
                   connector_key=getattr(item, 'connector_key', 'legacy'),
                   source_key=getattr(item, 'source_key', ''),
                   metadata_json=json.dumps(dict(item.metadata), ensure_ascii=False),
                   attachments_json=json.dumps([attachment.__dict__ for attachment in item.attachments], ensure_ascii=False)).consume()
            for entry in evidence:
                evidence_key = key_for(revision_key, entry.line_number)
                tx.run('''MATCH (r:SourceRevision {key: $revision_key})
                    MERGE (e:Evidence {key: $key})
                    SET e.tenant_key = $tenant_key, e.line_number = $line_number,
                        e.text = $text, e.anchor = $anchor, e.mapped = $mapped,
                        e.context_json = $context_json, e.chunk_key = $chunk_key,
                        e.embedding = $embedding, e.active = true,
                        e.embedding_model = $embedding_model,
                        e.embedding_provider = $embedding_provider,
                        e.embedding_dimensions = $embedding_dimensions
                    MERGE (r)-[:HAS_EVIDENCE]->(e)''',
                       revision_key=revision_key, key=evidence_key,
                       tenant_key=tenant_key, line_number=entry.line_number,
                       text=entry.text, anchor=entry.anchor, mapped=entry.mapped,
                       context_json=json.dumps(entry.context or {}, ensure_ascii=False),
                       chunk_key=entry.chunk_key,
                       embedding=entry.embedding,
                       embedding_model=os.environ.get('NOESIS_EMBEDDING_MODEL', 'embeddinggemma'),
                       embedding_provider=os.environ.get('NOESIS_EMBEDDING_PROVIDER', 'ollama'),
                       embedding_dimensions=VECTOR_DIMENSION).consume()
                statement = entry.statement
                if statement is None:
                    continue
                if 'bnode' in (statement.subject_kind, statement.object_kind):
                    statement = replace(statement, blank_node_scope=revision_key)
                scope = statement.blank_node_scope or tenant_key
                statement_key = key_for(scope, statement.key)
                claim_key = key_for(evidence_key, statement_key)
                tx.run('''MERGE (st:Statement {key: $key})
                    SET st.tenant_key = $tenant_key, st.subject_value = $subject,
                        st.subject_kind = $subject_kind, st.object_kind = $object_kind,
                        st.blank_node_scope = $blank_node_scope,
                        st.predicate_iri = $predicate, st.object_value = $object,
                        st.object_is_literal = $is_literal,
                        st.datatype_iri = $datatype_iri, st.language = $language''',
                       key=statement_key, tenant_key=tenant_key,
                       subject=statement.subject, predicate=statement.predicate,
                       object=statement.object, is_literal=statement.object_is_literal,
                       datatype_iri=statement.datatype_iri, language=statement.language,
                       subject_kind=statement.subject_kind, object_kind=statement.object_kind,
                       blank_node_scope=statement.blank_node_scope).consume()
                tx.run('''MATCH (st:Statement {key: $statement_key})
                    MERGE (subject:Entity {key: $subject_key})
                    SET subject.value = $subject_value, subject.kind = $subject_kind,
                        subject.tenant_key = $tenant_key
                    MERGE (st)-[:SUBJECT]->(subject)''',
                       statement_key=statement_key,
                       subject_key=key_for(scope, statement.subject_kind, statement.subject),
                       subject_value=statement.subject, subject_kind=statement.subject_kind,
                       tenant_key=tenant_key).consume()
                if not statement.object_is_literal:
                    tx.run('''MATCH (st:Statement {key: $statement_key})-[:SUBJECT]->(subject:Entity)
                        MERGE (object:Entity {key: $object_key})
                        SET object.value = $object_value, object.kind = $object_kind,
                            object.tenant_key = $tenant_key
                        MERGE (st)-[:OBJECT]->(object)
                        MERGE (subject)-[:RDF_RELATION {statement_key: $statement_key}]->(object)
                        SET subject.tenant_key = $tenant_key''',
                           statement_key=statement_key,
                           object_key=key_for(scope, statement.object_kind, statement.object),
                           object_value=statement.object, object_kind=statement.object_kind,
                           tenant_key=tenant_key).consume()
                    tx.run('''MATCH ()-[rel:RDF_RELATION {statement_key: $statement_key}]->()
                        SET rel.predicate_iri = $predicate''',
                           statement_key=statement_key, predicate=statement.predicate).consume()
                tx.run('''MATCH (r:SourceRevision {key: $revision_key}),
                         (e:Evidence {key: $evidence_key}),
                         (st:Statement {key: $statement_key}),
                         (o:OntologyVersion {key: $ontology_key})
                    MERGE (c:Claim {key: $claim_key})
                    SET c.tenant_key = $tenant_key, c.status = 'extracted'
                    MERGE (r)-[:HAS_CLAIM]->(c)
                    MERGE (c)-[:SUPPORTED_BY]->(e)
                    MERGE (c)-[:ASSERTS]->(st)
                    MERGE (c)-[:MAPPED_UNDER]->(o)''',
                       revision_key=revision_key, evidence_key=evidence_key,
                       statement_key=statement_key, ontology_key=ontology_key,
                       claim_key=claim_key, tenant_key=tenant_key).consume()
            obsolete = [row['key'] for row in tx.run('''MATCH (st:Statement {tenant_key: $tenant_key})
                WHERE NOT (st)<-[:ASSERTS]-(:Claim) RETURN st.key AS key''', tenant_key=tenant_key)]
            if obsolete:
                tx.run('MATCH ()-[rel:RDF_RELATION]->() WHERE rel.statement_key IN $keys DELETE rel',
                       keys=obsolete).consume()
                tx.run('MATCH (st:Statement) WHERE st.key IN $keys DETACH DELETE st',
                       keys=obsolete).consume()
            tx.run('MATCH (r:SourceRevision {key: $key}) SET r.ingested = true',
                   key=revision_key).consume()
            return True

        with _driver() as driver, driver.session() as session:
            return session.execute_write(write)

    def add_proposal_claim(self, proposal):
        """Publish a reviewed mapping only against still-active source evidence."""
        tenant_key = str(proposal.tenant.graph_id)
        source = proposal.source_revision
        revision_key = key_for(tenant_key, source.source_id, source.revision)
        ontology_key = key_for(tenant_key, 'ontology', proposal.ontology_version.number)
        statement = RDFStatement(**proposal.statement_data)
        statement_key = key_for(tenant_key, statement.key)
        source_evidence_key = key_for(revision_key, proposal.line_number)
        evidence_key = key_for(revision_key, 'proposal', proposal.fingerprint)
        claim_key = key_for(evidence_key, statement_key)

        def write(tx):
            current = tx.run('''MATCH (r:SourceRevision {key: $revision_key})-[:HAS_EVIDENCE]->(e:Evidence {key: $evidence_key})
                WHERE r.deleted = false AND e.active = true AND r.ontology_key = $ontology_key
                RETURN r.key AS key''', revision_key=revision_key,
                evidence_key=source_evidence_key, ontology_key=ontology_key).single()
            if current is None:
                raise ValueError('This source revision is no longer current; extract again.')
            tx.run('''MATCH (r:SourceRevision {key:$revision_key})-[:HAS_EVIDENCE]->(e:Evidence)
                WHERE e.line_number >= $first AND e.line_number <= $last
                SET e.mapped=true''', revision_key=revision_key,
                first=proposal.line_number,
                last=proposal.line_number + proposal.evidence.count('\n')).consume()
            tx.run('''MATCH (r:SourceRevision {key:$revision_key})-[:HAS_EVIDENCE]->(original:Evidence {key:$original_key})
                SET original.mapped=true
                MERGE (e:Evidence {key:$evidence_key})
                SET e.tenant_key=$tenant_key, e.active=true, e.mapped=true,
                    e.line_number=$line_number, e.text=$text, e.anchor=$anchor,
                    e.chunk_key=$chunk_key, e.context_json=$context,
                    e.embedding=original.embedding, e.embedding_model=original.embedding_model,
                    e.embedding_provider=original.embedding_provider,
                    e.embedding_dimensions=original.embedding_dimensions
                MERGE (r)-[:HAS_EVIDENCE]->(e)''',
                revision_key=revision_key, original_key=source_evidence_key, evidence_key=evidence_key,
                tenant_key=tenant_key, line_number=proposal.line_number, text=proposal.evidence,
                anchor=proposal.anchor, chunk_key=proposal.chunk_key,
                context=json.dumps({'start':proposal.start, 'end':proposal.end, 'mapping_proposal':proposal.pk})).consume()
            tx.run('''MERGE (st:Statement {key: $key})
                SET st.tenant_key=$tenant_key, st.subject_value=$subject,
                    st.subject_kind=$subject_kind, st.predicate_iri=$predicate,
                    st.object_value=$object, st.object_is_literal=$literal,
                    st.object_kind=$object_kind, st.datatype_iri=$datatype,
                    st.language=$language, st.blank_node_scope=$scope''',
                key=statement_key, tenant_key=tenant_key, subject=statement.subject,
                subject_kind=statement.subject_kind, predicate=statement.predicate,
                object=statement.object, literal=statement.object_is_literal,
                object_kind=statement.object_kind, datatype=statement.datatype_iri,
                language=statement.language, scope=statement.blank_node_scope).consume()
            tx.run('''MATCH (st:Statement {key:$statement_key})
                MERGE (subject:Entity {key:$subject_key})
                SET subject.value=$subject, subject.kind=$subject_kind, subject.tenant_key=$tenant_key
                MERGE (st)-[:SUBJECT]->(subject)''',
                statement_key=statement_key, subject_key=key_for(tenant_key, statement.subject_kind, statement.subject),
                subject=statement.subject, subject_kind=statement.subject_kind, tenant_key=tenant_key).consume()
            if not statement.object_is_literal:
                tx.run('''MATCH (st:Statement {key:$statement_key})-[:SUBJECT]->(subject:Entity)
                    MERGE (object:Entity {key:$object_key})
                    SET object.value=$object, object.kind=$object_kind, object.tenant_key=$tenant_key
                    MERGE (st)-[:OBJECT]->(object)
                    MERGE (subject)-[rel:RDF_RELATION {statement_key:$statement_key}]->(object)
                    SET rel.predicate_iri=$predicate''',
                    statement_key=statement_key, object_key=key_for(tenant_key, statement.object_kind, statement.object),
                    object=statement.object, object_kind=statement.object_kind,
                    tenant_key=tenant_key, predicate=statement.predicate).consume()
            tx.run('''MATCH (r:SourceRevision {key:$revision_key}),
                    (e:Evidence {key:$evidence_key}), (st:Statement {key:$statement_key}),
                    (o:OntologyVersion {key:$ontology_key})
                SET e.mapped=true
                MERGE (c:Claim {key:$claim_key})
                SET c.tenant_key=$tenant_key, c.status='extracted'
                MERGE (r)-[:HAS_CLAIM]->(c)
                MERGE (c)-[:ASSERTS]->(st)
                MERGE (c)-[:SUPPORTED_BY]->(e)
                MERGE (c)-[:MAPPED_UNDER]->(o)''', revision_key=revision_key,
                evidence_key=evidence_key, statement_key=statement_key,
                ontology_key=ontology_key, claim_key=claim_key, tenant_key=tenant_key).consume()
        with _driver() as driver, driver.session() as session:
            session.execute_write(write)

    def delete_source(self, tenant, source_id):
        """Tombstone every revision and withdraw claims and vectors for a source item."""
        def delete(tx):
            row = tx.run('''MATCH (r:SourceRevision {tenant_key: $tenant_key, source_id: $source_id})
                OPTIONAL MATCH (r)-[:HAS_CLAIM]->(c:Claim) DETACH DELETE c
                WITH DISTINCT r
                OPTIONAL MATCH (r)-[:HAS_EVIDENCE]->(e:Evidence)
                FOREACH (_ IN CASE WHEN e IS NULL THEN [] ELSE [1] END | SET e.active = false)
                SET r.deleted = true, r.ingested = true RETURN count(r) AS deleted''',
                         tenant_key=str(tenant.graph_id), source_id=source_id).single()
            keys = [result['key'] for result in tx.run('''MATCH (st:Statement {tenant_key: $tenant_key})
                WHERE NOT (st)<-[:ASSERTS]-(:Claim) RETURN st.key AS key''',
                                                       tenant_key=str(tenant.graph_id))]
            if keys:
                tx.run('MATCH ()-[rel:RDF_RELATION]->() WHERE rel.statement_key IN $keys DELETE rel',
                       keys=keys).consume()
                tx.run('MATCH (st:Statement) WHERE st.key IN $keys DETACH DELETE st', keys=keys).consume()
            return row['deleted']
        with _driver() as driver, driver.session() as session:
            return session.execute_write(delete)

    def withdraw_proposal_claims(self, tenant, proposal_ids):
        """Withdraw only evidence originating from invalidated mapping proposals."""
        tenant_key = str(tenant.graph_id)
        proposal_ids = set(proposal_ids)
        def write(tx):
            keys = [row['key'] for row in tx.run('''MATCH (e:Evidence {tenant_key:$tenant_key})
                RETURN e.key AS key,e.context_json AS context''', tenant_key=tenant_key)
                if json.loads(row['context'] or '{}').get('mapping_proposal') in proposal_ids]
            if not keys:
                return
            tx.run('''MATCH (c:Claim {tenant_key:$tenant_key})-[:SUPPORTED_BY]->(e:Evidence)
                WHERE e.key IN $keys DETACH DELETE c''', tenant_key=tenant_key, keys=keys).consume()
            tx.run('MATCH(e:Evidence) WHERE e.key IN $keys SET e.active=false', keys=keys).consume()
            self._clean_orphans(tx, tenant_key)
        with _driver() as driver, driver.session() as session:
            session.execute_write(write)

    @staticmethod
    def _clean_orphans(tx, tenant_key):
        keys = [row['key'] for row in tx.run('''MATCH (st:Statement {tenant_key:$tenant_key})
            WHERE NOT (st)<-[:ASSERTS]-(:Claim) RETURN st.key AS key''', tenant_key=tenant_key)]
        if keys:
            tx.run('MATCH ()-[rel:RDF_RELATION]->() WHERE rel.statement_key IN $keys DELETE rel', keys=keys).consume()
            tx.run('MATCH(st:Statement) WHERE st.key IN $keys DETACH DELETE st', keys=keys).consume()
        tx.run('''MATCH(e:Entity {tenant_key:$tenant_key}) WHERE NOT (e)--() DETACH DELETE e''',
               tenant_key=tenant_key).consume()

    def purge_source(self, tenant, source_id, *, revision=None):
        """Scrub source evidence and vectors, including historical revisions.

        Keep an empty Evidence tombstone instead of deleting a vector-indexed
        node. Memgraph can retain a deleted node in its vector index until the
        index refreshes; removing its embedding first makes the purge immediate
        and keeps later vector searches healthy.
        """
        tenant_key = str(tenant.graph_id)
        def write(tx):
            tx.run('''MATCH(r:SourceRevision {tenant_key:$tenant_key, source_id:$source_id})
                -[rel:HAS_EVIDENCE]->(e:Evidence)
                WHERE $revision IS NULL OR r.revision=$revision
                SET e.active=false, e.text='', e.anchor='', e.context_json='{}',
                    e.mapped=false, e.embedding=null
                DELETE rel''', tenant_key=tenant_key, source_id=source_id,
                revision=revision).consume()
            tx.run('''MATCH(r:SourceRevision {tenant_key:$tenant_key, source_id:$source_id})
                -[:HAS_CLAIM]->(c:Claim)
                WHERE $revision IS NULL OR r.revision=$revision DETACH DELETE c''',
                tenant_key=tenant_key, source_id=source_id, revision=revision).consume()
            tx.run('''MATCH(r:SourceRevision {tenant_key:$tenant_key,source_id:$source_id})
                WHERE $revision IS NULL OR r.revision=$revision
                DETACH DELETE r''', tenant_key=tenant_key, source_id=source_id, revision=revision).consume()
            self._clean_orphans(tx, tenant_key)
        with _driver() as driver, driver.session() as session:
            session.execute_write(write)

    def claims_for_revision(self, tenant, source_id, revision):
        revision_key = key_for(str(tenant.graph_id), source_id, revision)
        query = f'''MATCH (r:SourceRevision {{key: $revision_key}})-[:HAS_CLAIM]->(c:Claim)
            MATCH (c)-[:ASSERTS]->(st:Statement)
            MATCH (c)-[:SUPPORTED_BY]->(e:Evidence)
            MATCH (c)-[:MAPPED_UNDER]->(o:OntologyVersion)
            RETURN {CLAIM_FIELDS} ORDER BY e.line_number'''
        with _driver() as driver, driver.session() as session:
            return [_claim_from_row(row) for row in session.run(query, revision_key=revision_key)]

    def unmapped_for_revision(self, tenant, source_id, revision):
        revision_key = key_for(str(tenant.graph_id), source_id, revision)
        with _driver() as driver, driver.session() as session:
            rows = session.run('''MATCH (r:SourceRevision {key: $key})-[:HAS_EVIDENCE]->(e:Evidence)
                WHERE e.mapped = false
                RETURN e.line_number AS line_number, e.text AS text, e.anchor AS anchor,
                       e.context_json AS context_json, e.chunk_key AS chunk_key
                ORDER BY e.line_number''', key=revision_key)
            return [EvidenceView(row['line_number'], row['text'], row['anchor'], False,
                                 json.loads(row['context_json'] or '{}'), row['chunk_key'] or '')
                    for row in rows]

    def graph_search(self, tenant, predicate):
        query = f'''MATCH (subject:Entity {{tenant_key: $tenant_key}})
            -[rel:RDF_RELATION {{predicate_iri: $predicate}}]->(object:Entity)
            MATCH (c:Claim {{tenant_key: $tenant_key}})-[:ASSERTS]->
                (st:Statement {{key: rel.statement_key}})
            MATCH (c)-[:SUPPORTED_BY]->(e:Evidence)
            MATCH (c)-[:MAPPED_UNDER]->(o:OntologyVersion)
            MATCH (r:SourceRevision)-[:HAS_CLAIM]->(c)
            RETURN {CLAIM_FIELDS} ORDER BY e.line_number'''
        with _driver() as driver, driver.session() as session:
            return [_claim_from_row(row) for row in session.run(
                query, tenant_key=str(tenant.graph_id), predicate=predicate)]

    def all_claims(self, tenant):
        """Current source claims for a tenant, retaining all evidence for review."""
        query = f'''MATCH (r:SourceRevision {{tenant_key: $tenant_key}})-[:HAS_CLAIM]->(c:Claim)
            MATCH (c)-[:ASSERTS]->(st:Statement)
            MATCH (c)-[:SUPPORTED_BY]->(e:Evidence)
            MATCH (c)-[:MAPPED_UNDER]->(o:OntologyVersion)
            WHERE r.deleted = false AND e.active = true
            RETURN {CLAIM_FIELDS} ORDER BY r.source_id, e.line_number'''
        with _driver() as driver, driver.session() as session:
            return [_claim_from_row(row) for row in session.run(
                query, tenant_key=str(tenant.graph_id))]

    def text_search(self, tenant, terms, limit=20):
        """Find current evidence using bound literal search terms."""
        query = '''MATCH (e:Evidence {tenant_key: $tenant_key})
            WHERE e.active = true AND any(term IN $terms WHERE toLower(e.text) CONTAINS term)
            RETURN e.line_number AS line_number, e.text AS text, e.anchor AS anchor,
                   e.mapped AS mapped, e.context_json AS context_json, e.chunk_key AS chunk_key
            ORDER BY e.anchor LIMIT $limit'''
        with _driver() as driver, driver.session() as session:
            return [EvidenceView(row['line_number'], row['text'], row['anchor'], row['mapped'],
                                 json.loads(row['context_json'] or '{}'), row['chunk_key'] or '')
                    for row in session.run(query, tenant_key=str(tenant.graph_id),
                                           terms=sorted(terms), limit=limit)]

    def vector_search(self, tenant, query_vector, limit=10):
        # The index is global. Fetch its full local capacity before tenant filtering.
        query = '''CALL vector_search.search('evidence_embedding', 10000, $embedding)
            YIELD node, similarity
            WITH node, similarity WHERE node.tenant_key = $tenant_key AND node.active = true
                AND node.embedding_model = $embedding_model
                AND node.embedding_provider = $embedding_provider
                AND node.embedding_dimensions = $embedding_dimensions
            RETURN node.line_number AS line_number, node.text AS text,
                   node.anchor AS anchor, node.mapped AS mapped,
                   node.context_json AS context_json, node.chunk_key AS chunk_key,
                   similarity AS similarity
            ORDER BY similarity DESC LIMIT $limit'''
        with _driver() as driver, driver.session() as session:
            rows = session.run(query, embedding=query_vector,
                               tenant_key=str(tenant.graph_id), limit=limit,
                               embedding_model=os.environ.get('NOESIS_EMBEDDING_MODEL', 'embeddinggemma'),
                               embedding_provider=os.environ.get('NOESIS_EMBEDDING_PROVIDER', 'ollama'),
                               embedding_dimensions=VECTOR_DIMENSION)
            return [(row['similarity'], EvidenceView(row['line_number'], row['text'],
                                                     row['anchor'], row['mapped'],
                                                     json.loads(row['context_json'] or '{}'),
                                                     row['chunk_key'] or ''))
                    for row in rows]

    def count(self, tenant, label):
        if label not in LABELS:
            raise ValueError('Unknown graph label')
        with _driver() as driver, driver.session() as session:
            active = ' AND n.active = true' if label == 'Evidence' else ''
            return session.run(f'MATCH (n:{label} {{tenant_key: $tenant_key}}) '
                               f'WHERE true{active} RETURN count(n) AS count',
                               tenant_key=str(tenant.graph_id)).single()['count']
