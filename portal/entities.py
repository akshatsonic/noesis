"""Reviewed identity is a projection; source assertions and evidence stay intact."""
import uuid
from urllib.parse import unquote

from django.db import transaction
from rdflib.namespace import RDF

from .entity_models import EntityMention, EntityResolutionEvent, KnowledgeEntity
from .models import ReviewDecision


def _label(iri):
    return unquote(iri.rsplit('#', 1)[-1].rstrip('/').rsplit('/', 1)[-1])[:255]


def _references(claims):
    for claim in claims:
        statement = claim.statement
        if statement.subject_kind == 'iri':
            yield claim.source_revision.source_id, statement.subject
        if statement.object_kind == 'iri' and statement.predicate != str(RDF.type):
            yield claim.source_revision.source_id, statement.object


def sync_mentions(tenant, claims):
    """Register mentions idempotently without guessing that matching names agree."""
    for source_id, iri in set(_references(claims)):
        identifier = uuid.uuid5(tenant.graph_id, iri)
        entity, _ = KnowledgeEntity.objects.get_or_create(id=identifier,
            defaults={'tenant': tenant, 'label': _label(iri)})
        EntityMention.objects.get_or_create(tenant=tenant, source_id=source_id, iri=iri,
            defaults={'original_entity': entity, 'canonical_entity': entity})


def canonical_groups(decisions):
    parents = {}

    def root(value):
        while value in parents:
            value = parents[value]
        return value

    pairs = {}
    for decision in decisions:
        if decision.kind in ('link', 'separate'):
            pairs[tuple(sorted((decision.subject, decision.object)))] = decision.kind
    blocked = {pair for pair, kind in pairs.items() if kind == 'separate'}
    for (left, right), kind in pairs.items():
        if kind != 'link':
            continue
        a, b = root(left), root(right)
        if a != b and not any({root(x), root(y)} == {a, b} for x, y in blocked):
            parents[max(a, b)] = min(a, b)
    return root, {iri for pair, kind in pairs.items() if kind == 'link' for iri in pair}


def _reconcile(tenant, decisions):
    root, linked = canonical_groups(decisions)
    mentions = list(EntityMention.objects.filter(tenant=tenant).select_related('original_entity'))
    initial = {mention.iri: mention.original_entity_id for mention in mentions}
    for iri in {root(mention.iri) for mention in mentions}:
        identifier = uuid.uuid5(tenant.graph_id, iri)
        KnowledgeEntity.objects.get_or_create(id=identifier,
            defaults={'tenant': tenant, 'label': _label(iri)})
        initial.setdefault(iri, identifier)
    for mention in mentions:
        identifier = initial.get(root(mention.iri), mention.original_entity_id)
        if mention.canonical_entity_id != identifier:
            mention.canonical_entity_id = identifier
            mention.save(update_fields=['canonical_entity'])
    groups = {}
    for iri in linked:
        groups.setdefault(root(iri), set()).add(iri)
    active_roots = {representative for representative, group in groups.items() if len(group) > 1}
    return {iri: f'https://noesis.example/entity/{tenant.graph_id}/canonical/{initial[root(iri)]}'
            for iri in initial if root(iri) in active_roots and root(iri) in initial}


def resolver(tenant, claims, decisions=None):
    sync_mentions(tenant, claims)
    if decisions is None:
        decisions = list(ReviewDecision.objects.filter(tenant=tenant).order_by('pk'))
    mapping = _reconcile(tenant, decisions)
    return lambda iri: mapping.get(iri, iri)


def canonical_for_iri(tenant, iri):
    mapping = _reconcile(tenant, list(ReviewDecision.objects.filter(tenant=tenant).order_by('pk')))
    return mapping.get(iri, iri)


def _snapshot(tenant):
    return [{'source_id': mention.source_id, 'iri': mention.iri,
             'canonical_entity_id': str(mention.canonical_entity_id)}
            for mention in EntityMention.objects.filter(tenant=tenant).order_by('pk')]


def record_entity_decision(tenant, user, kind, left, right, reason, claims):
    if kind not in ('link', 'separate') or not reason.strip():
        raise ValueError('Choose link or separate and provide a reason.')
    references = {iri for _, iri in _references(claims)}
    if left == right or left not in references or right not in references:
        raise ValueError('Choose two distinct tenant entity references.')
    with transaction.atomic():
        # Serialize identity edits within a tenant, preserving the event order.
        type(tenant).objects.select_for_update().get(pk=tenant.pk)
        sync_mentions(tenant, claims)
        before = _snapshot(tenant)
        decision = ReviewDecision.objects.create(tenant=tenant, created_by=user,
            kind=kind, subject=left, object=right, reason=reason.strip())
        _reconcile(tenant, list(ReviewDecision.objects.filter(tenant=tenant).order_by('pk')))
        EntityResolutionEvent.objects.create(tenant=tenant, decision=decision,
            before=before, after=_snapshot(tenant))
    from .dependencies import notify_entity_change
    notify_entity_change(tenant, [left, right], decision.pk)
    return decision


def forget_source_mentions(tenant, source_id, *, keep_iris=()):
    """Withdraw source-specific mentions while retaining independently used identities."""
    with transaction.atomic():
        obsolete = EntityMention.objects.filter(tenant=tenant, source_id=source_id).exclude(iri__in=keep_iris)
        removed_iris = set(obsolete.values_list('iri', flat=True))
        obsolete.delete()
        supported_iris = set(EntityMention.objects.filter(tenant=tenant, iri__in=removed_iris)
                             .values_list('iri', flat=True))
        unsupported_iris = removed_iris - supported_iris
        # Identity review is itself derived knowledge. Withdraw decisions whose
        # references have lost their final source, retaining actor/time and event
        # IDs without retaining the removed source's names in the audit payload.
        for decision in ReviewDecision.objects.filter(tenant=tenant, kind__in=['link', 'separate']):
            if decision.subject in unsupported_iris or decision.object in unsupported_iris:
                decision.kind = 'source_deleted'
                decision.subject = decision.object = ''
                decision.reason = 'Identity decision withdrawn after source deletion.'
                decision.statement_data = {}
                decision.save(update_fields=['kind', 'subject', 'object', 'reason', 'statement_data'])
        for event in EntityResolutionEvent.objects.filter(tenant=tenant):
            before = [entry for entry in event.before if not (
                entry['source_id'] == source_id and entry['iri'] in removed_iris)]
            after = [entry for entry in event.after if not (
                entry['source_id'] == source_id and entry['iri'] in removed_iris)]
            if before != event.before or after != event.after:
                event.before, event.after = before, after
                event.save(update_fields=['before', 'after'])
        _reconcile(tenant, list(ReviewDecision.objects.filter(tenant=tenant).order_by('pk')))
        KnowledgeEntity.objects.filter(tenant=tenant, mentions__isnull=True,
                                        original_mentions__isnull=True).delete()


def prune_source_mentions(tenant, source_id, claims):
    """Expire historical references while preserving those still asserted currently."""
    current = (claim for claim in claims if claim.source_revision.source_id == source_id)
    keep_iris = {iri for _, iri in _references(current)}
    forget_source_mentions(tenant, source_id, keep_iris=keep_iris)
