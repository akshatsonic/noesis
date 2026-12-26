"""Pending ontology mappings and explicitly reviewed graph publication."""
from django.db import transaction
from django.utils import timezone

from .graph import GraphStore, RDFStatement, key_for
from .models import MappingProposal, SourceRevision
from .dependency_models import ExtractionRun, ProposalProvenance


def propose(tenant, ontology, item, chunks):
    return generate_proposals(tenant, ontology, item, chunks)


def generate_proposals(tenant, ontology, item, chunks):
    from .extraction import extract_proposals
    row = SourceRevision.objects.get(tenant=tenant, source_id=item.source_id, revision=item.revision)
    if row.deleted or row.ontology_version_id != ontology.pk or not ontology.active:
        raise ValueError('Choose the current source revision and active ontology.')
    chunks = tuple(chunks)
    started = timezone.now()
    try:
        candidates = extract_proposals(tenant, ontology, item, chunks)
    except Exception:
        ExtractionRun.objects.filter(tenant=tenant, source_revision=row, created_at__gte=started,
            status='validated').update(status='unresolved', reason='batch_not_published',
                detail='Another chunk failed validation; no candidates in this request were published.')
        raise
    locations = {}
    line = 1
    for chunk in chunks:
        locations[chunk.key] = (chunk, int(chunk.context.get('_evidence_line', line)))
        line += len(chunk.text.splitlines() or [chunk.text])
    proposals = []
    with transaction.atomic():
        MappingProposal.objects.filter(tenant=tenant, source_revision__source_id=item.source_id, status='pending').exclude(source_revision=row, ontology_version=ontology).update(status='stale')
        for candidate in candidates:
            chunk, first_line = locations[candidate['chunk_key']]
            start, end = candidate['start'], candidate['end']
            statement = RDFStatement(**candidate['statement_data'])
            if chunk.text[start:end] != candidate['evidence']:
                raise ValueError('Proposal evidence must be an exact source substring.')
            number = first_line + chunk.text[:start].count('\n')
            proposal, _ = MappingProposal.objects.get_or_create(tenant=tenant, source_revision=row,
                ontology_version=ontology, fingerprint=key_for(statement.key, chunk.key, start, end),
                defaults=dict(statement_data=statement.__dict__, evidence=candidate['evidence'],
                    anchor=chunk.anchor, chunk_key=chunk.key, start=start, end=end,
                    line_number=number, confidence=candidate['confidence']))
            if proposal.status == 'context_stale':
                proposal.status, proposal.confidence = 'pending', candidate['confidence']
                proposal.reason, proposal.reviewed_at = '', None
                proposal.save(update_fields=['status', 'confidence', 'reason', 'reviewed_at'])
            proposals.append(proposal)
            if candidate.get('run_id'):
                run = ExtractionRun.objects.get(pk=candidate['run_id'], tenant=tenant, source_revision=row)
                provenance, created = ProposalProvenance.objects.get_or_create(proposal=proposal, defaults={'run': run})
                if not created and provenance.publication == 'context_stale':
                    provenance.run, provenance.publication = run, 'pending'
                    provenance.save(update_fields=['run', 'publication'])
            proposal = auto_approve(proposal)
            proposals[-1] = proposal
        for run in ExtractionRun.objects.filter(tenant=tenant, source_revision=row,
                created_at__gte=started, status='validated'):
            matching = [p for p in proposals if p.chunk_key == run.chunk_key]
            run.status = 'mapped' if any(p.status in ('approved', 'auto_approved') for p in matching) else 'pending'
            run.save(update_fields=['status'])
    return proposals


def auto_approve(proposal):
    threshold = proposal.tenant.mapping_confidence_threshold
    if proposal.status == 'pending' and proposal.confidence >= threshold:
        return decide(proposal, None, 'approve',
            f'Automatically approved: confidence {proposal.confidence:g} >= tenant threshold {threshold:g}.',
            automatic=True)
    return proposal


def decide(proposal, user, action, reason, *, automatic=False):
    if action not in ('approve', 'reject') or not reason.strip():
        raise ValueError('Choose approve or reject and provide a reason.')
    with transaction.atomic():
        proposal = MappingProposal.objects.select_for_update().select_related('source_revision', 'ontology_version', 'tenant').get(pk=proposal.pk)
        if proposal.status != 'pending':
            raise ValueError('This proposal has already been reviewed or is stale.')
        source = proposal.source_revision
        if source.deleted or not proposal.ontology_version.active:
            raise ValueError('The source or ontology has changed; extract new proposals.')
        if action == 'approve':
            GraphStore().add_proposal_claim(proposal)
        proposal.status = ('auto_approved' if automatic else 'approved') if action == 'approve' else 'rejected'
        proposal.reason = reason.strip()
        proposal.reviewed_by = user
        proposal.reviewed_at = timezone.now()
        proposal.save(update_fields=['status', 'reason', 'reviewed_by', 'reviewed_at'])
        provenance = ProposalProvenance.objects.filter(proposal=proposal).first()
        if provenance:
            provenance.publication = proposal.status
            provenance.publication_threshold = proposal.tenant.mapping_confidence_threshold if automatic else None
            provenance.published_at = proposal.reviewed_at
            provenance.save(update_fields=['publication', 'publication_threshold', 'published_at'])
            if action == 'approve':
                provenance.run.status = 'mapped'
                provenance.run.save(update_fields=['status'])
        if action == 'approve':
            from .dependencies import notify_claim_change
            notify_claim_change(proposal.tenant, proposal)
    return proposal


def carry_forward_proposals(old_revision, new_revision, unchanged):
    """Carry reviewed decisions for unchanged chunks without model or embedding calls."""
    from .dependency_models import MappingDependency
    copied = []
    for current_key, old_chunk in unchanged.items():
        old_key = old_chunk.key
        from .evidence_models import SourceChunk
        current_chunk = SourceChunk.objects.get(source_revision=new_revision, key=current_key)
        previous_run = ExtractionRun.objects.filter(source_revision=old_revision,
            chunk_key=old_key, ontology_version=new_revision.ontology_version).order_by('-pk').first()
        copied_run = None
        if previous_run:
            data = {field.attname: getattr(previous_run, field.attname)
                for field in ExtractionRun._meta.fields if field.name not in ('id', 'tenant', 'source_revision', 'created_at')}
            data.update(chunk_key=current_key, chunk_anchor=current_chunk.anchor, chunk_context=current_chunk.context,
                configuration={**previous_run.configuration, 'carried_from_run': previous_run.pk})
            copied_run = ExtractionRun.objects.create(tenant=new_revision.tenant, source_revision=new_revision, **data)
            for dependency in previous_run.dependencies.all():
                snapshot = ({**dependency.snapshot, 'revision': new_revision.revision}
                    if dependency.kind == 'source' else dependency.snapshot)
                MappingDependency.objects.get_or_create(tenant=new_revision.tenant, run=copied_run,
                    kind=dependency.kind, target_key=dependency.target_key, defaults={'snapshot': snapshot})
        proposals = MappingProposal.objects.filter(source_revision=old_revision, chunk_key=old_key,
            ontology_version=new_revision.ontology_version)
        for old in proposals:
            # Fetch current manifest to retain moved line locations and source links.
            offset = current_chunk.line_start - old_chunk.line_start
            snapshot = {field: getattr(old, field) for field in ('statement_data', 'evidence', 'start', 'end',
                'confidence', 'status', 'reason', 'reviewed_by_id', 'reviewed_at')}
            fingerprint = key_for(RDFStatement(**old.statement_data).key, current_key, old.start, old.end)
            proposal, created = MappingProposal.objects.get_or_create(tenant=new_revision.tenant,
                source_revision=new_revision, ontology_version=new_revision.ontology_version,
                fingerprint=fingerprint, defaults={**snapshot, 'anchor': current_chunk.anchor,
                    'chunk_key': current_key, 'line_number': old.line_number + offset})
            prior = ProposalProvenance.objects.filter(proposal=old).first()
            if prior:
                ProposalProvenance.objects.get_or_create(proposal=proposal, defaults={'run': copied_run or prior.run,
                    'assertion_kind': prior.assertion_kind, 'publication': prior.publication,
                    'publication_threshold': prior.publication_threshold, 'published_at': prior.published_at})
            if proposal.status in ('approved', 'auto_approved'):
                GraphStore().add_proposal_claim(proposal)
            copied.append(proposal)
    return copied
