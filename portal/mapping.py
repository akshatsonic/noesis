"""Pending ontology mappings and explicitly reviewed graph publication."""
from django.db import transaction
from django.utils import timezone

from .graph import GraphStore, RDFStatement, key_for
from .models import MappingProposal, SourceRevision


def propose(tenant, ontology, item, chunks):
    return generate_proposals(tenant, ontology, item, chunks)


def generate_proposals(tenant, ontology, item, chunks):
    from .extraction import extract_proposals
    row = SourceRevision.objects.get(tenant=tenant, source_id=item.source_id, revision=item.revision)
    if row.deleted or row.ontology_version_id != ontology.pk or not ontology.active:
        raise ValueError('Choose the current source revision and active ontology.')
    candidates = extract_proposals(tenant, ontology, item, chunks)
    locations = {}
    line = 1
    for chunk in chunks:
        locations[chunk.key] = (chunk, line)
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
            proposals.append(proposal)
            auto_approve(proposal)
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
    return proposal
