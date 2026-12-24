"""Tenant administrator review endpoints; all writes require an audit reason."""
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.utils.dateparse import parse_datetime
from django.utils import timezone
from django.views.decorators.http import require_POST
from neo4j.exceptions import ServiceUnavailable

from .graph import GraphStore
from .governance import entity_candidates, review_rows
from .models import ReviewDecision
from .views import member_tenant


def tenant_claims(tenant):
    return GraphStore().all_claims(tenant)


@login_required
def review_queue(request, slug):
    tenant = member_tenant(request, slug)
    context = {'tenant': tenant, 'decisions': ReviewDecision.objects.filter(tenant=tenant).order_by('-pk')}
    try:
        claims = tenant_claims(tenant)
        context.update(rows=review_rows(tenant, claims), candidates=entity_candidates(claims))
    except ServiceUnavailable:
        context['graph_unavailable'] = True
    return render(request, 'portal/review.html', context)


@login_required
@require_POST
def review_action(request, slug):
    tenant = member_tenant(request, slug)
    kind = request.POST.get('kind', '')
    reason = request.POST.get('reason', '').strip()
    if kind not in ('reject', 'suppress', 'link', 'separate', 'priority', 'conflict_policy') or not reason:
        return HttpResponseBadRequest('Choose a review action and supply a reason.')
    fields = {'tenant': tenant, 'kind': kind, 'reason': reason, 'created_by': request.user}
    if kind in ('reject', 'suppress'):
        key = request.POST.get('statement_key', '')
        source_id = request.POST.get('source_id', '')
        claim = next((c for c in tenant_claims(tenant) if c.statement.key == key
                      and c.source_revision.source_id == source_id), None)
        if claim is None:
            return HttpResponseBadRequest('Claim is not available in this tenant. Reload review.')
        fields.update(statement_key=key, statement_data=claim.statement.__dict__, source_id=source_id if kind == 'reject' else '',
                      subject=claim.statement.subject, predicate=claim.statement.predicate,
                      object=claim.statement.object)
    elif kind in ('link', 'separate'):
        left, right = request.POST.get('subject', ''), request.POST.get('object', '')
        entities = {value for c in tenant_claims(tenant) for value, term_kind in
                    ((c.statement.subject, c.statement.subject_kind), (c.statement.object, c.statement.object_kind))
                    if term_kind == 'iri'}
        if left == right or left not in entities or right not in entities:
            return HttpResponseBadRequest('Choose two distinct tenant entity IRIs.')
        fields.update(subject=left, object=right)
    elif kind == 'conflict_policy':
        predicate = request.POST.get('predicate', '').strip()
        if not predicate:
            return HttpResponseBadRequest('A property IRI is required for conflict policy.')
        fields['predicate'] = predicate
    else:
        try:
            priority = int(request.POST.get('priority', '0'))
        except ValueError:
            return HttpResponseBadRequest('Priority must be an integer.')
        after = request.POST.get('effective_after', '').strip()
        parsed = parse_datetime(after) if after else None
        if after and parsed is None:
            return HttpResponseBadRequest('Effective after must be an ISO datetime.')
        if parsed and timezone.is_naive(parsed):
            parsed = timezone.make_aware(parsed)
        fields.update(priority=priority, source_id=request.POST.get('source_id', '').strip(),
                      predicate=request.POST.get('predicate', '').strip(),
                      environment=request.POST.get('environment', '').strip(), effective_after=parsed)
    ReviewDecision.objects.create(**fields)
    return redirect('review_queue', slug=slug)
