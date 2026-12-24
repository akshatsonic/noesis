"""Durable review overlay. Raw claims are retained for inspection and audit."""
from dataclasses import replace
from urllib.parse import unquote
from django.utils.dateparse import parse_datetime
from django.utils import timezone

from .models import ReviewDecision, SourceRevision
from .graph import RDFStatement


def canonical_entities(decisions):
    parents = {}

    def root(value):
        while value in parents:
            value = parents[value]
        return value

    # Latest decision for a pair wins. Separate decisions revoke a previous link.
    pairs = {}
    for decision in decisions:
        if decision.kind in ('link', 'separate'):
            pairs[tuple(sorted((decision.subject, decision.object)))] = decision.kind
    blocked = {pair for pair, kind in pairs.items() if kind == 'separate'}
    for (left, right), kind in pairs.items():
        if kind != 'link':
            continue
        a, b = root(left), root(right)
        if a == b:
            continue
        # Do not permit a transitive merge to override an explicit separation.
        if any({root(x), root(y)} == {a, b} for x, y in blocked):
            continue
        parents[max(a, b)] = min(a, b)
    return root


def review_rows(tenant, claims):
    decisions = list(ReviewDecision.objects.filter(tenant=tenant).order_by('pk'))
    canonical = canonical_entities(decisions)
    metadata = {(s.source_id, s.revision): s.metadata for s in
                SourceRevision.objects.filter(tenant=tenant, deleted=False)}
    def normalize(statement):
        return replace(statement, subject=canonical(statement.subject),
                       object=statement.object if statement.object_is_literal else canonical(statement.object))

    suppressed = set()
    for decision in decisions:
        if decision.kind != 'suppress':
            continue
        snapshot = decision.statement_data
        statement = RDFStatement(**snapshot) if snapshot else next(
            (c.statement for c in claims if c.statement.key == decision.statement_key), None)
        if statement:
            suppressed.add(normalize(statement).key)
    rows = []
    for claim in claims:
        statement = claim.statement
        normalized = normalize(statement)
        status = 'suppressed' if normalized.key in suppressed else 'active'
        for decision in decisions:
            if decision.statement_key != statement.key:
                continue
            if status != 'suppressed' and decision.kind == 'reject' and decision.source_id == claim.source_revision.source_id:
                status = 'rejected'
        rows.append({'claim': replace(claim, statement=normalized, status=status),
                     'raw_claim': claim, 'statement_key': statement.key, 'status': status})
    conflict_properties = {d.predicate for d in decisions if d.kind == 'conflict_policy'}
    groups = {}
    for row in rows:
        if row['status'] != 'active' or row['claim'].statement.predicate not in conflict_properties:
            continue
        claim = row['claim']
        groups.setdefault((claim.statement.subject, claim.statement.predicate), []).append(row)
    for group in groups.values():
        if len({(r['claim'].statement.object, r['claim'].statement.object_kind,
                 r['claim'].statement.datatype_iri, r['claim'].statement.language) for r in group}) < 2:
            continue
        scored = []
        for row in group:
            claim = row['claim']
            meta = metadata.get((claim.source_revision.source_id, claim.source_revision.revision), {})
            rules = [d for d in decisions if d.kind == 'priority'
                     and (not d.predicate or d.predicate == claim.statement.predicate)
                     and (not d.source_id or d.source_id == claim.source_revision.source_id)
                     and (not d.environment or d.environment == meta.get('environment'))
                     and _timestamp_matches(meta.get('timestamp'), d.effective_after)]
            scored.append((rules[-1].priority if rules else 0, row))
        maximum = max(score for score, _ in scored)
        winners = {(r['claim'].statement.object, r['claim'].statement.object_kind,
                    r['claim'].statement.datatype_iri, r['claim'].statement.language)
                   for score, r in scored if score == maximum}
        for score, row in scored:
            row['status'] = 'unresolved' if len(winners) != 1 else ('preferred' if score == maximum else 'conflicting')
            row['claim'] = replace(row['claim'], status=row['status'])
    return rows


def effective_claims(tenant, claims, include_excluded=False):
    rows = review_rows(tenant, claims)
    return [row['claim'] for row in rows if include_excluded or row['status'] in ('active', 'preferred')]


def entity_candidates(claims):
    """Same local name is only a review suggestion, never an automatic merge."""
    groups = {}
    for claim in claims:
        for value, kind in ((claim.statement.subject, claim.statement.subject_kind),
                            (claim.statement.object, claim.statement.object_kind)):
            if kind != 'iri':
                continue
            name = unquote(value.rsplit('#', 1)[-1].rstrip('/').rsplit('/', 1)[-1]).casefold()
            groups.setdefault(name, {}).setdefault(value, claim)
    return [list(values.items()) for values in groups.values() if len(values) > 1]


def _timestamp_matches(value, after):
    if after is None:
        return True
    try:
        parsed = parse_datetime(str(value))
    except (ValueError, TypeError):
        return False
    if parsed is None:
        return False
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed)
    return parsed >= after
