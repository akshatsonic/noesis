"""Preview vocabulary changes without publishing an ontology or rebuilding data."""
from rdflib import OWL, RDF

from .models import MappingProposal, OntologyVersion
from .dependency_models import ExtractionRun
from .ontology import parse_ontology
from .graph import GraphStore


def _terms(graph):
    terms = {}
    for kind in (OWL.Class, OWL.ObjectProperty, OWL.DatatypeProperty):
        for term in graph.subjects(RDF.type, kind):
            terms[str(term)] = {
                'kind': str(kind),
                'definition': sorted((str(predicate), obj.n3()) for predicate, obj in graph.predicate_objects(term)),
            }
    return terms


def preview_ontology(tenant, rdf_text):
    proposed = _terms(parse_ontology(rdf_text))
    active = OntologyVersion.objects.filter(tenant=tenant, active=True).first()
    current = _terms(parse_ontology(active.rdf_text)) if active else {}
    added = sorted(proposed.keys() - current.keys())
    removed = sorted(current.keys() - proposed.keys())
    changed = sorted(term for term in current.keys() & proposed.keys() if current[term] != proposed[term])
    kind_changes = [term for term in changed if current[term]['kind'] != proposed[term]['kind']]
    affected = set(removed + changed)
    affected_claims = [claim for claim in GraphStore().all_claims(tenant)
        if claim.statement.predicate in affected or (
            claim.statement.predicate == str(RDF.type) and claim.statement.object in affected)]
    proposals = []
    for proposal in MappingProposal.objects.filter(tenant=tenant).select_related('source_revision'):
        statement = proposal.statement_data
        if statement.get('predicate') in affected or (
            statement.get('predicate') == str(RDF.type) and statement.get('object') in affected
        ):
            proposals.append(proposal)
    # The whole vocabulary is prompt context. Even an annotation-only change
    # can change extraction, so expose its full run impact rather than hide it.
    runs = ExtractionRun.objects.filter(tenant=tenant, ontology_version=active) if active else ExtractionRun.objects.none()
    changed_vocabulary = bool(added or removed or changed)
    full = bool(removed or kind_changes)
    return {
        'active': active, 'added': added, 'removed': removed, 'changed': changed,
        'kind_changes': kind_changes, 'affected_proposals': proposals,
        'affected_claims': affected_claims,
        'affected_sources': sorted({proposal.source_revision.source_id for proposal in proposals}
                                  | {claim.source_revision.source_id for claim in affected_claims}),
        'context_runs': runs.count() if changed_vocabulary else 0,
        'scope': 'full validation and rebuild' if full else 'selective reconsideration' if changed_vocabulary else 'no work',
        'reason': ('A declaration was removed or its kind changed; existing assertions must be validated against a rebuilt index.'
                   if full else 'The vocabulary used as extraction context changed; dependent mappings need reconsideration.'
                   if changed_vocabulary else 'The supported ontology declarations are unchanged.'),
    }
