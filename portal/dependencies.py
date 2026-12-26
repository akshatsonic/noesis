"""Explicit extraction support and selective, durable reconsideration triggers."""
import hashlib
import re
from urllib.parse import unquote

from django.utils import timezone

from .dependency_models import ExtractionRun, MappingDependency, ProposalProvenance, ReconsiderationJob
from .graph import key_for

UNRESOLVED = {'empty', 'unresolved', 'failed'}
STOP_WORDS = {'the', 'and', 'are', 'there', 'this', 'that', 'with', 'from', 'for', 'has', 'have', 'was', 'were', 'not', 'only', 'into', 'then'}


def entity_names(text):
    return {word for word in re.findall(r'[\w-]+', text.casefold()) if len(word) > 2 and word not in STOP_WORDS}


def record_not_attempted(tenant, ontology, item, chunks):
    from .models import SourceRevision
    source = SourceRevision.objects.get(tenant=tenant, source_id=item.source_id, revision=item.revision)
    for chunk in chunks:
        if not ExtractionRun.objects.filter(source_revision=source, ontology_version=ontology, chunk_key=chunk.key).exists():
            ExtractionRun.objects.create(tenant=tenant, source_revision=source, ontology_version=ontology,
                chunk_key=chunk.key, chunk_hash=hashlib.sha256(chunk.text.encode()).hexdigest(), chunk_text=chunk.text,
                chunk_anchor=chunk.anchor, chunk_context=dict(chunk.context), status='not_attempted',
                reason='extraction_not_requested', confidence_threshold=tenant.mapping_confidence_threshold)


def chunk_needs_extraction(tenant, source_revision, chunk_key):
    run = ExtractionRun.objects.filter(tenant=tenant, source_revision=source_revision, chunk_key=chunk_key).order_by('-pk').first()
    return run is None or run.status == 'not_attempted'


def start_run(tenant, ontology, item, chunk, configuration, context_dependencies):
    from .models import SourceRevision
    source = SourceRevision.objects.filter(tenant=tenant, source_id=item.source_id, revision=item.revision).first()
    if source is None:
        return None
    run = ExtractionRun.objects.create(tenant=tenant, source_revision=source, ontology_version=ontology,
        chunk_key=chunk.key, chunk_hash=hashlib.sha256(chunk.text.encode()).hexdigest(), chunk_text=chunk.text,
        chunk_anchor=chunk.anchor, chunk_context=dict(chunk.context), status='running',
        model=configuration.get('model', ''), provider=configuration.get('provider', ''),
        extractor_version=configuration.get('extractor_version', ''), prompt_version=configuration.get('prompt_version', ''),
        configuration=configuration, context_dependencies=context_dependencies,
        context_fingerprint=key_for(context_dependencies), confidence_threshold=tenant.mapping_confidence_threshold)
    dependencies = [('ontology', str(ontology.pk), {'number': ontology.number}),
                    ('source', source.source_id, {'revision': source.revision}),
                    ('chunk', f'{source.source_id}:{chunk.key}', {'hash': run.chunk_hash})]
    dependencies.extend(('entity_name', name, {}) for name in entity_names(chunk.text))
    for context in context_dependencies:
        if context.get('source_id'):
            dependencies.append(('context_source', context['source_id'], {'revision': context.get('revision', '')}))
        if context.get('statement_key'):
            dependencies.append(('claim', context['statement_key'], {'source_id': context.get('source_id', '')}))
        dependencies.extend(('entity', iri, {}) for iri in context.get('entity_iris', []))
        dependencies.extend(('entity_decision', str(pk), {}) for pk in context.get('decision_ids', []))
    for kind, target, snapshot in dependencies:
        MappingDependency.objects.get_or_create(tenant=tenant, run=run, kind=kind, target_key=target, defaults={'snapshot': snapshot})
    return run


def finish_run(run, status, reason='', detail='', candidates=None, model_version=''):
    if run is None:
        return
    run.status, run.reason, run.detail = status, reason, detail
    run.candidates = candidates if candidates is not None else []
    run.model_version = model_version
    run.finished_at = timezone.now()
    run.save(update_fields=['status', 'reason', 'detail', 'candidates', 'model_version', 'finished_at'])


def failure_reason(exc):
    text = str(exc).casefold()
    if 'predicate' in text or 'ontology class' in text or 'object kind' in text:
        return 'unsupported_property'
    if 'evidence' in text or 'subject' in text or 'object is not present' in text:
        return 'invalid_evidence'
    if isinstance(exc, PermissionError):
        return 'destination_not_approved'
    return 'extraction_failed'


def _latest(runs):
    seen = set()
    for run in runs.order_by('-pk'):
        identity = (run.source_revision.source_id, run.chunk_key, run.ontology_version_id)
        if identity not in seen:
            seen.add(identity)
            yield run


def enqueue(tenant, dependencies, kind, snapshot, *, include_mapped=False, dependency_revision=None):
    from django.db.models import Q
    query = Q(pk__in=[])
    for dependency_kind, target in dependencies:
        query |= Q(dependencies__kind=dependency_kind, dependencies__target_key=str(target))
    if not dependencies:
        return []
    if dependency_revision is not None:
        query &= Q(dependencies__snapshot__revision=dependency_revision)
    runs = ExtractionRun.objects.filter(tenant=tenant).filter(query).distinct().select_related('source_revision', 'ontology_version')
    jobs = []
    for run in _latest(runs):
        latest = ExtractionRun.objects.filter(tenant=tenant,
            source_revision__source_id=run.source_revision.source_id,
            ontology_version_id=run.ontology_version_id, chunk_key=run.chunk_key).order_by('-pk').first()
        if latest is None or latest.pk != run.pk:
            continue
        if run.status not in UNRESOLVED and not (include_mapped and run.status in ('mapped', 'pending', 'validated')):
            continue
        if run.source_revision.deleted or not run.ontology_version.active:
            continue
        job, _ = ReconsiderationJob.objects.get_or_create(tenant=tenant, run=run, trigger_key=key_for(kind, snapshot),
            defaults={'trigger_kind': kind, 'trigger_snapshot': snapshot})
        jobs.append(job)
    return jobs


def notify_claim_change(tenant, proposal):
    statement = proposal.statement_data
    names = set()
    for term in (statement.get('subject', ''), statement.get('object', '')):
        names |= entity_names(unquote(term.rsplit('/', 1)[-1].rsplit('#', 1)[-1]))
    return enqueue(tenant, [('entity_name', name) for name in names], 'new_claim',
        {'proposal_id': proposal.pk, 'source_id': proposal.source_revision.source_id,
         'revision': proposal.source_revision.revision, 'statement_key': key_for(statement)})


def notify_entity_change(tenant, mention_iris, decision_id):
    names = set()
    for iri in mention_iris:
        names |= entity_names(unquote(iri.rsplit('/', 1)[-1].rsplit('#', 1)[-1]))
    return enqueue(tenant, [('entity_name', name) for name in names] + [('entity', iri) for iri in mention_iris],
        'entity_resolution', {'decision_id': decision_id, 'mentions': sorted(mention_iris)})


def notify_source_change(tenant, source_id, revision, event='updated'):
    jobs = enqueue(tenant, [('context_source', source_id)], 'source_' + event,
                   {'source_id': source_id, 'revision': revision}, include_mapped=True)
    invalidate_automatic_dependents(tenant, jobs)
    ReconsiderationJob.objects.filter(tenant=tenant, run__source_revision__source_id=source_id,
        status__in=['pending', 'failed']).exclude(run__source_revision__revision=revision).update(
            status='stale', finished_at=timezone.now(), last_error='Source revision superseded.')
    if event != 'deleted':
        from .graph import GraphStore
        from .governance import effective_claims
        names = set()
        for claim in effective_claims(tenant, GraphStore().all_claims(tenant)):
            if claim.source_revision.source_id == source_id and claim.source_revision.revision == revision:
                _, separator, value = claim.evidence.text.partition(':')
                if separator:
                    names |= entity_names(value)
                else:
                    names |= entity_names(unquote(claim.statement.subject.rsplit('/', 1)[-1]))
                    if not claim.statement.object_is_literal and not claim.statement.predicate.endswith('#type'):
                        names |= entity_names(unquote(claim.statement.object.rsplit('/', 1)[-1]))
        jobs += enqueue(tenant, [('entity_name', name) for name in names], 'source_assertion',
                        {'source_id': source_id, 'revision': revision})
    return jobs


def invalidate_automatic_dependents(tenant, jobs):
    from .graph import GraphStore
    from .models import MappingProposal
    run_ids = [job.run_id for job in jobs]
    ids = list(ProposalProvenance.objects.filter(run_id__in=run_ids,
        proposal__tenant=tenant, proposal__status='auto_approved').values_list('proposal_id', flat=True))
    if ids:
        GraphStore().withdraw_proposal_claims(tenant, ids)
        MappingProposal.objects.filter(tenant=tenant, pk__in=ids).update(status='context_stale')
        ProposalProvenance.objects.filter(proposal_id__in=ids).update(publication='context_stale')


def notify_review_change(tenant, decision):
    dependencies = [('claim', decision.statement_key)] if decision.statement_key else []
    jobs = enqueue(tenant, dependencies, 'claim_review', {'decision_id': decision.pk,
                   'kind': decision.kind}, include_mapped=True)
    invalidate_automatic_dependents(tenant, jobs)
    names = entity_names(unquote(decision.subject.rsplit('/', 1)[-1]))
    return jobs + enqueue(tenant, [('entity_name', name) for name in names], 'claim_review',
                         {'decision_id': decision.pk, 'kind': decision.kind})


def notify_ontology_change(tenant, old_ontology_id, new_ontology_id):
    if old_ontology_id is None:
        return []
    # A changed schema needs the impact/rebuild workflow; never blindly publish
    # against an obsolete source ontology through the reconsideration worker.
    ReconsiderationJob.objects.filter(tenant=tenant, run__ontology_version_id=old_ontology_id,
        status__in=['pending', 'failed']).update(status='stale', finished_at=timezone.now(),
            last_error='Ontology changed; inspect impact and reindex affected sources.')
    return []


def _sanitize(tenant, source_id, revision=None):
    runs = ExtractionRun.objects.filter(tenant=tenant, source_revision__source_id=source_id)
    if revision is not None:
        runs = runs.filter(source_revision__revision=revision)
    runs.update(chunk_text='', chunk_anchor='', chunk_context={}, candidates=[], detail='', context_dependencies=[], status='expired', reason='evidence_deleted')
    MappingDependency.objects.filter(tenant=tenant, run__in=runs).delete()
    ReconsiderationJob.objects.filter(tenant=tenant, run__in=runs).update(status='stale',
        last_error='', trigger_snapshot={}, finished_at=timezone.now())
    # Context copied from the deleted source is content too, even in another
    # source's audit trail. Keep dependency IDs but erase the retained quotation.
    for other in ExtractionRun.objects.filter(tenant=tenant).exclude(pk__in=runs):
        cleaned = [entry for entry in other.context_dependencies if not (
            entry.get('source_id') == source_id and (revision is None or entry.get('revision') == revision))]
        if len(cleaned) != len(other.context_dependencies):
            other.context_dependencies = cleaned
            other.context_fingerprint = key_for(cleaned)
            other.save(update_fields=['context_dependencies', 'context_fingerprint'])
    dependencies = MappingDependency.objects.filter(tenant=tenant, kind='context_source', target_key=source_id)
    if revision is not None:
        dependencies = dependencies.filter(snapshot__revision=revision)
    dependencies.update(snapshot={})
    for job in ReconsiderationJob.objects.filter(tenant=tenant):
        if job.trigger_snapshot.get('source_id') == source_id and (
                revision is None or job.trigger_snapshot.get('revision') == revision):
            job.trigger_snapshot = {}
            job.last_error = ''
            job.save(update_fields=['trigger_snapshot', 'last_error'])


def sanitize_source(tenant, source_id):
    _sanitize(tenant, source_id)


def sanitize_revision(tenant, source_revision):
    if source_revision.tenant_id != tenant.pk:
        raise ValueError('Source revision does not belong to this tenant.')
    _sanitize(tenant, source_revision.source_id, source_revision.revision)


def notify_revision_expiry(tenant, source_revision):
    if source_revision.tenant_id != tenant.pk:
        raise ValueError('Source revision does not belong to this tenant.')
    jobs = enqueue(tenant, [('context_source', source_revision.source_id)], 'context_revision_expired',
        {'source_id': source_revision.source_id, 'revision': source_revision.revision},
        include_mapped=True, dependency_revision=source_revision.revision)
    invalidate_automatic_dependents(tenant, jobs)
    return jobs
